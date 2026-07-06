# tests/unit/workflows/test_workflow_executor_fixes.py
"""
Unit tests for workflow executor fixes:
- Input validation against workflow input_schema
- Retry logic implementation
- Event emission logging levels
"""
# pylint: disable=protected-access

import pytest
from unittest.mock import Mock, AsyncMock, patch

from modules.workflows.executor import (
    validate_workflow_input,
    InputValidationError,
    WorkflowExecutor,
)


class TestInputValidation:
    """Test workflow input validation."""

    def test_validate_empty_schema_passes(self):
        """Empty schema should pass any input."""
        input_state = {"foo": "bar", "count": 42}
        is_valid, missing, invalid = validate_workflow_input(input_state, {})
        assert is_valid is True
        assert missing == []
        assert invalid == []

    def test_validate_none_schema_passes(self):
        """None schema should pass any input."""
        input_state = {"foo": "bar"}
        is_valid, missing, invalid = validate_workflow_input(input_state, None)
        assert is_valid is True

    def test_validate_required_fields_missing(self):
        """Missing required fields should fail validation."""
        input_state = {"foo": "bar"}
        schema = {
            "required": ["ecosystem_id", "agent_id"],
            "properties": {
                "ecosystem_id": {"type": "integer"},
                "agent_id": {"type": "integer"},
            }
        }
        is_valid, missing, invalid = validate_workflow_input(input_state, schema)
        assert is_valid is False
        assert "ecosystem_id" in missing
        assert "agent_id" in missing

    def test_validate_required_fields_present(self):
        """Present required fields should pass validation."""
        input_state = {"ecosystem_id": 1, "agent_id": 5}
        schema = {
            "required": ["ecosystem_id", "agent_id"],
            "properties": {
                "ecosystem_id": {"type": "integer"},
                "agent_id": {"type": "integer"},
            }
        }
        is_valid, missing, invalid = validate_workflow_input(input_state, schema)
        assert is_valid is True
        assert missing == []
        assert invalid == []

    def test_validate_type_string(self):
        """String type validation."""
        schema = {
            "properties": {
                "name": {"type": "string"}
            }
        }

        # Valid string
        is_valid, _, invalid = validate_workflow_input({"name": "test"}, schema)
        assert is_valid is True

        # Invalid: integer instead of string
        is_valid, _, invalid = validate_workflow_input({"name": 123}, schema)
        assert is_valid is False
        assert len(invalid) == 1
        assert invalid[0][0] == "name"

    def test_validate_type_integer(self):
        """Integer type validation."""
        schema = {
            "properties": {
                "count": {"type": "integer"}
            }
        }

        # Valid integer
        is_valid, _, _ = validate_workflow_input({"count": 42}, schema)
        assert is_valid is True

        # Valid: string that can be parsed as int
        is_valid, _, _ = validate_workflow_input({"count": "42"}, schema)
        assert is_valid is True

        # Invalid: string that can't be parsed
        is_valid, _, invalid = validate_workflow_input({"count": "abc"}, schema)
        assert is_valid is False

    def test_validate_type_array(self):
        """Array type validation."""
        schema = {
            "properties": {
                "items": {"type": "array"}
            }
        }

        # Valid array
        is_valid, _, _ = validate_workflow_input({"items": [1, 2, 3]}, schema)
        assert is_valid is True

        # Invalid: dict instead of array
        is_valid, _, invalid = validate_workflow_input({"items": {"a": 1}}, schema)
        assert is_valid is False

    def test_validate_type_object(self):
        """Object type validation."""
        schema = {
            "properties": {
                "config": {"type": "object"}
            }
        }

        # Valid object
        is_valid, _, _ = validate_workflow_input({"config": {"key": "value"}}, schema)
        assert is_valid is True

        # Invalid: list instead of object
        is_valid, _, invalid = validate_workflow_input({"config": [1, 2]}, schema)
        assert is_valid is False

    def test_validate_type_boolean(self):
        """Boolean type validation."""
        schema = {
            "properties": {
                "enabled": {"type": "boolean"}
            }
        }

        # Valid boolean
        is_valid, _, _ = validate_workflow_input({"enabled": True}, schema)
        assert is_valid is True

        # Invalid: string instead of boolean
        is_valid, _, invalid = validate_workflow_input({"enabled": "true"}, schema)
        assert is_valid is False

    def test_validate_combined_required_and_types(self):
        """Combined validation of required fields and types."""
        input_state = {
            "ecosystem_id": 1,
            "query": "test search",
            # Missing: agent_id (required)
            # Wrong type: max_results should be integer
            "max_results": "ten"
        }
        schema = {
            "required": ["ecosystem_id", "query", "agent_id"],
            "properties": {
                "ecosystem_id": {"type": "integer"},
                "query": {"type": "string"},
                "agent_id": {"type": "integer"},
                "max_results": {"type": "integer"},
            }
        }

        is_valid, missing, invalid = validate_workflow_input(input_state, schema)
        assert is_valid is False
        assert "agent_id" in missing
        assert len(invalid) == 1
        assert invalid[0][0] == "max_results"

    def test_validate_null_values_in_required_fields(self):
        """Null values in required fields should fail."""
        input_state = {"ecosystem_id": None, "query": "test"}
        schema = {
            "required": ["ecosystem_id", "query"],
            "properties": {
                "ecosystem_id": {"type": "integer"},
                "query": {"type": "string"},
            }
        }

        is_valid, missing, _ = validate_workflow_input(input_state, schema)
        assert is_valid is False
        assert "ecosystem_id" in missing


