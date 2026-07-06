"""
Realtime Voice Provider Base Class Tests

Tests for the abstract base class contracts that all realtime providers must follow.
"""

import pytest
from dataclasses import asdict
from modules.providers.realtime.base import (
    RealtimeVoiceProvider,
    RealtimeSession,
    RealtimeSessionConfig,
    RealtimeEvent,
    RealtimeVoice,
)


@pytest.mark.unit
class TestRealtimeVoice:
    """Test RealtimeVoice dataclass"""

    def test_required_fields(self):
        """Required fields are id and name"""
        voice = RealtimeVoice(id="test-id", name="Test Voice")
        assert voice.id == "test-id"
        assert voice.name == "Test Voice"

    def test_optional_fields_defaults(self):
        """Optional fields have sensible defaults"""
        voice = RealtimeVoice(id="test-id", name="Test Voice")
        assert voice.description == ""
        assert voice.language == "en"
        assert voice.gender is None
        assert voice.preview_url is None
        assert voice.recommended is False

    def test_all_fields(self):
        """All fields can be specified"""
        voice = RealtimeVoice(
            id="voice-123",
            name="Premium Voice",
            description="A premium quality voice",
            language="es",
            gender="female",
            preview_url="https://example.com/preview.mp3",
            recommended=True,
        )
        assert voice.id == "voice-123"
        assert voice.name == "Premium Voice"
        assert voice.description == "A premium quality voice"
        assert voice.language == "es"
        assert voice.gender == "female"
        assert voice.preview_url == "https://example.com/preview.mp3"
        assert voice.recommended is True


@pytest.mark.unit
class TestRealtimeSessionConfig:
    """Test RealtimeSessionConfig dataclass"""

    def test_default_values(self):
        """Config has sensible defaults"""
        config = RealtimeSessionConfig()
        assert config.voice_id == "default"
        assert config.language == "en"
        assert config.instructions == ""
        assert config.tools == []
        assert config.input_sample_rate == 24000
        assert config.output_sample_rate == 24000
        assert config.input_format == "pcm16"
        assert config.output_format == "pcm16"
        assert config.temperature == 0.8
        assert config.enable_tools is True
        assert config.vad_enabled is True
        assert config.vad_threshold == 0.5
        assert config.vad_silence_duration_ms == 500
        assert config.extra == {}

    def test_custom_voice_settings(self):
        """Voice settings can be customized"""
        config = RealtimeSessionConfig(
            voice_id="alloy",
            language="es",
            temperature=0.5,
        )
        assert config.voice_id == "alloy"
        assert config.language == "es"
        assert config.temperature == 0.5

    def test_tools_configuration(self):
        """Tools can be configured"""
        tools = [
            {"name": "get_weather", "description": "Get weather info"},
            {"name": "search", "description": "Search the web"},
        ]
        config = RealtimeSessionConfig(
            tools=tools,
            enable_tools=True,
        )
        assert len(config.tools) == 2
        assert config.tools[0]["name"] == "get_weather"

    def test_audio_settings(self):
        """Audio settings can be customized"""
        config = RealtimeSessionConfig(
            input_sample_rate=16000,
            output_sample_rate=22050,
            input_format="mp3",
            output_format="mp3",
        )
        assert config.input_sample_rate == 16000
        assert config.output_sample_rate == 22050
        assert config.input_format == "mp3"
        assert config.output_format == "mp3"

    def test_vad_settings(self):
        """VAD settings can be customized"""
        config = RealtimeSessionConfig(
            vad_enabled=False,
            vad_threshold=0.7,
            vad_silence_duration_ms=1000,
        )
        assert config.vad_enabled is False
        assert config.vad_threshold == 0.7
        assert config.vad_silence_duration_ms == 1000

    def test_extra_dict_for_provider_specifics(self):
        """Extra dict holds provider-specific settings"""
        config = RealtimeSessionConfig(
            extra={
                "model": "gpt-4o-realtime-preview",
                "llm_provider": "openai",
            }
        )
        assert config.extra["model"] == "gpt-4o-realtime-preview"
        assert config.extra["llm_provider"] == "openai"


