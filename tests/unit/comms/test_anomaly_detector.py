"""Unit tests for SendRateAnomalyDetector."""

from __future__ import annotations

import time
from typing import Iterator

import pytest

from modules.comms.reliability import anomaly_detector as ad_mod
from modules.comms.reliability.anomaly_detector import (
    AnomalyAction,
    SendRateAnomalyDetector,
    _reset_state_for_tests,
)


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch) -> Iterator[None]:
    _reset_state_for_tests()
    monkeypatch.setattr(ad_mod, "_get_redis", lambda: None)
    yield
    _reset_state_for_tests()


def _detector(**kw) -> SendRateAnomalyDetector:
    return SendRateAnomalyDetector(
        anomaly_multiplier=kw.get("anomaly_multiplier", 5.0),
        block_multiplier=kw.get("block_multiplier", 10.0),
        recent_window_s=kw.get("recent_window_s", 3600),
        baseline_window_s=kw.get("baseline_window_s", 24 * 3600),
        min_baseline_sends=kw.get("min_baseline_sends", 3),
    )


def test_no_baseline_means_allow():
    d = _detector(min_baseline_sends=3)
    verdict = d.check_send(ecosystem_id=1, channel="email", agent_id=1)
    assert verdict.action == AnomalyAction.ALLOW
    assert verdict.is_anomalous is False


def test_normal_rate_means_allow(monkeypatch):
    d = _detector()
    args = dict(ecosystem_id=1, channel="email", agent_id=1)
    fake_now = [time.time()]
    monkeypatch.setattr(ad_mod.time, "time", lambda: fake_now[0])

    # 12 historical sends spread from -2h to -24h (none in the 1h recent
    # window). baseline_count = 12 → baseline_rate ≈ 0.5/h.
    for i in range(1, 13):
        d.record_send(timestamp=fake_now[0] - i * 3600 * 2, **args)

    # 1 send in the last hour. recent_rate = 1/h, ratio = 2x → ALLOW.
    d.record_send(**args)

    verdict = d.check_send(**args)
    assert verdict.action == AnomalyAction.ALLOW


def test_warn_when_rate_exceeds_anomaly_multiplier(monkeypatch):
    d = _detector(anomaly_multiplier=5.0, block_multiplier=20.0)
    args = dict(ecosystem_id=1, channel="email", agent_id=1)
    fake_now = [time.time()]
    monkeypatch.setattr(ad_mod.time, "time", lambda: fake_now[0])

    # Baseline: 24 sends over 24 hours = 1/h.
    for i in range(24):
        d.record_send(timestamp=fake_now[0] - i * 3600, **args)
    # Recent: 8 sends in the last hour (= 8/h, 8× baseline).
    for _ in range(8):
        d.record_send(**args)

    verdict = d.check_send(**args)
    assert verdict.is_anomalous is True
    assert verdict.action == AnomalyAction.WARN
    assert verdict.multiplier >= 5.0


def test_block_when_block_mode_and_rate_over_block_multiplier(monkeypatch):
    d = _detector(anomaly_multiplier=5.0, block_multiplier=10.0)
    args = dict(ecosystem_id=1, channel="email", agent_id=1)
    fake_now = [time.time()]
    monkeypatch.setattr(ad_mod.time, "time", lambda: fake_now[0])

    # Baseline 1/h, recent 15/h.
    for i in range(24):
        d.record_send(timestamp=fake_now[0] - i * 3600, **args)
    for _ in range(15):
        d.record_send(**args)

    verdict = d.check_send(action_mode="block", **args)
    assert verdict.action == AnomalyAction.BLOCK
    # Same conditions in warn mode → just WARN, not BLOCK.
    verdict_warn = d.check_send(action_mode="warn", **args)
    assert verdict_warn.action == AnomalyAction.WARN


def test_isolation_per_channel_and_agent(monkeypatch):
    d = _detector(anomaly_multiplier=5.0)
    fake_now = [time.time()]
    monkeypatch.setattr(ad_mod.time, "time", lambda: fake_now[0])

    eco1_email_a1 = dict(ecosystem_id=1, channel="email", agent_id=1)
    eco1_sms_a1 = dict(ecosystem_id=1, channel="sms", agent_id=1)
    eco1_email_a2 = dict(ecosystem_id=1, channel="email", agent_id=2)

    # Build baseline + anomalous burst for agent 1 on email.
    for i in range(24):
        d.record_send(timestamp=fake_now[0] - i * 3600, **eco1_email_a1)
    for _ in range(20):
        d.record_send(**eco1_email_a1)

    assert d.check_send(**eco1_email_a1).is_anomalous is True
    # Different channel, same tenant + agent — clean.
    assert d.check_send(**eco1_sms_a1).action == AnomalyAction.ALLOW
    # Same channel + tenant, different agent — clean.
    assert d.check_send(**eco1_email_a2).action == AnomalyAction.ALLOW
