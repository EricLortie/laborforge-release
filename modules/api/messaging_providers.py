"""
Messaging Providers API — config surface for outbound agent→human channels.

This is the missing config layer for the Phase 0/1 messaging stack. Provider
*code* (Telegram, Twilio WhatsApp/RCS) and the agent-facing ``send_message``
MCP tool already exist and read the ``comms_provider_instances`` table — but
nothing wrote that table, so no channel could ever be turned on. This router
lets an ecosystem admin create / validate / test / delete a messaging
provider, mirroring the established email/phone/communication settings
paradigm.

Design (see docs/architecture/EXTERNAL_COMMS_*.md):
- Backed directly by ``CommsProviderInstance`` (single source of truth: the
  same row the send path reads). No new table, no migration.
- On create/update we instantiate the provider class directly and run the
  4-step ``ProviderValidator`` *before* flipping ``is_active`` — the factory's
  ``get_messaging_provider`` gates on ``enabled=True``, so it can't validate a
  not-yet-live row.
- Secrets (bot tokens, API keys) live in ``config`` and are masked on read.
- Admin-only (``STRICT_ADMIN_ROLE``), matching the email kind.

Multi-provider ready: ``_SUPPORTED_CHANNELS`` is the catalog the UI renders;
Telegram is launch-ready, the Twilio channels slot in as their config fields
are filled out.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.api._provider_kinds.kind_config import AdminPolicy, SensitiveFieldPolicy
from modules.api._provider_kinds.policy_helpers import (
    mask_sensitive_config,
    require_admin_or_superuser,
)
from modules.api.agents import get_current_ecosystem_id
from modules.api.auth import current_active_user
from modules.api.messaging_schemas import (
    DetectRecipientResponse,
    MessagingChannelType,
    MessagingChannelTypesResponse,
    MessagingProviderCreate,
    MessagingProviderRead,
    MessagingProviderUpdate,
    TestMessagingRequest,
    TestMessagingResponse,
)
from modules.comms.validation import ProviderValidator, ValidationContext
from modules.database import get_db
from modules.messaging_providers.factory import MessagingProviderFactory
from modules.models import Agent, AgentMessagingBinding, CommsProviderInstance, User
from modules.services.messaging_provider_runtime import (
    delete_messaging_secrets,
    hydrate_messaging_secrets,
    persist_messaging_secrets,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/messaging-providers", tags=["messaging-providers"])


# ---------------------------------------------------------------------------
# Channel catalog — what the UI offers + what create() accepts.
# Telegram is the launch provider; others ship as their config is filled in.
# ---------------------------------------------------------------------------

_SUPPORTED_CHANNELS: Dict[str, Dict[str, Any]] = {
    "telegram": {
        "provider_name": "telegram",
        "display_name": "Telegram",
        "description": (
            "Free bot messaging via the Telegram Bot API. No carrier, SIM, or "
            "approval needed — create a bot with @BotFather and paste its token."
        ),
        "config_fields": [
            {
                "key": "telegram_bot_token",
                "label": "Bot token",
                "type": "password",
                "required": True,
                "help": "From @BotFather — looks like 123456789:ABCdef...",
            },
        ],
        "recipient_label": "Telegram chat ID",
        "supports_detect_recipient": True,
        "available": True,
    },
    "whatsapp": {
        "provider_name": "twilio_whatsapp",
        "display_name": "WhatsApp (Twilio)",
        "description": (
            "WhatsApp via Twilio. Free-form within a 24h window; templates "
            "(separate approval) for cold messages."
        ),
        "config_fields": [
            {"key": "twilio_account_sid", "label": "Account SID", "type": "text", "required": True},
            {"key": "twilio_auth_token", "label": "Auth token", "type": "password", "required": True},
            {"key": "twilio_whatsapp_number", "label": "WhatsApp sender (whatsapp:+…)", "type": "text", "required": True},
        ],
        "recipient_label": "WhatsApp number (whatsapp:+…)",
        "supports_detect_recipient": False,
        "available": True,
    },
    "rcs": {
        "provider_name": "twilio_rcs",
        "display_name": "RCS (Twilio)",
        "description": "Rich Android messaging via Twilio RCS. Requires a registered RCS sender.",
        "config_fields": [
            {"key": "twilio_account_sid", "label": "Account SID", "type": "text", "required": True},
            {"key": "twilio_auth_token", "label": "Auth token", "type": "password", "required": True},
            {"key": "twilio_messaging_service_sid", "label": "Messaging Service SID", "type": "text", "required": True},
        ],
        "recipient_label": "Phone number (+E.164)",
        "supports_detect_recipient": False,
        "available": True,
    },
}

# Secrets to redact on read. Allowlist covers the known credential keys;
# suffix matching catches anything new (…_token / …_secret / …_key / …_sid).
_MASK_POLICY = SensitiveFieldPolicy(
    allowlist=frozenset(
        {
            "telegram_bot_token",
            "twilio_auth_token",
            "twilio_account_sid",
            "twilio_messaging_service_sid",
            "auth_token",
            "api_key",
            "bot_token",
        }
    ),
    suffix_match=("_token", "_secret", "_key", "_sid", "_password"),
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _enforce_admin(user: User, ecosystem_id: int, db: Session) -> None:
    require_admin_or_superuser(
        user=user,
        ecosystem_id=ecosystem_id,
        db=db,
        policy=AdminPolicy.STRICT_ADMIN_ROLE,
        detail_strict="Only ecosystem administrators can manage messaging channels",
    )


def _get_or_404(provider_id: int, ecosystem_id: int, db: Session) -> CommsProviderInstance:
    inst = (
        db.query(CommsProviderInstance)
        .filter(
            CommsProviderInstance.id == provider_id,
            CommsProviderInstance.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=404, detail="Messaging provider not found")
    return inst


def _public_config(cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Drop internal bookkeeping keys (e.g. the inbound poll offset) before
    masking + returning config to the UI."""
    return {k: v for k, v in (cfg or {}).items() if not str(k).startswith("_")}