class TestInputValidationError:
    """Test InputValidationError exception."""

    def test_exception_attributes(self):
        """Exception should store missing and invalid fields."""
        error = InputValidationError(
            "Validation failed",
            missing_fields=["field1", "field2"],
            invalid_fields=[("field3", "Expected string")]
        )

        assert error.missing_fields == ["field1", "field2"]
        assert error.invalid_fields == [("field3", "Expected string")]
        assert "Validation failed" in str(error)

    def test_exception_default_values(self):
        """Exception should have default empty lists."""
        error = InputValidationError("Test error")
        assert error.missing_fields == []
        assert error.invalid_fields == []


class TestWorkflowExecutorRetry:
    """Test workflow executor retry logic."""

    @pytest.fixture
    def mock_workflow(self):
        """Create a mock workflow."""
        workflow = Mock()
        workflow.id = 1
        workflow.name = "Test Workflow"
        workflow.max_retries = 2
        workflow.ecosystem_id = 1
        workflow.input_schema = {}
        workflow.reactflow_definition = {"nodes": [], "edges": []}
        workflow.conversation_integration = False
        return workflow

    @pytest.mark.asyncio
    async def test_retry_on_retryable_error(self, mock_workflow):
        """Should retry on retryable errors."""
        executor = WorkflowExecutor()

        # Mock execute_workflow to fail first, succeed second
        call_count = 0

        async def mock_execute(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                yield {
                    "status": "failed",
                    "error": "Transient error",
                    "retryable": True,
                    "completed": True,
                    "retry_strategy": {
                        "initial_delay_seconds": 0.01,
                        "max_delay_seconds": 0.1,
                        "backoff_multiplier": 2.0
                    }
                }
            else:
                yield {"status": "completed", "completed": True}

        with patch.object(executor, 'execute_workflow', mock_execute):
            results = []
            async for result in executor.execute_workflow_with_retry(
                workflow=mock_workflow,
                input_state={"ecosystem_id": 1},
                max_retries=2
            ):
                results.append(result)

        # Should have retrying status and final success
        statuses = [r.get("status") for r in results]
        assert "retrying" in statuses
        assert "completed" in statuses

    @pytest.mark.asyncio
    async def test_no_retry_on_non_retryable_error(self, mock_workflow):
        """Should not retry on non-retryable errors."""
        executor = WorkflowExecutor()

        async def mock_execute(*args, **kwargs):
            yield {
                "status": "failed",
                "error": "Permanent error",
                "retryable": False,
                "completed": True
            }

        with patch.object(executor, 'execute_workflow', mock_execute):
            results = []
            async for result in executor.execute_workflow_with_retry(
                workflow=mock_workflow,
                input_state={"ecosystem_id": 1},
                max_retries=2
            ):
                results.append(result)

        # Should have only the failed result, no retry
        assert len(results) == 1
        assert results[0]["status"] == "failed"
        assert results[0].get("retry_attempts") == 1

    @pytest.mark.asyncio
    async def test_max_retries_reached(self, mock_workflow):
        """Should stop after max retries."""
        executor = WorkflowExecutor()

        async def mock_execute(*args, **kwargs):
            yield {
                "status": "failed",
                "error": "Always fails",
                "retryable": True,
                "completed": True,
                "retry_strategy": {
                    "initial_delay_seconds": 0.01,
                    "max_delay_seconds": 0.1,
                    "backoff_multiplier": 2.0
                }
            }

        with patch.object(executor, 'execute_workflow', mock_execute):
            results = []
            async for result in executor.execute_workflow_with_retry(
                workflow=mock_workflow,
                input_state={"ecosystem_id": 1},
                max_retries=2
            ):
                results.append(result)

        # Should have retrying statuses and final failure
        final_result = results[-1]
        assert final_result["status"] == "failed"
        assert final_result.get("max_retries_reached") is True
        assert final_result.get("retry_attempts") == 3  # 1 initial + 2 retries

    @pytest.mark.asyncio
    async def test_success_on_first_attempt(self, mock_workflow):
        """Successful execution should not trigger retries."""
        executor = WorkflowExecutor()

        async def mock_execute(*args, **kwargs):
            yield {"status": "running", "node_id": "node1"}
            yield {"status": "completed", "completed": True}

        with patch.object(executor, 'execute_workflow', mock_execute):
            results = []
            async for result in executor.execute_workflow_with_retry(
                workflow=mock_workflow,
                input_state={"ecosystem_id": 1}
            ):
                results.append(result)

        # Should have running and completed, no retries
        statuses = [r.get("status") for r in results]
        assert "retrying" not in statuses
        assert "completed" in statuses

    @pytest.mark.asyncio
    async def test_input_validation_error_not_retried(self, mock_workflow):
        """InputValidationError should not be retried."""
        executor = WorkflowExecutor()

        async def mock_execute(*args, **kwargs):
            raise InputValidationError("Missing required field", missing_fields=["field1"])
            yield  # Make this a generator

        with patch.object(executor, 'execute_workflow', mock_execute):
            with pytest.raises(InputValidationError):
                async for _ in executor.execute_workflow_with_retry(
                    workflow=mock_workflow,
                    input_state={},
                    max_retries=2
                ):
                    pass


class TestWorkflowScopedEmission:
    """Focused tests for deterministic workflow event emission helpers."""

    @pytest.mark.asyncio
    async def test_emit_scoped_workflow_execution_event_returns_true_on_success(self):
        executor = WorkflowExecutor()
        executor.db = AsyncMock()

        workflow = Mock(id=1, ecosystem_id=1, slug="demo-workflow", name="Demo Workflow")
        execution = Mock(id=99)

        with patch("modules.workflows.executor.emit_scoped_timeline_event", new=AsyncMock()) as mock_emit:
            emitted = await executor._emit_scoped_workflow_execution_event(
                workflow=workflow,
                execution=execution,
                event_type="workflow_execution_failed",
                title="Workflow failed: Demo Workflow",
                summary="Something went wrong",
                trigger_type="manual",
                triggered_by_user_id=None,
                status="failed",
            )

        assert emitted is True
        mock_emit.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_emit_scoped_workflow_execution_event_returns_false_on_error(self):
        executor = WorkflowExecutor()
        executor.db = AsyncMock()

        workflow = Mock(id=1, ecosystem_id=1, slug="demo-workflow", name="Demo Workflow")
        execution = Mock(id=99)

        with patch(
            "modules.workflows.executor.emit_scoped_timeline_event",
            new=AsyncMock(side_effect=RuntimeError("boom")),
        ):
            emitted = await executor._emit_scoped_workflow_execution_event(
                workflow=workflow,
                execution=execution,
                event_type="workflow_execution_failed",
                title="Workflow failed: Demo Workflow",
                summary="Something went wrong",
                trigger_type="manual",
                triggered_by_user_id=None,
                status="failed",
            )

        assert emitted is False
