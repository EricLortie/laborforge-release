"""Wire messaging providers into the Phase 0 DLQ drain.

The drain task in :mod:`modules.tasks.comms_tasks` looks up a per-channel
retry handler by channel name. Each handler receives a :class:`DLQEntry`
and returns True on successful retry.

This module registers handlers for every messaging channel that ships in
Phase 1. Importing it once during app startup is enough — the
``register_retry_handler`` calls live at module top-level.

Health-check handlers are registered the same way: they receive a
:class:`CommsProviderInstance` row and re-run the validator, returning
the resulting state string.
"""

from __future__ import annotations

import logging
from typing import Optional

from modules.comms.reliability import DLQEntry
from modules.comms.validation import (
    ProviderValidator,
    ValidationContext,
)
from modules.database import SessionLocal
from modules.messaging_providers import get_messaging_provider
from modules.messaging_providers.base import MediaAttachment, TemplateSpec
from modules.models import CommsProviderInstance
from modules.tasks.comms_tasks import (
    register_health_check_handler,
    register_retry_handler,
)

logger = logging.getLogger(__name__)


# ============================================================================
# Universal retry handler — works for any messaging provider that follows
# the BaseMessagingProvider contract.
# ============================================================================


async def _messaging_retry_handler(entry: DLQEntry) -> bool:
    """Retry one messaging DLQ entry.

    Re-instantiates the provider, reconstructs the original send args
    from the JSONB payload, and re-runs ``send_message``. Idempotency
    is the caller's responsibility — the original idempotency_key is
    reused so providers that dedupe on the wire (Twilio Messaging Service
    sids, etc.) don't create duplicate sends.
    """
    db = SessionLocal()
    try:
        try:
            provider = get_messaging_provider(
                name=entry.provider_name,
                ecosystem_id=entry.ecosystem_id,
                db=db,
            )
        except Exception as exc:
            logger.error(
                "[COMMS_DLQ] cannot instantiate %s for retry: %s",
                entry.provider_name, exc,
            )
            return False

        payload = entry.payload or {}
        media_urls = payload.get("media_urls") or []
        media = [
            MediaAttachment(kind="image", mime_type="image/jpeg", url=u)
            for u in media_urls if u
        ]
        template = None
        if payload.get("template_name"):
            template = TemplateSpec(
                name=payload["template_name"],
                variables=dict(payload.get("template_variables") or {}),
            )
        result = await provider.send_message(
            to=payload.get("to") or "",
            body=payload.get("body"),
            idempotency_key=entry.idempotency_key,
            media=media or None,
            template=template,
            in_reply_to=payload.get("in_reply_to"),
        )
        return bool(getattr(result, "success", False))
    finally:
        db.close()


# ============================================================================
# Universal health-check handler — re-runs ProviderValidator
# ============================================================================


async def _messaging_health_handler(inst: CommsProviderInstance) -> str:
    """Re-run the 4-step validator and return the new state string.

    The drain caller updates ``inst.state`` from the returned value.
    Failures inside the validator collapse to ``unreachable``.
    """
    db = SessionLocal()
    try:
        try:
            provider = get_messaging_provider(
                name=str(inst.provider_name),
                ecosystem_id=int(inst.ecosystem_id),
                db=db,
            )
        except Exception as exc:
            inst.last_error = str(exc)
            inst.state = "unreachable"
            return inst.state

        from modules.services.messaging_provider_runtime import hydrate_messaging_secrets
        ctx = ValidationContext(
            ecosystem_id=int(inst.ecosystem_id),
            channel=str(inst.channel),
            provider_name=str(inst.provider_name),
            secrets=hydrate_messaging_secrets(
                db,
                int(inst.ecosystem_id),
                provider_name=str(inst.provider_name),
                secrets_ref=str(inst.secrets_ref or ""),
                config=inst.config,
            ),
        )
        status = await ProviderValidator().validate(provider=provider, context=ctx)
        inst.state = status.state.value
        inst.available_capabilities = sorted(status.available_capabilities)
        inst.declared_capabilities = sorted(status.declared_capabilities)
        inst.last_health_check = status.last_check
        inst.last_error = status.last_error
        inst.last_latency_ms = status.latency_ms
        return inst.state
    finally:
        db.close()


# ============================================================================
# Channel registration
# ============================================================================


# Every Phase 1 messaging channel gets the same handlers — the contract
# is uniform, so the indirection lives in get_messaging_provider rather
# than per-channel handler classes.
def _register_all() -> None:
    for channel in ("whatsapp", "telegram", "signal", "rcs", "imessage"):
        register_retry_handler(channel, _messaging_retry_handler)
        register_health_check_handler(channel, _messaging_health_handler)


_register_all()
