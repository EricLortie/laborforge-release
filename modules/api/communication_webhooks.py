"""
Communication Webhooks API

Universal webhook endpoint for receiving inbound chat events from communication providers.
"""

import json
import logging
from typing import Optional, Dict, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from modules.communication_providers.base import InboundCommunicationMessage
from modules.database import get_db, SessionLocal
from modules.models import CommunicationProvider
from modules.communication_providers.factory import get_communication_client
from modules.services.inbound_communication_service import InboundCommunicationService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks/communication", tags=["communication_webhooks"])


# Discord interaction types that must be ack'd within 3 seconds. PING
# (type 1) is handled inline as a static PONG and doesn't qualify.
# APPLICATION_COMMAND (2), MESSAGE_COMPONENT (3) and MODAL_SUBMIT (5)
# all originate from a user gesture that Discord renders as "thinking…"
# until we either ack with a deferred response or send the real one.
# AUTOCOMPLETE (4) needs a synchronous choice list — we do not produce
# autocomplete responses, so it stays on the parse-and-ignore path.
_DISCORD_DEFERRABLE_INTERACTION_TYPES = frozenset({2, 3, 5})


async def _process_inbound_in_background(
    *,
    provider_id: int,
    ecosystem_id: int,
    inbound: InboundCommunicationMessage,
) -> None:
    """Run :meth:`InboundCommunicationService.process_inbound_message`
    in a fresh DB session after the webhook response has been sent.

    Used by the Discord interaction-defer path (B-6): Discord interactions
    must be ack'd within 3 seconds, but the agent's reply usually takes
    longer than that to generate. The webhook returns ``{"type": 5}``
    immediately and this helper completes the dispatch — the agent's
    eventual reply is PATCHed back to the interaction via
    ``DiscordCommunicationProvider.send_message``, which switches to the
    interaction-webhook path when the outbound metadata carries the
    interaction_token / application_id forwarded by
    ``_trigger_agent_response``.
    """
    db = SessionLocal()
    try:
        provider = db.get(CommunicationProvider, provider_id)
        if provider is None:
            logger.warning(
                "Background dispatch: provider %s no longer exists for eco %s",
                provider_id,
                ecosystem_id,
            )
            return
        service = InboundCommunicationService(db, ecosystem_id)
        await service.process_inbound_message(provider, inbound)
    except Exception:
        logger.exception(
            "Background inbound dispatch failed for provider %s in eco %s",
            provider_id,
            ecosystem_id,
        )
    finally:
        db.close()


def _select_provider_for_payload(
    providers: list[CommunicationProvider],
    payload: Dict[str, Any],
    body: bytes,
    headers: Dict[str, str],
    ecosystem_id: int,
    db: Session,
) -> Optional[CommunicationProvider]:
    if not providers:
        return None

    if len(providers) == 1:
        return providers[0]

    # D-1: deterministic ordering for the fallback paths. The DB-insertion
    # order from the upstream query is whatever the planner picked; for
    # the rare multi-provider-per-(ecosystem, name) case we want
    # ``is_default=True`` rows to be considered first, then lowest id
    # for stability. This also tightens the signature-verify loop so a
    # forgeable signature against a non-default provider can't shadow a
    # default-provider acceptance just because it happened to come first.
    ordered_providers = sorted(
        providers,
        key=lambda p: (0 if getattr(p, "is_default", False) else 1, p.id),
    )

    workspace_id = payload.get("team_id") or payload.get("team") or payload.get("workspace_id")
    if workspace_id:
        for provider in ordered_providers:
            if (provider.provider_config or {}).get("workspace_id") == workspace_id:
                return provider

    # Fallback: verify signature against each provider and pick the first that matches.
    for provider in ordered_providers:
        try:
            client = get_communication_client(
                provider_name=provider.provider_name,
                ecosystem_id=ecosystem_id,
                db=db,
                provider_id=provider.id,
            )
            if client.verify_webhook_signature(body, headers):
                return provider
        except Exception:
            continue

    return None


