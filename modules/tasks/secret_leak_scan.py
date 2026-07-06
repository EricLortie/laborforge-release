"""Periodic scan of recent rows for credential-shaped material.

Runs every N minutes via Celery beat. Reads recent rows in scan-target
tables, calls ``SecretDetector.scan_text``, opens ``SecretLeakAlert``
rows for new detections. The scanner never resolves alerts — it only
opens them. Resolution happens via ``SecretScrubberService`` (driven
by the auditor agent or an operator).

Design constraints:

- **Idempotent per (table, row, span, shape).** The unique index on
  ``SecretLeakAlert`` ensures the same span+shape on the same row is
  one alert, regardless of how many times the scanner sees it. Each
  insert tries; conflict → swallow.
- **Lookback window over cursor.** Phase 1 scans ``created_at`` rows
  in the last N hours each beat tick. No separate scanner-cursor
  table — the idempotency guarantee covers re-scans of overlapping
  windows.
- **Per-ecosystem scoping.** Alerts are created in the ecosystem
  that owns the source row (the conversation's ecosystem, for
  ``messages``). Cross-ecosystem leakage isn't a thing — we don't
  ever create an alert outside the source's tenant.
- **Failure isolated per row.** A bad detector run on one row logs
  + continues. One malformed row never blocks the whole scan.
- **Synchronous DB writes.** This is a Celery task; the row inserts
  are simple. No async needed; that would only complicate the
  conflict-on-unique-index path.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from modules.services.secret_detector import (
    DETECTOR_VERSION,
    DetectedSecret,
    scan_text,
)

logger = logging.getLogger(__name__)


# How far back each scan tick looks. Generous overlap with the beat
# interval is fine — the unique index dedups. Generous enough that a
# few minutes of scanner downtime doesn't cause missed detections.
DEFAULT_LOOKBACK_HOURS = 2

# Maximum number of alerts to open per scan tick. Belt-and-suspenders:
# if a regex bug suddenly fires on every row, we cap the blast radius
# rather than filling the alert table.
DEFAULT_MAX_ALERTS_PER_TICK = 500


# ---------------------------------------------------------------------------
# Result struct
# ---------------------------------------------------------------------------

@dataclass
class ScanRunResult:
    """One scan tick's outcome — what Celery beat sees in worker logs."""

    rows_scanned: int = 0
    detections_seen: int = 0
    alerts_opened: int = 0
    alerts_skipped_duplicate: int = 0
    errors: int = 0
    # Per-shape counts, for "is the gmail_app_password detector
    # over-firing this hour?" diagnostic queries.
    by_shape: Dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rows_scanned": self.rows_scanned,
            "detections_seen": self.detections_seen,
            "alerts_opened": self.alerts_opened,
            "alerts_skipped_duplicate": self.alerts_skipped_duplicate,
            "errors": self.errors,
            "by_shape": dict(self.by_shape),
        }


# ---------------------------------------------------------------------------
# Worker function — Celery task wrapper below
# ---------------------------------------------------------------------------

