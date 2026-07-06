"""Unit tests for Osprey OutboxService (mocked DB)."""

from datetime import datetime, timezone, timedelta
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from modules.integrations.osprey.outbox_service import (
    OutboxService,
    MAX_ATTEMPTS,
    _next_attempt_at,
)


class TestNextAttemptAt:
    def test_first_retry_is_base(self):
        result = _next_attempt_at(0)
        assert isinstance(result, datetime)

    def test_exponential_backoff(self):
        t0 = _next_attempt_at(0)
        t1 = _next_attempt_at(1)
        t2 = _next_attempt_at(2)
        assert t1 > t0
        assert t2 > t1

    def test_capped_at_one_hour(self):
        now = datetime.now(timezone.utc)
        result = _next_attempt_at(20)
        assert (result - now).total_seconds() <= 3601


class TestOutboxServiceEnqueue:
    def _make_event(self):
        from modules.integrations.osprey.contracts import OspreyEventV1
        return OspreyEventV1(
            event_id="evt-1",
            occurred_at=datetime.now(timezone.utc),
            tenant={"ecosystem_id": 42},
            actor={"actor_type": "agent", "agent_id": 1},
            action={"type": "tool.call.completed"},
        )

    def test_enqueue_creates_row(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        svc = OutboxService(db)
        event = self._make_event()
        row = svc.enqueue(event)

        db.add.assert_called_once()
        db.flush.assert_called_once()

    def test_enqueue_skips_duplicate(self):
        existing = MagicMock()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing

        svc = OutboxService(db)
        event = self._make_event()
        result = svc.enqueue(event)

        assert result is existing
        db.add.assert_not_called()


class TestOutboxServiceMarkPublished:
    def test_mark_published(self):
        row = MagicMock()
        db = MagicMock()
        db.query.return_value.get.return_value = row

        svc = OutboxService(db)
        svc.mark_published(1)

        assert row.publish_status == "published"
        assert row.last_error is None
        db.flush.assert_called_once()


class TestOutboxServiceMarkFailed:
    def test_increments_and_schedules_retry(self):
        row = MagicMock()
        row.attempt_count = 0
        db = MagicMock()
        db.query.return_value.get.return_value = row

        svc = OutboxService(db)
        svc.mark_failed(1, "connection timeout")

        assert row.attempt_count == 1
        assert row.last_error == "connection timeout"
        assert row.next_attempt_at is not None
        db.flush.assert_called_once()

    def test_dead_letters_after_max_attempts(self):
        row = MagicMock()
        row.attempt_count = MAX_ATTEMPTS - 1
        db = MagicMock()
        db.query.return_value.get.return_value = row

        svc = OutboxService(db)
        svc.mark_failed(1, "persistent failure")

        assert row.publish_status == "dead_letter"