@router.post("/{ecosystem_id}/{provider_name}")
async def handle_communication_webhook(
    ecosystem_id: int,
    provider_name: str,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    provider_id: Optional[int] = None,
):
    """
    Handle inbound communication webhook.

    Route: POST /api/webhooks/communication/{ecosystem_id}/{provider_name}
    Optional: ?provider_id=123 for explicit provider selection
    """
    body = await request.body()
    headers = {k: v for k, v in request.headers.items()}

    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    provider_query = db.query(CommunicationProvider).filter(
        CommunicationProvider.ecosystem_id == ecosystem_id,
        CommunicationProvider.provider_name == provider_name,
        CommunicationProvider.is_active == True,
    )
    if provider_id:
        provider_query = provider_query.filter(CommunicationProvider.id == provider_id)
    providers = provider_query.all()

    provider = _select_provider_for_payload(providers, payload, body, headers, ecosystem_id, db)
    if not provider:
        raise HTTPException(status_code=404, detail="Communication provider not configured")

    client = get_communication_client(
        provider_name=provider.provider_name,
        ecosystem_id=ecosystem_id,
        db=db,
        provider_id=provider.id,
    )

    if not client.verify_webhook_signature(body, headers):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    # Slack URL verification handshake
    if provider_name == "slack" and payload.get("type") == "url_verification":
        return {"challenge": payload.get("challenge")}

    # Discord PING/PONG handshake (interaction type 1).
    #
    # Discord sends signed PING requests during Interactions Endpoint URL
    # validation in the developer portal; the portal expects an immediate
    # ``{"type": 1}`` response. The underlying provider's
    # ``parse_inbound_event`` returns None for PING (interactions of type 1
    # are not agent-actionable), which would otherwise cause this handler
    # to reply ``{"status": "ignored"}`` — Discord rejects that and the
    # bot can never finish setup.
    #
    # Sig verification above is required first because Discord signs PING
    # too: we must not respond to forged PINGs from someone who doesn't
    # hold the app's Ed25519 key.
    #
    # See docs/plans/AGENT_SELF_INTEGRATION_PLAN.md §"Bugs and slop" B-1.
    if provider_name == "discord" and payload.get("type") == 1:
        return {"type": 1}

    # Discord interaction defer (B-6).
    #
    # APPLICATION_COMMAND (2), MESSAGE_COMPONENT (3) and MODAL_SUBMIT (5)
    # all require an ack within 3 seconds or Discord shows the user
    # "This interaction failed." Agent-driven replies routinely take
    # 10s+. We respond with ``{"type": 5}`` (DEFERRED_CHANNEL_MESSAGE_WITH_SOURCE)
    # immediately and finish the dispatch in a background task; the
    # agent's eventual reply is PATCHed back to the deferred interaction
    # webhook (handled inside ``DiscordCommunicationProvider.send_message``
    # when outbound metadata carries the interaction credentials).
    #
    # The dispatch must use a fresh DB session because FastAPI closes the
    # request-scoped session as soon as the response is sent. See
    # ``_process_inbound_in_background`` above.
    if (
        provider_name == "discord"
        and payload.get("type") in _DISCORD_DEFERRABLE_INTERACTION_TYPES
    ):
        inbound = client.parse_inbound_event(payload)
        if inbound is None:
            # Parser declined to surface this event (e.g. payload missing
            # required identifiers); still defer so Discord doesn't show
            # the "failed" UI but skip background dispatch.
            return {"type": 5}
        background_tasks.add_task(
            _process_inbound_in_background,
            provider_id=provider.id,
            ecosystem_id=ecosystem_id,
            inbound=inbound,
        )
        return {"type": 5}

    inbound = client.parse_inbound_event(payload)
    if not inbound:
        return {"status": "ignored"}

    service = InboundCommunicationService(db, ecosystem_id)
    conversation = await service.process_inbound_message(provider, inbound)

    return {
        "status": "ok",
        "conversation_id": conversation.id if conversation else None,
    }

