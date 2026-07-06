"""
Email-specific lifecycle hooks + non-CRUD endpoint handlers.

Wired in by
``imports/packages/platform/system/provider_kinds/email.yaml`` as the
kind's ``oauth_status_resolver``, lifecycle hooks, custom serializer,
and ``extra_endpoints``.

Email is the hardest of the four hand-rolled kinds:

- ``STRICT_ADMIN_ROLE`` admin policy (other 3 use ``LAX_MEMBERSHIP``).
  Resolves T1.2b from the original slop plan — every caller now goes
  through the factory's canonical 3-arg helper.
- Hardened sensitive-field policy: 16-element allowlist plus suffix
  matching on ``_password`` / ``_secret`` / ``_token`` / ``_api_key``.
  Resolves T1.2c — email's broader policy is now expressed declaratively
  in the kind YAML via the ``SensitiveFieldPolicy`` dataclass instead of
  being hand-rolled per router.
- Watch subscriptions for inbound IMAP / Gmail / Outlook (similar shape
  to calendar's watch handling).
- ``inbound_config`` masking applied in addition to ``provider_config``.
- Custom datetime → isoformat string serialization for OAuth + watch
  fields the schema declares as ``str`` rather than ``datetime``.
- Cannot-delete-only-provider guard (raised from ``on_delete`` hook).
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import AdminPolicy
from modules.api._provider_kinds.policy_helpers import (
    mask_sensitive_config,
    require_admin_or_superuser,
)
from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.api.email_schemas import (
    EmailProviderStats,
    TestEmailRequest,
)
from modules.database import get_db
from modules.models import EmailProvider as EmailProviderModel, User
from modules.services.watch_subscription_service import WatchSubscriptionService

logger = logging.getLogger(__name__)


# Email's sensitive-field policy expressed once, reused in the
# serializer for inbound_config and in the YAML (via the kind config).
_EMAIL_SENSITIVE_FIELDS = frozenset(
    {
        # Outbound (SMTP / API-shaped providers)
        "smtp_password",
        "api_key",
        "sendgrid_api_key",
        "aws_secret_key",
        "aws_secret_access_key",
        "mailgun_api_key",
        "postmark_server_token",
        "secret",
        "client_secret",
        # Inbound (IMAP) — keep the comment from the original hardening
        # commit so the threat model stays visible at the site of the fix.
        # These were missing from the original list, which meant
        # GET /api/email-providers leaked plaintext IMAP app-passwords
        # to any ecosystem admin.
        "imap_password",
        "app_password",
        "password",
        # OAuth refresh / access tokens that occasionally end up in
        # config blobs alongside other settings; better to over-redact
        # than miss one.
        "refresh_token",
        "access_token",
        "bearer_token",
    }
)


from modules.api._provider_kinds.kind_config import SensitiveFieldPolicy

_INBOUND_SENSITIVE_POLICY = SensitiveFieldPolicy(
    allowlist=_EMAIL_SENSITIVE_FIELDS,
    suffix_match=("_password", "_secret", "_token", "_api_key"),
)


# ──────────────────────────────────────────────────────────────────────
# OAuth status resolver
# ──────────────────────────────────────────────────────────────────────


def resolve_oauth_status(
    provider_name,  # noqa: ANN001
    provider_config,  # noqa: ANN001
    current_status,  # noqa: ANN001
) -> str:
    """``get_oauth_config`` lookup picks ``needs_auth`` for providers
    that have an OAuth dance, ``not_required`` otherwise (SMTP/API).

    Byte-equal to the legacy create-endpoint logic:
        oauth_status = "needs_auth" if get_oauth_config(payload.provider_name) else "not_required"
    """
    from modules.services.integration_oauth_service import get_oauth_config

    if get_oauth_config(provider_name or ""):
        return "needs_auth"
    return "not_required"


def _get_provider_capabilities(provider_name: str) -> Dict[str, Any]:
    """Best-effort capability discovery from provider classes."""
    from modules.email_providers.factory import EmailProviderFactory

    try:
        provider = EmailProviderFactory.get_provider(provider_name, {})
        return provider.get_capabilities()
    except Exception:  # noqa: BLE001
        return {}


# ──────────────────────────────────────────────────────────────────────
# Lifecycle hooks
# ──────────────────────────────────────────────────────────────────────


def sync_provider_watch(provider: EmailProviderModel, db: Session) -> None:
    """Ensure the email provider's watch subscription is fresh.

    Byte-equal to the legacy ``_sync_provider_watch``. Called from
    on_list / on_create / on_update / on_oauth_disconnect hooks AND
    from the inline handlers (set-default, oauth-callback flows do
    additional work but always sync the watch afterwards).
    """
    try:
        WatchSubscriptionService(
            db, provider.ecosystem_id
        ).ensure_email_provider_watch(provider)
        db.flush()
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to sync email provider watch for provider %s: %s",
            provider.id,
            exc,
        )


def pre_create_email_provider(
    provider: EmailProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """Derive display_name + capabilities at create time."""
    if not getattr(provider, "display_name", None):
        provider.display_name = provider.provider_name.replace("_", " ").title()

    if not getattr(provider, "capabilities", None):
        provider.capabilities = _get_provider_capabilities(provider.provider_name)


def pre_update_email_provider(
    provider: EmailProviderModel,
    payload,  # noqa: ANN001
    db: Session,
) -> None:
    """If provider_name changed, recompute display_name + capabilities
    + oauth_status (mirrors legacy update)."""
    if getattr(payload, "provider_name", None) is not None:
        from modules.services.integration_oauth_service import get_oauth_config

        provider.display_name = payload.provider_name.replace("_", " ").title()
        provider.capabilities = _get_provider_capabilities(payload.provider_name)
        provider.oauth_status = (
            "needs_auth" if get_oauth_config(payload.provider_name) else "not_required"
        )


def on_delete_email_provider(
    provider: EmailProviderModel,
    db: Session,
) -> None:
    """Pre-delete: refuse to delete the only provider, then tear down
    the watch subscription.

    The "cannot delete the only email provider" guard is unique to
    email — the legacy delete endpoint raises 400 if the ecosystem
    would be left with zero providers. The hook fires before the
    factory's delete, so raising HTTPException here aborts cleanly.
    """
    provider_count = (
        db.query(EmailProviderModel)
        .filter(EmailProviderModel.ecosystem_id == provider.ecosystem_id)
        .count()
    )
    if provider_count == 1:
        raise HTTPException(
            status_code=400,
            detail=(
                "Cannot delete the only email provider. "
                "Add another provider first."
            ),
        )

    try:
        WatchSubscriptionService(
            db, provider.ecosystem_id
        ).delete_watch_for_provider(
            "email", provider.provider_name, int(provider.id)
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed to delete email provider watch for provider %s: %s",
            provider.id,
            exc,
        )


def on_oauth_disconnect_email_provider(
    provider: EmailProviderModel,
    db: Session,
) -> None:
    """Sync the watch state after OAuth disconnect."""
    sync_provider_watch(provider, db)


# ──────────────────────────────────────────────────────────────────────
# Custom serializer
# ──────────────────────────────────────────────────────────────────────


def _iso_or_none(value):  # noqa: ANN001
    return value.isoformat() if value else None


def serialize_email_extras(
    provider: EmailProviderModel,
    db: Session,
    ecosystem_id: int,
) -> Dict[str, Any]:
    """Roll up watch subscription + isoformat-stringify the OAuth /
    watch / created/updated fields the schema declares as ``str``.

    The factory's improved standard serializer (factory.py:_serialize)
    handles None-vs-default for fields with defaults, so the only
    overrides needed here are:
    - The watch-rollup fields (not on the ORM at all).
    - The isoformat-stringification of datetime fields the schema
      types as ``str``.
    - inbound_config masking (the standard serializer only masks
      provider_config).
    - oauth_scopes / capabilities fallback to empty if None on ORM.
    """
    watch_service = WatchSubscriptionService(db, ecosystem_id)
    watch = watch_service.get_watch_for_provider(
        "email", provider.provider_name, int(provider.id)
    )
    watch_delivery_count = (
        len([d for d in (watch.deliveries or []) if d.is_active]) if watch else 0
    )
    watch_event_count = len(watch.inbound_events or []) if watch else 0

    extras: Dict[str, Any] = {
        # OAuth datetime fields → ISO strings (schema declares as str).
        "oauth_connected_at": _iso_or_none(provider.oauth_connected_at),
        "oauth_expires_at": _iso_or_none(provider.oauth_expires_at),
        "oauth_status": provider.oauth_status or "needs_auth",
        "oauth_scopes": provider.oauth_scopes or [],
        "capabilities": provider.capabilities or {},
        # Watch rollup (not on the ORM).
        "watch_id": watch.id if watch else None,
        "watch_status": watch.status if watch else "unconfigured",
        "watch_mode": watch.mode if watch else None,
        "watch_last_event_at": (
            watch.last_event_at.isoformat()
            if watch and watch.last_event_at
            else None
        ),
        "watch_last_polled_at": (
            watch.last_polled_at.isoformat()
            if watch and watch.last_polled_at
            else None
        ),
        "watch_next_sync_at": (
            watch.next_sync_at.isoformat()
            if watch and watch.next_sync_at
            else None
        ),
        "watch_lease_expires_at": (
            watch.lease_expires_at.isoformat()
            if watch and watch.lease_expires_at
            else None
        ),
        "watch_last_error": watch.last_error if watch else None,
        "watch_delivery_count": watch_delivery_count,
        "watch_event_count": watch_event_count,
        # Provider created/updated → ISO strings.
        "created_at": _iso_or_none(provider.created_at),
        "updated_at": _iso_or_none(provider.updated_at),
    }

    if provider.inbound_config:
        extras["inbound_config"] = mask_sensitive_config(
            provider.inbound_config, _INBOUND_SENSITIVE_POLICY
        )

    return extras


# ──────────────────────────────────────────────────────────────────────
# Helpers for the extra-endpoint handlers
# ──────────────────────────────────────────────────────────────────────


def _enforce_policy(user: User, ecosystem_id: int, db: Session) -> None:
    require_admin_or_superuser(
        user=user,
        ecosystem_id=ecosystem_id,
        db=db,
        policy=AdminPolicy.STRICT_ADMIN_ROLE,
        detail_strict="Only ecosystem administrators can manage email providers",
    )


def _get_provider_or_404(
    provider_id: int, ecosystem_id: int, db: Session
) -> EmailProviderModel:
    provider = (
        db.query(EmailProviderModel)
        .filter(
            EmailProviderModel.id == provider_id,
            EmailProviderModel.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not provider:
        raise HTTPException(status_code=404, detail="Email provider not found")
    return provider


# ──────────────────────────────────────────────────────────────────────
# Extra-endpoint handlers (referenced by email.yaml)
# ──────────────────────────────────────────────────────────────────────


async def set_default_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """``PUT /{provider_id}/default`` — set this provider as the default
    for the ecosystem.

    Distinct from ``PUT /{provider_id}`` (which can also flip is_default
    via the update payload). This endpoint takes no body and is the
    semantic action used by the admin UI's "Set as default" button.
    Returns the serialized provider after the change.
    """
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)

    existing_defaults = (
        db.query(EmailProviderModel)
        .filter(
            EmailProviderModel.ecosystem_id == ecosystem_id,
            EmailProviderModel.is_default.is_(True),
        )
        .all()
    )
    for existing in existing_defaults:
        existing.is_default = False

    provider.is_default = True
    sync_provider_watch(provider, db)
    db.commit()
    db.refresh(provider)

    logger.info(
        "Email provider set as default: %s (ID: %s)",
        provider.provider_name,
        provider_id,
    )

    # Return via the factory's serializer to preserve byte-equal envelope.
    from modules.api._provider_kinds.policy_helpers import mask_sensitive_config
    from modules.api.email_schemas import EmailProviderRead

    raw: Dict[str, Any] = {}
    for field_name, field_info in EmailProviderRead.model_fields.items():
        value = getattr(provider, field_name, None)
        if value is None and not field_info.is_required():
            continue
        raw[field_name] = value
    raw["provider_config"] = mask_sensitive_config(
        raw.get("provider_config"), _INBOUND_SENSITIVE_POLICY
    )
    raw.update(serialize_email_extras(provider, db, ecosystem_id))
    return EmailProviderRead(**raw)


async def test_email_provider(
    provider_id: int,
    test_request: TestEmailRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """``POST /{provider_id}/test`` — send a test email via this provider."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)

    if not provider.is_active:
        raise HTTPException(status_code=400, detail="Provider is not active")

    try:
        from modules.services.email_service import EmailService

        email_service = EmailService(db, ecosystem_id)
        result = await email_service.send_email(
            to=[test_request.to_email],
            subject=test_request.subject,
            body=test_request.message,
            provider_id=provider.id,
            tags=["test"],
            metadata={"test": True, "user_id": user.id},
        )

        if result.success:
            logger.info(
                "Test email sent successfully via %s to %s (provider: %s)",
                provider.provider_name,
                test_request.to_email,
                provider_id,
            )
            return {
                "success": True,
                "message": (
                    f"Test email sent successfully to {test_request.to_email}"
                ),
                "message_id": result.message_id,
                "provider": provider.provider_name,
            }
        logger.error(
            "Test email failed via %s: %s",
            provider.provider_name,
            result.error_message,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to send test email: {result.error_message}",
        )
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        logger.error("Error testing email provider %s: %s", provider_id, e)
        raise HTTPException(
            status_code=500, detail="Error sending test email"
        ) from e


