"""Periodic convergence sweep for the activity-readiness gate.

As content vectorization and agent onboarding complete in the background, the
ecosystems the seed (or ``EcosystemService.create``) left ``provisioning`` become
activity-ready. This beat task flips them out of provisioning so their ambient
autonomous work resumes — no manual intervention, no premature activity.

Vectorization and onboarding do not gate on activity, so a provisioning
ecosystem always has a path to convergence; this sweep is what observes the
convergence and lifts the gate. A genuinely stuck ecosystem simply stays
provisioning (gated, safe, visible on /status) until it converges.

See docs/architecture/ACTIVITY_READINESS_GATE.md.
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from modules.celery_app import celery_app
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


@celery_app.task(name="flip_ready_provisioning_ecosystems")
def flip_ready_provisioning_ecosystems() -> Dict[str, Any]:
    """Flip every provisioning ecosystem that has converged to activity-ready."""
    from modules.services.activity_readiness import (
        STUCK_PROVISIONING_ALERT_HOURS,
        flip_ready_ecosystems,
    )

    db = SessionLocal()
    try:
        summary = flip_ready_ecosystems(db, source="beat-sweep")
        flipped = summary.get("flipped", [])
        still = summary.get("still_provisioning", [])
        if flipped:
            logger.info(
                "[READINESS] Flipped %s ecosystem(s) provisioning->active: %s",
                len(flipped),
                flipped,
            )
        if still:
            logger.info("[READINESS] %s ecosystem(s) still provisioning", len(still))
            # Visibility: log WHY each is still gated (previously only the count
            # was logged, so a tenant stuck on a silent readiness-check error was
            # invisible). Cap output for large fleets.
            for s in still[:25]:
                logger.info(
                    "[READINESS]   eco %s provisioning %.1fh: %s",
                    s.get("ecosystem_id"),
                    s.get("age_hours", 0.0),
                    ", ".join(s.get("reasons", [])) or "(no reasons reported)",
                )
            # Escalate genuinely-stuck tenants. We deliberately do NOT auto-flip
            # (that would activate a not-ready tenant); a WARN is the operator
            # signal that a tenant needs investigation.
            stuck = [s for s in still if s.get("stuck")]
            if stuck:
                logger.warning(
                    "[READINESS] %s ecosystem(s) STUCK provisioning > %sh — operator attention needed: %s",
                    len(stuck),
                    STUCK_PROVISIONING_ALERT_HOURS,
                    [{"ecosystem_id": s.get("ecosystem_id"), "age_hours": s.get("age_hours"), "reasons": s.get("reasons")} for s in stuck],
                )
        return summary
    except Exception as e:
        logger.error("[READINESS] flip sweep failed: %s", e, exc_info=True)
        return {"error": str(e)}
    finally:
        db.close()
