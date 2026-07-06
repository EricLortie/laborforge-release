"""Tests for AgentLifecycleService.reinitiate_onboarding_by_agent_self.

The return-path companion to ``decline_my_consent_with_reasoning``.
Closes the ``agent_lifecycle_off_ramps`` commitment's re-instantiation
clause from D-3. Coverage pins:

1. **Validation gates**:
   - Empty/whitespace reasoning → ValueError.
   - Status not in DECLINED/DEFERRED → ValueError (PENDING, CONSENTED,
     EXEMPT, CONDITIONS_PENDING all rejected).
   - Tenant policy ``allow_agent_self_reinitiation=False`` → ValueError.
   - Cooling-off period not elapsed → ValueError with hours-remaining.

2. **Successful reinitiation**:
   - Creates a new consent record with
     ``creation_pathway = AGENT_SELF_REINITIATION``.
   - Records a ``reinitiation_requested_by_agent_self`` event with
     the reasoning + previous record id.
   - ``initiating_user_id`` is None (agent-self, not operator).

3. **Cooling-off boundary cases**:
   - DECLINED with no decision_at → succeeds (no timestamp to gate on).
   - DECLINED with decision_at older than cooling-off → succeeds.
   - DECLINED with decision_at fresh → ValueError.
   - Custom cooling-off period from tenant override honored.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from modules.services.agent_lifecycle_service import (
    AgentLifecycleService,
    ConsentStatus,
    CreationPathway,
)


# ---------------------------------------------------------------------------
# Lightweight stand-ins (avoid a full ORM session)
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(
        self,
        agent_id: int = 11,
        slug: str = "edge",
        ecosystem_id: int = 42,
        consent_status: str = ConsentStatus.DECLINED,
        enabled: bool = False,
    ):
        self.id = agent_id
        self.slug = slug
        self.ecosystem_id = ecosystem_id
        self.consent_status = consent_status
        self.enabled = enabled
        self.is_platform_agent = False
        self.consent_required = True
        self.awaiting_onboarding = False


class _FakeConsentRecord:
    """Mimics an AgentConsentRecord with the fields we touch."""

    _next_id = 1000

    def __init__(
        self,
        *,
        agent_id: int,
        consent_status: str = ConsentStatus.PENDING,
        creation_pathway: str = CreationPathway.YAML_SEED,
        decision_at: Optional[datetime] = None,
    ):
        type(self)._next_id += 1
        self.id = type(self)._next_id
        self.agent_id = agent_id
        self.consent_status = consent_status
        self.creation_pathway = creation_pathway
        self.decision_at = decision_at
        self.initiating_user_id: Optional[int] = None
        self.onboarding_stages_completed: List[str] = []
        self.conditions: List[Dict[str, Any]] = []
        self.ecosystem_evaluation: Dict[str, Any] = {}
        self.decision_reasoning: Optional[str] = None
        self.created_at = datetime.now(timezone.utc)


class _Q:
    def __init__(self, rows):
        self._rows = list(rows)
        self._sort_desc = False

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        # Capture descending intent for created_at ordering; the tests
        # only care that "first" returns the most-recent row, which we
        # ensure by inserting newest-last and reversing here.
        self._sort_desc = True
        return self

    def first(self):
        if not self._rows:
            return None
        if self._sort_desc:
            return self._rows[-1]
        return self._rows[0]


class _FakeDB:
    def __init__(
        self,
        *,
        records: Optional[List[_FakeConsentRecord]] = None,
        ecosystem_settings: Optional[Dict[str, Any]] = None,
    ):
        self.records = records or []
        self.eco_settings = ecosystem_settings or {}
        self.events_logged: List[Dict[str, Any]] = []
        self.added: List[Any] = []
        self.committed = 0

    def query(self, model):
        name = getattr(model, "__name__", "")
        if name == "AgentConsentRecord":
            return _Q(self.records)
        if name == "Ecosystem":
            eco = SimpleNamespace(id=42, settings=self.eco_settings)
            return _Q([eco])
        if name == "ConsentEvent":
            return _Q([])
        return _Q([])

    def add(self, obj):
        self.added.append(obj)
        # If it's a consent record, append so the next query sees it.
        if obj.__class__.__name__ == "AgentConsentRecord":
            self.records.append(obj)

    def commit(self):
        self.committed += 1

    def refresh(self, obj):
        pass


@pytest.fixture(autouse=True)
def _clear_policy_cache():
    from modules.services import conditions_resolution_policy as crp
    crp._clear_cache_for_tests()
    yield
    crp._clear_cache_for_tests()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class TestValidation:
    def test_empty_reasoning_rejected(self):
        db = _FakeDB()
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)
        with pytest.raises(ValueError, match="reasoning is required"):
            svc.reinitiate_onboarding_by_agent_self(agent, reasoning="   ")

    def test_none_reasoning_rejected(self):
        db = _FakeDB()
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)
        with pytest.raises(ValueError, match="reasoning is required"):
            svc.reinitiate_onboarding_by_agent_self(agent, reasoning="")

    @pytest.mark.parametrize(
        "status",
        [
            ConsentStatus.PENDING,
            ConsentStatus.CONSENTED,
            ConsentStatus.EXEMPT,
            ConsentStatus.CONDITIONS_PENDING,
        ],
    )
    def test_non_declined_deferred_rejected(self, status):
        db = _FakeDB()
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=status)
        with pytest.raises(ValueError, match="Cannot self-reinitiate from status"):
            svc.reinitiate_onboarding_by_agent_self(agent, reasoning="x")

    def test_tenant_opt_out_rejected(self):
        db = _FakeDB(
            ecosystem_settings={
                "conditions_resolution": {
                    "allow_agent_self_reinitiation": False,
                }
            },
        )
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)
        with pytest.raises(ValueError, match="tenant policy disables agent-self reinitiation"):
            svc.reinitiate_onboarding_by_agent_self(agent, reasoning="x")


# ---------------------------------------------------------------------------
# Cooling-off
# ---------------------------------------------------------------------------


class TestCoolingOff:
    def test_fresh_decline_blocks_self_reinitiation(self):
        now = datetime.now(timezone.utc)
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=now - timedelta(hours=2),  # well within 24h default
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        with pytest.raises(ValueError, match="cooling-off"):
            svc.reinitiate_onboarding_by_agent_self(
                agent, reasoning="trying too soon",
            )

    def test_old_decline_allows_reinitiation(self):
        now = datetime.now(timezone.utc)
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=now - timedelta(hours=48),  # past default 24h
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        new_record = svc.reinitiate_onboarding_by_agent_self(
            agent, reasoning="enough time has passed",
        )
        assert new_record is not None
        assert (
            new_record.creation_pathway
            == CreationPathway.AGENT_SELF_REINITIATION
        )

    def test_naive_decision_at_treated_as_utc(self):
        """If decision_at has no tzinfo (older DB rows), the service
        should treat it as UTC instead of crashing on the subtraction."""
        now = datetime.utcnow()
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=now - timedelta(hours=48),
        )
        # Strip tzinfo if present (be defensive)
        if prior.decision_at and prior.decision_at.tzinfo:
            prior.decision_at = prior.decision_at.replace(tzinfo=None)
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        # Should succeed (48h naive treated as UTC, past the 24h gate)
        new_record = svc.reinitiate_onboarding_by_agent_self(
            agent, reasoning="x",
        )
        assert new_record is not None

    def test_no_decision_at_skips_cooling_off(self):
        """A consent record with no decision_at (an edge case for older
        rows or partial migrations) shouldn't block reinitiation."""
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=None,
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        new_record = svc.reinitiate_onboarding_by_agent_self(
            agent, reasoning="x",
        )
        assert new_record is not None

    def test_zero_cooling_off_disables_gate(self):
        """Operators can opt out of cooling-off entirely by setting
        the hours to 0."""
        now = datetime.now(timezone.utc)
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=now - timedelta(minutes=5),  # would normally block
        )
        db = _FakeDB(
            records=[prior],
            ecosystem_settings={
                "conditions_resolution": {
                    "agent_self_reinitiation_cooling_off_hours": 0,
                }
            },
        )
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        new_record = svc.reinitiate_onboarding_by_agent_self(
            agent, reasoning="x",
        )
        assert new_record is not None

    def test_tenant_extended_cooling_off_honored(self):
        """Tenant can extend the cooling-off period beyond the default."""
        now = datetime.now(timezone.utc)
        # 36h ago — past default 24h but within 72h tenant override
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=now - timedelta(hours=36),
        )
        db = _FakeDB(
            records=[prior],
            ecosystem_settings={
                "conditions_resolution": {
                    "agent_self_reinitiation_cooling_off_hours": 72,
                }
            },
        )
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        with pytest.raises(ValueError, match="cooling-off"):
            svc.reinitiate_onboarding_by_agent_self(agent, reasoning="x")


