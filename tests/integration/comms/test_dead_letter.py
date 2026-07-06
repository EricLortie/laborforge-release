"""Integration tests for the DLQ — exercises the real Postgres table.

These rely on the schema-isolated database session set up by
``tests/conftest.py`` and the ``test_ecosystem`` fixture from
``tests/integration/conftest.py``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from modules.comms.reliability import DeadLetterQueue
from modules.models import CommsDeadLetter


@pytest.fixture
def dlq(database_session):
    return DeadLetterQueue(database_session)


@pytest.fixture(autouse=True)
def _cleanup_after(database_session, test_ecosystem):
    """Wipe DLQ rows for the test ecosystem between tests."""
    yield
    database_session.query(CommsDeadLetter).filter(
        CommsDeadLetter.ecosystem_id == test_ecosystem.id
    ).delete(synchronize_session=False)
    database_session.commit()


def _ikey() -> str:
    return f"test-{uuid.uuid4().hex[:12]}"


def test_enqueue_creates_pending_row(database_session, dlq, test_ecosystem):
    row = dlq.enqueue(
        ecosystem_id=test_ecosystem.id,
        channel="email",
        provider_name="sendgrid",
        idempotency_key=_ikey(),
        payload={"to": "x@example.com"},
        error="503 from provider",
        error_kind="transient",
    )
    database_session.commit()

    refreshed = database_session.get(CommsDeadLetter, row.id)
    assert refreshed.state == "pending"
    assert refreshed.retry_count == 0
    assert refreshed.next_retry_at is not None
    assert refreshed.payload == {"to": "x@example.com"}


def test_enqueue_permanent_skips_retry(database_session, dlq, test_ecosystem):
    row = dlq.enqueue(
        ecosystem_id=test_ecosystem.id,
        channel="sms",
        provider_name="twilio",
        idempotency_key=_ikey(),
        payload={"to": "+15555550100"},
        error="invalid number",
        error_kind="permanent",
    )
    database_session.commit()
    assert row.state == "permanently_failed"
    assert row.next_retry_at is None


def test_idempotency_key_dedupes(database_session, dlq, test_ecosystem):
    key = _ikey()
    a = dlq.enqueue(
        ecosystem_id=test_ecosystem.id, channel="email", provider_name="sendgrid",
        idempotency_key=key, payload={"v": 1}, error="first",
    )
    database_session.commit()

    b = dlq.enqueue(
        ecosystem_id=test_ecosystem.id, channel="email", provider_name="sendgrid",
        idempotency_key=key, payload={"v": 2}, error="second",
    )
    database_session.commit()

    assert a.id == b.id  # same row, updated in place
    refreshed = database_session.get(CommsDeadLetter, a.id)
    assert refreshed.last_error == "second"
    assert refreshed.payload == {"v": 2}
    assert refreshed.retry_count == 1  # bumped on second enqueue


def test_claim_due_only_returns_ripe_pending(database_session, dlq, test_ecosystem):
    # Ripe entry — backdate next_retry_at.
    ripe = dlq.enqueue(
        ecosystem_id=test_ecosystem.id, channel="email", provider_name="sendgrid",
        idempotency_key=_ikey(), payload={}, error="x",
    )
    ripe.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    database_session.commit()

    # Future entry.
    future = dlq.enqueue(
        ecosystem_id=test_ecosystem.id, channel="email", provider_name="sendgrid",
        idempotency_key=_ikey(), payload={}, error="x",
    )
    future.next_retry_at = datetime.now(timezone.utc) + timedelta(hours=1)
    database_session.commit()

    # Resolved entry — never claimed even if next_retry_at is past.
    resolved = dlq.enqueue(
        ecosystem_id=test_ecosystem.id, channel="email", provider_name="sendgrid",
        idempotency_key=_ikey(), payload={}, error="x",
    )
    resolved.state = "resolved"
    resolved.next_retry_at = datetime.now(timezone.utc) - timedelta(hours=1)
    database_session.commit()

    claims = dlq.claim_due()
    claimed_ids = {c.id for c in claims}
    assert ripe.id in claimed_ids
    assert future.id not in claimed_ids
    assert resolved.id not in claimed_ids


def test_full_lifecycle_resolved(database_session, dlq, test_ecosystem):
    row = dlq.enqueue(
        ecosystem_id=test_ecosystem.id, channel="email", provider_name="sendgrid",
        idempotency_key=_ikey(), payload={"to": "x"}, error="oops",
    )
    row.next_retry_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    database_session.commit()

    [entry] = dlq.claim_due()
    dlq.mark_retrying(entry.id)
    database_session.commit()
    dlq.mark_resolved(entry.id)
    database_session.commit()

    refreshed = database_session.get(CommsDeadLetter, row.id)
    assert refreshed.state == "resolved"
    assert refreshed.resolved_at is not None
    assert refreshed.last_error is None


def test_reschedule_after_failure_until_exhaustion(database_session, dlq, test_ecosystem):
    row = dlq.enqueue(
        ecosystem_id=test_ecosystem.id, channel="email", provider_name="sendgrid",
        idempotency_key=_ikey(), payload={}, error="oops",
        max_retries=2,
    )
    database_session.commit()

    # Two reschedules → exhausts max_retries=2 → permanently_failed.
    dlq.reschedule_after_failure(row.id, "still failing")
    database_session.commit()
    dlq.reschedule_after_failure(row.id, "still failing")
    database_session.commit()

    refreshed = database_session.get(CommsDeadLetter, row.id)
    assert refreshed.state == "permanently_failed"
    assert refreshed.retry_count == 2
    assert refreshed.next_retry_at is None
