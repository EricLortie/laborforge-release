"""
Phone Providers API

Ecosystem-scoped CRUD operations for phone/communications provider configuration,
plus Twilio webhook endpoints for inbound voice + SMS and a Media Streams websocket.

Transport providers (Twilio) are separate from STT/TTS providers; voice providers must be configured
for phone voice interactions to function.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from modules.database import get_db, SessionLocal
from modules.models import (
    PhoneProvider as PhoneProviderModel,
    PhoneNumberBinding as PhoneNumberBindingModel,
    PhoneSession as PhoneSessionModel,
    PhoneMessage as PhoneMessageModel,
)
from modules.models import Agent, Conversation
from modules.api.auth import current_active_user, SECRET
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.log_handlers_utils import get_logger
from modules.services.voice_opening_service import VoiceOpeningService
from modules.services.phone_provider_service import PhoneProviderService
from modules.services.voice_service import VoiceService
from modules.middleware import check_rate_limit, increment_rate_limit

import jwt

logger = get_logger(__name__)

router = APIRouter(tags=["phone"])


async def _resolve_phone_opening_text(
    *,
    db: Session,
    conversation: Conversation,
    agent: Agent,
    routing_config: Optional[Dict[str, Any]],
    surface: str,
) -> Optional[str]:
    static_greeting = str((routing_config or {}).get("greeting_text") or "").strip()

    opening_service = VoiceOpeningService(db)
    opening_policy = opening_service.get_policy(
        ecosystem_id=conversation.ecosystem_id,
        agent_settings=agent.settings if isinstance(agent.settings, dict) else None,
        routing_config=routing_config,
    )
    opening_result = await opening_service.maybe_open_conversation(
        conversation=conversation,
        agent=agent,
        surface=surface,
        policy=opening_policy,
    )
    return str(opening_result.get("text") or static_greeting or "").strip() or None


# ============================================================================
# Schemas
# ============================================================================

class PhoneProviderBase(BaseModel):
    provider_name: str = Field(..., description="Provider type (twilio, etc.)")
    provider_config: Dict[str, Any] = Field(default_factory=dict, description="Non-secret provider configuration")
    channels_enabled: Dict[str, bool] = Field(default_factory=lambda: {"voice": False, "sms": False})
    is_default: bool = False
    is_active: bool = True


class PhoneProviderCreate(PhoneProviderBase):
    pass


class PhoneProviderUpdate(BaseModel):
    provider_name: Optional[str] = None
    provider_config: Optional[Dict[str, Any]] = None
    channels_enabled: Optional[Dict[str, bool]] = None
    is_default: Optional[bool] = None
    is_active: Optional[bool] = None


class PhoneProviderRead(PhoneProviderBase):
    id: int
    ecosystem_id: int
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class PhoneNumberBindingBase(BaseModel):
    provider_id: int
    phone_number_e164: str
    binding_type: str = Field(..., description="ecosystem | agent")
    agent_id: Optional[int] = None
    inbound_voice_mode: str = Field(default="realtime_stream", description="realtime_stream | ivr_stream")
    inbound_sms_mode: str = Field(default="agent", description="agent | keyword_router")
    routing_config: Dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class PhoneNumberBindingCreate(PhoneNumberBindingBase):
    pass


class PhoneNumberBindingUpdate(BaseModel):
    provider_id: Optional[int] = None
    phone_number_e164: Optional[str] = None
    binding_type: Optional[str] = None
    agent_id: Optional[int] = None
    inbound_voice_mode: Optional[str] = None
    inbound_sms_mode: Optional[str] = None
    routing_config: Optional[Dict[str, Any]] = None
    is_active: Optional[bool] = None


class PhoneNumberBindingRead(PhoneNumberBindingBase):
    id: int
    ecosystem_id: int
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


# ============================================================================
# Auth helpers (match email provider permissiveness for now)
# ============================================================================

def _require_member(user, ecosystem_id: int):
    if user.is_superuser:
        return True
    return require_ecosystem_membership(user, ecosystem_id)


def _validate_e164(number: str) -> str:
    n = (number or "").strip()
    if not n.startswith("+") or len(n) < 8:
        raise ValueError("phone_number_e164 must be in E.164 format (e.g., +15551234567)")
    return n


# ============================================================================
# CRUD: Phone Providers (ecosystem-scoped)
# ============================================================================

@router.get("/phone-providers", response_model=List[PhoneProviderRead])
async def list_phone_providers(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)
    providers = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.ecosystem_id == ecosystem_id
    ).order_by(PhoneProviderModel.is_default.desc(), PhoneProviderModel.created_at).all()

    results: List[PhoneProviderRead] = []
    for p in providers:
        results.append(PhoneProviderRead(
            id=p.id,
            ecosystem_id=p.ecosystem_id,
            provider_name=p.provider_name,
            provider_config=p.provider_config or {},
            channels_enabled=p.channels_enabled or {"voice": False, "sms": False},
            is_default=p.is_default,
            is_active=p.is_active,
            created_at=p.created_at.isoformat() if p.created_at else None,
            updated_at=p.updated_at.isoformat() if p.updated_at else None,
        ))
    return results


@router.post("/phone-providers", response_model=PhoneProviderRead, status_code=status.HTTP_201_CREATED)
async def create_phone_provider(
    payload: PhoneProviderCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)

    if payload.is_default:
        existing_defaults = db.query(PhoneProviderModel).filter(
            PhoneProviderModel.ecosystem_id == ecosystem_id,
            PhoneProviderModel.is_default == True,
        ).all()
        for p in existing_defaults:
            p.is_default = False

    provider = PhoneProviderModel(
        ecosystem_id=ecosystem_id,
        provider_name=payload.provider_name,
        provider_config=payload.provider_config or {},
        channels_enabled=payload.channels_enabled or {"voice": False, "sms": False},
        is_default=bool(payload.is_default),
        is_active=bool(payload.is_active),
    )
    db.add(provider)
    db.commit()
    db.refresh(provider)

    return PhoneProviderRead(
        id=provider.id,
        ecosystem_id=provider.ecosystem_id,
        provider_name=provider.provider_name,
        provider_config=provider.provider_config or {},
        channels_enabled=provider.channels_enabled or {"voice": False, "sms": False},
        is_default=provider.is_default,
        is_active=provider.is_active,
        created_at=provider.created_at.isoformat() if provider.created_at else None,
        updated_at=provider.updated_at.isoformat() if provider.updated_at else None,
    )


@router.patch("/phone-providers/{provider_id}", response_model=PhoneProviderRead)
async def update_phone_provider(
    provider_id: int,
    payload: PhoneProviderUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)

    provider = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.id == provider_id,
        PhoneProviderModel.ecosystem_id == ecosystem_id,
    ).first()
    if not provider:
        raise HTTPException(status_code=404, detail="Phone provider not found")

    if payload.is_default:
        existing_defaults = db.query(PhoneProviderModel).filter(
            PhoneProviderModel.ecosystem_id == ecosystem_id,
            PhoneProviderModel.is_default == True,
            PhoneProviderModel.id != provider_id,
        ).all()
        for p in existing_defaults:
            p.is_default = False

    for field, val in payload.model_dump(exclude_unset=True).items():
        setattr(provider, field, val)

    db.commit()
    db.refresh(provider)
    return PhoneProviderRead(
        id=provider.id,
        ecosystem_id=provider.ecosystem_id,
        provider_name=provider.provider_name,
        provider_config=provider.provider_config or {},
        channels_enabled=provider.channels_enabled or {"voice": False, "sms": False},
        is_default=provider.is_default,
        is_active=provider.is_active,
        created_at=provider.created_at.isoformat() if provider.created_at else None,
        updated_at=provider.updated_at.isoformat() if provider.updated_at else None,
    )


@router.delete("/phone-providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_phone_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)
    provider = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.id == provider_id,
        PhoneProviderModel.ecosystem_id == ecosystem_id,
    ).first()
    if not provider:
        raise HTTPException(status_code=404, detail="Phone provider not found")
    db.delete(provider)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/phone-providers/{provider_id}/test")
async def test_phone_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    """Validate the provider's credentials with a cheap authenticated read
    (e.g. Twilio account fetch) — no message/call is sent. Mirrors the
    messaging/social /test pattern so the settings UI can verify a phone
    integration end-to-end before relying on it."""
    _require_member(user, ecosystem_id)
    provider_row = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.id == provider_id,
        PhoneProviderModel.ecosystem_id == ecosystem_id,
    ).first()
    if not provider_row:
        raise HTTPException(status_code=404, detail="Phone provider not found")

    try:
        service = PhoneProviderService(db, ecosystem_id)
        provider, _cfg = await service.get_provider_instance(provider_name=provider_row.provider_name)
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": f"Provider unavailable: {exc}"}

    validate = getattr(provider, "validate_credentials", None)
    if validate is None:
        return {"success": False, "error": "This provider does not support credential validation."}
    try:
        result = await validate()
    except Exception as exc:  # noqa: BLE001
        return {"success": False, "error": str(exc)}
    return {
        "success": bool(getattr(result, "success", False)),
        "error": getattr(result, "error_message", None),
        "details": getattr(result, "provider_response", None),
    }


# ============================================================================
# CRUD: Phone Number Bindings (ecosystem-scoped)
# ============================================================================

@router.get("/phone-bindings", response_model=List[PhoneNumberBindingRead])
async def list_phone_bindings(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)
    bindings = db.query(PhoneNumberBindingModel).filter(
        PhoneNumberBindingModel.ecosystem_id == ecosystem_id
    ).order_by(PhoneNumberBindingModel.created_at.desc()).all()

    results: List[PhoneNumberBindingRead] = []
    for b in bindings:
        results.append(PhoneNumberBindingRead(
            id=b.id,
            ecosystem_id=b.ecosystem_id,
            provider_id=b.provider_id,
            phone_number_e164=b.phone_number_e164,
            binding_type=b.binding_type,
            agent_id=b.agent_id,
            inbound_voice_mode=b.inbound_voice_mode,
            inbound_sms_mode=b.inbound_sms_mode,
            routing_config=b.routing_config or {},
            is_active=b.is_active,
            created_at=b.created_at.isoformat() if b.created_at else None,
            updated_at=b.updated_at.isoformat() if b.updated_at else None,
        ))
    return results


@router.post("/phone-bindings", response_model=PhoneNumberBindingRead, status_code=status.HTTP_201_CREATED)
async def create_phone_binding(
    payload: PhoneNumberBindingCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)

    try:
        phone_number = _validate_e164(payload.phone_number_e164)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    provider = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.id == payload.provider_id,
        PhoneProviderModel.ecosystem_id == ecosystem_id,
    ).first()
    if not provider:
        raise HTTPException(status_code=404, detail="Phone provider not found in this ecosystem")

    if payload.binding_type not in {"ecosystem", "agent"}:
        raise HTTPException(status_code=400, detail="binding_type must be 'ecosystem' or 'agent'")
    if payload.binding_type == "agent":
        if not payload.agent_id:
            raise HTTPException(status_code=400, detail="agent_id is required for binding_type='agent'")
        agent = db.query(Agent).filter(Agent.id == payload.agent_id, Agent.ecosystem_id == ecosystem_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")

    existing = db.query(PhoneNumberBindingModel).filter(
        PhoneNumberBindingModel.phone_number_e164 == phone_number
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail="phone_number_e164 already bound")

    binding = PhoneNumberBindingModel(
        ecosystem_id=ecosystem_id,
        provider_id=payload.provider_id,
        phone_number_e164=phone_number,
        binding_type=payload.binding_type,
        agent_id=payload.agent_id,
        inbound_voice_mode=payload.inbound_voice_mode,
        inbound_sms_mode=payload.inbound_sms_mode,
        routing_config=payload.routing_config or {},
        is_active=bool(payload.is_active),
    )
    db.add(binding)
    db.commit()
    db.refresh(binding)

    return PhoneNumberBindingRead(
        id=binding.id,
        ecosystem_id=binding.ecosystem_id,
        provider_id=binding.provider_id,
        phone_number_e164=binding.phone_number_e164,
        binding_type=binding.binding_type,
        agent_id=binding.agent_id,
        inbound_voice_mode=binding.inbound_voice_mode,
        inbound_sms_mode=binding.inbound_sms_mode,
        routing_config=binding.routing_config or {},
        is_active=binding.is_active,
        created_at=binding.created_at.isoformat() if binding.created_at else None,
        updated_at=binding.updated_at.isoformat() if binding.updated_at else None,
    )


@router.patch("/phone-bindings/{binding_id}", response_model=PhoneNumberBindingRead)
async def update_phone_binding(
    binding_id: int,
    payload: PhoneNumberBindingUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)
    binding = db.query(PhoneNumberBindingModel).filter(
        PhoneNumberBindingModel.id == binding_id,
        PhoneNumberBindingModel.ecosystem_id == ecosystem_id,
    ).first()
    if not binding:
        raise HTTPException(status_code=404, detail="Phone binding not found")

    data = payload.model_dump(exclude_unset=True)
    if "phone_number_e164" in data:
        try:
            data["phone_number_e164"] = _validate_e164(data["phone_number_e164"])
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    if "provider_id" in data:
        provider = db.query(PhoneProviderModel).filter(
            PhoneProviderModel.id == data["provider_id"],
            PhoneProviderModel.ecosystem_id == ecosystem_id,
        ).first()
        if not provider:
            raise HTTPException(status_code=404, detail="Phone provider not found in this ecosystem")

    if "binding_type" in data:
        if data["binding_type"] not in {"ecosystem", "agent"}:
            raise HTTPException(status_code=400, detail="binding_type must be 'ecosystem' or 'agent'")

    if data.get("binding_type") == "agent" or binding.binding_type == "agent":
        # If type is agent, ensure agent exists when agent_id is set or required.
        agent_id = data.get("agent_id", binding.agent_id)
        bt = data.get("binding_type", binding.binding_type)
        if bt == "agent":
            if not agent_id:
                raise HTTPException(status_code=400, detail="agent_id is required for binding_type='agent'")
            agent = db.query(Agent).filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id).first()
            if not agent:
                raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")

    for k, v in data.items():
        setattr(binding, k, v)

    db.commit()
    db.refresh(binding)
    return PhoneNumberBindingRead(
        id=binding.id,
        ecosystem_id=binding.ecosystem_id,
        provider_id=binding.provider_id,
        phone_number_e164=binding.phone_number_e164,
        binding_type=binding.binding_type,
        agent_id=binding.agent_id,
        inbound_voice_mode=binding.inbound_voice_mode,
        inbound_sms_mode=binding.inbound_sms_mode,
        routing_config=binding.routing_config or {},
        is_active=binding.is_active,
        created_at=binding.created_at.isoformat() if binding.created_at else None,
        updated_at=binding.updated_at.isoformat() if binding.updated_at else None,
    )


@router.delete("/phone-bindings/{binding_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_phone_binding(
    binding_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user=Depends(current_active_user),
):
    _require_member(user, ecosystem_id)
    binding = db.query(PhoneNumberBindingModel).filter(
        PhoneNumberBindingModel.id == binding_id,
        PhoneNumberBindingModel.ecosystem_id == ecosystem_id,
    ).first()
    if not binding:
        raise HTTPException(status_code=404, detail="Phone binding not found")
    db.delete(binding)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ============================================================================
# Twilio Webhooks (no auth; routed by called number binding)
# ============================================================================

def _jwt_for_phone_stream(*, ecosystem_id: int, phone_session_id: int, call_sid: str) -> str:
    payload = {
        "sub": "twilio_stream",
        "ecosystem_id": ecosystem_id,
        "phone_session_id": phone_session_id,
        "call_sid": call_sid,
        "iat": int(time.time()),
    }
    return jwt.encode(payload, SECRET, algorithm="HS256")


def _get_public_base_url(provider_cfg: PhoneProviderModel) -> str:
    base_url = (provider_cfg.provider_config or {}).get("public_base_url")
    if not base_url:
        raise ValueError("Phone provider missing provider_config.public_base_url (publicly reachable https URL required)")
    return str(base_url).rstrip("/")


def _build_wss_stream_url(provider_cfg: PhoneProviderModel, phone_session_id: int, token: str) -> str:
    base_url = _get_public_base_url(provider_cfg)
    if base_url.startswith("https://"):
        wss_base = "wss://" + base_url[len("https://"):]
    elif base_url.startswith("http://"):
        wss_base = "ws://" + base_url[len("http://"):]
    else:
        raise ValueError("public_base_url must start with http:// or https://")
    return f"{wss_base}/api/phone/stream/twilio/{phone_session_id}?token={token}"


@router.post("/phone/webhook/twilio/voice")
async def twilio_inbound_voice(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Twilio inbound voice webhook (Programmable Voice).

    Twilio will POST application/x-www-form-urlencoded fields, including:
    - To, From, CallSid, etc.
    """
    form = await request.form()
    form_dict = {k: str(v) for k, v in form.items()}

    # Find binding by called number
    to_number = str(form_dict.get("To") or "")
    binding = db.query(PhoneNumberBindingModel).filter(
        PhoneNumberBindingModel.phone_number_e164 == to_number,
        PhoneNumberBindingModel.is_active == True,
    ).first()
    if not binding:
        raise HTTPException(status_code=404, detail="No phone binding configured for this number")

    provider_cfg = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.id == binding.provider_id,
        PhoneProviderModel.ecosystem_id == binding.ecosystem_id,
        PhoneProviderModel.is_active == True,
    ).first()
    if not provider_cfg:
        raise HTTPException(status_code=404, detail="Phone provider not configured for this binding")

    if not (provider_cfg.channels_enabled or {}).get("voice", False):
        raise HTTPException(status_code=400, detail="Phone provider voice channel is disabled")

    service = PhoneProviderService(db, binding.ecosystem_id)
    provider, _ = await service.get_provider_instance(provider_cfg.provider_name)

    signature = request.headers.get("X-Twilio-Signature")
    if not provider.validate_webhook_signature(
        url=str(request.url),
        params=form_dict,
        signature=signature,
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    webhook = provider.parse_inbound_voice_webhook(form_dict)

    # Enforce voice stack configured (STT/TTS sidecar)
    try:
        await service.ensure_voice_ready()
    except Exception as e:
        raise HTTPException(status_code=400, detail="Voice not configured for ecosystem") from e

    # Resolve target agent and create conversation
    agent = service.resolve_agent_for_binding(binding)
    title = f"Phone call: {webhook.from_number_e164} -> {webhook.to_number_e164}"
    conv_meta = {
        "source": "phone",
        "provider": "twilio",
        "call_sid": webhook.provider_call_id,
        "from_number_e164": webhook.from_number_e164,
        "to_number_e164": webhook.to_number_e164,
        "binding_id": binding.id,
    }
    conversation = service.create_phone_conversation(agent_id=agent.id, title=title, conversation_metadata=conv_meta)
    opening_text = await _resolve_phone_opening_text(
        db=db,
        conversation=conversation,
        agent=agent,
        routing_config=binding.routing_config if isinstance(binding.routing_config, dict) else None,
        surface="phone_inbound",
    )

    # Create session
    phone_session = PhoneSessionModel(
        ecosystem_id=binding.ecosystem_id,
        provider_id=provider_cfg.id,
        binding_id=binding.id,
        agent_id=agent.id,
        conversation_id=conversation.id,
        direction="inbound",
        from_number_e164=webhook.from_number_e164,
        to_number_e164=webhook.to_number_e164,
        provider_call_id=webhook.provider_call_id,
        provider_stream_id=None,
        status="created",
        session_metadata={},
    )
    db.add(phone_session)
    db.commit()
    db.refresh(phone_session)

    token = _jwt_for_phone_stream(ecosystem_id=binding.ecosystem_id, phone_session_id=phone_session.id, call_sid=webhook.provider_call_id)
    stream_url = _build_wss_stream_url(provider_cfg, phone_session.id, token)

    twiml = provider.build_twiml_start_media_stream(
        stream_wss_url=stream_url,
        greeting_text=opening_text,
    )
    return Response(content=twiml, media_type="application/xml")


@router.post("/phone/webhook/twilio/sms")
async def twilio_inbound_sms(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Twilio inbound SMS webhook.

    For v1, we route to the binding's agent/ecosystem primary agent and return a TwiML response
    with the agent text output.
    """
    form = await request.form()
    form_dict = {k: str(v) for k, v in form.items()}

    to_number = str(form_dict.get("To") or "")
    binding = db.query(PhoneNumberBindingModel).filter(
        PhoneNumberBindingModel.phone_number_e164 == to_number,
        PhoneNumberBindingModel.is_active == True,
    ).first()
    if not binding:
        raise HTTPException(status_code=404, detail="No phone binding configured for this number")

    provider_cfg = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.id == binding.provider_id,
        PhoneProviderModel.ecosystem_id == binding.ecosystem_id,
        PhoneProviderModel.is_active == True,
    ).first()
    if not provider_cfg:
        raise HTTPException(status_code=404, detail="Phone provider not configured for this binding")

    if not (provider_cfg.channels_enabled or {}).get("sms", False):
        raise HTTPException(status_code=400, detail="Phone provider sms channel is disabled")

    service = PhoneProviderService(db, binding.ecosystem_id)
    provider, _ = await service.get_provider_instance(provider_cfg.provider_name)

    signature = request.headers.get("X-Twilio-Signature")
    if not provider.validate_webhook_signature(
        url=str(request.url),
        params=form_dict,
        signature=signature,
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    webhook = provider.parse_inbound_sms_webhook(form_dict)
    agent = service.resolve_agent_for_binding(binding)

    # --- Rate Limiting for SMS ---
    # Rate limit by from_number to prevent spam from a single sender.
    # Uses agent's chat_rate_limits if available, with SMS-specific defaults.
    try:
        rate_limit_identifier = f"sms_{webhook.from_number_e164}"

        # Get rate limits from agent or use defaults
        # SMS defaults are lower than web chat since each message costs carrier fees
        chat_rate_limits = (agent.chat_rate_limits if agent else None) or {}
        hourly_limit = chat_rate_limits.get("per_hour", 20)  # Default 20 SMS/hour per sender

        within_limit, remaining = check_rate_limit(
            db,
            identifier=rate_limit_identifier,
            resource_type="sms_message",
            resource_id=agent.id if agent else 0,
            limit=hourly_limit,
            window="hour"
        )

        if not within_limit:
            logger.warning(
                f"SMS rate limit exceeded for {webhook.from_number_e164} "
                f"on agent {agent.id if agent else 'unknown'}"
            )
            # Return a TwiML response with rate limit message instead of raising exception
            # (Twilio expects valid TwiML even for errors)
            twiml = provider.build_twiml_sms_response(
                "You've reached the message limit. Please try again in about an hour."
            )
            return Response(content=twiml, media_type="application/xml")

        increment_rate_limit(
            db,
            identifier=rate_limit_identifier,
            resource_type="sms_message",
            resource_id=agent.id if agent else 0,
            window="hour"
        )
        logger.debug(f"SMS rate limit: {remaining} remaining for {webhook.from_number_e164}")

    except Exception as e:
        # Don't block SMS on rate limit errors, but log them
        logger.warning(f"Rate limit check failed for SMS: {e}")

    # Track inbound message
    try:
        msg = PhoneMessageModel(
            ecosystem_id=binding.ecosystem_id,
            provider_id=provider_cfg.id,
            binding_id=binding.id,
            direction="inbound",
            from_number_e164=webhook.from_number_e164,
            to_number_e164=webhook.to_number_e164,
            body=webhook.body,
            provider_message_id=webhook.provider_message_id,
            status="received",
            message_metadata={"webhook": webhook.raw_form},
        )
        db.add(msg)
        db.commit()
    except Exception as e:
        logger.warning("Failed to record inbound SMS message: %s", e)
        db.rollback()

    # Threading: reuse a single conversation for (binding, from, to, agent) so replies keep context.
    from modules.models import Conversation as ConversationModel
    sms_thread_key = f"twilio_sms:{binding.id}:{webhook.to_number_e164}:{webhook.from_number_e164}:{agent.id}"

    conversation = db.query(ConversationModel).filter(
        ConversationModel.ecosystem_id == binding.ecosystem_id,
        ConversationModel.agent_id == agent.id,
        ConversationModel.conversation_type == "sms",
        ConversationModel.status == "active",
        ConversationModel.conversation_metadata["sms_thread_key"].astext == sms_thread_key,
    ).order_by(ConversationModel.created_at.desc()).first()

    if not conversation:
        title = f"SMS: {webhook.from_number_e164} -> {webhook.to_number_e164}"
        conv_meta = {
            "source": "sms",
            "provider": "twilio",
            "from_number_e164": webhook.from_number_e164,
            "to_number_e164": webhook.to_number_e164,
            "binding_id": binding.id,
            "sms_thread_key": sms_thread_key,
        }
        conversation = service.create_phone_conversation(
            agent_id=agent.id,
            title=title,
            conversation_type="sms",
            conversation_metadata=conv_meta,
        )

    # Execute agent turn through the same path as chat (streaming). Aggregate text for TwiML response.
    from modules.conversations.graph_executor import ConversationGraphExecutor
    executor = ConversationGraphExecutor(db)

    response_parts: List[str] = []
    async for chunk in executor.execute_turn(
        conversation=conversation,
        user_message=webhook.body,
        user=None,
        metadata={"content_type": "sms"},
    ):
        if isinstance(chunk, dict) and chunk.get("type") == "message" and chunk.get("content"):
            response_parts.append(str(chunk["content"]))

    response_text = "".join(response_parts).strip()

    twiml = provider.build_twiml_sms_response(response_text)
    return Response(content=twiml, media_type="application/xml")


@router.post("/phone/webhook/twilio/status", status_code=status.HTTP_204_NO_CONTENT)
async def twilio_status_callback(
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Twilio status callbacks for calls and messages.

    This endpoint updates PhoneSession status by CallSid when present.
    Message status callbacks are recorded in session_metadata when a matching session exists.
    """
    form = await request.form()
    form_dict = {k: str(v) for k, v in form.items()}

    call_sid = form_dict.get("CallSid")
    message_sid = form_dict.get("MessageSid")

    # Determine which provider config to validate against.
    # If we have a CallSid and an existing session, we validate using that session's provider config.
    provider_cfg = None
    if call_sid:
        session = db.query(PhoneSessionModel).filter(PhoneSessionModel.provider_call_id == call_sid).first()
        if session:
            provider_cfg = db.query(PhoneProviderModel).filter(PhoneProviderModel.id == session.provider_id).first()

    if provider_cfg:
        service = PhoneProviderService(db, provider_cfg.ecosystem_id)
        provider, _ = await service.get_provider_instance(provider_cfg.provider_name)
        signature = request.headers.get("X-Twilio-Signature")
        if not provider.validate_webhook_signature(url=str(request.url), params=form_dict, signature=signature):
            raise HTTPException(status_code=403, detail="Invalid webhook signature")

    # Update call session status if present
    if call_sid:
        session = db.query(PhoneSessionModel).filter(PhoneSessionModel.provider_call_id == call_sid).first()
        if session:
            # Twilio uses CallStatus (queued, ringing, in-progress, completed, failed, busy, no-answer, canceled)
            call_status = form_dict.get("CallStatus") or form_dict.get("CallStatus".lower())
            if call_status:
                session.status = call_status
            meta = dict(session.session_metadata or {})
            meta.setdefault("status_callbacks", []).append(form_dict)
            session.session_metadata = meta
            db.commit()

    # Record message status if present
    if message_sid:
        message_status = form_dict.get("MessageStatus") or form_dict.get("MessageStatus".lower())
        msg = db.query(PhoneMessageModel).filter(PhoneMessageModel.provider_message_id == message_sid).first()
        if msg:
            if message_status:
                msg.status = message_status
            meta = dict(msg.message_metadata or {})
            meta.setdefault("status_callbacks", []).append(form_dict)
            msg.message_metadata = meta
            db.commit()
        else:
            logger.info("Twilio message status callback received (unmatched): message_sid=%s status=%s", message_sid, message_status)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.api_route("/phone/webhook/twilio/outbound-answer/{phone_session_id}", methods=["GET", "POST"])
async def twilio_outbound_answer(
    phone_session_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    """
    Twilio outbound call answer URL.

    When we place an outbound call via Twilio, we set the call's `url` to this endpoint.
    Twilio requests TwiML here, and we respond with <Connect><Stream> instructions that
    connect the call to our Media Streams websocket.
    """
    session = db.query(PhoneSessionModel).filter(PhoneSessionModel.id == phone_session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Phone session not found")

    provider_cfg = db.query(PhoneProviderModel).filter(
        PhoneProviderModel.id == session.provider_id,
        PhoneProviderModel.ecosystem_id == session.ecosystem_id,
        PhoneProviderModel.is_active == True,
    ).first()
    if not provider_cfg:
        raise HTTPException(status_code=404, detail="Phone provider not found for session")

    phone_service = PhoneProviderService(db, session.ecosystem_id)
    provider, _ = await phone_service.get_provider_instance(provider_cfg.provider_name)

    # Validate signature (Twilio may call this as GET or POST depending on call setup)
    params: Dict[str, str] = {k: str(v) for k, v in request.query_params.items()}
    if request.method == "POST":
        form = await request.form()
        params.update({k: str(v) for k, v in form.items()})

    signature = request.headers.get("X-Twilio-Signature")
    if not provider.validate_webhook_signature(url=str(request.url), params=params, signature=signature):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")

    # Mark session as answered/twiml-served
    if session.status in {"initiated", "created"}:
        session.status = "answered"
        db.commit()

    token = _jwt_for_phone_stream(
        ecosystem_id=session.ecosystem_id,
        phone_session_id=session.id,
        call_sid=session.provider_call_id,
    )
    stream_url = _build_wss_stream_url(provider_cfg, session.id, token)
    binding = db.query(PhoneNumberBindingModel).filter(
        PhoneNumberBindingModel.id == session.binding_id
    ).first()
    agent = db.query(Agent).filter(Agent.id == session.agent_id).first()
    conversation = db.query(Conversation).filter(Conversation.id == session.conversation_id).first()
    opening_text = None
    if agent and conversation:
        opening_text = await _resolve_phone_opening_text(
            db=db,
            conversation=conversation,
            agent=agent,
            routing_config=binding.routing_config if binding and isinstance(binding.routing_config, dict) else None,
            surface="phone_outbound",
        )

    twiml = provider.build_twiml_start_media_stream(stream_wss_url=stream_url, greeting_text=opening_text)
    return Response(content=twiml, media_type="application/xml")


# ============================================================================
# Twilio Media Streams WebSocket (continuous audio -> VAD -> VoiceService -> agent -> TwiML update)
# ============================================================================

def _decode_ulaw_8k_to_pcm16_16k(ulaw_bytes: bytes) -> bytes:
    import audioop

    pcm_8k = audioop.ulaw2lin(ulaw_bytes, 2)
    pcm_16k, _ = audioop.ratecv(pcm_8k, 2, 1, 8000, 16000, None)
    return pcm_16k


async def _generate_agent_response_text(db: Session, *, ecosystem_id: int, agent_id: int, conversation_id: int, user_text: str) -> str:
    from modules.conversations.graph_executor import ConversationGraphExecutor

    executor = ConversationGraphExecutor(db)
    result = await executor.execute_turn(
        conversation_id=conversation_id,
        user_message=user_text,
        user_id=None,
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
    )
    return (result.get("assistant_message") or "").strip()


@router.websocket("/phone/stream/twilio/{phone_session_id}")
async def twilio_media_stream_ws(websocket: WebSocket, phone_session_id: int):
    # Authenticate stream using short-lived JWT in query params
    query = dict(websocket.query_params)
    token = query.get("token")
    if not token:
        await websocket.accept()
        await websocket.send_text(json.dumps({"type": "error", "message": "Missing token"}))
        await websocket.close(code=4401)
        return

    try:
        payload = jwt.decode(token, SECRET, algorithms=["HS256"])
    except Exception:
        await websocket.accept()
        await websocket.send_text(json.dumps({"type": "error", "message": "Invalid token"}))
        await websocket.close(code=4401)
        return

    if int(payload.get("phone_session_id", -1)) != int(phone_session_id):
        await websocket.accept()
        await websocket.send_text(json.dumps({"type": "error", "message": "Session mismatch"}))
        await websocket.close(code=4403)
        return

    await websocket.accept()

    db = SessionLocal()
    try:
        session = db.query(PhoneSessionModel).filter(PhoneSessionModel.id == phone_session_id).first()
        if not session:
            await websocket.send_text(json.dumps({"type": "error", "message": "Session not found"}))
            await websocket.close(code=4404)
            return

        provider_cfg = db.query(PhoneProviderModel).filter(PhoneProviderModel.id == session.provider_id).first()
        if not provider_cfg:
            await websocket.send_text(json.dumps({"type": "error", "message": "Provider not found"}))
            await websocket.close(code=4404)
            return

        # Initialize services
        phone_service = PhoneProviderService(db, session.ecosystem_id)
        provider, _ = await phone_service.get_provider_instance(provider_cfg.provider_name)
        voice_service = VoiceService(session.ecosystem_id)
        await phone_service.ensure_voice_ready()

        # VAD state
        pcm_buffer: bytearray = bytearray()
        last_voice_ms = int(time.time() * 1000)
        utterance_started = False

        import audioop

        async def maybe_flush_utterance(force: bool = False):
            nonlocal pcm_buffer, last_voice_ms, utterance_started
            now_ms = int(time.time() * 1000)
            silence_ms = now_ms - last_voice_ms

            if not utterance_started and not force:
                return

            # Flush after ~700ms silence, or if forced (stop event)
            if not force and silence_ms < 700:
                return
            if len(pcm_buffer) < 16000 * 2 * 1:  # < 1s at 16k, 16-bit mono
                pcm_buffer = bytearray()
                utterance_started = False
                return

            audio_bytes = bytes(pcm_buffer)
            pcm_buffer = bytearray()
            utterance_started = False

            # Transcribe
            transcription = await voice_service.transcribe_audio(audio_bytes, sample_rate=16000)
            if not transcription.get("success"):
                logger.warning("Twilio STT failed: %s", transcription.get("error_message"))
                return

            user_text = (transcription.get("transcript") or "").strip()
            if not user_text:
                return

            # Generate agent response (text)
            response_text = await _generate_agent_response_text(
                db,
                ecosystem_id=session.ecosystem_id,
                agent_id=session.agent_id,
                conversation_id=session.conversation_id,
                user_text=user_text,
            )
            if response_text is None:
                response_text = ""

            # Fallback playback: update call TwiML to <Say> the response, then reconnect stream
            twiml = provider.build_twiml_start_media_stream(
                stream_wss_url=_build_wss_stream_url(provider_cfg, session.id, token),
                greeting_text=response_text,
            )
            await provider.update_call_twiml(session.provider_call_id, twiml)

        while True:
            try:
                raw = await websocket.receive_text()
                event = json.loads(raw)
                ev_type = event.get("event")

                if ev_type == "start":
                    start = event.get("start") or {}
                    session.provider_stream_id = start.get("streamSid") or session.provider_stream_id
                    session.status = "streaming"
                    db.commit()
                    continue

                if ev_type == "media":
                    media = event.get("media") or {}
                    payload_b64 = media.get("payload")
                    if not payload_b64:
                        continue
                    ulaw = base64.b64decode(payload_b64)
                    pcm = _decode_ulaw_8k_to_pcm16_16k(ulaw)

                    # Basic VAD using RMS threshold
                    rms = audioop.rms(pcm, 2)
                    if rms > 400:
                        last_voice_ms = int(time.time() * 1000)
                        utterance_started = True
                        pcm_buffer.extend(pcm)
                    else:
                        # still buffer a little to preserve tail
                        if utterance_started:
                            pcm_buffer.extend(pcm)
                        await maybe_flush_utterance(force=False)
                    continue

                if ev_type == "stop":
                    session.status = "stopped"
                    db.commit()
                    await maybe_flush_utterance(force=True)
                    break

            except WebSocketDisconnect:
                break
            except Exception as e:
                logger.error("Twilio stream error: %s", e)
                break

    finally:
        db.close()
        try:
            await websocket.close()
        except Exception:
            pass