def run_secret_leak_scan(
    db: Session,
    *,
    lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
    max_alerts: int = DEFAULT_MAX_ALERTS_PER_TICK,
    clock: Optional[Any] = None,
) -> ScanRunResult:
    """One scan tick. Pure worker function; the Celery task wraps it.

    Args:
        db: SQLAlchemy session — caller manages open/close.
        lookback_hours: Look at rows ``created_at`` within this many
            hours. Default ``DEFAULT_LOOKBACK_HOURS``.
        max_alerts: Cap on alerts opened this tick. Default
            ``DEFAULT_MAX_ALERTS_PER_TICK``.
        clock: Test injection point — callable returning a UTC
            datetime. Production passes None and uses
            ``datetime.now(timezone.utc)``.

    Returns ``ScanRunResult`` so test cases and the Celery wrapper
    both can assert on the same outcome shape.
    """
    from modules.models import Message, Conversation, SecretLeakAlert

    now_fn = clock or (lambda: datetime.now(timezone.utc))
    since = now_fn() - timedelta(hours=lookback_hours)

    result = ScanRunResult()

    # ── messages ──────────────────────────────────────────────────
    # Join to conversations to pick up the ecosystem_id. Filter by
    # recent created_at; order by id so we can cap deterministically.
    try:
        rows = (
            db.query(Message, Conversation.ecosystem_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .filter(Message.created_at >= since)
            .filter(Message.content.isnot(None))
            .order_by(Message.id.asc())
            .all()
        )
    except Exception as e:
        logger.exception("secret_leak_scan: failed to load recent messages: %s", e)
        result.errors += 1
        return result

    for message, ecosystem_id in rows:
        if result.alerts_opened >= max_alerts:
            logger.warning(
                "secret_leak_scan: hit max_alerts=%d cap; stopping early "
                "(rows_scanned=%d, detections_seen=%d). Consider raising "
                "the cap or investigating a detector misfire.",
                max_alerts, result.rows_scanned, result.detections_seen,
            )
            break

        result.rows_scanned += 1
        try:
            detections = scan_text(message.content)
        except Exception as e:  # noqa: BLE001
            logger.exception(
                "secret_leak_scan: detector raised on message id=%s: %s",
                message.id, e,
            )
            result.errors += 1
            continue

        for d in detections:
            result.detections_seen += 1
            opened = _try_open_alert(
                db,
                ecosystem_id=int(ecosystem_id) if ecosystem_id is not None else None,
                source_table="messages",
                source_id=int(message.id),
                source_column="content",
                detection=d,
            )
            if opened == "opened":
                result.alerts_opened += 1
                result.by_shape[d.shape] = result.by_shape.get(d.shape, 0) + 1
            elif opened == "duplicate":
                result.alerts_skipped_duplicate += 1
            else:  # "error"
                result.errors += 1

    # Commit at the end — failed inserts inside the loop are rolled
    # back individually via savepoints below; the outer commit
    # finalizes everything that succeeded.
    try:
        db.commit()
    except Exception as e:
        logger.exception("secret_leak_scan: final commit failed: %s", e)
        db.rollback()
        result.errors += 1

    logger.info(
        "secret_leak_scan: rows=%d detections=%d opened=%d dup=%d errors=%d by_shape=%s",
        result.rows_scanned, result.detections_seen,
        result.alerts_opened, result.alerts_skipped_duplicate,
        result.errors, result.by_shape,
    )
    return result


def _try_open_alert(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    source_table: str,
    source_id: int,
    source_column: str,
    detection: DetectedSecret,
) -> str:
    """Insert one alert row; classify the outcome.

    Returns one of:
      - ``"opened"`` — new alert row committed.
      - ``"duplicate"`` — unique index conflict on
        (source_table, source_id, span, shape). Already alerted.
      - ``"error"`` — anything else.

    The savepoint pattern keeps a duplicate insert from poisoning the
    outer transaction. Without it, the unique-violation aborts the
    entire scan tick.
    """
    from modules.models import SecretLeakAlert

    if ecosystem_id is None:
        # System / cross-ecosystem rows: skip — we don't have a
        # tenant to attach the alert to. Phase 2 may grant these to
        # the platform admin ecosystem; for now they're a logged
        # no-op.
        logger.debug(
            "secret_leak_scan: skipping detection on %s.%d (no ecosystem_id)",
            source_table, source_id,
        )
        return "duplicate"  # treat as already-handled for counter accounting

    savepoint = db.begin_nested()
    try:
        alert = SecretLeakAlert(
            ecosystem_id=ecosystem_id,
            source_table=source_table,
            source_id=source_id,
            source_column=source_column,
            source_path="",
            span_start=detection.start,
            span_end=detection.end,
            suspected_shape=detection.shape,
            confidence=detection.confidence,
            preview=detection.preview,
            detector_note=detection.note,
            detector_version=DETECTOR_VERSION,
            status="open",
        )
        db.add(alert)
        db.flush()
        savepoint.commit()

        # Fire the notification surface. Wrapped because notification
        # failure shouldn't roll back the alert — operators can still
        # find the alert via the MCP tool / DB query even if the
        # notification dispatch had a bad day.
        try:
            from modules.services.secret_leak_notification_service import (
                SecretLeakNotificationService,
            )
            SecretLeakNotificationService(
                db, ecosystem_id=ecosystem_id,
            ).fire_alert_notifications(alert)
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "secret_leak_scan: failed to fire notification for alert "
                "%s.%d span %d:%d: %s",
                source_table, source_id, detection.start, detection.end, e,
            )

        return "opened"
    except IntegrityError:
        # Unique index on (source_table, source_id, span, shape):
        # alert already exists for this exact detection. Rollback
        # the savepoint, swallow.
        savepoint.rollback()
        return "duplicate"
    except Exception as e:  # noqa: BLE001
        savepoint.rollback()
        logger.exception(
            "secret_leak_scan: failed to insert alert for %s.%d span %d:%d "
            "shape=%s: %s",
            source_table, source_id, detection.start, detection.end,
            detection.shape, e,
        )
        return "error"


# ---------------------------------------------------------------------------
# Celery task wrapper
# ---------------------------------------------------------------------------
#
# Imported by ``modules.celery_app`` for the beat schedule; the actual
# scheduling lives in the beat_schedule dict.

def _celery_task():
    """Lazy import so test files can ``from modules.tasks.secret_leak_scan
    import run_secret_leak_scan`` without dragging the Celery app in.

    Returns the registered task function.
    """
    from modules.celery_app import celery_app
    from modules.database import SessionLocal
    from modules.tasks.base import DatabaseTask

    @celery_app.task(
        base=DatabaseTask,
        bind=True,
        name="modules.tasks.secret_leak_scan.scan_for_secret_leaks",
        max_retries=0,
        acks_late=True,
    )
    def scan_for_secret_leaks(self) -> Dict[str, Any]:
        """Celery beat entry point. Opens a session, runs the worker,
        closes the session, returns the structured result for worker
        logs / Flower / etc."""
        db = SessionLocal()
        try:
            result = run_secret_leak_scan(db)
            return result.to_dict()
        finally:
            db.close()

    return scan_for_secret_leaks


# Register on import (Celery's autodiscover picks this up).
scan_for_secret_leaks = _celery_task()
