"""
Unit Tests for Claude Code Client

Tests the Claude Code runtime client without requiring the actual
Claude Code container to be running.
"""

import asyncio
import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

from modules.providers.external_agents.runtimes.claude_code.client import (
    ClaudeCodeClient,
    ClaudeCodeResult,
    ClaudeCodeSession,
)
from modules.providers.external_agents.runtimes.claude_code.config import (
    ClaudeCodeConfig,
    reset_config,
)
from modules.providers.external_agents.types import (
    A2AMessage,
    A2AMessagePart,
    A2ATaskState,
)


@pytest.fixture
def config():
    """Create test configuration."""
    return ClaudeCodeConfig(
        gateway_url="http://test-claude-code:8090",
        timeout_seconds=30,
        max_turns=10,
        api_key="test-api-key",
    )


@pytest.fixture
def client(config):
    """Create test client."""
    return ClaudeCodeClient(config=config)


@pytest.fixture
def mock_response():
    """Create mock HTTP response."""
    response = AsyncMock()
    response.status = 200
    response.json = AsyncMock(return_value={
        "success": True,
        "result": "Task completed successfully",
        "session_id": "test-session-123",
        "num_turns": 3,
        "total_cost_usd": 0.05,
    })
    return response


class TestClaudeCodeConfig:
    """Tests for ClaudeCodeConfig."""

    def test_default_config(self):
        """Test default configuration values."""
        reset_config()
        config = ClaudeCodeConfig()

        assert config.gateway_url == "http://claude-code:8090"
        assert config.timeout_seconds == 600
        assert config.max_turns == 25
        assert "Read" in config.allowed_tools
        assert "Write" in config.allowed_tools
        assert "Bash" in config.allowed_tools

    def test_from_dict(self):
        """Test configuration from dictionary."""
        data = {
            "gateway_url": "http://custom:9000",
            "max_turns": 50,
            "timeout_seconds": 120,
        }

        config = ClaudeCodeConfig.from_dict(data)

        assert config.gateway_url == "http://custom:9000"
        assert config.max_turns == 50
        assert config.timeout_seconds == 120

    def test_to_dict(self):
        """Test configuration to dictionary (excludes secrets)."""
        config = ClaudeCodeConfig(
            gateway_url="http://test:8090",
            api_key="secret-key",
        )

        result = config.to_dict()

        assert result["gateway_url"] == "http://test:8090"
        assert "api_key" not in result  # Should be excluded