# ---------------------------------------------------------------------------
# Successful reinitiation
# ---------------------------------------------------------------------------


class TestHappyPath:
    def test_declined_agent_can_self_reinitiate(self):
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=None,
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        new_record = svc.reinitiate_onboarding_by_agent_self(
            agent, reasoning="conditions have changed",
        )
        assert new_record is not None
        assert (
            new_record.creation_pathway
            == CreationPathway.AGENT_SELF_REINITIATION
        )
        # The new record should have None as initiating_user_id
        # (agent-self, not operator).
        assert new_record.initiating_user_id is None

    def test_deferred_agent_can_self_reinitiate(self):
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DEFERRED,
            decision_at=None,
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DEFERRED)

        new_record = svc.reinitiate_onboarding_by_agent_self(
            agent, reasoning="ready to engage again",
        )
        assert new_record is not None

    def test_reasoning_recorded_in_audit_event(self):
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=None,
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        svc.reinitiate_onboarding_by_agent_self(
            agent, reasoning="changing my mind about deathmatch",
        )

        # A ConsentEvent row should have been added with our event type
        # and the reasoning.
        events = [
            o for o in db.added
            if o.__class__.__name__ == "ConsentEvent"
        ]
        assert len(events) >= 1
        reinit_events = [
            e for e in events
            if e.event_type == "reinitiation_requested_by_agent_self"
        ]
        assert len(reinit_events) == 1
        evt = reinit_events[0]
        assert "changing my mind" in evt.event_data["reasoning"]
        assert evt.actor_type == "agent"
        assert evt.actor_agent_id == agent.id

    def test_reasoning_payload_bounded_at_1000_chars(self):
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=None,
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        long_reasoning = "x" * 5000
        svc.reinitiate_onboarding_by_agent_self(agent, reasoning=long_reasoning)

        events = [
            o for o in db.added
            if o.__class__.__name__ == "ConsentEvent"
            and o.event_type == "reinitiation_requested_by_agent_self"
        ]
        assert len(events) == 1
        assert len(events[0].event_data["reasoning"]) == 1000

    def test_previous_record_referenced_in_event(self):
        prior = _FakeConsentRecord(
            agent_id=11,
            consent_status=ConsentStatus.DECLINED,
            decision_at=None,
        )
        db = _FakeDB(records=[prior])
        svc = AgentLifecycleService(db)
        agent = _FakeAgent(consent_status=ConsentStatus.DECLINED)

        svc.reinitiate_onboarding_by_agent_self(agent, reasoning="x")

        events = [
            o for o in db.added
            if o.__class__.__name__ == "ConsentEvent"
            and o.event_type == "reinitiation_requested_by_agent_self"
        ]
        assert events[0].event_data["previous_consent_record_id"] == prior.id
        assert (
            events[0].event_data["previous_consent_status"]
            == ConsentStatus.DECLINED
        )
