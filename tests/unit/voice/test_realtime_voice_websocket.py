"""
Realtime Voice WebSocket Endpoint Tests

Tests for the unified realtime voice WebSocket endpoint.
Uses mocks to avoid actual WebSocket connections.
"""

import pytest
import json
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock
from modules.api.realtime_voice_websocket import (
    get_realtime_provider,
    get_mcp_tools_for_agent,
    resolve_realtime_settings,
    RealtimeSessionManager,
)
from modules.providers.realtime.openai import OpenAIRealtimeProvider
from modules.providers.realtime.elevenlabs import ElevenLabsConvAIProvider
from modules.providers.realtime.base import RealtimeEvent, RealtimeSessionConfig


@pytest.mark.integration
class TestGetRealtimeProvider:
    """Test get_realtime_provider factory function"""

    def test_openai_realtime_provider(self):
        """Returns OpenAI Realtime provider"""
        credentials = {"api_key": "test-openai-key"}
        settings = {}

        provider = get_realtime_provider("openai_realtime", credentials, settings)

        assert isinstance(provider, OpenAIRealtimeProvider)
        assert provider.api_key == "test-openai-key"

    def test_elevenlabs_convai_provider(self):
        """Returns ElevenLabs ConvAI provider"""
        credentials = {
            "api_key": "test-elevenlabs-key",
            "llm_api_key": "test-llm-key",
        }
        settings = {
            "llm_provider": "anthropic",
            "llm_model": "claude-3-5-sonnet",
        }

        provider = get_realtime_provider("elevenlabs_convai", credentials, settings)

        assert isinstance(provider, ElevenLabsConvAIProvider)
        assert provider.api_key == "test-elevenlabs-key"
        assert provider.llm_api_key == "test-llm-key"
        assert provider.llm_provider == "anthropic"
        assert provider.llm_model == "claude-3-5-sonnet"

    def test_elevenlabs_convai_requires_llm_settings_from_yaml(self):
        """ElevenLabs ConvAI requires llm_provider + llm_model from
        seed YAML — no Python default. Empty settings = fail loud."""
        credentials = {"api_key": "test-key"}
        settings: dict = {}

        with pytest.raises(ValueError, match="llm_provider"):
            get_realtime_provider("elevenlabs_convai", credentials, settings)

    def test_unknown_provider_raises(self):
        """Unknown provider raises ValueError"""
        with pytest.raises(ValueError, match="Unknown realtime provider"):
            get_realtime_provider("unknown_provider", {}, {})


@pytest.mark.integration
class TestResolveRealtimeSettings:
    """Test resolve_realtime_settings cascading function"""

    @pytest.fixture
    def mock_agent(self):
        """Create mock agent"""
        agent = MagicMock()
        agent.settings = None
        return agent

    def test_default_settings(self, mock_agent):
        """``provider`` and ``model`` are absent when neither agent nor
        ecosystem supplies them — the seed YAML must supply both, no
        Python defaults. Non-model knobs (voice_id, temperature,
        enable_tools) still have safe defaults."""
        settings = resolve_realtime_settings(mock_agent, {})

        assert "provider" not in settings, "no hardcoded provider default"
        assert "model" not in settings, "no hardcoded model default"
        assert settings["voice_id"] == "marin"
        assert settings["temperature"] == 0.8
        assert settings["enable_tools"] is True

    def test_ecosystem_settings_applied(self, mock_agent):
        """Ecosystem settings override defaults"""
        ecosystem_settings = {
            "voice_mode": {
                "realtime_provider": "elevenlabs_convai",
                "realtime": {
                    "voice": "rachel",
                    "model": "eleven_flash_v2_5",
                    "temperature": 0.6,
                    "enable_tools": False,
                }
            }
        }

        settings = resolve_realtime_settings(mock_agent, ecosystem_settings)

        assert settings["provider"] == "elevenlabs_convai"
        assert settings["voice_id"] == "rachel"
        assert settings["model"] == "eleven_flash_v2_5"
        assert settings["temperature"] == 0.6
        assert settings["enable_tools"] is False

    def test_agent_settings_override_ecosystem(self, mock_agent):
        """Agent settings override ecosystem settings"""
        mock_agent.settings = {
            "voice_mode": {
                "realtime_provider": "openai_realtime",
                "realtime": {
                    "voice": "coral",
                    "temperature": 0.9,
                }
            }
        }
        ecosystem_settings = {
            "voice_mode": {
                "realtime_provider": "elevenlabs_convai",
                "realtime": {
                    "voice": "rachel",
                    "temperature": 0.6,
                }
            }
        }

        settings = resolve_realtime_settings(mock_agent, ecosystem_settings)

        assert settings["provider"] == "openai_realtime"
        assert settings["voice_id"] == "coral"
        assert settings["temperature"] == 0.9

    def test_elevenlabs_convai_specific_settings(self, mock_agent):
        """ElevenLabs ConvAI specific settings are extracted"""
        mock_agent.settings = {
            "voice_mode": {
                "elevenlabs_convai": {
                    "voice_id": "josh",
                    "model_id": "eleven_multilingual_v2",
                    "llm_provider": "anthropic",
                    "llm_model": "claude-3-haiku",
                }
            }
        }

        settings = resolve_realtime_settings(mock_agent, {})

        assert settings["voice_id"] == "josh"
        assert settings["tts_model"] == "eleven_multilingual_v2"
        assert settings["llm_provider"] == "anthropic"
        assert settings["llm_model"] == "claude-3-haiku"

    def test_partial_agent_override(self, mock_agent):
        """Agent can partially override settings"""
        mock_agent.settings = {
            "voice_mode": {
                "realtime": {
                    "enable_tools": False,
                }
            }
        }
        ecosystem_settings = {
            "voice_mode": {
                "realtime": {
                    "voice": "alloy",
                    "temperature": 0.7,
                    "enable_tools": True,
                }
            }
        }

        settings = resolve_realtime_settings(mock_agent, ecosystem_settings)

        # Agent override
        assert settings["enable_tools"] is False
        # Ecosystem values
        assert settings["voice_id"] == "alloy"
        assert settings["temperature"] == 0.7


