"""Unit tests for Osprey contract validation."""

import pytest
from datetime import datetime, timezone

from modules.integrations.osprey.contracts import (
    EventAction,
    EventActor,
    EventTenant,
    OspreyEventV1,
    OspreyVerdictV1,
    VerdictDecision,
    VerdictEffect,
    VerdictExplanation,
    VerdictTenant,
    VALID_OUTCOMES,
)


# ---------------------------------------------------------------------------
# OspreyEventV1
# ---------------------------------------------------------------------------

def _minimal_event(**overrides) -> dict:
    base = {
        "event_id": "abc123",
        "occurred_at": datetime.now(timezone.utc),
        "tenant": {"ecosystem_id": 1},
        "actor": {"actor_type": "agent", "agent_id": 10},
        "action": {"type": "tool.call.completed"},
    }
    base.update(overrides)
    return base


class TestOspreyEventV1:
    def test_valid_minimal(self):
        ev = OspreyEventV1(**_minimal_event())
        assert ev.schema_version == "osprey_event_v1"
        assert ev.event_id == "abc123"
        assert ev.tenant.ecosystem_id == 1

    def test_empty_event_id_rejected(self):
        with pytest.raises(Exception):
            OspreyEventV1(**_minimal_event(event_id=""))

    def test_whitespace_event_id_rejected(self):
        with pytest.raises(Exception):
            OspreyEventV1(**_minimal_event(event_id="   "))

    def test_wrong_schema_version_rejected(self):
        with pytest.raises(Exception):
            OspreyEventV1(**_minimal_event(schema_version="v2"))

    def test_payload_defaults_to_empty_dict(self):
        ev = OspreyEventV1(**_minimal_event())
        assert ev.payload == {}

    def test_full_event(self):
        ev = OspreyEventV1(**_minimal_event(
            correlation_id="corr-1",
            payload={"key": "value"},
        ))
        assert ev.correlation_id == "corr-1"
        assert ev.payload == {"key": "value"}

    def test_serialization_roundtrip(self):
        ev = OspreyEventV1(**_minimal_event())
        data = ev.model_dump(mode="json")
        ev2 = OspreyEventV1(**data)
        assert ev2.event_id == ev.event_id


# ---------------------------------------------------------------------------
# OspreyVerdictV1
# ---------------------------------------------------------------------------

def _minimal_verdict(**overrides) -> dict:
    base = {
        "verdict_id": "v-1",
        "event_id": "e-1",
        "decided_at": datetime.now(timezone.utc),
        "tenant": {"ecosystem_id": 1},
        "decision": {"outcome": "allow"},
    }
    base.update(overrides)
    return base


class TestOspreyVerdictV1:
    def test_valid_minimal(self):
        v = OspreyVerdictV1(**_minimal_verdict())
        assert v.decision.outcome == "allow"

    def test_all_valid_outcomes(self):
        for outcome in VALID_OUTCOMES:
            v = OspreyVerdictV1(**_minimal_verdict(decision={"outcome": outcome}))
            assert v.decision.outcome == outcome

    def test_invalid_outcome_rejected(self):
        with pytest.raises(Exception):
            OspreyVerdictV1(**_minimal_verdict(decision={"outcome": "destroy"}))

    def test_empty_verdict_id_rejected(self):
        with pytest.raises(Exception):
            OspreyVerdictV1(**_minimal_verdict(verdict_id=""))

    def test_empty_event_id_rejected(self):
        with pytest.raises(Exception):
            OspreyVerdictV1(**_minimal_verdict(event_id=""))

    def test_wrong_schema_version_rejected(self):
        with pytest.raises(Exception):
            OspreyVerdictV1(**_minimal_verdict(schema_version="wrong"))

    def test_confidence_range(self):
        v = OspreyVerdictV1(**_minimal_verdict(decision={"outcome": "allow", "confidence": 0.5}))
        assert v.decision.confidence == 0.5

    def test_confidence_out_of_range(self):
        with pytest.raises(Exception):
            OspreyVerdictV1(**_minimal_verdict(decision={"outcome": "allow", "confidence": 1.5}))

    def test_effects_and_explanations(self):
        v = OspreyVerdictV1(**_minimal_verdict(
            effects=[{"effect_type": "label_add", "target_type": "agent", "target_id": "121", "params": {"label": "safe"}}],
            explanations={"rule_hits": ["rule_1"], "reason": "Approved"},
        ))
        assert len(v.effects) == 1
        assert v.explanations.rule_hits == ["rule_1"]

    def test_serialization_roundtrip(self):
        v = OspreyVerdictV1(**_minimal_verdict())
        data = v.model_dump(mode="json")
        v2 = OspreyVerdictV1(**data)
        assert v2.verdict_id == v.verdict_id
