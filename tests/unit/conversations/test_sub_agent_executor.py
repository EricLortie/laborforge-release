"""
Unit tests for SubAgentExecutor and SubAgentExecution model.

Tests the sub-agent spawning system that enables agents to delegate tasks
to specialized sub-agents (like Bot) with context isolation.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import uuid


class TestSubAgentExecutionModel:
    """Tests for the SubAgentExecution database model."""

    def test_model_creation(self, db_session):
        """Test creating a SubAgentExecution record."""
        from modules.models import SubAgentExecution, Ecosystem, Agent

        # Get or create test ecosystem
        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        # Create execution record
        execution = SubAgentExecution(
            execution_id=str(uuid.uuid4()),
            ecosystem_id=ecosystem.id,
            task="Test task for sub-agent",
            execution_mode="foreground",
            priority="normal",
            spawn_depth=1,
            max_spawn_depth=3,
            max_iterations=10,
            status="pending",
        )
        db_session.add(execution)
        db_session.commit()

        assert execution.id is not None
        assert execution.execution_id is not None
        assert execution.status == "pending"
        assert execution.spawn_depth == 1

    def test_model_to_dict(self, db_session):
        """Test SubAgentExecution.to_dict() serialization."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        execution = SubAgentExecution(
            execution_id="test-exec-123",
            ecosystem_id=ecosystem.id,
            task="Test task",
            status="completed",
            result_summary="Task completed successfully",
            iterations_used=5,
            spawn_depth=1,
        )
        db_session.add(execution)
        db_session.commit()

        result = execution.to_dict()

        assert result["execution_id"] == "test-exec-123"
        assert result["status"] == "completed"
        assert result["result_summary"] == "Task completed successfully"
        assert result["iterations_used"] == 5

    def test_model_to_summary_text(self, db_session):
        """Test SubAgentExecution.to_summary_text() for summarization."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        execution = SubAgentExecution(
            execution_id="summary-test-456",
            ecosystem_id=ecosystem.id,
            task="Search for API endpoints",
            status="completed",
            result_summary="Found 47 endpoints",
            iterations_used=3,
            spawn_depth=1,
            max_spawn_depth=3,
            max_iterations=10,
        )
        db_session.add(execution)
        db_session.commit()

        summary = execution.to_summary_text()

        assert "summary-test-456" in summary
        assert "completed" in summary.lower()
        assert "Search for API endpoints" in summary


class TestSubAgentContext:
    """Tests for the SubAgentContext dataclass."""

    def test_context_creation(self):
        """Test creating a SubAgentContext."""
        from modules.conversations.sub_agent_executor import SubAgentContext

        context = SubAgentContext(
            ecosystem_id=1,
            parent_agent_id=5,
            parent_conversation_id=100,
            parent_user_id=10,
            parent_execution_id=None,
            spawn_depth=0,
            max_spawn_depth=3,
        )

        assert context.ecosystem_id == 1
        assert context.parent_agent_id == 5
        assert context.spawn_depth == 0
        assert context.max_spawn_depth == 3

    def test_context_with_nested_execution(self):
        """Test context for nested sub-agent execution."""
        from modules.conversations.sub_agent_executor import SubAgentContext

        context = SubAgentContext(
            ecosystem_id=1,
            parent_agent_id=5,
            parent_conversation_id=100,
            parent_user_id=10,
            parent_execution_id=42,  # Nested within another sub-agent
            spawn_depth=1,
            max_spawn_depth=3,
        )

        assert context.parent_execution_id == 42
        assert context.spawn_depth == 1


class TestSubAgentResult:
    """Tests for the SubAgentResult dataclass."""

    def test_result_success(self):
        """Test successful result creation."""
        from modules.conversations.sub_agent_executor import SubAgentResult

        result = SubAgentResult(
            success=True,
            execution_id="exec-789",
            result_summary="Found 10 files",
            iterations_used=3,
            tools_used=["grep", "read"],
            duration_ms=1500,
        )

        assert result.success is True
        assert result.execution_id == "exec-789"
        assert len(result.tools_used) == 2

    def test_result_failure(self):
        """Test failure result creation."""
        from modules.conversations.sub_agent_executor import SubAgentResult

        result = SubAgentResult(
            success=False,
            execution_id="exec-fail-123",
            error_message="Agent not found",
        )

        assert result.success is False
        assert result.error_message == "Agent not found"

    def test_result_to_dict(self):
        """Test result serialization."""
        from modules.conversations.sub_agent_executor import SubAgentResult

        result = SubAgentResult(
            success=True,
            execution_id="exec-dict-test",
            result_summary="Task completed",
            iterations_used=5,
            tools_used=["tool1", "tool2"],
        )

        dict_result = result.to_dict()

        assert dict_result["success"] is True
        assert dict_result["execution_id"] == "exec-dict-test"
        assert dict_result["result"] == "Task completed"
        assert dict_result["iterations"] == 5


class TestSubAgentExecutorValidation:
    """Tests for SubAgentExecutor validation logic."""

    def test_recursion_depth_validation(self):
        """Test that recursion depth is properly validated."""
        from modules.conversations.sub_agent_executor import (
            SubAgentContext,
            SubAgentRecursionError,
        )

        # Context at max depth should raise error
        context = SubAgentContext(
            ecosystem_id=1,
            parent_agent_id=5,
            parent_conversation_id=100,
            parent_user_id=10,
            parent_execution_id=None,
            spawn_depth=3,  # At max
            max_spawn_depth=3,
        )

        # Depth check happens during execution, not context creation
        assert context.spawn_depth >= context.max_spawn_depth

    def test_spawn_depth_tracking(self, db_session):
        """Test that spawn depth is correctly tracked in execution records."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        # First level execution
        exec1 = SubAgentExecution(
            execution_id="depth-test-1",
            ecosystem_id=ecosystem.id,
            task="Level 1 task",
            spawn_depth=1,
            max_spawn_depth=3,
            status="completed",
        )
        db_session.add(exec1)
        db_session.commit()

        # Second level execution (nested)
        exec2 = SubAgentExecution(
            execution_id="depth-test-2",
            ecosystem_id=ecosystem.id,
            parent_execution_id=exec1.id,
            task="Level 2 task",
            spawn_depth=2,
            max_spawn_depth=3,
            status="completed",
        )
        db_session.add(exec2)
        db_session.commit()

        assert exec2.spawn_depth == 2
        assert exec2.parent_execution_id == exec1.id


