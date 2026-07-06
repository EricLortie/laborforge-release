"""
Voice Modes API

Provides endpoints for:
- Getting available voice modes for an ecosystem/agent
- Getting available realtime providers
- Checking voice mode requirements
- Configuring voice mode settings
"""

import logging
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from modules.database import get_db
from modules.api.auth import current_active_user, get_current_user_optional
from modules.api.access import (
    require_ecosystem_admin_or_superuser,
    require_ecosystem_membership_or_superuser,
)
from modules.api.discover_helpers import get_client_ip
from modules.models import User, Ecosystem, Agent
from modules.permissions.access_policy import AccessPolicyChecker
from modules.voice.voice_mode import (
    VoiceMode,
    resolve_voice_mode,
    check_voice_mode_requirements,
    get_voice_mode_websocket_path,
    list_realtime_providers,
    REALTIME_PROVIDERS,
)
from modules.cascading_config import CascadingConfigManager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/voice-modes", tags=["voice-modes"])


class VoiceModeInfo(BaseModel):
    """Information about a voice mode"""
    mode: str
    display_name: str
    description: str
    available: bool
    missing_requirements: List[str]
    warnings: List[str]
    websocket_path: str
    latency_range: str
    features: List[str]


class RealtimeProviderInfo(BaseModel):
    """Information about a realtime voice provider"""
    provider: str
    display_name: str
    description: str
    latency_range: str
    features: List[str]
    available: bool
    missing_requirements: List[str]
    warnings: List[str]


class VoiceModeConfigResponse(BaseModel):
    """Response for voice mode configuration"""
    active_mode: str
    active_realtime_provider: Optional[str]
    available_modes: List[VoiceModeInfo]
    available_realtime_providers: List[RealtimeProviderInfo]
    effective_settings: Dict[str, Any]
    voice_backend: str = "websocket"  # websocket, livekit


def _build_effective_settings_payload(
    *,
    config_manager: CascadingConfigManager,
    ecosystem_id: int,
    effective,
    agent_settings: Optional[Dict[str, Any]] = None,
    public: bool = False,
) -> Dict[str, Any]:
    effective_settings: Dict[str, Any] = {
        "mode": effective.mode.value,
        "opening": config_manager.get_voice_opening_config(
            ecosystem_id,
            agent_settings=agent_settings,
        )[0],
    }
    if effective.traditional:
        effective_settings["traditional"] = {
            "stt_provider": effective.traditional.stt_provider,
            "stt_model": effective.traditional.stt_model,
            "tts_provider": effective.traditional.tts_provider,
            "tts_model": effective.traditional.tts_model,
        }
        if not public:
            effective_settings["traditional"]["tts_voice_id"] = effective.traditional.tts_voice_id
    if effective.realtime:
        effective_settings["realtime"] = {
            "provider": effective.realtime.provider,
            "language": effective.realtime.language,
        }
        if not public:
            effective_settings["realtime"].update({
                "voice_id": effective.realtime.voice_id,
                "temperature": effective.realtime.temperature,
                "enable_tools": effective.realtime.enable_tools,
                **effective.realtime.extra,
            })
    return effective_settings


class UpdateVoiceModeRequest(BaseModel):
    """Request to update voice mode"""
    mode: str
    realtime_provider: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None


# Voice mode metadata
VOICE_MODE_METADATA = {
    VoiceMode.TRADITIONAL: {
        "display_name": "Traditional",
        "description": "3-hop architecture: STT → LLM → TTS. Maximum flexibility in provider choice.",
        "latency_range": "1-3 seconds",
        "features": [
            "Mix and match providers",
            "Use any LLM",
            "ElevenLabs voice selection",
            "Whisper/Deepgram STT options",
        ],
    },
    VoiceMode.REALTIME: {
        "display_name": "Realtime",
        "description": "Single-hop real-time voice with integrated STT + reasoning + TTS. Lowest latency.",
        "latency_range": "300-800ms",
        "features": [
            "Native function calling",
            "Server-side VAD",
            "Interruption handling",
            "Multiple provider options",
        ],
    },
    VoiceMode.LIVEKIT: {
        "display_name": "LiveKit",
        "description": "WebRTC-based voice with LiveKit infrastructure. Room-based, scalable voice chat.",
        "latency_range": "200-500ms",
        "features": [
            "WebRTC low-latency audio",
            "Server-side VAD",
            "Noise cancellation",
            "Multi-tenant room isolation",
            "Pluggable STT/TTS providers",
        ],
    },
}


