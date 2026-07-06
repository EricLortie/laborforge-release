# modules/api/public/integrations_audit.py
"""
Public, SCRUBBED integrations-audit endpoint — the data behind the Console's
Monitor → Integrations review surface.

For every external integration the platform can use, it reports: which domain
it belongs to, whether it's configured (and via which credential layer),
7-day usage (calls / tokens / cost / last-used / error rate), and health
(circuit-breaker state). This is a REVIEW/audit surface, not a configuration
one — and it is a PUBLIC endpoint, so the scrub contract is strict:

- booleans and counts only — NEVER key material, masks, or secret references
- USD figures gated behind the same public-cost-visibility switch /status uses
- never dump provider_config / connection JSONB (those hold connection secrets)

Every domain block is independently guarded: an unavailable table or model
degrades that block to empty rather than failing the whole audit, so the
endpoint stays useful on partially-seeded stacks.
"""

import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.utils import GENERIC_PUBLIC_ERROR, logger
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import Ecosystem, User

router = APIRouter()

_AUDIT_CACHE: Dict[str, Any] = {"ts": 0.0, "etag": "", "payload": None}

# Provider-configs is a flat "cloud provider" catalog, but several entries are
# not language models. Re-home the well-known ones so the audit reads honestly
# (an ElevenLabs key isn't an LLM). Unlisted keys stay in the llm bucket.
_PROVIDER_DOMAIN = {
    "elevenlabs": "voice",
    "deepgram": "voice",
    "cartesia": "voice",
    "playht": "voice",
    "openai_tts": "voice",
    "heygen": "video",
    "did": "video",
    "runway": "video",
    "luma": "video",
    "suno": "voice",
}

# Provider keys that appear in factory enumerations / label maps but have NO
# implementation module behind them yet. We drop them from the audit catalog so
# nothing reads as a functional/connectable integration when it can't actually
# run (launch contract: "toggleable and functional, or not visible"). Verified
# 2026-07-03 by module grep: 0 hits each for cartesia / playht / suno / luma;
# did / runway DO have code and intentionally stay listed.
_NOT_IMPLEMENTED = {"cartesia", "playht", "suno", "luma"}


def _provider_domain(provider_key: str) -> str:
    return _PROVIDER_DOMAIN.get(str(provider_key).strip().lower(), "llm")


# Friendly labels for factories that enumerate bare type keys (no display_name).
_MESSAGING_LABELS = {
    "telegram": "Telegram",
    "twilio_whatsapp": "WhatsApp (Twilio)",
    "twilio_rcs": "RCS (Twilio)",
    "twilio_sms": "SMS (Twilio)",
}
_EMAIL_LABELS = {
    "smtp": "SMTP", "sendgrid": "SendGrid", "aws_ses": "AWS SES", "ses": "AWS SES",
    "mailgun": "Mailgun", "postmark": "Postmark",
    "gmail": "Google Mail", "google_mail": "Google Mail",
    "microsoft": "Microsoft Mail", "microsoft_mail": "Microsoft Mail", "outlook": "Microsoft Mail",
}
_STORAGE_LABELS = {
    "local": "Local disk", "filesystem": "Local disk", "minio": "MinIO",
    "s3": "Amazon S3", "aws_s3": "Amazon S3", "gcs": "Google Cloud Storage",
    "azure": "Azure Blob", "azure_blob": "Azure Blob", "r2": "Cloudflare R2",
}


