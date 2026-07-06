"""
Seed Dashboard Snapshot Task

Creates a scheduled task to generate dashboard snapshots every 10 minutes.
Follows the same pattern as seed_analytics_task.py.

The dashboard snapshot task:
1. Runs every 10 minutes (launch-anchored: interval:10m)
2. Generates complete dashboard data for platform + all ecosystems
3. Saves to dashboard_snapshots table
4. Enables fast dashboard loads (5-10ms vs 500-2000ms)

Created: 2025-11-08
"""

import logging
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Task
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def seed_dashboard_snapshot_task(db: Session) -> dict:
    """
    Create a recurring scheduled task to generate dashboard snapshots.
    
    This task runs every 10 minutes and uses function_name="generate_dashboard_snapshot"
    which the UnifiedTaskScheduler will execute directly (not via agent).
    
    Args:
        db: Database session
    
    Returns:
        Dict with task creation status and task_id
    """
    try:
        logger.info("[SEED_DASHBOARD] Starting dashboard snapshot task seeding")

        # Create task using centralized TaskService with deterministic ID
        from modules.services.task_service import TaskService, DedupeStrategy

        # Deterministic task_id for idempotency
        task_id = "dashboard_snapshot_platform"
        cron = "interval:10m"

        service = TaskService(db)
        result = service.create_task(
            task_id=task_id,
            task_type="dashboard_snapshot_generation",
            dedupe_strategy=DedupeStrategy.TASK_ID,
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            created_by="system",
            provider="system",
            action_type="system_function",
            description="Dashboard Snapshot Generation: Pre-compute dashboard data every 10 minutes for fast loading (5-10ms response time)",
            target_agent_id=None,
            schedule=cron,
            cron_expression=cron,
            function_name="generate_dashboard_snapshot",
            task_category="system_operations",
            priority="normal",
            input_data={
                "scope": "all",
                "cleanup_old": True,
                "windows": ["1d", "7d", "30d"],
                "metadata": {
                    "description": "Generate dashboard snapshots every 10 minutes for fast loading",
                    "auto_generated": True,
                    "system_task": True,
                    "created_by": "seed_dashboard_snapshot_task",
                    "seeded_at": datetime.now(timezone.utc).isoformat(),
                    "performance_target_ms": 5000,
                    "expected_speedup": "50-200x faster dashboard loads"
                }
            },
        )

        if result.skipped:
            logger.info(
                f"[SEED_DASHBOARD] Dashboard snapshot task already exists: "
                f"task_id={result.task.task_id if result.task else task_id}"
            )
            return {
                "status": "skipped",
                "reason": "task_already_exists",
                "task_id": result.task.task_id if result.task else task_id
            }

        if not result.created or not result.task:
            raise Exception(f"Failed to create task: {result.skip_reason}")

        snapshot_task = result.task

        logger.info(
            f"[SEED_DASHBOARD] Created dashboard snapshot task: "
            f"task_id={snapshot_task.task_id}, "
            f"schedule='{cron}' (every 10 minutes from launch)"
        )

        return {
            "status": "created",
            "task_id": snapshot_task.task_id,
            "task_type": snapshot_task.task_type,
            "schedule": snapshot_task.schedule,
            "function_name": snapshot_task.function_name
        }
    
    except Exception as e:
        db.rollback()
        error_msg = f"Failed to create dashboard snapshot task: {e}"
        logger.error(f"[SEED_DASHBOARD] {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg
        }


def remove_dashboard_snapshot_task(db: Session) -> dict:
    """
    Remove the dashboard snapshot task.
    
    Args:
        db: Database session
    
    Returns:
        Dict with removal status
    """
    try:
        logger.info("[SEED_DASHBOARD] Removing dashboard snapshot task")
        
        # Find and delete task
        task = db.query(Task).filter(
            Task.task_type == "dashboard_snapshot_generation",
            Task.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ).first()
        
        if not task:
            logger.info("[SEED_DASHBOARD] No dashboard snapshot task found to remove")
            return {
                "status": "not_found",
                "removed": 0
            }
        
        task_id = task.task_id
        db.delete(task)
        db.commit()
        
        logger.info(f"[SEED_DASHBOARD] Removed dashboard snapshot task: {task_id}")
        
        return {
            "status": "removed",
            "removed": 1,
            "task_id": task_id
        }
    
    except Exception as e:
        db.rollback()
        error_msg = f"Failed to remove dashboard snapshot task: {e}"
        logger.error(f"[SEED_DASHBOARD] {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg
        }


if __name__ == "__main__":
    """
    Standalone script to seed or remove the dashboard snapshot task.
    
    Usage:
        python modules/seed_dashboard_snapshot_task.py
        python modules/seed_dashboard_snapshot_task.py --remove
    """
    import sys
    from modules.database import SessionLocal
    
    db = SessionLocal()
    
    try:
        if "--remove" in sys.argv:
            result = remove_dashboard_snapshot_task(db)
            print(f"Remove result: {result}")
        else:
            result = seed_dashboard_snapshot_task(db)
            print(f"Seed result: {result}")
    finally:
        db.close()

