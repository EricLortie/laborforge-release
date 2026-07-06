"""Stripe Checkout session creation for donations.

The donate page POSTs to /api/donations/public/checkout when a
donor picks a tier without a pre-configured ``payment_url``
(Stripe Payment Link) or enters a custom amount. This service is
the boundary between that REST call and the Stripe SDK.

Separated from :mod:`modules.api.donations` because:
  - the Stripe SDK is lazy-imported (donate-page reads still work
    in environments without `stripe` installed)
  - the service is reusable from non-HTTP callers (e.g. a Phase B
    subscription-as-donation conversion path, or a test fixture)
  - metadata-construction conventions are pinned here so the
    webhook handler's ``_resolve_donation_ecosystem_id`` /
    ``_record_donation_settlement`` parsing stays in lock-step

Webhook integration contract:
  Every Checkout session created here sets Stripe metadata in a
  shape the webhook handler in modules/api/stripe_webhooks.py
  knows how to parse — specifically ``ecosystem_id`` (required
  for tenant attribution), and optional ``donor_id``,
  ``donation_tier_id``, ``donation_provider_id``,
  ``donation_campaign_id``. Changing this contract requires
  updating both sides; see modules/api/stripe_webhooks.py's
  donation-webhook section.

Launch architecture (per PAYMENTS_LAUNCH_PLAN.md decision #2,
option b):
  At launch only the platform Stripe account is used for
  Checkout. Tenant donations route to tenant-owned external
  links (Ko-fi, Patreon, etc.) via the existing
  PaymentProvider.payment_url column — the donate page links
  directly there without calling this endpoint. Tenant-direct
  Stripe via Stripe Connect lands in Phase C5 and will extend
  this service with a per-tenant stripe.api_key resolution path.
"""

from __future__ import annotations

import logging
import os
from decimal import Decimal
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from modules.models import DonationConfig, DonationTier, Ecosystem, PaymentProvider
from modules.services.payment_rails import (
    CheckoutRequest,
    PaymentRailError,
    resolve_payment_rail,
)

logger = logging.getLogger(__name__)


# Stripe minimums per their billing docs. We enforce the USD floor
# here so callers can validate before the Stripe SDK call.
STRIPE_MIN_AMOUNT_CENTS = 50  # $0.50

# Custom-amount ceiling. Stripe's hard cap is $999,999.99 but we
# refuse anything over $10,000 in the public endpoint to limit
# accidental keystrokes / abuse-attempt sizing. Operator can
# override per-ecosystem via ecosystem.settings.donations.max_amount_cents
# (Phase A5 admin UI surfaces this).
DEFAULT_MAX_AMOUNT_CENTS = 1_000_000  # $10,000


def _resolve_trusted_base(request_origin: Optional[str]) -> str:
    """Authoritative platform origin for post-payment redirects.

    Prefer the env-configured base URL; accept the request Origin/Referer only
    when it is the platform host or a subdomain of it (tenant subdomains). A
    spoofed Origin on a direct API call therefore can't steer where Stripe
    sends the donor after payment. Falls back to the request origin only when
    no env base is configured (dev).
    """
    env_base = (
        os.getenv("LABORFORGE_PUBLIC_BASE_URL")
        or os.getenv("BASE_URL")
        or os.getenv("PUBLIC_BASE_URL")
        or ""
    ).rstrip("/")
    env_host = urlparse(env_base).netloc if env_base else ""
    if request_origin:
        try:
            ro_host = urlparse(request_origin).netloc
            if env_host and (ro_host == env_host or ro_host.endswith("." + env_host)):
                return request_origin.rstrip("/")
            if not env_host:
                return request_origin.rstrip("/")
        except Exception:
            pass
    return env_base


def _same_host_redirect(candidate: Optional[str], base_host: str) -> Optional[str]:
    """Return a client-supplied success/cancel URL only when it is http(s) and
    same-host as the trusted base; otherwise None so the caller falls back to
    the server-built default. Blocks the post-payment open-redirect vector.
    """
    if not candidate or not base_host:
        return None
    try:
        parsed = urlparse(candidate)
        if parsed.scheme in ("http", "https") and parsed.netloc == base_host:
            return candidate
    except Exception:
        pass
    return None


class CheckoutError(Exception):
    """Checkout session creation rejected at the platform side."""


