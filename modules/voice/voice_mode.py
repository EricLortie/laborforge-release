"""
Voice Mode Configuration

Defines the voice chat modalities available in LaborForge:

1. TRADITIONAL (default): 3-hop architecture
   - STT: Deepgram, Whisper, ElevenLabs Scribe, etc.
   - LLM: Any configured LLM provider
   - TTS: ElevenLabs, etc.
   - Latency: ~1-3 seconds
   - Flexibility: Mix and match providers

2. REALTIME: Single-hop architecture
   - Provider: OpenAI Realtime, ElevenLabs ConvAI, etc.
   - Integrated STT + reasoning + TTS
   - Latency: ~300-800ms depending on provider
   - Native tool/function calling

Voice mode is configurable at:
- System level (admin ecosystem defaults)
- Ecosystem level (tenant preferences)
- Agent level (per-agent override)

The cascading priority is: Agent > Ecosystem > System

Provider selection within REALTIME mode is separate from the modality choice,
allowing new providers to be added without changing the mode system.
"""

from enum import Enum
from dataclasses import dataclass
from typing import Optional, Dict, Any, List


class VoiceMode(Enum):
    """Available voice chat modalities"""
    TRADITIONAL = "traditional"  # 3-hop: STT + LLM + TTS
    REALTIME = "realtime"        # Single-hop with pluggable provider
    LIVEKIT = "livekit"          # LiveKit WebRTC-based voice


@dataclass
class TraditionalModeConfig:
    """Configuration for traditional 3-hop voice mode.

    ALL provider + model fields default to None and must come from the
    seeded YAML (ecosystem settings → ``voice_mode.traditional``).
    Platform policy: models AND providers are only set in seeded YAML;
    no Python defaults. The voice subsystem fails loudly if a call is
    attempted with None, rather than silently routing to a vendor.
    """
    stt_provider: Optional[str] = None
    stt_model: Optional[str] = None
    tts_provider: Optional[str] = None
    tts_model: Optional[str] = None
    tts_voice_id: Optional[str] = None


@dataclass
class RealtimeModeConfig:
    """
    Configuration for realtime voice mode.

    Provider-agnostic settings that apply to any realtime provider.
    Provider-specific settings go in the 'extra' dict.

    Models (in ``extra``) are NOT defaulted in Python — they come from
    the seeded ``voice_mode.realtime`` block. ``voice_id`` and other
    non-model knobs do have sane defaults.
    """
    # Provider selection — None means "not configured; seeded YAML must
    # supply it". No Python default; the caller fails loud rather than
    # silently picking a vendor.
    provider: Optional[str] = None  # e.g. openai_realtime, elevenlabs_convai

    # Common settings (voice_id is a vendor reference, not an LLM model)
    voice_id: str = "marin"  # Provider-specific voice ID
    temperature: float = 0.8
    enable_tools: bool = True
    language: str = "en"

    # Provider-specific extras (models go here — no Python defaults).
    # OpenAI realtime: ``extra["model"]`` (e.g. gpt-realtime)
    # ElevenLabs ConvAI: ``extra["llm_provider"]``, ``extra["llm_model"]``,
    # ``extra["tts_model"]``
    # All resolved from YAML at seed time; missing values fail loud at
    # the realtime provider boundary rather than silently fall through.
    extra: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        if self.extra is None:
            self.extra = {}


@dataclass
class VoiceModeSettings:
    """Complete voice mode configuration"""
    mode: VoiceMode = VoiceMode.TRADITIONAL
    traditional: Optional[TraditionalModeConfig] = None
    realtime: Optional[RealtimeModeConfig] = None

    def __post_init__(self):
        # Initialize default configs based on mode
        if self.mode == VoiceMode.TRADITIONAL and not self.traditional:
            self.traditional = TraditionalModeConfig()
        elif self.mode == VoiceMode.REALTIME and not self.realtime:
            self.realtime = RealtimeModeConfig()


