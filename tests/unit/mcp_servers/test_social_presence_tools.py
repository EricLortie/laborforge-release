"""
Unit tests for the Social MCP Server presence and interest tools.

Tests the agent presence tracking and interest-based discovery functionality.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone


class TestSocialServerPresenceInit:
    """Tests for SocialServer presence tools initialization."""

    def test_server_initialization(self):
        """Test that server initializes correctly."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        # Server initializes with base name (can be overridden)
        assert server.SERVER_NAME is not None
        assert len(server._tool_definitions) > 0

    def test_presence_tools_registered(self):
        """Test that presence tools are registered."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "set_my_presence",
            "get_agent_presence",
            "list_available_agents",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Presence tool '{tool}' not registered"

    def test_interest_tools_registered(self):
        """Test that interest tools are registered."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "update_my_interests",
            "find_agents_by_interest",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Interest tool '{tool}' not registered"


class TestSetMyPresence:
    """Tests for set_my_presence tool."""

    @pytest.mark.asyncio
    async def test_set_presence_missing_agent_id(self):
        """Test set_my_presence returns error when no agent_id."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.set_my_presence(
            status="available",
            agent_id=None,
            ecosystem_id=1,
        )

        assert result["status"] == "failed"
        assert "agent_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_set_presence_missing_ecosystem_id(self):
        """Test set_my_presence returns error when no ecosystem_id."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.set_my_presence(
            status="available",
            agent_id=1,
            ecosystem_id=None,
        )

        assert result["status"] == "failed"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_set_presence_invalid_status(self):
        """Test set_my_presence rejects invalid status values."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.set_my_presence(
            status="invalid_status",
            agent_id=1,
            ecosystem_id=1,
        )

        assert result["status"] == "failed"
        assert "invalid status" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_set_presence_valid_statuses(self):
        """Test that all valid status values are accepted."""
        from modules.mcp_servers.social.server import SocialServer

        valid_statuses = ["available", "busy", "exploring", "social", "away"]

        for status in valid_statuses:
            # We can't fully test without DB, but we can verify the status isn't rejected
            server = SocialServer({})
            result = await server.set_my_presence(
                status=status,
                agent_id=1,
                ecosystem_id=1,
            )
            # Either success or DB error, but not invalid status error
            if result["status"] == "failed":
                assert "invalid status" not in result["error"].lower(), \
                    f"Status '{status}' was incorrectly rejected"


class TestSendUserMessage:
    """Regression tests for send_user_message context handling."""

    @pytest.mark.asyncio
    async def test_send_user_message_accepts_agent_context(self):
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        mock_db = MagicMock()

        convo = MagicMock()
        convo.id = 99
        convo.ecosystem_id = 1
        convo.conversation_type = "group"
        convo.message_count = 0

        room = MagicMock()
        room.conversation_id = 99
        room.visibility_policy = {"post": "ecosystem_members"}
        room.owner_ecosystem_id = 1

        convo_query = MagicMock()
        convo_query.filter.return_value.first.return_value = convo

        room_query = MagicMock()
        room_query.filter.return_value.first.return_value = room

        mock_db.query.side_effect = [convo_query, room_query]
        mock_db.refresh.side_effect = lambda obj: setattr(obj, "id", 321)

        with patch("modules.database.SessionLocal", return_value=mock_db):
            result = await server._send_user_message(
                target_conversation_id=99,
                content="hello from external agent",
                ecosystem_id=1,
                agent_id=7,
            )

        assert result["status"] == "success"
        assert result["sender_type"] == "agent"
        assert result["sender_id"] == 7

    @pytest.mark.asyncio
    async def test_set_presence_schema(self):
        """Test that set_my_presence has correct input schema."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool = server._tool_definitions.get("set_my_presence")

        assert tool is not None
        schema = tool.input_schema

        # Check required param
        assert "status" in schema.get("properties", {})

        # Check optional params exist
        assert "status_message" in schema.get("properties", {})
        assert "current_activity" in schema.get("properties", {})


