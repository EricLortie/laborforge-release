"""Per-ecosystem, per-purpose monotonic-integer service.

Hands out gapless ordered numbers for any consumer that needs
audit-grade contiguous sequencing: donation receipts, subscription
invoices, per-action receipts, audit-log entries, future order
numbers.

Full design rationale + integration pattern in
``docs/architecture/GAPLESS_SEQUENCES_PLAN.md``.

Contract:

- ``next_value(sequence_kind, ...)`` — returns the next integer
  in the (ecosystem, kind, current_period) sequence. Atomic via
  ``SELECT ... FOR UPDATE`` row lock. MUST be called inside a
  surrounding transaction so the sequence advance and the
  consumer's row insert commit together.

- ``peek_current(sequence_kind, ...)`` — read current value
  without advancing. 0 if the sequence row doesn't exist yet
  (i.e., no one has issued a number in this period yet).

- ``audit_integrity(sequence_kind, consumer_count_callable)``
  — compare ``current_value`` to the count of consumer rows
  that should have received numbers for the active period.
  Drift > 0 = rows got deleted post-issue or a consumer skipped
  the service (bug). Drift < 0 = impossible if the service is
  the only writer (would indicate manual DB tampering).

Stateless across calls; tenant-isolation enforced on every
method. Same shape as :class:`ApprovalGateService` and
:class:`PaymentGateService` so future operators recognize the
pattern.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from modules.models import GaplessSequence

logger = logging.getLogger(__name__)


# Period restart policy declared per ``sequence_kind``.
#
# Keys are the kind strings; values are one of:
#   "none"    — single lifetime sequence; period_key = "lifetime"
#   "yearly"  — restart Jan 1 UTC; period_key = "2026"
#   "monthly" — restart 1st of month UTC; period_key = "2026-06"
#
# Unknown kinds fall through to DEFAULT_POLICY. Adding a new
# consumer means adding a line here — not a schema migration.
#
# Conventions when adding:
#   - Regulated receipts (taxable / auditable to a fiscal year)
#     → "yearly".
#   - Audit logs / tamper-evident sequences → "none" (auditors
#     want one continuous chain).
#   - High-volume commerce / order numbers → "yearly" or
#     "monthly" depending on the tenant's accounting cadence.
PERIOD_RESTART_POLICY: Dict[str, str] = {
    "donation_receipt": "yearly",
    "subscription_invoice": "yearly",
    "payment_gate_receipt": "none",
    "audit_log_entry": "none",
    "order_number": "yearly",
}

DEFAULT_POLICY = "none"


class GaplessSequenceError(RuntimeError):
    """Base class for sequencer failures."""


class GaplessSequenceService:
    """Per-ecosystem, per-kind monotonic counter.

    Construct one per (db, ecosystem_id) pair; reuse across
    multiple kinds. Don't share across threads — each thread /
    asyncio task should have its own service bound to its own
    session.
    """

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def next_value(
        self,
        sequence_kind: str,
        *,
        consumer_ref: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> int:
        """Return the next monotonic value for this kind.

        Uses INSERT ... ON CONFLICT DO NOTHING to upsert the row
        for (ecosystem_id, kind, period_key), then locks it via
        SELECT FOR UPDATE, increments current_value, and updates.

        The caller MUST be inside a surrounding transaction so:
        (a) the sequence advance and the consumer's own row write
            commit atomically (or roll back together — a rolled-
            back consumer means no number was effectively issued)
        (b) the FOR UPDATE row lock holds long enough to serialize
            concurrent callers.

        Args:
            sequence_kind: The namespace. See ``PERIOD_RESTART_POLICY``
                for the declared kinds; new kinds default to
                ``DEFAULT_POLICY`` ("none" / lifetime).
            consumer_ref: Optional reference (row id / external
                id) of the consumer pulling this value. Persisted
                on the sequence row for best-effort audit.
            now: Clock override for testing. Defaults to UTC now.

        Returns:
            Next monotonic integer for
            ``(ecosystem_id, sequence_kind, current_period)``.

        Raises:
            GaplessSequenceError: on bad input (empty kind).
        """
        if not sequence_kind or not sequence_kind.strip():
            raise GaplessSequenceError("sequence_kind is required")
        clock = now or datetime.now(timezone.utc)
        period_key = self._period_key_for(sequence_kind, clock)

        # Step 1: ensure the row exists for this (eco, kind, period).
        # INSERT ... ON CONFLICT DO NOTHING handles the "first ever
        # call for this period" race. Subsequent calls find the row
        # already there and skip the insert.
        stmt = pg_insert(GaplessSequence).values(
            ecosystem_id=self.ecosystem_id,
            sequence_kind=sequence_kind,
            period_key=period_key,
            current_value=0,
        ).on_conflict_do_nothing(
            constraint="uq_gapless_sequence_eco_kind_period",
        )
        self.db.execute(stmt)
        # Don't flush yet — we want the row visible to the FOR UPDATE
        # below but we're still inside the caller's transaction so
        # autoflush handles it.

        # Step 2: lock the row and read current_value.
        row = (
            self.db.query(GaplessSequence)
            .filter(
                GaplessSequence.ecosystem_id == self.ecosystem_id,
                GaplessSequence.sequence_kind == sequence_kind,
                GaplessSequence.period_key == period_key,
            )
            .with_for_update()
            .one_or_none()
        )
        if row is None:
            # Should not happen — ON CONFLICT DO NOTHING + SELECT
            # FOR UPDATE means the row exists by now. Defensive:
            # raise rather than silently re-insert (the latter
            # would mask a real bug).
            raise GaplessSequenceError(
                f"Failed to locate sequence row after upsert "
                f"(ecosystem={self.ecosystem_id}, kind={sequence_kind}, "
                f"period={period_key}). DB anomaly — investigate."
            )

        # Step 3: bump and update.
        next_value = int(row.current_value) + 1
        row.current_value = next_value
        row.last_issued_at = clock
        if consumer_ref is not None:
            row.last_consumer_ref = str(consumer_ref)[:128]
        # The UPDATE is staged; commit happens with the caller's
        # transaction. FOR UPDATE lock holds until then.

        logger.debug(
            "GaplessSequence advanced: ecosystem=%d kind=%s period=%s "
            "value=%d consumer_ref=%r",
            self.ecosystem_id, sequence_kind, period_key,
            next_value, consumer_ref,
        )
        return next_value

    def peek_current(
        self,
        sequence_kind: str,
        *,
        period_key: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> int:
        """Read current_value without advancing or locking.

        Returns 0 if no row exists for this (ecosystem, kind,
        period) tuple — meaning no number has been issued yet in
        this period.

        Use the explicit ``period_key`` argument to look at a
        historical period (e.g., last year's receipts). When None,
        derives the current period_key from ``now`` (or utcnow).
        """
        if period_key is None:
            clock = now or datetime.now(timezone.utc)
            period_key = self._period_key_for(sequence_kind, clock)

        row = (
            self.db.query(GaplessSequence)
            .filter(
                GaplessSequence.ecosystem_id == self.ecosystem_id,
                GaplessSequence.sequence_kind == sequence_kind,
                GaplessSequence.period_key == period_key,
            )
            .one_or_none()
        )
        if row is None:
            return 0
        return int(row.current_value)

    def audit_integrity(
        self,
        sequence_kind: str,
        consumer_count_callable: Callable[[int, str], int],
        *,
        period_key: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Compare current_value to the consumer-row count.

        The sequencer doesn't know consumer table shapes — it's a
        primitive. The caller passes a function::

            def count_donation_receipts(eco_id: int, period: str) -> int:
                return db.query(DonationLedgerEntry).filter(
                    DonationLedgerEntry.ecosystem_id == eco_id,
                    DonationLedgerEntry.receipt_period == period,
                ).count()

        and the service reports drift.

        Drift interpretations:
          - drift > 0 (current_value > consumer_count): rows got
            deleted post-issue, OR the count callable is filtering
            in a way the sequencer doesn't expect. Investigate.
          - drift < 0 (current_value < consumer_count): impossible
            if the service is the only writer of receipt numbers
            — flag as manual-tampering alert.
          - drift == 0: ok.

        Returns:
            dict with ``ok`` (bool), ``current_value`` (int),
            ``consumer_count`` (int), ``drift`` (signed int),
            ``period_key`` (str), ``ecosystem_id`` (int),
            ``sequence_kind`` (str).
        """
        if period_key is None:
            clock = now or datetime.now(timezone.utc)
            period_key = self._period_key_for(sequence_kind, clock)

        current_value = self.peek_current(
            sequence_kind, period_key=period_key
        )
        try:
            consumer_count = int(
                consumer_count_callable(self.ecosystem_id, period_key)
            )
        except Exception as exc:
            logger.exception(
                "consumer_count_callable raised for ecosystem=%d kind=%s "
                "period=%s: %s",
                self.ecosystem_id, sequence_kind, period_key, exc,
            )
            return {
                "ok": False,
                "current_value": current_value,
                "consumer_count": None,
                "drift": None,
                "period_key": period_key,
                "ecosystem_id": self.ecosystem_id,
                "sequence_kind": sequence_kind,
                "error": str(exc),
            }

        drift = current_value - consumer_count
        return {
            "ok": drift == 0,
            "current_value": current_value,
            "consumer_count": consumer_count,
            "drift": drift,
            "period_key": period_key,
            "ecosystem_id": self.ecosystem_id,
            "sequence_kind": sequence_kind,
        }

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    @classmethod
    def _period_key_for(
        cls,
        sequence_kind: str,
        now: datetime,
    ) -> str:
        """Derive the period_key string for this kind at this time.

        Looks up the kind's restart policy and formats accordingly.
        Unknown kinds default to ``"lifetime"`` (no restart).
        """
        policy = PERIOD_RESTART_POLICY.get(sequence_kind, DEFAULT_POLICY)
        if policy == "yearly":
            return now.strftime("%Y")
        if policy == "monthly":
            return now.strftime("%Y-%m")
        return "lifetime"