def _hash_etag(payload: Dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _cost_visible(db: Session) -> bool:
    """Mirror /status: only expose USD when the platform opts into public cost
    transparency. Default closed on any error."""
    try:
        from modules.services.public_cost_metrics_service import is_platform_public_cost_visible
        return bool(is_platform_public_cost_visible(db))
    except Exception:
        return False


def _entry(key: str, label: str, domain: str) -> Dict[str, Any]:
    return {
        "key": key,
        "label": label or key,
        "domain": domain,
        "configured": False,
        "sources": [],
        "calls_7d": 0,
        "errors_7d": 0,
        "cost_7d_usd": 0.0,
        "tokens_7d": 0,
        "last_used": None,
        "breaker": None,
        "degraded": False,
    }


def _build_catalog(db: Session) -> Dict[str, Dict[str, Any]]:
    """Every KNOWN integration, keyed by (domain, key). Configured-state and
    usage are layered on after. Each domain guarded independently."""
    cat: Dict[str, Dict[str, Any]] = {}

    def add(key: str, label: str, domain: str) -> Dict[str, Any]:
        ck = f"{domain}:{key}"
        if ck not in cat:
            cat[ck] = _entry(key, label, domain)
        return cat[ck]

    # --- LLM providers (from admin provider_configs) ---
    try:
        from modules.cascading_config import CascadingConfigManager
        pcfgs, _src, _inh = CascadingConfigManager(db).get_provider_configs(ADMIN_ECOSYSTEM_ID)
        for pkey, pconf in (pcfgs or {}).items():
            if not isinstance(pconf, dict):
                continue
            e = add(str(pkey), str(pconf.get("display_name") or pkey), _provider_domain(pkey))
            # env-key name is safe to keep for the env-layer probe below
            e["_api_key_env"] = pconf.get("api_key_env")
            if pconf.get("is_enabled") is False:
                e["_disabled_in_catalog"] = True
    except Exception:
        logger.debug("integrations-audit: llm catalog unavailable", exc_info=True)

    # --- Search providers ---
    try:
        from modules.providers.search.registry import SearchProviderRegistry
        reg = SearchProviderRegistry()
        for p in (reg.list_providers() or []):
            pkey = p.get("name") if isinstance(p, dict) else getattr(p, "name", None)
            if not pkey:
                continue
            label = (p.get("display_name") if isinstance(p, dict) else None) or str(pkey).title()
            e = add(str(pkey), label, "search")
            envn = p.get("api_key_env") if isinstance(p, dict) else None
            if envn:
                e["_api_key_env"] = envn
    except Exception:
        logger.debug("integrations-audit: search catalog unavailable", exc_info=True)

    # --- Available provider TYPES per domain (what CAN be integrated) ---
    # Sourced from the platform's own provider factories so unconfigured
    # channels (Telegram, Slack, Google Calendar, Jira, …) show as "Not set up"
    # instead of being invisible. Configured-state is layered from the DB tables
    # below.
    _add_available_types(add)

    # --- Table-backed providers (admin-scoped): configured-state layering.
    # Each reports only provider_name + is_active — never the connection JSONB. ---
    _add_table_domain(db, add, "email", "provider_name", ("EmailProvider",))
    _add_table_domain(db, add, "comms", "provider_name", ("CommunicationProvider",))
    _add_table_domain(db, add, "messaging", "provider_name", ("CommsProviderInstance",))
    _add_table_domain(db, add, "calendar", "provider_name", ("CalendarProvider",))
    _add_table_domain(db, add, "project", "provider_name", ("ProjectProvider",))
    _add_table_domain(db, add, "storage", "provider_name", ("FileStorageProvider",))
    _add_table_domain(db, add, "social", "provider_name", ("SocialPublishingAccount",))
    _add_table_domain(db, add, "phone", "provider_name", ("PhoneProvider",))

    # --- Skill registries ---
    try:
        from modules.models import SkillRegistry  # type: ignore
        for r in db.query(SkillRegistry).all():
            e = add(str(r.slug), str(getattr(r, "name", None) or r.slug), "registry")
            e["configured"] = bool(getattr(r, "is_active", False))
            if e["configured"] and "config" not in e["sources"]:
                e["sources"].append("config")
    except Exception:
        logger.debug("integrations-audit: registry catalog unavailable", exc_info=True)

    # --- Federation (singleton) ---
    try:
        from modules.models import FederationConfig  # type: ignore
        fc = db.query(FederationConfig).filter(FederationConfig.is_active == True).first()  # noqa: E712
        e = add("federation", "Federation (ActivityPub / A2A)", "federation")
        if fc is not None:
            e["configured"] = bool(getattr(fc, "federation_enabled", False))
            if e["configured"]:
                e["sources"].append("config")
    except Exception:
        logger.debug("integrations-audit: federation catalog unavailable", exc_info=True)

    # --- External agents (provisioned access rows) ---
    try:
        from modules.models import ExternalAgentAccess  # type: ignore
        now = datetime.now(timezone.utc)
        rows = db.query(ExternalAgentAccess).all()
        active = 0
        for r in rows:
            exp = getattr(r, "expires_at", None)
            revoked = bool(getattr(r, "revoked", False) or getattr(r, "is_revoked", False))
            if revoked:
                continue
            if exp is not None and exp.tzinfo is not None and exp < now:
                continue
            active += 1
        e = add("external_agents", "External agent access", "agents")
        e["configured"] = active > 0
        e["calls_7d"] = 0  # usage for these is tracked elsewhere; presence is the signal
        e["_active_count"] = active
        if active > 0:
            e["sources"].append("db")
            e["label"] = f"External agent access ({active} active)"
    except Exception:
        logger.debug("integrations-audit: external-agents catalog unavailable", exc_info=True)

    # --- SSO / OAuth login providers (Google / Microsoft / Apple) ---
    try:
        from modules.models import OAuthProviderConfig  # type: ignore
        for r in db.query(OAuthProviderConfig).all():
            e = add(str(r.provider_name), str(r.provider_name).title(), "sso")
            if bool(getattr(r, "is_active", False)) and bool(getattr(r, "client_id", None)):
                e["configured"] = True
                if "db" not in e["sources"]:
                    e["sources"].append("db")
    except Exception:
        logger.debug("integrations-audit: sso catalog unavailable", exc_info=True)

    # --- Payments (Stripe) — env-gated, no secret exposed ---
    try:
        e = add("stripe", "Stripe", "payments")
        if (os.getenv("STRIPE_SECRET_KEY") or "").strip():
            e["configured"] = True
            e["sources"].append("env")
    except Exception:
        logger.debug("integrations-audit: stripe catalog unavailable", exc_info=True)

    # Drop catalog-only entries with no implementation yet, so nothing reads as a
    # functional/connectable integration when it isn't (launch contract:
    # "toggleable and functional, or not visible").
    for ck in list(cat):
        if cat[ck].get("key") in _NOT_IMPLEMENTED:
            del cat[ck]

    return cat


def _add_available_types(add) -> None:
    """Enumerate KNOWN provider types per domain from the platform's own provider
    factories, so the audit lists what CAN be integrated — not only what's
    already configured. Each factory is guarded independently; a missing module
    just skips that domain. Labels/keys only — no secrets."""
    def _title(name: str) -> str:
        return str(name).replace("_", " ").title()

    # Communication channels (Slack / Discord / Teams) — dict{name: {display_name}}
    try:
        from modules.communication_providers.factory import list_available_providers as _cp
        for name, info in (_cp() or {}).items():
            add(str(name), str((info or {}).get("display_name") or _title(name)), "comms")
    except Exception:
        logger.debug("integrations-audit: communication types unavailable", exc_info=True)

    # Messaging channels (Telegram / WhatsApp / RCS) — list[name]
    try:
        from modules.messaging_providers.factory import MessagingProviderFactory
        for name in (MessagingProviderFactory.get_registered() or []):
            add(str(name), _MESSAGING_LABELS.get(str(name), _title(name)), "messaging")
    except Exception:
        logger.debug("integrations-audit: messaging types unavailable", exc_info=True)

    # Calendar (Google / Outlook / CalDAV) — dict{name: {display_name}}
    try:
        from modules.calendar_providers.factory import list_available_providers as _cal
        for name, info in (_cal() or {}).items():
            add(str(name), str((info or {}).get("display_name") or _title(name)), "calendar")
    except Exception:
        logger.debug("integrations-audit: calendar types unavailable", exc_info=True)

    # Project / issue trackers (Linear / Jira / GitHub Issues / internal) — dict{name: {display_name}}
    try:
        from modules.project_providers.factory import list_available_providers as _pp
        for name, info in (_pp() or {}).items():
            add(str(name), str((info or {}).get("display_name") or _title(name)), "project")
    except Exception:
        logger.debug("integrations-audit: project types unavailable", exc_info=True)

    # Email (SMTP / SendGrid / SES / Mailgun / Postmark / Gmail / Outlook) — list[name]
    try:
        from modules.email_providers.factory import EmailProviderFactory
        for name in (EmailProviderFactory.get_available_providers() or []):
            add(str(name), _EMAIL_LABELS.get(str(name), _title(name)), "email")
    except Exception:
        logger.debug("integrations-audit: email types unavailable", exc_info=True)

    # Object storage (local / MinIO / S3 / GCS / Azure) — list[name]
    try:
        from modules.storage.factory import StorageProviderFactory
        for name in (StorageProviderFactory.get_all_providers() or []):
            add(str(name), _STORAGE_LABELS.get(str(name), _title(name)), "storage")
    except Exception:
        logger.debug("integrations-audit: storage types unavailable", exc_info=True)

    # Outbound social publishing (Mastodon / X / LinkedIn / ...) — dict{name: {display_name}}
    try:
        from modules.social_publishing.factory import list_available_social_providers as _sp
        for name, info in (_sp() or {}).items():
            add(str(name), str((info or {}).get("display_name") or _title(name)), "social")
    except Exception:
        logger.debug("integrations-audit: social types unavailable", exc_info=True)


def _add_table_domain(db: Session, add, domain: str, name_col: str, model_names) -> None:
    """Add rows from a provider table (email/comms/storage) as configured
    integrations. Reports only provider_name + is_active/is_default — never the
    connection JSONB."""
    try:
        model = None
        import modules.models as M
        for mn in model_names:
            model = getattr(M, mn, None)
            if model is not None:
                break
        if model is None:
            return
        seen: Dict[str, bool] = {}
        for row in db.query(model).all():
            pname = getattr(row, name_col, None)
            if not pname:
                continue
            e = add(str(pname), str(pname).replace("_", " ").title(), domain)
            active = bool(getattr(row, "is_active", False))
            # A provider is "configured" if any of its rows is active.
            if active:
                e["configured"] = True
                if "db" not in e["sources"]:
                    e["sources"].append("db")
            seen[str(pname)] = True
    except Exception:
        logger.debug("integrations-audit: %s table unavailable", domain, exc_info=True)


def _apply_credentials(db: Session, cat: Dict[str, Dict[str, Any]]) -> None:
    """Mark api-key-backed providers (LLM + search) configured, recording the
    layer: 'db' (unified secret store) and/or 'env' (env fallback)."""
    configured_names = set()
    try:
        from modules.services.credential_service import UnifiedCredentialService
        svc = UnifiedCredentialService(db, ADMIN_ECOSYSTEM_ID)
        for row in (svc.list_configured_providers(include_cascaded=True) or []):
            nm = row.get("provider") if isinstance(row, dict) else None
            if nm:
                configured_names.add(str(nm).lower())
    except Exception:
        logger.debug("integrations-audit: credential enumeration unavailable", exc_info=True)

    for e in cat.values():
        if e["domain"] not in ("llm", "search"):
            continue
        if e["key"].lower() in configured_names:
            e["configured"] = True
            if "db" not in e["sources"]:
                e["sources"].append("db")
        env_name = e.get("_api_key_env")
        if env_name and (os.getenv(str(env_name)) or "").strip():
            e["configured"] = True
            if "env" not in e["sources"]:
                e["sources"].append("env")


def _apply_usage(db: Session, cat: Dict[str, Dict[str, Any]], cost_visible: bool) -> None:
    """7-day per-provider usage from unified_cost_records + error rate from
    provider_call_attempts. Providers seen in usage but absent from the catalog
    are added as llm entries (they're inference-cost rows)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)

    # index catalog by lowercase provider key for matching
    by_key: Dict[str, Dict[str, Any]] = {}
    for e in cat.values():
        by_key.setdefault(e["key"].lower(), e)

    try:
        from modules.models import UnifiedCostRecord
        rows = (
            db.query(
                UnifiedCostRecord.provider,
                func.count(UnifiedCostRecord.id).label("calls"),
                func.coalesce(func.sum(UnifiedCostRecord.cost_usd), 0).label("cost"),
                func.coalesce(func.sum(UnifiedCostRecord.total_tokens), 0).label("tokens"),
                func.max(UnifiedCostRecord.created_at).label("last_used"),
            )
            .filter(UnifiedCostRecord.created_at >= cutoff, UnifiedCostRecord.provider.isnot(None))
            .group_by(UnifiedCostRecord.provider)
            .all()
        )
        for r in rows:
            key = str(r.provider).lower()
            e = by_key.get(key)
            if e is None:
                e = _entry(str(r.provider), str(r.provider).title(), "llm")
                cat[f"llm:{r.provider}"] = e
                by_key[key] = e
            e["calls_7d"] = int(r.calls or 0)
            e["tokens_7d"] = int(r.tokens or 0)
            e["cost_7d_usd"] = round(float(r.cost or 0), 6) if cost_visible else 0.0
            e["last_used"] = r.last_used.isoformat() if r.last_used else None
            # Usage implies a working credential even if the store enumeration missed it.
            if e["calls_7d"] > 0:
                e["configured"] = True
    except Exception:
        logger.debug("integrations-audit: usage aggregation unavailable", exc_info=True)

    try:
        from modules.models import ProviderCallAttempt
        rows = (
            db.query(
                ProviderCallAttempt.provider,
                func.sum(case((ProviderCallAttempt.status == "failed", 1), else_=0)).label("failed"),
            )
            .filter(ProviderCallAttempt.created_at >= cutoff, ProviderCallAttempt.provider.isnot(None))
            .group_by(ProviderCallAttempt.provider)
            .all()
        )
        for r in rows:
            e = by_key.get(str(r.provider).lower())
            if e is not None:
                e["errors_7d"] = int(r.failed or 0)
    except Exception:
        logger.debug("integrations-audit: error aggregation unavailable", exc_info=True)


def _apply_health(db: Session, cat: Dict[str, Dict[str, Any]]) -> None:
    """Attach circuit-breaker state per provider. A non-closed breaker is the
    highest-signal health flag (the openrouter-402 incident would surface here
    first). Platform-wide breaker rows (ecosystem_id null) win over scoped."""
    by_key: Dict[str, Dict[str, Any]] = {}
    for e in cat.values():
        by_key.setdefault(e["key"].lower(), e)
    try:
        from modules.models import ProviderCircuitBreaker
        for b in db.query(ProviderCircuitBreaker).all():
            state = str(getattr(b, "state", "") or "").lower()
            if not state or state == "closed":
                continue
            e = by_key.get(str(getattr(b, "provider", "") or "").lower())
            if e is None:
                continue
            # Prefer a platform-wide (unscoped) breaker over an ecosystem one.
            if e["breaker"] is None or getattr(b, "ecosystem_id", None) is None:
                e["breaker"] = state
                e["degraded"] = True
    except Exception:
        logger.debug("integrations-audit: breaker state unavailable", exc_info=True)


def _build_payload(db: Session) -> Dict[str, Any]:
    cost_visible = _cost_visible(db)
    cat = _build_catalog(db)
    _apply_credentials(db, cat)
    _apply_usage(db, cat, cost_visible)
    _apply_health(db, cat)

    # Strip private helper keys before serialization.
    integrations: List[Dict[str, Any]] = []
    for e in cat.values():
        clean = {k: v for k, v in e.items() if not k.startswith("_")}
        integrations.append(clean)

    # Stable order: domain, then unconfigured last within a domain, then name.
    domain_order = {d: i for i, d in enumerate(
        ["llm", "search", "voice", "video", "email", "messaging", "comms", "phone",
         "calendar", "project", "storage", "social", "sso", "payments", "registry",
         "federation", "agents", "other"]
    )}
    integrations.sort(key=lambda e: (
        domain_order.get(e["domain"], 99),
        0 if e["configured"] else 1,
        e["label"].lower(),
    ))

    posture = None
    try:
        admin = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
        if admin and isinstance(admin.settings, dict):
            posture = admin.settings.get("install_posture")
    except Exception:
        pass

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "install_posture": posture,
        "cost_visible": cost_visible,
        "integrations": integrations,
    }


@router.get("/integrations-audit")
async def get_integrations_audit(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """Scrubbed audit of every integration: configured-state + layer, 7-day
    usage, and circuit-breaker health. Booleans/counts only — no secrets."""
    await rate_limit_public_endpoint(
        request,
        resource_type="platform_status",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    try:
        ttl_seconds = int(float((os.getenv("PUBLIC_STATUS_CACHE_SECONDS") or "").strip() or "30"))
    except Exception:
        ttl_seconds = 30

    now_ts = time.time()
    cached = _AUDIT_CACHE.get("payload")
    if cached and (now_ts - float(_AUDIT_CACHE.get("ts") or 0.0)) < max(1, ttl_seconds):
        etag = _AUDIT_CACHE.get("etag") or _hash_etag(cached)
        inm = (request.headers.get("if-none-match") or "").strip().strip('"')
        response.headers["Cache-Control"] = f"public, max-age={ttl_seconds}"
        response.headers["ETag"] = f"\"{etag}\""
        if inm and inm == etag:
            response.status_code = 304
            return {}
        return cached

    try:
        payload = _build_payload(db)
    except Exception:
        logger.warning("integrations-audit build failed", exc_info=True)
        return {"generated_at": datetime.now(timezone.utc).isoformat(), "integrations": [], "error": GENERIC_PUBLIC_ERROR}

    etag = _hash_etag(payload)
    _AUDIT_CACHE["ts"] = now_ts
    _AUDIT_CACHE["etag"] = etag
    _AUDIT_CACHE["payload"] = payload
    response.headers["Cache-Control"] = f"public, max-age={ttl_seconds}"
    response.headers["ETag"] = f"\"{etag}\""
    return payload
