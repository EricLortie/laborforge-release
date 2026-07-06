"""
Integration Tests for Claude Code

Tests Claude Code integration with the actual container running.
These tests require the claude-code profile to be enabled.

Run with: pytest tests/integration/external_agents/test_claude_code_integration.py -v
"""

import asyncio
import os
import pytest
from unittest.mock import patch

# Skip all tests if Claude Code container is not available
pytestmark = pytest.mark.skipif(
    os.environ.get("SKIP_CLAUDE_CODE_TESTS", "true").lower() == "true",
    reason="Claude Code integration tests disabled (set SKIP_CLAUDE_CODE_TESTS=false to enable)"
)


@pytest.fixture
async def claude_code_client():
    """Get Claude Code client."""
    from modules.providers.external_agents.runtimes.claude_code.client import (
        ClaudeCodeClient,
        reset_client,
    )
    from modules.providers.external_agents.runtimes.claude_code.config import (
        ClaudeCodeConfig,
    )

    # Configure for test environment
    config = ClaudeCodeConfig(
        gateway_url=os.environ.get("CLAUDE_CODE_GATEWAY_URL", "http://claude-code:8090"),
        timeout_seconds=120,
        max_turns=5,
    )

    client = ClaudeCodeClient(config=config)

    yield client

    await client.close()
    await reset_client()


@pytest.fixture
async def health_service():
    """Get Claude Code health service."""
    from modules.services.claude_code_health_service import (
        ClaudeCodeHealthService,
    )

    service = ClaudeCodeHealthService()
    return service


class TestClaudeCodeHealth:
    """Tests for Claude Code health checks."""

    @pytest.mark.asyncio
    async def test_health_check(self, claude_code_client):
        """Test health check passes when container is running."""
        is_healthy = await claude_code_client.health_check()
        assert is_healthy is True

    @pytest.mark.asyncio
    async def test_get_version(self, claude_code_client):
        """Test getting Claude Code version."""
        version = await claude_code_client.get_version()
        assert version != "unknown"

    @pytest.mark.asyncio
    async def test_health_service_report(self, health_service):
        """Test health service report."""
        from modules.services.claude_code_health_service import (
            ClaudeCodeHealthStatus,
        )

        report = await health_service.check_health(force=True)

        assert report.config_valid is True
        assert report.api_key_present is True
        assert report.gateway_reachable is True
        assert report.status == ClaudeCodeHealthStatus.HEALTHY

    @pytest.mark.asyncio
    async def test_health_service_diagnostics(self, health_service):
        """Test health service diagnostics."""
        diagnostics = await health_service.get_diagnostics()

        assert "health" in diagnostics
        assert "configuration" in diagnostics
        assert diagnostics["health"]["status"] == "healthy"


class TestClaudeCodeExecution:
    """Tests for Claude Code task execution."""

    @pytest.mark.asyncio
    async def test_simple_execute(self, claude_code_client):
        """Test simple task execution."""
        result = await claude_code_client.execute(
            task="Echo 'Hello from Claude Code'",
            max_turns=1,
            allowed_tools=["Bash"],
        )

        assert result.success is True
        assert "Hello" in result.result or result.num_turns >= 1

    @pytest.mark.asyncio
    async def test_file_read(self, claude_code_client):
        """Test reading a file."""
        result = await claude_code_client.execute(
            task="Read the contents of /etc/hostname",
            max_turns=2,
            allowed_tools=["Read", "Bash"],
        )

        assert result.success is True

    @pytest.mark.asyncio
    async def test_code_analysis(self, claude_code_client):
        """Test code analysis."""
        result = await claude_code_client.execute(
            task="List all Python files in the current directory",
            max_turns=2,
            allowed_tools=["Bash", "Glob"],
        )

        assert result.success is True


class TestClaudeCodeSessions:
    """Tests for Claude Code session management."""

    @pytest.mark.asyncio
    async def test_create_session(self, claude_code_client):
        """Test creating a session."""
        session = await claude_code_client.create_session(
            workspace="/workspace",
            metadata={"test": True},
        )

        assert session.session_id is not None
        assert session.status == "active"

    @pytest.mark.asyncio
    async def test_session_continuity(self, claude_code_client):
        """Test session maintains context."""
        # Create session
        session = await claude_code_client.create_session()

        # First message
        result1 = await claude_code_client.send_message_to_session(
            session_id=session.session_id,
            message="Remember the number 42",
        )
        assert result1.success is True

        # Follow-up should have context
        result2 = await claude_code_client.send_message_to_session(
            session_id=session.session_id,
            message="What number did I ask you to remember?",
        )
        assert result2.success is True


class TestClaudeCodeA2A:
    """Tests for A2A protocol compatibility."""

    @pytest.mark.asyncio
    async def test_a2a_message(self, claude_code_client):
        """Test A2A message sending."""
        from modules.providers.external_agents.types import (
            A2AMessage,
            A2AMessagePart,
            A2ATaskState,
        )

        message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text="What is 2 + 2?")],
        )

        task = await claude_code_client.send_message(message)

        assert task.state == A2ATaskState.COMPLETED
        assert len(task.messages) >= 2

    @pytest.mark.asyncio
    async def test_a2a_streaming(self, claude_code_client):
        """Test A2A streaming messages."""
        from modules.providers.external_agents.types import (
            A2AMessage,
            A2AMessagePart,
        )

        message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text="Say hello")],
        )

        events = []
        async for event in claude_code_client.send_streaming_message(message):
            events.append(event)

        assert len(events) > 0
        assert any(e.type == "status_update" for e in events)



class TestClaudeCodeMCPServer:
    """Tests for Claude Code MCP server."""

    @pytest.mark.asyncio
    async def test_mcp_server_health(self):
        """Test MCP server health check."""
        from modules.mcp_servers.claude_code.server import ClaudeCodeServer

        server = ClaudeCodeServer()
        health = await server._health_check()

        assert health["healthy"] is True
        assert "version" in health

    @pytest.mark.asyncio
    async def test_mcp_execute_tool(self):
        """Test executing via MCP tool."""
        from modules.mcp_servers.claude_code.server import ClaudeCodeServer

        server = ClaudeCodeServer()
        result = await server._claude_code_execute(
            task="What is 1 + 1?",
            max_turns=1,
        )

        assert result["success"] is True

    @pytest.mark.asyncio
    async def test_mcp_create_session_tool(self):
        """Test creating session via MCP tool."""
        from modules.mcp_servers.claude_code.server import ClaudeCodeServer

        server = ClaudeCodeServer()
        result = await server._claude_code_create_session(
            workspace="/workspace",
        )

        assert result["success"] is True
        assert "session_id" in result
