"""Tests for GaplessSequenceService.

The service is a platform primitive; tests exercise every public
method against a real test DB session because the FOR UPDATE row
lock + ON CONFLICT upsert are PG semantics that can't be faked
without missing the point.

Single-thread testable shape: monotonicity, period restart, tenant
isolation, kind isolation, peek-without-advance, audit integrity.

The "two concurrent callers serialize" property is a Postgres
contract verified at the SELECT FOR UPDATE level; it's exercised
in the integration suite (two separate sessions + threading
barrier). Unit tests stay single-threaded so they don't deadlock
in pytest.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

import pytest

from modules.database import SessionLocal
from modules.models import Ecosystem, GaplessSequence
from modules.services.gapless_sequence_service import (
    DEFAULT_POLICY,
    PERIOD_RESTART_POLICY,
    GaplessSequenceError,
    GaplessSequenceService,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db():
    """Real session against the test DB. The sequence rows it
    creates are cleaned up at teardown."""
    session = SessionLocal()
    created_eco_ids: list[int] = []
    created_sequence_ids: list[int] = []

    yield session, created_eco_ids, created_sequence_ids

    # Cleanup: delete rows the test created. Order matters —
    # sequences first (no FK from elsewhere), then ecosystems.
    try:
        if created_sequence_ids:
            session.query(GaplessSequence).filter(
                GaplessSequence.id.in_(created_sequence_ids)
            ).delete(synchronize_session=False)
        if created_eco_ids:
            # Ecosystem CASCADE will eat any orphan sequence rows
            # too, but we deleted them explicitly above.
            session.query(Ecosystem).filter(
                Ecosystem.id.in_(created_eco_ids)
            ).delete(synchronize_session=False)
        session.commit()
    finally:
        session.close()


def _make_test_ecosystem(session, eco_ids: list[int], slug: str) -> int:
    """Insert a throwaway ecosystem row. Returns its id."""
    eco = Ecosystem(
        name=f"test-{slug}",
        slug=f"test-{slug}",
        description="gapless-sequence test fixture",
        is_active=True,
    )
    session.add(eco)
    session.flush()
    eco_ids.append(eco.id)
    return eco.id


def _track_sequence(svc: GaplessSequenceService, kind: str,
                    sequence_ids: list[int]) -> None:
    """Look up the row svc just touched and remember its id for
    teardown."""
    rows = (
        svc.db.query(GaplessSequence)
        .filter(
            GaplessSequence.ecosystem_id == svc.ecosystem_id,
            GaplessSequence.sequence_kind == kind,
        )
        .all()
    )
    for r in rows:
        if r.id not in sequence_ids:
            sequence_ids.append(r.id)


# ---------------------------------------------------------------------------
# next_value: monotonicity, restart, isolation
# ---------------------------------------------------------------------------

class TestNextValue:

    def test_monotonic_per_kind_period(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "mono")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        values = [svc.next_value("donation_receipt") for _ in range(5)]
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        assert values == [1, 2, 3, 4, 5]

    def test_input_validation_rejects_empty_kind(self, db):
        session, eco_ids, _ = db
        eco_id = _make_test_ecosystem(session, eco_ids, "validate")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        with pytest.raises(GaplessSequenceError):
            svc.next_value("")
        with pytest.raises(GaplessSequenceError):
            svc.next_value("   ")

    def test_tenant_isolation(self, db):
        session, eco_ids, seq_ids = db
        eco_a = _make_test_ecosystem(session, eco_ids, "iso-a")
        eco_b = _make_test_ecosystem(session, eco_ids, "iso-b")

        svc_a = GaplessSequenceService(session, ecosystem_id=eco_a)
        svc_b = GaplessSequenceService(session, ecosystem_id=eco_b)

        a1 = svc_a.next_value("donation_receipt")
        b1 = svc_b.next_value("donation_receipt")
        a2 = svc_a.next_value("donation_receipt")
        b2 = svc_b.next_value("donation_receipt")
        session.commit()
        _track_sequence(svc_a, "donation_receipt", seq_ids)
        _track_sequence(svc_b, "donation_receipt", seq_ids)

        # Each tenant has its own independent sequence starting at 1.
        assert a1 == 1
        assert a2 == 2
        assert b1 == 1
        assert b2 == 2

    def test_kind_isolation_within_ecosystem(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "kinds")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        r1 = svc.next_value("donation_receipt")
        a1 = svc.next_value("audit_log_entry")
        r2 = svc.next_value("donation_receipt")
        a2 = svc.next_value("audit_log_entry")
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)
        _track_sequence(svc, "audit_log_entry", seq_ids)

        # The two kinds advance independently.
        assert r1 == 1 and r2 == 2
        assert a1 == 1 and a2 == 2

    def test_consumer_ref_persisted(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "ref")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        svc.next_value("donation_receipt", consumer_ref="donation:42")
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        row = (
            session.query(GaplessSequence)
            .filter(
                GaplessSequence.ecosystem_id == eco_id,
                GaplessSequence.sequence_kind == "donation_receipt",
            )
            .one()
        )
        assert row.last_consumer_ref == "donation:42"
        assert row.last_issued_at is not None

    def test_consumer_ref_truncated_at_128(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "trunc")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        big = "x" * 500
        svc.next_value("donation_receipt", consumer_ref=big)
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        row = (
            session.query(GaplessSequence)
            .filter(
                GaplessSequence.ecosystem_id == eco_id,
                GaplessSequence.sequence_kind == "donation_receipt",
            )
            .one()
        )
        # last_consumer_ref column is String(128); service truncates.
        assert len(row.last_consumer_ref) == 128


# ---------------------------------------------------------------------------
# Period restart policy
# ---------------------------------------------------------------------------

class TestPeriodRestart:

    def test_yearly_restart_for_donation_receipt(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "yearly")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        clock_2026 = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
        clock_2026_late = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
        clock_2027 = datetime(2027, 1, 1, 0, 1, tzinfo=timezone.utc)

        v1 = svc.next_value("donation_receipt", now=clock_2026)
        v2 = svc.next_value("donation_receipt", now=clock_2026_late)
        v3 = svc.next_value("donation_receipt", now=clock_2027)
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        # 2026 sequence: 1, 2. 2027 restarts at 1.
        assert v1 == 1
        assert v2 == 2
        assert v3 == 1

        # Both period rows persist for historical lookup.
        rows = (
            session.query(GaplessSequence)
            .filter(
                GaplessSequence.ecosystem_id == eco_id,
                GaplessSequence.sequence_kind == "donation_receipt",
            )
            .all()
        )
        period_keys = sorted(r.period_key for r in rows)
        assert period_keys == ["2026", "2027"]

    def test_lifetime_for_audit_log(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "lifetime")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        clock_2026 = datetime(2026, 6, 1, tzinfo=timezone.utc)
        clock_2027 = datetime(2027, 6, 1, tzinfo=timezone.utc)

        v1 = svc.next_value("audit_log_entry", now=clock_2026)
        v2 = svc.next_value("audit_log_entry", now=clock_2027)
        session.commit()
        _track_sequence(svc, "audit_log_entry", seq_ids)

        # Lifetime kind: keeps counting across years.
        assert v1 == 1
        assert v2 == 2

        rows = (
            session.query(GaplessSequence)
            .filter(
                GaplessSequence.ecosystem_id == eco_id,
                GaplessSequence.sequence_kind == "audit_log_entry",
            )
            .all()
        )
        # Only one row, period_key="lifetime"
        assert len(rows) == 1
        assert rows[0].period_key == "lifetime"

    def test_unknown_kind_falls_back_to_default_policy(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "unknown-kind")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        # "test_synthetic_kind" not in PERIOD_RESTART_POLICY; default
        # is "none" → period_key="lifetime", continuous counter.
        assert DEFAULT_POLICY == "none"

        v1 = svc.next_value("test_synthetic_kind")
        v2 = svc.next_value("test_synthetic_kind")
        session.commit()
        _track_sequence(svc, "test_synthetic_kind", seq_ids)
        assert v1 == 1 and v2 == 2

    def test_period_key_for_classmethod_shape(self):
        # Pure helper — no DB needed.
        d = datetime(2026, 6, 15, tzinfo=timezone.utc)
        assert (
            GaplessSequenceService._period_key_for("donation_receipt", d)
            == "2026"
        )
        assert (
            GaplessSequenceService._period_key_for("order_number", d)
            == "2026"
        )
        assert (
            GaplessSequenceService._period_key_for("audit_log_entry", d)
            == "lifetime"
        )
        # Monthly policy isn't declared for any kind by default, but
        # the codepath should still work if a kind is added with it.
        # Confirm by patching the policy.
        original = PERIOD_RESTART_POLICY.copy()
        try:
            PERIOD_RESTART_POLICY["monthly_test"] = "monthly"
            assert (
                GaplessSequenceService._period_key_for("monthly_test", d)
                == "2026-06"
            )
        finally:
            PERIOD_RESTART_POLICY.clear()
            PERIOD_RESTART_POLICY.update(original)


# ---------------------------------------------------------------------------
# peek_current
# ---------------------------------------------------------------------------

class TestPeekCurrent:

    def test_zero_when_no_row(self, db):
        session, eco_ids, _ = db
        eco_id = _make_test_ecosystem(session, eco_ids, "peek-empty")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        assert svc.peek_current("donation_receipt") == 0

    def test_matches_current_after_advances(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "peek-after")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        for _ in range(3):
            svc.next_value("donation_receipt")
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        assert svc.peek_current("donation_receipt") == 3

    def test_explicit_period_key(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "peek-period")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        # Issue under a known historical year.
        svc.next_value(
            "donation_receipt",
            now=datetime(2025, 3, 1, tzinfo=timezone.utc),
        )
        svc.next_value(
            "donation_receipt",
            now=datetime(2025, 3, 1, tzinfo=timezone.utc),
        )
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        assert svc.peek_current("donation_receipt", period_key="2025") == 2
        assert svc.peek_current("donation_receipt", period_key="2026") == 0


# ---------------------------------------------------------------------------
# audit_integrity
# ---------------------------------------------------------------------------

class TestAuditIntegrity:

    def test_no_drift_when_counts_match(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "audit-clean")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        for _ in range(5):
            svc.next_value("donation_receipt")
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        counter: Callable[[int, str], int] = lambda eco, period: 5
        result = svc.audit_integrity("donation_receipt", counter)

        assert result["ok"] is True
        assert result["current_value"] == 5
        assert result["consumer_count"] == 5
        assert result["drift"] == 0

    def test_positive_drift_when_consumer_rows_deleted(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "audit-drift")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        for _ in range(5):
            svc.next_value("donation_receipt")
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        # Simulate one consumer row got deleted.
        counter: Callable[[int, str], int] = lambda eco, period: 4
        result = svc.audit_integrity("donation_receipt", counter)

        assert result["ok"] is False
        assert result["drift"] == 1
        # drift > 0 means the sequence advanced past the consumer
        # count — a row was deleted post-issue. This is the
        # tamper-detection signal we want.

    def test_negative_drift_when_consumer_count_exceeds(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "audit-neg")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        svc.next_value("donation_receipt")
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        # Impossible in normal operation (service is the only writer);
        # would indicate manual DB tampering. Still tested so the
        # report shape is well-defined.
        counter: Callable[[int, str], int] = lambda eco, period: 99
        result = svc.audit_integrity("donation_receipt", counter)

        assert result["ok"] is False
        assert result["drift"] == 1 - 99
        assert result["drift"] < 0

    def test_count_callable_exception_reported_safely(self, db):
        session, eco_ids, seq_ids = db
        eco_id = _make_test_ecosystem(session, eco_ids, "audit-raise")
        svc = GaplessSequenceService(session, ecosystem_id=eco_id)

        svc.next_value("donation_receipt")
        session.commit()
        _track_sequence(svc, "donation_receipt", seq_ids)

        def boom(eco, period):
            raise RuntimeError("DB connection died")

        result = svc.audit_integrity("donation_receipt", boom)
        assert result["ok"] is False
        assert result["consumer_count"] is None
        assert result["drift"] is None
        assert "DB connection died" in result["error"]
