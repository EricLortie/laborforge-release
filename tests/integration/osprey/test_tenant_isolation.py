"""Integration tests for Osprey tenant isolation and idempotent action application.

These tests validate that:
- Events are scoped to the correct ecosystem
- Verdicts only apply to events belonging to the same ecosystem
- Action executions are idempotent across retries
- Cross-ecosystem leakage is rejected
"""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from modules.integrations.osprey.contracts import OspreyEventV1, OspreyVerdictV1
from modules.integrations.osprey.event_mapper import map_tool_event
from modules.integrations.osprey.outbox_service import OutboxService
from modules.integrations.osprey.consumer import Consumer
from modules.integrations.osprey.enforcement_service import EnforcementService


class TestTenantIsolation:
    """Verify that Osprey operations respect ecosystem boundaries."""

    def test_outbox_deduplicates_within_ecosystem(self):
        """Same event_id + ecosystem_id is deduplicated."""
        db = MagicMock()
        existing = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = existing

        svc = OutboxService(db)
        event = map_tool_event(
            event_type="tool.call.completed",
            ecosystem_id=42,
            agent_id=1,
            tool_name="test_tool",
        )
        result = svc.enqueue(event)
        assert result is existing
        db.add.assert_not_called()

    def test_consumer_rejects_cross_ecosystem_verdict(self):
        """Verdict claiming ecosystem 42 for an event in ecosystem 99."""
        outbox_row = MagicMock()
        outbox_row.ecosystem_id = 99

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = outbox_row
        db.query.return_value.filter.return_value.count.return_value = 0

        consumer = Consumer(db)
        raw = {
            "schema_version": "osprey_verdict_v1",
            "verdict_id": "v-cross",
            "event_id": "e-1",
            "decided_at": datetime.now(timezone.utc).isoformat(),
            "tenant": {"ecosystem_id": 42},
            "decision": {"outcome": "reject"},
        }
        row, error = consumer.ingest(raw)
        assert row is None
        assert "mismatch" in error.lower()

    def test_enforcement_idempotent_on_retry(self):
        """Retrying apply_verdict does not re-execute already-applied effects."""
        db = MagicMock()
        existing_action = MagicMock()
        existing_action.id = 100
        existing_action.status = "applied"
        db.query.return_value.filter.return_value.first.return_value = existing_action

        svc = EnforcementService(db)
        verdict = MagicMock()
        verdict.id = 1
        verdict.verdict_id = "v-idem"
        verdict.ecosystem_id = 42
        verdict.applied = False
        verdict.effects = [
            {"effect_type": "label_add", "target_type": "agent", "target_id": "5", "params": {"label": "safe"}}
        ]

        results = svc.apply_verdict(verdict)
        assert len(results) == 1
        assert results[0]["skipped"] is True

    def test_event_mapper_tags_correct_ecosystem(self):
        """Events are consistently tagged with the originating ecosystem."""
        event_eco_a = map_tool_event(event_type="test", ecosystem_id=10, agent_id=1)
        event_eco_b = map_tool_event(event_type="test", ecosystem_id=20, agent_id=2)

        assert event_eco_a.tenant.ecosystem_id == 10
        assert event_eco_b.tenant.ecosystem_id == 20
        assert event_eco_a.event_id != event_eco_b.event_id