class TestClaudeCodeClient:
    """Tests for ClaudeCodeClient."""

    def test_provider_type(self, client):
        """Test provider type."""
        from modules.providers.external_agents.types import ExternalAgentProviderType

        assert client.provider_type == ExternalAgentProviderType.LOCAL_RUNTIME

    def test_provider_name(self, client):
        """Test provider name."""
        assert client.provider_name == "Claude Code"

    @pytest.mark.asyncio
    async def test_health_check_success(self, client):
        """Test successful health check."""
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value={"status": "healthy"})

        # Create mock session with proper async context manager for .get()
        mock_http_session = MagicMock()
        mock_cm = AsyncMock()
        mock_cm.__aenter__.return_value = mock_resp
        mock_http_session.get.return_value = mock_cm

        with patch.object(client, "_get_http_session", new=AsyncMock(return_value=mock_http_session)):
            result = await client.health_check()

            assert result is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self, client):
        """Test failed health check."""
        with patch.object(client, "_get_http_session") as mock_session:
            mock_session.return_value.get = AsyncMock(side_effect=Exception("Connection refused"))

            result = await client.health_check()

            assert result is False

    @pytest.mark.asyncio
    async def test_execute_success(self, client, mock_response):
        """Test successful task execution."""
        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_response
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            result = await client.execute(
                task="Fix the bug in auth.py",
                working_directory="/workspace",
            )

            assert result.success is True
            assert result.result == "Task completed successfully"
            assert result.session_id == "test-session-123"
            assert result.num_turns == 3

    @pytest.mark.asyncio
    async def test_execute_timeout(self, client):
        """Test task execution timeout."""
        # Create mock session that raises TimeoutError on post
        mock_http_session = MagicMock()
        mock_http_session.post.side_effect = asyncio.TimeoutError()

        with patch.object(client, "_get_http_session", new=AsyncMock(return_value=mock_http_session)):
            result = await client.execute(task="Long running task")

            assert result.success is False
            assert "timed out" in result.error.lower()

    @pytest.mark.asyncio
    async def test_create_session(self, client):
        """Test session creation."""
        mock_resp = AsyncMock()
        mock_resp.status = 201
        mock_resp.json = AsyncMock(return_value={
            "id": "session-456",
            "workspace": "/workspace",
            "status": "active",
        })

        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_resp
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            session = await client.create_session(workspace="/workspace")

            assert session.session_id == "session-456"
            assert session.workspace == "/workspace"
            assert session.status == "active"

    @pytest.mark.asyncio
    async def test_send_message_to_session(self, client, mock_response):
        """Test sending message to existing session."""
        # Pre-create a session
        client._sessions["session-123"] = ClaudeCodeSession(
            session_id="session-123",
            workspace="/workspace",
        )

        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_response
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            result = await client.send_message_to_session(
                session_id="session-123",
                message="Now add tests",
            )

            assert result.success is True

    @pytest.mark.asyncio
    async def test_a2a_send_message(self, client, mock_response):
        """Test A2A protocol message sending."""
        message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text="Implement the feature")],
        )

        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_response
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            task = await client.send_message(message)

            assert task.state == A2ATaskState.COMPLETED
            assert len(task.messages) == 2  # Original + response

    @pytest.mark.asyncio
    async def test_a2a_send_message_failure(self, client):
        """Test A2A message sending failure."""
        message = A2AMessage(
            role="user",
            parts=[A2AMessagePart(type="text", text="Bad task")],
        )

        mock_resp = AsyncMock()
        mock_resp.status = 500
        mock_resp.json = AsyncMock(return_value={"error": "Internal error"})

        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_resp
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            task = await client.send_message(message)

            assert task.state == A2ATaskState.FAILED

    @pytest.mark.asyncio
    async def test_git_clone(self, client, mock_response):
        """Test git clone operation."""
        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_response
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            result = await client.git_clone(
                repo_url="https://github.com/example/repo.git",
                branch="main",
            )

            assert result.success is True

    @pytest.mark.asyncio
    async def test_run_tests(self, client, mock_response):
        """Test running tests."""
        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_response
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            result = await client.run_tests(test_path="tests/")

            assert result.success is True

    @pytest.mark.asyncio
    async def test_review_code(self, client, mock_response):
        """Test code review."""
        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_response
            mock_session.return_value.post = MagicMock(return_value=mock_cm)

            result = await client.review_code(
                file_path="src/auth.py",
                focus="security",
            )

            assert result.success is True

    @pytest.mark.asyncio
    async def test_list_agents(self, client):
        """Test listing agents."""
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value={
            "agents": [{
                "id": "claude-code-developer",
                "name": "Claude Code Developer",
                "capabilities": ["code_generation"],
            }]
        })

        with patch.object(client, "_get_http_session") as mock_session:
            mock_cm = AsyncMock()
            mock_cm.__aenter__.return_value = mock_resp
            mock_session.return_value.get = MagicMock(return_value=mock_cm)

            agents = await client.list_agents()

            assert len(agents) == 1
            assert agents[0]["id"] == "claude-code-developer"


class TestClaudeCodeSession:
    """Tests for ClaudeCodeSession."""

    def test_session_creation(self):
        """Test session dataclass creation."""
        session = ClaudeCodeSession(
            session_id="test-123",
            workspace="/workspace",
        )

        assert session.session_id == "test-123"
        assert session.workspace == "/workspace"
        assert session.status == "active"
        assert session.messages == []

    def test_session_with_metadata(self):
        """Test session with metadata."""
        session = ClaudeCodeSession(
            session_id="test-456",
            workspace="/workspace",
            metadata={"project": "test-project"},
        )

        assert session.metadata["project"] == "test-project"


class TestClaudeCodeResult:
    """Tests for ClaudeCodeResult."""

    def test_success_result(self):
        """Test successful result."""
        result = ClaudeCodeResult(
            success=True,
            result="Task completed",
            session_id="sess-123",
            num_turns=5,
            total_cost_usd=0.10,
        )

        assert result.success is True
        assert result.result == "Task completed"
        assert result.error is None

    def test_failure_result(self):
        """Test failure result."""
        result = ClaudeCodeResult(
            success=False,
            result="",
            error="Connection refused",
            exit_code=-1,
        )

        assert result.success is False
        assert result.error == "Connection refused"
        assert result.exit_code == -1