async def get_provider_stats(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> EmailProviderStats:
    """``GET /{provider_id}/stats`` — current daily send stats. Resets the
    counter on first read of a new day (matches legacy behavior)."""
    _enforce_policy(user, ecosystem_id, db)
    provider = _get_provider_or_404(provider_id, ecosystem_id, db)

    today = date.today()
    if provider.last_reset_date != today:
        provider.daily_sent_count = 0
        provider.last_reset_date = today
        db.commit()

    return EmailProviderStats(
        provider_name=provider.provider_name,
        is_active=provider.is_active,
        is_default=provider.is_default,
        daily_limit=provider.daily_limit,
        daily_sent=provider.daily_sent_count,
        daily_remaining=(
            provider.daily_limit - provider.daily_sent_count
            if provider.daily_limit
            else None
        ),
    )


async def get_available_provider_types(
    _user: User = Depends(current_active_user),
):
    """Static listing of provider types supported by the email factory."""
    from modules.email_providers.factory import EmailProviderFactory

    available = EmailProviderFactory.get_available_providers()

    provider_info = {
        "smtp": {
            "name": "SMTP",
            "description": (
                "Standard SMTP server "
                "(works with Gmail, Office365, or any SMTP server)"
            ),
            "config_fields": [
                "smtp_host",
                "smtp_port",
                "smtp_user",
                "smtp_password",
                "use_tls",
                "from_address",
                "from_name",
            ],
        },
        "sendgrid": {
            "name": "SendGrid",
            "description": "SendGrid email service",
            "config_fields": ["sendgrid_api_key", "from_address", "from_name"],
        },
        "aws_ses": {
            "name": "AWS SES",
            "description": "Amazon Simple Email Service",
            "config_fields": [
                "aws_region",
                "aws_access_key",
                "aws_secret_key",
                "from_address",
            ],
        },
        "mailgun": {
            "name": "Mailgun",
            "description": "Mailgun email service",
            "config_fields": [
                "mailgun_api_key",
                "mailgun_domain",
                "from_address",
            ],
        },
        "postmark": {
            "name": "Postmark",
            "description": "Postmark email service",
            "config_fields": ["postmark_api_key", "from_address"],
        },
        "google_mail": {
            "name": "Google Mail",
            "description": (
                "First-class Gmail OAuth provider with send and inbox polling"
            ),
            "config_fields": ["from_name", "polling_interval"],
        },
        "microsoft_mail": {
            "name": "Microsoft Mail",
            "description": (
                "First-class Microsoft Graph mail provider with send "
                "and inbox polling"
            ),
            "config_fields": ["from_name", "polling_interval"],
        },
    }

    result = []
    for provider_type in available:
        info = provider_info.get(
            provider_type,
            {
                "name": provider_type.upper(),
                "description": f"{provider_type} email provider",
                "config_fields": [],
            },
        )
        result.append({"type": provider_type, **info, "available": True})
    return {"providers": result}


async def verify_email_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """``POST /{provider_id}/verify`` — verify a non-OAuth provider's
    connection.

    Always returns 200 on a completed verification, even when the
    verification fails — a failed connection is a successful test that
    returned a negative result. HTTP errors are reserved for malformed
    requests (missing provider, wrong ecosystem, no permission).
    """
    _enforce_policy(user, ecosystem_id, db)

    from modules.services.provider_verification_service import (
        ProviderNotFound,
        ProviderVerificationService,
        ProviderWrongEcosystem,
    )

    svc = ProviderVerificationService(db, ecosystem_id=ecosystem_id)
    try:
        result = svc.verify_email_provider(provider_id=provider_id)
    except ProviderNotFound as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except ProviderWrongEcosystem as e:
        # 403 because the provider exists; the ecosystem doesn't have
        # access. Distinguishes from a 404 missing-row case.
        raise HTTPException(status_code=403, detail=str(e)) from e

    return {
        "provider_id": result.provider_id,
        "verification_status": result.status,
        "verification_error": result.error,
        "verification_last_checked_at": result.checked_at_iso,
        "detail": result.detail,
    }
