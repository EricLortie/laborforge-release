"""DegradationState lifecycle janitor (Phase 2.2).

Catches the partial/crashed recovery scenario where a row's
``status`` was transitioned to ``healthy`` externally (e.g. via the
threshold monitor's recovery path) but ``recovered_at`` was never set
— typically because a worker crashed mid-transition or a separate
code path bypassed the canonical service.

Without cleanup, ``get_degradation_summary`` could include these rows
in its "currently active" list (it filters on
``status != HEALTHY AND recovered_at IS NULL`` — a status=healthy row
already passes, but the filter is fragile: any future caller that
filters on ``recovered_at IS NULL`` alone would re-include them).
Setting ``recovered_at`` defensively after N min of healthy status
keeps the table clean and makes downstream queries unambiguous.

Cadence: every 15 min. Cheap query, idempotent, bounded.

See: docs/architecture/RESOURCE_GOVERNANCE_PLAN.md Phase 2.2.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

logger = logging.getLogger(__name__)


# How long a row must have been healthy before we backfill
# recovered_at. Conservative — gives the canonical recovery path a
# full window to set it correctly before our janitor steps in.
HEALTHY_GRACE_MINUTES = 10


def cleanup_stale_degradation_states_sync(db) -> Dict[str, Any]:
    """Find DegradationState rows with status='healthy' but
    recovered_at=NULL that were last updated >GRACE minutes ago, and
    set their recovered_at to now().

    Returns a summary dict suitable for the worker log + Flower view.
    """
    from modules.models import DegradationState

    cutoff = datetime.now(timezone.utc) - timedelta(minutes=HEALTHY_GRACE_MINUTES)
    now = datetime.now(timezone.utc)

    # Direction 1: status='healthy' but recovered_at=NULL -> backfill recovered_at.
    stale_rows = (
        db.query(DegradationState)
        .filter(DegradationState.status == "healthy")
        .filter(DegradationState.recovered_at.is_(None))
        .filter(DegradationState.updated_at < cutoff)
        .all()
    )

    # Direction 2 (inverse invariant): recovered_at SET but status != 'healthy'.
    # recovered_at means "when status returned to healthy" (see the model
    # column comment), so the row IS recovered — yet some recovery paths stamp
    # recovered_at without flipping status, leaving a row that reads 'degraded'
    # to every status-based consumer (public status banners, diagnostics) long
    # after the platform recovered. Normalize status so the recovered_at/status
    # invariant holds everywhere, not just at the call sites that remember to
    # filter recovered_at.
    mislabeled_rows = (
        db.query(DegradationState)
        .filter(DegradationState.recovered_at.isnot(None))
        .filter(DegradationState.status != "healthy")
        .all()
    )

    if not stale_rows and not mislabeled_rows:
        return {"scanned": 0, "marked_recovered": 0, "status_normalized": 0, "details": []}

    details = []
    for row in stale_rows:
        details.append({
            "degradation_state_id": row.id,
            "scope": row.scope,
            "entity_id": row.entity_id,
            "threshold_key": row.threshold_key,
            "degraded_at": row.degraded_at.isoformat() if row.degraded_at else None,
            "stale_since": row.updated_at.isoformat() if row.updated_at else None,
        })
        row.recovered_at = now

    for row in mislabeled_rows:
        row.status = "healthy"

    db.commit()
    if stale_rows:
        logger.warning(
            "degradation_lifecycle: backfilled recovered_at on %d stale "
            "healthy state(s) — canonical recovery path likely raced or "
            "crashed mid-transition",
            len(stale_rows),
        )
    if mislabeled_rows:
        logger.warning(
            "degradation_lifecycle: normalized status->healthy on %d recovered "
            "state(s) that kept status!=healthy (recovered_at was set)",
            len(mislabeled_rows),
        )
    return {
        "scanned": len(stale_rows),
        "marked_recovered": len(stale_rows),
        "status_normalized": len(mislabeled_rows),
        "details": details,
    }


# ---------------------------------------------------------------------------
# Celery task wrapper
# ---------------------------------------------------------------------------


try:
    from modules.celery_app import celery_app
except Exception:
    celery_app = None  # type: ignore[assignment]


if celery_app is not None:

    @celery_app.task(
        name="modules.tasks.degradation_lifecycle_tasks.cleanup_stale_degradation_states",
        bind=True,
        max_retries=0,
    )
    def cleanup_stale_degradation_states(self) -> Dict[str, Any]:  # noqa: D401
        """15-min janitor: backfill recovered_at on stale healthy rows."""
        from modules.database import SessionLocal

        db = SessionLocal()
        try:
            return cleanup_stale_degradation_states_sync(db)
        except Exception as e:
            logger.exception(
                "cleanup_stale_degradation_states outer error: %s", e
            )
            return {"error": str(e), "marked_recovered": 0}
        finally:
            db.close()
