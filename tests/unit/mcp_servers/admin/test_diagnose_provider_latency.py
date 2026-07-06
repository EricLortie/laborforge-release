"""Unit tests for the latency-anomaly path in diagnose_provider_issue.

Background: on 2026-05-12 the platform's `diagnose_provider_issue` tool
reported ollama as "healthy" (health_score=0.75, circuit=closed) while
100% of ollama calls were timing out at the LiteLLM 300 s ceiling.

The diagnoser's prior logic looked only at circuit state, rate limits,
and auth errors. Every ollama failure classified as transient (the
correct classification for a connection-level timeout) so the circuit
breaker stayed closed and the diagnoser saw no signal. The retry storm
hid behind a "healthy" green light.

The fix pulls aggregate stats from `provider_call_attempts` and flags
latency anomalies / silent-failure patterns even when the circuit
hasn't tripped. These tests pin the new findings so a future refactor
can't silently regress to the false-healthy behavior.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest


@pytest.fixture
def mixin_instance():
    """Build an isolated instance of the diagnose method.

    The method lives on ``ProviderHealthToolsMixin`` which is composed
    into the admin MCP server. We instantiate just the mixin via a tiny
    subclass — none of its surrounding admin-server context is needed
    for the latency logic.
    """
    from modules.mcp_servers.admin.tools.provider_health import (
        ProviderHealthToolsMixin,
    )

    class _Standalone(ProviderHealthToolsMixin):
        pass

    return _Standalone()


def _fake_health(score: float = 0.75, error_rate: float = 0.0):
    """Stub for ProviderHealthService.get_health_score return."""
    class _Score:
        pass

    class _Circuit:
        class _Value:
            value = "closed"

        value = "closed"

    s = _Score()
    s.score = score
    s.error_rate = error_rate

    class _CircuitState:
        class _StateEnum:
            value = "closed"

        state = _StateEnum()
        failure_count = 0
        last_error_type = None
        opened_at = None
        can_attempt_recovery = "n/a"

    s.circuit_state = _CircuitState.state
    return s, _CircuitState()


def _patch_health_service():
    """Patch ProviderHealthService so the test never touches Redis / DB."""
    health, circuit = _fake_health()

    class _StubService:
        def get_health_score(self, provider, model):
            return health

        def get_circuit_state(self, provider, model=None):
            return circuit

        def is_rate_limited(self, provider, model):
            return False, 0

    return patch(
        "modules.services.provider_health_service.ProviderHealthService",
        return_value=_StubService(),
    )


# ---------------------------------------------------------------------------
# Latency anomaly — the headline new behavior
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_high_avg_latency_flags_anomaly(mixin_instance):
    """Avg latency at 267 s (observed 2026-05-12 ollama case) must surface."""
    bad_stats = {
        "attempts": 25,
        "avg_ms": 267_000,
        "max_ms": 301_800,
        "failures": 7,
        "failure_rate": 7 / 25,
        "window_minutes": 30,
    }

    with _patch_health_service(), patch(
        "modules.mcp_servers.admin.tools.provider_health._gather_recent_latency_stats",
        return_value=bad_stats,
    ):
        result = await mixin_instance.diagnose_provider_issue(
            provider="ollama", model="qwen2.5:14b"
        )

    latency_findings = [
        f for f in result["diagnosis"]["findings"] if f["type"] == "latency_anomaly"
    ]
    assert latency_findings, (
        "Expected a latency_anomaly finding when avg_ms is at the 300s ceiling, "
        "but findings were: " + str(result["diagnosis"]["findings"])
    )
    finding = latency_findings[0]
    assert finding["severity"] == "high"  # 267s > 120s threshold
    assert "267.0s" in finding["message"]
    # Diagnosis severity ratcheted up from the prior 'healthy' default.
    assert result["diagnosis"]["severity"] in ("high", "medium")


@pytest.mark.asyncio
async def test_silent_failure_pattern_with_closed_circuit(mixin_instance):
    """High failure_rate WITHOUT a tripped circuit must still flag.

    Every error transiently-classified is the 2026-05-12 case: 100% of
    calls fail, every failure retries, the circuit never opens, the
    diagnoser was blind. The new logic surfaces this independently.
    """
    bad_stats = {
        "attempts": 25,
        "avg_ms": 100,  # Fast even though failing — focus on failure ratio
        "max_ms": 200,
        "failures": 24,
        "failure_rate": 0.96,
        "window_minutes": 30,
    }

    with _patch_health_service(), patch(
        "modules.mcp_servers.admin.tools.provider_health._gather_recent_latency_stats",
        return_value=bad_stats,
    ):
        result = await mixin_instance.diagnose_provider_issue(
            provider="ollama", model="qwen2.5:14b"
        )

    silent_findings = [
        f for f in result["diagnosis"]["findings"] if f["type"] == "silent_failure_pattern"
    ]
    assert silent_findings, (
        "Expected silent_failure_pattern finding when failure_rate is 96% "
        "but circuit hasn't opened. Findings: " + str(result["diagnosis"]["findings"])
    )
    assert silent_findings[0]["severity"] == "high"
    assert result["diagnosis"]["severity"] in ("high", "critical")


# ---------------------------------------------------------------------------
# Guard rails — don't false-positive
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_healthy_latency_does_not_flag(mixin_instance):
    """Avg latency at 2s, 0% failures — leave the prior 'healthy' verdict."""
    good_stats = {
        "attempts": 50,
        "avg_ms": 2_000,
        "max_ms": 5_500,
        "failures": 0,
        "failure_rate": 0.0,
        "window_minutes": 30,
    }

    with _patch_health_service(), patch(
        "modules.mcp_servers.admin.tools.provider_health._gather_recent_latency_stats",
        return_value=good_stats,
    ):
        result = await mixin_instance.diagnose_provider_issue(
            provider="openrouter", model="anthropic/claude-3-haiku"
        )

    latency_findings = [
        f for f in result["diagnosis"]["findings"]
        if f["type"] in ("latency_anomaly", "silent_failure_pattern")
    ]
    assert latency_findings == [], (
        "A healthy provider must not trigger new latency findings. Got: "
        + str(latency_findings)
    )


@pytest.mark.asyncio
async def test_low_sample_does_not_flag(mixin_instance):
    """Below the 3-attempt floor we hold off — too noisy."""
    sparse_stats = {
        "attempts": 2,
        "avg_ms": 200_000,
        "max_ms": 300_000,
        "failures": 2,
        "failure_rate": 1.0,
        "window_minutes": 30,
    }

    with _patch_health_service(), patch(
        "modules.mcp_servers.admin.tools.provider_health._gather_recent_latency_stats",
        return_value=sparse_stats,
    ):
        result = await mixin_instance.diagnose_provider_issue(
            provider="ollama", model="qwen2.5:14b"
        )

    latency_findings = [
        f for f in result["diagnosis"]["findings"]
        if f["type"] in ("latency_anomaly", "silent_failure_pattern")
    ]
    assert latency_findings == [], (
        "Two-attempt window is too sparse — should not raise alarms. Got: "
        + str(latency_findings)
    )


@pytest.mark.asyncio
async def test_missing_stats_falls_through_to_prior_behavior(mixin_instance):
    """If the stats lookup returns None (e.g. table unreachable), the
    diagnoser falls back to the prior healthy/unhealthy logic — never raises.
    """
    with _patch_health_service(), patch(
        "modules.mcp_servers.admin.tools.provider_health._gather_recent_latency_stats",
        return_value=None,
    ):
        result = await mixin_instance.diagnose_provider_issue(
            provider="ollama", model="qwen2.5:14b"
        )

    # Doesn't raise, returns a normal-shape dict.
    assert "findings" in result["diagnosis"]
    assert "severity" in result["diagnosis"]
