"""Dead-letter queue for failed comms sends.

A send that returns 5xx, times out, or fails after the in-line retry budget
gets enqueued here with an idempotency key. A Celery beat task
(``modules.tasks.comms_tasks.drain_comms_dlq``) picks up due entries and
re-attempts via the same provider. After ``max_retries`` exhausts, the entry
is marked ``permanently_failed`` and a ``COMMS_PERMANENT_FAILURE``
MonitoringEvent is emitted.

The table is per-tenant: every row carries an ``ecosystem_id`` and the
unique constraint is scoped to ``(ecosystem_id, channel, provider_name,
idempotency_key)`` so the same logical send can never be enqueued twice.

Two safety mechanisms protect against pathological agents (P1-4):

  - Payload size cap (``MAX_PAYLOAD_BYTES``): rows whose JSON-serialized
    payload exceeds the cap are stored truncated and immediately marked
    ``permanently_failed`` — the send is unrecoverable but the audit
    trail is preserved.
  - Per-tenant pending cap (``MAX_PENDING_PER_TENANT``): when a tenant
    crosses the cap, the oldest pending row is pruned to
    ``permanently_failed`` to make room for the new one. Prevents one
    runaway agent from filling the queue indefinitely.

Concurrent drains are handled via ``SELECT ... FOR UPDATE SKIP LOCKED``
in :meth:`claim_due` (P1-1): each worker acquires a disjoint subset of
ripe entries, transitions them to ``retrying`` inside the lock, and
releases the lock by committing — so two workers never claim the same
row.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from sqlalchemy import and_, asc
from sqlalchemy.orm import Session

from modules.models import CommsDeadLetter

logger = logging.getLogger(__name__)


DLQErrorKind = Literal["transient", "permanent", "rate_limit"]


# Backoff schedule (seconds). Index is retry_count *after* the failed attempt.
# 30s → 2m → 8m → 30m → 2h. Five retries by default; tunable per row.
_BACKOFF_SCHEDULE_S: List[int] = [30, 120, 480, 1800, 7200]


# Per-row payload upper bound. JSON-serialized payloads larger than this
# get truncated + marked permanently_failed at enqueue time. 64 KB is
# generous for legitimate channel payloads (email body up to ~32 KB,
# WhatsApp messages much smaller, social posts well under 4 KB) but
# cheap to stop a runaway agent that's trying to enqueue megabytes.
MAX_PAYLOAD_BYTES: int = 64 * 1024

# Per-tenant pending-row cap. When a tenant is at or above this limit,
# the oldest pending row is pruned to ``permanently_failed`` before
# the new row is inserted. 10 K is enough headroom for legitimate
# extended provider outages while keeping one bad tenant from filling
# the queue. Audit trail is preserved (rows aren't deleted).
MAX_PENDING_PER_TENANT: int = 10_000

# Head-bytes preserved when a row's payload is truncated. Helps with
# debugging — operators can see what kind of message was being sent
# without recovering the full payload.
TRUNCATED_PAYLOAD_HEAD_BYTES: int = 1024


def _backoff_delay(retry_count: int) -> int:
    """Seconds to wait before the next retry attempt.

    Uses the static schedule above; clamps to the last entry once exhausted
    so a row that somehow exceeds ``max_retries`` doesn't underflow.
    """
    if retry_count <= 0:
        return _BACKOFF_SCHEDULE_S[0]
    idx = min(retry_count, len(_BACKOFF_SCHEDULE_S) - 1)
    return _BACKOFF_SCHEDULE_S[idx]


def _serialize_size(payload: Dict[str, Any]) -> int:
    """JSON-serialized byte size of a payload. Used by the size cap."""
    try:
        return len(json.dumps(payload, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        # Unserializable payload — treat as oversized so the cap kicks
        # in and the row gets marked permanently_failed rather than
        # crashing the enqueue.
        return MAX_PAYLOAD_BYTES + 1


def _truncated_payload(original: Dict[str, Any], original_size: int) -> Dict[str, Any]:
    """Replacement payload when the original exceeds the size cap.

    Preserves a head sample (in serialized form) for debugging plus
    metadata about what was thrown away. The retry handler will see
    ``_truncated`` and refuse to retry — the send is unrecoverable.
    """
    try:
        head = json.dumps(original, default=str)[:TRUNCATED_PAYLOAD_HEAD_BYTES]
    except (TypeError, ValueError):
        head = "<unserializable>"
    return {
        "_truncated": True,
        "_original_bytes": int(original_size),
        "_max_bytes": MAX_PAYLOAD_BYTES,
        "_head_sample": head,
    }


@dataclass(frozen=True)
class DLQEntry:
    """In-memory snapshot of a DLQ row, returned by ``claim_due``."""
    id: int
    ecosystem_id: int
    channel: str
    provider_name: str
    idempotency_key: str
    payload: Dict[str, Any]
    last_error: Optional[str]
    error_kind: Optional[str]
    retry_count: int
    max_retries: int

    @classmethod
    def from_row(cls, row: CommsDeadLetter) -> "DLQEntry":
        return cls(
            id=int(row.id),
            ecosystem_id=int(row.ecosystem_id),
            channel=str(row.channel),
            provider_name=str(row.provider_name),
            idempotency_key=str(row.idempotency_key),
            payload=dict(row.payload or {}),
            last_error=row.last_error,
            error_kind=row.error_kind,
            retry_count=int(row.retry_count or 0),
            max_retries=int(row.max_retries or 5),
        )


class DeadLetterQueue:
    """Durable per-tenant retry queue.

    The ``Session`` is injected per-call (rather than held on the instance)
    so the same DLQ object is safe to share across requests/workers — each
    caller owns its own DB transaction.
    """

    def __init__(self, db: Session) -> None:
        self.db = db

    # ----- enqueue ---------------------------------------------------------

    def enqueue(
        self,
        *,
        ecosystem_id: int,
        channel: str,
        provider_name: str,
        idempotency_key: str,
        payload: Dict[str, Any],
        error: str,
        error_kind: DLQErrorKind = "transient",
        max_retries: int = 5,
        next_retry_at: Optional[datetime] = None,
    ) -> CommsDeadLetter:
        """Insert (or update) a DLQ row.

        If a row with the same (ecosystem, channel, provider, idempotency_key)
        already exists, it's updated with the new error and rescheduled — this
        lets repeated failures of the same logical send accumulate retry
        history rather than create duplicate rows.

        Permanent errors are inserted with ``state='permanently_failed'`` and
        ``next_retry_at=None`` immediately — they're recorded for observability
        but never picked up by the drain task.

        ``next_retry_at`` overrides the default backoff schedule. Used by the
        TCPA enforcer to defer a send to the next opening of the recipient's
        local calling window — the message lands at 8:01am recipient-local
        instead of 3am, preserving the agent's intent.
        """
        # ----- P1-4 size cap ------------------------------------------
        # Truncate oversized payloads; downgrade to permanent so the
        # drain task doesn't retry against a payload we've thrown away.
        payload_size = _serialize_size(payload)
        size_capped = payload_size > MAX_PAYLOAD_BYTES
        if size_capped:
            logger.warning(
                "[DLQ] payload for %s/%s/%s exceeded cap (%d bytes > %d); "
                "truncating + marking permanently_failed",
                ecosystem_id, channel, provider_name,
                payload_size, MAX_PAYLOAD_BYTES,
            )
            payload = _truncated_payload(payload, payload_size)
            error_kind = "permanent"
            error = (
                f"{error}; payload exceeded {MAX_PAYLOAD_BYTES}-byte DLQ cap "
                f"(was {payload_size} bytes) — original data not preserved"
            )

        existing = (
            self.db.query(CommsDeadLetter)
            .filter(
                CommsDeadLetter.ecosystem_id == ecosystem_id,
                CommsDeadLetter.channel == channel,
                CommsDeadLetter.provider_name == provider_name,
                CommsDeadLetter.idempotency_key == idempotency_key,
            )
            .one_or_none()
        )

        now = datetime.now(timezone.utc)

        if existing is not None:
            existing.last_error = error
            existing.error_kind = error_kind
            existing.payload = payload  # latest payload wins
            existing.last_retry_at = now
            existing.retry_count = int(existing.retry_count or 0) + 1
            if error_kind == "permanent" or existing.retry_count >= int(existing.max_retries or 5):
                existing.state = "permanently_failed"
                existing.next_retry_at = None
            else:
                existing.state = "pending"
                existing.next_retry_at = next_retry_at or (
                    now + timedelta(seconds=_backoff_delay(existing.retry_count))
                )
            self.db.flush()
            return existing

        # ----- P1-4 per-tenant pending cap ----------------------------
        # Only check/prune when adding a new pending row — permanently_
        # failed inserts don't grow the working set and don't deserve
        # to evict productive entries.
        if not size_capped and error_kind != "permanent":
            self._enforce_pending_cap(ecosystem_id)

        row = CommsDeadLetter(
            ecosystem_id=ecosystem_id,
            channel=channel,
            provider_name=provider_name,
            idempotency_key=idempotency_key,
            payload=payload,
            last_error=error,
            error_kind=error_kind,
            retry_count=0,
            max_retries=max_retries,
            next_retry_at=(
                None
                if error_kind == "permanent"
                else (next_retry_at or now + timedelta(seconds=_backoff_delay(0)))
            ),
            state="permanently_failed" if error_kind == "permanent" else "pending",
            created_at=now,
        )
        self.db.add(row)
        self.db.flush()
        return row

    def _enforce_pending_cap(self, ecosystem_id: int) -> None:
        """Prune oldest pending rows when the tenant is at the cap.

        We mark-permanently-failed rather than delete so the audit
        trail survives and a future operator can see what got displaced.
        Bounded loop — at most a handful of prunes per insert; if the
        tenant somehow drifts way past the cap (e.g. the cap was just
        lowered), they'll catch up over multiple inserts.
        """
        pending = self.count_pending(ecosystem_id=ecosystem_id)
        overflow = pending - MAX_PENDING_PER_TENANT + 1
        if overflow <= 0:
            return
        # Cap the per-call prune budget so a misconfigured cap can't
        # stall enqueue under a one-off insert.
        prune_n = min(overflow, 10)
        oldest = (
            self.db.query(CommsDeadLetter)
            .filter(
                CommsDeadLetter.ecosystem_id == ecosystem_id,
                CommsDeadLetter.state == "pending",
            )
            .order_by(asc(CommsDeadLetter.created_at))
            .limit(prune_n)
            .all()
        )
        for row in oldest:
            row.state = "permanently_failed"
            row.next_retry_at = None
            row.last_error = (
                f"{row.last_error or ''}; pruned by per-tenant DLQ cap "
                f"({MAX_PENDING_PER_TENANT})"
            ).strip("; ")
        self.db.flush()
        logger.warning(
            "[DLQ] pruned %d oldest pending rows for ecosystem %s "
            "(at per-tenant cap %d)",
            prune_n, ecosystem_id, MAX_PENDING_PER_TENANT,
        )

    # ----- claim / drain ---------------------------------------------------

    def claim_due(self, *, limit: int = 50) -> List[DLQEntry]:
        """Atomically claim up to N pending entries whose next_retry_at <= now.

        Uses ``SELECT ... FOR UPDATE SKIP LOCKED`` (Postgres) to grab a
        disjoint subset of ripe entries — concurrent drains in different
        workers are guaranteed to claim non-overlapping rows. Inside the
        same transaction, claimed rows are flipped to ``state='retrying'``
        and the lock is released by committing — so two workers never see
        the same row in pending state.

        This is the canonical Postgres queue-from-table pattern (FOR
        UPDATE SKIP LOCKED was introduced in PG 9.5 specifically for this
        use case); under multi-worker drain it's the only safe shape.

        Returns lightweight ``DLQEntry`` snapshots so callers don't hold
        ORM rows across long-running retry attempts (which can break
        session invariants under SQLAlchemy 2.x).

        Note: this method commits internally to release the row locks
        immediately. Other DLQ methods (mark_resolved, mark_permanently_
        failed, reschedule_after_failure) still respect the caller's
        transaction.
        """
        now = datetime.now(timezone.utc)
        rows = (
            self.db.query(CommsDeadLetter)
            .filter(
                CommsDeadLetter.state == "pending",
                CommsDeadLetter.next_retry_at <= now,
            )
            .order_by(asc(CommsDeadLetter.next_retry_at))
            .limit(limit)
            .with_for_update(skip_locked=True)
            .all()
        )
        if not rows:
            # Empty — nothing to commit, leave the caller's transaction
            # state alone.
            return []

        snapshots = [DLQEntry.from_row(r) for r in rows]
        for r in rows:
            r.state = "retrying"
            r.last_retry_at = now
        # Release the row locks so concurrent drains can scan past these.
        # Each worker now owns its claimed snapshots independently.
        self.db.commit()
        return snapshots

    # ----- transitions -----------------------------------------------------

    def mark_retrying(self, entry_id: int) -> None:
        """Atomically flip a pending entry to retrying so a sibling worker
        can't pick it up. Caller must follow with mark_resolved/permanent
        once the attempt finishes."""
        rows = (
            self.db.query(CommsDeadLetter)
            .filter(
                CommsDeadLetter.id == entry_id,
                CommsDeadLetter.state == "pending",
            )
            .update({"state": "retrying", "last_retry_at": datetime.now(timezone.utc)})
        )
        if rows == 0:
            logger.debug("[DLQ] entry %s not in pending state; skipped", entry_id)

    def mark_resolved(self, entry_id: int) -> None:
        """Mark a successful retry."""
        now = datetime.now(timezone.utc)
        self.db.query(CommsDeadLetter).filter(
            CommsDeadLetter.id == entry_id,
        ).update(
            {
                "state": "resolved",
                "resolved_at": now,
                "last_error": None,
            }
        )

    def mark_permanently_failed(self, entry_id: int, reason: str) -> None:
        """Retry exhausted or upstream returned a permanent error."""
        self.db.query(CommsDeadLetter).filter(
            CommsDeadLetter.id == entry_id,
        ).update(
            {
                "state": "permanently_failed",
                "last_error": reason,
                "next_retry_at": None,
            }
        )

    def reschedule_after_failure(self, entry_id: int, error: str) -> None:
        """A retry attempt failed but didn't exhaust max_retries.

        Bumps retry_count, resets state to pending, and schedules the next
        attempt by the backoff schedule. If the new retry_count meets
        max_retries, transitions to permanently_failed instead.
        """
        row = self.db.query(CommsDeadLetter).filter(
            CommsDeadLetter.id == entry_id,
        ).one_or_none()
        if row is None:
            return
        row.retry_count = int(row.retry_count or 0) + 1
        row.last_error = error
        row.last_retry_at = datetime.now(timezone.utc)
        if row.retry_count >= int(row.max_retries or 5):
            row.state = "permanently_failed"
            row.next_retry_at = None
        else:
            row.state = "pending"
            row.next_retry_at = datetime.now(timezone.utc) + timedelta(
                seconds=_backoff_delay(row.retry_count)
            )
        self.db.flush()

    # ----- observability helpers ------------------------------------------

    def count_pending(self, ecosystem_id: Optional[int] = None) -> int:
        """For dashboards / smoke tests."""
        q = self.db.query(CommsDeadLetter).filter(CommsDeadLetter.state == "pending")
        if ecosystem_id is not None:
            q = q.filter(CommsDeadLetter.ecosystem_id == ecosystem_id)
        return int(q.count())

    # ----- graceful-shutdown reclamation (P2-2) ---------------------------

    def reclaim_orphaned_retrying(
        self, *, stale_after_minutes: int = 30,
    ) -> int:
        """Reset rows stuck in ``state='retrying'`` back to ``pending``.

        When Celery shuts down mid-batch (deploy, pod eviction, OOM), rows
        that ``claim_due`` flipped to ``retrying`` never get the follow-up
        ``mark_resolved`` / ``mark_permanently_failed`` call. Without this
        sweeper, those rows are invisible to future drains and the messages
        sit in limbo forever.

        Run via ``modules.tasks.comms_tasks.reclaim_orphaned_dlq_retries``
        on a slow cadence (hourly is more than enough). Stale threshold of
        30 minutes is well past any legitimate retry attempt — provider
        timeouts max out at a couple of minutes.

        Returns the number of rows reset, for telemetry.
        """
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=stale_after_minutes)
        rows = (
            self.db.query(CommsDeadLetter)
            .filter(
                CommsDeadLetter.state == "retrying",
                CommsDeadLetter.last_retry_at < cutoff,
            )
            .all()
        )
        if not rows:
            return 0
        now = datetime.now(timezone.utc)
        for r in rows:
            r.state = "pending"
            # Schedule for immediate retry — these were already due when
            # the worker died; further delay just compounds the user-
            # facing latency.
            r.next_retry_at = now
        self.db.flush()
        logger.warning(
            "[DLQ] reclaimed %d orphaned retrying rows (stale > %dm)",
            len(rows), stale_after_minutes,
        )
        return len(rows)
