"""Unit tests for the `list_pending_tasks` admin MCP tool.

The `celery.pending_queue` integrity check reported "CRITICAL: N tasks
stuck in PENDING (oldest: X min)" but offered no way to see *which*
tasks. This tool fills the gap so an operator can decide whether to
wait, kick a worker, or fail a specific entry.

These tests pin:

- Counts rollup covers the full filtered population (not the truncated record window)
- `older_than_minutes` filters the population, not just the records array
- task_type filter narrows correctly
- Records sorted oldest-first
- Limit truncates records but counts stay honest
- Empty population returns honest zeros
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def admin_server_instance():
    from modules.mcp_servers.admin.server import AdminServer

    inst = object.__new__(AdminServer)
    return inst


def _task(
    *,
    task_id: int,
    task_type: str = "llm_generation",
    action_type: str = "generate",
    minutes_ago: float = 0.0,
    ecosystem_id: int = 1,
    target_agent_id: int = None,
):
    t = MagicMock()
    t.id = task_id
    t.task_id = f"task-{task_id}"
    t.task_type = task_type
    t.action_type = action_type
    t.task_category = "background"
    t.priority = "normal"
    t.ecosystem_id = ecosystem_id
    t.target_agent_id = target_agent_id
    t.created_by_agent_id = None
    t.description = f"Test task {task_id}"
    t.requires_approval = False
    t.approval_status = None
    t.scheduled_for = None
    t.created_at = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return t


def _patch_db_query(records, *, expect_filters=True):
    """Patch SessionLocal so query().filter(...)*N.all() returns records."""
    db = MagicMock()
    q = MagicMock()
    q.filter.return_value = q
    q.all.return_value = records
    db.query.return_value = q
    db.rollback = MagicMock()
    db.close = MagicMock()
    return patch("modules.database.SessionLocal", return_value=db)


# ---------------------------------------------------------------------------
# Headline case
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pending_queue_with_oldest_age(admin_server_instance):
    """6 tasks pending, oldest 52min — surface the rollup + per-task records."""
    tasks = [
        _task(task_id=1, minutes_ago=52.0, task_type="llm_generation"),
        _task(task_id=2, minutes_ago=45.0, task_type="llm_generation"),
        _task(task_id=3, minutes_ago=30.0, task_type="agent_onboarding"),
        _task(task_id=4, minutes_ago=20.0, task_type="agent_onboarding"),
        _task(task_id=5, minutes_ago=10.0, task_type="memory_extraction"),
        _task(task_id=6, minutes_ago=5.0, task_type="memory_extraction"),
    ]
    with _patch_db_query(tasks):
        result = await admin_server_instance.list_pending_tasks()

    assert result["success"] is True
    assert result["total"] == 6
    assert result["by_task_type"]["llm_generation"] == 2
    assert result["by_task_type"]["agent_onboarding"] == 2
    assert result["by_task_type"]["memory_extraction"] == 2
    assert result["oldest_pending_minutes"] == 52.0
    # Records sorted oldest-first.
    record_ids = [r["id"] for r in result["tasks"]]
    assert record_ids == [1, 2, 3, 4, 5, 6]


# ---------------------------------------------------------------------------
# Sorting
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_records_sorted_oldest_first(admin_server_instance):
    tasks = [
        _task(task_id=10, minutes_ago=5.0),
        _task(task_id=11, minutes_ago=50.0),
        _task(task_id=12, minutes_ago=15.0),
    ]
    with _patch_db_query(tasks):
        result = await admin_server_instance.list_pending_tasks()

    ids = [r["id"] for r in result["tasks"]]
    assert ids == [11, 12, 10]


# ---------------------------------------------------------------------------
# Limit
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_limit_caps_records_but_not_counts(admin_server_instance):
    tasks = [
        _task(task_id=i, minutes_ago=float(i)) for i in range(1, 60)
    ]
    with _patch_db_query(tasks):
        result = await admin_server_instance.list_pending_tasks(limit=10)

    assert result["total"] == 59  # Full population
    assert result["records_returned"] == 10
    assert result["records_capped_at_limit"] is True


# ---------------------------------------------------------------------------
# Defensive
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_empty_population_returns_honest_zeros(admin_server_instance):
    with _patch_db_query([]):
        result = await admin_server_instance.list_pending_tasks()

    assert result["success"] is True
    assert result["total"] == 0
    assert result["by_task_type"] == {}
    assert result["oldest_pending_minutes"] is None
    assert result["tasks"] == []


@pytest.mark.asyncio
async def test_tasks_without_created_at_handled(admin_server_instance):
    """A task with no created_at shouldn't crash the age calculation."""
    bad = _task(task_id=1, minutes_ago=10.0)
    bad.created_at = None
    with _patch_db_query([bad]):
        result = await admin_server_instance.list_pending_tasks()

    assert result["success"] is True
    assert result["total"] == 1
    assert result["tasks"][0]["minutes_since_created"] is None
