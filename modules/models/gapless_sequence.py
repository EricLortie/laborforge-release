"""Gapless sequence primitive.

Per-ecosystem, per-purpose monotonic-integer counter for any
consumer that needs gapless ordered numbering: donation receipts,
subscription invoices, per-action receipts, audit-log entries,
future order numbers, PIPEDA-compliance trails.

Full design rationale in ``docs/architecture/GAPLESS_SEQUENCES_PLAN.md``.

Why this exists as its own table instead of `SERIAL` columns
scattered across consumer tables:

1. PostgreSQL native sequences advance on rollback. A failed
   INSERT still consumes the next value, leaving a phantom gap
   that tax auditors flag on receipt logs.
2. Tenant isolation is per-ecosystem; per-tenant native PG
   sequences would mean dynamically creating schema objects.
3. Period restart conventions vary (yearly for receipts, lifetime
   for audit logs, monthly for some commerce); one primitive
   handles all of them via ``period_key``.
4. Multiple consumers want the same primitive — encode them in
   the ``sequence_kind`` namespace, not in five bespoke counters.
5. Integrity audit (current_value vs count of consumer rows) is
   centralizable in one service.

Usage pattern (canonical, in consumer code)::

    service = GaplessSequenceService(db, ecosystem_id=eco_id)
    next_n = service.next_value(
        "donation_receipt",
        consumer_ref=f"donation:{ledger_entry_id}",
    )
    ledger_entry.receipt_number = (
        f"R-{eco.slug}-{datetime.utcnow():%Y}-{next_n:04d}"
    )
    db.commit()

Format strings stay with the consumer; the sequencer just hands
out the integer.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.sql import func

from modules.models.base import Base


class GaplessSequence(Base):
    """One row per (ecosystem, sequence_kind, period_key) tuple.

    The row is the source of truth for "what's the next integer."
    Service layer (modules.services.gapless_sequence_service) is
    the only sanctioned writer; consumer code reads via
    ``GaplessSequenceService.next_value()``.
    """

    __tablename__ = "gapless_sequences"
    __table_args__ = (
        UniqueConstraint(
            "ecosystem_id", "sequence_kind", "period_key",
            name="uq_gapless_sequence_eco_kind_period",
        ),
        Index(
            "ix_gapless_sequence_eco_kind",
            "ecosystem_id", "sequence_kind",
        ),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Multi-tenancy. Always ecosystem-scoped; no cross-tenant
    # global sequences in v1 (a "platform-wide" sequence lives at
    # ecosystem_id=ADMIN_ECOSYSTEM_ID = 1).
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
    )

    # The namespace. Free-form string so new consumers can be
    # added without a schema migration. Examples:
    #   "donation_receipt"        — Phase A6
    #   "subscription_invoice"    — Phase B
    #   "payment_gate_receipt"    — Phase C
    #   "audit_log_entry"         — future tamper-evident audit
    #   "order_number"            — future commerce surface
    # See PERIOD_RESTART_POLICY in the service for declared
    # period semantics per kind.
    sequence_kind = Column(String(64), nullable=False)

    # Period restart key. Service derives this from ``utcnow()``
    # via the kind's period policy:
    #   - "none"    → period_key = "lifetime"
    #   - "yearly"  → period_key = "2026"
    #   - "monthly" → period_key = "2026-06"
    # When the period rolls over, a brand-new row is created for
    # the new period (via INSERT ... ON CONFLICT DO NOTHING) and
    # the old period's row stays for historical lookups.
    period_key = Column(String(32), nullable=False)

    # Counter. Always reflects the HIGHEST value issued — the
    # next call returns current_value + 1. Atomic via
    # ``SELECT ... FOR UPDATE`` in the service. BigInteger because
    # audit-log throughput will exceed 2.1B over the platform's
    # lifetime; the per-row cost is negligible.
    current_value = Column(BigInteger, nullable=False, default=0)

    # Observability / audit trail.
    # last_issued_at: timestamp of the most recent next_value()
    # call that advanced this row.
    last_issued_at = Column(DateTime(timezone=True), nullable=True)

    # last_consumer_ref: optional reference to whatever row /
    # external id pulled the most recent value. Best-effort
    # audit — drift detection uses count-vs-current rather than
    # this column.
    last_consumer_ref = Column(String(128), nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    class Config:
        from_attributes = True
