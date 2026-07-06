"""Unit tests for Osprey verdict consumer."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from modules.integrations.osprey.consumer import Consumer


def _make_raw_verdict(**overrides) -> dict:
    base = {
        "schema_version": "osprey_verdict_v1",
        "verdict_id": "v-1",
        "event_id": "e-1",
        "decided_at": datetime.now(timezone.utc).isoformat(),
        "tenant": {"ecosystem_id": 42},
        "decision": {"outcome": "allow"},
    }
    base.update(overrides)
    return base


class TestConsumerIngest:
    def test_rejects_invalid_schema(self):
        db = MagicMock()
        consumer = Consumer(db)
        row, error = consumer.ingest({"bad": "data"})
        assert row is None
        assert "Schema validation" in error

    def test_rejects_missing_lineage(self):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        db.query.return_value.filter.return_value.count.return_value = 0

        consumer = Consumer(db)
        row, error = consumer.ingest(_make_raw_verdict())
        assert error is not None
        assert "not found in outbox" in error

    def test_rejects_ecosystem_mismatch(self):
        db = MagicMock()
        outbox_row = MagicMock()
        outbox_row.ecosystem_id = 99

        def mock_filter(*args, **kwargs):
            result = MagicMock()
            result.first.return_value = outbox_row
            result.count.return_value = 0
            return result

        db.query.return_value.filter = mock_filter

        consumer = Consumer(db)
        row, error = consumer.ingest(_make_raw_verdict(tenant={"ecosystem_id": 42}))
        assert error is not None
        assert "mismatch" in error.lower()

    def test_deduplicates_verdict(self):
        db = MagicMock()
        outbox_row = MagicMock()
        outbox_row.ecosystem_id = 42
        existing_verdict = MagicMock()

        call_count = [0]

        def mock_filter(*args, **kwargs):
            call_count[0] += 1
            result = MagicMock()
            if call_count[0] == 1:
                result.first.return_value = outbox_row
            elif call_count[0] == 2:
                result.count.return_value = 1
            elif call_count[0] == 3:
                result.first.return_value = existing_verdict
            return result

        db.query.return_value.filter = mock_filter

        consumer = Consumer(db)
        row, error = consumer.ingest(_make_raw_verdict())
        assert error is None
        assert row is existing_verdict

    def test_persists_valid_verdict(self):
        db = MagicMock()
        outbox_row = MagicMock()
        outbox_row.ecosystem_id = 42

        call_count = [0]

        def mock_filter(*args, **kwargs):
            call_count[0] += 1
            result = MagicMock()
            if call_count[0] == 1:
                result.first.return_value = outbox_row
            elif call_count[0] == 2:
                result.count.return_value = 0
            return result

        db.query.return_value.filter = mock_filter

        consumer = Consumer(db)
        row, error = consumer.ingest(_make_raw_verdict())
        assert error is None
        db.add.assert_called_once()
        db.flush.assert_called_once()
