"""
ElevenLabs Conversational AI Voice Provider Tests

Tests for the ElevenLabs ConvAI provider implementation.
Uses mocks to avoid network calls.
"""

import pytest
import json
import base64
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from modules.providers.realtime.elevenlabs import (
    ElevenLabsConvAIProvider,
    ElevenLabsConvAISession,
    ELEVENLABS_CONVAI_MODELS,
    Client,
)
from modules.providers.realtime.base import (
    RealtimeSessionConfig,
    RealtimeEvent,
)


@pytest.mark.unit
class TestElevenLabsConvAIModels:
    """Test static model definitions"""

    def test_models_list_not_empty(self):
        """Model list is not empty"""
        assert len(ELEVENLABS_CONVAI_MODELS) > 0

    def test_models_have_required_fields(self):
        """All models have required fields"""
        required_fields = ["name", "display_name", "capabilities"]
        for model in ELEVENLABS_CONVAI_MODELS:
            for field in required_fields:
                assert field in model, f"Model missing {field}: {model}"

    def test_flash_model_present(self):
        """eleven_flash_v2_5 model is present"""
        flash = next((m for m in ELEVENLABS_CONVAI_MODELS if m["name"] == "eleven_flash_v2_5"), None)
        assert flash is not None
        assert "low_latency" in flash["capabilities"]

    def test_flash_model_has_latency_metadata(self):
        """Flash model has latency metadata"""
        flash = next((m for m in ELEVENLABS_CONVAI_MODELS if m["name"] == "eleven_flash_v2_5"), None)
        assert flash["metadata"]["latency_ms"] == 75

    def test_multilingual_model_present(self):
        """eleven_multilingual_v2 model is present"""
        multilingual = next((m for m in ELEVENLABS_CONVAI_MODELS if m["name"] == "eleven_multilingual_v2"), None)
        assert multilingual is not None
        assert "multilingual" in multilingual["capabilities"]


