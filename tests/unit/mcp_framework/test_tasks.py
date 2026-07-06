"""
Tests for MCP Tasks.

Tests the MCP 2025-11-25 Tasks primitive for async operations.
"""

import pytest
from datetime import datetime, timedelta, timezone

from modules.mcp.tasks.models import (
    MCPTaskState,
    MCPTaskInfo,
    TaskProgress,
    TaskListResponse,
)
from modules.mcp.tasks.manager import TaskManager


class TestMCPTaskState:
    """Tests for MCPTaskState enum."""

    def test_task_states(self):
        """Test all task states exist."""
        assert MCPTaskState.WORKING.value == "working"
        assert MCPTaskState.INPUT_REQUIRED.value == "input_required"
        assert MCPTaskState.COMPLETED.value == "completed"
        assert MCPTaskState.FAILED.value == "failed"
        assert MCPTaskState.CANCELLED.value == "cancelled"


class TestMCPTaskInfo:
    """Tests for MCPTaskInfo dataclass."""

    def test_task_creation(self):
        """Test basic task creation."""
        task = MCPTaskInfo(
            task_id="task-123",
            session_id="session-456",
            tool_name="analyze",
            arguments={"data": "test"},
        )

        assert task.task_id == "task-123"
        assert task.session_id == "session-456"
        assert task.tool_name == "analyze"
        assert task.state == MCPTaskState.WORKING

    def test_task_terminal_states(self):
        """Test terminal state detection."""
        task = MCPTaskInfo(task_id="test", state=MCPTaskState.WORKING)
        assert not task.is_terminal()

        task.state = MCPTaskState.COMPLETED
        assert task.is_terminal()

        task.state = MCPTaskState.FAILED
        assert task.is_terminal()

        task.state = MCPTaskState.CANCELLED
        assert task.is_terminal()

    def test_task_expiration(self):
        """Test task expiration check."""
        task = MCPTaskInfo(
            task_id="test",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        )
        assert not task.is_expired()

        task.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        assert task.is_expired()

    def test_task_to_dict(self):
        """Test task serialization for polling."""
        task = MCPTaskInfo(
            task_id="task-123",
            state=MCPTaskState.WORKING,
            progress=0.5,
            message="Halfway done",
        )
        result = task.to_dict()

        assert result["taskId"] == "task-123"
        assert result["status"] == "working"
        assert result["progress"] == 0.5
        assert result["message"] == "Halfway done"

    def test_task_to_response(self):
        """Test task response for tools/call."""
        task = MCPTaskInfo(
            task_id="task-123",
            state=MCPTaskState.WORKING,
        )
        result = task.to_response()

        assert result["taskId"] == "task-123"
        assert result["status"] == "working"
        assert result["pollInterval"] == 5000

    def test_task_to_result_response_completed(self):
        """Test result response for completed task."""
        task = MCPTaskInfo(
            task_id="task-123",
            state=MCPTaskState.COMPLETED,
            result={"analysis": "success"},
            structured_content={"score": 0.95},
        )
        result = task.to_result_response()

        assert result["taskId"] == "task-123"
        assert result["status"] == "completed"
        assert "content" in result
        assert result["structuredContent"]["score"] == 0.95

    def test_task_to_result_response_failed(self):
        """Test result response for failed task."""
        task = MCPTaskInfo(
            task_id="task-123",
            state=MCPTaskState.FAILED,
            error={"message": "Something went wrong"},
        )
        result = task.to_result_response()

        assert result["taskId"] == "task-123"
        assert result["status"] == "failed"
        assert result["error"]["message"] == "Something went wrong"


class TestTaskProgress:
    """Tests for TaskProgress dataclass."""

    def test_progress_creation(self):
        """Test progress creation."""
        progress = TaskProgress(
            task_id="task-123",
            progress=0.75,
            message="Processing...",
        )

        assert progress.task_id == "task-123"
        assert progress.progress == 0.75
        assert progress.message == "Processing..."

    def test_progress_to_notification(self):
        """Test progress notification format."""
        progress = TaskProgress(
            task_id="task-123",
            progress=0.5,
            message="Halfway",
        )
        result = progress.to_notification()

        assert result["method"] == "notifications/progress"
        assert result["params"]["progressToken"] == "task-123"
        assert result["params"]["progress"] == 0.5
        assert result["params"]["message"] == "Halfway"


