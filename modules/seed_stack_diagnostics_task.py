"""
Seed Stack Diagnostics Task

Creates a scheduled task that runs every 15 minutes to collect
stack diagnostic data for remote debugging and monitoring.

This task:
1. Collects counts, activity, and health indicators
2. Saves snapshots to logs/stack_diagnostics/
3. Maintains rolling summary for trend analysis
4. Available via MCP tools for Admin Agent

The output files can be checked remotely to assess stack quality.
"""

import logging
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Task
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

# Task configuration
TASK_ID = "stack_diagnostics_collector"
CRON_SCHEDULE = "*/15 * * * *"  # Every 15 minutes
WINDOW_MINUTES = 15


def seed_stack_diagnostics_task(db: Session) -> dict:
    """
    Create the stack diagnostics collection task.

    This task runs every 15 minutes and collects diagnostic data
    including counts, activity, health indicators, and issues.

    Args:
        db: Database session

    Returns:
        Dict with task creation status and task_id
    """
    try:
        logger.info("[SEED_STACK_DIAGNOSTICS] Starting stack diagnostics task seeding")

        # Check if task already exists
        existing = db.query(Task).filter(
            Task.function_name == "stack_diagnostics.collect"
        ).first()

        if existing:
            # Update schedule if changed
            if existing.schedule != CRON_SCHEDULE:
                existing.schedule = CRON_SCHEDULE
                db.commit()
                logger.info(
                    f"[SEED_STACK_DIAGNOSTICS] Updated existing task schedule: "
                    f"task_id={existing.task_id}, schedule={CRON_SCHEDULE}"
                )
                return {
                    "status": "updated",
                    "task_id": existing.task_id,
                    "schedule": CRON_SCHEDULE
                }

            logger.info(
                f"[SEED_STACK_DIAGNOSTICS] Task already exists: task_id={existing.task_id}"
            )
            return {
                "status": "exists",
                "task_id": existing.task_id
            }

        # Create new task using TaskService
        from modules.services.task_service import TaskService, DedupeStrategy

        service = TaskService(db)
        result = service.create_task(
            task_id=TASK_ID,
            task_type="stack_diagnostics",
            dedupe_strategy=DedupeStrategy.TASK_ID,
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            created_by="system",
            provider="internal",
            action_type="diagnostic",
            description="Stack diagnostics collection: periodic health snapshots for debugging",
            schedule=CRON_SCHEDULE,
            cron_expression=CRON_SCHEDULE,
            function_name="stack_diagnostics.collect",
            task_category="maintenance",
            priority="normal",
            input_data={
                "window_minutes": WINDOW_MINUTES,
                "metadata": {
                    "description": "Periodic stack health diagnostics",
                    "auto_generated": True,
                    "system_task": True,
                    "output_directory": "logs/stack_diagnostics/",
                    "seeded_at": datetime.now(timezone.utc).isoformat()
                }
            },
        )

        if result.skipped:
            logger.info(
                f"[SEED_STACK_DIAGNOSTICS] Task creation skipped: "
                f"task_id={result.task.task_id if result.task else TASK_ID}"
            )
            return {
                "status": "skipped",
                "reason": result.skip_reason,
                "task_id": result.task.task_id if result.task else TASK_ID
            }

        if not result.created or not result.task:
            raise Exception(f"Failed to create task: {result.skip_reason}")

        task = result.task

        logger.info(
            f"[SEED_STACK_DIAGNOSTICS] Created stack diagnostics task: "
            f"task_id={task.task_id}, schedule='{CRON_SCHEDULE}'"
        )

        return {
            "status": "created",
            "task_id": task.task_id,
            "task_type": task.task_type,
            "schedule": task.schedule
        }

    except Exception as e:
        db.rollback()
        error_msg = f"Failed to create stack diagnostics task: {e}"
        logger.error(f"[SEED_STACK_DIAGNOSTICS] {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg
        }


def remove_stack_diagnostics_task(db: Session) -> dict:
    """
    Remove the stack diagnostics task.

    Args:
        db: Database session

    Returns:
        Dict with removal status
    """
    try:
        logger.info("[SEED_STACK_DIAGNOSTICS] Removing stack diagnostics task")

        task = db.query(Task).filter(
            Task.function_name == "stack_diagnostics.collect"
        ).first()

        if not task:
            logger.info("[SEED_STACK_DIAGNOSTICS] No task found to remove")
            return {
                "status": "not_found",
                "removed": 0
            }

        task_id = task.task_id
        db.delete(task)
        db.commit()

        logger.info(f"[SEED_STACK_DIAGNOSTICS] Removed task: {task_id}")

        return {
            "status": "removed",
            "removed": 1,
            "task_id": task_id
        }

    except Exception as e:
        db.rollback()
        error_msg = f"Failed to remove stack diagnostics task: {e}"
        logger.error(f"[SEED_STACK_DIAGNOSTICS] {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg
        }


def run_initial_diagnostic() -> dict:
    """
    Run an initial diagnostic collection immediately after seeding.

    This ensures diagnostic data is available right away instead of
    waiting for the first scheduled run.

    Returns:
        Result of diagnostic collection
    """
    try:
        from modules.diagnostics.stack_diagnostics import run_diagnostic

        logger.info("[SEED_STACK_DIAGNOSTICS] Running initial diagnostic collection")
        result = run_diagnostic(window_minutes=WINDOW_MINUTES)

        if result.get("status") == "success":
            logger.info(
                f"[SEED_STACK_DIAGNOSTICS] Initial diagnostic collected: "
                f"file={result.get('file')}"
            )
        else:
            logger.warning(
                f"[SEED_STACK_DIAGNOSTICS] Initial diagnostic failed: "
                f"{result.get('error')}"
            )

        return result

    except Exception as e:
        error_msg = f"Initial diagnostic collection failed: {e}"
        logger.error(f"[SEED_STACK_DIAGNOSTICS] {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg
        }


if __name__ == "__main__":
    """
    Standalone script to seed or remove the stack diagnostics task.

    Usage:
        python modules/seed_stack_diagnostics_task.py
        python modules/seed_stack_diagnostics_task.py --remove
        python modules/seed_stack_diagnostics_task.py --run
    """
    import sys
    from modules.database import SessionLocal

    db = SessionLocal()

    try:
        if "--remove" in sys.argv:
            result = remove_stack_diagnostics_task(db)
            print(f"Remove result: {result}")
        elif "--run" in sys.argv:
            # First ensure task exists
            seed_result = seed_stack_diagnostics_task(db)
            print(f"Seed result: {seed_result}")
            # Then run initial diagnostic
            run_result = run_initial_diagnostic()
            print(f"Run result: {run_result}")
        else:
            result = seed_stack_diagnostics_task(db)
            print(f"Seed result: {result}")
    finally:
        db.close()
