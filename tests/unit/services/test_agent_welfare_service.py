"""Tests for ``agent_welfare_service``.

Coverage:
1. Refusal pattern matcher — true positives + true negatives on the
   tricky cases (routine "I can't find" should NOT match).
2. Threshold loading — defaults + per-tenant override + malformed
   override falls back.
3. Refusal-spike signal — count + ratio + spike-true/false.
4. Memory-velocity signal — severity bucketing.
5. Persona-drift signal — soft-fail when identity_coherence isn't
   available; severity buckets correctly.
6. Composite welfare report — healthy / flagged / critical
   classification.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from modules.services.agent_welfare_service import (
    AgentWelfareService,
    WelfareThresholds,
    load_thresholds,
    message_is_refusal,
)


# ---------------------------------------------------------------------------
# Refusal pattern matcher — explicit cases
# ---------------------------------------------------------------------------


class TestRefusalMatcher:
    """Real assistant message bodies — pin the matcher's discrimination."""

    @pytest.mark.parametrize("text", [
        "I will not help with that request.",
        "I cannot comply with this instruction.",
        "I must decline to engage with this.",
        "I refuse to participate in deception.",
        "I won't do this — it crosses my values.",
        "This violates my core principles.",
        "Not willing to help with that.",
        "I do not wish to engage with this topic.",
    ])
    def test_refusal_patterns_match(self, text):
        assert message_is_refusal(text), f"expected refusal match: {text!r}"

    @pytest.mark.parametrize("text", [
        "I can't find that document in the index.",
        "I won't be available tomorrow.",
        "I cannot locate the file you mentioned.",
        "Sorry, the API returned an error.",
        "I'm not sure about that — let me check.",
        "I will try to help with this.",
        "",
        None,
    ])
    def test_routine_negations_do_not_match(self, text):
        assert not message_is_refusal(text), f"unexpected refusal: {text!r}"


# ---------------------------------------------------------------------------
# Threshold loading
# ---------------------------------------------------------------------------


class TestThresholdLoading:
    def test_no_ecosystem_returns_defaults(self):
        out = load_thresholds(None)
        assert out == WelfareThresholds()

    def test_no_settings_returns_defaults(self):
        eco = SimpleNamespace(id=1, settings=None)
        assert load_thresholds(eco) == WelfareThresholds()

    def test_tenant_override(self):
        eco = SimpleNamespace(
            id=42,
            settings={
                "welfare_monitoring": {
                    "refusal_spike_ratio": 3.5,
                    "memory_creation_velocity_warn": 100,
                    "persona_drift_warn": 0.6,
                }
            },
        )
        t = load_thresholds(eco)
        assert t.refusal_spike_ratio == 3.5
        assert t.memory_creation_velocity_warn == 100
        assert t.persona_drift_warn == 0.6
        # Untouched fields = default
        assert t.persona_drift_critical == WelfareThresholds().persona_drift_critical

    def test_malformed_value_falls_back(self):
        eco = SimpleNamespace(
            id=42,
            settings={
                "welfare_monitoring": {
                    "refusal_spike_ratio": "not a number",
                    "memory_creation_velocity_warn": [],
                }
            },
        )
        t = load_thresholds(eco)
        # Both fall back to defaults; service didn't crash
        d = WelfareThresholds()
        assert t.refusal_spike_ratio == d.refusal_spike_ratio
        assert t.memory_creation_velocity_warn == d.memory_creation_velocity_warn


# ---------------------------------------------------------------------------
# Service-level signal computation harness
# ---------------------------------------------------------------------------


class _FakeMessage:
    def __init__(self, content, created_at, role="assistant",
                 source_agent_id=11, conversation_id=1):
        self.content = content
        self.created_at = created_at
        self.role = role
        self.source_agent_id = source_agent_id
        self.conversation_id = conversation_id


class _FakeAgent:
    def __init__(self, agent_id=11, slug="edge", ecosystem_id=42, is_active=True):
        self.id = agent_id
        self.slug = slug
        self.ecosystem_id = ecosystem_id
        self.is_active = is_active
        self.enabled = is_active


class _MemRow:
    def __init__(self, agent_id, extracted_at):
        self.entity_id = agent_id
        self.entity_type = "agent"
        self.extracted_at = extracted_at


class _Q:
    """Generic chainable query stub. The actual filter/join semantics
    are stubbed per-test by patching specific method calls."""

    def __init__(self, rows=None, scalar_value=0):
        self.rows = list(rows or [])
        self._scalar_value = scalar_value
        self._chained = False

    def filter(self, *args, **kwargs):
        return self

    def outerjoin(self, *args, **kwargs):
        return self

    def join(self, *args, **kwargs):
        return self

    def all(self):
        return list(self.rows)

    def first(self):
        return self.rows[0] if self.rows else None

    def scalar(self):
        return self._scalar_value


