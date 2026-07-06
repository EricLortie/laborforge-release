"""Unit tests for the atomic adoption claim in ``_adopt_or_create_execution``.

Background
----------
The workflow queue processor runs in EVERY uvicorn worker process (prod:
``--workers 4``) and in the workflow MCP server, all pointed at one shared
``workflow_executions`` table. The old adoption path read the row's status,
checked it, then mutated it — so two processes could both read a row as
``pending`` and both transition it to ``running`` (double-run / ~70
WorkflowAlreadyTerminalError races/hour on idle prod).

Adoption is now a single conditional UPDATE
(``pending|failed|paused -> running``). Exactly one process can match the
row; the rest get rowcount 0 and lose the claim. Losing is always benign —
the atomic UPDATE guarantees no second run started — so a lost claim drains
as ``WorkflowAlreadyTerminalError`` regardless of whether the winner is still
``running`` or already ``completed``/``cancelled``. Only genuine anomalies
(missing row, wrong workflow) stay hard ``ExecutionError``.

These tests drive ``_adopt_or_create_execution`` directly with a fake async
session, so they validate the claim/disambiguation branching without a real
database (the multi-process race itself can't be reproduced in single-worker
dev).
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from modules.models import WorkflowExecution
from modules.workflows.executor import (
    ExecutionError,
    WorkflowAlreadyTerminalError,
    WorkflowExecutor,
)

EXISTING_ID = 123
WORKFLOW_ID = 10


class _FakeWorkflow:
    def __init__(self, workflow_id: int = WORKFLOW_ID):
        self.id = workflow_id
        self.ecosystem_id = 1
        self.name = "test-workflow"


def _update_result(rowcount: int) -> MagicMock:
    """Stand in for the CursorResult of the conditional UPDATE claim."""
    result = MagicMock()
    result.rowcount = rowcount
    return result


def _select_result(row) -> MagicMock:
    """Stand in for the Result of the diagnostic SELECT (workflow_id, status)."""
    result = MagicMock()
    result.one_or_none.return_value = row
    return result


def _make_db(execute_side_effect, get_return=None) -> MagicMock:
    db = MagicMock()
    db.execute = AsyncMock(side_effect=execute_side_effect)
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.get = AsyncMock(return_value=get_return)
    return db


async def _adopt(db) -> WorkflowExecution:
    executor = WorkflowExecutor(db=db)
    return await executor._adopt_or_create_execution(
        workflow=_FakeWorkflow(),
        effective_ecosystem_id=1,
        execution_start=datetime.now(timezone.utc),
        trigger_type="scheduled",
        triggered_by_user_id=None,
        input_state={"ecosystem_id": 1},
        parent_execution_id=None,
        spawn_index=None,
        is_subworkflow=False,
        existing_execution_id=EXISTING_ID,
    )


@pytest.mark.asyncio
async def test_winner_returns_reloaded_execution():
    """rowcount==1 ⇒ we won the claim; return the reloaded managed row."""
    sentinel = object()
    db = _make_db(execute_side_effect=[_update_result(1)], get_return=sentinel)

    result = await _adopt(db)

    assert result is sentinel
    db.get.assert_awaited_once_with(WorkflowExecution, EXISTING_ID)
    db.refresh.assert_awaited_once_with(sentinel)
    # Only the UPDATE ran — no diagnostic SELECT on the win path.
    assert db.execute.await_count == 1


@pytest.mark.asyncio
async def test_lost_claim_to_running_is_benign():
    """rowcount==0 + status 'running' ⇒ benign drain, NOT a hard error.

    This is the case the old read-then-write path raised a hard
    ExecutionError for. The atomic claim means we never started a second
    run, so it must drain as WorkflowAlreadyTerminalError instead.
    """
    db = _make_db(
        execute_side_effect=[_update_result(0), _select_result((WORKFLOW_ID, "running"))]
    )

    with pytest.raises(WorkflowAlreadyTerminalError) as exc_info:
        await _adopt(db)

    assert exc_info.value.status == "running"
    assert exc_info.value.execution_id == EXISTING_ID
    db.get.assert_not_awaited()


@pytest.mark.asyncio
async def test_lost_claim_to_completed_is_benign():
    db = _make_db(
        execute_side_effect=[_update_result(0), _select_result((WORKFLOW_ID, "completed"))]
    )

    with pytest.raises(WorkflowAlreadyTerminalError) as exc_info:
        await _adopt(db)

    assert exc_info.value.status == "completed"


@pytest.mark.asyncio
async def test_missing_row_is_hard_error():
    db = _make_db(execute_side_effect=[_update_result(0), _select_result(None)])

    with pytest.raises(ExecutionError) as exc_info:
        await _adopt(db)

    # A missing row is a real anomaly, not a benign lost-claim.
    assert not isinstance(exc_info.value, WorkflowAlreadyTerminalError)
    assert "not found" in str(exc_info.value)


@pytest.mark.asyncio
async def test_wrong_workflow_is_hard_error():
    db = _make_db(
        execute_side_effect=[_update_result(0), _select_result((WORKFLOW_ID + 1, "running"))]
    )

    with pytest.raises(ExecutionError) as exc_info:
        await _adopt(db)

    assert not isinstance(exc_info.value, WorkflowAlreadyTerminalError)
    assert "does not belong" in str(exc_info.value)


@pytest.mark.asyncio
async def test_flap_back_to_adoptable_retries_then_wins():
    """If the row flaps back into an adoptable status between the UPDATE and
    the diagnostic read, retry the claim once; a subsequent win returns."""
    sentinel = object()
    db = _make_db(
        execute_side_effect=[
            _update_result(0),                          # attempt 1: lost
            _select_result((WORKFLOW_ID, "pending")),   # ...but adoptable again
            _update_result(1),                          # attempt 2: won
        ],
        get_return=sentinel,
    )

    result = await _adopt(db)

    assert result is sentinel
    assert db.execute.await_count == 3


@pytest.mark.asyncio
async def test_flap_exhausts_retries_drains_benignly():
    """Two adoptable-but-unclaimable passes ⇒ stop retrying and drain benignly
    rather than spamming ERROR; the periodic sweep re-picks it up later."""
    db = _make_db(
        execute_side_effect=[
            _update_result(0),
            _select_result((WORKFLOW_ID, "pending")),
            _update_result(0),
            _select_result((WORKFLOW_ID, "pending")),
        ]
    )

    with pytest.raises(WorkflowAlreadyTerminalError) as exc_info:
        await _adopt(db)

    assert exc_info.value.status == "pending"