def _get_binding(db: Session, inst: CommsProviderInstance) -> Optional[AgentMessagingBinding]:
    return (
        db.query(AgentMessagingBinding)
        .filter(AgentMessagingBinding.comms_provider_instance_id == inst.id)
        .order_by(
            AgentMessagingBinding.is_primary.desc(),
            AgentMessagingBinding.created_at.asc(),
        )
        .first()
    )


def _resolve_responder_agent_id(
    db: Session, ecosystem_id: int, requested: Optional[int]
) -> int:
    """The agent that answers inbound. Explicit pick, else the ecosystem's first agent."""
    if requested is not None:
        agent = (
            db.query(Agent)
            .filter(Agent.id == requested, Agent.ecosystem_id == ecosystem_id)
            .first()
        )
        if agent is None:
            raise HTTPException(status_code=400, detail=f"Agent {requested} not found in this ecosystem.")
        return int(agent.id)
    agent = db.query(Agent).filter(Agent.ecosystem_id == ecosystem_id).order_by(Agent.id).first()
    if agent is None:
        raise HTTPException(status_code=400, detail="No agents in this ecosystem to answer inbound messages.")
    return int(agent.id)


def _set_responder(db: Session, inst: CommsProviderInstance, agent_id: int) -> None:
    """Make `agent_id` the single catch-all (channel_address=NULL) responder —
    what InboundMessagingService routes inbound messages to."""
    existing = (
        db.query(AgentMessagingBinding)
        .filter(
            AgentMessagingBinding.comms_provider_instance_id == inst.id,
            AgentMessagingBinding.channel_address.is_(None),
        )
        .first()
    )
    if existing is not None:
        existing.agent_id = int(agent_id)
        existing.is_primary = True
        existing.can_read = True
        existing.can_post = True
        existing.can_reply = True
    else:
        db.add(
            AgentMessagingBinding(
                comms_provider_instance_id=int(inst.id),
                agent_id=int(agent_id),
                channel_address=None,
                is_primary=True,
                can_read=True,
                can_post=True,
                can_reply=True,
            )
        )


