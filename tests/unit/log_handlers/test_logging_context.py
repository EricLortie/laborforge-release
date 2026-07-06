"""
Unit tests for logging context and telemetry ID propagation.

Tests the automatic propagation of relational IDs (ecosystem_id, agent_id, etc.)
through LoggingContext and TracedLoggingContext, as well as integration with
Celery task base classes.
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock
import logging


class TestLoggingContext:
    """Tests for the LoggingContext context manager."""

    def test_logging_context_sets_handler_context(self):
        """LoggingContext should set context on DatabaseHandler instances."""
        from modules.log_handlers.database_handler import LoggingContext, DatabaseHandler

        # Create a mock handler
        mock_handler = MagicMock(spec=DatabaseHandler)

        # Patch root logger to return our mock handler
        with patch('logging.getLogger') as mock_get_logger:
            mock_root_logger = MagicMock()
            mock_root_logger.handlers = [mock_handler]
            mock_get_logger.return_value = mock_root_logger

            with LoggingContext(
                ecosystem_id=1,
                agent_id=5,
                user_id=10,
                conversation_id=100,
            ):
                # Verify set_context was called with correct args
                mock_handler.set_context.assert_called_once()
                call_kwargs = mock_handler.set_context.call_args[1]
                assert call_kwargs['ecosystem_id'] == 1
                assert call_kwargs['agent_id'] == 5
                assert call_kwargs['user_id'] == 10
                assert call_kwargs['conversation_id'] == 100

            # Verify clear_context was called on exit
            mock_handler.clear_context.assert_called_once()

    def test_logging_context_exits_cleanly_on_exception(self):
        """LoggingContext should clean up even when exception occurs."""
        from modules.log_handlers.database_handler import LoggingContext, DatabaseHandler

        mock_handler = MagicMock(spec=DatabaseHandler)

        with patch('logging.getLogger') as mock_get_logger:
            mock_root_logger = MagicMock()
            mock_root_logger.handlers = [mock_handler]
            mock_get_logger.return_value = mock_root_logger

            with pytest.raises(ValueError):
                with LoggingContext(ecosystem_id=1):
                    raise ValueError("Test exception")

            # clear_context should still be called
            mock_handler.clear_context.assert_called_once()


class TestTracedLoggingContext:
    """Tests for the TracedLoggingContext combined context manager."""

    def test_traced_logging_context_sets_both_contexts(self):
        """TracedLoggingContext should set both logging and tracing contexts."""
        from modules.log_handlers.database_handler import TracedLoggingContext

        with patch('modules.log_handlers.database_handler.LoggingContext') as MockLoggingCtx:
            with patch('modules.log_handlers.tracing.create_span') as mock_create_span:
                mock_logging_ctx = MagicMock()
                MockLoggingCtx.return_value = mock_logging_ctx

                mock_span = MagicMock()
                mock_create_span.return_value = mock_span

                with TracedLoggingContext(
                    operation_name="test_operation",
                    ecosystem_id=1,
                    agent_id=5,
                ):
                    # Verify LoggingContext was created and entered
                    MockLoggingCtx.assert_called_once()
                    mock_logging_ctx.__enter__.assert_called_once()

                    # Verify span was created and entered
                    mock_create_span.assert_called_once()
                    assert mock_create_span.call_args[1]['operation_name'] == 'test_operation'
                    mock_span.__enter__.assert_called_once()

                # Verify both were exited
                mock_span.__exit__.assert_called_once()
                mock_logging_ctx.__exit__.assert_called_once()

    def test_traced_logging_context_continues_if_tracing_fails(self):
        """TracedLoggingContext should work even if tracing setup fails."""
        from modules.log_handlers.database_handler import TracedLoggingContext

        with patch('modules.log_handlers.database_handler.LoggingContext') as MockLoggingCtx:
            with patch('modules.log_handlers.tracing.create_span') as mock_create_span:
                mock_logging_ctx = MagicMock()
                MockLoggingCtx.return_value = mock_logging_ctx

                # Make tracing fail
                mock_create_span.side_effect = Exception("Tracing unavailable")

                # Should not raise - tracing is optional
                with TracedLoggingContext(
                    operation_name="test_operation",
                    ecosystem_id=1,
                ):
                    pass

                # LoggingContext should still work
                mock_logging_ctx.__enter__.assert_called_once()
                mock_logging_ctx.__exit__.assert_called_once()


class TestCeleryTaskContext:
    """Tests for Celery task base class context propagation."""

    def test_database_task_extracts_context_from_kwargs(self):
        """DatabaseTask should extract context IDs from task kwargs."""
        from modules.tasks.base import _extract_context_from_kwargs

        kwargs = {
            'content_id': 123,
            'ecosystem_id': 1,
            'agent_id': 5,
            'user_id': 10,
            'conversation_id': 100,
            'workflow_id': 50,
            'task_id': 'task-123',
            'unrelated_param': 'foo',
        }

        context = _extract_context_from_kwargs(kwargs)

        assert context['content_id'] == 123
        assert context['ecosystem_id'] == 1
        assert context['agent_id'] == 5
        assert context['user_id'] == 10
        assert context['conversation_id'] == 100
        assert context['workflow_id'] == 50
        assert context['task_id'] == 'task-123'
        assert 'unrelated_param' not in context

    def test_database_task_ignores_none_values(self):
        """DatabaseTask should not include None values in context."""
        from modules.tasks.base import _extract_context_from_kwargs

        kwargs = {
            'ecosystem_id': 1,
            'agent_id': None,
            'user_id': 10,
        }

        context = _extract_context_from_kwargs(kwargs)

        assert context['ecosystem_id'] == 1
        assert context['user_id'] == 10
        assert 'agent_id' not in context

    def test_get_current_task_context_returns_none_outside_task(self):
        """get_current_task_context should return None when not in a task."""
        from modules.tasks.base import get_current_task_context

        # Outside of a task execution, should return None
        assert get_current_task_context() is None


class TestCelerySignalContextExtraction:
    """Tests for Celery signal handler context extraction."""

    def test_extract_context_ids_from_kwargs(self):
        """Signal handlers should extract context IDs from task kwargs."""
        # Import the function directly from celery_app
        from modules.celery_app import _extract_context_ids_from_kwargs

        kwargs = {
            'content_id': 123,
            'ecosystem_id': 1,
            'agent_id': 5,
            'conversation_id': 100,
            'other_param': 'ignored',
        }

        context = _extract_context_ids_from_kwargs(kwargs)

        assert context['content_id'] == 123
        assert context['ecosystem_id'] == 1
        assert context['agent_id'] == 5
        assert context['conversation_id'] == 100
        assert 'other_param' not in context

    def test_extract_context_ids_handles_empty_kwargs(self):
        """Signal handlers should handle empty kwargs gracefully."""
        from modules.celery_app import _extract_context_ids_from_kwargs

        assert _extract_context_ids_from_kwargs({}) == {}
        assert _extract_context_ids_from_kwargs(None) == {}


class TestDatabaseHandlerContextIntegration:
    """Integration tests for DatabaseHandler context."""

    def test_database_handler_stores_context_fields(self):
        """DatabaseHandler should store context fields in log entries."""
        from modules.log_handlers.database_handler import DatabaseHandler

        handler = DatabaseHandler()

        # Set context
        handler.set_context(
            ecosystem_id=1,
            agent_id=5,
            user_id=10,
            conversation_id=100,
            workflow_id='wf-123',
            task_id='task-456',
        )

        # Verify context is stored
        assert handler.ecosystem_id == 1
        assert handler.agent_id == 5
        assert handler.user_id == 10
        assert handler.conversation_id == 100
        assert handler.workflow_id == 'wf-123'
        assert handler.task_id == 'task-456'

        # Clear context
        handler.clear_context()

        # Verify context is cleared
        assert handler.ecosystem_id is None
        assert handler.agent_id is None
        assert handler.user_id is None
        assert handler.conversation_id is None
        assert handler.workflow_id is None
        assert handler.task_id is None

    def test_database_handler_context_only_updates_non_none(self):
        """set_context should only update fields with non-None values."""
        from modules.log_handlers.database_handler import DatabaseHandler

        handler = DatabaseHandler()

        # Set initial context
        handler.set_context(ecosystem_id=1, agent_id=5)

        # Update with partial context (user_id only)
        handler.set_context(user_id=10)

        # Previous values should remain
        assert handler.ecosystem_id == 1
        assert handler.agent_id == 5
        assert handler.user_id == 10


class TestTracingIntegration:
    """Tests for distributed tracing integration."""

    def test_create_span_generates_ids(self):
        """create_span should generate trace_id and span_id."""
        from modules.log_handlers.tracing import create_span, get_current_trace_id, get_current_span_id

        with create_span("test_operation") as span:
            assert span.trace_id is not None
            assert span.span_id is not None
            assert len(span.trace_id) == 32  # 128-bit hex
            assert len(span.span_id) == 16  # 64-bit hex

            # Current context should be set
            assert get_current_trace_id() == span.trace_id
            assert get_current_span_id() == span.span_id

    def test_nested_spans_maintain_parent_relationship(self):
        """Nested spans should maintain parent-child relationship."""
        from modules.log_handlers.tracing import create_span

        with create_span("parent_op") as parent:
            with create_span("child_op") as child:
                assert child.parent_span_id == parent.span_id
                assert child.trace_id == parent.trace_id

    def test_span_records_error_on_exception(self):
        """Span should record error details when exception occurs."""
        from modules.log_handlers.tracing import create_span

        with pytest.raises(ValueError):
            with create_span("failing_op") as span:
                raise ValueError("Test error")

        assert span.success is False
        assert span.error_type == "ValueError"
        assert "Test error" in span.error_message
