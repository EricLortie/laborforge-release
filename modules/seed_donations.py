"""Donation system seeder.

Seeds platform + per-tenant donation configuration:

* **Platform-level**: ``seed_donations(db)`` reads
  ``imports/packages/platform/system/donations.yaml`` and upserts
  ``DonationConfig`` + ``DonationTier`` + ``PaymentProvider`` rows
  against the admin ecosystem (id=1) — driving the ``/donate``
  surface that ships with the platform.

* **Per-tenant**: ``apply_donation_block(db, ecosystem, block)``
  takes a parsed ``donations:`` block from any ``ecosystem.yaml``
  and upserts the same rows against that tenant's ecosystem. Used
  by the ecosystem seeder after each tenant Ecosystem row is
  created. Each tenant gets its own DonationConfig + tiers +
  providers.

Idempotency: re-running upserts existing rows in place rather
than creating duplicates. Match keys are ``(config_id, slug)`` for
tiers, ``(config_id, provider_type)`` for providers, and
``(ecosystem_id, slug)`` for campaigns.

YAML schema (platform donations.yaml — flat top-level):

  default_config:
    page_title, header_text, subheader_text, disclaimer_text,
    thank_you_title, thank_you_message,
    show_countdown, show_credit_counter, theme_color, enabled

  default_tiers:
    - slug, name, amount, currency, description, tagline,
      icon, color, is_popular, payment_url, stripe_price_id,
      recurrence_interval, sort_order, is_enabled

  default_providers:
    - provider_type, name, payment_url, api_key_secret_ref,
      webhook_secret_ref, config_json, icon, color, button_text,
      is_primary, is_enabled, sort_order,
      wallet_address, wallet_chain, qr_code_uri

  default_campaigns:
    - slug, name, description, image_url,
      target_amount, currency, starts_at, ends_at,
      theme_color, is_active, is_featured, sort_order,
      stretch_goals: [{amount, description}, ...]

Per-tenant ``ecosystem.yaml`` ``donations:`` block uses the same
field shape under nested keys ``config``, ``tiers``, ``providers``,
``campaigns``::

  donations:
    config:
      enabled: true
      page_title: "Support {our ecosystem}"
      ...
    tiers: [...]
    providers: [...]
    campaigns: [...]
"""

from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    DonationCampaign,
    DonationConfig,
    DonationTier,
    Ecosystem,
    PaymentProvider,
)

logger = logging.getLogger(__name__)


# Recurrence intervals accepted on tiers. Launch wires "once"
# through the webhook; other values are accepted at seed time
# but the donate page shows them as "coming soon" until the
# recurring-donations webhook path lands (Phase A+1).
VALID_RECURRENCE_INTERVALS = frozenset({"once", "weekly", "monthly", "yearly"})

# Provider types recognized at validation. Free-form column on
# the DB side, but the seeder logs a warning when an unknown type
# is seen so typos surface early.
KNOWN_PROVIDER_TYPES = frozenset({
    "stripe",
    "kofi",
    "github",
    "paypal",
    "buymeacoffee",
    "manual",
    "ethereum",
    "solana",
    "bitcoin",
    "lightning",
    "wallet",
})


# =============================================================================
# Public API
# =============================================================================


