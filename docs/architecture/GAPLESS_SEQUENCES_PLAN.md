# Gapless sequencer plan

**Status:** committed shape (this branch), sibling to `PAYMENTS_LAUNCH_PLAN.md`
**Owner:** Eric + Claude
**Last revised:** 2026-06-01

A per-ecosystem, per-purpose monotonic-integer service. Built as a
platform primitive because gapless ordered sequences come up
repeatedly in compliance-grade record-keeping: donation receipts,
subscription invoices, per-action receipts, audit-log entries,
order numbers for future commerce surfaces, PIPEDA-compliance
trails. Surfaced by the donation-receipt work as the immediate
driver, but the design accommodates every known consumer at
launch and the planned ones for Phases B + C.

The contract is small and stable: given an `ecosystem_id` and a
`sequence_kind`, return the next integer. Atomic. Tenant-isolated.
Period-restart-aware (yearly / monthly / never). Integrity-auditable
against consumer tables.

---

## Why a platform primitive, not a per-consumer helper

The naive instinct is "give the donations table a
`receipt_number` PG sequence and call it done." That's wrong for
five reasons that compound:

1. **PostgreSQL native sequences advance on rollback.** A failed
   `INSERT INTO donation_ledger_entries` still consumes the next
   sequence value. The next successful insert gets `N+1`, and you
   have a "gap" at `N` that didn't correspond to any row. For
   tax-receipt purposes, that's a phantom missing receipt that
   auditors will ask about.

2. **Tenant isolation needs per-ecosystem sequences.** One PG
   sequence shared across all tenants means hipster-energy's
   receipt #42 and athenaeum's receipt #43 are interleaved, and
   their auditors see numbers that aren't contiguous within their
   own books. A separate sequence per ecosystem can be done with
   per-ecosystem PG sequences (`receipt_seq_eco_42`,
   `receipt_seq_eco_43`, ...) but now you're dynamically creating
   schema objects per tenant — operationally rough.

3. **Year-restart conventions vary.** Donation receipts typically
   restart each calendar year (`2026-0001`, `2026-0002`, then
   `2027-0001`). Audit logs don't restart. Order numbers might
   restart monthly. Same primitive needs to handle each.

4. **Multiple consumers want the service.** Receipts now,
   invoices next quarter, audit log sequences whenever the
   tamper-evident audit work lands, future order numbers. Build
   it once with a consumer namespace (`sequence_kind`); avoid
   five different bespoke counters.

5. **Integrity audit is centralizable.** A single service can
   compare `current_value` to the count of consumer rows that
   should have received numbers and flag drift in one place.
   Drift means either a consumer didn't go through the service
   (bug), or a consumer row got deleted post-issue (tamper
   signal). Either way, one alert path.

The contract becomes: a per-ecosystem, per-kind monotonic counter
with row-lock semantics inside the application transaction.

---

## Model

```python
class GaplessSequence(Base):
    """Per-(ecosystem, sequence_kind, period_key) monotonic counter."""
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
    ecosystem_id = Column(
        Integer,
        ForeignKey("ecosystems.id", ondelete="CASCADE"),
        nullable=False,
    )

    # The namespace. Free-form string so consumers don't have to
    # land a migration to register a new kind. Examples:
    #   "donation_receipt"
    #   "subscription_invoice"
    #   "payment_gate_receipt"
    #   "audit_log_entry"
    #   "order_number"
    sequence_kind = Column(String(64), nullable=False)

    # Period restart key. For "none" period restart, this is the
    # constant string "lifetime". For "yearly", it's the 4-digit
    # year ("2026"). For "monthly", it's "2026-06". The service
    # derives this from utcnow() at next_value() time using the
    # period restart policy looked up from
    # PERIOD_RESTART_POLICY (see service).
    period_key = Column(String(32), nullable=False)

    # The counter. ALWAYS reflects the highest value issued. The
    # next call returns current_value + 1. Atomic via SELECT FOR
    # UPDATE in the service.
    current_value = Column(BigInteger, nullable=False, default=0)

    # Audit / observability.
    last_issued_at = Column(
        DateTime(timezone=True), nullable=True,
    )
    last_consumer_ref = Column(String(128), nullable=True)
    # Optional: the row id / external ref of the most recent
    # consumer that pulled a value. Best-effort audit trail.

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
```

Three notes on schema choices:

- **`current_value` is BigInteger.** Not Integer. An ecosystem
  with high audit-log throughput will exceed 2.1B over the
  platform's lifetime. The space cost is 4 bytes per row.
- **`period_key` is a string not a foreign key.** Different kinds
  have different period semantics; encoding "this year" as a
  string is portable and search-friendly. The service knows the
  format.
