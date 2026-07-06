"""
ElevenLabs Conversational AI Voice Provider

Implementation of RealtimeVoiceProvider for ElevenLabs Conversational AI.
~500-800ms end-to-end latency with 75ms TTS using Flash v2.5.

Voices are discovered dynamically from ElevenLabs API (account-specific).
"""

import logging
import json
import asyncio
import base64
import requests
from typing import Dict, Any, List, Optional, Callable

from modules.providers.realtime.base import (
    RealtimeVoiceProvider,
    RealtimeSession,
    RealtimeSessionConfig,
    RealtimeEvent,
)

logger = logging.getLogger(__name__)

# ElevenLabs ConvAI TTS models
ELEVENLABS_CONVAI_MODELS = [
    {
        "name": "eleven_flash_v2_5",
        "display_name": "Eleven Flash v2.5",
        "description": "Ultra-low latency TTS (75ms). Optimized for real-time conversation.",
        "capabilities": ["realtime_voice", "streaming", "low_latency"],
        "metadata": {"latency_ms": 75},
    },
    {
        "name": "eleven_turbo_v2_5",
        "display_name": "Eleven Turbo v2.5",
        "description": "High quality with low latency. Balance of speed and fidelity.",
        "capabilities": ["realtime_voice", "streaming"],
    },
    {
        "name": "eleven_multilingual_v2",
        "display_name": "Eleven Multilingual v2",
        "description": "Best quality, supports 29 languages.",
        "capabilities": ["realtime_voice", "streaming", "multilingual"],
    },
]


class ElevenLabsConvAIProvider(RealtimeVoiceProvider):
    """
    ElevenLabs Conversational AI provider.

    Provides hybrid voice chat with ElevenLabs STT/TTS and external LLM.
    Voices are discovered dynamically from the ElevenLabs API.
    """

    REST_API_URL = "https://api.elevenlabs.io/v1"
    WEBSOCKET_URL = "wss://api.elevenlabs.io/v1/convai/conversation"

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str] = None,
        llm_api_key: Optional[str] = None,
        llm_provider: Optional[str] = None,
        llm_model: Optional[str] = None,
        **kwargs: Any
    ):
        super().__init__(api_key, base_url or self.WEBSOCKET_URL, **kwargs)
        self.rest_api_url = kwargs.get("rest_api_url", self.REST_API_URL)
        self.llm_api_key = llm_api_key
        # No hardcoded model fallback — the seed YAML must specify
        # ``voice_mode.realtime.elevenlabs_convai.llm_provider`` +
        # ``llm_model``. If either is missing we fail loud at init
        # rather than picking a vendor default that masks misconfiguration.
        if not llm_provider:
            raise ValueError(
                "ElevenLabsConvAIProvider requires llm_provider — set "
                "voice_mode.realtime.elevenlabs_convai.llm_provider in "
                "the agent or ecosystem settings YAML."
            )
        if not llm_model:
            raise ValueError(
                "ElevenLabsConvAIProvider requires llm_model — set "
                "voice_mode.realtime.elevenlabs_convai.llm_model in "
                "the agent or ecosystem settings YAML."
            )
        self.llm_provider = llm_provider
        self.llm_model = llm_model

    @property
    def provider_name(self) -> str:
        return "elevenlabs_convai"

    @property
    def display_name(self) -> str:
        return "ElevenLabs Conversational AI"

    def list_models(self) -> List[Dict[str, Any]]:
        """
        List available ElevenLabs ConvAI TTS models.

        These are the TTS models used in ConvAI mode.
        """
        return [self._standardize_model_info(m) for m in ELEVENLABS_CONVAI_MODELS]

    def get_voices(self) -> List[Dict[str, Any]]:
        """
        Get available voices from ElevenLabs API.

        Dynamically discovers voices for this API key (account-specific).
        """
        try:
            headers = {
                "xi-api-key": self.api_key,
                "Content-Type": "application/json",
            }

            response = requests.get(
                f"{self.rest_api_url}/voices",
                headers=headers,
                timeout=30,
            )
            response.raise_for_status()

            voices_data = response.json()
            voices = []

            for voice in voices_data.get("voices", []):
                voices.append(self._standardize_voice_info({
                    "voice_id": voice.get("voice_id", ""),
                    "name": voice.get("name", ""),
                    "description": voice.get("description", ""),
                    "language": self._extract_language(voice),
                    "gender": self._extract_gender(voice),
                    "preview_url": voice.get("preview_url"),
                    "recommended": voice.get("name", "").lower() in ["rachel", "josh", "bella"],
                }))

            logger.info(f"[ELEVENLABS_CONVAI] Discovered {len(voices)} voices")
            return voices

        except requests.exceptions.RequestException as e:
            logger.error(f"[ELEVENLABS_CONVAI] Failed to fetch voices: {e}")
            # Return empty list - UI will show error
            raise RuntimeError(f"Failed to fetch voices from ElevenLabs: {e}")

    def _extract_language(self, voice_data: Dict[str, Any]) -> str:
        """Extract primary language from voice data."""
        labels = voice_data.get("labels", {})
        if "language" in labels:
            return labels["language"]
        # Default to English
        return "en"

    def _extract_gender(self, voice_data: Dict[str, Any]) -> Optional[str]:
        """Extract gender from voice data."""
        labels = voice_data.get("labels", {})
        return labels.get("gender")

    async def create_session(
        self,
        config: RealtimeSessionConfig,
        on_event: Optional[Callable[[RealtimeEvent], Any]] = None,
    ) -> "ElevenLabsConvAISession":
        """Create a new ElevenLabs ConvAI session."""
        session = ElevenLabsConvAISession(
            api_key=self.api_key,
            base_url=self.base_url,
            config=config,
            llm_api_key=self.llm_api_key,
            llm_provider=self.llm_provider,
            llm_model=self.llm_model,
            on_event=on_event,
        )
        return session


