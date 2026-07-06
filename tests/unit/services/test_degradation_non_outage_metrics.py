"""An internal quality metric (platform.memory_hit_rate) must NOT be treated as a
user-facing outage: it must not gate background agent work nor drive the status
banner. A real platform degradation (provider health) still does.

A low memory hit rate degrades experience but chat + agent execution still work,
and running agents is what recovers the metric — so gating on it is a deadlock.
"""
from __future__ import annotations

from types import SimpleNamespace

import modules.services.degradation_message_service as dms
from modules.services.degradation_message_service import (
    DegradationScope,
    get_degradation_summary,
)


class _Q:
    def __init__(self, lst=None, first=None):
        self._lst = lst or []
        self._first = first

    def filter(self, *a, **k):
        return self

    def all(self):
        return self._lst

    def first(self):
        return self._first


class _FakeDB:
    def __init__(self, deg_states):
        self._deg = deg_states

    def query(self, model):
        name = getattr(model, "__name__", str(model))
        if "DegradationState" in name:
            return _Q(lst=self._deg)
        return _Q(lst=[], first=None)


def _platform_state(threshold_key):
    return SimpleNamespace(
        scope=DegradationScope.PLATFORM.value,
        entity_id=None,
        status="degraded",
        threshold_key=threshold_key,
        reason="x",
        actual_value=0.0,
        recovered_at=None,
        trigger_metrics={},
    )


def test_memory_hit_rate_is_not_a_gating_outage():
    db = _FakeDB([_platform_state("platform.memory_hit_rate")])
    summary = get_degradation_summary(db, ecosystem_id=None)
    # Not active => check_ecosystem_availability won't block; no background blocks.
    assert summary.get("active") is not True
    assert not (set(summary.get("blocked_capabilities") or []) & dms._BACKGROUND_OPERATION_KEYS)


def test_real_platform_outage_still_gates():
    db = _FakeDB([_platform_state("ecosystem.llm_provider_health")])
    summary = get_degradation_summary(db, ecosystem_id=None)
    assert summary.get("active") is True
    assert set(summary.get("blocked_capabilities") or []) & dms._BACKGROUND_OPERATION_KEYS


# --- provider path: an open primary circuit served by a donated pool key must
#     NOT register as a blocking provider degradation (#1083 follow-up) ---

def _summary_with_openrouter_issue(monkeypatch, served):
    import modules.services.provider_key_pool_service as pkps

    # No DegradationStates => platform_state is None => fall through to the
    # provider-issue scoping path with one openrouter circuit issue.
    monkeypatch.setattr(
        dms,
        "_provider_issues_affecting_routing",
        lambda issues, routing: [{"provider": "openrouter", "last_error_type": "auth"}],
    )
    monkeypatch.setattr(
        dms, "_active_provider_routing", lambda db, eco: {"text_generation": "openrouter"}
    )
    monkeypatch.setattr(dms, "_detect_rag_health_issue", lambda db, ecosystem_id=None: None)
    monkeypatch.setattr(
        dms, "_blocked_operations_for_provider_issues", lambda issues, routing: ["autonomous_tasks"]
    )
    monkeypatch.setattr(pkps, "provider_served_by_donated_pool", lambda provider, eco: served)
    return get_degradation_summary(_FakeDB([]), ecosystem_id=None)


def test_openrouter_issue_suppressed_when_donated_pool_serves(monkeypatch):
    summary = _summary_with_openrouter_issue(monkeypatch, served=True)
    assert summary.get("tier") != "provider_degraded"


def test_openrouter_issue_gates_when_no_donated_pool(monkeypatch):
    summary = _summary_with_openrouter_issue(monkeypatch, served=False)
    assert summary.get("tier") == "provider_degraded"
    assert summary.get("active") is True