- **No `is_active` / soft-delete.** A sequence row exists or
  doesn't; if it exists, it's the source of truth. Deletion is
  catastrophic and should require explicit operator action.

---

## Service

```python
class GaplessSequenceService:
    """Per-ecosystem, per-kind monotonic counter."""

    PERIOD_RESTART_POLICY: Dict[str, str] = {
        # sequence_kind -> "none" | "yearly" | "monthly"
        "donation_receipt": "yearly",
        "subscription_invoice": "yearly",
        "payment_gate_receipt": "none",
        "audit_log_entry": "none",
        "order_number": "yearly",
    }

    DEFAULT_POLICY = "none"

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = int(ecosystem_id)

    def next_value(
        self,
        sequence_kind: str,
        *,
        consumer_ref: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> int:
        """Return the next monotonic value for this kind.

        Uses SELECT FOR UPDATE to serialize concurrent callers
        within the same DB transaction. Caller is expected to
        commit the surrounding transaction (containing the
        consumer row insert) so the sequence advance and the
        consumer row land atomically. Raises if called outside
        a transaction.

        Args:
            sequence_kind: The namespace. Free-form; common ones
                listed in PERIOD_RESTART_POLICY.
            consumer_ref: Optional reference (row id / external
                ref) that pulled this value. Persisted for audit.
            now: Override clock for testing. Defaults to utcnow.

        Returns:
            The next monotonic integer for
            (ecosystem_id, sequence_kind, current_period).
        """
        ...

    def peek_current(
        self,
        sequence_kind: str,
        *,
        period_key: Optional[str] = None,
    ) -> int:
        """Read the current value without advancing. Returns 0 if
        the sequence row doesn't exist yet."""
        ...

    def audit_integrity(
        self,
        sequence_kind: str,
        consumer_count_callable: Callable[[int, str], int],
        *,
        period_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Compare current_value to the count of issued consumer
        rows. Mismatch = drift to investigate.

        The caller passes a callable that returns the count of
        consumer rows for (ecosystem_id, period_key). The service
        doesn't know consumer table shapes — it's a primitive.

        Returns:
            {
                "ok": bool,
                "current_value": int,
                "consumer_count": int,
                "drift": int,  # current_value - consumer_count
                "period_key": str,
            }
        """
        ...

    # ------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------
    @classmethod
    def _period_key_for(
        cls,
        sequence_kind: str,
        now: datetime,
    ) -> str:
        """Derive the period_key for this kind at this time."""
        policy = cls.PERIOD_RESTART_POLICY.get(
            sequence_kind, cls.DEFAULT_POLICY,
        )
        if policy == "yearly":
            return now.strftime("%Y")
        if policy == "monthly":
            return now.strftime("%Y-%m")
        return "lifetime"
```

Three notes on service design:

- **The service is stateless per call.** `db` and `ecosystem_id`
  are constructor args; everything else is per-call. Tenant
  isolation is enforced on every method.
- **`next_value` requires the caller's transaction.** Don't open
  a sub-transaction; the lock has to hold across the consumer's
  own insert so the sequence advance and the consumer row land
  together. If the consumer rolls back, the sequence row's
  `current_value` UPDATE rolls back too — that's actually fine,
  since a rolled-back consumer means nothing was issued, so
  not advancing the counter is correct.
- **`audit_integrity` takes a callable.** The service doesn't
  know what `donation_ledger_entries` looks like or how to count
  rows in it — that's consumer-specific. Pass a function that
  returns the count given `(ecosystem_id, period_key)`.

---

## SQL contract for `next_value`

The lock-and-bump pattern:

```sql
-- pseudo-SQL inside the application transaction
INSERT INTO gapless_sequences
  (ecosystem_id, sequence_kind, period_key, current_value, last_issued_at)
VALUES (:eco, :kind, :period, 0, NULL)
ON CONFLICT (ecosystem_id, sequence_kind, period_key) DO NOTHING;

-- Then:
SELECT current_value
FROM gapless_sequences
WHERE ecosystem_id = :eco
  AND sequence_kind = :kind
  AND period_key = :period
FOR UPDATE;

-- Then in Python: next = current + 1, UPDATE the row:
UPDATE gapless_sequences
SET current_value = :next,
    last_issued_at = now(),
    last_consumer_ref = :consumer_ref
WHERE ecosystem_id = :eco
  AND sequence_kind = :kind
  AND period_key = :period;
```

The `ON CONFLICT DO NOTHING` upsert handles the "first ever
issue for this period" race. The `FOR UPDATE` lock holds until
the surrounding transaction commits. Two concurrent callers will
serialize: the second one waits for the first to commit, then
sees `current_value = first_result + 0` and bumps to
`first_result + 1`.