class TestTaskManager:
    """Tests for TaskManager."""

    @pytest.fixture
    def manager(self):
        """Create a task manager without Redis."""
        return TaskManager(redis_client=None, db_session_factory=None)

    @pytest.mark.asyncio
    async def test_create_task(self, manager):
        """Test task creation."""
        task = await manager.create_task(
            session_id="session-123",
            tool_name="analyze",
            arguments={"data": "test"},
            ttl=600,
        )

        assert task.task_id is not None
        assert task.session_id == "session-123"
        assert task.tool_name == "analyze"
        assert task.state == MCPTaskState.WORKING
        assert not task.is_expired()

    @pytest.mark.asyncio
    async def test_get_task(self, manager):
        """Test task retrieval."""
        task = await manager.create_task(
            session_id="session-123",
            tool_name="test",
            arguments={},
        )

        retrieved = await manager.get_task(task.task_id)

        assert retrieved is not None
        assert retrieved.task_id == task.task_id

    @pytest.mark.asyncio
    async def test_update_progress(self, manager):
        """Test progress updates."""
        task = await manager.create_task(
            session_id="session-123",
            tool_name="test",
            arguments={},
        )

        success = await manager.update_progress(
            task.task_id,
            progress=0.5,
            message="Halfway done",
        )

        assert success is True

        updated = await manager.get_task(task.task_id)
        assert updated.progress == 0.5
        assert updated.message == "Halfway done"

    @pytest.mark.asyncio
    async def test_complete_task(self, manager):
        """Test task completion."""
        task = await manager.create_task(
            session_id="session-123",
            tool_name="test",
            arguments={},
        )

        success = await manager.complete_task(
            task.task_id,
            result={"data": "success"},
            structured_content={"value": 42},
        )

        assert success is True

        completed = await manager.get_task(task.task_id)
        assert completed.state == MCPTaskState.COMPLETED
        assert completed.result["data"] == "success"
        assert completed.structured_content["value"] == 42

    @pytest.mark.asyncio
    async def test_fail_task(self, manager):
        """Test task failure."""
        task = await manager.create_task(
            session_id="session-123",
            tool_name="test",
            arguments={},
        )

        success = await manager.fail_task(
            task.task_id,
            error={"message": "Something went wrong"},
        )

        assert success is True

        failed = await manager.get_task(task.task_id)
        assert failed.state == MCPTaskState.FAILED
        assert failed.error["message"] == "Something went wrong"

    @pytest.mark.asyncio
    async def test_cancel_task(self, manager):
        """Test task cancellation."""
        task = await manager.create_task(
            session_id="session-123",
            tool_name="test",
            arguments={},
        )

        success = await manager.cancel_task(task.task_id)

        assert success is True

        cancelled = await manager.get_task(task.task_id)
        assert cancelled.state == MCPTaskState.CANCELLED

    @pytest.mark.asyncio
    async def test_cannot_complete_terminal_task(self, manager):
        """Test that terminal tasks cannot be modified."""
        task = await manager.create_task(
            session_id="session-123",
            tool_name="test",
            arguments={},
        )

        await manager.complete_task(task.task_id, result={})

        # Try to complete again
        success = await manager.complete_task(task.task_id, result={})
        assert success is False

        # Try to fail
        success = await manager.fail_task(task.task_id, error={})
        assert success is False

    @pytest.mark.asyncio
    async def test_list_tasks(self, manager):
        """Test task listing."""
        await manager.create_task(
            session_id="session-1",
            tool_name="test1",
            arguments={},
        )
        await manager.create_task(
            session_id="session-2",
            tool_name="test2",
            arguments={},
        )

        # List all
        result = await manager.list_tasks()
        assert result.total == 2

        # Filter by session
        result = await manager.list_tasks(session_id="session-1")
        assert result.total == 1
        assert result.tasks[0].session_id == "session-1"
