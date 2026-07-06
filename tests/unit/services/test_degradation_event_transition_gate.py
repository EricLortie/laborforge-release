"""DegradationEvent comms must fire only on a genuine status TRANSITION.

The threshold monitor calls _record_event every cycle a state STAYS degraded;
gating the dispatch_event_driven_comms enqueue on previous_status != new_status
stops the incident_update churn at the source (#1112 deduped the resulting
workflow; this stops the redundant dispatch itself). The event row is still
recorded every call, so the audit trail is unaffected.
"""
from __future__ import annotations

from types import SimpleNamespace

import modules.tasks.comms_strategy_tasks as cst
from modules.services.degradation_action_service import DegradationActionService


class _FakeDB:
    def add(self, obj):
        if getattr(obj, "id", None) is None:
            obj.id = 999

    def flush(self):
        pass


class _FakeTask:
    def __init__(self):
        self.calls = []

    def apply_async(self, **kwargs):
        self.calls.append(kwargs)


def _svc():
    svc = DegradationActionService.__new__(DegradationActionService)
    svc.db = _FakeDB()
    return svc


def _action():
    return SimpleNamespace(reason="r", threshold=None, actual_value=None, evidence=None)


def _record(svc, *, previous, new, event_type):
    return svc._record_event(
        scope=SimpleNamespace(value="ecosystem"),
        entity_id=1,
        previous_status=previous,
        new_status=new,
        event_type=event_type,
        action=_action(),
        state=None,
    )


def test_no_comms_on_repeat_degraded(monkeypatch):
    fake = _FakeTask()
    monkeypatch.setattr(cst, "dispatch_event_driven_comms", fake)
    _record(_svc(), previous="degraded", new="degraded", event_type="degradation")
    assert fake.calls == []  # repeat status -> no comms churn


def test_comms_on_degradation_transition(monkeypatch):
    fake = _FakeTask()
    monkeypatch.setattr(cst, "dispatch_event_driven_comms", fake)
    _record(_svc(), previous="healthy", new="degraded", event_type="degradation")
    assert len(fake.calls) == 1


def test_comms_on_first_ever_event(monkeypatch):
    fake = _FakeTask()
    monkeypatch.setattr(cst, "dispatch_event_driven_comms", fake)
    _record(_svc(), previous=None, new="disabled", event_type="degradation_pause")
    assert len(fake.calls) == 1


def test_comms_on_recovery_transition(monkeypatch):
    fake = _FakeTask()
    monkeypatch.setattr(cst, "dispatch_event_driven_comms", fake)
    _record(_svc(), previous="degraded", new="healthy", event_type="recovery")
    assert len(fake.calls) == 1  # recovery IS a transition -> still fires


def test_no_comms_when_already_healthy(monkeypatch):
    fake = _FakeTask()
    monkeypatch.setattr(cst, "dispatch_event_driven_comms", fake)
    _record(_svc(), previous="healthy", new="healthy", event_type="recovery")
    assert fake.calls == []


def test_event_row_recorded_even_on_repeat(monkeypatch):
    # The audit row is still created on a repeat — only the comms is suppressed.
    fake = _FakeTask()
    monkeypatch.setattr(cst, "dispatch_event_driven_comms", fake)
    ev = _record(_svc(), previous="degraded", new="degraded", event_type="degradation")
    assert ev is not None and ev.new_status == "degraded"