---

## Consumer integration pattern

A consumer that needs a number does this:

```python
# Inside a DB transaction
service = GaplessSequenceService(db, ecosystem_id=eco_id)
next_n = service.next_value(
    "donation_receipt",
    consumer_ref=f"donation:{ledger_entry_id}",
)
ledger_entry.receipt_number = (
    f"R-{eco.slug}-{datetime.utcnow():%Y}-{next_n:04d}"
)
db.commit()
```

The format string lives with the consumer, not the sequencer.
Receipts may want zero-padded yearly. Audit logs may want
prefixed lifetime (`A0000123456`). Order numbers may want a
checksum suffix. Each consumer formats its integer however.

---

## Period restart semantics

Three policies, declared per `sequence_kind` in
`PERIOD_RESTART_POLICY` (a dict that can be extended via
cascading config in future):

| Policy | When `period_key` changes | Typical use |
|---|---|---|
| `none` | Never | Audit logs, payment-gate receipts, anything wanting one lifetime sequence |
| `yearly` | At year boundary (UTC) | Donation receipts, subscription invoices (most regulated docs) |
| `monthly` | At month boundary (UTC) | Order numbers for high-volume commerce |

A new period_key means a brand-new sequence row gets created at
the next `next_value` call (via the ON CONFLICT upsert). The old
period's row stays for audit lookups.

**Timezone note:** UTC is the platform default. Tenants in
different fiscal years (Australian financial year, Indian
financial year) could override via a per-ecosystem cascading
config in a future revision. v1: UTC, fixed.

---

## Tests

In `tests/unit/services/test_gapless_sequence_service.py`:

- **Monotonic per `(ecosystem, kind, period)`.** Two calls return
  consecutive integers (1, 2, 3 ...).
- **Concurrency.** Two threads call `next_value` simultaneously
  against the same row; one wins the FOR UPDATE lock, the other
  waits, and both return distinct values. The Python-level test
  uses two DB sessions with `threading.Barrier` for synchronization.
- **Tenant isolation.** ecosystem A and ecosystem B both calling
  `next_value("donation_receipt")` get independent sequences;
  A's #5 and B's #5 are unrelated.
- **Kind isolation.** Within ecosystem A, `donation_receipt` and
  `payment_gate_receipt` are independent.
- **Period restart yearly.** Mock the clock; first call in 2026
  returns 1, last call in 2026 returns N, first call in 2027
  returns 1 again. The 2026 sequence row persists.
- **Period restart monthly.** Same shape.
- **Period restart none.** Sequence row never changes period_key
  regardless of the date.
- **Rollback doesn't advance.** Call `next_value` inside a
  transaction, then rollback; `peek_current` returns the prior
  value. (This is automatic via FOR UPDATE semantics; the test
  pins it.)
- **Audit integrity, no drift.** Insert N consumer rows that each
  pulled a value; `audit_integrity` returns ok=True, drift=0.
- **Audit integrity, with drift.** Insert N consumer rows then
  delete one; integrity reports drift=1 and ok=False.

---

## Migration

One alembic migration, generated via `--autogenerate` from a fresh
main checkout (per the lesson from PRs #478/#479):
1 table, 1 unique index, 1 composite index.

---

## Out of scope (deliberate)

- **Per-ecosystem fiscal year override.** v1 = UTC calendar.
- **Sequence rollover / archival.** v1 = sequences run forever per
  period (BigInteger gives ~9.2 quintillion before overflow).
- **Resequencing / renumbering existing rows.** This service only
  hands out new numbers; existing data is the consumer's problem.
- **Cross-ecosystem global sequences.** v1 = per-ecosystem only.
  A future "platform-wide audit log sequence" could live as
  `ecosystem_id = ADMIN_ECOSYSTEM_ID (1)` if needed.
- **Webhooks / external callouts on rollover.** v1 = silent. If a
  consumer wants notification at year-boundary, it handles that
  itself.

---

## Definition of done

- [ ] `GaplessSequence` table created (1 migration)
- [ ] `GaplessSequenceService` with `next_value`, `peek_current`,
      `audit_integrity` methods
- [ ] PERIOD_RESTART_POLICY constants for the four launch-known
      kinds (donation_receipt, subscription_invoice,
      payment_gate_receipt, audit_log_entry)
- [ ] All 9 unit tests passing
- [ ] Documented integration example (the snippet above) is the
      canonical pattern future consumers copy from
- [ ] Phase A6 (donation receipt rendering) consumes it directly,
      no UUID stopgap left behind
