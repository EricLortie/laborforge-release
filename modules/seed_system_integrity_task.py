"""
Seed System Integrity Task

Creates a scheduled task to generate system integrity reports on a cadence.

This is intended to be:
- Read-only and DB-only by default (light mode)
- Persisted for history and auditability
- Consumable by dashboard snapshots and the admin UI
"""

import logging
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from modules.models import Task
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def seed_system_integrity_task(db: Session) -> dict:
    """
    Create a recurring scheduled task to generate integrity reports.

    Uses function_name=\"generate_system_integrity_report\" which the UnifiedTaskScheduler executes.
    """
    try:
        logger.info("[SEED_INTEGRITY] Starting system integrity task seeding")

        # Create task using centralized TaskService with deterministic ID
        from modules.services.task_service import TaskService, DedupeStrategy

        task_id = "system_integrity_platform"
        cron = "interval:60m"

        service = TaskService(db)
        result = service.create_task(
            task_id=task_id,
            task_type="system_integrity_generation",
            dedupe_strategy=DedupeStrategy.TASK_ID,
            ecosystem_id=ADMIN_ECOSYSTEM_ID,
            created_by="system",
            provider="system",
            action_type="system_function",
            description="System Integrity: periodic invariant checks for platform readiness",
            target_agent_id=None,
            schedule=cron,
            cron_expression=cron,
            function_name="generate_system_integrity_report",
            task_category="system_operations",
            priority="normal",
            input_data={
                "scope": "all",
                "mode": "light",
                "cleanup_old": True,
                "metadata": {
                    "description": "Generate system integrity reports hourly",
                    "auto_generated": True,
                    "system_task": True,
                    "created_by": "seed_system_integrity_task",
                    "seeded_at": datetime.now(timezone.utc).isoformat(),
                },
            },
        )

        if result.skipped:
            logger.info("[SEED_INTEGRITY] Integrity task already exists: task_id=%s",
                       result.task.task_id if result.task else task_id)
            return {"status": "skipped", "reason": "task_already_exists",
                   "task_id": result.task.task_id if result.task else task_id}

        if not result.created or not result.task:
            raise Exception(f"Failed to create task: {result.skip_reason}")

        task = result.task

        logger.info(
            "[SEED_INTEGRITY] Created system integrity task: task_id=%s schedule=%s",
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
        logger.error("[SEED_INTEGRITY] Failed to create integrity task: %s", e, exc_info=True)
        return {"status": "error", "error": str(e)}


def remove_system_integrity_task(db: Session) -> dict:
    try:
        logger.info("[SEED_INTEGRITY] Removing system integrity task")
        task = (
            db.query(Task)
            .filter(Task.task_type == "system_integrity_generation", Task.ecosystem_id == ADMIN_ECOSYSTEM_ID)
            .first()
        )
        if not task:
            return {"status": "not_found", "removed": 0}
        task_id = task.task_id
        db.delete(task)
        db.commit()
        logger.info("[SEED_INTEGRITY] Removed system integrity task: %s", task_id)
        return {"status": "removed", "removed": 1, "task_id": task_id}
    except Exception as e:
        db.rollback()
        logger.error("[SEED_INTEGRITY] Failed to remove integrity task: %s", e, exc_info=True)
        return {"status": "error", "error": str(e)}