def _serialize(inst: CommsProviderInstance, db: Session) -> MessagingProviderRead:
    spec = _SUPPORTED_CHANNELS.get(str(inst.channel), {})
    binding = _get_binding(db, inst)
    responder_id = int(binding.agent_id) if binding is not None else None
    responder_name: Optional[str] = None
    if responder_id is not None:
        agent = db.get(Agent, responder_id)
        responder_name = getattr(agent, "name", None) if agent is not None else None
    # Hydrate encrypted secrets back in so the masking layer still shows a
    # "****last4" placeholder (i.e. the admin sees the channel is configured).
    # The value is masked before it leaves this function — never returned raw.
    hydrated = hydrate_messaging_secrets(
        db,
        int(inst.ecosystem_id),
        provider_name=str(inst.provider_name),
        secrets_ref=str(inst.secrets_ref or ""),
        config=inst.config,
    )
    return MessagingProviderRead(
        id=int(inst.id),
        ecosystem_id=int(inst.ecosystem_id),
        channel=str(inst.channel),
        provider_name=str(inst.provider_name),
        display_name=spec.get("display_name") or str(inst.channel).title(),
        config=mask_sensitive_config(_public_config(hydrated), _MASK_POLICY),
        state=str(inst.state),
        enabled=bool(inst.is_active),
        responder_agent_id=responder_id,
        responder_agent_name=responder_name,
        available_capabilities=list(inst.available_capabilities or []),
        declared_capabilities=list(inst.declared_capabilities or []),
        last_error=inst.last_error,
        last_health_check=inst.last_health_check.isoformat() if inst.last_health_check else None,
        created_at=inst.created_at.isoformat() if inst.created_at else None,
        updated_at=inst.updated_at.isoformat() if inst.updated_at else None,
    )


async def _validate_instance(db: Session, inst: CommsProviderInstance) -> None:
    """Run the 4-step validator and write the result back onto ``inst``.

    Instantiates the provider class directly (NOT ``get_messaging_provider``)
    so it works before ``is_active`` is flipped — the factory refuses to build
    a not-yet-enabled instance. Secrets are resolved from the encrypted store
    (with plaintext-config fallback) before both provider construction and the
    validator's required-secrets check.
    """
    name = str(inst.provider_name)
    resolved_config = hydrate_messaging_secrets(
        db,
        int(inst.ecosystem_id),
        provider_name=name,
        secrets_ref=str(inst.secrets_ref or ""),
        config=inst.config,
    )
    try:
        provider_cls = MessagingProviderFactory.get_provider_class(name)
        provider = provider_cls(
            ecosystem_id=int(inst.ecosystem_id),
            config=dict(resolved_config),
        )
    except Exception as exc:  # provider not registered / bad config shape
        inst.state = "misconfigured"
        inst.last_error = f"provider {name!r} unavailable: {exc}"
        return

    ctx = ValidationContext(
        ecosystem_id=int(inst.ecosystem_id),
        channel=str(inst.channel),
        provider_name=name,
        secrets=dict(resolved_config),
    )
    try:
        status = await ProviderValidator().validate(provider=provider, context=ctx)
    except Exception as exc:  # belt-and-suspenders; validator catches most
        inst.state = "unreachable"
        inst.last_error = str(exc)
        return

    inst.state = status.state.value
    inst.available_capabilities = sorted(status.available_capabilities)
    inst.declared_capabilities = sorted(status.declared_capabilities)
    inst.last_health_check = status.last_check
    inst.last_error = status.last_error
    inst.last_latency_ms = status.latency_ms


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get("/available/types", response_model=MessagingChannelTypesResponse)
async def list_channel_types(
    _user: User = Depends(current_active_user),
) -> MessagingChannelTypesResponse:
    """Static catalog of configurable channels for the settings form."""
    channels = [
        MessagingChannelType(
            channel=key,
            provider_name=spec["provider_name"],
            display_name=spec["display_name"],
            description=spec["description"],
            config_fields=spec["config_fields"],
            recipient_label=spec["recipient_label"],
            supports_detect_recipient=bool(spec.get("supports_detect_recipient")),
            available=bool(spec.get("available", True)),
        )
        for key, spec in _SUPPORTED_CHANNELS.items()
    ]
    return MessagingChannelTypesResponse(channels=channels)


