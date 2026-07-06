"""Tests for `summary_dedupe_service.release_summarization_reservation`.

Context
-------
Before this helper existed, `begin_summarization_work` would reserve a
slot (state="running") for up to 2 hours via the reservation TTL. If
the workflow holding that reservation crashed mid-flight (provider
failure, soft-timeout, OOM, etc.) every retry within the TTL hit the
`already_queued` branch and bailed without doing any real work. Celery
`max_retries=2` was effectively unused for any failure inside the
workflow.

`release_summarization_reservation` flips the in-flight reservation to
`state="failed"`, which is NOT in `ACTIVE_RESERVATION_STATES`. The
next `begin_summarization_work` re-claims via the
`existing.status in {"draft", "archived"}` branch instead of bailing
with `already_queued`.

These tests pin: released reservation actually unblocks the next
`begin_summarization_work`, completed reservations are untouched, and
the helper is a no-op when nothing matches.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.models import Ecosystem, Summary
from modules.services.summary_dedupe_service import (
    begin_summarization_work,
    mark_summary_generation_completed,
    release_summarization_reservation,
    reserve_summarization_work,
)


@pytest.fixture
def db(db_session):
    """Alias to the shared SAVEPOINT-isolated session (tests/_db_isolation.py).

    The previous fixture (``SessionLocal() + try/yield/rollback``) silently
    leaked any rows that the test body committed — the rollback only
    affects the current transaction, and our tests explicitly commit.
    Confirmed live on 2026-05-23: this file's earlier runs left
    ``dedupe-rel-*`` ecosystems persistent in the dev DB, which the
    platform's degradation/comms loop then treated as live tenants.
    """
    return db_session


@pytest.fixture
def ecosystem(db):
    eco = Ecosystem(
        name=f"DedupeRel-{uuid4().hex[:6]}",
        slug=f"dedupe-rel-{uuid4().hex[:6]}",
        description="dedupe release test eco",
        is_active=True,
        settings={},
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    return eco


def _get_summary(db, subject_type: str, subject_id: int) -> Summary | None:
    return (
        db.query(Summary)
        .filter(
            Summary.subject_type == subject_type,
            Summary.subject_id == subject_id,
        )
        .first()
    )


def test_release_unblocks_subsequent_begin(db, ecosystem):
    """Reservation → release → second begin must succeed (the real bug
    PR closes: Celery retries were silently no-op'd by the dedup gate)."""
    claim1 = begin_summarization_work(
        db,
        subject_type="document",
        subject_id=1001,
        ecosystem_id=ecosystem.id,
        trigger_source="test_release_unblocks_first_call",
    )
    db.commit()
    assert claim1.should_queue, f"first reservation should succeed, got {claim1!r}"

    # Without releasing, the second begin would see state=running and bail:
    # let's verify that contract still holds (pinning the regression we're fixing).
    claim_blocked = begin_summarization_work(
        db,
        subject_type="document",
        subject_id=1001,
        ecosystem_id=ecosystem.id,
        trigger_source="test_release_unblocks_second_call_blocked",
    )
    db.commit()
    assert not claim_blocked.should_queue
    assert claim_blocked.status == "already_queued"

    # Release the in-flight reservation:
    released = release_summarization_reservation(
        db,
        subject_type="document",
        subject_id=1001,
        reason="simulated workflow failure",
    )
    db.commit()
    assert released is True, "should report releasing an active reservation"

    # Now a retry can re-claim:
    claim_retry = begin_summarization_work(
        db,
        subject_type="document",
        subject_id=1001,
        ecosystem_id=ecosystem.id,
        trigger_source="test_release_unblocks_retry",
    )
    db.commit()
    assert claim_retry.should_queue, (
        f"retry after release should succeed, got {claim_retry!r}"
    )
    assert claim_retry.status == "reserved"


def test_release_records_failure_reason_in_metadata(db, ecosystem):
    """The release helper persists the failure reason in
    `summarization_reservation.failure_reason` for operator forensics."""
    begin_summarization_work(
        db,
        subject_type="conversation",
        subject_id=2002,
        ecosystem_id=ecosystem.id,
        trigger_source="test_release_records_reason",
    )
    db.commit()

    release_summarization_reservation(
        db,
        subject_type="conversation",
        subject_id=2002,
        reason="provider circuit open after 3 retries",
    )
    db.commit()

    summary = _get_summary(db, "conversation", 2002)
    assert summary is not None
    reservation = (summary.extended_data or {}).get("summarization_reservation") or {}
    assert reservation.get("state") == "failed"
    assert reservation.get("failure_reason") == "provider circuit open after 3 retries"
    assert reservation.get("failed_at") is not None


def test_release_truncates_long_reason(db, ecosystem):
    """A pathological reason string doesn't blow past the column / payload."""
    begin_summarization_work(
        db,
        subject_type="document",
        subject_id=2010,
        ecosystem_id=ecosystem.id,
        trigger_source="test_release_truncates",
    )
    db.commit()

    long_reason = "X" * 5000
    release_summarization_reservation(
        db,
        subject_type="document",
        subject_id=2010,
        reason=long_reason,
    )
    db.commit()

    summary = _get_summary(db, "document", 2010)
    reservation = (summary.extended_data or {}).get("summarization_reservation") or {}
    assert len(reservation.get("failure_reason", "")) == 500


def test_release_leaves_completed_reservation_untouched(db, ecosystem):
    """Once a summary is completed, the reservation is in terminal state
    `completed`. The release helper must NOT downgrade that to failed —
    completed work is completed, not "failed but re-runnable"."""
    reservation = reserve_summarization_work(
        db,
        subject_type="document",
        subject_id=3003,
        ecosystem_id=ecosystem.id,
        trigger_source="test_release_no_op_on_completed",
    )
    db.commit()
    summary = db.query(Summary).get(reservation.summary_id)
    mark_summary_generation_completed(summary)
    db.commit()

    released = release_summarization_reservation(
        db,
        subject_type="document",
        subject_id=3003,
        reason="should be a no-op",
    )
    db.commit()
    assert released is False, "no-op expected when reservation is already terminal"

    summary_after = _get_summary(db, "document", 3003)
    reservation_after = (
        summary_after.extended_data or {}
    ).get("summarization_reservation") or {}
    assert reservation_after.get("state") == "completed"
    assert "failure_reason" not in reservation_after


def test_release_is_noop_when_no_summary_exists(db, ecosystem):
    """Releasing a (subject_type, subject_id) with no Summary row at all
    is a safe no-op — doesn't crash, doesn't create rows, returns False."""
    released = release_summarization_reservation(
        db,
        subject_type="document",
        subject_id=99_999_999,
        reason="nothing to release",
    )
    db.commit()
    assert released is False
    assert _get_summary(db, "document", 99_999_999) is None
