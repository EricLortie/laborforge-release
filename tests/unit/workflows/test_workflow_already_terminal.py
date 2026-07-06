"""Unit tests for WorkflowAlreadyTerminalError and its terminal-status surface.

The 2026-05-12 investigation surfaced 14 ``Error executing queue item …:
Workflow execution N cannot be adopted from status 'completed'`` log entries
in 1 h. The shape was a benign race — the execution row reached `completed`
via another code path (inline run, watcher callback, prior queue pass)
between the in-memory queue enqueue and the queue processor dequeue.
Historical behavior bucketed this as a generic ExecutionError, polluted
the error log, and marked the queue item complete-FAIL. The fix splits
the terminal-status case into its own sentinel exception that callers
can drain cleanly.

These tests pin:

1. ``WorkflowAlreadyTerminalError`` is exported and is a subclass of
   ``ExecutionError`` (so existing broad catches still work).
2. The terminal-status set includes ``completed`` and ``cancelled`` but
   NOT ``failed`` (failed executions are retryable via adoption).
3. The exception captures ``execution_id`` and ``status`` as attributes
   so the queue processor can log structured info without re-parsing
   the message string.
"""

from __future__ import annotations

import pytest

from modules.workflows.executor import (
    ExecutionError,
    WorkflowAlreadyTerminalError,
    _TERMINAL_STATUSES,
)


def test_terminal_error_is_execution_error_subclass():
    """Existing ``except ExecutionError`` blocks should still catch it."""
    assert issubclass(WorkflowAlreadyTerminalError, ExecutionError)


def test_terminal_error_carries_structured_attrs():
    e = WorkflowAlreadyTerminalError(execution_id=42, status="completed")
    assert e.execution_id == 42
    assert e.status == "completed"
    # Default message should be informative without requiring str-parse.
    assert "42" in str(e)
    assert "completed" in str(e)


def test_terminal_statuses_set():
    """``completed`` and ``cancelled`` are terminal. ``failed`` is NOT."""
    assert "completed" in _TERMINAL_STATUSES
    assert "cancelled" in _TERMINAL_STATUSES
    # `failed` is retryable via adoption — must not be lumped in.
    assert "failed" not in _TERMINAL_STATUSES
    # `running` is NOT a terminal status. A *lost adoption claim* to a
    # running sibling is drained as a benign WorkflowAlreadyTerminalError at
    # the adoption site (atomic claim ⇒ no double-run possible), but `running`
    # itself must never be a member of the terminal set.
    assert "running" not in _TERMINAL_STATUSES
    # Frozenset so it can't be mutated at runtime.
    assert isinstance(_TERMINAL_STATUSES, frozenset)


def test_can_catch_as_execution_error():
    """Defensive: any caller using ``except ExecutionError`` still catches."""
    try:
        raise WorkflowAlreadyTerminalError(execution_id=1, status="completed")
    except ExecutionError as caught:
        assert isinstance(caught, WorkflowAlreadyTerminalError)
        assert caught.status == "completed"
    else:
        pytest.fail("WorkflowAlreadyTerminalError did not bubble as ExecutionError")


def test_can_catch_specifically_for_drain():
    """Queue processor uses ``except WorkflowAlreadyTerminalError`` ABOVE
    the broader ``except Exception`` so terminal races take the drain path,
    not the error path. Sanity-check that the specific catch is reachable.
    """
    raised = None
    try:
        raise WorkflowAlreadyTerminalError(execution_id=7, status="cancelled")
    except WorkflowAlreadyTerminalError as caught:
        raised = caught
    assert raised is not None
    assert raised.execution_id == 7
    assert raised.status == "cancelled"


def test_queue_processor_imports_terminal_error():
    """Queue processor must import the sentinel, else the `except` is a NameError.

    Catches a future refactor that drops the import from the executor.
    """
    from modules.workflows import queue_processor as qp

    assert hasattr(qp, "WorkflowAlreadyTerminalError")
    assert qp.WorkflowAlreadyTerminalError is WorkflowAlreadyTerminalError
