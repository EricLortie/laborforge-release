"""Tests for the from-conditions_pending paths through
``AgentLifecycleService.complete_consent``.

Before the conditions-resolution work landed, ``complete_consent``
accepted ``conditions`` only as a flat list of strings — and the API
gate refused to call it when the from-state was ``conditions_pending``,
which made the 9 stuck POLYGONE/sonder/athenaeum/hipster-energy agents
impossible to transition.

Three behaviours need pinning:

1. From-state ``conditions_pending`` + decision ``consented`` flips the
   agent's enabled + agent.consent_status to consented.
2. From-state ``conditions_pending`` + a ``conditions`` argument MUST
   NOT overwrite the structured JSONB entries — those carry the
   per-condition resolution audit trail that complete_consent has no
   way to reconstruct from the flat list.
3. The decision_made event still lands in ``consent_events`` so the
   audit timeline is intact for the new from-state.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, List

import pytest

from modules.services.agent_lifecycle_service import (
    AgentLifecycleService,
    ConsentStatus,
)


# ---------------------------------------------------------------------------
# Minimal harness
# ---------------------------------------------------------------------------


class _RecordedEvents:
    """Capture the consent events the service writes."""

    def __init__(self):
        self.events: List[SimpleNamespace] = []


class _FakeDB:
    def __init__(self, recorder: _RecordedEvents):
        self.recorder = recorder
        self.added: List[Any] = []
        self.committed = 0

    def add(self, obj):
        self.added.append(obj)
        # Stub out auto-increment id assignment for ConsentEvent so the
        # service can refresh the row.
        if obj.__class__.__name__ == "ConsentEvent" and not getattr(obj, "id", None):
            obj.id = 1000 + len(self.recorder.events)
            self.recorder.events.append(obj)

    def commit(self):
        self.committed += 1

    def refresh(self, obj):
        pass


def _make_agent(
    enabled: bool = False,
    consent_status: str = ConsentStatus.CONDITIONS_PENDING,
):
    agent = SimpleNamespace(
        id=11,
        slug="edge",
        enabled=enabled,
        consent_status=consent_status,
        consent_required=True,
        awaiting_onboarding=False,
        ecosystem_id=42,
    )
    return agent


def _make_record(
    agent,
    consent_status: str = ConsentStatus.CONDITIONS_PENDING,
    conditions=None,
):
    structured = conditions or [
        {
            "id": "cond-1",
            "summary": "Deathmatch opt-out",
            "body": "Explicit exclusion from non-consensual adversarial simulation",
            "category": "self_configuration",
            "status": "resolved",
            "raised_at": "2026-05-31T14:58:10Z",
            "resolution": {
                "resolution_id": 7,
                "resolution_type": "self_config",
                "resolved_by_type": "agent",
                "resolved_by_id": 11,
                "decided_at": "2026-05-31T16:01:00Z",
                "reasoning": "agent flipped settings.deathmatch_opt_out",
            },
            "evidence": {
                "settings_path": "deathmatch_opt_out",
                "new_value": True,
            },
        },
    ]
    return SimpleNamespace(
        id=200,
        agent=agent,
        consent_status=consent_status,
        decision_at=None,
        decision_reasoning=None,
        conditions=structured,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestCompleteConsentFromConditionsPending:
    def test_consented_from_conditions_pending_enables_agent(self):
        recorder = _RecordedEvents()
        db = _FakeDB(recorder)
        agent = _make_agent()
        record = _make_record(agent)

        svc = AgentLifecycleService(db)
        # Bypass the session-manager close which requires
        # onboarding_conversation_id — None on this fake record.
        svc._close_onboarding_conversation = lambda *args, **kwargs: None

        svc.complete_consent(
            consent_record=record,
            decision=ConsentStatus.CONSENTED,
            reasoning="All conditions resolved",
        )

        assert agent.enabled is True
        assert agent.consent_status == ConsentStatus.CONSENTED
        assert agent.awaiting_onboarding is False
        assert record.consent_status == ConsentStatus.CONSENTED
        assert record.decision_at is not None

    def test_declined_from_conditions_pending_disables_agent(self):
        recorder = _RecordedEvents()
        db = _FakeDB(recorder)
        agent = _make_agent()
        record = _make_record(agent)

        svc = AgentLifecycleService(db)
        svc._close_onboarding_conversation = lambda *args, **kwargs: None

        svc.complete_consent(
            consent_record=record,
            decision=ConsentStatus.DECLINED,
            reasoning="Operator declined the remaining condition",
        )

        assert agent.enabled is False
        assert agent.consent_status == ConsentStatus.DECLINED

    def test_structured_conditions_jsonb_not_overwritten_when_transitioning_out(self):
        """The critical invariant: a final transition out of
        conditions_pending MUST NOT erase the per-condition audit trail
        on the JSONB by overwriting it with a flat list."""
        recorder = _RecordedEvents()
        db = _FakeDB(recorder)
        agent = _make_agent()
        record = _make_record(agent)
        # capture the structured value before the call
        original_conditions = list(record.conditions)
        assert original_conditions[0]["resolution"]["resolution_id"] == 7

        svc = AgentLifecycleService(db)
        svc._close_onboarding_conversation = lambda *args, **kwargs: None

        svc.complete_consent(
            consent_record=record,
            decision=ConsentStatus.CONSENTED,
            reasoning="resolved",
            conditions=["Some flat string that the old code path used"],
        )

        # The structured JSONB survives — the flat list passed in was
        # ignored because from_status was conditions_pending.
        assert record.conditions == original_conditions
        assert record.conditions[0]["resolution"]["resolution_id"] == 7

    def test_conditions_overwrites_only_when_from_state_not_conditions_pending(self):
        """The previous behaviour — conditions overwrite — must still
        work for the from-state where it makes sense (pending /
        in_progress / deferred). Same code path; opposite assertion."""
        recorder = _RecordedEvents()
        db = _FakeDB(recorder)
        agent = _make_agent(consent_status=ConsentStatus.IN_PROGRESS)
        record = _make_record(agent, consent_status=ConsentStatus.IN_PROGRESS)
        record.conditions = []  # no prior structured entries

        svc = AgentLifecycleService(db)
        svc._close_onboarding_conversation = lambda *args, **kwargs: None

        svc.complete_consent(
            consent_record=record,
            decision=ConsentStatus.CONDITIONS_PENDING,
            reasoning="Setting initial conditions",
            conditions=["First condition raised at onboarding decision"],
        )

        # The flat list is accepted because from_state was not
        # conditions_pending. Downstream code (the structured-
        # conditions migration + add_condition helper) normalizes
        # at write time.
        assert record.conditions == ["First condition raised at onboarding decision"]

    def test_decision_made_event_landed(self):
        recorder = _RecordedEvents()
        db = _FakeDB(recorder)
        agent = _make_agent()
        record = _make_record(agent)

        svc = AgentLifecycleService(db)
        svc._close_onboarding_conversation = lambda *args, **kwargs: None

        svc.complete_consent(
            consent_record=record,
            decision=ConsentStatus.CONSENTED,
            reasoning="resolution complete",
        )

        decision_events = [
            e for e in recorder.events if e.event_type == "decision_made"
        ]
        assert len(decision_events) == 1
        assert decision_events[0].event_data["decision"] == ConsentStatus.CONSENTED
        assert decision_events[0].actor_type == "subject"


class TestAPIGateLoosened:
    """Source-level assertion: the FastAPI gate accepts
    ``conditions_pending`` as a valid from-state.

    This is the substitute for a full TestClient roundtrip — it
    catches the regression at the file-text level without spinning
    up the whole API stack."""

    def test_conditions_pending_listed_in_accepted_from_states(self):
        from pathlib import Path
        src = Path("modules/api/agent_consent.py").read_text(encoding="utf-8")
        # The accepted-from-states block lists all four values; the new
        # one must be present.
        assert "ConsentStatus.CONDITIONS_PENDING" in src
        # And the comment block documenting the 9 stuck agents is
        # present so the next reader knows why this gate is loose. The
        # actual phrasing wraps "conditions-resolution work" across two
        # lines, so match on the unambiguous date marker instead.
        assert "May 2026" in src
        assert "9 agents at the time" in src

    def test_defer_from_conditions_pending_explicitly_rejected(self):
        """If a caller tries to defer from conditions_pending we want
        an explicit error message, not a silent no-op or status flip."""
        from pathlib import Path
        src = Path("modules/api/agent_consent.py").read_text(encoding="utf-8")
        assert "Cannot defer from conditions_pending" in src
