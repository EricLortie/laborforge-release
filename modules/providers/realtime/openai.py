"""
OpenAI Realtime Voice Provider

Implementation of RealtimeVoiceProvider for OpenAI's Realtime API.
~300-500ms end-to-end latency with native tool calling.

Voices are static (predefined by OpenAI), returned via get_voices().
"""

import logging
import json
import asyncio
import base64
from typing import Dict, Any, List, Optional, Callable
from dataclasses import dataclass

from modules.providers.realtime.base import (
    RealtimeVoiceProvider,
    RealtimeSession,
    RealtimeSessionConfig,
    RealtimeEvent,
)

logger = logging.getLogger(__name__)

# OpenAI Realtime voices (static, defined by OpenAI)
OPENAI_REALTIME_VOICES = [
    {"id": "alloy", "name": "Alloy", "description": "Neutral voice", "gender": "neutral"},
    {"id": "ash", "name": "Ash", "description": "Warm, engaging voice", "gender": "neutral"},
    {"id": "ballad", "name": "Ballad", "description": "Melodic voice", "gender": "neutral"},
    {"id": "coral", "name": "Coral", "description": "Clear, professional voice", "gender": "neutral"},
    {"id": "echo", "name": "Echo", "description": "Resonant voice", "gender": "neutral"},
    {"id": "sage", "name": "Sage", "description": "Wise, thoughtful voice", "gender": "neutral"},
    {"id": "shimmer", "name": "Shimmer", "description": "Bright, energetic voice", "gender": "neutral"},
    {"id": "verse", "name": "Verse", "description": "Expressive voice", "gender": "neutral"},
    {"id": "marin", "name": "Marin", "description": "Natural assistant voice", "gender": "neutral", "recommended": True},
    {"id": "cedar", "name": "Cedar", "description": "Calm, reliable voice", "gender": "neutral", "recommended": True},
]

# OpenAI Realtime models
OPENAI_REALTIME_MODELS = [
    {
        "name": "gpt-realtime",
        "display_name": "GPT Realtime",
        "description": "Latest OpenAI realtime model for voice chat",
        "capabilities": ["realtime_voice", "tool_calling", "streaming"],
    },
    {
        "name": "gpt-4o-realtime-preview",
        "display_name": "GPT-4o Realtime Preview",
        "description": "Preview version of GPT-4o realtime",
        "capabilities": ["realtime_voice", "tool_calling", "streaming"],
    },
]


class OpenAIRealtimeProvider(RealtimeVoiceProvider):
    """
    OpenAI Realtime API provider.

    Provides single-hop voice chat with native tool calling.
    """

    WEBSOCKET_URL = "wss://api.openai.com/v1/realtime"

    def __init__(
        self,
        api_key: str,
        base_url: Optional[str] = None,
        **kwargs: Any
    ):
        super().__init__(api_key, base_url or self.WEBSOCKET_URL, **kwargs)

    @property
    def provider_name(self) -> str:
        return "openai_realtime"

    @property
    def display_name(self) -> str:
        return "OpenAI Realtime"

    def list_models(self) -> List[Dict[str, Any]]:
        """
        List available OpenAI Realtime models.

        OpenAI Realtime models are predefined (no API discovery).
        """
        return [self._standardize_model_info(m) for m in OPENAI_REALTIME_MODELS]

    def get_voices(self) -> List[Dict[str, Any]]:
        """
        Get available voices for OpenAI Realtime.

        OpenAI Realtime voices are static (no API discovery).
        Returns the predefined list.
        """
        return [self._standardize_voice_info(v) for v in OPENAI_REALTIME_VOICES]

    async def create_session(
        self,
        config: RealtimeSessionConfig,
        on_event: Optional[Callable[[RealtimeEvent], Any]] = None,
    ) -> "OpenAIRealtimeSession":
        """Create a new OpenAI Realtime session."""
        session = OpenAIRealtimeSession(
            api_key=self.api_key,
            base_url=self.base_url,
            config=config,
            on_event=on_event,
        )
        return session


