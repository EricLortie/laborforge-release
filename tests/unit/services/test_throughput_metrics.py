"""Unit tests for the throughput (rate) metric math — no DB required."""
from modules.services.metrics.throughput import (
    DEFAULT_WINDOW_SECONDS,
    MAX_WINDOW_SECONDS,
    MIN_WINDOW_SECONDS,
    ThroughputMetricsCollector,
    clamp_window,
)


def test_compute_rates_basic():
    # 30,000 tokens and $0.60 over a 300s (5 min) window.
    rates = ThroughputMetricsCollector.compute_rates(30_000, 0.60, 300)
    assert rates["tokens_per_sec"] == 100.0          # 30000 / 300
    assert rates["cost_per_min"] == 0.12             # 0.60 / (300/60) = 0.60 / 5


def test_compute_rates_zero_activity():
    rates = ThroughputMetricsCollector.compute_rates(0, 0.0, 300)
    assert rates["tokens_per_sec"] == 0.0
    assert rates["cost_per_min"] == 0.0


def test_compute_rates_never_divides_by_zero():
    # A degenerate window must not raise.
    rates = ThroughputMetricsCollector.compute_rates(100, 1.0, 0)
    assert rates["tokens_per_sec"] == 100.0          # clamped to 1s
    assert rates["cost_per_min"] == 60.0


def test_clamp_window_bounds():
    assert clamp_window(5) == MIN_WINDOW_SECONDS
    assert clamp_window(10_000) == MAX_WINDOW_SECONDS
    assert clamp_window(300) == 300
    assert clamp_window("not-a-number") == DEFAULT_WINDOW_SECONDS