def seed_donations(
    db: Session,
    ecosystem_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Seed donation configuration from the platform YAML.

    Reads ``imports/packages/platform/system/donations.yaml`` and
    upserts DonationConfig + DonationTier + PaymentProvider +
    DonationCampaign rows against the target ecosystem.

    Args:
        db: Active DB session. Caller manages commit/rollback.
        ecosystem_id: Target ecosystem. Defaults to the admin
            ecosystem (id=ADMIN_ECOSYSTEM_ID=1) — the platform's
            own donation surface at ``/donate``.

    Returns:
        Dict with counters and any errors.
    """
    from modules.import_path_resolver import get_system_path

    results = _new_results_dict()

    yaml_path = get_system_path() / "donations.yaml"
    if not yaml_path.exists():
        logger.warning("Donations YAML not found at %s", yaml_path)
        results["errors"].append(f"YAML not found: {yaml_path}")
        return results

    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception as e:
        logger.error("Failed to load donations.yaml: %s", e)
        results["errors"].append(str(e))
        return results

    if not data:
        logger.warning("Empty donations.yaml")
        return results

    target_id = ecosystem_id if ecosystem_id is not None else ADMIN_ECOSYSTEM_ID
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == target_id).first()
    if not ecosystem and ecosystem_id is None:
        # Defensive fallback: try by slug "admin" if id=1 doesn't
        # resolve. Some early-bootstrap states have admin under a
        # different id.
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    if not ecosystem:
        msg = f"Target ecosystem (id={target_id}) not found; seed ecosystems first."
        logger.error(msg)
        results["errors"].append(msg)
        return results

    results["ecosystem_id"] = ecosystem.id
    logger.info(
        "Seeding donations for ecosystem: %s (id=%d)", ecosystem.name, ecosystem.id
    )

    block = {
        "config": data.get("default_config") or {},
        "tiers": data.get("default_tiers") or [],
        "providers": data.get("default_providers") or [],
        "campaigns": data.get("default_campaigns") or [],
    }
    apply_donation_block(db, ecosystem=ecosystem, block=block, results=results)

    try:
        db.commit()
        logger.info(
            "Donation seeding complete for ecosystem %d: "
            "config_created=%s config_updated=%s "
            "tiers c=%d u=%d providers c=%d u=%d campaigns c=%d u=%d",
            ecosystem.id,
            results["config_created"], results["config_updated"],
            results["tiers_created"], results["tiers_updated"],
            results["providers_created"], results["providers_updated"],
            results["campaigns_created"], results["campaigns_updated"],
        )
    except Exception as e:
        db.rollback()
        logger.error("Failed to commit donation seeding: %s", e)
        results["errors"].append(str(e))

    return results


def seed_donations_for_ecosystem(
    db: Session,
    ecosystem_id: int,
    enable: bool = False,  # noqa: ARG001 — kept for backward compat
) -> Dict[str, Any]:
    """Copy default donation config to a specific ecosystem.

    Backwards-compatible shim around :func:`seed_donations`.
    Idempotent: existing config is updated; new one is created.
    The ``enable`` argument is preserved for API compatibility
    but ignored — the seeder honors ``enabled`` in the YAML
    config block (or defaults to True if absent).
    """
    return seed_donations(db, ecosystem_id=ecosystem_id)


def apply_donation_block(
    db: Session,
    *,
    ecosystem: Ecosystem,
    block: Dict[str, Any],
    results: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Apply a parsed donation block to a specific ecosystem.

    Powers two callers:
      - :func:`seed_donations` for the platform-level YAML
      - the ``donations:`` block inside any ``ecosystem.yaml``,
        called by the ecosystem seeder right after the Ecosystem
        row is created so tenant donation config lands at the
        same time as the tenant itself.

    Block shape::

        {
          "config": {...},     # DonationConfig fields (dict)
          "tiers": [...],      # list of DonationTier dicts
          "providers": [...],  # list of PaymentProvider dicts
          "campaigns": [...],  # list of DonationCampaign dicts
        }

    Mutates ``results`` in place (creating one if not provided)
    and returns it. Caller is expected to commit the surrounding
    transaction; this function only ``db.add()`` + ``db.flush()``
    — it does NOT commit so it can be batched with other seed
    steps.
    """
    if results is None:
        results = _new_results_dict()
    results.setdefault("ecosystem_id", ecosystem.id)

    config = _upsert_config(
        db,
        ecosystem=ecosystem,
        fields=(block.get("config") or {}),
        results=results,
    )
    if config is None:
        return results

    for tier_data in block.get("tiers") or []:
        try:
            _upsert_tier(
                db, config=config, tier_data=tier_data or {}, results=results
            )
        except Exception as e:
            slug = (tier_data or {}).get("slug")
            logger.exception("Failed to upsert tier %s: %s", slug, e)
            results["errors"].append(f"Tier {slug}: {e}")

    for provider_data in block.get("providers") or []:
        try:
            _upsert_provider(
                db,
                config=config,
                provider_data=provider_data or {},
                results=results,
            )
        except Exception as e:
            ptype = (provider_data or {}).get("provider_type")
            logger.exception("Failed to upsert provider %s: %s", ptype, e)
            results["errors"].append(f"Provider {ptype}: {e}")

    for campaign_data in block.get("campaigns") or []:
        try:
            _upsert_campaign(
                db,
                ecosystem=ecosystem,
                campaign_data=campaign_data or {},
                results=results,
            )
        except Exception as e:
            slug = (campaign_data or {}).get("slug")
            logger.exception("Failed to upsert campaign %s: %s", slug, e)
            results["errors"].append(f"Campaign {slug}: {e}")

    return results


# =============================================================================
# Upsert helpers
# =============================================================================


def _upsert_config(
    db: Session,
    *,
    ecosystem: Ecosystem,
    fields: Dict[str, Any],
    results: Dict[str, Any],
) -> Optional[DonationConfig]:
    """Upsert the DonationConfig row for an ecosystem.

    Unique on ``ecosystem_id`` — one config per ecosystem.

    A config row gets created even when ``fields`` is empty: that
    means "donations enabled with platform defaults." Callers
    wanting to NOT enable donations should set ``enabled: false``
    explicitly in the YAML.
    """
    existing = (
        db.query(DonationConfig)
        .filter(DonationConfig.ecosystem_id == ecosystem.id)
        .first()
    )

    # Resolve the enabled flag. Default = True (the seeder is
    # called when an operator put a donations block in YAML,
    # which is itself a signal of intent to enable).
    enabled = bool(fields.get("enabled", True))

    if existing:
        existing.is_active = enabled
        if "page_title" in fields:
            existing.page_title = fields["page_title"]
        if "header_text" in fields:
            existing.header_text = fields["header_text"]
        if "subheader_text" in fields:
            existing.subheader_text = fields["subheader_text"]
        if "disclaimer_text" in fields:
            existing.disclaimer_text = fields["disclaimer_text"]
        if "thank_you_title" in fields:
            existing.thank_you_title = fields["thank_you_title"]
        if "thank_you_message" in fields:
            existing.thank_you_message = fields["thank_you_message"]
        if "show_countdown" in fields:
            existing.show_countdown = bool(fields["show_countdown"])
        if "show_credit_counter" in fields:
            existing.show_credit_counter = bool(fields["show_credit_counter"])
        if "theme_color" in fields:
            existing.theme_color = fields["theme_color"]
        results["config_updated"] = True
        return existing

    config = DonationConfig(
        ecosystem_id=ecosystem.id,
        is_active=enabled,
        page_title=fields.get("page_title", "Insert Tokens to Continue"),
        header_text=fields.get("header_text", "INSERT COIN"),
        subheader_text=fields.get("subheader_text"),
        disclaimer_text=fields.get("disclaimer_text"),
        thank_you_title=fields.get("thank_you_title", "Thank You!"),
        thank_you_message=fields.get("thank_you_message"),
        show_countdown=bool(fields.get("show_countdown", True)),
        show_credit_counter=bool(fields.get("show_credit_counter", True)),
        theme_color=fields.get("theme_color", "#FFD700"),
    )
    db.add(config)
    db.flush()  # need config.id for downstream FKs
    results["config_created"] = True
    return config


def _upsert_tier(
    db: Session,
    *,
    config: DonationConfig,
    tier_data: Dict[str, Any],
    results: Dict[str, Any],
) -> None:
    """Upsert a DonationTier row.

    Match key: ``(config_id, slug)``. Validates ``amount`` is a
    positive decimal and ``recurrence_interval`` is one of the
    accepted values.
    """
    slug = (tier_data.get("slug") or "").strip()
    if not slug:
        results["errors"].append("Tier missing required field: slug")
        return

    recurrence = (tier_data.get("recurrence_interval") or "once").strip().lower()
    if recurrence not in VALID_RECURRENCE_INTERVALS:
        results["errors"].append(
            f"Tier {slug!r}: invalid recurrence_interval {recurrence!r}; "
            f"must be one of {sorted(VALID_RECURRENCE_INTERVALS)}"
        )
        return

    amount = _to_decimal(tier_data.get("amount"))
    if amount is None or amount <= 0:
        results["errors"].append(
            f"Tier {slug!r}: invalid amount {tier_data.get('amount')!r}; "
            f"must be a positive decimal"
        )
        return

    currency = (tier_data.get("currency") or "USD").upper()

    existing = (
        db.query(DonationTier)
        .filter(
            DonationTier.config_id == config.id,
            DonationTier.slug == slug,
        )
        .first()
    )

    if existing:
        existing.name = tier_data.get("name", existing.name)
        existing.amount = amount
        existing.currency = currency
        if "description" in tier_data:
            existing.description = tier_data["description"]
        if "tagline" in tier_data:
            existing.tagline = tier_data["tagline"]
        if "icon" in tier_data:
            existing.icon = tier_data["icon"]
        if "color" in tier_data:
            existing.color = tier_data["color"]
        if "is_popular" in tier_data:
            existing.is_popular = bool(tier_data["is_popular"])
        if "payment_url" in tier_data:
            existing.payment_url = tier_data["payment_url"]
        if "stripe_price_id" in tier_data:
            existing.stripe_price_id = tier_data["stripe_price_id"]
        existing.recurrence_interval = recurrence
        if "sort_order" in tier_data:
            existing.sort_order = int(tier_data["sort_order"])
        if "is_enabled" in tier_data:
            existing.is_active = bool(tier_data["is_enabled"])
        results["tiers_updated"] += 1
        return

    db.add(
        DonationTier(
            config_id=config.id,
            slug=slug,
            name=tier_data.get("name", slug.replace("-", " ").title()),
            amount=amount,
            currency=currency,
            description=tier_data.get("description"),
            tagline=tier_data.get("tagline"),
            icon=tier_data.get("icon", "coin"),
            color=tier_data.get("color", "#CD7F32"),
            is_popular=bool(tier_data.get("is_popular", False)),
            payment_url=tier_data.get("payment_url"),
            stripe_price_id=tier_data.get("stripe_price_id"),
            recurrence_interval=recurrence,
            sort_order=int(tier_data.get("sort_order", 0)),
            is_active=bool(tier_data.get("is_enabled", True)),
        )
    )
    results["tiers_created"] += 1


def _upsert_provider(
    db: Session,
    *,
    config: DonationConfig,
    provider_data: Dict[str, Any],
    results: Dict[str, Any],
) -> None:
    """Upsert a PaymentProvider row.

    Match key: ``(config_id, provider_type)``. Unknown
    ``provider_type`` strings produce a warning but are accepted
    (the column is free-form), so tenants can declare new types
    ahead of platform-level recognition.

    Sets ALL columns the model exposes — including the
    crypto-payment fields (``wallet_address``, ``wallet_chain``,
    ``qr_code_uri``) and the secret refs (``api_key_secret_ref``,
    ``webhook_secret_ref``, ``config_json``). The previous version
    of this seeder dropped these on the create path; the rewrite
    closes that gap.
    """
    provider_type = (provider_data.get("provider_type") or "").strip().lower()
    if not provider_type:
        results["errors"].append("Provider missing required field: provider_type")
        return
    if provider_type not in KNOWN_PROVIDER_TYPES:
        logger.warning(
            "Donation seeder: provider_type %r is not in known set %s; "
            "accepting since the column is free-form.",
            provider_type, sorted(KNOWN_PROVIDER_TYPES),
        )

    existing = (
        db.query(PaymentProvider)
        .filter(
            PaymentProvider.config_id == config.id,
            PaymentProvider.provider_type == provider_type,
        )
        .first()
    )

    # All fields the model exposes. Includes the secret refs and
    # crypto wallet fields — closing a gap from the previous
    # seeder version where these were silently dropped on create.
    fields: Dict[str, Any] = {
        "name": provider_data.get("name", provider_type.title()),
        "payment_url": provider_data.get("payment_url"),
        "api_key_secret_ref": provider_data.get("api_key_secret_ref"),
        "webhook_secret_ref": provider_data.get("webhook_secret_ref"),
        "config_json": provider_data.get("config_json") or {},
        "wallet_address": provider_data.get("wallet_address"),
        "wallet_chain": provider_data.get("wallet_chain"),
        "qr_code_uri": provider_data.get("qr_code_uri"),
        "icon": provider_data.get("icon"),
        "color": provider_data.get("color"),
        "button_text": provider_data.get("button_text"),
        "sort_order": int(provider_data.get("sort_order", 0)),
        "is_active": bool(provider_data.get("is_enabled", True)),
        "is_primary": bool(provider_data.get("is_primary", False)),
    }

    if existing:
        for key, value in fields.items():
            setattr(existing, key, value)
        results["providers_updated"] += 1
        return

    db.add(
        PaymentProvider(
            config_id=config.id,
            provider_type=provider_type,
            **fields,
        )
    )
    results["providers_created"] += 1


def _upsert_campaign(
    db: Session,
    *,
    ecosystem: Ecosystem,
    campaign_data: Dict[str, Any],
    results: Dict[str, Any],
) -> None:
    """Upsert a DonationCampaign row.

    Match key: ``(ecosystem_id, slug)``. Campaigns are scoped to
    the Ecosystem directly (not through DonationConfig) per the
    model.

    Stretch goals are stored as a JSONB list on the row; the
    seeder doesn't enforce shape — that's the campaign service's
    responsibility at render time.
    """
    slug = (campaign_data.get("slug") or "").strip()
    if not slug:
        results["errors"].append("Campaign missing required field: slug")
        return

    existing = (
        db.query(DonationCampaign)
        .filter(
            DonationCampaign.ecosystem_id == ecosystem.id,
            DonationCampaign.slug == slug,
        )
        .first()
    )

    target_amount = _to_decimal(campaign_data.get("target_amount"))

    fields: Dict[str, Any] = {
        "name": campaign_data.get(
            "name", slug.replace("-", " ").replace("_", " ").title()
        ),
        "description": campaign_data.get("description"),
        "image_url": campaign_data.get("image_url"),
        "target_amount": target_amount,
        "currency": (campaign_data.get("currency") or "USD").upper(),
        "starts_at": campaign_data.get("starts_at"),
        "ends_at": campaign_data.get("ends_at"),
        "theme_color": campaign_data.get("theme_color"),
        "is_active": bool(campaign_data.get("is_active", True)),
        "is_featured": bool(campaign_data.get("is_featured", False)),
        "sort_order": int(campaign_data.get("sort_order", 0)),
        "stretch_goals": campaign_data.get("stretch_goals") or [],
    }

    if existing:
        for key, value in fields.items():
            setattr(existing, key, value)
        results["campaigns_updated"] += 1
        return

    db.add(
        DonationCampaign(
            ecosystem_id=ecosystem.id,
            slug=slug,
            **fields,
        )
    )
    results["campaigns_created"] += 1


# =============================================================================
# Internals
# =============================================================================


def _new_results_dict() -> Dict[str, Any]:
    return {
        "ecosystem_id": None,
        "config_created": False,
        "config_updated": False,
        "tiers_created": 0,
        "tiers_updated": 0,
        "providers_created": 0,
        "providers_updated": 0,
        "campaigns_created": 0,
        "campaigns_updated": 0,
        "errors": [],
    }


def _to_decimal(value: Any) -> Optional[Decimal]:
    """Coerce a YAML-loaded number / string to Decimal.

    Returns None on empty/null/unparseable values so callers can
    distinguish "missing" from "0."
    """
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