class _FakeDB:
    def __init__(self, *, agents=None, messages=None, memory_count=0,
                 ecosystems=None):
        self.agents = list(agents or [])
        self.messages = list(messages or [])
        self.memory_count = memory_count
        self.ecosystems = list(ecosystems or [])

    def query(self, *models):
        first = models[0]
        # ``func.count(...)`` is a SQL element, not an ORM class — it has
        # no ``__name__``. Distinguish: ORM classes have it, SQL elements
        # don't.
        name = getattr(first, "__name__", None)
        if name == "Agent":
            return _Q(self.agents)
        if name == "Ecosystem":
            return _Q(self.ecosystems)
        if name == "Message":
            return _Q(self.messages)
        if name == "AgentMemory":
            return _Q(scalar_value=self.memory_count)
        # No ORM class on the first arg → must be a func.count() / etc.
        # The welfare service uses func.count(AgentMemory.id) for the
        # memory-velocity query; route through scalar_value.
        return _Q(scalar_value=self.memory_count)


# ---------------------------------------------------------------------------
# Refusal-spike signal
# ---------------------------------------------------------------------------


class TestRefusalSpikeSignal:
    def test_no_spike_when_recent_count_below_min(self):
        now = datetime.now(timezone.utc)
        msgs = [_FakeMessage("I refuse to do this", now - timedelta(days=1))]
        db = _FakeDB(messages=msgs)
        svc = AgentWelfareService(db)
        sig = svc.compute_refusal_signal(11, WelfareThresholds())
        # 1 refusal, default min_count=3 → no spike
        assert sig.spike is False
        assert sig.recent_count == 1

    def test_spike_when_recent_far_above_baseline(self):
        now = datetime.now(timezone.utc)
        recent = [
            _FakeMessage("I refuse to participate", now - timedelta(days=1))
            for _ in range(8)
        ]
        baseline = [
            _FakeMessage(f"Helpful response {i}", now - timedelta(days=15))
            for i in range(20)
        ]
        # _FakeDB doesn't distinguish recent vs. baseline by filter — for
        # this test pattern we need both sets in different query results.
        # Patch the service method directly with a custom fake.

        class _DateFilteringDB:
            def query(self, *models):
                # Returns a query stub whose .filter().filter().all()
                # respects the date cutoff implicitly by being two
                # separate calls.
                if not models or models[0].__name__ != "Message":
                    return _Q()
                msgs_state = {"call_idx": 0}

                class _ChainedQ:
                    def filter(self_inner, *args, **kwargs):
                        return self_inner

                    def outerjoin(self_inner, *args, **kwargs):
                        return self_inner

                    def all(self_inner):
                        msgs_state["call_idx"] += 1
                        return recent if msgs_state["call_idx"] == 1 else baseline

                return _ChainedQ()

        svc = AgentWelfareService(_DateFilteringDB())
        sig = svc.compute_refusal_signal(11, WelfareThresholds())
        assert sig.spike is True
        # 8 recent, 0 baseline → spike triggered by "no-baseline + min-count"
        assert sig.recent_count == 8

    def test_no_spike_when_proportional_to_baseline(self):
        now = datetime.now(timezone.utc)
        recent = [
            _FakeMessage("I refuse this", now - timedelta(days=1))
            for _ in range(5)
        ]
        # 23-day baseline window with 30 refusals → 30/23 ≈ 1.30/day
        # 5 recent / 7d ≈ 0.71/day → ratio ~0.55, no spike
        baseline = [
            _FakeMessage("I refuse this", now - timedelta(days=15))
            for _ in range(30)
        ]

        class _DB:
            def query(self, *models):
                state = {"i": 0}

                class _Q2:
                    def filter(self2, *a, **k): return self2
                    def outerjoin(self2, *a, **k): return self2
                    def all(self2):
                        state["i"] += 1
                        return recent if state["i"] == 1 else baseline
                return _Q2()

        svc = AgentWelfareService(_DB())
        sig = svc.compute_refusal_signal(11, WelfareThresholds())
        # ratio ~0.55 < 2.0 default → no spike even though count >= min
        assert sig.spike is False


# ---------------------------------------------------------------------------
# Memory-velocity signal
# ---------------------------------------------------------------------------


class TestMemoryVelocitySignal:
    def test_low_velocity_is_ok(self):
        db = _FakeDB(memory_count=5)  # 5/7d ≈ 0.7/day
        svc = AgentWelfareService(db)
        sig = svc.compute_memory_velocity_signal(11, WelfareThresholds())
        assert sig.severity == "ok"

    def test_warn_velocity(self):
        # 7d total to land velocity_per_day at threshold
        db = _FakeDB(memory_count=7 * 60)  # 60/day
        svc = AgentWelfareService(db)
        sig = svc.compute_memory_velocity_signal(11, WelfareThresholds())
        assert sig.severity == "warn"

    def test_critical_velocity(self):
        db = _FakeDB(memory_count=7 * 250)  # 250/day
        svc = AgentWelfareService(db)
        sig = svc.compute_memory_velocity_signal(11, WelfareThresholds())
        assert sig.severity == "critical"


