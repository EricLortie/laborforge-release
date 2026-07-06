# Voice module for LaborForge voice chat

from modules.voice.vad import (
    VADMode,
    VADConfig,
    VADState,
    VADProcessor,
    StreamingVAD,
)
from modules.voice.tts_base import TTSRequest, TTSResponse, TTSProvider
from modules.voice.stt_base import STTRequest, STTResponse
from modules.voice.voice_mode import (
    VoiceMode,
    VoiceModeSettings,
    TraditionalModeConfig,
    RealtimeModeConfig,
    get_voice_mode_from_settings,
    resolve_voice_mode,
    get_voice_mode_websocket_path,
    check_voice_mode_requirements,
    list_realtime_providers,
    REALTIME_PROVIDERS,
)

__all__ = [
    # VAD
    "VADMode",
    "VADConfig",
    "VADState",
    "VADProcessor",
    "StreamingVAD",
    # TTS
    "TTSRequest",
    "TTSResponse",
    "TTSProvider",
    # STT
    "STTRequest",
    "STTResponse",
    # Voice Modes
    "VoiceMode",
    "VoiceModeSettings",
    "TraditionalModeConfig",
    "RealtimeModeConfig",
    "get_voice_mode_from_settings",
    "resolve_voice_mode",
    "get_voice_mode_websocket_path",
    "check_voice_mode_requirements",
    "list_realtime_providers",
    "REALTIME_PROVIDERS",
]