class OpenAIRealtimeSession(RealtimeSession):
    """
    Active OpenAI Realtime voice session.

    Manages WebSocket connection and audio streaming.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str,
        config: RealtimeSessionConfig,
        on_event: Optional[Callable[[RealtimeEvent], Any]] = None,
    ):
        self.api_key = api_key
        self.base_url = base_url
        self.config = config
        self._on_event = on_event
        self._ws = None
        self._session_id: Optional[str] = None
        self._event_handlers: Dict[str, List[Callable]] = {}
        self._message_task = None

    async def connect(self) -> str:
        """Connect to OpenAI Realtime API."""
        try:
            import websockets
        except ImportError:
            raise ImportError("websockets package required for OpenAI Realtime API")

        # Determine model from config or default
        model = self.config.extra.get("model", "gpt-realtime")
        url = f"{self.base_url}?model={model}"

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "OpenAI-Beta": "realtime=v1",
        }

        logger.info(f"[OPENAI_REALTIME] Connecting to {url}")

        self._ws = await websockets.connect(
            url,
            additional_headers=headers,
            ping_interval=30,
            ping_timeout=10,
        )

        # Start message handler
        self._message_task = asyncio.create_task(self._message_loop())

        # Configure session
        await self._configure_session()

        logger.info(f"[OPENAI_REALTIME] Connected, session={self._session_id}")
        return self._session_id or ""

    async def _configure_session(self):
        """Send session configuration to OpenAI."""
        session_update = {
            "type": "session.update",
            "session": {
                "voice": self.config.voice_id,
                "instructions": self.config.instructions,
                "input_audio_format": self.config.input_format,
                "output_audio_format": self.config.output_format,
                "temperature": self.config.temperature,
            }
        }

        if self.config.tools and self.config.enable_tools:
            session_update["session"]["tools"] = self.config.tools

        if self.config.vad_enabled:
            session_update["session"]["turn_detection"] = {
                "type": "server_vad",
                "threshold": self.config.vad_threshold,
                "prefix_padding_ms": 300,
                "silence_duration_ms": self.config.vad_silence_duration_ms,
            }

        # Transcription settings
        if self.config.extra.get("transcription_model"):
            session_update["session"]["input_audio_transcription"] = {
                "model": self.config.extra["transcription_model"]
            }

        await self._send(session_update)

    async def _message_loop(self):
        """Handle incoming messages from WebSocket."""
        try:
            async for message in self._ws:
                try:
                    data = json.loads(message)
                    event_type = data.get("type", "unknown")

                    # Normalize event to provider-agnostic format
                    normalized = self._normalize_event(event_type, data)

                    # Handle session creation
                    if event_type == "session.created":
                        self._session_id = data.get("session", {}).get("id")

                    # Call normalized event callback
                    if self._on_event and normalized:
                        try:
                            if asyncio.iscoroutinefunction(self._on_event):
                                await self._on_event(normalized)
                            else:
                                self._on_event(normalized)
                        except Exception as e:
                            logger.error(f"[OPENAI_REALTIME] Event callback error: {e}")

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
                            logger.error(f"[OPENAI_REALTIME] Handler error: {e}")

                except json.JSONDecodeError as e:
                    logger.error(f"[OPENAI_REALTIME] Invalid JSON: {e}")

        except Exception as e:
            logger.error(f"[OPENAI_REALTIME] Message loop error: {e}")
        finally:
            logger.info("[OPENAI_REALTIME] Message loop ended")

    def _normalize_event(self, event_type: str, data: Dict[str, Any]) -> Optional[RealtimeEvent]:
        """Normalize OpenAI event to provider-agnostic format."""
        # Map OpenAI events to normalized types
        event_map = {
            "session.created": "session_created",
            "session.updated": "session_updated",
            "input_audio_buffer.speech_started": "speech_started",
            "input_audio_buffer.speech_stopped": "speech_ended",
            "conversation.item.input_audio_transcription.completed": "transcript",
            "response.audio.delta": "response_audio",
            "response.audio_transcript.delta": "response_text",
            "response.text.delta": "response_text",
            "response.function_call_arguments.done": "tool_call",
            "response.done": "response_done",
            "error": "error",
        }

        normalized_type = event_map.get(event_type)
        if not normalized_type:
            return None

        # Extract relevant data
        event_data = {}
        if normalized_type == "response_audio":
            event_data["audio"] = data.get("delta", "")  # base64
        elif normalized_type == "transcript":
            event_data["text"] = data.get("transcript", "")
            event_data["is_final"] = True
        elif normalized_type == "response_text":
            event_data["text"] = data.get("delta", "") or data.get("text", "")
        elif normalized_type == "tool_call":
            event_data["tool_call_id"] = data.get("call_id")
            event_data["name"] = data.get("name")
            event_data["arguments"] = data.get("arguments", "{}")
        elif normalized_type == "error":
            event_data["message"] = data.get("error", {}).get("message", str(data))

        return RealtimeEvent(
            type=normalized_type,
            data=event_data,
            provider_type=event_type,
        )

    async def _send(self, data: Dict[str, Any]):
        """Send message to WebSocket."""
        if not self._ws:
            raise RuntimeError("Not connected to OpenAI Realtime API")
        await self._ws.send(json.dumps(data))

    async def send_audio(self, audio_data: bytes):
        """Send audio data to OpenAI Realtime."""
        await self._send({
            "type": "input_audio_buffer.append",
            "audio": base64.b64encode(audio_data).decode("ascii"),
        })

    async def send_text(self, text: str):
        """Send text message."""
        await self._send({
            "type": "conversation.item.create",
            "item": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": text}],
            }
        })
        await self._send({"type": "response.create"})

    async def commit_audio(self):
        """Commit audio buffer and trigger response."""
        await self._send({"type": "input_audio_buffer.commit"})
        await self._send({"type": "response.create"})

    async def cancel_response(self):
        """Cancel current response."""
        await self._send({"type": "response.cancel"})

    async def send_tool_result(self, tool_call_id: str, result: Any):
        """Send tool result back to OpenAI."""
        await self._send({
            "type": "conversation.item.create",
            "item": {
                "type": "function_call_output",
                "call_id": tool_call_id,
                "output": json.dumps(result) if not isinstance(result, str) else result,
            }
        })
        await self._send({"type": "response.create"})

    async def disconnect(self):
        """Disconnect from OpenAI Realtime."""
        if self._message_task:
            self._message_task.cancel()
            try:
                await self._message_task
            except asyncio.CancelledError:
                pass
        if self._ws:
            await self._ws.close()
            self._ws = None
            self._session_id = None
        logger.info("[OPENAI_REALTIME] Disconnected")

    @property
    def is_connected(self) -> bool:
        return self._ws is not None and self._ws.open

    def on(self, event_type: str, handler: Callable):
        """Register event handler for raw OpenAI events."""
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
class Client(OpenAIRealtimeProvider):
    """Alias for registry compatibility."""
    pass
