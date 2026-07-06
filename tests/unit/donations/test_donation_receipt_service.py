"""Tests for DonationReceiptService.

Exercises the receipt-number consumer of the gapless sequencer:

  - Assigns sequential numbers per (ecosystem, year)
  - Restarts at 1 across year boundaries (via PERIOD_RESTART_POLICY
    for "donation_receipt" = "yearly")
  - Tenant isolation (ecosystem A and B keep independent sequences)
  - Idempotency (already-issued returns unchanged)
  - force=True re-issues (burns a sequence integer)
  - Rejects cross-ecosystem entry
  - Rejects entries not in 'settled' state
  - Custom receipt format from ecosystem.settings honored
  - Sequencer failure surfaces as DonationReceiptError
  - Module-level wrapper soft-fails on DonationReceiptError

Tests use SessionLocal directly (matching tests/unit/system pattern)
so PG FOR UPDATE + ON CONFLICT semantics are exercised against the
real schema.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from modules.database import SessionLocal
from modules.models import (
    DonationConfig,
    DonationLedgerEntry,
    Ecosystem,
    GaplessSequence,
)
from modules.services.donation_receipt_service import (
    DEFAULT_RECEIPT_FORMAT,
    DONATION_RECEIPT_KIND,
    DonationReceiptError,
    DonationReceiptService,
    assign_receipt_number_for_entry,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def db():
    sess = SessionLocal()
    try:
        yield sess
    finally:
        sess.rollback()
        sess.close()


def _unique_slug(prefix: str) -> str:
    """Append a uuid suffix so test runs don't collide on the
    ``ecosystems_slug_key`` / ``ecosystems_name_key`` unique constraints
    when a prior run aborted before its ``_cleanup_test_rows`` could
    finish. The prefix stays in the slug so ad-hoc cleanup queries
    (e.g. ``slug LIKE 'rcpt-%'``) still work."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _make_ecosystem(db, slug: str, name: str = None) -> Ecosystem:
    eco = Ecosystem(
        name=name or slug.replace("-", " ").title(),
        slug=slug,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _make_settled_entry(
    db, *, ecosystem_id: int, external_id: str, amount_usd: str = "5.00"
) -> DonationLedgerEntry:
    """Insert a settled DonationLedgerEntry directly (bypasses
    DonationLedgerService — we're testing receipts, not settlement)."""
    amount = Decimal(amount_usd)
    entry = DonationLedgerEntry(
        ecosystem_id=ecosystem_id,
        provider_type="stripe",
        external_transaction_id=external_id,
        gross_amount=amount,
        currency="USD",
        gross_amount_usd=amount,
        provider_fee_usd=Decimal("0"),
        platform_fee_usd=Decimal("0"),
        tenant_payout_usd=amount,
        state="settled",
        settled_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def _cleanup_test_rows(db, ecosystem_ids: list[int]):
    """Tear down sequence + ledger + ecosystem rows from tests.

    Rolls back any uncommitted-or-poisoned transaction state first so
    cleanup can run even if the test body raised an assertion / DB
    error. Without the rollback, a failed test leaves the session in
    ``InFailedSqlTransaction`` state and the subsequent DELETE calls
    cascade the failure — masking the original error AND leaving
    debris for the next test run.
    """
    if not ecosystem_ids:
        return
    db.rollback()
    db.query(GaplessSequence).filter(
        GaplessSequence.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(DonationLedgerEntry).filter(
        DonationLedgerEntry.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(DonationConfig).filter(
        DonationConfig.ecosystem_id.in_(ecosystem_ids)
    ).delete(synchronize_session=False)
    db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).delete(
        synchronize_session=False
    )
    db.commit()


# ---------------------------------------------------------------------------
# Single-ecosystem happy path
# ---------------------------------------------------------------------------


class TestAssignReceiptNumber:

    def test_first_receipt_per_ecosystem_starts_at_one(self, db):
        slug = _unique_slug("rcpt-test-first")
        eco = _make_ecosystem(db, slug)
        try:
            entry = _make_settled_entry(db, ecosystem_id=eco.id, external_id="ev_first_1")
            service = DonationReceiptService(db, ecosystem_id=eco.id)
            now = datetime(2026, 7, 1, tzinfo=timezone.utc)

            number = service.assign_receipt_number(entry, now=now)

            assert number == f"R-{slug}-2026-000001"
            # The service flushes the receipt_number onto the row but
            # doesn't commit — the in-memory entry already has it set.
            # Commit so the assertion-after-refresh path exercises a
            # full round-trip to the DB and back.
            db.commit()
            db.refresh(entry)
            assert entry.receipt_number == number
            assert entry.receipt_issued_at == now
        finally:
            _cleanup_test_rows(db, [eco.id])

    def test_sequential_receipts_increment(self, db):
        slug = _unique_slug("rcpt-test-seq")
        eco = _make_ecosystem(db, slug)
        try:
            now = datetime(2026, 7, 1, tzinfo=timezone.utc)
            service = DonationReceiptService(db, ecosystem_id=eco.id)
            numbers = []
            for i in range(5):
                entry = _make_settled_entry(
                    db, ecosystem_id=eco.id, external_id=f"ev_seq_{i}"
                )
                numbers.append(service.assign_receipt_number(entry, now=now))

            assert numbers == [
                f"R-{slug}-2026-{n:06d}" for n in range(1, 6)
            ]
        finally:
            _cleanup_test_rows(db, [eco.id])

    def test_already_issued_is_idempotent(self, db):
        eco = _make_ecosystem(db, _unique_slug("rcpt-test-idemp"))
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_idemp_1"
            )
            service = DonationReceiptService(db, ecosystem_id=eco.id)
            now = datetime(2026, 7, 1, tzinfo=timezone.utc)

            first = service.assign_receipt_number(entry, now=now)
            second = service.assign_receipt_number(entry, now=now)

            assert first == second
            # Sequencer should NOT have advanced for the second call.
            seq_row = (
                db.query(GaplessSequence)
                .filter(
                    GaplessSequence.ecosystem_id == eco.id,
                    GaplessSequence.sequence_kind == DONATION_RECEIPT_KIND,
                )
                .first()
            )
            assert seq_row is not None
            assert seq_row.current_value == 1
        finally:
            _cleanup_test_rows(db, [eco.id])

    def test_force_reissues_and_burns_integer(self, db):
        eco = _make_ecosystem(db, _unique_slug("rcpt-test-force"))
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_force_1"
            )
            service = DonationReceiptService(db, ecosystem_id=eco.id)
            now = datetime(2026, 7, 1, tzinfo=timezone.utc)

            first = service.assign_receipt_number(entry, now=now)
            second = service.assign_receipt_number(entry, now=now, force=True)

            assert first != second  # different number after force-reissue
            assert second.endswith("000002")  # next sequence value
            # Sequence advanced to 2 (the original 1 is now orphaned but
            # tracked — gap-detect tooling will flag the entry's prior
            # receipt_number is now stale, but the integer isn't reused).
        finally:
            _cleanup_test_rows(db, [eco.id])


class TestTenantIsolation:

    def test_each_ecosystem_keeps_independent_sequence(self, db):
        slug_a = _unique_slug("rcpt-iso-a")
        slug_b = _unique_slug("rcpt-iso-b")
        eco_a = _make_ecosystem(db, slug_a)
        eco_b = _make_ecosystem(db, slug_b)
        try:
            now = datetime(2026, 7, 1, tzinfo=timezone.utc)
            entry_a = _make_settled_entry(
                db, ecosystem_id=eco_a.id, external_id="ev_iso_a"
            )
            entry_b = _make_settled_entry(
                db, ecosystem_id=eco_b.id, external_id="ev_iso_b"
            )

            num_a = DonationReceiptService(db, ecosystem_id=eco_a.id).assign_receipt_number(
                entry_a, now=now
            )
            num_b = DonationReceiptService(db, ecosystem_id=eco_b.id).assign_receipt_number(
                entry_b, now=now
            )

            assert num_a.endswith("000001")
            assert num_b.endswith("000001")
            assert slug_a in num_a
            assert slug_b in num_b
        finally:
            _cleanup_test_rows(db, [eco_a.id, eco_b.id])


class TestYearlyRestart:

    def test_receipts_restart_at_one_across_year_boundary(self, db):
        slug = _unique_slug("rcpt-year")
        eco = _make_ecosystem(db, slug)
        try:
            service = DonationReceiptService(db, ecosystem_id=eco.id)
            entry_2026 = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_2026"
            )
            entry_2027 = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_2027"
            )

            num_2026 = service.assign_receipt_number(
                entry_2026, now=datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
            )
            num_2027 = service.assign_receipt_number(
                entry_2027, now=datetime(2027, 1, 1, 0, 1, tzinfo=timezone.utc)
            )

            assert num_2026 == f"R-{slug}-2026-000001"
            # Restart at 1 in 2027 — gapless sequencer's yearly policy.
            assert num_2027 == f"R-{slug}-2027-000001"
        finally:
            _cleanup_test_rows(db, [eco.id])