@pytest.mark.unit
class TestRealtimeEvent:
    """Test RealtimeEvent dataclass"""

    def test_minimal_event(self):
        """Event requires only type"""
        event = RealtimeEvent(type="session_created")
        assert event.type == "session_created"
        assert event.data == {}
        assert event.provider_type is None

    def test_event_with_data(self):
        """Event can carry data payload"""
        event = RealtimeEvent(
            type="response_audio",
            data={"audio": "base64encoded...", "format": "pcm16"},
        )
        assert event.type == "response_audio"
        assert event.data["audio"] == "base64encoded..."
        assert event.data["format"] == "pcm16"

    def test_event_with_provider_type(self):
        """Event tracks original provider-specific type"""
        event = RealtimeEvent(
            type="transcript",
            data={"text": "Hello world"},
            provider_type="conversation.item.input_audio_transcription.completed",
        )
        assert event.type == "transcript"
        assert event.provider_type == "conversation.item.input_audio_transcription.completed"

    def test_normalized_event_types(self):
        """Standard normalized event types are strings"""
        standard_types = [
            "session_created",
            "speech_started",
            "speech_ended",
            "transcript",
            "response_audio",
            "response_text",
            "tool_call",
            "response_done",
            "error",
            "interrupted",
        ]
        for event_type in standard_types:
            event = RealtimeEvent(type=event_type)
            assert isinstance(event.type, str)
            assert event.type == event_type


@pytest.mark.unit
class TestRealtimeVoiceProviderContract:
    """Test RealtimeVoiceProvider abstract base class contract"""

    def test_cannot_instantiate_abstract(self):
        """Cannot instantiate abstract base class directly"""
        with pytest.raises(TypeError):
            RealtimeVoiceProvider(api_key="test")

    def test_concrete_class_must_implement_provider_name(self):
        """Concrete class must implement provider_name property"""

        class IncompleteProvider(RealtimeVoiceProvider):
            @property
            def display_name(self) -> str:
                return "Test"

            def list_models(self):
                return []

            def get_voices(self):
                return []

            async def create_session(self, config, on_event=None):
                return None

        with pytest.raises(TypeError):
            IncompleteProvider(api_key="test")

    def test_concrete_class_must_implement_display_name(self):
        """Concrete class must implement display_name property"""

        class IncompleteProvider(RealtimeVoiceProvider):
            @property
            def provider_name(self) -> str:
                return "test"

            def list_models(self):
                return []

            def get_voices(self):
                return []

            async def create_session(self, config, on_event=None):
                return None

        with pytest.raises(TypeError):
            IncompleteProvider(api_key="test")

    def test_concrete_class_must_implement_list_models(self):
        """Concrete class must implement list_models method"""

        class IncompleteProvider(RealtimeVoiceProvider):
            @property
            def provider_name(self) -> str:
                return "test"

            @property
            def display_name(self) -> str:
                return "Test"

            def get_voices(self):
                return []

            async def create_session(self, config, on_event=None):
                return None

        with pytest.raises(TypeError):
            IncompleteProvider(api_key="test")


@pytest.mark.unit
class TestRealtimeSessionContract:
    """Test RealtimeSession abstract base class contract"""

    def test_cannot_instantiate_abstract(self):
        """Cannot instantiate abstract base class directly"""
        with pytest.raises(TypeError):
            RealtimeSession()

    def test_concrete_class_must_implement_connect(self):
        """Concrete class must implement connect method"""

        class IncompleteSession(RealtimeSession):
            async def send_audio(self, audio_data):
                pass

            async def send_text(self, text):
                pass

            async def commit_audio(self):
                pass

            async def cancel_response(self):
                pass

            async def send_tool_result(self, tool_call_id, result):
                pass

            async def disconnect(self):
                pass

            @property
            def is_connected(self):
                return False

        with pytest.raises(TypeError):
            IncompleteSession()


