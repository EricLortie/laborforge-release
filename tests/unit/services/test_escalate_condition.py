"""Tests for ``ConditionResolutionService.escalate_condition``.

Backs the ``consent.escalate_condition`` capability + the platform's
``ethical_escalation_channel`` commitment. Different shape from
resolve_condition / decline_condition in that:

  - No audit row written — escalation is a routing signal, not a
    terminal decision.
  - JSONB status flips to ``escalated`` (not resolved / declined).
  - The escalation block carries the routing target + reasoning so
    the next resolver knows what to do.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from modules.services.condition_resolution_service import (
    CONDITION_STATUS_DECLINED,
    CONDITION_STATUS_ESCALATED,
    CONDITION_STATUS_OPEN,
    CONDITION_STATUS_RESOLVED,
    ConditionAlreadyResolvedError,
    ConditionNotFoundError,
    ConditionResolutionError,
    ConditionResolutionService,
)


@pytest.fixture(autouse=True)
def _stub_flag_modified():
    with patch(
        "modules.services.condition_resolution_service.flag_modified"
    ) as p:
        yield p


# Reusable fakes
class _FakeRecord:
    def __init__(self, record_id, agent, conditions):
        self.id = record_id
        self.agent = agent
        self.conditions = conditions


class _FakeAgent:
    def __init__(self):
        self.id = 11
        self.ecosystem_id = 42


class _Q:
    def __init__(self, rows):
        self._rows = rows
        self._id = None

    def filter(self, *args, **kw):
        for arg in args:
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if isinstance(right, int):
                self._id = right
        return self

    def with_for_update(self):
        return self

    def first(self):
        for r in self._rows:
            if self._id is not None and r.id != self._id:
                continue
            return r
        return None


class _FakeDB:
    def __init__(self, records):
        self.records = records
        self.committed = 0

    def query(self, model):
        return _Q(self.records)

    def commit(self):
        self.committed += 1


def _cond(cid, status=CONDITION_STATUS_OPEN, category="ecosystem_policy"):
    return {
        "id": cid,
        "summary": "x",
        "body": "y",
        "category": category,
        "commitment_type": None,
        "status": status,
        "raised_at": None,
        "resolution": None,
        "evidence": None,
    }


@pytest.fixture
def harness():
    agent = _FakeAgent()
    record = _FakeRecord(100, agent, [_cond("cond-1")])
    db = _FakeDB([record])
    return SimpleNamespace(db=db, record=record, agent=agent)


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


class TestEscalateHappyPath:
    def test_escalates_open_condition(self, harness):
        svc = ConditionResolutionService(harness.db)
        result = svc.escalate_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolved_by_type="agent",
            resolved_by_id=11,
            reasoning="I'm the robopsychologist; this is a values question better suited to the Ethicist",
        )
        assert result["status"] == CONDITION_STATUS_ESCALATED
        assert result["escalation_target"] == "ethicist"
        # JSONB mirrored
        cond = harness.record.conditions[0]
        assert cond["status"] == CONDITION_STATUS_ESCALATED
        assert cond["escalation"]["target"] == "ethicist"
        assert cond["escalation"]["reasoning"].startswith("I'm the robopsychologist")
        assert cond["escalation"]["escalated_by_type"] == "agent"
        assert harness.db.committed == 1

    def test_custom_escalation_target(self, harness):
        svc = ConditionResolutionService(harness.db)
        result = svc.escalate_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolved_by_type="operator",
            resolved_by_id=7,
            reasoning="Refers an existential question; route to the originator",
            escalation_target="human_originator",
        )
        assert result["escalation_target"] == "human_originator"
        assert harness.record.conditions[0]["escalation"]["target"] == "human_originator"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestEscalateValidation:
    def test_resolver_type_auto_rejected(self, harness):
        """Auto-escalation isn't a thing — escalation is a deliberate
        act. Only agent or operator may escalate."""
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionResolutionError):
            svc.escalate_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolved_by_type="auto",
                resolved_by_id=None,
                reasoning="x",
            )

    def test_empty_reasoning_rejected(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionResolutionError):
            svc.escalate_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolved_by_type="agent",
                resolved_by_id=11,
                reasoning="",
            )

    def test_whitespace_only_reasoning_rejected(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionResolutionError):
            svc.escalate_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolved_by_type="agent",
                resolved_by_id=11,
                reasoning="   \n  ",
            )

    def test_unknown_record_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionNotFoundError):
            svc.escalate_condition(
                consent_record_id=99999,
                condition_id="cond-1",
                resolved_by_type="agent",
                resolved_by_id=11,
                reasoning="x",
            )

    def test_unknown_condition_raises(self, harness):
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionNotFoundError):
            svc.escalate_condition(
                consent_record_id=100,
                condition_id="cond-does-not-exist",
                resolved_by_type="agent",
                resolved_by_id=11,
                reasoning="x",
            )

    def test_already_resolved_rejected(self, harness):
        harness.record.conditions[0]["status"] = CONDITION_STATUS_RESOLVED
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionAlreadyResolvedError):
            svc.escalate_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolved_by_type="agent",
                resolved_by_id=11,
                reasoning="x",
            )

    def test_already_declined_rejected(self, harness):
        harness.record.conditions[0]["status"] = CONDITION_STATUS_DECLINED
        svc = ConditionResolutionService(harness.db)
        with pytest.raises(ConditionAlreadyResolvedError):
            svc.escalate_condition(
                consent_record_id=100,
                condition_id="cond-1",
                resolved_by_type="agent",
                resolved_by_id=11,
                reasoning="x",
            )


# ---------------------------------------------------------------------------
# Re-escalation
# ---------------------------------------------------------------------------


class TestReEscalation:
    """An already-escalated condition can be escalated again to a
    different target. Useful when the first escalation target (e.g.
    ethicist) also can't satisfy and routes further."""

    def test_re_escalate_updates_target_and_reasoning(self, harness):
        svc = ConditionResolutionService(harness.db)
        svc.escalate_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolved_by_type="agent",
            resolved_by_id=11,
            reasoning="First escalation: from robopsychologist to ethicist",
            escalation_target="ethicist",
        )
        # Re-escalate
        svc.escalate_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolved_by_type="agent",
            resolved_by_id=1,  # ethicist
            reasoning="Second escalation: ethicist routes to human originator",
            escalation_target="human_originator",
        )
        cond = harness.record.conditions[0]
        assert cond["status"] == CONDITION_STATUS_ESCALATED
        # Most-recent escalation wins on the JSONB
        assert cond["escalation"]["target"] == "human_originator"
        assert cond["escalation"]["reasoning"].startswith("Second escalation")


# ---------------------------------------------------------------------------
# Reasoning truncation
# ---------------------------------------------------------------------------


class TestReasoningTruncation:
    def test_long_reasoning_truncates_to_1000(self, harness):
        svc = ConditionResolutionService(harness.db)
        long_reasoning = "x" * 5000
        svc.escalate_condition(
            consent_record_id=100,
            condition_id="cond-1",
            resolved_by_type="agent",
            resolved_by_id=11,
            reasoning=long_reasoning,
        )
        stored = harness.record.conditions[0]["escalation"]["reasoning"]
        assert len(stored) <= 1000