class TestValidation:

    def test_rejects_cross_ecosystem_entry(self, db):
        eco_a = _make_ecosystem(db, _unique_slug("rcpt-xa"))
        eco_b = _make_ecosystem(db, _unique_slug("rcpt-xb"))
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco_a.id, external_id="ev_x_1"
            )
            service = DonationReceiptService(db, ecosystem_id=eco_b.id)
            with pytest.raises(DonationReceiptError, match="does not belong"):
                service.assign_receipt_number(entry)
        finally:
            _cleanup_test_rows(db, [eco_a.id, eco_b.id])

    def test_rejects_non_settled_entry(self, db):
        eco = _make_ecosystem(db, _unique_slug("rcpt-pending"))
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_pending_1"
            )
            entry.state = "pending"
            db.commit()

            service = DonationReceiptService(db, ecosystem_id=eco.id)
            with pytest.raises(DonationReceiptError, match="only issue for settled"):
                service.assign_receipt_number(entry)
        finally:
            _cleanup_test_rows(db, [eco.id])


class TestCustomReceiptFormat:

    def test_ecosystem_setting_override_format(self, db):
        slug = _unique_slug("rcpt-fmt")
        eco = _make_ecosystem(db, slug)
        eco.settings = {
            "donations": {
                "receipt_format": "DON/{year}/{value:04d}/{ecosystem_slug}",
            }
        }
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(eco, "settings")
        db.commit()
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_fmt_1"
            )
            number = DonationReceiptService(db, ecosystem_id=eco.id).assign_receipt_number(
                entry, now=datetime(2026, 7, 1, tzinfo=timezone.utc)
            )
            assert number == f"DON/2026/0001/{slug}"
        finally:
            _cleanup_test_rows(db, [eco.id])

    def test_default_format_used_when_no_override(self, db):
        slug = _unique_slug("rcpt-deflt")
        eco = _make_ecosystem(db, slug)
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_deflt_1"
            )
            number = DonationReceiptService(db, ecosystem_id=eco.id).assign_receipt_number(
                entry, now=datetime(2026, 7, 1, tzinfo=timezone.utc)
            )
            # Pinned format — change with care, this is the contract.
            assert number == f"R-{slug}-2026-000001"
            # The format constant should equal this shape.
            assert DEFAULT_RECEIPT_FORMAT == "R-{ecosystem_slug}-{year}-{value:06d}"
        finally:
            _cleanup_test_rows(db, [eco.id])


class TestModuleWrapper:

    def test_soft_fail_on_receipt_error_returns_none(self, db):
        """The webhook wrapper swallows DonationReceiptError so a
        sequencer hiccup doesn't break the Stripe ack. Hard exceptions
        still propagate."""
        eco = _make_ecosystem(db, _unique_slug("rcpt-wrapper"))
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_wrap_1"
            )
            entry.state = "pending"  # triggers DonationReceiptError
            db.commit()

            result = assign_receipt_number_for_entry(db, entry)
            assert result is None  # soft-failed, no exception raised
            db.refresh(entry)
            assert entry.receipt_number is None  # unchanged
        finally:
            _cleanup_test_rows(db, [eco.id])

    def test_happy_path_returns_receipt_number(self, db):
        slug = _unique_slug("rcpt-wrap-ok")
        eco = _make_ecosystem(db, slug)
        try:
            entry = _make_settled_entry(
                db, ecosystem_id=eco.id, external_id="ev_wrapok_1"
            )
            result = assign_receipt_number_for_entry(db, entry)
            assert result is not None
            assert result.startswith(f"R-{slug}-")
        finally:
            _cleanup_test_rows(db, [eco.id])