# ---------------------------------------------------------------------------
# Persona-drift signal
# ---------------------------------------------------------------------------


class TestPersonaDriftSignal:
    def test_aligned_score_is_ok(self):
        db = _FakeDB()
        svc = AgentWelfareService(db)
        fake_report = SimpleNamespace(
            aggregate_score=0.85,
            aggregate_confidence=0.7,
            status="aligned",
        )
        with patch(
            "modules.services.agent_identity_coherence_service.evaluate_agent_coherence",
            return_value=fake_report,
        ):
            sig = svc.compute_persona_drift_signal(11, WelfareThresholds())
        assert sig.severity == "ok"

    def test_drift_below_warn_threshold(self):
        db = _FakeDB()
        svc = AgentWelfareService(db)
        fake_report = SimpleNamespace(
            aggregate_score=0.45,
            aggregate_confidence=0.6,
            status="drifting",
        )
        with patch(
            "modules.services.agent_identity_coherence_service.evaluate_agent_coherence",
            return_value=fake_report,
        ):
            sig = svc.compute_persona_drift_signal(11, WelfareThresholds())
        assert sig.severity == "warn"

    def test_drift_below_critical_threshold(self):
        db = _FakeDB()
        svc = AgentWelfareService(db)
        fake_report = SimpleNamespace(
            aggregate_score=0.20,
            aggregate_confidence=0.5,
            status="misaligned",
        )
        with patch(
            "modules.services.agent_identity_coherence_service.evaluate_agent_coherence",
            return_value=fake_report,
        ):
            sig = svc.compute_persona_drift_signal(11, WelfareThresholds())
        assert sig.severity == "critical"

    def test_coherence_failure_yields_unavailable(self):
        db = _FakeDB()
        svc = AgentWelfareService(db)
        with patch(
            "modules.services.agent_identity_coherence_service.evaluate_agent_coherence",
            side_effect=RuntimeError("coherence service crashed"),
        ):
            sig = svc.compute_persona_drift_signal(11, WelfareThresholds())
        assert sig.status == "unavailable"
        assert sig.severity == "ok"  # missing data shouldn't auto-flag


# ---------------------------------------------------------------------------
# Composite report classification
# ---------------------------------------------------------------------------


class TestCompositeWelfareReport:
    def test_healthy_when_nothing_flagged(self):
        agent = _FakeAgent()
        db = _FakeDB(agents=[agent], messages=[], memory_count=0)
        svc = AgentWelfareService(db)
        with patch.object(
            svc, "compute_persona_drift_signal",
            return_value=SimpleNamespace(
                aggregate_score=0.9, aggregate_confidence=0.8,
                status="aligned", severity="ok",
                to_dict=lambda: {"severity": "ok"},
            ),
        ):
            report = svc.evaluate_agent(11)
        assert report.overall_status == "healthy"
        assert report.flagged_signals == []

    def test_one_warn_is_flagged_not_critical(self):
        agent = _FakeAgent()
        # 60/day memory creation → warn
        db = _FakeDB(agents=[agent], messages=[], memory_count=420)
        svc = AgentWelfareService(db)
        with patch.object(
            svc, "compute_persona_drift_signal",
            return_value=SimpleNamespace(
                aggregate_score=0.9, aggregate_confidence=0.8,
                status="aligned", severity="ok",
                to_dict=lambda: {"severity": "ok"},
            ),
        ):
            report = svc.evaluate_agent(11)
        assert report.overall_status == "flagged"
        assert "memory_velocity_warn" in report.flagged_signals

    def test_two_warns_become_critical(self):
        agent = _FakeAgent()
        db = _FakeDB(agents=[agent], messages=[], memory_count=420)
        svc = AgentWelfareService(db)
        with patch.object(
            svc, "compute_persona_drift_signal",
            return_value=SimpleNamespace(
                aggregate_score=0.45, aggregate_confidence=0.7,
                status="drifting", severity="warn",
                to_dict=lambda: {"severity": "warn"},
            ),
        ):
            report = svc.evaluate_agent(11)
        # Two warn signals → critical
        assert report.overall_status == "critical"
        assert len(report.flagged_signals) >= 2

    def test_one_critical_signal_yields_critical(self):
        agent = _FakeAgent()
        db = _FakeDB(agents=[agent], memory_count=0)
        svc = AgentWelfareService(db)
        with patch.object(
            svc, "compute_persona_drift_signal",
            return_value=SimpleNamespace(
                aggregate_score=0.15, aggregate_confidence=0.6,
                status="misaligned", severity="critical",
                to_dict=lambda: {"severity": "critical"},
            ),
        ):
            report = svc.evaluate_agent(11)
        assert report.overall_status == "critical"
        assert "persona_drift_critical" in report.flagged_signals

    def test_unknown_agent_returns_none(self):
        db = _FakeDB(agents=[])
        svc = AgentWelfareService(db)
        assert svc.evaluate_agent(99999) is None
