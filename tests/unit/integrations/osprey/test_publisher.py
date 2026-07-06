"""Unit tests for Osprey publisher."""

from unittest.mock import MagicMock, patch

from modules.integrations.osprey.publisher import Publisher, InternalTransportAdapter


class TestInternalTransportAdapter:
    def test_send_returns_true(self):
        adapter = InternalTransportAdapter()
        assert adapter.send({"test": True}) is True

    def test_healthy(self):
        adapter = InternalTransportAdapter()
        assert adapter.healthy() is True


class TestPublisher:
    def test_flush_empty(self):
        db = MagicMock()
        outbox_svc = MagicMock()
        outbox_svc.get_pending.return_value = []

        with patch("modules.integrations.osprey.publisher.OutboxService", return_value=outbox_svc):
            pub = Publisher(db)
            pub.outbox = outbox_svc
            result = pub.flush()

        assert result["total"] == 0
        assert result["published"] == 0

    def test_flush_publishes_pending(self):
        db = MagicMock()
        row = MagicMock()
        row.id = 1
        row.event_id = "evt-1"
        row.payload = {"key": "val"}
        outbox_svc = MagicMock()
        outbox_svc.get_pending.return_value = [row]

        pub = Publisher(db)
        pub.outbox = outbox_svc
        result = pub.flush()

        assert result["published"] == 1
        outbox_svc.mark_published.assert_called_once_with(1)

    def test_flush_handles_transport_failure(self):
        db = MagicMock()
        row = MagicMock()
        row.id = 1
        row.event_id = "evt-1"
        row.payload = {"key": "val"}
        outbox_svc = MagicMock()
        outbox_svc.get_pending.return_value = [row]

        failing_transport = MagicMock()
        failing_transport.send.side_effect = ConnectionError("down")

        pub = Publisher(db, transport=failing_transport)
        pub.outbox = outbox_svc
        result = pub.flush()

        assert result["failed"] == 1
        outbox_svc.mark_failed.assert_called_once()

    def test_is_healthy(self):
        db = MagicMock()
        pub = Publisher(db)
        assert pub.is_healthy() is True