def get_voice_mode_from_settings(settings: Dict[str, Any]) -> VoiceModeSettings:
    """
    Extract voice mode settings from ecosystem/agent settings dict.

    Settings structure:
    {
        "voice_mode": {
            "mode": "traditional" | "realtime",
            "traditional": { ... },
            "realtime": {
                "provider": "openai_realtime" | "elevenlabs_convai",
                "voice_id": "...",
                ...
            }
        }
    }
    """
    voice_mode_settings = settings.get("voice_mode", {})

    mode_str = voice_mode_settings.get("mode", "traditional")
    try:
        mode = VoiceMode(mode_str)
    except ValueError:
        mode = VoiceMode.TRADITIONAL

    traditional = None
    if "traditional" in voice_mode_settings:
        t = voice_mode_settings["traditional"]
        # All provider + model fields read raw — no hardcoded fallback.
        # Missing values stay None and the caller fails loud rather than
        # silently routing to a vendor (deepgram/nova-2/elevenlabs/etc).
        traditional = TraditionalModeConfig(
            stt_provider=t.get("stt_provider"),
            stt_model=t.get("stt_model"),
            tts_provider=t.get("tts_provider"),
            tts_model=t.get("tts_model"),
            tts_voice_id=t.get("tts_voice_id"),
        )

    realtime = None
    if "realtime" in voice_mode_settings:
        r = voice_mode_settings["realtime"]
        # Models read raw from settings — no hardcoded fallback. Missing
        # model fields propagate as None and will fail at the realtime
        # provider boundary with a configuration error, rather than
        # silently routing to a vendor-default model.
        extra: Dict[str, Any] = {
            "model": r.get("model"),                  # OpenAI realtime
            "llm_provider": r.get("llm_provider"),    # ElevenLabs ConvAI
            "llm_model": r.get("llm_model"),          # ElevenLabs ConvAI
            "tts_model": r.get("tts_model"),          # ElevenLabs ConvAI
        }
        realtime = RealtimeModeConfig(
            provider=r.get("provider"),  # required; YAML must set
            voice_id=r.get("voice_id") or r.get("voice", "marin"),
            temperature=r.get("temperature", 0.8),
            enable_tools=r.get("enable_tools", True),
            language=r.get("language", "en"),
            extra={k: v for k, v in extra.items() if v is not None},
        )

    return VoiceModeSettings(
        mode=mode,
        traditional=traditional,
        realtime=realtime,
    )


def resolve_voice_mode(
    agent_settings: Optional[Dict[str, Any]] = None,
    ecosystem_settings: Optional[Dict[str, Any]] = None,
    system_settings: Optional[Dict[str, Any]] = None,
) -> VoiceModeSettings:
    """
    Resolve voice mode with cascading priority: Agent > Ecosystem > System.

    Returns the effective voice mode configuration.
    """
    # Start with system defaults
    effective = system_settings.get("voice_mode", {}) if system_settings else {}

    # Merge ecosystem settings
    if ecosystem_settings and "voice_mode" in ecosystem_settings:
        eco_mode = ecosystem_settings["voice_mode"]
        # Deep merge - ecosystem overrides system
        effective = _deep_merge(effective, eco_mode)

    # Merge agent settings
    if agent_settings and "voice_mode" in agent_settings:
        agent_mode = agent_settings["voice_mode"]
        # Deep merge - agent overrides ecosystem
        effective = _deep_merge(effective, agent_mode)

    return get_voice_mode_from_settings({"voice_mode": effective})


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Deep merge two dicts, with override taking precedence."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def get_voice_mode_websocket_path(mode: VoiceMode) -> str:
    """Get the WebSocket endpoint path for a voice mode."""
    paths = {
        VoiceMode.TRADITIONAL: "/api/voice/ws",
        VoiceMode.REALTIME: "/api/voice/realtime",  # Unified endpoint
        VoiceMode.LIVEKIT: "/api/voice/livekit",    # LiveKit REST API
    }
    return paths.get(mode, "/api/voice/ws")