class ElevenLabsConvAISession(RealtimeSession):
    """
    Active ElevenLabs ConvAI voice session.

    Manages WebSocket connection and audio streaming.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str,
        config: RealtimeSessionConfig,
        llm_api_key: Optional[str] = None,
        llm_provider: str = "openai",
        llm_model: str = "gpt-4o",
        on_event: Optional[Callable[[RealtimeEvent], Any]] = None,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.config = config
        self.llm_api_key = llm_api_key
        self.llm_provider = llm_provider
        self.llm_model = llm_model
        self._on_event = on_event
        self._ws = None
        self._conversation_id: Optional[str] = None
        self._event_handlers: Dict[str, List[Callable]] = {}
        self._message_task = None

    async def connect(self) -> str:
        """Connect to ElevenLabs ConvAI API."""
        try:
            import websockets
        except ImportError:
            raise ImportError("websockets package required for ElevenLabs ConvAI")

        headers = {
            "xi-api-key": self.api_key,
        }

        logger.info(f"[ELEVENLABS_CONVAI] Connecting to {self.base_url}")

        self._ws = await websockets.connect(
            self.base_url,
            additional_headers=headers,
            ping_interval=30,
            ping_timeout=10,
        )

        # Send initial configuration
        await self._send_init_config()

        # Start message handler
        self._message_task = asyncio.create_task(self._message_loop())

        logger.info(f"[ELEVENLABS_CONVAI] Connected, conversation={self._conversation_id}")
        return self._conversation_id or ""

    async def _send_init_config(self):
        """Send initial configuration to ElevenLabs."""
        # Get TTS model from config
        tts_model = self.config.extra.get("tts_model", "eleven_flash_v2_5")

        init_config = {
            "type": "conversation_initiation_client_data",
            "conversation_config": {
                "tts": {
                    "voice_id": self.config.voice_id,
                    "model_id": tts_model,
                },
                "stt": {
                    "language": self.config.language,
                },
                "llm": {
                    "provider": self.llm_provider,
                    "model": self.llm_model,
                },
                "turn_detection": {
                    "type": "server_vad",
                    "silence_duration_ms": self.config.vad_silence_duration_ms,
                },
            },
            "custom_llm_extra_body": {
                "instructions": self.config.instructions,
            }
        }

        if self.config.tools and self.config.enable_tools:
            init_config["custom_llm_extra_body"]["tools"] = self.config.tools

        await self._send(init_config)

    async def _message_loop(self):
        """Handle incoming messages from WebSocket."""
        try:
            async for message in self._ws:
                try:
                    # ElevenLabs sends both JSON and binary messages
                    if isinstance(message, bytes):
                        # Audio data
                        await self._handle_audio(message)
                        continue

                    data = json.loads(message)
                    event_type = data.get("type", "unknown")

                    # Normalize event
                    normalized = self._normalize_event(event_type, data)

                    # Handle conversation creation
                    if event_type == "conversation_initiation_metadata":
                        self._conversation_id = data.get("conversation_id")

                    # Call normalized event callback
                    if self._on_event and normalized:
                        try:
                            if asyncio.iscoroutinefunction(self._on_event):
                                await self._on_event(normalized)
                            else:
                                self._on_event(normalized)
                        except Exception as e:
                            logger.error(f"[ELEVENLABS_CONVAI] Event callback error: {e}")

                    # Call type-specific handlers
                    handlers = self._event_handlers.get(event_type, [])
                    handlers += self._event_handlers.get("*", [])
                    for handler in handlers:
                        try:
                            if asyncio.iscoroutinefunction(handler):
                                await handler(data)
                            else:
                                handler(data)
                        except Exception as e:
                            logger.error(f"[ELEVENLABS_CONVAI] Handler error: {e}")

                except json.JSONDecodeError as e:
                    logger.error(f"[ELEVENLABS_CONVAI] Invalid JSON: {e}")

        except Exception as e:
            logger.error(f"[ELEVENLABS_CONVAI] Message loop error: {e}")
        finally:
            logger.info("[ELEVENLABS_CONVAI] Message loop ended")

    async def _handle_audio(self, audio_bytes: bytes):
        """Handle incoming audio data."""
        normalized = RealtimeEvent(
            type="response_audio",
            data={"audio": audio_bytes, "format": "binary"},
            provider_type="audio_chunk",
        )

        if self._on_event:
            try:
                if asyncio.iscoroutinefunction(self._on_event):
                    await self._on_event(normalized)
                else:
                    self._on_event(normalized)
            except Exception as e:
                logger.error(f"[ELEVENLABS_CONVAI] Audio callback error: {e}")

    def _normalize_event(self, event_type: str, data: Dict[str, Any]) -> Optional[RealtimeEvent]:
        """Normalize ElevenLabs event to provider-agnostic format."""
        event_map = {
            "conversation_initiation_metadata": "session_created",
            "user_transcript": "transcript",
            "agent_response": "response_text",
            "tool_call": "tool_call",
            "interruption": "interrupted",
            "error": "error",
        }

        normalized_type = event_map.get(event_type)
        if not normalized_type:
            return None

        event_data = {}
        if normalized_type == "transcript":
            event_data["text"] = data.get("user_transcription", "")
            event_data["is_final"] = True
        elif normalized_type == "response_text":
            event_data["text"] = data.get("text", "")
        elif normalized_type == "tool_call":
            event_data["tool_call_id"] = data.get("tool_call_id")
            event_data["name"] = data.get("name") or data.get("function", {}).get("name")
            event_data["arguments"] = data.get("arguments") or data.get("function", {}).get("arguments", "{}")
        elif normalized_type == "error":
            event_data["message"] = data.get("message", str(data))

        return RealtimeEvent(
            type=normalized_type,
            data=event_data,
            provider_type=event_type,
        )

    async def _send(self, data: Dict[str, Any]):
        """Send message to WebSocket."""
        if not self._ws:
            raise RuntimeError("Not connected to ElevenLabs ConvAI")
        await self._ws.send(json.dumps(data))

    async def send_audio(self, audio_data: bytes):
        """Send audio data to ElevenLabs ConvAI."""
        # ElevenLabs expects base64-encoded audio in JSON
        await self._send({
            "type": "user_audio_chunk",
            "user_audio_chunk": base64.b64encode(audio_data).decode("ascii"),
        })

    async def send_text(self, text: str):
        """Send text message."""
        await self._send({
            "type": "user_message",
            "text": text,
        })

    async def commit_audio(self):
        """
        Commit audio buffer.

        ElevenLabs processes audio continuously, so this is a no-op.
        Kept for API compatibility.
        """
        pass

    async def cancel_response(self):
        """Interrupt current response."""
        await self._send({"type": "user_interruption"})

    async def send_tool_result(self, tool_call_id: str, result: Any):
        """Send tool result back to ElevenLabs."""
        await self._send({
            "type": "tool_result",
            "tool_call_id": tool_call_id,
            "result": json.dumps(result) if not isinstance(result, str) else result,
        })

    async def disconnect(self):
        """Disconnect from ElevenLabs ConvAI."""
        if self._message_task:
            self._message_task.cancel()
            try:
                await self._message_task
            except asyncio.CancelledError:
                pass
        if self._ws:
            await self._ws.close()
            self._ws = None
            self._conversation_id = None
        logger.info("[ELEVENLABS_CONVAI] Disconnected")

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and self._ws.open

    def on(self, event_type: str, handler: Callable):
        """Register event handler."""
        if event_type not in self._event_handlers:
            self._event_handlers[event_type] = []
        self._event_handlers[event_type].append(handler)

    def off(self, event_type: str, handler: Optional[Callable] = None):
        """Remove event handler."""
        if handler:
            if event_type in self._event_handlers:
                self._event_handlers[event_type] = [
                    h for h in self._event_handlers[event_type] if h != handler
                ]
        else:
            self._event_handlers.pop(event_type, None)


# Provider client class for registry compatibility
class Client(ElevenLabsConvAIProvider):
    """Alias for registry compatibility."""
    pass