@pytest.mark.integration
class TestGetMCPToolsForAgent:
    """Test get_mcp_tools_for_agent function"""

    def test_no_tools_returns_empty(self):
        """Agent with no tools returns empty list"""
        agent = MagicMock()
        agent.tools = None
        db = MagicMock()

        tools = get_mcp_tools_for_agent(agent, db)

        assert tools == []

    def test_empty_tools_returns_empty(self):
        """Agent with empty tools list returns empty list"""
        agent = MagicMock()
        agent.tools = []
        db = MagicMock()

        tools = get_mcp_tools_for_agent(agent, db)

        assert tools == []

    def test_queries_enabled_tools(self):
        """Queries database for enabled tools"""
        agent = MagicMock()
        agent.tools = ["search", "get_weather"]

        mock_tool1 = MagicMock()
        mock_tool1.tool_name = "search"
        mock_tool1.description = "Search the web"
        mock_tool1.input_schema = {"type": "object", "properties": {"query": {"type": "string"}}}

        mock_tool2 = MagicMock()
        mock_tool2.tool_name = "get_weather"
        mock_tool2.description = "Get weather"
        mock_tool2.input_schema = {"type": "object", "properties": {"city": {"type": "string"}}}

        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = [mock_tool1, mock_tool2]

        tools = get_mcp_tools_for_agent(agent, db)

        assert len(tools) == 2
        assert tools[0]["type"] == "function"
        assert tools[0]["name"] == "search"
        assert tools[0]["description"] == "Search the web"
        assert "query" in tools[0]["parameters"]["properties"]

    def test_handles_missing_description(self):
        """Handles tools with missing description"""
        agent = MagicMock()
        agent.tools = ["tool1"]

        mock_tool = MagicMock()
        mock_tool.tool_name = "tool1"
        mock_tool.description = None
        mock_tool.input_schema = {}

        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = [mock_tool]

        tools = get_mcp_tools_for_agent(agent, db)

        assert tools[0]["description"] == ""


