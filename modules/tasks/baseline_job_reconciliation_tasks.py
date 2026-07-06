"""Periodic reconcile of baseline-job assignments across active ecosystems.

The seeder assigns baseline jobs (a2a / workflow / search / memory / content /
...) at seed time, and the agent-create / ecosystem-create hooks assign them
inline at runtime. This beat task is the convergence safety net: it re-applies
each baseline job package's authoritative seed_assignments to the CURRENT agents,
so agents and ecosystems that predate the hooks -- or that drifted -- pick up the
baseline jobs they should have. It is also what backfills a deployment that added
a new universal baseline job (e.g. baseline-a2a) onto an already-running platform
WITHOUT a reseed, which is the safe path to retiring the hardcoded ambient floor
in production.

Every write is an idempotent "create missing AgentJobAssignment"; a run over an
already-converged platform is a no-op.

Schedule (registered in modules/celery_app.py beat_schedule): hourly, off-cluster
minute, low priority. The work is bounded (one pass over active ecosystems, each
baseline job's reads cached per package) so it is cheap when there is nothing to do.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from modules.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="modules.tasks.baseline_job_reconciliation_tasks.reconcile_baseline_assignments",
    bind=True,
    max_retries=1,
    default_retry_delay=600,
)
def reconcile_baseline_assignments(self) -> Dict[str, Any]:
    """Ensure every agent in every active ecosystem has the baseline jobs its
    packages grant. Idempotent; safe to run any number of times.

    Each ecosystem commits independently so one ecosystem's failure cannot abort
    the rest of the sweep.
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem
    from modules.services.baseline_job_assignment_service import (
        BaselineJobAssignmentService,
    )

    db = SessionLocal()
    summary: Dict[str, Any] = {"ecosystems": 0, "assignments_created": 0, "errors": 0}
    try:
        ecosystems = (
            db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712
        )
        service = BaselineJobAssignmentService(db)
        for eco in ecosystems:
            try:
                res = service.ensure_for_ecosystem(eco.id, commit=True)
                summary["ecosystems"] += 1
                summary["assignments_created"] += int(res.get("assignments_created", 0))
            except Exception as exc:  # noqa: BLE001 -- one ecosystem must not abort the sweep
                summary["errors"] += 1
                logger.warning("[baseline-reconcile] ecosystem %s failed: %s", eco.id, exc)
                try:
                    db.rollback()
                except Exception:
                    pass
        if summary["assignments_created"] or summary["errors"]:
            logger.info(
                "[baseline-reconcile] ecosystems=%s assignments_created=%s errors=%s",
                summary["ecosystems"], summary["assignments_created"], summary["errors"],
            )
        return summary
    finally:
        db.close()