@pytest.mark.unit
class TestElevenLabsConvAIProvider:
    """Test ElevenLabsConvAIProvider class"""

    @pytest.fixture
    def provider(self):
        """Create provider instance.

        llm_provider + llm_model are required (no Python defaults — the
        seed YAML must supply them). Test fixtures pass literal models
        as input data, which is legitimate (per the platform policy
        scoped to non-test code).
        """
        return ElevenLabsConvAIProvider(
            api_key="test-api-key",
            llm_provider="openai",
            llm_model="gpt-4o",
        )

    def test_provider_name(self, provider):
        """Provider name is correct"""
        assert provider.provider_name == "elevenlabs_convai"

    def test_display_name(self, provider):
        """Display name is correct"""
        assert provider.display_name == "ElevenLabs Conversational AI"

    def test_default_urls(self, provider):
        """Default URLs are correct"""
        assert provider.base_url == "wss://api.elevenlabs.io/v1/convai/conversation"
        assert provider.rest_api_url == "https://api.elevenlabs.io/v1"

    def test_custom_base_url(self):
        """Can specify custom base URL"""
        provider = ElevenLabsConvAIProvider(
            api_key="test",
            base_url="wss://custom.elevenlabs.io/v1/convai/conversation",
            llm_provider="openai",
            llm_model="gpt-4o",
        )
        assert provider.base_url == "wss://custom.elevenlabs.io/v1/convai/conversation"

    def test_llm_configuration(self):
        """LLM configuration is stored"""
        provider = ElevenLabsConvAIProvider(
            api_key="test",
            llm_api_key="llm-key",
            llm_provider="anthropic",
            llm_model="claude-3-5-sonnet",
        )
        assert provider.llm_api_key == "llm-key"
        assert provider.llm_provider == "anthropic"
        assert provider.llm_model == "claude-3-5-sonnet"

    def test_requires_llm_provider(self):
        """llm_provider is required — no Python default. The seed YAML
        must supply voice_mode.realtime.elevenlabs_convai.llm_provider."""
        with pytest.raises(ValueError, match="llm_provider"):
            ElevenLabsConvAIProvider(
                api_key="test",
                llm_model="gpt-4o",
                # llm_provider intentionally omitted
            )

    def test_requires_llm_model(self):
        """llm_model is required — no Python default. The seed YAML
        must supply voice_mode.realtime.elevenlabs_convai.llm_model."""
        with pytest.raises(ValueError, match="llm_model"):
            ElevenLabsConvAIProvider(
                api_key="test",
                llm_provider="openai",
                # llm_model intentionally omitted
            )

    def test_list_models(self, provider):
        """list_models returns standardized models"""
        models = provider.list_models()
        assert len(models) == len(ELEVENLABS_CONVAI_MODELS)

        for model in models:
            assert "name" in model
            assert "display_name" in model
            assert "provider" in model
            assert model["provider"] == "elevenlabs_convai"

    def test_get_voices_makes_api_call(self, provider):
        """get_voices calls ElevenLabs API"""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "voices": [
                {
                    "voice_id": "voice-1",
                    "name": "Rachel",
                    "description": "Professional female voice",
                    "labels": {"language": "en", "gender": "female"},
                    "preview_url": "https://example.com/preview.mp3",
                },
                {
                    "voice_id": "voice-2",
                    "name": "Josh",
                    "description": "Friendly male voice",
                    "labels": {"gender": "male"},
                },
            ]
        }
        mock_response.raise_for_status = MagicMock()

        with patch("requests.get", return_value=mock_response) as mock_get:
            voices = provider.get_voices()

            mock_get.assert_called_once()
            call_args = mock_get.call_args
            assert "voices" in call_args[0][0]
            assert call_args[1]["headers"]["xi-api-key"] == "test-api-key"

            assert len(voices) == 2
            assert voices[0]["voice_id"] == "voice-1"
            assert voices[0]["name"] == "Rachel"
            assert voices[0]["language"] == "en"
            assert voices[0]["gender"] == "female"

    def test_get_voices_marks_recommended(self, provider):
        """get_voices marks recommended voices"""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "voices": [
                {"voice_id": "v1", "name": "Rachel", "labels": {}},
                {"voice_id": "v2", "name": "Josh", "labels": {}},
                {"voice_id": "v3", "name": "Bella", "labels": {}},
                {"voice_id": "v4", "name": "Other", "labels": {}},
            ]
        }
        mock_response.raise_for_status = MagicMock()

        with patch("requests.get", return_value=mock_response):
            voices = provider.get_voices()

            # Rachel, Josh, and Bella should be recommended
            rachel = next(v for v in voices if v["name"] == "Rachel")
            josh = next(v for v in voices if v["name"] == "Josh")
            bella = next(v for v in voices if v["name"] == "Bella")
            other = next(v for v in voices if v["name"] == "Other")

            assert rachel["recommended"] is True
            assert josh["recommended"] is True
            assert bella["recommended"] is True
            assert other["recommended"] is False

    def test_get_voices_api_error_raises(self, provider):
        """get_voices raises on API error"""
        import requests
        with patch("requests.get") as mock_get:
            mock_get.side_effect = requests.exceptions.RequestException("API Error")

            with pytest.raises(RuntimeError, match="Failed to fetch voices"):
                provider.get_voices()

    def test_extract_language_from_labels(self, provider):
        """_extract_language gets language from labels"""
        voice_data = {"labels": {"language": "es"}}
        assert provider._extract_language(voice_data) == "es"

    def test_extract_language_default(self, provider):
        """_extract_language defaults to English"""
        voice_data = {"labels": {}}
        assert provider._extract_language(voice_data) == "en"

    def test_extract_gender_from_labels(self, provider):
        """_extract_gender gets gender from labels"""
        voice_data = {"labels": {"gender": "female"}}
        assert provider._extract_gender(voice_data) == "female"

    def test_extract_gender_none(self, provider):
        """_extract_gender returns None if not present"""
        voice_data = {"labels": {}}
        assert provider._extract_gender(voice_data) is None

    @pytest.mark.asyncio
    async def test_create_session_returns_session(self, provider):
        """create_session returns ElevenLabsConvAISession and threads the
        provider's llm_provider + llm_model through to the session."""
        config = RealtimeSessionConfig(voice_id="rachel")
        session = await provider.create_session(config)
        assert isinstance(session, ElevenLabsConvAISession)
        assert session.config == config
        # Threaded from the fixture's provider construction args.
        assert session.llm_provider == "openai"
        assert session.llm_model == "gpt-4o"

    @pytest.mark.asyncio
    async def test_create_session_with_custom_llm(self):
        """create_session passes LLM config to session"""
        provider = ElevenLabsConvAIProvider(
            api_key="test",
            llm_provider="anthropic",
            llm_model="claude-3-5-sonnet",
        )
        config = RealtimeSessionConfig()
        session = await provider.create_session(config)
        assert session.llm_provider == "anthropic"
        assert session.llm_model == "claude-3-5-sonnet"