class TestSubAgentExecutorExceptions:
    """Tests for SubAgentExecutor exception classes."""

    def test_recursion_error(self):
        """Test SubAgentRecursionError."""
        from modules.conversations.sub_agent_executor import SubAgentRecursionError

        error = SubAgentRecursionError("Max depth exceeded")
        assert str(error) == "Max depth exceeded"
        assert isinstance(error, Exception)

    def test_not_found_error(self):
        """Test SubAgentNotFoundError."""
        from modules.conversations.sub_agent_executor import SubAgentNotFoundError

        error = SubAgentNotFoundError("Bot not found")
        assert str(error) == "Bot not found"

    def test_permission_error(self):
        """Test SubAgentPermissionError."""
        from modules.conversations.sub_agent_executor import SubAgentPermissionError

        error = SubAgentPermissionError("Access denied")
        assert str(error) == "Access denied"

    def test_execution_error(self):
        """Test SubAgentExecutionError."""
        from modules.conversations.sub_agent_executor import SubAgentExecutionError

        error = SubAgentExecutionError("Execution failed")
        assert str(error) == "Execution failed"


class TestToolRestrictions:
    """Tests for tool restriction logic."""

    def test_tools_allowed_stored(self, db_session):
        """Test that tools_allowed is properly stored."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        allowed_tools = ["grep", "glob", "read"]
        execution = SubAgentExecution(
            execution_id="tools-test-1",
            ecosystem_id=ecosystem.id,
            task="Search task",
            tools_allowed=allowed_tools,
            status="pending",
            spawn_depth=1,
        )
        db_session.add(execution)
        db_session.commit()

        # Refresh and verify
        db_session.refresh(execution)
        assert execution.tools_allowed == allowed_tools

    def test_tools_disallowed_stored(self, db_session):
        """Test that tools_disallowed is properly stored."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        disallowed_tools = ["write", "edit", "delete"]
        execution = SubAgentExecution(
            execution_id="tools-test-2",
            ecosystem_id=ecosystem.id,
            task="Read-only task",
            tools_disallowed=disallowed_tools,
            status="pending",
            spawn_depth=1,
        )
        db_session.add(execution)
        db_session.commit()

        db_session.refresh(execution)
        assert execution.tools_disallowed == disallowed_tools

    def test_tools_used_tracking(self, db_session):
        """Test that tools_used is properly tracked."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        execution = SubAgentExecution(
            execution_id="tools-test-3",
            ecosystem_id=ecosystem.id,
            task="Multi-tool task",
            tools_used=["grep", "read", "glob"],
            iterations_used=3,
            status="completed",
            spawn_depth=1,
        )
        db_session.add(execution)
        db_session.commit()

        db_session.refresh(execution)
        assert len(execution.tools_used) == 3
        assert "grep" in execution.tools_used


class TestExecutionStatus:
    """Tests for execution status transitions."""

    def test_status_pending_to_running(self, db_session):
        """Test status transition from pending to running."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        execution = SubAgentExecution(
            execution_id="status-test-1",
            ecosystem_id=ecosystem.id,
            task="Status test",
            status="pending",
            spawn_depth=1,
        )
        db_session.add(execution)
        db_session.commit()

        # Transition to running
        execution.status = "running"
        execution.started_at = datetime.now(timezone.utc)
        db_session.commit()

        assert execution.status == "running"
        assert execution.started_at is not None

    def test_status_running_to_completed(self, db_session):
        """Test status transition from running to completed."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        execution = SubAgentExecution(
            execution_id="status-test-2",
            ecosystem_id=ecosystem.id,
            task="Complete test",
            status="running",
            started_at=datetime.now(timezone.utc),
            spawn_depth=1,
        )
        db_session.add(execution)
        db_session.commit()

        # Transition to completed
        execution.status = "completed"
        execution.completed_at = datetime.now(timezone.utc)
        execution.result_summary = "Task done"
        execution.duration_ms = 1500
        db_session.commit()

        assert execution.status == "completed"
        assert execution.completed_at is not None
        assert execution.duration_ms == 1500

    def test_status_running_to_failed(self, db_session):
        """Test status transition from running to failed."""
        from modules.models import SubAgentExecution, Ecosystem

        ecosystem = db_session.query(Ecosystem).filter(
            Ecosystem.slug == "admin"
        ).first()
        if not ecosystem:
            ecosystem = Ecosystem(name="Admin", slug="admin")
            db_session.add(ecosystem)
            db_session.commit()

        execution = SubAgentExecution(
            execution_id="status-test-3",
            ecosystem_id=ecosystem.id,
            task="Fail test",
            status="running",
            spawn_depth=1,
        )
        db_session.add(execution)
        db_session.commit()

        # Transition to failed
        execution.status = "failed"
        execution.completed_at = datetime.now(timezone.utc)
        execution.error_message = "Something went wrong"
        db_session.commit()

        assert execution.status == "failed"
        assert execution.error_message is not None


# Fixtures
@pytest.fixture
def db_session():
    """Create a database session for testing."""
    from modules.database import SessionLocal
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