@router.get("/ecosystem/{ecosystem_id}", response_model=VoiceModeConfigResponse)
async def get_ecosystem_voice_modes(
    ecosystem_id: int,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get available voice modes for an ecosystem.

    Returns the active mode and all available modes/providers with their requirements.
    """
    # Check access
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Get cascading settings
    config_manager = CascadingConfigManager(db)
    system_settings = config_manager.get_all_settings_for_ecosystem(1)  # Admin
    ecosystem_settings = ecosystem.settings or {}

    # Resolve effective voice mode
    effective = resolve_voice_mode(
        ecosystem_settings=ecosystem_settings,
        system_settings=system_settings,
    )

    # Check availability of each mode
    available_modes = []
    for mode in VoiceMode:
        # For REALTIME, check the configured provider
        realtime_provider = None
        if mode == VoiceMode.REALTIME and effective.realtime:
            realtime_provider = effective.realtime.provider

        requirements = check_voice_mode_requirements(
            mode, ecosystem_id, db, realtime_provider,
            tts_provider=effective.traditional.tts_provider if effective.traditional else None,
        )
        metadata = VOICE_MODE_METADATA.get(mode, {})

        available_modes.append(VoiceModeInfo(
            mode=mode.value,
            display_name=metadata.get("display_name", mode.value),
            description=metadata.get("description", ""),
            available=requirements["available"],
            missing_requirements=requirements["missing"],
            warnings=requirements["warnings"],
            websocket_path=get_voice_mode_websocket_path(mode),
            latency_range=metadata.get("latency_range", "Unknown"),
            features=metadata.get("features", []),
        ))

    # Check availability of each realtime provider
    available_realtime_providers = []
    for provider_name, provider_meta in REALTIME_PROVIDERS.items():
        requirements = check_voice_mode_requirements(
            VoiceMode.REALTIME, ecosystem_id, db, provider_name
        )
        available_realtime_providers.append(RealtimeProviderInfo(
            provider=provider_name,
            display_name=provider_meta["display_name"],
            description=provider_meta["description"],
            latency_range=provider_meta["latency_range"],
            features=provider_meta["features"],
            available=requirements["available"],
            missing_requirements=requirements["missing"],
            warnings=requirements["warnings"],
        ))

    effective_settings = _build_effective_settings_payload(
        config_manager=config_manager,
        ecosystem_id=ecosystem_id,
        effective=effective,
    )

    # Determine voice backend - prefer LiveKit if available
    livekit_mode = next((m for m in available_modes if m.mode == "livekit"), None)
    voice_backend = "livekit" if (livekit_mode and livekit_mode.available) else "websocket"

    return VoiceModeConfigResponse(
        active_mode=effective.mode.value,
        active_realtime_provider=effective.realtime.provider if effective.realtime else None,
        available_modes=available_modes,
        available_realtime_providers=available_realtime_providers,
        effective_settings=effective_settings,
        voice_backend=voice_backend,
    )


@router.get("/agent/{agent_id}", response_model=VoiceModeConfigResponse)
async def get_agent_voice_modes(
    agent_id: int,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get available voice modes for an agent.

    Includes agent-level overrides on top of ecosystem settings.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    if agent.ecosystem_id is not None:
        require_ecosystem_membership_or_superuser(db, current_user, int(agent.ecosystem_id))

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()

    # Get cascading settings
    config_manager = CascadingConfigManager(db)
    system_settings = config_manager.get_all_settings_for_ecosystem(1)
    ecosystem_settings = ecosystem.settings if ecosystem else {}
    agent_settings = agent.settings or {}

    # Resolve effective voice mode with agent override
    effective = resolve_voice_mode(
        agent_settings=agent_settings,
        ecosystem_settings=ecosystem_settings,
        system_settings=system_settings,
    )

    # Check availability of each mode
    available_modes = []
    for mode in VoiceMode:
        realtime_provider = None
        if mode == VoiceMode.REALTIME and effective.realtime:
            realtime_provider = effective.realtime.provider

        requirements = check_voice_mode_requirements(
            mode, agent.ecosystem_id, db, realtime_provider,
            tts_provider=effective.traditional.tts_provider if effective.traditional else None,
        )
        metadata = VOICE_MODE_METADATA.get(mode, {})

        available_modes.append(VoiceModeInfo(
            mode=mode.value,
            display_name=metadata.get("display_name", mode.value),
            description=metadata.get("description", ""),
            available=requirements["available"],
            missing_requirements=requirements["missing"],
            warnings=requirements["warnings"],
            websocket_path=get_voice_mode_websocket_path(mode),
            latency_range=metadata.get("latency_range", "Unknown"),
            features=metadata.get("features", []),
        ))

    # Check availability of each realtime provider
    available_realtime_providers = []
    for provider_name, provider_meta in REALTIME_PROVIDERS.items():
        requirements = check_voice_mode_requirements(
            VoiceMode.REALTIME, agent.ecosystem_id, db, provider_name
        )
        available_realtime_providers.append(RealtimeProviderInfo(
            provider=provider_name,
            display_name=provider_meta["display_name"],
            description=provider_meta["description"],
            latency_range=provider_meta["latency_range"],
            features=provider_meta["features"],
            available=requirements["available"],
            missing_requirements=requirements["missing"],
            warnings=requirements["warnings"],
        ))

    effective_settings = _build_effective_settings_payload(
        config_manager=config_manager,
        ecosystem_id=int(agent.ecosystem_id),
        effective=effective,
        agent_settings=agent_settings,
    )

    # Determine voice backend - prefer LiveKit if available
    livekit_mode = next((m for m in available_modes if m.mode == "livekit"), None)
    voice_backend = "livekit" if (livekit_mode and livekit_mode.available) else "websocket"

    return VoiceModeConfigResponse(
        active_mode=effective.mode.value,
        active_realtime_provider=effective.realtime.provider if effective.realtime else None,
        available_modes=available_modes,
        available_realtime_providers=available_realtime_providers,
        effective_settings=effective_settings,
        voice_backend=voice_backend,
    )


@router.put("/ecosystem/{ecosystem_id}")
async def update_ecosystem_voice_mode(
    ecosystem_id: int,
    request: UpdateVoiceModeRequest,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Update voice mode for an ecosystem.

    Requires ecosystem admin or superuser.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    require_ecosystem_admin_or_superuser(db, current_user, ecosystem_id)

    # Validate mode
    try:
        mode = VoiceMode(request.mode)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid voice mode: {request.mode}")

    # Check requirements (TTS provider resolved from current ecosystem settings)
    realtime_provider = request.realtime_provider if mode == VoiceMode.REALTIME else None
    effective_for_check = resolve_voice_mode(ecosystem_settings=ecosystem.settings or {})
    requirements = check_voice_mode_requirements(
        mode, ecosystem_id, db, realtime_provider,
        tts_provider=effective_for_check.traditional.tts_provider
        if effective_for_check.traditional else None,
    )
    if not requirements["available"]:
        raise HTTPException(
            status_code=400,
            detail=f"Voice mode {request.mode} not available. Missing: {', '.join(requirements['missing'])}"
        )

    # Update settings
    settings = ecosystem.settings or {}
    voice_mode_config = {
        "mode": request.mode,
    }

    if request.settings:
        if mode == VoiceMode.TRADITIONAL and "traditional" in request.settings:
            voice_mode_config["traditional"] = request.settings["traditional"]
        elif mode == VoiceMode.REALTIME:
            realtime_config = request.settings.get("realtime", {})
            if request.realtime_provider:
                realtime_config["provider"] = request.realtime_provider
            voice_mode_config["realtime"] = realtime_config

    settings["voice_mode"] = voice_mode_config
    ecosystem.settings = settings

    db.commit()
    db.refresh(ecosystem)

    logger.info(f"Updated voice mode for ecosystem {ecosystem_id} to {request.mode}")

    return {"status": "success", "mode": request.mode, "realtime_provider": realtime_provider}


@router.put("/agent/{agent_id}")
async def update_agent_voice_mode(
    agent_id: int,
    request: UpdateVoiceModeRequest,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Update voice mode for an agent.

    Overrides ecosystem-level settings for this specific agent.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    if agent.ecosystem_id is not None:
        require_ecosystem_admin_or_superuser(db, current_user, int(agent.ecosystem_id))

    # Validate mode
    try:
        mode = VoiceMode(request.mode)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid voice mode: {request.mode}")

    # Check requirements (TTS provider resolved from current agent + ecosystem settings)
    realtime_provider = request.realtime_provider if mode == VoiceMode.REALTIME else None
    eco_for_check = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    effective_for_check = resolve_voice_mode(
        agent_settings=agent.settings or {},
        ecosystem_settings=(eco_for_check.settings if eco_for_check else {}) or {},
    )
    requirements = check_voice_mode_requirements(
        mode, agent.ecosystem_id, db, realtime_provider,
        tts_provider=effective_for_check.traditional.tts_provider
        if effective_for_check.traditional else None,
    )
    if not requirements["available"]:
        raise HTTPException(
            status_code=400,
            detail=f"Voice mode {request.mode} not available. Missing: {', '.join(requirements['missing'])}"
        )

    # Update settings
    settings = agent.settings or {}
    voice_mode_config = {
        "mode": request.mode,
    }

    if request.settings:
        if mode == VoiceMode.TRADITIONAL and "traditional" in request.settings:
            voice_mode_config["traditional"] = request.settings["traditional"]
        elif mode == VoiceMode.REALTIME:
            realtime_config = request.settings.get("realtime", {})
            if request.realtime_provider:
                realtime_config["provider"] = request.realtime_provider
            voice_mode_config["realtime"] = realtime_config

    settings["voice_mode"] = voice_mode_config
    agent.settings = settings

    db.commit()
    db.refresh(agent)

    logger.info(f"Updated voice mode for agent {agent_id} to {request.mode}")

    return {"status": "success", "mode": request.mode, "realtime_provider": realtime_provider}


@router.get("/realtime-providers")
async def get_realtime_providers(
    ecosystem_id: Optional[int] = None,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    List available realtime voice providers.

    If ecosystem_id is provided, includes availability status for that ecosystem.
    """
    if ecosystem_id is not None:
        require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    providers = []
    for provider_name, provider_meta in REALTIME_PROVIDERS.items():
        provider_info = {
            "provider": provider_name,
            "display_name": provider_meta["display_name"],
            "description": provider_meta["description"],
            "latency_range": provider_meta["latency_range"],
            "features": provider_meta["features"],
        }

        if ecosystem_id:
            requirements = check_voice_mode_requirements(
                VoiceMode.REALTIME, ecosystem_id, db, provider_name
            )
            provider_info["available"] = requirements["available"]
            provider_info["missing_requirements"] = requirements["missing"]
            provider_info["warnings"] = requirements["warnings"]

        providers.append(provider_info)

    return {"providers": providers}


@router.get("/public/agent/{agent_slug}")
async def get_public_agent_voice_modes(
    agent_slug: str,
    request: Request,
    db=Depends(get_db),
    user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get available voice modes for a public agent.

    No authentication required - for public chat interfaces.
    Only returns voice capability for agents with public chat_policy.
    """
    # Find agent by slug
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    checker = AccessPolicyChecker(db)
    interaction_result = checker.can_interact(agent, user, 'chat', get_client_ip(request))
    if not interaction_result.allowed:
        raise HTTPException(
            status_code=403,
            detail=interaction_result.reason or "Voice capability info not available for this agent"
        )

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()

    # Get cascading settings
    config_manager = CascadingConfigManager(db)
    system_settings = config_manager.get_all_settings_for_ecosystem(1)
    ecosystem_settings = ecosystem.settings if ecosystem else {}
    agent_settings = agent.settings or {}

    # Resolve effective voice mode with agent override
    effective = resolve_voice_mode(
        agent_settings=agent_settings,
        ecosystem_settings=ecosystem_settings,
        system_settings=system_settings,
    )

    # Check availability of each mode
    available_modes = []
    for mode in VoiceMode:
        realtime_provider = None
        if mode == VoiceMode.REALTIME and effective.realtime:
            realtime_provider = effective.realtime.provider

        requirements = check_voice_mode_requirements(
            mode, agent.ecosystem_id, db, realtime_provider,
            tts_provider=effective.traditional.tts_provider if effective.traditional else None,
        )
        metadata = VOICE_MODE_METADATA.get(mode, {})

        available_modes.append(VoiceModeInfo(
            mode=mode.value,
            display_name=metadata.get("display_name", mode.value),
            description=metadata.get("description", ""),
            available=requirements["available"],
            missing_requirements=requirements["missing"],
            warnings=requirements["warnings"],
            websocket_path=get_voice_mode_websocket_path(mode),
            latency_range=metadata.get("latency_range", "Unknown"),
            features=metadata.get("features", []),
        ))

    # Check availability of each realtime provider
    available_realtime_providers = []
    for provider_name, provider_meta in REALTIME_PROVIDERS.items():
        requirements = check_voice_mode_requirements(
            VoiceMode.REALTIME, agent.ecosystem_id, db, provider_name
        )
        available_realtime_providers.append(RealtimeProviderInfo(
            provider=provider_name,
            display_name=provider_meta["display_name"],
            description=provider_meta["description"],
            latency_range=provider_meta["latency_range"],
            features=provider_meta["features"],
            available=requirements["available"],
            missing_requirements=requirements["missing"],
            warnings=requirements["warnings"],
        ))

    effective_settings = _build_effective_settings_payload(
        config_manager=config_manager,
        ecosystem_id=int(agent.ecosystem_id),
        effective=effective,
        agent_settings=agent_settings,
        public=True,
    )

    # Determine voice backend - prefer LiveKit if available
    livekit_mode = next((m for m in available_modes if m.mode == "livekit"), None)
    voice_backend = "livekit" if (livekit_mode and livekit_mode.available) else "websocket"

    return VoiceModeConfigResponse(
        active_mode=effective.mode.value,
        active_realtime_provider=effective.realtime.provider if effective.realtime else None,
        available_modes=available_modes,
        available_realtime_providers=available_realtime_providers,
        effective_settings=effective_settings,
        voice_backend=voice_backend,
    )
