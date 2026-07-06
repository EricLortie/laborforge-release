"""Tests for merged platform + ecosystem degradation on discover surfaces."""

from types import SimpleNamespace

import pytest

from modules.api.public.status import _merge_discovery_degradation


@pytest.mark.parametrize(
    "eco,plat,expect_status,expect_degraded,expect_sources",
    [
        (None, None, "healthy", False, []),
        (
            None,
            SimpleNamespace(status="degraded", reason="LLM budget"),
            "degraded",
            True,
            ["platform"],
        ),
        (
            SimpleNamespace(status="healthy", reason=None),
            SimpleNamespace(status="degraded", reason="No credits"),
            "degraded",
            True,
            ["platform"],
        ),
        (
            SimpleNamespace(status="disabled", reason="Paused"),
            None,
            "disabled",
            True,
            ["ecosystem"],
        ),
        (
            SimpleNamespace(status="healthy", reason=None),
            SimpleNamespace(status="disabled", reason=None),
            "disabled",
            True,
            ["platform"],
        ),
        (
            SimpleNamespace(status="disabled", reason="Tenant"),
            SimpleNamespace(status="degraded", reason="Global"),
            "disabled",
            True,
            ["platform", "ecosystem"],
        ),
        (
            SimpleNamespace(status="degraded", reason="Local"),
            SimpleNamespace(status="degraded", reason="Global"),
            "degraded",
            True,
            ["platform", "ecosystem"],
        ),
    ],
)
def test_merge_discovery_degradation(eco, plat, expect_status, expect_degraded, expect_sources):
    out = _merge_discovery_degradation(eco, plat)
    assert out["status"] == expect_status
    assert out["is_degraded"] is expect_degraded
    assert out.get("sources") == expect_sources
    if expect_status == "healthy":
        assert out["reason"] is None
        assert out.get("health_detail") is None
    else:
        assert "health_detail" in out
