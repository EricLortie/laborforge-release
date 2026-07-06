"""Unit tests for operator-facing degradation serialization helpers."""

from types import SimpleNamespace

from modules.services.degradation_causality import (
    degradation_public_detail,
    degradation_threshold_evidence_line,
)


def _state(**kwargs):
    base = dict(
        scope="ecosystem",
        entity_id=1,
        status="degraded",
        reason="Too many failures",
        triggered_by="threshold_monitor",
        threshold_key="agent.error_rate",
        threshold_value=0.05,
        actual_value=0.12,
        degraded_at=None,
        disabled_at=None,
        updated_at=None,
        recovery_mode="manual",
        recovery_attempts=0,
        trigger_metrics=None,
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


def test_evidence_line_includes_threshold_numbers():
    s = _state()
    line = degradation_threshold_evidence_line(s)
    assert "agent.error_rate" in line
    assert "0.12" in line
    assert "0.05" in line


def test_evidence_line_empty_when_healthy():
    s = _state(status="healthy")
    assert degradation_threshold_evidence_line(s) == ""


def test_public_detail_none_when_healthy():
    s = _state(status="healthy")
    assert degradation_public_detail(s) is None


def test_public_detail_includes_core_fields():
    s = _state(trigger_metrics={"incident_id": "inc-1", "noise": {"x": 1}})
    d = degradation_public_detail(s)
    assert d is not None
    assert d["scope"] == "ecosystem"
    assert d["entity_id"] == 1
    assert d["threshold_key"] == "agent.error_rate"
    assert d["actual_value"] == 0.12
    assert d["threshold_value"] == 0.05
    assert "trigger_metrics_summary" in d
