"""
Unit tests for the Agent Control MCP Server.

Tests the summon_bot tool and related sub-agent management functionality.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone


class TestAgentControlServerInit:
    """Tests for AgentControlServer initialization."""

    def test_server_initialization(self):
        """Test that server initializes correctly."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        assert server.SERVER_NAME == "agent-control-server"
        assert server.SERVER_VERSION == "1.0.0"
        assert len(server._tool_definitions) > 0

    def test_server_tools_registered(self):
        """Test that all expected tools are registered."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()
        tool_names = list(server._tool_definitions.keys())

        expected_tools = [
            "summon_bot",
            "check_sub_agent",
            "resume_sub_agent",
            "cancel_sub_agent",
            "list_sub_agents",
            "health_check",
        ]

        for tool in expected_tools:
            assert tool in tool_names, f"Tool '{tool}' not registered"

    def test_summon_bot_schema(self):
        """Test that summon_bot has correct input schema."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()
        summon_tool = server._tool_definitions.get("summon_bot")

        assert summon_tool is not None
        schema = summon_tool.input_schema

        # Check required params
        assert "task" in schema.get("properties", {})

        # Check optional params exist
        assert "tools" in schema.get("properties", {})
        assert "max_iterations" in schema.get("properties", {})
        assert "execution_mode" in schema.get("properties", {})


class TestSummonBotValidation:
    """Tests for summon_bot input validation."""

    @pytest.mark.asyncio
    async def test_summon_bot_no_db(self):
        """Test summon_bot returns error when no db provided."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        result = await server.summon_bot(
            task="Test task",
            db=None,
            ecosystem_id=1,
            agent_id=1,
        )

        assert result["success"] is False
        assert "Database session not available" in result["error"]

    @pytest.mark.asyncio
    async def test_summon_bot_no_ecosystem(self):
        """Test summon_bot returns error when no ecosystem_id."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()
        mock_db = MagicMock()

        result = await server.summon_bot(
            task="Test task",
            db=mock_db,
            ecosystem_id=None,
            agent_id=1,
        )

        assert result["success"] is False
        assert "Ecosystem ID not available" in result["error"]

    @pytest.mark.asyncio
    async def test_summon_bot_no_agent(self):
        """Test summon_bot returns error when no agent_id."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()
        mock_db = MagicMock()

        result = await server.summon_bot(
            task="Test task",
            db=mock_db,
            ecosystem_id=1,
            agent_id=None,
        )

        assert result["success"] is False
        assert "Agent ID not available" in result["error"]


class TestCheckSubAgent:
    """Tests for check_sub_agent tool."""

    @pytest.mark.asyncio
    async def test_check_sub_agent_no_db(self):
        """Test check_sub_agent returns error when no db."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        result = await server.check_sub_agent(
            agent_id="test-exec-123",
            db=None,
        )

        assert result["success"] is False
        assert "Database session not available" in result["error"]

    @pytest.mark.asyncio
    async def test_check_sub_agent_not_found(self):
        """Test check_sub_agent returns error for unknown execution."""
        from modules.mcp_servers.agent_control.server import AgentControlServer
        from modules.models import SubAgentExecution

        server = AgentControlServer()

        # Mock db that returns no execution
        mock_db = MagicMock()
        mock_query = MagicMock()
        mock_query.filter.return_value.first.return_value = None
        mock_db.query.return_value = mock_query

        result = await server.check_sub_agent(
            agent_id="nonexistent-123",
            db=mock_db,
        )

        assert result["success"] is False
        assert "not found" in result["error"]


class TestCancelSubAgent:
    """Tests for cancel_sub_agent tool."""

    @pytest.mark.asyncio
    async def test_cancel_sub_agent_no_db(self):
        """Test cancel_sub_agent returns error when no db."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        result = await server.cancel_sub_agent(
            agent_id="test-exec-123",
            db=None,
        )

        assert result["success"] is False
        assert "Database session not available" in result["error"]


class TestListSubAgents:
    """Tests for list_sub_agents tool."""

    @pytest.mark.asyncio
    async def test_list_sub_agents_no_db(self):
        """Test list_sub_agents returns error when no db."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        result = await server.list_sub_agents(
            db=None,
        )

        assert result["success"] is False
        assert "Database session not available" in result["error"]

    @pytest.mark.asyncio
    async def test_list_sub_agents_empty(self):
        """Test list_sub_agents returns empty list correctly."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        # Mock db that returns empty list
        mock_db = MagicMock()
        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.order_by.return_value = mock_query
        mock_query.limit.return_value = mock_query
        mock_query.all.return_value = []
        mock_db.query.return_value = mock_query

        result = await server.list_sub_agents(
            db=mock_db,
            ecosystem_id=1,
        )

        assert result["success"] is True
        assert result["count"] == 0
        assert result["executions"] == []


class TestHealthCheck:
    """Tests for health_check tool."""

    @pytest.mark.asyncio
    async def test_health_check_basic(self):
        """Test basic health check without db."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        result = await server._health_check()

        assert result["status"] == "healthy"
        assert result["service"] == "agent-control-server"
        assert "tools_count" in result

    @pytest.mark.asyncio
    async def test_health_check_with_stats(self):
        """Test health check with database stats."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()

        # Mock db with stats
        mock_db = MagicMock()
        mock_query = MagicMock()
        mock_query.filter.return_value = mock_query
        mock_query.count.return_value = 5
        mock_db.query.return_value = mock_query

        result = await server._health_check(db=mock_db)

        assert result["status"] == "healthy"
        assert "stats" in result


class TestToolActionCosts:
    """Tests for tool action cost assignments."""

    def test_summon_bot_high_cost(self):
        """Test that summon_bot has appropriate high cost."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()
        summon_tool = server._tool_definitions.get("summon_bot")

        assert summon_tool is not None
        assert summon_tool.action_cost >= 5  # High cost for spawning

    def test_check_sub_agent_low_cost(self):
        """Test that check_sub_agent has low cost."""
        from modules.mcp_servers.agent_control.server import AgentControlServer

        server = AgentControlServer()
        check_tool = server._tool_definitions.get("check_sub_agent")

        assert check_tool is not None
        assert check_tool.action_cost <= 2  # Low cost for status check


class TestErrorHandling:
    """Tests for error handling in agent control server."""

    def test_recursion_error_types_exist(self):
        """Test that error types are properly defined."""
        from modules.conversations.sub_agent_executor import (
            SubAgentRecursionError,
            SubAgentNotFoundError,
            SubAgentPermissionError,
            SubAgentExecutionError,
            SubAgentError,
        )

        # All errors should inherit from SubAgentError
        assert issubclass(SubAgentRecursionError, SubAgentError)
        assert issubclass(SubAgentNotFoundError, SubAgentError)
        assert issubclass(SubAgentPermissionError, SubAgentError)
        assert issubclass(SubAgentExecutionError, SubAgentError)

    def test_error_messages(self):
        """Test that error messages are preserved."""
        from modules.conversations.sub_agent_executor import (
            SubAgentRecursionError,
            SubAgentNotFoundError,
        )

        recursion_error = SubAgentRecursionError("Max depth exceeded")
        assert "Max depth exceeded" in str(recursion_error)

        not_found_error = SubAgentNotFoundError("Bot not found")
        assert "Bot not found" in str(not_found_error)