@pytest.mark.integration
class TestRealtimeSessionManager:
    """Test RealtimeSessionManager class"""

    @pytest.fixture
    def manager(self):
        """Create session manager"""
        return RealtimeSessionManager()

    @pytest.fixture
    def mock_provider(self):
        """Create mock provider"""
        provider = MagicMock()
        mock_session = AsyncMock()
        provider.create_session = AsyncMock(return_value=mock_session)
        return provider

    @pytest.fixture
    def mock_agent(self):
        """Create mock agent"""
        agent = MagicMock()
        agent.id = 1
        agent.name = "Test Agent"
        agent.system_prompt = "You are helpful"
        agent.ecosystem_id = 1
        agent.tools = []
        return agent

    @pytest.fixture
    def mock_conversation(self):
        """Create mock conversation"""
        conversation = MagicMock()
        conversation.id = 1
        return conversation

    @pytest.fixture
    def mock_websocket(self):
        """Create mock WebSocket"""
        return AsyncMock()

    @pytest.fixture
    def mock_db(self):
        """Create mock database session"""
        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = []
        return db

    @pytest.mark.asyncio
    async def test_create_session(
        self, manager, mock_provider, mock_agent, mock_conversation, mock_websocket, mock_db
    ):
        """create_session creates and stores session"""
        settings = {
            "voice_id": "marin",
            "language": "en",
            "temperature": 0.8,
            "enable_tools": True,
        }

        session = await manager.create_session(
            session_id="test-session",
            websocket=mock_websocket,
            provider=mock_provider,
            agent=mock_agent,
            conversation=mock_conversation,
            settings=settings,
            db=mock_db,
        )

        # Verify session is stored
        assert "test-session" in manager.sessions
        assert manager.sessions["test-session"]["agent"] == mock_agent
        assert manager.sessions["test-session"]["conversation"] == mock_conversation

        # Verify provider.create_session was called
        mock_provider.create_session.assert_called_once()
        call_args = mock_provider.create_session.call_args
        config = call_args[0][0]
        assert isinstance(config, RealtimeSessionConfig)
        assert config.voice_id == "marin"
        assert config.temperature == 0.8

    @pytest.mark.asyncio
    async def test_close_session(
        self, manager, mock_provider, mock_agent, mock_conversation, mock_websocket, mock_db
    ):
        """close_session disconnects and removes session"""
        await manager.create_session(
            session_id="test-session",
            websocket=mock_websocket,
            provider=mock_provider,
            agent=mock_agent,
            conversation=mock_conversation,
            settings={},
            db=mock_db,
        )

        await manager.close_session("test-session")

        assert "test-session" not in manager.sessions

    @pytest.mark.asyncio
    async def test_close_nonexistent_session(self, manager):
        """close_session handles nonexistent session gracefully"""
        await manager.close_session("nonexistent")  # Should not raise

    def test_get_session(
        self, manager
    ):
        """get_session returns session info or None"""
        assert manager.get_session("nonexistent") is None

        manager.sessions["test"] = {"agent": "test"}
        assert manager.get_session("test") == {"agent": "test"}


