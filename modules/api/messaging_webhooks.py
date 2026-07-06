"""Public webhook endpoints for inbound universal-messaging providers.

One generic per-provider endpoint. The provider instance is looked up
from the path, the request signature is validated by the provider class,
the inbound payload is parsed into the canonical :class:`InboundMessage`
shape, and the opt-out service runs STOP/UNSUBSCRIBE/START detection.

Path scheme:

    POST /api/messaging/webhooks/{provider_name}/{ecosystem_id}

Provider-specific URL guessability is OK because every provider here
returns ``supports_signed_webhooks() == True`` — the router refuses to
mount any provider that doesn't.

This endpoint is the *push* inbound path — used by providers that POST to
us (Twilio WhatsApp/RCS). Telegram does NOT use it: its inbound is *pull*
(``getUpdates`` polling, see ``modules.tasks.messaging_inbound_tasks``),
which is why provisioning deletes any Telegram webhook. After signature
validation and opt-out detection, this handler hands off to
``InboundMessagingService`` — it looks up the bound agent, records the
Conversation/Message, runs the agent, and sends the reply.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from modules.comms.compliance import OptOutService
from modules.database import get_db
from modules.messaging_providers import (
    BaseMessagingProvider,
    get_messaging_provider,
)
from modules.models import CommsProviderInstance
from modules.services.inbound_messaging_service import InboundMessagingService

logger = logging.getLogger(__name__)


# Mounted under /api by runtime/api.py — keep prefix in sync with other
# external-facing routers.
router = APIRouter(prefix="/api/messaging", tags=["messaging-webhooks"])


@router.post(
    "/webhooks/{provider_name}/{ecosystem_id}",
    summary="Receive an inbound messaging webhook",
)
async def receive_inbound_webhook(
    provider_name: str,
    ecosystem_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Single endpoint for every Phase 1 messaging provider's inbound.

    Returns a small JSON body the provider's webhook UI typically ignores;
    HTTP 2xx is the actual contract for "we got it". 4xx for signature
    failures — Twilio retries on 5xx and gives up after a few attempts;
    we want signature failures to NOT trigger retries.
    """
    body = await request.body()
    headers = {k: v for k, v in request.headers.items()}

    # Load the enabled instance once — the factory reuses it (skipping a
    # redundant query) and the dispatch step below needs the same row.
    instance = (
        db.query(CommsProviderInstance)
        .filter(
            CommsProviderInstance.ecosystem_id == ecosystem_id,
            CommsProviderInstance.provider_name == provider_name,
            CommsProviderInstance.enabled.is_(True),
        )
        .first()
    )

    try:
        provider: BaseMessagingProvider = get_messaging_provider(
            name=provider_name,
            ecosystem_id=ecosystem_id,
            db=db,
            instance=instance,
        )
    except ValueError as exc:
        # Unknown provider or no enabled instance — return 404 so the
        # provider's UI shows a clear "endpoint not configured" status.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except RuntimeError as exc:
        # Provider exists but is unhealthy — return 503 so providers like
        # Twilio that retry on 5xx will retry once the validator transitions
        # the provider back to healthy.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )

    # ----- signature validation -----------------------------------------
    if not provider.supports_signed_webhooks():
        # Refuse to mount unsigned providers in this public-endpoint layer.
        # They can still send via internal API paths.
        logger.warning(
            "[MSG_WEBHOOK] refused: %s does not support signed webhooks",
            provider_name,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"provider {provider_name!r} does not support signed webhooks; "
                f"a signed-webhook provider is required for this endpoint"
            ),
        )

    if not provider.validate_webhook_signature(
        url=str(request.url), headers=headers, body=body,
    ):
        logger.warning(
            "[MSG_WEBHOOK] signature validation failed: provider=%s eco=%s",
            provider_name, ecosystem_id,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="webhook signature validation failed",
        )

    # ----- parse inbound -------------------------------------------------
    inbound = await provider.parse_inbound_webhook(headers=headers, body=body)
    if inbound is None:
        # Some webhook payloads aren't messages (callback queries, status
        # updates, etc.) — providers' parse method returns None for those.
        # 200 acks the receipt; otherwise the upstream provider will retry.
        return {"status": "ignored", "reason": "non-message update"}

    # ----- opt-out detection --------------------------------------------
    opt_out_kw, opt_in_kw = OptOutService(db).process_inbound(
        ecosystem_id=ecosystem_id,
        channel=str(provider.channel),
        from_address=inbound.from_address,
        body=inbound.body,
        inbound_message_id=inbound.provider_message_id,
    )
    db.commit()  # commit the opt-out write before agent dispatch

    # An opt-out keyword IS the message — don't dispatch to the agent.
    # Provider may have sent an auto-confirmation back; that's fine.
    if opt_out_kw or opt_in_kw:
        return {
            "status": "received",
            "channel": provider.channel,
            "provider_message_id": inbound.provider_message_id,
            "opt_out_recorded": opt_out_kw,
            "opt_in_recorded": opt_in_kw,
        }

    # ----- hand off to inbound dispatcher -------------------------------
    # The dispatcher looks up the bound agent, finds-or-creates a
    # Conversation, appends the inbound as a Message, runs the agent,
    # and sends the reply back via instrumented_send. Failures inside
    # the dispatcher are logged + surfaced as status='error' below;
    # they never raise here, so the provider doesn't redeliver.
    # ``instance`` was loaded once at the top and reused by the factory.
    if instance is None:
        # Shouldn't happen — get_messaging_provider above already
        # required this row — but defensive.
        return {
            "status": "received",
            "channel": provider.channel,
            "provider_message_id": inbound.provider_message_id,
            "dispatch": "skipped_no_provider_instance",
        }

    dispatch_result = await InboundMessagingService(
        db=db, ecosystem_id=ecosystem_id,
    ).process_inbound(
        provider_instance=instance,
        inbound=inbound,
    )

    return {
        "status": "received",
        "channel": provider.channel,
        "provider_message_id": inbound.provider_message_id,
        "opt_out_recorded": opt_out_kw,
        "opt_in_recorded": opt_in_kw,
        "dispatch": dispatch_result,
    }