@pytest.mark.unit
class TestElevenLabsConvAISession:
    """Test ElevenLabsConvAISession class"""

    @pytest.fixture
    def session(self):
        """Create session instance (not connected)"""
        config = RealtimeSessionConfig(
            voice_id="rachel",
            language="en",
            instructions="You are a helpful assistant",
            tools=[{"name": "get_weather", "description": "Get weather"}],
            enable_tools=True,
            vad_silence_duration_ms=600,
            extra={"tts_model": "eleven_flash_v2_5"},
        )
        return ElevenLabsConvAISession(
            api_key="test-key",
            base_url="wss://api.elevenlabs.io/v1/convai/conversation",
            config=config,
            llm_provider="openai",
            llm_model="gpt-4o",
        )

    def test_initial_state(self, session):
        """Session starts disconnected"""
        assert session._ws is None
        assert session._conversation_id is None
        assert session.is_connected is False

    def test_normalize_event_session_created(self, session):
        """Normalizes conversation_initiation_metadata event"""
        data = {
            "type": "conversation_initiation_metadata",
            "conversation_id": "conv-123",
        }
        event = session._normalize_event("conversation_initiation_metadata", data)
        assert event.type == "session_created"
        assert event.provider_type == "conversation_initiation_metadata"

    def test_normalize_event_transcript(self, session):
        """Normalizes user_transcript event"""
        data = {
            "type": "user_transcript",
            "user_transcription": "Hello world",
        }
        event = session._normalize_event("user_transcript", data)
        assert event.type == "transcript"
        assert event.data["text"] == "Hello world"
        assert event.data["is_final"] is True

    def test_normalize_event_response_text(self, session):
        """Normalizes agent_response event"""
        data = {
            "type": "agent_response",
            "text": "Hello! How can I help?",
        }
        event = session._normalize_event("agent_response", data)
        assert event.type == "response_text"
        assert event.data["text"] == "Hello! How can I help?"

    def test_normalize_event_tool_call(self, session):
        """Normalizes tool_call event"""
        data = {
            "type": "tool_call",
            "tool_call_id": "call-123",
            "name": "get_weather",
            "arguments": '{"city": "NYC"}',
        }
        event = session._normalize_event("tool_call", data)
        assert event.type == "tool_call"
        assert event.data["tool_call_id"] == "call-123"
        assert event.data["name"] == "get_weather"
        assert event.data["arguments"] == '{"city": "NYC"}'

    def test_normalize_event_tool_call_function_format(self, session):
        """Normalizes tool_call event with function format"""
        data = {
            "type": "tool_call",
            "tool_call_id": "call-123",
            "function": {
                "name": "search",
                "arguments": '{"query": "test"}',
            },
        }
        event = session._normalize_event("tool_call", data)
        assert event.data["name"] == "search"
        assert event.data["arguments"] == '{"query": "test"}'

    def test_normalize_event_interruption(self, session):
        """Normalizes interruption event"""
        event = session._normalize_event("interruption", {})
        assert event.type == "interrupted"

    def test_normalize_event_error(self, session):
        """Normalizes error event"""
        data = {
            "type": "error",
            "message": "Connection failed",
        }
        event = session._normalize_event("error", data)
        assert event.type == "error"
        assert event.data["message"] == "Connection failed"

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
        assert sent["type"] == "user_audio_chunk"
        assert sent["user_audio_chunk"] == base64.b64encode(audio_data).decode("ascii")

    @pytest.mark.asyncio
    async def test_send_text_format(self, session):
        """send_text sends correctly formatted message"""
        session._ws = AsyncMock()

        await session.send_text("Hello, how are you?")

        session._ws.send.assert_called_once()
        sent = json.loads(session._ws.send.call_args[0][0])
        assert sent["type"] == "user_message"
        assert sent["text"] == "Hello, how are you?"

    @pytest.mark.asyncio
    async def test_commit_audio_is_noop(self, session):
        """commit_audio is a no-op for ElevenLabs"""
        session._ws = AsyncMock()

        await session.commit_audio()

        # Should not send anything
        session._ws.send.assert_not_called()

    @pytest.mark.asyncio
    async def test_cancel_response_format(self, session):
        """cancel_response sends correctly formatted message"""
        session._ws = AsyncMock()

        await session.cancel_response()

        sent = json.loads(session._ws.send.call_args[0][0])
        assert sent["type"] == "user_interruption"

    @pytest.mark.asyncio
    async def test_send_tool_result_format(self, session):
        """send_tool_result sends correctly formatted message"""
        session._ws = AsyncMock()

        result = {"temperature": 72}
        await session.send_tool_result("call-123", result)

        sent = json.loads(session._ws.send.call_args[0][0])
        assert sent["type"] == "tool_result"
        assert sent["tool_call_id"] == "call-123"
        assert sent["result"] == json.dumps(result)

    @pytest.mark.asyncio
    async def test_send_tool_result_string_result(self, session):
        """send_tool_result handles string result"""
        session._ws = AsyncMock()

        await session.send_tool_result("call-123", "The weather is sunny")

        sent = json.loads(session._ws.send.call_args[0][0])
        assert sent["result"] == "The weather is sunny"

    @pytest.mark.asyncio
    async def test_disconnect_closes_websocket(self, session):
        """disconnect closes websocket and clears state"""
        mock_ws = AsyncMock()
        session._ws = mock_ws
        session._conversation_id = "conv-123"
        # Create a proper asyncio task mock
        async def fake_task():
            pass
        session._message_task = asyncio.create_task(fake_task())
        await asyncio.sleep(0)  # Let the task complete

        await session.disconnect()

        mock_ws.close.assert_called_once()
        assert session._conversation_id is None
        assert session._ws is None

    @pytest.mark.asyncio
    async def test_send_raises_if_not_connected(self, session):
        """send raises if not connected"""
        with pytest.raises(RuntimeError, match="Not connected"):
            await session._send({"type": "test"})

    def test_event_handler_registration(self, session):
        """Event handlers can be registered and removed"""
        handler = MagicMock()

        session.on("user_transcript", handler)
        assert handler in session._event_handlers["user_transcript"]

        session.off("user_transcript", handler)
        assert handler not in session._event_handlers.get("user_transcript", [])

    @pytest.mark.asyncio
    async def test_handle_audio_creates_event(self, session):
        """_handle_audio creates response_audio event"""
        events = []

        async def capture_event(event):
            events.append(event)

        session._on_event = capture_event

        await session._handle_audio(b"\x00\x01\x02\x03")

        assert len(events) == 1
        assert events[0].type == "response_audio"
        assert events[0].data["audio"] == b"\x00\x01\x02\x03"
        assert events[0].data["format"] == "binary"
        assert events[0].provider_type == "audio_chunk"