@pytest.mark.unit
class TestProviderHelperMethods:
    """Test helper methods on RealtimeVoiceProvider"""

    @pytest.fixture
    def mock_provider(self):
        """Create a concrete provider for testing helper methods"""

        class MockProvider(RealtimeVoiceProvider):
            @property
            def provider_name(self) -> str:
                return "mock_provider"

            @property
            def display_name(self) -> str:
                return "Mock Provider"

            def list_models(self):
                return [
                    {"name": "model-1", "display_name": "Model One"},
                    {"name": "model-2", "display_name": "Model Two", "metadata": {"key": "value"}},
                ]

            def get_voices(self):
                return []

            async def create_session(self, config, on_event=None):
                return None

        return MockProvider(api_key="test-key")

    def test_standardize_model_info(self, mock_provider):
        """_standardize_model_info adds required fields"""
        raw = {"name": "test-model"}
        result = mock_provider._standardize_model_info(raw)

        assert result["name"] == "test-model"
        assert result["display_name"] == "test-model"  # Falls back to name
        assert result["description"] == ""
        assert result["provider"] == "mock_provider"
        assert result["capabilities"] == ["realtime_voice"]
        assert result["metadata"] == {}

    def test_standardize_model_info_preserves_data(self, mock_provider):
        """_standardize_model_info preserves existing data"""
        raw = {
            "name": "test-model",
            "display_name": "Test Model",
            "description": "A test model",
            "capabilities": ["realtime_voice", "tool_calling"],
            "metadata": {"version": "1.0"},
        }
        result = mock_provider._standardize_model_info(raw)

        assert result["display_name"] == "Test Model"
        assert result["description"] == "A test model"
        assert "tool_calling" in result["capabilities"]
        assert result["metadata"]["version"] == "1.0"

    def test_standardize_voice_info(self, mock_provider):
        """_standardize_voice_info adds required fields"""
        raw = {"id": "voice-1", "name": "Voice One"}
        result = mock_provider._standardize_voice_info(raw)

        assert result["voice_id"] == "voice-1"
        assert result["name"] == "Voice One"
        assert result["description"] == ""
        assert result["language"] == "en"
        assert result["gender"] is None
        assert result["preview_url"] is None
        assert result["recommended"] is False

    def test_standardize_voice_info_voice_id_key(self, mock_provider):
        """_standardize_voice_info accepts voice_id key"""
        raw = {"voice_id": "voice-123", "name": "Premium Voice"}
        result = mock_provider._standardize_voice_info(raw)
        assert result["voice_id"] == "voice-123"

    def test_get_model_metadata(self, mock_provider):
        """get_model_metadata returns metadata for known model"""
        metadata = mock_provider.get_model_metadata("model-2")
        assert metadata == {"key": "value"}

    def test_get_model_metadata_unknown(self, mock_provider):
        """get_model_metadata returns empty dict for unknown model"""
        metadata = mock_provider.get_model_metadata("unknown-model")
        assert metadata == {}

    def test_test_connection_success(self, mock_provider):
        """test_connection returns success when list_models works"""
        result = mock_provider.test_connection()
        assert result["success"] is True
        assert "Mock Provider" in result["message"]
        assert result["models_available"] == 2

    def test_test_connection_failure(self):
        """test_connection returns failure when list_models raises"""

        class FailingProvider(RealtimeVoiceProvider):
            @property
            def provider_name(self) -> str:
                return "failing"

            @property
            def display_name(self) -> str:
                return "Failing Provider"

            def list_models(self):
                raise RuntimeError("API Error")

            def get_voices(self):
                return []

            async def create_session(self, config, on_event=None):
                return None

        provider = FailingProvider(api_key="test")
        result = provider.test_connection()
        assert result["success"] is False
        assert "API Error" in result["message"]