def create_donation_checkout_session(
    db: Session,
    *,
    ecosystem_id: int,
    tier_slug: Optional[str] = None,
    amount_cents: Optional[int] = None,
    currency: str = "usd",
    donor_id: Optional[int] = None,
    donor_email: Optional[str] = None,
    donor_display_name: Optional[str] = None,
    campaign_id: Optional[int] = None,
    success_url: Optional[str] = None,
    cancel_url: Optional[str] = None,
    request_origin: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a Stripe Checkout session for a one-time donation.

    Accepts either ``tier_slug`` (use the tier's configured amount
    and ``stripe_price_id`` if present) or ``amount_cents`` (custom
    amount). Validation:

      - tier_slug must resolve to an active tier under the
        ecosystem's DonationConfig
      - amount_cents must be ≥ STRIPE_MIN_AMOUNT_CENTS and ≤
        ecosystem.max_amount_cents (or DEFAULT_MAX_AMOUNT_CENTS)
      - currency is 3-letter ISO 4217
      - if both tier_slug and amount_cents are provided, the
        tier's amount wins (caller should not pass both — but
        this resolves deterministically)

    Returns:
        ``{"checkout_url": str, "session_id": str,
           "amount_cents": int, "currency": str}``

    Raises:
        CheckoutError: anything that prevents session creation
        with a structured reason the API layer can return as 4xx.
    """
    # Resolve the payment rail (Stripe at launch). This is the provider seam:
    # a crypto / other rail slots in as a driver without changing this flow.
    # Validate availability up front so we fail fast before the DB work.
    rail = resolve_payment_rail("stripe")
    unavailable = rail.is_available()
    if unavailable:
        raise CheckoutError(unavailable)

    config = (
        db.query(DonationConfig)
        .filter(DonationConfig.ecosystem_id == ecosystem_id)
        .first()
    )
    if not config or not config.is_active:
        raise CheckoutError(
            f"Donations not enabled for ecosystem id={ecosystem_id}"
        )

    ecosystem = (
        db.query(Ecosystem)
        .filter(Ecosystem.id == ecosystem_id)
        .first()
    )
    if not ecosystem:
        raise CheckoutError(f"Ecosystem id={ecosystem_id} not found")

    tier: Optional[DonationTier] = None
    stripe_price_id: Optional[str] = None
    if tier_slug:
        tier = (
            db.query(DonationTier)
            .filter(
                DonationTier.config_id == config.id,
                DonationTier.slug == tier_slug,
                DonationTier.is_active.is_(True),
            )
            .first()
        )
        if not tier:
            raise CheckoutError(
                f"Tier {tier_slug!r} not found or inactive for ecosystem "
                f"id={ecosystem_id}"
            )
        # Tier amount overrides any caller-supplied amount.
        amount_cents = int((tier.amount or Decimal("0")) * 100)
        currency = (tier.currency or currency).lower()
        stripe_price_id = tier.stripe_price_id

    if amount_cents is None or amount_cents <= 0:
        raise CheckoutError("amount_cents required and must be positive")
    if amount_cents < STRIPE_MIN_AMOUNT_CENTS:
        raise CheckoutError(
            f"amount_cents {amount_cents} below Stripe minimum "
            f"({STRIPE_MIN_AMOUNT_CENTS})"
        )

    max_cents = _resolve_max_amount_cents(ecosystem)
    if amount_cents > max_cents:
        raise CheckoutError(
            f"amount_cents {amount_cents} above ecosystem max "
            f"({max_cents})"
        )

    currency = (currency or "usd").lower()
    if len(currency) != 3:
        raise CheckoutError(f"Invalid currency code {currency!r}")

    # Resolve the Stripe PaymentProvider row for this config — used
    # to set the ``donation_provider_id`` metadata so the webhook
    # knows which provider row to link the ledger entry to.
    stripe_provider = (
        db.query(PaymentProvider)
        .filter(
            PaymentProvider.config_id == config.id,
            PaymentProvider.provider_type == "stripe",
            PaymentProvider.is_active.is_(True),
        )
        .first()
    )

    # Stripe Connect: if the tenant has connected their own Standard account
    # (set during Connect onboarding), route the checkout there as a Direct
    # charge so they are the merchant of record. Stored in the provider's JSON
    # config; absent → the platform account (unchanged behaviour).
    connect_account_id = None
    if stripe_provider and isinstance(stripe_provider.config_json, dict):
        raw = stripe_provider.config_json.get("stripe_connect_account_id")
        if isinstance(raw, str) and raw.strip():
            connect_account_id = raw.strip()

    # Build the line_items. Prefer a configured Stripe Price when
    # the tier carries one (lets the operator manage product +
    # tax / unit-amount centrally in Stripe). Otherwise use a
    # one-off price_data block for the custom amount.
    if stripe_price_id:
        line_items: List[Dict[str, Any]] = [
            {"price": stripe_price_id, "quantity": 1}
        ]
    else:
        product_name = (
            tier.name if tier
            else f"Donation to {ecosystem.name}"
        )
        line_items = [{
            "price_data": {
                "currency": currency,
                "product_data": {"name": product_name},
                "unit_amount": amount_cents,
            },
            "quantity": 1,
        }]

    # Defaults for success/cancel URLs. The frontend should
    # supply these explicitly so the user lands somewhere
    # ecosystem-themed; we fall back to the donate page itself
    # with a query string so generic clients still work.
    # Prefer the request Origin/Referer (passed by the API layer). Fall back to
    # the env vars the platform actually sets — LABORFORGE_PUBLIC_BASE_URL /
    # BASE_URL (PUBLIC_BASE_URL is kept last for backward-compat but is not set
    # by the compose files).
    # Resolve the trusted platform origin (NOT the raw client Origin) and reject
    # any client-supplied redirect URL that isn't same-host with it — Stripe
    # sends the donor to success_url/cancel_url AFTER payment, so a foreign URL
    # is a phishing open-redirect.
    base_url = _resolve_trusted_base(request_origin)
    base_host = urlparse(base_url).netloc if base_url else ""
    success_url = _same_host_redirect(success_url, base_host)
    cancel_url = _same_host_redirect(cancel_url, base_host)
    if ecosystem_id == 1 or ecosystem.slug == "admin":
        default_landing = f"{base_url}/donate" if base_url else "/donate"
    else:
        default_landing = (
            f"{base_url}/ecosystem/{ecosystem.slug}/donate"
            if base_url else f"/ecosystem/{ecosystem.slug}/donate"
        )
    success_url = success_url or (
        f"{default_landing}?status=success&session_id={{CHECKOUT_SESSION_ID}}"
    )
    cancel_url = cancel_url or (
        f"{default_landing}?status=cancelled"
    )

    metadata = {
        "ecosystem_id": str(ecosystem_id),
        "ecosystem_slug": ecosystem.slug or "",
    }
    if tier:
        metadata["donation_tier_id"] = str(tier.id)
        metadata["donation_tier_slug"] = tier.slug
    if donor_id:
        metadata["donor_id"] = str(donor_id)
    if campaign_id:
        metadata["donation_campaign_id"] = str(campaign_id)
    if stripe_provider:
        metadata["donation_provider_id"] = str(stripe_provider.id)
    if donor_display_name:
        metadata["donor_display_name"] = donor_display_name[:200]
    if not tier:
        metadata["custom_amount"] = "true"

    # Dispatch to the resolved rail. client_reference_id is a free-form string
    # the rail can surface back (Stripe does) for fast donor lookup on webhook.
    req = CheckoutRequest(
        amount_cents=amount_cents,
        currency=currency,
        line_items=line_items,
        success_url=success_url,
        cancel_url=cancel_url,
        metadata=metadata,
        donor_email=donor_email or None,
        client_reference_id=(str(donor_id) if donor_id else None),
        product_name=(tier.name if tier else f"Donation to {ecosystem.name}"),
        stripe_account=connect_account_id,
    )
    try:
        session = rail.create_checkout_session(req)
    except PaymentRailError as exc:
        raise CheckoutError(str(exc)) from exc

    return {
        "checkout_url": session.checkout_url,
        "session_id": session.session_id,
        "amount_cents": amount_cents,
        "currency": currency,
    }


def _resolve_max_amount_cents(ecosystem: Ecosystem) -> int:
    """Per-ecosystem override of the custom-amount ceiling.

    Reads ``ecosystem.settings.donations.max_amount_cents`` when
    set; falls back to ``DEFAULT_MAX_AMOUNT_CENTS``. Bad values
    (negative, non-int) silently fall through to the default.
    """
    settings = ecosystem.settings if isinstance(ecosystem.settings, dict) else {}
    donations = settings.get("donations") or {}
    raw = donations.get("max_amount_cents")
    if isinstance(raw, int) and raw > 0:
        return raw
    return DEFAULT_MAX_AMOUNT_CENTS