@pytest.mark.unit
class TestElevenLabsInitConfig:
    """Test session initialization configuration"""

    @pytest.fixture
    def session(self):
        """Create session with full config"""
        config = RealtimeSessionConfig(
            voice_id="rachel",
            language="es",
            instructions="You are a Spanish assistant",
            tools=[{"name": "translate", "description": "Translate text"}],
            enable_tools=True,
            vad_silence_duration_ms=700,
            extra={"tts_model": "eleven_multilingual_v2"},
        )
        return ElevenLabsConvAISession(
            api_key="test-key",
            base_url="wss://api.elevenlabs.io/v1/convai/conversation",
            config=config,
            llm_provider="anthropic",
            llm_model="claude-3-5-sonnet",
        )

    @pytest.mark.asyncio
    async def test_init_config_structure(self, session):
        """_send_init_config sends correct structure"""
        session._ws = AsyncMock()

        await session._send_init_config()

        sent = json.loads(session._ws.send.call_args[0][0])

        # Check structure
        assert sent["type"] == "conversation_initiation_client_data"
        assert "conversation_config" in sent

        config = sent["conversation_config"]

        # TTS settings
        assert config["tts"]["voice_id"] == "rachel"
        assert config["tts"]["model_id"] == "eleven_multilingual_v2"

        # STT settings
        assert config["stt"]["language"] == "es"

        # LLM settings
        assert config["llm"]["provider"] == "anthropic"
        assert config["llm"]["model"] == "claude-3-5-sonnet"

        # VAD settings
        assert config["turn_detection"]["type"] == "server_vad"
        assert config["turn_detection"]["silence_duration_ms"] == 700

        # Instructions
        assert sent["custom_llm_extra_body"]["instructions"] == "You are a Spanish assistant"

        # Tools
        assert sent["custom_llm_extra_body"]["tools"] == [{"name": "translate", "description": "Translate text"}]


@pytest.mark.unit
class TestClientAlias:
    """Test Client alias for registry compatibility"""

    def test_client_is_provider_subclass(self):
        """Client is a subclass of ElevenLabsConvAIProvider for registry compatibility"""
        assert issubclass(Client, ElevenLabsConvAIProvider)

    def test_client_can_be_instantiated(self):
        """Client can be instantiated like provider — must supply
        llm_provider + llm_model (no Python defaults)."""
        client = Client(
            api_key="test-key",
            llm_provider="openai",
            llm_model="gpt-4o",
        )
        assert client.provider_name == "elevenlabs_convai"
