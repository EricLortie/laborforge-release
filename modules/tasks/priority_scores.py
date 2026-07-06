"""Task priority scoring for scheduler ordering."""

from __future__ import annotations

from typing import Mapping, Optional

# Label scores align with workflow MCP + backfill script.
PRIORITY_SCORE_BY_LABEL: Mapping[str, float] = {
    "critical": 100.0,
    "high": 75.0,
    "normal": 50.0,
    "low": 25.0,
}

# Launch-blocking one-time tasks must not lose to cron fan-out when
# SCHEDULED_TASK_DUE_SCAN_LIMIT trims the due set.
LAUNCH_CRITICAL_TASK_TYPES: frozenset[str] = frozenset(
    {
        "initial_behavioral_interview",
        "ontology_initialization",
        "system_readiness_check",
        # Per-ecosystem job fan-out dispatcher — must not lose to cron backfill
        # during launch when SCHEDULED_TASK_DUE_SCAN_LIMIT trims the due set.
        "job_schedule_runner",
    }
)

# Floor applied even when priority label is missing or normal.
TASK_TYPE_PRIORITY_FLOOR: Mapping[str, float] = {
    "initial_behavioral_interview": 90.0,
    "ontology_initialization": 85.0,
    "system_readiness_check": 80.0,
    "job_schedule_runner": 78.0,
}


def priority_score_for_task(
    priority: Optional[str],
    task_type: Optional[str] = None,
) -> float:
    """Resolve scheduler priority_score from label + optional task-type floor."""
    label = (priority or "normal").strip().lower()
    base = PRIORITY_SCORE_BY_LABEL.get(label, 50.0)
    task_key = (task_type or "").strip().lower()
    floor = TASK_TYPE_PRIORITY_FLOOR.get(task_key, 0.0)
    return max(base, floor)
