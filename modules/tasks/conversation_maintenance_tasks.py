"""
Conversation maintenance tasks.

Keeps the denormalized ``Conversation.message_count`` counter honest.

The counter is normally maintained automatically by the SQLAlchemy
``after_insert`` / ``after_delete`` listener registered in
``modules/models/__init__.py:_register_conversation_counter_events``: on every
ORM ``Message`` write it recomputes ``message_count`` (and the ``last_*_at``
timestamps) from a real ``COUNT(*)`` over *real* messages — empty rows and
failure-intercept markers excluded (see ``modules/conversations/visibility.py``).
That listener is the single source of truth. New code must NOT hand-increment
the counter; doing so just fights the listener.

This module is the safety net for what the listener can't cover on its own
plus historical drift:
  - bulk / Core inserts that bypass the ORM unit-of-work — the ``after_insert``
    mapper event does NOT fire for ``bulk_insert_mappings`` / ``bulk_save_objects``
    / ``connection.execute(insert(...))``;
  - rows written before the listener existed;
  - any future regression that hand-writes the counter.

``reconcile_message_counts`` is the idempotent worker. Call it directly as a
one-shot (``limit=None`` → a single correlated UPDATE over every drifted row)
or let the periodic ``sweep_conversation_message_counts`` Celery-beat task call
it (batched, only rows past a grace window).

Reconciliation uses the SAME ``real_message_filter()`` as the listener, so the
two can never disagree: re-running the sweep right after the listener fired is
a no-op. It deliberately reconciles to the *real* count, NOT the raw row count —
matching raw would re-introduce debris and permanently re-drift on the next
write.

NOTE: ``conversations`` and ``messages`` carry no RLS, so this runs under the
ordinary least-privilege app session (``DatabaseTask``) — no admin / BYPASSRLS
session is needed.
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional, Sequence

from sqlalchemy import func, select

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def _real_message_count_subquery():
    """Correlated scalar subquery: count of REAL messages per conversation.

    Identical in shape to the subquery the after_insert/after_delete listener
    runs, so a reconciled value is bit-identical to what the next Message
    write would set. Built fresh on each call so it can be used more than once
    in the same statement (WHERE + SET) without object-reuse surprises.
    """
    from modules.models import Conversation, Message
    from modules.conversations.visibility import real_message_filter

    return (
        select(func.count(Message.id))
        .where(Message.conversation_id == Conversation.id)
        .where(real_message_filter())
        .scalar_subquery()
    )


def reconcile_message_counts(
    db,
    *,
    limit: Optional[int] = None,
    older_than_seconds: int = 0,
    conversation_ids: Optional[Sequence[int]] = None,
) -> Dict[str, Any]:
    """Set ``Conversation.message_count`` to the true real-message count for
    every drifted conversation. Idempotent — a row already in sync is skipped
    (the ``message_count != real_count`` predicate filters it out), so re-runs
    update zero rows.

    Args:
        db: SQLAlchemy session. ``conversations`` / ``messages`` carry no RLS,
            so an ordinary app session sees every tenant's rows.
        limit: cap conversations touched this pass. ``None`` (default)
            reconciles ALL drifted rows in one correlated UPDATE — one-shot
            mode. A positive value selects the N stalest drifted rows first,
            then updates them — batched sweep mode.
        older_than_seconds: only reconcile conversations whose last write is
            older than this. Avoids racing an in-flight turn — the listener
            already keeps active conversations correct. 0 (default) = no grace
            window (the one-shot wants everything). The drift predicate makes
            this purely an optimisation: even if it lets a fresh row through,
            an already-correct row updates to the same value (no-op).
        conversation_ids: restrict to these ids (targeted repair).

    Returns:
        ``{"updated": int, "scanned": int | None, "batched": bool}``
    """
    from modules.models import Conversation

    if conversation_ids is not None and not conversation_ids:
        return {"updated": 0, "scanned": 0, "batched": limit is not None}

    def _drift_filters():
        filters = [Conversation.message_count != _real_message_count_subquery()]
        if older_than_seconds and older_than_seconds > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(seconds=older_than_seconds)
            # updated_at is touched on every turn; coalesce to created_at for
            # ancient rows that predate consistent updated_at stamping.
            filters.append(
                func.coalesce(Conversation.updated_at, Conversation.created_at) < cutoff
            )
        if conversation_ids is not None:
            filters.append(Conversation.id.in_(list(conversation_ids)))
        return filters

    if limit is None:
        # One-shot: a single correlated UPDATE over every drifted row.
        updated = (
            db.query(Conversation)
            .filter(*_drift_filters())
            .update(
                {Conversation.message_count: _real_message_count_subquery()},
                synchronize_session=False,
            )
        )
        db.commit()
        return {"updated": int(updated or 0), "scanned": None, "batched": False}

    # Batched sweep: pick the stalest drifted ids, then update just those.
    ids = [
        row[0]
        for row in (
            db.query(Conversation.id)
            .filter(*_drift_filters())
            .order_by(func.coalesce(Conversation.updated_at, Conversation.created_at).asc())
            .limit(limit)
            .all()
        )
    ]
    if not ids:
        return {"updated": 0, "scanned": 0, "batched": True}

    updated = (
        db.query(Conversation)
        .filter(
            Conversation.id.in_(ids),
            # Re-check drift in the UPDATE so a row the listener fixed between
            # the SELECT and here is left alone — keeps rowcount honest.
            Conversation.message_count != _real_message_count_subquery(),
        )
        .update(
            {Conversation.message_count: _real_message_count_subquery()},
            synchronize_session=False,
        )
    )
    db.commit()
    return {"updated": int(updated or 0), "scanned": len(ids), "batched": True}


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="modules.tasks.conversation_maintenance_tasks.sweep_conversation_message_counts",
    max_retries=0,  # safety-net task; failure → next beat tick retries
    soft_time_limit=120,
    time_limit=180,
)
def sweep_conversation_message_counts(self) -> Dict[str, Any]:
    """Periodic safety-net sweep that re-derives drifted ``message_count``s.

    The after_insert/after_delete listener keeps the counter correct for every
    ORM Message write. This catches what it cannot: bulk / Core inserts,
    legacy pre-listener rows, and any future hand-write regression.

    Pure SQL (one indexed correlated subquery + one UPDATE) — so, unlike the
    embedding sweep, it needs no LLM-backbone health gate.

    Conservative bounds keep it cheap:
      - at most 500 conversations per pass (caps a first-run burst after a
        bulk import),
      - only conversations with no write in the last 5 minutes (don't race a
        live turn — the listener owns those).

    Idempotent: re-running right after the listener fired updates 0 rows.
    Runs every 15 minutes via Celery beat.
    """
    res = reconcile_message_counts(self.db, limit=500, older_than_seconds=300)
    if res.get("updated"):
        logger.info(
            "[CONV_MSGCOUNT_SWEEP] reconciled %d drifted conversation message_count(s) "
            "(scanned %s)",
            res["updated"], res.get("scanned"),
        )
    return res
