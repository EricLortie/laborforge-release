"""
Stack Diagnostics Scheduled Task

Periodic task that collects stack diagnostics every N minutes.
Runs via Celery Beat (see modules/celery_app.py:beat_schedule).

This task is seeded as a system task and runs automatically.
"""

import logging
from datetime import datetime, timezone
from typing import Dict, Any

from modules.diagnostics.stack_diagnostics import (
    run_diagnostic,
    get_latest_diagnostic,
    get_diagnostic_summary,
    DEFAULT_WINDOW_MINUTES,
)

logger = logging.getLogger(__name__)

# Task configuration
TASK_ID = "stack-diagnostics-collector"
TASK_DESCRIPTION = "Stack diagnostics collection"
DEFAULT_CRON = "*/15 * * * *"  # Every 15 minutes


def execute_stack_diagnostics(window_minutes: int = DEFAULT_WINDOW_MINUTES) -> Dict[str, Any]:
    """
    Execute the stack diagnostics collection.

    This is the entry point called by Celery Beat.

    Args:
        window_minutes: Observation window in minutes

    Returns:
        Result dictionary with status and summary
    """
    logger.info(f"Running stack diagnostics (window={window_minutes}m)")

    try:
        result = run_diagnostic(window_minutes)

        if result.get("status") == "success":
            summary = result.get("summary", {})
            logger.info(
                f"Stack diagnostics completed: "
                f"status={summary.get('status', 'unknown')}, "
                f"activity={summary.get('activity_level', 'unknown')}, "
                f"issues={result.get('issues_count', 0)}"
            )
        else:
            logger.error(f"Stack diagnostics failed: {result.get('error')}")

        return result

    except Exception as e:
        logger.exception(f"Stack diagnostics task error: {e}")
        return {
            "status": "error",
            "error": str(e),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }


def get_task_status() -> Dict[str, Any]:
    """
    Get current status of the stack diagnostics task.

    Useful for health checks and monitoring.
    """
    latest = get_latest_diagnostic()
    summary = get_diagnostic_summary()

    return {
        "task_id": TASK_ID,
        "latest_diagnostic": {
            "timestamp": latest.get("timestamp") if latest else None,
            "status": latest.get("summary", {}).get("status") if latest else None,
        } if latest else None,
        "rolling_summary": {
            "overall_health": summary.get("overall_health") if summary else None,
            "snapshots": summary.get("window_snapshots") if summary else 0,
        } if summary else None
    }


# Celery task (registered in celery_app.py:beat_schedule as 'stack-diagnostics-every-15-minutes')
try:
    from modules.celery_app import celery_app

    @celery_app.task(
        name="stack_diagnostics.collect",
        bind=True,
        max_retries=1,
        soft_time_limit=120,
        time_limit=180
    )
    def celery_stack_diagnostics(self, window_minutes: int = DEFAULT_WINDOW_MINUTES):
        """Celery task wrapper for stack diagnostics."""
        return execute_stack_diagnostics(window_minutes)

except ImportError:
    celery_stack_diagnostics = None
    logger.debug("Celery not available, stack diagnostics will use direct execution")


# Direct async execution (for non-Celery environments)
async def async_stack_diagnostics(window_minutes: int = DEFAULT_WINDOW_MINUTES) -> Dict[str, Any]:
    """Async wrapper for stack diagnostics."""
    return execute_stack_diagnostics(window_minutes)


def seed_stack_diagnostics_task(db) -> Dict[str, Any]:
    """
    Seed the stack diagnostics task into the database.

    Called during system bootstrap to ensure the task exists.
    """
    from modules.models import Task
    from modules.scheduler import TaskStatus, TaskType, TaskCategory
    import uuid

    # Check if task already exists
    existing = db.query(Task).filter(
        Task.function_name == "stack_diagnostics.collect"
    ).first()

    if existing:
        # Update schedule if needed
        if existing.schedule != DEFAULT_CRON:
            existing.schedule = DEFAULT_CRON
            db.commit()
            logger.info("Stack diagnostics task schedule updated")
        return {"status": "exists", "task_id": existing.task_id}

    # Create new task
    task = Task(
        task_id=str(uuid.uuid4()),
        ecosystem_id=1,  # Admin ecosystem
        created_by="system",
        provider="internal",
        action_type="diagnostic",
        description=TASK_DESCRIPTION,
        function_name="stack_diagnostics.collect",
        function_params={"window_minutes": DEFAULT_WINDOW_MINUTES},
        schedule=DEFAULT_CRON,
        status=TaskStatus.SCHEDULED.value,
        task_type=TaskType.SYSTEM.value,
        task_category=TaskCategory.MAINTENANCE.value,
        priority="normal"
    )

    db.add(task)
    db.commit()

    logger.info(f"Stack diagnostics task created: {task.task_id}")
    return {"status": "created", "task_id": task.task_id}
