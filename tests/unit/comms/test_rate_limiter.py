"""Unit tests for the P1-2 token-bucket rate limiter."""

from __future__ import annotations

import time
from typing import Iterator

import pytest

from modules.comms.reliability import rate_limiter as rl_mod
from modules.comms.reliability.rate_limiter import (
    AcquisitionResult,
    DEFAULT_BURST,
    DEFAULT_REFILL_PER_SECOND,
    ProviderRateLimiter,
    _reset_state_for_tests,
    resolve_rate_config,
)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch) -> Iterator[None]:
    _reset_state_for_tests()
    # Force in-memory mode (no Redis).
    monkeypatch.setattr(
        "modules.comms.reliability.circuit_breaker._get_redis",
        lambda: None,
    )
    yield
    _reset_state_for_tests()


# ----- config resolution --------------------------------------------------


def test_resolve_rate_config_defaults_when_none():
    refill, burst = resolve_rate_config(provider_rate_config=None)
    assert refill == DEFAULT_REFILL_PER_SECOND
    assert burst == DEFAULT_BURST


def test_resolve_rate_config_from_yaml_shape():
    refill, burst = resolve_rate_config(
        provider_rate_config={"per_second": 80, "burst": 100},
    )
    assert refill == 80.0
    assert burst == 100.0


def test_resolve_rate_config_burst_defaults_to_per_second():
    refill, burst = resolve_rate_config(
        provider_rate_config={"per_second": 50},
    )
    assert refill == 50.0
    assert burst == 50.0


def test_resolve_rate_config_bad_per_second_falls_back():
    refill, _ = resolve_rate_config(
        provider_rate_config={"per_second": "not-a-number"},
    )
    assert refill == DEFAULT_REFILL_PER_SECOND


def test_resolve_rate_config_bad_burst_falls_back():
    _, burst = resolve_rate_config(
        provider_rate_config={"per_second": 50, "burst": "nope"},
    )
    assert burst == 50.0  # falls back to per_second


# ----- token bucket: basic acquire ----------------------------------------


def test_first_acquire_returns_allowed_with_full_burst_minus_one():
    limiter = ProviderRateLimiter()
    result = limiter.acquire(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        refill_per_second=10.0, burst=10.0,
    )
    assert result.allowed is True
    assert result.tokens_remaining == pytest.approx(9.0)
    assert result.wait_seconds == 0.0


def test_burst_exhaustion_blocks_with_wait_time(monkeypatch):
    limiter = ProviderRateLimiter()
    fake_now = [time.time()]
    monkeypatch.setattr(rl_mod.time, "time", lambda: fake_now[0])

    args = dict(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        refill_per_second=10.0, burst=5.0,
    )
    # Burn the burst.
    for _ in range(5):
        r = limiter.acquire(**args)
        assert r.allowed is True

    # Sixth acquire blocks; wait should be ~0.1s (1 token / 10 per second).
    blocked = limiter.acquire(**args)
    assert blocked.allowed is False
    assert blocked.wait_seconds == pytest.approx(0.1, abs=0.01)


def test_refill_restores_tokens_over_time(monkeypatch):
    limiter = ProviderRateLimiter()
    fake_now = [time.time()]
    monkeypatch.setattr(rl_mod.time, "time", lambda: fake_now[0])

    args = dict(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        refill_per_second=10.0, burst=5.0,
    )
    # Drain to empty.
    for _ in range(5):
        limiter.acquire(**args)
    blocked = limiter.acquire(**args)
    assert blocked.allowed is False

    # Advance 1 second → 10 tokens refilled, capped at burst=5.
    fake_now[0] += 1.0
    after_wait = limiter.acquire(**args)
    assert after_wait.allowed is True
    assert after_wait.tokens_remaining == pytest.approx(4.0)  # 5 - 1 just spent


def test_isolation_per_tenant_channel_provider():
    limiter = ProviderRateLimiter()
    # Drain ecosystem 1's bucket.
    args1 = dict(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        refill_per_second=10.0, burst=2.0,
    )
    for _ in range(2):
        limiter.acquire(**args1)
    assert limiter.acquire(**args1).allowed is False

    # Different ecosystem — fresh bucket.
    args2 = dict(args1, ecosystem_id=2)
    assert limiter.acquire(**args2).allowed is True

    # Same ecosystem, different channel — fresh bucket.
    args3 = dict(args1, channel="whatsapp")
    assert limiter.acquire(**args3).allowed is True

    # Same ecosystem, same channel, different provider — fresh bucket.
    args4 = dict(args1, provider_name="other")
    assert limiter.acquire(**args4).allowed is True


def test_zero_refill_rate_skips_rate_limiting():
    """Degenerate config (refill_per_second <= 0) should treat the
    bucket as effectively infinite — better to let the breaker catch
    real upstream errors than refuse every send for a YAML typo."""
    limiter = ProviderRateLimiter()
    for _ in range(50):
        r = limiter.acquire(
            ecosystem_id=1, channel="sms", provider_name="twilio",
            refill_per_second=0.0, burst=0.0,
        )
        assert r.allowed is True


def test_burst_capped_at_max_no_overflow(monkeypatch):
    """Long idle period should not let the bucket overflow above burst."""
    limiter = ProviderRateLimiter()
    fake_now = [time.time()]
    monkeypatch.setattr(rl_mod.time, "time", lambda: fake_now[0])

    args = dict(
        ecosystem_id=1, channel="sms", provider_name="twilio",
        refill_per_second=10.0, burst=5.0,
    )
    # Burn one to initialize the bucket.
    limiter.acquire(**args)

    # Advance 1 hour — refill would compute to 36000, but cap is 5.
    fake_now[0] += 3600.0
    r = limiter.acquire(**args)
    assert r.allowed is True
    assert r.tokens_remaining == pytest.approx(4.0)  # 5 cap - 1 just spent
