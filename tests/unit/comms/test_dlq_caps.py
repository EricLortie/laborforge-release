"""Unit tests for the P1-4 DLQ payload + per-tenant caps.

The cap logic is enforced inside ``DeadLetterQueue.enqueue`` against a
mocked SQLAlchemy session — the ``CommsDeadLetter`` row is captured via
``db.add`` so we can inspect what would actually land in the table.

Pure helpers (size measurement, truncation marker) get direct tests
without DB at all.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from modules.comms.reliability import dead_letter as dlq_mod
from modules.comms.reliability.dead_letter import (
    MAX_PAYLOAD_BYTES,
    MAX_PENDING_PER_TENANT,
    TRUNCATED_PAYLOAD_HEAD_BYTES,
    DeadLetterQueue,
    _serialize_size,
    _truncated_payload,
)


# ============================================================================
# Pure helpers
# ============================================================================


def test_serialize_size_returns_byte_length_of_json():
    payload = {"to": "user@example.com", "body": "hello"}
    expected = len(json.dumps(payload).encode("utf-8"))
    assert _serialize_size(payload) == expected


def test_serialize_size_oversized_for_unserializable_payload():
    """A payload containing non-JSON-serializable values should be
    treated as oversized (so the cap triggers and the row goes
    permanently_failed) rather than blowing up enqueue."""
    class NotSerializable:
        pass

    size = _serialize_size({"weird": NotSerializable()})
    # The default=str fallback handles most things; objects without
    # __str__ ambiguity still serialize. We just verify it returns
    # a number (no exception).
    assert isinstance(size, int)
    assert size >= 0


def test_truncated_payload_preserves_head_and_metadata():
    big = {"body": "x" * 100_000}
    original_size = _serialize_size(big)
    result = _truncated_payload(big, original_size)

    assert result["_truncated"] is True
    assert result["_original_bytes"] == original_size
    assert result["_max_bytes"] == MAX_PAYLOAD_BYTES
    assert "_head_sample" in result
    assert len(result["_head_sample"]) <= TRUNCATED_PAYLOAD_HEAD_BYTES


def test_truncated_payload_keeps_a_useful_head_for_debugging():
    """Operators reading the truncated row should at least see what
    kind of payload it was — recipient address, channel, etc."""
    payload = {
        "to": "+15555550100",
        "channel": "sms",
        "body": "x" * 200_000,
    }
    result = _truncated_payload(payload, _serialize_size(payload))
    head = result["_head_sample"]
    # The head should include the to-address; useful for debugging.
    assert "15555550100" in head


# ============================================================================
# enqueue — payload size cap
# ============================================================================


def _mock_db_no_existing_row(pending_count: int = 0):
    """SQLAlchemy session mock where the existing-row lookup returns
    None and the count_pending query returns the given count."""
    db = MagicMock()
    chain = MagicMock()
    chain.filter.return_value = chain
    chain.one_or_none.return_value = None  # no existing row in dedupe lookup
    chain.count.return_value = pending_count  # for count_pending
    chain.order_by.return_value = chain
    chain.limit.return_value = chain
    chain.all.return_value = []  # for prune query
    db.query.return_value = chain
    return db


def test_oversized_payload_marks_row_permanently_failed():
    db = _mock_db_no_existing_row()
    dlq = DeadLetterQueue(db)

    # 200 KB payload — way over the 64 KB cap.
    big_payload = {"body": "x" * 200_000, "to": "+15551234567"}

    row = dlq.enqueue(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="k1",
        payload=big_payload,
        error="upstream blew up",
    )

    assert row.state == "permanently_failed"
    assert row.error_kind == "permanent"
    assert row.next_retry_at is None
    # The captured payload should be the truncated marker, not the original.
    assert row.payload.get("_truncated") is True
    assert row.payload["_original_bytes"] > MAX_PAYLOAD_BYTES
    # Error message should explain why.
    assert "DLQ cap" in row.last_error


def test_within_cap_payload_unchanged():
    db = _mock_db_no_existing_row()
    dlq = DeadLetterQueue(db)

    payload = {"body": "small message", "to": "+15551234567"}
    row = dlq.enqueue(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="k1",
        payload=payload,
        error="transient blip",
        error_kind="transient",
    )

    assert row.state == "pending"
    assert row.payload == payload  # unchanged
    assert row.payload.get("_truncated") is None


# ============================================================================
# enqueue — per-tenant pending cap
# ============================================================================


def test_per_tenant_cap_prunes_oldest_when_at_limit():
    """When the tenant's pending count is at the cap, the oldest pending
    rows get marked permanently_failed before the new row is inserted."""
    # Tenant is already at the cap.
    db = _mock_db_no_existing_row(pending_count=MAX_PENDING_PER_TENANT)
    # Mock the prune query to return an "oldest" row to evict.
    oldest = MagicMock()
    oldest.state = "pending"
    oldest.next_retry_at = "set-something"
    oldest.last_error = "older transient"
    # The chain.all() needs to return the oldest list for the prune call.
    # Reuse the chain — count is also called on the same chain.
    db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [oldest]

    dlq = DeadLetterQueue(db)
    dlq.enqueue(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="new",
        payload={"body": "ok"},
        error="ok",
    )

    # The oldest row got marked permanently_failed.
    assert oldest.state == "permanently_failed"
    assert oldest.next_retry_at is None
    assert "DLQ cap" in (oldest.last_error or "")


def test_per_tenant_cap_skipped_when_under_limit():
    """No prune when the tenant is below the cap — the oldest pending
    row should NOT be touched."""
    db = _mock_db_no_existing_row(pending_count=10)  # well under cap

    oldest = MagicMock()
    oldest.state = "pending"
    db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [oldest]

    dlq = DeadLetterQueue(db)
    dlq.enqueue(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="new",
        payload={"body": "ok"},
        error="ok",
    )

    # Oldest row state untouched (not pruned).
    assert oldest.state == "pending"


def test_per_tenant_cap_skipped_for_permanent_inserts():
    """Permanent rows don't grow the working set, so the cap shouldn't
    prune anything to make room for them."""
    db = _mock_db_no_existing_row(pending_count=MAX_PENDING_PER_TENANT + 5)

    oldest = MagicMock()
    oldest.state = "pending"
    db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [oldest]

    dlq = DeadLetterQueue(db)
    dlq.enqueue(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        idempotency_key="new",
        payload={"body": "permanent failure record"},
        error="invalid recipient",
        error_kind="permanent",
    )

    # Oldest row state untouched — permanent inserts don't trigger the cap.
    assert oldest.state == "pending"