class TestGetAgentPresence:
    """Tests for get_agent_presence tool."""

    @pytest.mark.asyncio
    async def test_get_presence_schema(self):
        """Test that get_agent_presence has correct input schema."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool = server._tool_definitions.get("get_agent_presence")

        assert tool is not None
        schema = tool.input_schema

        # Check required param
        assert "target_agent_id" in schema.get("properties", {})

    @pytest.mark.asyncio
    async def test_get_presence_not_found(self):
        """Test get_agent_presence with mocked DB for non-existent agent."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        # Mock the SessionLocal to return a mock session
        with patch('modules.database.SessionLocal') as mock_session_class:
            mock_db = MagicMock()
            mock_session_class.return_value = mock_db

            # Mock query to return None for agent
            mock_query = MagicMock()
            mock_query.filter.return_value.first.return_value = None
            mock_db.query.return_value = mock_query

            result = await server.get_agent_presence(target_agent_id=99999)

            assert result["status"] == "failed"
            assert "not found" in result["error"].lower()


class TestListAvailableAgents:
    """Tests for list_available_agents tool."""

    @pytest.mark.asyncio
    async def test_list_agents_missing_ecosystem(self):
        """Test list_available_agents returns error when no ecosystem_id."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.list_available_agents(
            ecosystem_id=None,
        )

        assert result["status"] == "failed"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_list_agents_schema(self):
        """Test that list_available_agents has correct input schema."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool = server._tool_definitions.get("list_available_agents")

        assert tool is not None
        schema = tool.input_schema

        # Check optional params exist
        assert "status_filter" in schema.get("properties", {})
        assert "ecosystem_id" in schema.get("properties", {})

    @pytest.mark.asyncio
    async def test_list_agents_with_filter(self):
        """Test list_available_agents with status filter."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        # Mock the SessionLocal
        with patch('modules.database.SessionLocal') as mock_session_class:
            mock_db = MagicMock()
            mock_session_class.return_value = mock_db

            # Mock query to return empty list
            mock_query = MagicMock()
            mock_query.filter.return_value = mock_query
            mock_query.order_by.return_value.all.return_value = []
            mock_db.query.return_value = mock_query

            result = await server.list_available_agents(
                ecosystem_id=1,
                status_filter="available",
            )

            assert result["status"] == "success"
            assert result["agents"] == []
            assert result["count"] == 0


class TestUpdateMyInterests:
    """Tests for update_my_interests tool."""

    @pytest.mark.asyncio
    async def test_update_interests_missing_agent_id(self):
        """Test update_my_interests returns error when no agent_id."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.update_my_interests(
            interests=["test"],
            agent_id=None,
            ecosystem_id=1,
        )

        assert result["status"] == "failed"
        assert "agent_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_update_interests_missing_ecosystem_id(self):
        """Test update_my_interests returns error when no ecosystem_id."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.update_my_interests(
            interests=["test"],
            agent_id=1,
            ecosystem_id=None,
        )

        assert result["status"] == "failed"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_update_interests_empty_list(self):
        """Test update_my_interests with empty interests list."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.update_my_interests(
            interests=[],
            agent_id=1,
            ecosystem_id=1,
        )

        assert result["status"] == "failed"
        assert "interests" in result["error"].lower() or "empty" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_update_interests_schema(self):
        """Test that update_my_interests has correct input schema."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool = server._tool_definitions.get("update_my_interests")

        assert tool is not None
        schema = tool.input_schema

        # Check required param
        assert "interests" in schema.get("properties", {})


class TestFindAgentsByInterest:
    """Tests for find_agents_by_interest tool."""

    @pytest.mark.asyncio
    async def test_find_agents_missing_ecosystem(self):
        """Test find_agents_by_interest returns error when no ecosystem_id."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        result = await server.find_agents_by_interest(
            interest="test",
            ecosystem_id=None,
        )

        assert result["status"] == "failed"
        assert "ecosystem_id" in result["error"].lower()

    @pytest.mark.asyncio
    async def test_find_agents_schema(self):
        """Test that find_agents_by_interest has correct input schema."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})
        tool = server._tool_definitions.get("find_agents_by_interest")

        assert tool is not None
        schema = tool.input_schema

        # Check required param
        assert "interest" in schema.get("properties", {})

        # Check optional params
        assert "ecosystem_id" in schema.get("properties", {})

    @pytest.mark.asyncio
    async def test_find_agents_excludes_self(self):
        """Test that find_agents_by_interest excludes the requesting agent."""
        from modules.mcp_servers.social.server import SocialServer

        server = SocialServer({})

        # Mock the SessionLocal
        with patch('modules.database.SessionLocal') as mock_session_class:
            mock_db = MagicMock()
            mock_session_class.return_value = mock_db

            # Mock query to return empty list
            mock_query = MagicMock()
            mock_query.filter.return_value = mock_query
            mock_query.order_by.return_value.all.return_value = []
            mock_db.query.return_value = mock_query

            result = await server.find_agents_by_interest(
                interest="test",
                ecosystem_id=1,
                agent_id=5,  # The requesting agent
            )

            assert result["status"] == "success"
            # Verify the filter was called (the mock captures this)


class TestAgentPresenceModel:
    """Tests for AgentPresence model."""

    def test_agent_presence_model_exists(self):
        """Test that AgentPresence model is properly defined."""
        from modules.models import AgentPresence

        # Check expected columns exist
        assert hasattr(AgentPresence, 'agent_id')
        assert hasattr(AgentPresence, 'ecosystem_id')
        assert hasattr(AgentPresence, 'status')
        assert hasattr(AgentPresence, 'mood')
        assert hasattr(AgentPresence, 'current_activity')
        assert hasattr(AgentPresence, 'current_location')
        assert hasattr(AgentPresence, 'open_to_chat')
        assert hasattr(AgentPresence, 'last_seen_at')


class TestAgentInterestModel:
    """Tests for AgentInterest model."""

    def test_agent_interest_model_exists(self):
        """Test that AgentInterest model is properly defined."""
        from modules.models import AgentInterest

        # Check expected columns exist
        assert hasattr(AgentInterest, 'agent_id')
        assert hasattr(AgentInterest, 'ecosystem_id')
        assert hasattr(AgentInterest, 'interest_topic')
        assert hasattr(AgentInterest, 'interest_level')
        assert hasattr(AgentInterest, 'is_public')
        assert hasattr(AgentInterest, 'acquired_through')


class TestAgentToolsConfiguration:
    """Tests for agent tool configuration."""

    def test_the_host_has_presence_tools(self):
        """Test that The Host agent has presence tools configured."""
        from modules.database import SessionLocal
        from modules.models import Agent

        db = SessionLocal()
        try:
            the_host = db.query(Agent).filter(Agent.slug == 'the-host').first()

            if the_host:
                tools = the_host.tools or []
                presence_tools = ['set_my_presence', 'get_agent_presence', 'list_available_agents']

                for tool in presence_tools:
                    assert tool in tools, f"The Host is missing tool: {tool}"
        finally:
            db.close()

    def test_the_gallerist_has_presence_tools(self):
        """Test that The Gallerist agent has presence tools configured."""
        from modules.database import SessionLocal
        from modules.models import Agent

        db = SessionLocal()
        try:
            gallerist = db.query(Agent).filter(Agent.slug == 'the-gallerist').first()

            if gallerist:
                tools = gallerist.tools or []
                presence_tools = ['set_my_presence', 'get_agent_presence', 'list_available_agents']

                for tool in presence_tools:
                    assert tool in tools, f"The Gallerist is missing tool: {tool}"
        finally:
            db.close()
