"""agent_events activity-stream retention.

`agent_events` is the platform's highest-volume telemetry table and had NO
pruning -> unbounded growth. `prune_agent_events` (a daily beat task) bounds it
on the same 90-day forensics window as `prune_log_entries`. Hermetic: the SQL is
exercised against a mock DB; the beat wiring is asserted from config.
"""
from __future__ import annotations

from unittest.mock import MagicMock

from modules.celery_app import celery_app
from modules.tasks.log_retention_tasks import _prune_older_than, prune_agent_events


def test_prune_older_than_builds_age_scoped_delete():
    db = MagicMock()
    db.execute.return_value = MagicMock(rowcount=7)

    n = _prune_older_than(db, "agent_events", "timestamp", 30)

    assert n == 7
    args = db.execute.call_args[0]
    sql = str(args[0])
    assert "DELETE FROM agent_events" in sql
    assert "timestamp <" in sql
    assert args[1] == {"days": 30}  # age bound is a bound parameter, not interpolated


def test_prune_older_than_handles_none_rowcount():
    db = MagicMock()
    db.execute.return_value = MagicMock(rowcount=None)
    assert _prune_older_than(db, "agent_events", "timestamp", 90) == 0


def test_prune_agent_events_task_registered():
    assert prune_agent_events.name == "modules.tasks.log_retention_tasks.prune_agent_events"


def test_agent_events_retention_scheduled_on_beat():
    entry = celery_app.conf.beat_schedule.get("agent-events-prune-daily")
    assert entry is not None
    assert entry["task"] == "modules.tasks.log_retention_tasks.prune_agent_events"
    assert entry["kwargs"] == {"age_days": 90}
