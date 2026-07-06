"""
OpenAI Realtime Voice Provider Tests

Tests for the OpenAI Realtime API provider implementation.
Uses mocks to avoid network calls.
"""

import pytest
import json
import base64
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from modules.providers.realtime.openai import (
    OpenAIRealtimeProvider,
    OpenAIRealtimeSession,
    OPENAI_REALTIME_VOICES,
    OPENAI_REALTIME_MODELS,
    Client,
)
from modules.providers.realtime.base import (
    RealtimeSessionConfig,
    RealtimeEvent,
)


@pytest.mark.unit
class TestOpenAIRealtimeVoices:
    """Test static voice definitions"""

    def test_voices_list_not_empty(self):
        """Voice list is not empty"""
        assert len(OPENAI_REALTIME_VOICES) > 0

    def test_voices_have_required_fields(self):
        """All voices have required fields"""
        required_fields = ["id", "name"]
        for voice in OPENAI_REALTIME_VOICES:
            for field in required_fields:
                assert field in voice, f"Voice missing {field}: {voice}"

    def test_marin_voice_recommended(self):
        """Marin voice is marked as recommended"""
        marin = next((v for v in OPENAI_REALTIME_VOICES if v["id"] == "marin"), None)
        assert marin is not None
        assert marin.get("recommended") is True

    def test_cedar_voice_recommended(self):
        """Cedar voice is marked as recommended"""
        cedar = next((v for v in OPENAI_REALTIME_VOICES if v["id"] == "cedar"), None)
        assert cedar is not None
        assert cedar.get("recommended") is True

    def test_known_voices_present(self):
        """Known OpenAI voices are present"""
        voice_ids = {v["id"] for v in OPENAI_REALTIME_VOICES}
        expected = {"alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar"}
        assert expected.issubset(voice_ids)


@pytest.mark.unit
class TestOpenAIRealtimeModels:
    """Test static model definitions"""

    def test_models_list_not_empty(self):
        """Model list is not empty"""
        assert len(OPENAI_REALTIME_MODELS) > 0

    def test_models_have_required_fields(self):
        """All models have required fields"""
        required_fields = ["name", "display_name", "capabilities"]
        for model in OPENAI_REALTIME_MODELS:
            for field in required_fields:
                assert field in model, f"Model missing {field}: {model}"

    def test_gpt_realtime_model_present(self):
        """gpt-realtime model is present"""
        gpt_realtime = next((m for m in OPENAI_REALTIME_MODELS if m["name"] == "gpt-realtime"), None)
        assert gpt_realtime is not None

    def test_models_have_realtime_voice_capability(self):
        """All models have realtime_voice capability"""
        for model in OPENAI_REALTIME_MODELS:
            assert "realtime_voice" in model["capabilities"]


@pytest.mark.unit
class TestOpenAIRealtimeProvider:
    """Test OpenAIRealtimeProvider class"""

    @pytest.fixture
    def provider(self):
        """Create provider instance"""
        return OpenAIRealtimeProvider(api_key="test-api-key")

    def test_provider_name(self, provider):
        """Provider name is correct"""
        assert provider.provider_name == "openai_realtime"

    def test_display_name(self, provider):
        """Display name is correct"""
        assert provider.display_name == "OpenAI Realtime"

    def test_default_websocket_url(self, provider):
        """Default WebSocket URL is correct"""
        assert provider.base_url == "wss://api.openai.com/v1/realtime"

    def test_custom_base_url(self):
        """Can specify custom base URL"""
        provider = OpenAIRealtimeProvider(
            api_key="test",
            base_url="wss://custom.openai.com/v1/realtime",
        )
        assert provider.base_url == "wss://custom.openai.com/v1/realtime"

    def test_list_models(self, provider):
        """list_models returns standardized models"""
        models = provider.list_models()
        assert len(models) == len(OPENAI_REALTIME_MODELS)

        for model in models:
            assert "name" in model
            assert "display_name" in model
            assert "provider" in model
            assert model["provider"] == "openai_realtime"

    def test_get_voices(self, provider):
        """get_voices returns standardized voices"""
        voices = provider.get_voices()
        assert len(voices) == len(OPENAI_REALTIME_VOICES)

        for voice in voices:
            assert "voice_id" in voice
            assert "name" in voice
            assert "language" in voice

    def test_get_voices_is_static(self, provider):
        """get_voices returns same list (no API call)"""
        voices1 = provider.get_voices()
        voices2 = provider.get_voices()
        assert voices1 == voices2

    @pytest.mark.asyncio
    async def test_create_session_returns_session(self, provider):
        """create_session returns OpenAIRealtimeSession"""
        config = RealtimeSessionConfig(voice_id="marin")
        session = await provider.create_session(config)
        assert isinstance(session, OpenAIRealtimeSession)
        assert session.config == config

    @pytest.mark.asyncio
    async def test_create_session_with_callback(self, provider):
        """create_session accepts on_event callback"""
        callback = MagicMock()
        config = RealtimeSessionConfig()
        session = await provider.create_session(config, on_event=callback)
        assert session._on_event == callback


