"""
Seed Degradation Monitor Task

Creates a scheduled task to evaluate degradation thresholds periodically.

This task runs the threshold monitor to:
- Check agent error rates and tool failure rates
- Check ecosystem health metrics
- Check platform infrastructure health
- Trigger degradation actions when thresholds are exceeded
- Trigger recovery actions when metrics improve
"""

import logging
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Task
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def seed_degradation_monitor_task(db: Session) -> dict:
    """
    Create a recurring scheduled task to evaluate degradation thresholds.

    Uses function_name="evaluate_degradation_thresholds" which the UnifiedTaskScheduler executes.
    """
    try:
        logger.info("[SEED_DEGRADATION] Starting degradation monitor task seeding")

        # Create task using centralized TaskService with deterministic ID
        from modules.services.task_service import TaskService, DedupeStrategy

        task_id = "degradation_threshold_monitor"
        cron = "interval:5m"  # Every 5 minutes

        service = TaskService(db)
        result = service.create_task(
            task_id=task_id,
            task_type="degradation_monitoring",
            dedupe_strategy=DedupeStrategy.TASK_ID,
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            created_by="system",
            provider="system",
            action_type="system_function",
            description="Degradation Monitor: evaluate thresholds and trigger degradation/recovery actions",
            target_agent_id=None,
            schedule=cron,
            cron_expression=cron,
            function_name="evaluate_degradation_thresholds",
            task_category="system_operations",
            priority="high",  # Higher priority than normal tasks
            input_data={
                "dry_run": False,  # Take action by default
                "notify_on_change": True,
                "metadata": {
                    "description": "Evaluate degradation thresholds every 5 minutes",
                    "auto_generated": True,
                    "system_task": True,
                    "created_by": "seed_degradation_monitor_task",
                    "seeded_at": datetime.now(timezone.utc).isoformat(),
                },
            },
        )

        if result.skipped:
            logger.info("[SEED_DEGRADATION] Degradation monitor task already exists: task_id=%s",
                       result.task.task_id if result.task else task_id)
            return {"status": "skipped", "reason": "task_already_exists",
                   "task_id": result.task.task_id if result.task else task_id}

        if not result.created or not result.task:
            raise Exception(f"Failed to create task: {result.skip_reason}")

        task = result.task

        logger.info(
            "[SEED_DEGRADATION] Created degradation monitor task: task_id=%s schedule=%s",
            task.task_id,
            task.schedule,
        )
        return {
            "status": "created",
            "task_id": task.task_id,
            "task_type": task.task_type,
            "schedule": task.schedule,
            "function_name": task.function_name,
        }
    except Exception as e:
        db.rollback()
        logger.error("[SEED_DEGRADATION] Failed to create degradation monitor task: %s", e, exc_info=True)
        return {"status": "error", "error": str(e)}


def remove_degradation_monitor_task(db: Session) -> dict:
    try:
        logger.info("[SEED_DEGRADATION] Removing degradation monitor task")
        task = (
            db.query(Task)
            .filter(Task.task_type == "degradation_monitoring", Task.ecosystem_id == ADMIN_ECOSYSTEM_ID)
            .first()
        )
        if not task:
            return {"status": "not_found", "removed": 0}
        task_id = task.task_id
        db.delete(task)
        db.commit()
        logger.info("[SEED_DEGRADATION] Removed degradation monitor task: %s", task_id)
        return {"status": "removed", "removed": 1, "task_id": task_id}
    except Exception as e:
        db.rollback()
        logger.error("[SEED_DEGRADATION] Failed to remove degradation monitor task: %s", e, exc_info=True)
        return {"status": "error", "error": str(e)}
