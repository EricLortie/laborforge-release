"""
Memory health monitoring — hit-rate degradation hook.

A Celery Beat task that samples the recent `retrieval_metrics` window, computes
the overall memory hit rate, and transitions a platform-scoped
`DegradationState` row when the rate crosses warning / critical / recovery
thresholds. Emits one `DegradationEvent` per state transition (not per poll)
so downstream observability isn't spammed during long steady-state periods.

Thresholds (configurable via platform config, defaults set below):
  - recovery at >= 0.50  — back to healthy
  - warning  at <  0.40  — degraded (soft, no activity blocks)
  - critical at <  0.25  — degraded with escalated severity (still soft;
                            memory misses are not a reason to take the
                            platform offline)

Window: last 60 minutes, minimum 20 samples. When sample size is below the
floor, we skip the evaluation — not enough data to distinguish "broken" from
"quiet". The min_sample_size guards against flapping on low-traffic platforms.

Runs every 10 minutes via modules/celery_app.py beat_schedule. Keeps a single
DegradationState row per (scope='platform', threshold_key='platform.memory_hit_rate').
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from celery import Task
from sqlalchemy import text as _sql

from modules.celery_app import celery_app
from modules.tasks.base import AdminDatabaseTask

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Thresholds — kept close to the task so this file is self-contained.
# -----------------------------------------------------------------------------

HIT_RATE_WARNING = 0.40     # below this → degraded
HIT_RATE_CRITICAL = 0.25    # below this → degraded + escalate severity
HIT_RATE_RECOVERY = 0.50    # above this → healthy

WINDOW_MINUTES = 60
MIN_SAMPLE_SIZE = 20

THRESHOLD_KEY = "platform.memory_hit_rate"


@celery_app.task(
    base=AdminDatabaseTask,  # reads retrieval_metrics cross-tenant + writes platform-scope DegradationState
    bind=True,
    name="modules.tasks.memory_health_tasks.monitor_memory_hit_rate",
    max_retries=1,
    soft_time_limit=60,
    time_limit=90,
)
def monitor_memory_hit_rate(self: Task) -> Dict[str, Any]:
    """
    Evaluate platform-wide memory retrieval hit rate and transition the
    platform DegradationState accordingly. Runs every 10 minutes via beat.

    Returns a summary dict for logging / periodic-task-health snapshots:
      {
        "evaluated": bool,
        "sample_size": int,
        "hit_rate": float | None,
        "previous_status": str,
        "new_status": str,
        "event_created": bool,
        "reason": str,
      }
    """
    # Import models lazily — this task is autodiscovered by Celery at worker
    # import time, before the full app module graph is guaranteed stable.
    from modules.models import DegradationEvent, DegradationState

    db = self.db
    now = datetime.now(timezone.utc)

    # 1. Sample the recent retrieval_metrics window.
    row = db.execute(
        _sql(
            """
            SELECT
                COUNT(*) AS n,
                SUM(CASE WHEN is_hit THEN 1 ELSE 0 END) AS hits
            FROM retrieval_metrics
            WHERE created_at > NOW() - (:minutes || ' minutes')::interval
            """
        ),
        {"minutes": WINDOW_MINUTES},
    ).fetchone()

    sample_size = int(row.n or 0)
    if sample_size < MIN_SAMPLE_SIZE:
        # Not enough traffic to tell signal from noise. Skip the evaluation
        # rather than flip state on a handful of samples.
        return {
            "evaluated": False,
            "sample_size": sample_size,
            "hit_rate": None,
            "previous_status": None,
            "new_status": None,
            "event_created": False,
            "reason": f"sample_size {sample_size} below floor {MIN_SAMPLE_SIZE}",
        }

    hits = int(row.hits or 0)
    hit_rate = hits / sample_size

    # 2. Find (or create) the platform-scope DegradationState for memory.
    deg_state = (
        db.query(DegradationState)
        .filter(
            DegradationState.scope == "platform",
            DegradationState.entity_id.is_(None),
            DegradationState.threshold_key == THRESHOLD_KEY,
        )
        .first()
    )

    if deg_state is None:
        deg_state = DegradationState(
            scope="platform",
            entity_id=None,
            status="healthy",
            threshold_key=THRESHOLD_KEY,
            reason="initialized",
            triggered_by="memory_health_monitor",
            recovery_mode="auto",
            threshold_value=HIT_RATE_WARNING,
            actual_value=hit_rate,
        )
        db.add(deg_state)
        db.flush()  # populate id for the potential event below

    previous_status = deg_state.status

    # 3. Decide new status.
    new_status, severity, reason = _decide_status(
        hit_rate=hit_rate,
        previous_status=previous_status,
    )

    # 4. Update the state row unconditionally — `actual_value` + timestamps
    # reflect every evaluation, even when status doesn't change. This makes
    # dashboards useful between state transitions.
    deg_state.actual_value = hit_rate
    deg_state.threshold_value = (
        HIT_RATE_CRITICAL if severity == "critical" else HIT_RATE_WARNING
    )
    deg_state.updated_at = now
    # Persist the decided status. Without this the row keeps its previous status
    # forever — recovered_at gets stamped below but status stays 'degraded', so
    # every status-based consumer reads a phantom live degradation. recovered_at
    # is the source of truth, and status must agree with it.
    deg_state.status = new_status
    if new_status == "degraded" and previous_status == "healthy":
        deg_state.degraded_at = now
        deg_state.reason = reason
    if new_status == "healthy" and previous_status != "healthy":
        deg_state.recovered_at = now
        deg_state.reason = f"recovered: hit_rate={hit_rate:.2%}"
        deg_state.recovery_attempts = (deg_state.recovery_attempts or 0) + 1
        deg_state.last_recovery_attempt_at = now

    # 5. Emit an event only on status transition. Steady-state polls are
    # silent — that's the "once per open state" dedup contract.
    event_created = False
    if new_status != previous_status:
        event = DegradationEvent(
            scope="platform",
            entity_id=None,
            previous_status=previous_status,
            new_status=new_status,
            event_type="degradation" if new_status == "degraded" else "recovery",
            reason=reason,
            triggered_by="memory_health_monitor",
            actor_type="system",
            metrics_snapshot={
                "hit_rate": round(hit_rate, 4),
                "sample_size": sample_size,
                "hits": hits,
                "window_minutes": WINDOW_MINUTES,
                "severity": severity,
                "thresholds": {
                    "warning": HIT_RATE_WARNING,
                    "critical": HIT_RATE_CRITICAL,
                    "recovery": HIT_RATE_RECOVERY,
                },
            },
        )
        db.add(event)
        event_created = True

    db.commit()

    logger.info(
        "[MEMORY_HEALTH] hit_rate=%.2f%% sample=%d prev=%s new=%s%s",
        hit_rate * 100,
        sample_size,
        previous_status,
        new_status,
        " [event_created]" if event_created else "",
        extra={
            "category": "memory_health",
            "hit_rate": hit_rate,
            "sample_size": sample_size,
            "previous_status": previous_status,
            "new_status": new_status,
        },
    )

    return {
        "evaluated": True,
        "sample_size": sample_size,
        "hit_rate": round(hit_rate, 4),
        "previous_status": previous_status,
        "new_status": new_status,
        "event_created": event_created,
        "reason": reason,
    }


def _decide_status(
    *,
    hit_rate: float,
    previous_status: Optional[str],
) -> tuple[str, str, str]:
    """
    Return (new_status, severity, reason) given current hit_rate + previous state.

    Hysteresis: we use HIT_RATE_RECOVERY > HIT_RATE_WARNING to avoid flipping
    back to healthy on a single good sample after a warning-level dip. Once
    degraded, the hit rate must climb above RECOVERY (0.50) to flip back.
    """
    if hit_rate < HIT_RATE_CRITICAL:
        return (
            "degraded",
            "critical",
            f"memory hit rate critically low: {hit_rate:.2%} "
            f"(threshold {HIT_RATE_CRITICAL:.0%}). Retrieval pipeline may be "
            "producing near-useless results — investigate embedding model, "
            "reranker, and/or index health.",
        )

    if hit_rate < HIT_RATE_WARNING:
        return (
            "degraded",
            "warning",
            f"memory hit rate degraded: {hit_rate:.2%} "
            f"(threshold {HIT_RATE_WARNING:.0%}). Monitoring; no activity "
            "blocks applied.",
        )

    # Above warning threshold. If we were degraded, require RECOVERY threshold
    # to flip back — avoids flap-flap-flap on borderline rates.
    if previous_status == "degraded" and hit_rate < HIT_RATE_RECOVERY:
        return (
            "degraded",
            "warning",
            f"memory hit rate improving but below recovery threshold: "
            f"{hit_rate:.2%} < {HIT_RATE_RECOVERY:.0%}. Waiting for "
            "sustained recovery before clearing state.",
        )

    return (
        "healthy",
        "none",
        f"memory hit rate healthy: {hit_rate:.2%}",
    )