def check_voice_mode_requirements(
    mode: VoiceMode,
    ecosystem_id: int,
    db,
    realtime_provider: Optional[str] = None,
    tts_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Check if an ecosystem has the required configuration for a voice mode.

    Args:
        mode: Voice mode to check
        ecosystem_id: Ecosystem to check credentials for
        db: Database session
        realtime_provider: For REALTIME mode, which provider to check
        tts_provider: For TRADITIONAL mode, the configured TTS provider
            (voice_mode.traditional.tts_provider); None keeps the legacy
            ElevenLabs check

    Returns:
        {
            "available": bool,
            "missing": List[str],  # Missing requirements
            "warnings": List[str],  # Non-blocking issues
        }
    """
    from modules.services.credential_service import UnifiedCredentialService

    cred_service = UnifiedCredentialService(db, ecosystem_id)
    missing = []
    warnings = []

    if mode == VoiceMode.TRADITIONAL:
        # Check STT provider (Deepgram)
        deepgram_creds = cred_service.get_provider_credentials("deepgram")
        if not deepgram_creds or not deepgram_creds.api_key:
            missing.append("Deepgram API key for STT")

        # Check the CONFIGURED TTS provider's key. Deepgram Aura reuses the
        # STT key already checked above; anything else needs its own key.
        effective_tts = (tts_provider or "elevenlabs").strip().lower()
        if effective_tts != "deepgram":
            tts_creds = cred_service.get_provider_credentials(effective_tts)
            if not tts_creds or not tts_creds.api_key:
                if effective_tts == "elevenlabs":
                    missing.append("ElevenLabs API key for TTS")
                else:
                    missing.append(f"{effective_tts} API key for TTS")

    elif mode == VoiceMode.REALTIME:
        # ``realtime_provider`` MUST be passed by the caller (resolved
        # from seeded voice_mode.realtime.provider). No Python default
        # — if the caller didn't pass one, the credential check can't
        # know which provider's keys to verify.
        if not realtime_provider:
            missing.append(
                "realtime provider (voice_mode.realtime.provider) not "
                "configured — set in agent or ecosystem YAML"
            )
            return {"available": False, "missing": missing, "warnings": warnings}
        provider = realtime_provider

        if provider == "openai_realtime":
            openai_creds = cred_service.get_provider_credentials("openai")
            if not openai_creds or not openai_creds.api_key:
                missing.append("OpenAI API key for Realtime API")
            else:
                warnings.append("OpenAI Realtime sessions limited to 60 minutes")

        elif provider == "elevenlabs_convai":
            elevenlabs_creds = cred_service.get_provider_credentials("elevenlabs")
            if not elevenlabs_creds or not elevenlabs_creds.api_key:
                missing.append("ElevenLabs API key for Conversational AI")

            # Check LLM provider (for reasoning)
            openai_creds = cred_service.get_provider_credentials("openai")
            if not openai_creds or not openai_creds.api_key:
                warnings.append("OpenAI API key not configured; will need alternate LLM")

    elif mode == VoiceMode.LIVEKIT:
        # Check if LiveKit is configured
        import os
        livekit_url = os.environ.get("LIVEKIT_URL")
        livekit_api_key = os.environ.get("LIVEKIT_API_KEY")
        livekit_api_secret = os.environ.get("LIVEKIT_API_SECRET")

        if not livekit_url:
            missing.append("LIVEKIT_URL environment variable")
        if not livekit_api_key:
            missing.append("LIVEKIT_API_KEY environment variable")
        if not livekit_api_secret:
            missing.append("LIVEKIT_API_SECRET environment variable")

        # Check STT provider (used by LiveKit agents)
        deepgram_creds = cred_service.get_provider_credentials("deepgram")
        if not deepgram_creds or not deepgram_creds.api_key:
            warnings.append("Deepgram API key recommended for STT plugin")

        # Check TTS provider (used by LiveKit agents)
        elevenlabs_creds = cred_service.get_provider_credentials("elevenlabs")
        if not elevenlabs_creds or not elevenlabs_creds.api_key:
            warnings.append("ElevenLabs API key recommended for TTS plugin")

    return {
        "available": len(missing) == 0,
        "missing": missing,
        "warnings": warnings,
    }


# Available realtime providers
REALTIME_PROVIDERS = {
    "openai_realtime": {
        "display_name": "OpenAI Realtime",
        "description": "Single-hop voice with ~300-500ms latency. Native tool calling.",
        "latency_range": "300-500ms",
        "features": ["native_tool_calling", "server_vad", "interruption_handling"],
    },
    "elevenlabs_convai": {
        "display_name": "ElevenLabs Conversational AI",
        "description": "75ms TTS latency with flexible LLM choice. Best voice quality.",
        "latency_range": "500-800ms",
        "features": ["ultra_low_latency_tts", "voice_cloning", "multi_language"],
    },
}


def list_realtime_providers() -> Dict[str, Dict[str, Any]]:
    """List available realtime voice providers with metadata."""
    return REALTIME_PROVIDERS
