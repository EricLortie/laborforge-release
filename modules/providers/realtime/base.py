"""
Realtime Voice Provider Base Class

Abstract base for all realtime voice providers (OpenAI Realtime, ElevenLabs ConvAI, etc.).
Follows the same patterns as BaseLLMClient for consistency with the provider system.

Realtime providers handle the full voice loop (STT + reasoning + TTS) in a single
connection, unlike the traditional 3-hop architecture.
"""

import logging
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)


@dataclass
class RealtimeVoice:
    """Voice option for realtime providers"""
    id: str
    name: str
    description: str = ""
    language: str = "en"
    gender: Optional[str] = None
    preview_url: Optional[str] = None
    recommended: bool = False


@dataclass
class RealtimeSessionConfig:
    """
    Provider-agnostic configuration for a realtime voice session.

    Providers map these to their specific API parameters.
    """
    # Voice settings
    voice_id: str = "default"
    language: str = "en"

    # Agent configuration
    instructions: str = ""
    tools: List[Dict[str, Any]] = field(default_factory=list)

    # Audio settings
    input_sample_rate: int = 24000
    output_sample_rate: int = 24000
    input_format: str = "pcm16"
    output_format: str = "pcm16"

    # Behavior settings
    temperature: float = 0.8
    enable_tools: bool = True

    # VAD settings (server-side voice activity detection)
    vad_enabled: bool = True
    vad_threshold: float = 0.5
    vad_silence_duration_ms: int = 500

    # Provider-specific extra config
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class RealtimeEvent:
    """
    Provider-agnostic event from a realtime voice session.

    Event types are normalized across providers:
    - session_created: Session initialized
    - speech_started: User started speaking
    - speech_ended: User stopped speaking
    - transcript: User speech transcription (partial or final)
    - response_audio: Audio chunk from agent
    - response_text: Text from agent (for display)
    - tool_call: Tool/function call request
    - response_done: Agent finished responding
    - error: Error occurred
    - interrupted: User interrupted agent
    """
    type: str
    data: Dict[str, Any] = field(default_factory=dict)

    # Original provider-specific event type (for debugging)
    provider_type: Optional[str] = None


class RealtimeVoiceProvider(ABC):
    """
    Abstract base class for realtime voice providers.

    Follows the same patterns as BaseLLMClient:
    - list_models() for model discovery
    - get_voices() for voice discovery (dynamic or static)
    - test_connection() for validation

    Plus realtime-specific methods:
    - create_session() for WebSocket session creation
    - Provider-specific client returned for audio streaming
    """

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str] = None,
        **kwargs: Any
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.config = kwargs

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return the provider identifier (e.g., 'openai_realtime', 'elevenlabs_convai')"""
        ...

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Return human-readable provider name"""
        ...

    @abstractmethod
    def list_models(self) -> List[Dict[str, Any]]:
        """
        List available realtime models.

        Returns standardized model info compatible with the settings UI:
        [
            {
                "name": "model-id",
                "display_name": "Model Display Name",
                "description": "...",
                "capabilities": ["realtime_voice", "tool_calling", ...],
                "provider": "provider_name",
                "metadata": {...}
            }
        ]
        """
        ...

    @abstractmethod
    def get_voices(self) -> List[Dict[str, Any]]:
        """
        Get available voices for this provider.

        Returns list compatible with the settings UI voice selector:
        [
            {
                "voice_id": "voice-id",
                "name": "Voice Name",
                "description": "...",
                "language": "en",
                "gender": "female",
                "preview_url": "https://...",
                "recommended": True/False
            }
        ]

        May be dynamic (API call) or static (from config) depending on provider.
        """
        ...

    @abstractmethod
    async def create_session(
        self,
        config: RealtimeSessionConfig,
        on_event: Optional[Callable[[RealtimeEvent], Any]] = None,
    ) -> "RealtimeSession":
        """
        Create a new realtime voice session.

        Args:
            config: Session configuration
            on_event: Callback for normalized events

        Returns:
            RealtimeSession instance for audio streaming
        """
        ...

    def test_connection(self) -> Dict[str, Any]:
        """
        Test connection to the provider.

        Returns:
            {"success": bool, "message": str, ...}
        """
        try:
            # Basic validation - try to list models
            models = self.list_models()
            return {
                "success": True,
                "message": f"Connected to {self.display_name}",
                "models_available": len(models),
            }
        except Exception as e:
            return {
                "success": False,
                "message": f"Failed to connect: {str(e)}",
            }

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get metadata for a specific model."""
        models = self.list_models()
        for model in models:
            if model.get("name") == model_name:
                return model.get("metadata", {})
        return {}

    def _standardize_model_info(self, model_data: Dict[str, Any]) -> Dict[str, Any]:
        """Standardize model information for the settings UI."""
        return {
            "name": model_data.get("name", ""),
            "display_name": model_data.get("display_name", model_data.get("name", "")),
            "description": model_data.get("description", ""),
            "provider": self.provider_name,
            "capabilities": model_data.get("capabilities", ["realtime_voice"]),
            "metadata": model_data.get("metadata", {}),
        }

    def _standardize_voice_info(self, voice_data: Dict[str, Any]) -> Dict[str, Any]:
        """Standardize voice information for the settings UI."""
        return {
            "voice_id": voice_data.get("voice_id") or voice_data.get("id", ""),
            "name": voice_data.get("name", ""),
            "description": voice_data.get("description", ""),
            "language": voice_data.get("language", "en"),
            "gender": voice_data.get("gender"),
            "preview_url": voice_data.get("preview_url"),
            "recommended": voice_data.get("recommended", False),
        }


class RealtimeSession(ABC):
    """
    Abstract base for an active realtime voice session.

    Handles the WebSocket connection and audio streaming.
    """

    @abstractmethod
    async def connect(self) -> str:
        """
        Connect to the provider and establish session.

        Returns session ID.
        """
        ...

    @abstractmethod
    async def send_audio(self, audio_data: bytes):
        """
        Send audio data to the provider.

        Audio format should match config.input_format and config.input_sample_rate.
        """
        ...

    @abstractmethod
    async def send_text(self, text: str):
        """Send a text message (bypasses STT)."""
        ...

    @abstractmethod
    async def commit_audio(self):
        """
        Commit the audio buffer and trigger processing.

        Some providers (OpenAI) require explicit commit, others process continuously.
        """
        ...

    @abstractmethod
    async def cancel_response(self):
        """Cancel the current agent response."""
        ...

    @abstractmethod
    async def send_tool_result(self, tool_call_id: str, result: Any):
        """Send the result of a tool call back to the provider."""
        ...

    @abstractmethod
    async def disconnect(self):
        """Disconnect from the provider."""
        ...

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """Check if session is connected."""
        ...

    def on(self, event_type: str, handler: Callable):
        """Register an event handler (provider-specific implementation)."""
        raise NotImplementedError("Subclass must implement on()")

    def off(self, event_type: str, handler: Optional[Callable] = None):
        """Remove an event handler."""
        raise NotImplementedError("Subclass must implement off()")
