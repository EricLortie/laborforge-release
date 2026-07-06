"""Celery task: refresh the platform capability-maturity spine from runtime telemetry.

Recomputes platform-wide ``CapabilityMaturityRecord`` tiers from static + runtime evidence (the
Capability Expression System's telemetry pass). Pure DB aggregation over ``MCPToolCallLog`` — it
does NOT call the LLM, so it is deliberately *not* backbone-health-gated; it's low-frequency
(hourly) and idempotent. See ``docs/plans/CAPABILITY_EXPRESSION_SYSTEM.md``.
"""
import logging
from typing import Any, Dict

from modules.celery_app import celery_app
from modules.tasks.base import AdminDatabaseTask, acquire_task_lock, release_task_lock

logger = logging.getLogger(__name__)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="modules.tasks.capability_maturity_tasks.refresh_capability_maturity",
    max_retries=1,
    soft_time_limit=240,
    time_limit=300,
)
def refresh_capability_maturity(self) -> Dict[str, Any]:
    """Recompute platform capability maturity from static + runtime evidence (idempotent)."""
    lock_acquired, lock_key = acquire_task_lock("capability_maturity_refresh", ttl=3600)
    if not lock_acquired:
        logger.info("[CAP_MATURITY] refresh already running, skipping (lock held)")
        return {"skipped": True, "reason": "lock_held"}

    try:
        from modules.capability_expression.telemetry import refresh_maturity_from_telemetry

        summary = refresh_maturity_from_telemetry(self.db)
        logger.info("[CAP_MATURITY] refreshed capability maturity: %s", summary)
        return summary
    except Exception as exc:
        logger.exception("[CAP_MATURITY] capability maturity refresh failed: %s", exc)
        raise
    finally:
        release_task_lock(lock_key)
