"""Unit tests for the per-(tenant, channel, provider) circuit breaker.

In-memory mode is forced via monkey-patch so these never touch Redis.
"""

from __future__ import annotations

import time
from typing import Iterator

import pytest

from modules.comms.reliability import circuit_breaker as cb_mod
from modules.comms.reliability.circuit_breaker import (
    BreakerConfig,
    BreakerState,
    ProviderCircuitBreaker,
    _reset_state_for_tests,
)


@pytest.fixture(autouse=True)
def _isolate_state(monkeypatch) -> Iterator[None]:
    _reset_state_for_tests()
    # Force in-memory mode regardless of host Redis availability.
    monkeypatch.setattr(cb_mod, "_get_redis", lambda: None)
    yield
    _reset_state_for_tests()


def _breaker(threshold: int = 3, window_s: int = 60, cooldown_s: int = 30) -> ProviderCircuitBreaker:
    return ProviderCircuitBreaker(
        default_config=BreakerConfig(
            failure_threshold=threshold,
            failure_window_s=window_s,
            cooldown_s=cooldown_s,
        ),
    )


# ----- closed → open transition -------------------------------------------


def test_breaker_starts_closed():
    b = _breaker()
    assert not b.is_open(ecosystem_id=1, channel="email", provider_name="sendgrid")
    assert b.state_of(
        ecosystem_id=1, channel="email", provider_name="sendgrid"
    ) == BreakerState.CLOSED


def test_breaker_trips_at_threshold():
    b = _breaker(threshold=3)
    args = dict(ecosystem_id=1, channel="email", provider_name="sendgrid")
    # First two failures don't trip.
    assert b.record_failure(error="oops", **args) is False
    assert b.record_failure(error="oops", **args) is False
    # Third tips it over.
    assert b.record_failure(error="oops", **args) is True
    assert b.is_open(**args) is True


def test_failures_outside_window_dont_count(monkeypatch):
    b = _breaker(threshold=3, window_s=10)
    args = dict(ecosystem_id=1, channel="email", provider_name="sendgrid")

    real_time = time.time
    fake_now = [real_time()]
    monkeypatch.setattr(cb_mod.time, "time", lambda: fake_now[0])

    b.record_failure(error="x", **args)
    fake_now[0] += 30  # outside window
    b.record_failure(error="x", **args)
    b.record_failure(error="x", **args)
    # First failure rolled out → only 2 in window → still closed.
    assert b.is_open(**args) is False


# ----- open → half_open → closed -------------------------------------------


def test_open_breaker_half_opens_after_cooldown(monkeypatch):
    b = _breaker(threshold=2, cooldown_s=60)
    args = dict(ecosystem_id=1, channel="email", provider_name="sendgrid")

    real_time = time.time
    fake_now = [real_time()]
    monkeypatch.setattr(cb_mod.time, "time", lambda: fake_now[0])

    b.record_failure(error="x", **args)
    b.record_failure(error="x", **args)
    assert b.is_open(**args) is True

    # Advance past cooldown.
    fake_now[0] += 90
    # is_open transitions to HALF_OPEN and returns False to let probe through.
    assert b.is_open(**args) is False
    assert b.state_of(**args) == BreakerState.HALF_OPEN


def test_half_open_success_closes(monkeypatch):
    b = _breaker(threshold=2, cooldown_s=10)
    args = dict(ecosystem_id=1, channel="email", provider_name="sendgrid")

    fake_now = [time.time()]
    monkeypatch.setattr(cb_mod.time, "time", lambda: fake_now[0])

    b.record_failure(error="x", **args)
    b.record_failure(error="x", **args)
    fake_now[0] += 30
    b.is_open(**args)  # transitions to half_open

    assert b.record_success(**args) is True
    assert b.state_of(**args) == BreakerState.CLOSED


def test_half_open_failure_reopens(monkeypatch):
    b = _breaker(threshold=2, cooldown_s=10)
    args = dict(ecosystem_id=1, channel="email", provider_name="sendgrid")

    fake_now = [time.time()]
    monkeypatch.setattr(cb_mod.time, "time", lambda: fake_now[0])

    b.record_failure(error="x", **args)
    b.record_failure(error="x", **args)
    fake_now[0] += 30
    b.is_open(**args)  # → half_open

    assert b.record_failure(error="probe-failed", **args) is True
    assert b.state_of(**args) == BreakerState.OPEN


# ----- isolation -----------------------------------------------------------


def test_breakers_are_isolated_per_tenant_channel_provider():
    b = _breaker(threshold=2)
    # Trip provider A in eco 1 / email.
    a = dict(ecosystem_id=1, channel="email", provider_name="sendgrid")
    b.record_failure(error="x", **a)
    b.record_failure(error="x", **a)
    assert b.is_open(**a) is True

    # Different provider, same tenant/channel — still closed.
    other = dict(ecosystem_id=1, channel="email", provider_name="postmark")
    assert b.is_open(**other) is False
    # Different tenant — still closed.
    other_tenant = dict(ecosystem_id=2, channel="email", provider_name="sendgrid")
    assert b.is_open(**other_tenant) is False
    # Different channel — still closed.
    other_channel = dict(ecosystem_id=1, channel="sms", provider_name="sendgrid")
    assert b.is_open(**other_channel) is False


def test_per_provider_config_overrides_default():
    b = ProviderCircuitBreaker(
        per_provider_config={"twitchy": BreakerConfig(failure_threshold=1, cooldown_s=10)},
        default_config=BreakerConfig(failure_threshold=10),
    )
    args = dict(ecosystem_id=1, channel="messaging", provider_name="twitchy")
    # Twitchy trips on the first failure; default would need 10.
    assert b.record_failure(error="x", **args) is True
