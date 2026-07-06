"""Tests for welfare-aware degradation routing.

Gap D-5 of the conditions-pending plan. Backs the
``agent_welfare_monitoring`` commitment's [POLICY PENDING WIRING]
clause — welfare-flagged agents get routed to Robopsychologist
re-engagement instead of degradation auto-disable.

Coverage focuses on the safety guards:

1. Policy gating — tenant opt-out is honored.
2. Deferral cap — welfare can't block disable forever.
3. Fail-safe — welfare service errors don't break the existing
   auto-disable path.
4. Status discrimination — only ``flagged`` / ``critical`` welfare
   defers; ``healthy`` doesn't.
5. Settings + event stamping — operators can audit deferrals.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest

from modules.services.degradation_action_service import (
    DegradationActionService,
)


# ---------------------------------------------------------------------------
# Minimal stand-ins
# ---------------------------------------------------------------------------


class _FakeAgent:
    def __init__(self, agent_id=11, slug="edge", ecosystem_id=42,
                 enabled=True, settings=None):
        self.id = agent_id
        self.slug = slug
        self.name = slug
        self.ecosystem_id = ecosystem_id
        self.enabled = enabled
        self.is_active = enabled
        self.settings = settings or {}


class _FakeEcosystem:
    def __init__(self, eco_id=42, settings=None):
        self.id = eco_id
        self.settings = settings or {}


class _FakeAction:
    def __init__(self, reason="provider_errors_above_threshold", threshold_key=None):
        self.reason = reason
        self.threshold = (
            SimpleNamespace(key=threshold_key) if threshold_key else None
        )


class _Q:
    def __init__(self, rows, scalar=0):
        self._rows = list(rows)
        self._scalar = scalar
        self._id_filter = None

    def filter(self, *args, **kwargs):
        for arg in args:
            try:
                right = arg.right.value
            except AttributeError:
                right = None
            if isinstance(right, int):
                self._id_filter = right
        return self

    def first(self):
        for r in self._rows:
            if self._id_filter is not None and getattr(r, "id", None) != self._id_filter:
                continue
            return r
        return None

    def count(self):
        return self._scalar


class _FakeDB:
    def __init__(self, *, ecosystems=None, agent_event_count=0, added=None):
        self.ecosystems = list(ecosystems or [])
        self.agent_event_count = agent_event_count
        self.added: List[Any] = added if added is not None else []
        self.committed = 0

    def query(self, *models):
        name = getattr(models[0], "__name__", None)
        if name == "Ecosystem":
            return _Q(self.ecosystems)
        if name == "AgentEvent":
            return _Q([], scalar=self.agent_event_count)
        return _Q([])

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.committed += 1


def _welfare_report(status="flagged", signals=None):
    """Build a SimpleNamespace that mimics WelfareReport with to_dict()."""
    payload = {
        "overall_status": status,
        "flagged_signals": list(signals or ["memory_velocity_warn"]),
    }
    return SimpleNamespace(
        overall_status=status,
        flagged_signals=list(signals or ["memory_velocity_warn"]),
        to_dict=lambda p=payload: p,
    )


# ---------------------------------------------------------------------------
# Policy loader
# ---------------------------------------------------------------------------


class TestWelfareRoutingPolicy:
    def test_defaults_when_no_ecosystem(self):
        svc = DegradationActionService(_FakeDB())
        p = svc._load_welfare_routing_policy(None)
        assert p["defer_auto_disable_on_welfare_signals"] is True
        assert p["max_deferrals_in_window"] == 3
        assert p["deferral_window_days"] == 7

    def test_defaults_when_no_settings(self):
        svc = DegradationActionService(_FakeDB())
        eco = _FakeEcosystem(42, settings=None)
        p = svc._load_welfare_routing_policy(eco)
        assert p["defer_auto_disable_on_welfare_signals"] is True

    def test_tenant_opt_out(self):
        svc = DegradationActionService(_FakeDB())
        eco = _FakeEcosystem(
            42,
            settings={
                "welfare_routing": {
                    "defer_auto_disable_on_welfare_signals": False,
                }
            },
        )
        p = svc._load_welfare_routing_policy(eco)
        assert p["defer_auto_disable_on_welfare_signals"] is False

    def test_tenant_cap_override(self):
        svc = DegradationActionService(_FakeDB())
        eco = _FakeEcosystem(
            42,
            settings={
                "welfare_routing": {
                    "max_deferrals_in_window": 10,
                    "deferral_window_days": 14,
                }
            },
        )
        p = svc._load_welfare_routing_policy(eco)
        assert p["max_deferrals_in_window"] == 10
        assert p["deferral_window_days"] == 14

    def test_malformed_int_falls_back(self):
        svc = DegradationActionService(_FakeDB())
        eco = _FakeEcosystem(
            42,
            settings={
                "welfare_routing": {
                    "max_deferrals_in_window": "lots",
                }
            },
        )
        p = svc._load_welfare_routing_policy(eco)
        assert p["max_deferrals_in_window"] == 3  # default


# ---------------------------------------------------------------------------
# _check_welfare_routing — the decision function
# ---------------------------------------------------------------------------


class TestWelfareRoutingDecision:
    def test_tenant_opt_out_no_defer(self):
        eco = _FakeEcosystem(
            42,
            settings={
                "welfare_routing": {"defer_auto_disable_on_welfare_signals": False},
            },
        )
        db = _FakeDB(ecosystems=[eco])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        # Even with a flagged welfare report, tenant opt-out means no defer.
        with patch(
            "modules.services.agent_welfare_service.AgentWelfareService.evaluate_agent",
            return_value=_welfare_report("flagged"),
        ):
            should_defer, summary = svc._check_welfare_routing(agent, _FakeAction())
        assert should_defer is False
        assert summary is None

    def test_healthy_welfare_no_defer(self):
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        with patch(
            "modules.services.agent_welfare_service.AgentWelfareService.evaluate_agent",
            return_value=_welfare_report("healthy", []),
        ):
            should_defer, summary = svc._check_welfare_routing(agent, _FakeAction())
        assert should_defer is False
        assert summary is None

    def test_flagged_welfare_defers(self):
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        with patch(
            "modules.services.agent_welfare_service.AgentWelfareService.evaluate_agent",
            return_value=_welfare_report("flagged", ["refusal_spike"]),
        ):
            should_defer, summary = svc._check_welfare_routing(agent, _FakeAction())
        assert should_defer is True
        assert summary["overall_status"] == "flagged"
        assert "refusal_spike" in summary["flagged_signals"]

    def test_critical_welfare_defers(self):
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        with patch(
            "modules.services.agent_welfare_service.AgentWelfareService.evaluate_agent",
            return_value=_welfare_report("critical", ["persona_drift_critical"]),
        ):
            should_defer, summary = svc._check_welfare_routing(agent, _FakeAction())
        assert should_defer is True

    def test_deferral_cap_blocks_further_defers(self):
        """After max_deferrals_in_window deferrals, welfare can't keep blocking.
        Caps the loop so a stuck welfare signal doesn't prevent eventual disable.
        """
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)], agent_event_count=3)
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        # Even if welfare returns flagged, cap is hit → no defer.
        with patch(
            "modules.services.agent_welfare_service.AgentWelfareService.evaluate_agent",
            return_value=_welfare_report("flagged"),
        ):
            should_defer, _ = svc._check_welfare_routing(agent, _FakeAction())
        assert should_defer is False

    def test_welfare_service_error_no_defer(self):
        """Fail-safe — welfare service crashes should leave the existing
        auto-disable path intact, not block it."""
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        with patch(
            "modules.services.agent_welfare_service.AgentWelfareService.evaluate_agent",
            side_effect=RuntimeError("welfare service down"),
        ):
            should_defer, _ = svc._check_welfare_routing(agent, _FakeAction())
        assert should_defer is False

    def test_welfare_returns_none_no_defer(self):
        """Welfare service returned None (agent not found / no data). Treat
        as no signal — proceed with existing path."""
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        with patch(
            "modules.services.agent_welfare_service.AgentWelfareService.evaluate_agent",
            return_value=None,
        ):
            should_defer, _ = svc._check_welfare_routing(agent, _FakeAction())
        assert should_defer is False


# ---------------------------------------------------------------------------
# _apply_welfare_deferral — the side effects
# ---------------------------------------------------------------------------


class TestApplyDeferral:
    def test_stamps_settings_with_deferral_metadata(self):
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        summary = {
            "overall_status": "flagged",
            "flagged_signals": ["refusal_spike"],
        }
        result = svc._apply_welfare_deferral(
            agent, _FakeAction(reason="x", threshold_key="provider_errors"),
            summary,
        )
        assert result.success is True
        assert "welfare_deferral" in agent.settings
        deferral = agent.settings["welfare_deferral"]
        assert deferral["welfare_status"] == "flagged"
        assert deferral["flagged_signals"] == ["refusal_spike"]
        assert deferral["degradation_reason"] == "x"
        assert deferral["threshold_key"] == "provider_errors"

    def test_agent_stays_enabled(self):
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(enabled=True, ecosystem_id=42)
        svc._apply_welfare_deferral(
            agent, _FakeAction(),
            {"overall_status": "flagged", "flagged_signals": []},
        )
        # The whole point — defer means DON'T disable.
        assert agent.enabled is True

    def test_emits_agent_event(self):
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        svc._apply_welfare_deferral(
            agent, _FakeAction(reason="x"),
            {"overall_status": "flagged", "flagged_signals": []},
        )
        agent_events = [
            o for o in db.added if o.__class__.__name__ == "AgentEvent"
        ]
        assert len(agent_events) == 1
        evt = agent_events[0]
        assert evt.event_type == "welfare_deferred_auto_disable"
        assert evt.category == "system"
        assert evt.agent_id == agent.id

    def test_returns_success_result(self):
        db = _FakeDB(ecosystems=[_FakeEcosystem(42)])
        svc = DegradationActionService(db)
        agent = _FakeAgent(ecosystem_id=42)
        result = svc._apply_welfare_deferral(
            agent, _FakeAction(),
            {"overall_status": "flagged", "flagged_signals": []},
        )
        assert result.success is True
        # Notification flow is on the operator-notification surface, not here
        assert result.notification_sent is False