@router.get("", response_model=List[MessagingProviderRead])
async def list_messaging_providers(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> List[MessagingProviderRead]:
    _enforce_admin(user, ecosystem_id, db)
    rows = (
        db.query(CommsProviderInstance)
        .filter(CommsProviderInstance.ecosystem_id == ecosystem_id)
        .order_by(CommsProviderInstance.created_at)
        .all()
    )
    return [_serialize(r, db) for r in rows]


@router.post("", response_model=MessagingProviderRead, status_code=201)
async def create_messaging_provider(
    payload: MessagingProviderCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> MessagingProviderRead:
    _enforce_admin(user, ecosystem_id, db)

    channel = (payload.channel or "").strip().lower()
    spec = _SUPPORTED_CHANNELS.get(channel)
    if spec is None or not spec.get("available", True):
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported channel {channel!r}. Supported: {sorted(_SUPPORTED_CHANNELS)}",
        )
    provider_name = (payload.provider_name or spec["provider_name"]).strip().lower()

    # Fast-fail on missing required secrets before persisting / hitting the network.
    required = [f["key"] for f in spec["config_fields"] if f.get("required")]
    missing = [k for k in required if not (payload.config or {}).get(k)]
    if missing:
        raise HTTPException(status_code=400, detail=f"Missing required config: {missing}")

    existing = (
        db.query(CommsProviderInstance)
        .filter(
            CommsProviderInstance.ecosystem_id == ecosystem_id,
            CommsProviderInstance.channel == channel,
            CommsProviderInstance.provider_name == provider_name,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A {channel} provider is already configured — edit or delete it first.",
        )

    secrets_ref = f"comms:{channel}:{provider_name}"
    # Move sensitive fields (bot token, auth token, webhook secret) into the
    # encrypted credential store; only non-secret settings stay in config.
    sanitized_config = persist_messaging_secrets(
        db,
        ecosystem_id,
        provider_name=provider_name,
        secrets_ref=secrets_ref,
        config=dict(payload.config or {}),
        created_by_user_id=int(user.id),
    )

    inst = CommsProviderInstance(
        ecosystem_id=ecosystem_id,
        channel=channel,
        provider_name=provider_name,
        config=sanitized_config,
        secrets_ref=secrets_ref,
        state="pending",
        is_active=False,
        available_capabilities=[],
        declared_capabilities=[],
    )
    db.add(inst)
    db.flush()  # assign id

    # Bind the answering agent so inbound messages have somewhere to route.
    _set_responder(db, inst, _resolve_responder_agent_id(db, ecosystem_id, payload.responder_agent_id))

    await _validate_instance(db, inst)
    # Only go live if the operator asked for it AND it actually validated.
    if payload.enabled and inst.state in ("healthy", "degraded"):
        inst.is_active = True
        # Ensure the bot is in polling mode (our inbound uses getUpdates, which
        # Telegram refuses while a webhook is registered). Best-effort.
        if channel == "telegram":
            token = hydrate_messaging_secrets(
                db,
                ecosystem_id,
                provider_name=provider_name,
                secrets_ref=secrets_ref,
                config=inst.config,
            ).get("telegram_bot_token")
            if token:
                try:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        await client.post(f"https://api.telegram.org/bot{token}/deleteWebhook")
                except Exception as exc:  # noqa: BLE001
                    logger.debug("[MESSAGING] deleteWebhook best-effort failed: %s", exc)

    db.commit()
    db.refresh(inst)
    return _serialize(inst, db)


@router.get("/{provider_id}", response_model=MessagingProviderRead)
async def get_messaging_provider_row(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> MessagingProviderRead:
    _enforce_admin(user, ecosystem_id, db)
    return _serialize(_get_or_404(provider_id, ecosystem_id, db), db)


@router.put("/{provider_id}", response_model=MessagingProviderRead)
async def update_messaging_provider(
    provider_id: int,
    payload: MessagingProviderUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> MessagingProviderRead:
    _enforce_admin(user, ecosystem_id, db)
    inst = _get_or_404(provider_id, ecosystem_id, db)

    config_changed = False
    if payload.config is not None:
        # Merge so a partial update (e.g. just rotating the token) keeps the
        # rest. Hydrate first so retained secrets (not in the incoming
        # payload) survive the merge; then re-persist so any new/rotated
        # secret goes back to the encrypted store and never lands in JSONB.
        merged = hydrate_messaging_secrets(
            db,
            ecosystem_id,
            provider_name=str(inst.provider_name),
            secrets_ref=str(inst.secrets_ref or ""),
            config=inst.config,
        )
        merged.update(payload.config)
        inst.config = persist_messaging_secrets(
            db,
            ecosystem_id,
            provider_name=str(inst.provider_name),
            secrets_ref=str(inst.secrets_ref or ""),
            config=merged,
            created_by_user_id=int(user.id),
        )
        config_changed = True

    if config_changed:
        await _validate_instance(db, inst)

    if payload.responder_agent_id is not None:
        _set_responder(db, inst, _resolve_responder_agent_id(db, ecosystem_id, payload.responder_agent_id))

    if payload.enabled is not None:
        if payload.enabled and inst.state not in ("healthy", "degraded"):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot enable a provider in state {inst.state!r}: {inst.last_error or 'not validated'}",
            )
        inst.is_active = bool(payload.enabled)

    db.commit()
    db.refresh(inst)
    return _serialize(inst, db)


@router.delete("/{provider_id}", status_code=204)
async def delete_messaging_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> None:
    _enforce_admin(user, ecosystem_id, db)
    inst = _get_or_404(provider_id, ecosystem_id, db)
    # Purge the encrypted secrets before the row is gone (best-effort).
    delete_messaging_secrets(
        db,
        ecosystem_id,
        provider_name=str(inst.provider_name),
        secrets_ref=str(inst.secrets_ref or ""),
    )
    db.delete(inst)
    db.commit()


@router.post("/{provider_id}/test", response_model=TestMessagingResponse)
async def test_messaging_provider(
    provider_id: int,
    req: TestMessagingRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> TestMessagingResponse:
    """Send a one-off test message to verify the channel end-to-end."""
    _enforce_admin(user, ecosystem_id, db)
    inst = _get_or_404(provider_id, ecosystem_id, db)

    try:
        provider_cls = MessagingProviderFactory.get_provider_class(str(inst.provider_name))
        resolved_config = hydrate_messaging_secrets(
            db,
            ecosystem_id,
            provider_name=str(inst.provider_name),
            secrets_ref=str(inst.secrets_ref or ""),
            config=inst.config,
        )
        provider = provider_cls(ecosystem_id=ecosystem_id, config=resolved_config)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Provider unavailable: {exc}")

    to = (req.to or "").strip()
    if not to:
        raise HTTPException(status_code=400, detail="A recipient ('to') is required.")

    try:
        result = await provider.send_message(
            to=to,
            body=req.body,
            idempotency_key=f"msgtest-{provider_id}-{uuid.uuid4().hex[:12]}",
        )
    except Exception as exc:
        logger.warning("[MESSAGING] test send raised for provider %s: %s", provider_id, exc)
        return TestMessagingResponse(success=False, error=str(exc))

    return TestMessagingResponse(
        success=bool(getattr(result, "success", False)),
        provider_message_id=getattr(result, "provider_message_id", None),
        error=getattr(result, "error_message", None),
    )


@router.post("/{provider_id}/detect-recipient", response_model=DetectRecipientResponse)
async def detect_recipient(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
) -> DetectRecipientResponse:
    """Telegram-only: read recent inbound updates so the admin doesn't have to
    hunt for their numeric chat ID. They message the bot, then click Detect.
    """
    _enforce_admin(user, ecosystem_id, db)
    inst = _get_or_404(provider_id, ecosystem_id, db)

    if str(inst.channel) != "telegram":
        raise HTTPException(
            status_code=400,
            detail="Recipient detection is only available for Telegram.",
        )
    token = hydrate_messaging_secrets(
        db,
        ecosystem_id,
        provider_name=str(inst.provider_name),
        secrets_ref=str(inst.secrets_ref or ""),
        config=inst.config,
    ).get("telegram_bot_token")
    if not token:
        raise HTTPException(status_code=400, detail="No bot token configured.")

    candidates: List[Dict[str, Any]] = []
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(f"https://api.telegram.org/bot{token}/getUpdates")
            data = resp.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Telegram getUpdates failed: {exc}")

    if not data.get("ok", False):
        raise HTTPException(
            status_code=502,
            detail=f"Telegram error: {data.get('description') or 'unknown'}",
        )

    seen = set()
    for upd in data.get("result") or []:
        msg = upd.get("message") or upd.get("edited_message") or {}
        chat = msg.get("chat") or {}
        chat_id = chat.get("id")
        if chat_id is None or chat_id in seen:
            continue
        seen.add(chat_id)
        name = (
            chat.get("title")
            or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
            or chat.get("username")
            or "(unknown)"
        )
        candidates.append({"chat_id": str(chat_id), "name": name, "type": chat.get("type")})

    hint: Optional[str] = None
    if not candidates:
        hint = "No recent messages. Send any message to your bot, then click Detect again."
    return DetectRecipientResponse(candidates=candidates, hint=hint)
