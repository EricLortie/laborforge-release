"""Unit tests for the generic over-time rate engine — no DB required."""
from modules.services.metrics.rates import RATE_SPECS, compute_rate


def test_compute_rate_per_minute():
    # 30 events over a 900s (15-min) window → average per minute = 30 / 15.
    assert compute_rate(30, 900, "min") == 2.0


def test_compute_rate_per_hour():
    # 12 over a 3600s window → 12 per hour (the window == 1 hour).
    assert compute_rate(12, 3600, "hr") == 12.0


def test_compute_rate_zero_and_no_div_by_zero():
    assert compute_rate(0, 900, "min") == 0.0
    assert compute_rate(5, 0, "sec") == 5.0  # window clamped to ≥1s


def test_rate_specs_have_unique_keys():
    keys = [s.key for s in RATE_SPECS]
    assert len(keys) == len(set(keys))


def test_messages_is_platform_only():
    # messages reach ecosystem only via a join → documented as platform-only.
    msg = next(s for s in RATE_SPECS if s.key == "messages")
    assert msg.eco_attr is None


def test_per_ecosystem_specs_declare_eco_attr():
    for key in ("actions", "conversations", "workflows"):
        spec = next(s for s in RATE_SPECS if s.key == key)
        assert spec.eco_attr, f"{key} should be per-ecosystem capable"