@pytest.mark.integration
class TestSessionManagerEventHandling:
    """Test RealtimeSessionManager event handling"""

    @pytest.fixture
    def manager(self):
        """Create session manager"""
        return RealtimeSessionManager()

    @pytest.fixture
    def mock_websocket(self):
        """Create mock WebSocket"""
        ws = AsyncMock()
        ws.send_text = AsyncMock()
        ws.send_bytes = AsyncMock()
        return ws

    @pytest.mark.asyncio
    async def test_handle_response_audio_base64(self, manager, mock_websocket):
        """Handles base64 audio responses"""
        event = RealtimeEvent(
            type="response_audio",
            data={"audio": "SGVsbG8=", "format": "base64"},  # "Hello" in base64
        )

        await manager._handle_event(
            session_id="test",
            event=event,
            websocket=mock_websocket,
            agent=MagicMock(),
            conversation=MagicMock(),
            db=MagicMock(),
        )

        mock_websocket.send_bytes.assert_called_once()
        sent_bytes = mock_websocket.send_bytes.call_args[0][0]
        assert sent_bytes == b"Hello"

    @pytest.mark.asyncio
    async def test_handle_response_audio_binary(self, manager, mock_websocket):
        """Handles binary audio responses"""
        event = RealtimeEvent(
            type="response_audio",
            data={"audio": b"\x00\x01\x02", "format": "binary"},
        )

        await manager._handle_event(
            session_id="test",
            event=event,
            websocket=mock_websocket,
            agent=MagicMock(),
            conversation=MagicMock(),
            db=MagicMock(),
        )

        mock_websocket.send_bytes.assert_called_once_with(b"\x00\x01\x02")

    @pytest.mark.asyncio
    async def test_handle_transcript_event(self, manager, mock_websocket):
        """Forwards transcript events as JSON"""
        event = RealtimeEvent(
            type="transcript",
            data={"text": "Hello world", "is_final": True},
        )

        await manager._handle_event(
            session_id="test",
            event=event,
            websocket=mock_websocket,
            agent=MagicMock(),
            conversation=MagicMock(),
            db=MagicMock(),
        )

        mock_websocket.send_text.assert_called_once()
        sent = json.loads(mock_websocket.send_text.call_args[0][0])
        assert sent["type"] == "transcript"
        assert sent["data"]["text"] == "Hello world"

    @pytest.mark.asyncio
    async def test_handle_error_event(self, manager, mock_websocket):
        """Forwards error events as JSON"""
        event = RealtimeEvent(
            type="error",
            data={"message": "Something went wrong"},
        )

        await manager._handle_event(
            session_id="test",
            event=event,
            websocket=mock_websocket,
            agent=MagicMock(),
            conversation=MagicMock(),
            db=MagicMock(),
        )

        mock_websocket.send_text.assert_called_once()
        sent = json.loads(mock_websocket.send_text.call_args[0][0])
        assert sent["type"] == "error"
        assert sent["data"]["message"] == "Something went wrong"

    @pytest.mark.asyncio
    async def test_handle_tool_call_executes_tool(self, manager, mock_websocket):
        """Handles tool call events"""
        mock_session = AsyncMock()
        manager.sessions["test"] = {
            "session": mock_session,
            "websocket": mock_websocket,
        }

        event = RealtimeEvent(
            type="tool_call",
            data={
                "tool_call_id": "call-123",
                "name": "get_weather",
                "arguments": '{"city": "NYC"}',
            },
        )

        mock_agent = MagicMock()
        mock_agent.id = 1
        mock_agent.ecosystem_id = 1

        mock_conversation = MagicMock()
        mock_conversation.id = 1

        # Mock database query for tool lookup
        mock_tool_record = MagicMock()
        mock_tool_record.server_id = 1
        mock_tool_record.tool_name = "get_weather"
        mock_tool_record.description = "Get weather"
        mock_tool_record.input_schema = {}

        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = mock_tool_record

        # Mock the tool factory and tool execution
        mock_tool = AsyncMock()
        mock_tool._arun = AsyncMock(return_value='{"temperature": 72}')

        with patch("modules.api.realtime_voice_websocket.get_mcp_tool_factory") as mock_factory:
            mock_factory.return_value.create_tool_from_mcp.return_value = mock_tool

            await manager._execute_tool_call(
                session_id="test",
                event=event,
                agent=mock_agent,
                conversation=mock_conversation,
                db=mock_db,
            )

            # Verify tool was created with correct params
            mock_factory.return_value.create_tool_from_mcp.assert_called_once()

            # Verify result was sent back
            mock_session.send_tool_result.assert_called_once()
            mock_tool._arun.assert_called_once_with(city="NYC")

    @pytest.mark.asyncio
    async def test_handle_tool_call_error(self, manager, mock_websocket):
        """Handles tool execution errors"""
        mock_session = AsyncMock()
        manager.sessions["test"] = {
            "session": mock_session,
            "websocket": mock_websocket,
        }

        event = RealtimeEvent(
            type="tool_call",
            data={
                "tool_call_id": "call-123",
                "name": "failing_tool",
                "arguments": "{}",
            },
        )

        # Mock database query to return None (tool not found)
        mock_db = MagicMock()
        mock_db.query.return_value.filter.return_value.first.return_value = None

        await manager._execute_tool_call(
            session_id="test",
            event=event,
            agent=MagicMock(id=1, ecosystem_id=1),
            conversation=MagicMock(id=1),
            db=mock_db,
        )

        # Verify error was sent back
        mock_session.send_tool_result.assert_called_once()
        result = mock_session.send_tool_result.call_args[0][1]
        assert "error" in result


@pytest.mark.integration
class TestEventForwardingTypes:
    """Test that various event types are correctly forwarded"""

    @pytest.fixture
    def manager(self):
        return RealtimeSessionManager()

    @pytest.fixture
    def mock_websocket(self):
        ws = AsyncMock()
        ws.send_text = AsyncMock()
        return ws

    @pytest.mark.asyncio
    @pytest.mark.parametrize("event_type", [
        "session_created",
        "speech_started",
        "speech_ended",
        "response_text",
        "response_done",
        "interrupted",
    ])
    async def test_event_types_forwarded(self, manager, mock_websocket, event_type):
        """Various event types are forwarded to client"""
        event = RealtimeEvent(type=event_type, data={"key": "value"})

        await manager._handle_event(
            session_id="test",
            event=event,
            websocket=mock_websocket,
            agent=MagicMock(),
            conversation=MagicMock(),
            db=MagicMock(),
        )

        mock_websocket.send_text.assert_called_once()
        sent = json.loads(mock_websocket.send_text.call_args[0][0])
        assert sent["type"] == event_type
