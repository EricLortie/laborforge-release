"""build_llm_queue_status_event — the transient chat queue-status artifact.

Deterministic: the priority-manager metrics call is monkeypatched, so no real
LLM manager / event loop is needed. Pins the event shape the frontend consumes
(type=artifact, transient, status_brief + key_metrics) and the fail-soft contract.
"""

from __future__ import annotations

import pytest

from modules.conversations.queue_status import build_llm_queue_status_event

_METRICS_FN = "modules.providers.priority_llm_manager.get_priority_llm_metrics"


def test_busy_emits_warn_with_queue_depth(monkeypatch):
    monkeypatch.setattr(
        _METRICS_FN,
        lambda: {"slots": {"total": 1, "active": 1, "available": 0}, "totals": {"queued": 2}},
        raising=False,
    )
    ev = build_llm_queue_status_event()
    assert ev is not None
    assert ev["type"] == "artifact"
    assert ev["transient"] is True
    art = ev["artifact"]
    assert art["display_type"] == "status_brief"
    data = art["data"]
    assert data["status"] == "warn"
    metrics = {m["label"]: m["value"] for m in data["key_metrics"]}
    assert metrics["Active"] == "1/1"
    assert metrics["Queued"] == 2
    assert "ahead" in data["summary"]


def test_idle_emits_ok(monkeypatch):
    monkeypatch.setattr(
        _METRICS_FN,
        lambda: {"slots": {"total": 2, "active": 0, "available": 2}, "totals": {"queued": 0}},
        raising=False,
    )
    ev = build_llm_queue_status_event()
    assert ev is not None
    assert ev["artifact"]["data"]["status"] == "ok"
    assert {m["label"]: m["value"] for m in ev["artifact"]["data"]["key_metrics"]}["Active"] == "0/2"


def test_no_capacity_signal_returns_none(monkeypatch):
    monkeypatch.setattr(
        _METRICS_FN,
        lambda: {"slots": {"total": 0, "active": 0, "available": 0}, "totals": {}},
        raising=False,
    )
    assert build_llm_queue_status_event() is None


def test_fail_soft_on_error(monkeypatch):
    def boom():
        raise RuntimeError("metrics unavailable")

    monkeypatch.setattr(_METRICS_FN, boom, raising=False)
    assert build_llm_queue_status_event() is None
