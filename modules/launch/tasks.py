"""Celery beat tasks for launch convergence."""

from __future__ import annotations

import logging
from typing import Any, Dict

from modules.celery_app import celery_app
from modules.tasks.base import AdminDatabaseTask

logger = logging.getLogger(__name__)


@celery_app.task(
    base=AdminDatabaseTask,
    bind=True,
    name="advance_launch_convergence",
    max_retries=0,
    soft_time_limit=120,
    time_limit=150,
)
def advance_launch_convergence(self) -> Dict[str, Any]:
    """Promote platform / per-ecosystem convergence phases from live metrics."""
    from modules.launch.convergence_policy import advance_launch_convergence as _advance

    try:
        result = _advance(self.db)
        if result.get("platform") or result.get("ecosystems"):
            logger.info("[LAUNCH_CONVERGENCE] Advance sweep: %s", result)
        return {"success": True, **result}
    except Exception as exc:
        logger.error("[LAUNCH_CONVERGENCE] Advance sweep failed: %s", exc, exc_info=True)
        return {"success": False, "error": str(exc)}
