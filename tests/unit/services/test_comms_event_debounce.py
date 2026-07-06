"""Event-driven comms lanes must debounce. The threshold monitor emits a fresh
DegradationEvent every cycle a state stays degraded; keying the dispatch window
on the event id fired one incident/operator comms workflow PER EVENT (~13/min of
0-token incident_update runs during a steady outage). The window key is now
bucketed by the lane's debounce interval, so repeated transition events for the
same (lane, transition) collapse to one dispatch per window via the existing
unique constraint on (ecosystem_id, lane_key, window_key).
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from modules.services.comms_strategy_service import (
    CommsStrategyService,
    _EVENT_DEBOUNCE_DEFAULT_SECONDS,
)


def _svc():
    svc = CommsStrategyService.__new__(CommsStrategyService)
    svc._resolve_dispatch_mode = lambda **k: "async"
    svc._has_window_execution = lambda **k: False
    return svc


def _intent(svc, now, *, event_id=1, lane=None, triggered_by="degradation_started"):
    return svc._build_event_driven_intent(
        ecosystem_id=1,
        strategy={"strategy_slug": "s", "phase": "p"},
        lane_key="incident_update",
        lane=lane if lane is not None else {"channels": ["notifications"]},
        degradation={"active": True},
        event=SimpleNamespace(id=event_id),
        triggered_by=triggered_by,
        now=now,
    )


def test_distinct_events_in_same_window_collapse():
    svc = _svc()
    now = datetime(2026, 6, 21, 10, 5, tzinfo=timezone.utc)
    a = _intent(svc, now, event_id=100)
    b = _intent(svc, now, event_id=200)  # different event id, same time bucket
    assert a["window_key"] == b["window_key"]  # unique constraint -> one workflow


def test_events_in_different_windows_separate():
    svc = _svc()
    a = _intent(svc, datetime(2026, 6, 21, 10, 5, tzinfo=timezone.utc), event_id=100)
    b = _intent(svc, datetime(2026, 6, 21, 12, 5, tzinfo=timezone.utc), event_id=101)  # +2h
    assert a["window_key"] != b["window_key"]


def test_started_and_recovered_never_collapse():
    svc = _svc()
    now = datetime(2026, 6, 21, 10, 5, tzinfo=timezone.utc)
    a = _intent(svc, now, event_id=1, triggered_by="degradation_started")
    b = _intent(svc, now, event_id=1, triggered_by="degradation_recovered")
    assert a["window_key"] != b["window_key"]  # transition direction stays distinct


def test_zero_interval_restores_per_event():
    svc = _svc()
    now = datetime(2026, 6, 21, 10, 5, tzinfo=timezone.utc)
    lane = {"channels": ["x"], "schedule": {"min_interval_seconds": 0}}
    a = _intent(svc, now, event_id=100, lane=lane)
    b = _intent(svc, now, event_id=200, lane=lane)
    assert a["window_key"] != b["window_key"]  # strict per-event again


def test_debounce_seconds_default_and_override():
    svc = _svc()
    assert svc._event_debounce_seconds({}) == _EVENT_DEBOUNCE_DEFAULT_SECONDS
    assert svc._event_debounce_seconds({"schedule": {"min_interval_seconds": 900}}) == 900
    assert svc._event_debounce_seconds({"schedule": {"min_interval_seconds": 0}}) == 0