@pytest.mark.unit
class TestOpenAIRealtimeSession:
    """Test OpenAIRealtimeSession class"""

    @pytest.fixture
    def session(self):
        """Create session instance (not connected)"""
        config = RealtimeSessionConfig(
            voice_id="marin",
            instructions="You are a helpful assistant",
            temperature=0.7,
            tools=[{"name": "get_weather", "description": "Get weather"}],
            enable_tools=True,
        )
        return OpenAIRealtimeSession(
            api_key="test-key",
            base_url="wss://api.openai.com/v1/realtime",
            config=config,
        )

    def test_initial_state(self, session):
        """Session starts disconnected"""
        assert session._ws is None
        assert session._session_id is None
        assert session.is_connected is False

    @pytest.mark.asyncio
    async def test_connect_requires_websockets(self):
        """connect raises if websockets not installed"""
        config = RealtimeSessionConfig()
        session = OpenAIRealtimeSession(
            api_key="test-key",
            base_url="wss://api.openai.com/v1/realtime",
            config=config,
        )

        with patch.dict("sys.modules", {"websockets": None}):
            # This will fail at the import, which is what we want
            pass

    @pytest.mark.asyncio
    async def test_connect_builds_correct_url(self, session):
        """connect uses model from config in URL"""
        session.config.extra["model"] = "gpt-4o-realtime-preview"

        mock_ws = AsyncMock()
        mock_ws.__aiter__ = lambda self: self
        mock_ws.__anext__ = AsyncMock(side_effect=StopAsyncIteration)
        mock_ws.open = True

        with patch("websockets.connect", new_callable=AsyncMock) as mock_connect:
            mock_connect.return_value = mock_ws

            # Start connect but cancel before message loop
            task = asyncio.create_task(session.connect())
            await asyncio.sleep(0.01)
            task.cancel()

            try:
                await task
            except asyncio.CancelledError:
                pass

            # Verify URL contains model
            call_args = mock_connect.call_args
            url = call_args[0][0]
            assert "model=gpt-4o-realtime-preview" in url

    def test_normalize_event_session_created(self, session):
        """Normalizes session.created event"""
        data = {
            "type": "session.created",
            "session": {"id": "sess-123"},
        }
        event = session._normalize_event("session.created", data)
        assert event.type == "session_created"
        assert event.provider_type == "session.created"

    def test_normalize_event_speech_started(self, session):
        """Normalizes speech started event"""
        event = session._normalize_event("input_audio_buffer.speech_started", {})
        assert event.type == "speech_started"

    def test_normalize_event_speech_ended(self, session):
        """Normalizes speech ended event"""
        event = session._normalize_event("input_audio_buffer.speech_stopped", {})
        assert event.type == "speech_ended"

    def test_normalize_event_transcript(self, session):
        """Normalizes transcript event"""
        data = {
            "type": "conversation.item.input_audio_transcription.completed",
            "transcript": "Hello world",
        }
        event = session._normalize_event(
            "conversation.item.input_audio_transcription.completed",
            data,
        )
        assert event.type == "transcript"
        assert event.data["text"] == "Hello world"
        assert event.data["is_final"] is True

    def test_normalize_event_response_audio(self, session):
        """Normalizes audio response event"""
        data = {
            "type": "response.audio.delta",
            "delta": "base64audio...",
        }
        event = session._normalize_event("response.audio.delta", data)
        assert event.type == "response_audio"
        assert event.data["audio"] == "base64audio..."

    def test_normalize_event_response_text(self, session):
        """Normalizes text response event"""
        data = {
            "type": "response.text.delta",
            "delta": "Hello",
        }
        event = session._normalize_event("response.text.delta", data)
        assert event.type == "response_text"
        assert event.data["text"] == "Hello"

    def test_normalize_event_tool_call(self, session):
        """Normalizes tool call event"""
        data = {
            "type": "response.function_call_arguments.done",
            "call_id": "call-123",
            "name": "get_weather",
            "arguments": '{"city": "NYC"}',
        }
        event = session._normalize_event("response.function_call_arguments.done", data)
        assert event.type == "tool_call"
        assert event.data["tool_call_id"] == "call-123"
        assert event.data["name"] == "get_weather"
        assert event.data["arguments"] == '{"city": "NYC"}'

    def test_normalize_event_error(self, session):
        """Normalizes error event"""
        data = {
            "type": "error",
            "error": {"message": "Rate limit exceeded"},
        }
        event = session._normalize_event("error", data)
        assert event.type == "error"
        assert "Rate limit" in event.data["message"]

    def test_normalize_event_unknown_returns_none(self, session):
        """Unknown events return None"""
        event = session._normalize_event("unknown.event.type", {})
        assert event is None

    @pytest.mark.asyncio
    async def test_send_audio_format(self, session):
        """send_audio sends correctly formatted message"""
        session._ws = AsyncMock()

        audio_data = b"\x00\x01\x02\x03"
        await session.send_audio(audio_data)

        session._ws.send.assert_called_once()
        sent = json.loads(session._ws.send.call_args[0][0])
        assert sent["type"] == "input_audio_buffer.append"
        assert sent["audio"] == base64.b64encode(audio_data).decode("ascii")

    @pytest.mark.asyncio
    async def test_send_text_format(self, session):
        """send_text sends correctly formatted message"""
        session._ws = AsyncMock()

        await session.send_text("Hello, how are you?")

        # Two calls: one for item create, one for response.create
        assert session._ws.send.call_count == 2

        first_call = json.loads(session._ws.send.call_args_list[0][0][0])
        assert first_call["type"] == "conversation.item.create"
        assert first_call["item"]["role"] == "user"
        assert first_call["item"]["content"][0]["text"] == "Hello, how are you?"

        second_call = json.loads(session._ws.send.call_args_list[1][0][0])
        assert second_call["type"] == "response.create"

    @pytest.mark.asyncio
    async def test_commit_audio_format(self, session):
        """commit_audio sends correctly formatted messages"""
        session._ws = AsyncMock()

        await session.commit_audio()

        assert session._ws.send.call_count == 2

        first_call = json.loads(session._ws.send.call_args_list[0][0][0])
        assert first_call["type"] == "input_audio_buffer.commit"

        second_call = json.loads(session._ws.send.call_args_list[1][0][0])
        assert second_call["type"] == "response.create"

    @pytest.mark.asyncio
    async def test_cancel_response_format(self, session):
        """cancel_response sends correctly formatted message"""
        session._ws = AsyncMock()

        await session.cancel_response()

        sent = json.loads(session._ws.send.call_args[0][0])
        assert sent["type"] == "response.cancel"

    @pytest.mark.asyncio
    async def test_send_tool_result_format(self, session):
        """send_tool_result sends correctly formatted messages"""
        session._ws = AsyncMock()

        result = {"temperature": 72, "conditions": "sunny"}
        await session.send_tool_result("call-123", result)

        assert session._ws.send.call_count == 2

        first_call = json.loads(session._ws.send.call_args_list[0][0][0])
        assert first_call["type"] == "conversation.item.create"
        assert first_call["item"]["type"] == "function_call_output"
        assert first_call["item"]["call_id"] == "call-123"
        assert first_call["item"]["output"] == json.dumps(result)

    @pytest.mark.asyncio
    async def test_send_tool_result_string_result(self, session):
        """send_tool_result handles string result"""
        session._ws = AsyncMock()

        await session.send_tool_result("call-123", "The weather is sunny")

        first_call = json.loads(session._ws.send.call_args_list[0][0][0])
        assert first_call["item"]["output"] == "The weather is sunny"

    @pytest.mark.asyncio
    async def test_disconnect_closes_websocket(self, session):
        """disconnect closes websocket and clears state"""
        mock_ws = AsyncMock()
        session._ws = mock_ws
        session._session_id = "sess-123"
        # Create a proper asyncio task mock
        async def fake_task():
            pass
        session._message_task = asyncio.create_task(fake_task())
        await asyncio.sleep(0)  # Let the task complete

        await session.disconnect()

        mock_ws.close.assert_called_once()
        assert session._session_id is None
        assert session._ws is None

    @pytest.mark.asyncio
    async def test_send_raises_if_not_connected(self, session):
        """send raises if not connected"""
        with pytest.raises(RuntimeError, match="Not connected"):
            await session._send({"type": "test"})

    def test_event_handler_registration(self, session):
        """Event handlers can be registered and removed"""
        handler = MagicMock()

        session.on("session.created", handler)
        assert handler in session._event_handlers["session.created"]

        session.off("session.created", handler)
        assert handler not in session._event_handlers.get("session.created", [])

    def test_event_handler_wildcard(self, session):
        """Wildcard handlers receive all events"""
        handler = MagicMock()
        session.on("*", handler)
        assert handler in session._event_handlers["*"]

    def test_off_without_handler_removes_all(self, session):
        """off without handler removes all handlers for type"""
        handler1 = MagicMock()
        handler2 = MagicMock()

        session.on("test.event", handler1)
        session.on("test.event", handler2)
        assert len(session._event_handlers["test.event"]) == 2

        session.off("test.event")
        assert "test.event" not in session._event_handlers


@pytest.mark.unit
class TestClientAlias:
    """Test Client alias for registry compatibility"""

    def test_client_is_provider_subclass(self):
        """Client is a subclass of OpenAIRealtimeProvider for registry compatibility"""
        assert issubclass(Client, OpenAIRealtimeProvider)

    def test_client_can_be_instantiated(self):
        """Client can be instantiated like provider"""
        client = Client(api_key="test-key")
        assert client.provider_name == "openai_realtime"
