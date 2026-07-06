"""
Celery wrappers around the ecosystem-bootstrap orchestrator.

Provides the periodic self-heal task that ensures every active ecosystem
has every per-purpose bootstrap task scheduled. Each underlying seeder
is idempotent (deterministic task_id + DedupeStrategy.TASK_ID), so this
beat task converges on the right state from any starting point — including
ecosystems created at runtime via the MCP admin tool, fork, or onboarding
API endpoint that for some reason missed their inline activation hook.

Schedule (registered in modules/celery_app.py beat_schedule):
  daily, 12:13 UTC — off-cluster minute, low priority. The work is bounded
  (one orchestrator pass over active ecosystems, every seeder idempotent)
  so it's cheap when there's nothing to do.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from modules.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="modules.tasks.ecosystem_bootstrap_tasks.self_heal_active_ecosystems",
    bind=True,
    max_retries=1,
    default_retry_delay=600,
)
def self_heal_active_ecosystems(self) -> Dict[str, Any]:
    """Run every per-purpose ecosystem-bootstrap seeder against active
    ecosystems. Safe to run any number of times.

    This is the safety net for the activation lifecycle: if an ecosystem
    was created in a state where its inline activation hook didn't fire
    (e.g., a degraded MCP transaction, a hot-edited DB row, a manual
    is_active flip), the next beat tick recreates the bootstrap tasks.
    Existing tasks are deduped by task_id, so re-runs are no-ops.
    """
    from modules.conversations.bootstrap_orchestrator import (
        bootstrap_active_ecosystems,
    )
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        result = bootstrap_active_ecosystems(db)
        logger.info(
            "[bootstrap-self-heal] orchestrator returned: ran=%s errored=%s",
            result.get("_orchestrator", {}).get("ran", []),
            result.get("_orchestrator", {}).get("errored", []),
        )
        return result
    except Exception as exc:
        logger.error("[bootstrap-self-heal] failed: %s", exc, exc_info=True)
        try:
            db.rollback()
        except Exception:
            pass
        raise
    finally:
        db.close()
