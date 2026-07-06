"""Log-retention housekeeping.

The structured-log tables (``log_entries``, ``log_aggregations``) and the
unified activity/timeline stream (``agent_events``) had NO pruning, so they grew
unbounded — a slow disk-fill time bomb, especially on the prod VM which also
ships no docker log rotation. ``agent_events`` is the highest-volume of the
three (notification / degradation / workflow / tool telemetry; the degradation
subsystem alone writes thousands of rows/day during a provider outage). These
tasks keep all three bounded.

Cross-tenant DELETE on a platform table → ``AdminDatabaseTask`` (the request-path
role is RLS-restricted / append-only on ``log_entries``, so pruning runs as the
admin role). Mirrors ``modules.tasks.memory_tasks.prune_retrieval_metrics``.

Retention is a plain task default (90 days) passed via the beat schedule's
``kwargs`` — a code default, not a bespoke operator env knob. 90 days keeps
enough history for incident forensics without unbounded storage cost.
"""
import logging
from typing import Any, Dict

from sqlalchemy import text as _sql

from modules.celery_app import celery_app
from modules.tasks.base import AdminDatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.log_retention_tasks.prune_log_entries",
    max_retries=1,
    soft_time_limit=180,
    time_limit=240,
)
def prune_log_entries(self, age_days: int = 90) -> Dict[str, Any]:
    """Delete ``log_entries`` / ``log_aggregations`` older than ``age_days``.

    ``log_entries`` is keyed on ``timestamp`` (the event time);
    ``log_aggregations`` on ``updated_at``. (``detailed_log_contexts`` has no
    table in this schema, so there is nothing to prune there.)
    """
    out: Dict[str, Any] = {"age_days": age_days}
    try:
        r1 = self.db.execute(
            _sql(
                "DELETE FROM log_entries "
                "WHERE timestamp < NOW() - (:days || ' days')::interval"
            ),
            {"days": age_days},
        )
        r2 = self.db.execute(
            _sql(
                "DELETE FROM log_aggregations "
                "WHERE updated_at < NOW() - (:days || ' days')::interval"
            ),
            {"days": age_days},
        )
        self.db.commit()
        out["log_entries_deleted"] = r1.rowcount or 0
        out["log_aggregations_deleted"] = r2.rowcount or 0
        logger.info(
            "prune_log_entries: deleted %s log_entries + %s log_aggregations (> %s days)",
            out["log_entries_deleted"],
            out["log_aggregations_deleted"],
            age_days,
        )
        return out
    except Exception as e:  # noqa: BLE001
        logger.error("prune_log_entries failed: %s", e)
        self.db.rollback()
        out["error"] = str(e)
        return out


def _prune_older_than(db, table: str, ts_column: str, age_days: int) -> int:
    """Delete rows from ``table`` whose ``ts_column`` predates ``age_days``.

    ``table`` and ``ts_column`` are internal constants (never user input), so the
    f-string interpolation carries no injection surface; the age bound is a bound
    parameter. Returns the deleted row count.
    """
    result = db.execute(
        _sql(
            f"DELETE FROM {table} "  # noqa: S608 - table/column are internal constants
            f"WHERE {ts_column} < NOW() - (:days || ' days')::interval"
        ),
        {"days": age_days},
    )
    return result.rowcount or 0


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.log_retention_tasks.prune_agent_events",
    max_retries=1,
    soft_time_limit=180,
    time_limit=240,
)
def prune_agent_events(self, age_days: int = 90) -> Dict[str, Any]:
    """Delete ``agent_events`` (the unified activity/timeline stream) older than
    ``age_days``.

    ``agent_events`` had no retention and is the platform's highest-volume
    telemetry table. Pruned by the indexed ``timestamp`` column.
    ``parent_event_id`` / ``root_event_id`` are plain string columns (no FK), so
    old rows delete cleanly without orphan-constraint violations. Mirrors
    ``prune_log_entries``; the 90-day default matches the forensics window.
    """
    out: Dict[str, Any] = {"age_days": age_days}
    try:
        out["agent_events_deleted"] = _prune_older_than(
            self.db, "agent_events", "timestamp", age_days
        )
        self.db.commit()
        logger.info(
            "prune_agent_events: deleted %s agent_events (> %s days)",
            out["agent_events_deleted"],
            age_days,
        )
        return out
    except Exception as e:  # noqa: BLE001
        logger.error("prune_agent_events failed: %s", e)
        self.db.rollback()
        out["error"] = str(e)
        return out
