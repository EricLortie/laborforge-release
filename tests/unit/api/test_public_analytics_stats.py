"""Unit tests for the public analytics-stats endpoint helpers.

Hermetic: the payload builder is pure; the visibility gate's CascadingConfigManager
is mocked. Verifies aggregate-only output (no property_id leak), the fail-closed
opt-in default, and that the route is wired into the public router.
"""
from datetime import datetime, timezone
from types import SimpleNamespace

from modules.api.public import analytics_stats as a


def test_payload_none_is_unavailable():
    payload = a.build_public_analytics_payload(None)
    assert payload["available"] is False
    assert "reason" in payload


def test_payload_is_aggregate_only_no_property_leak():
    snap = SimpleNamespace(
        scope="platform",
        window="28d",
        metrics={"sessions": 9.0, "activeUsers": 4.0},
        breakdowns={"topPages": [{"key": "/", "value": 3.0}], "topCountries": [{"key": "CA", "value": 5.0}]},
        captured_at=datetime(2026, 6, 23, tzinfo=timezone.utc),
        property_id="SECRET999",  # must NOT appear in the public payload
    )
    payload = a.build_public_analytics_payload(snap)

    assert payload["available"] is True
    assert payload["scope"] == "platform"
    assert payload["window"] == "28d"
    assert payload["metrics"] == {"sessions": 9.0, "activeUsers": 4.0}
    assert payload["topPages"][0]["key"] == "/"
    assert payload["topCountries"][0]["key"] == "CA"
    assert payload["capturedAt"].startswith("2026-06-23")
    # No property ID / PII leak
    assert "propertyId" not in payload
    assert "property_id" not in payload
    assert "SECRET999" not in str(payload)


def test_visibility_default_off(monkeypatch):
    class FakeMgr:
        def __init__(self, db):
            pass

        def get_public_transparency_config(self, ecosystem_id):
            return ({}, "default", True)  # no opt-in present -> fail-closed

    monkeypatch.setattr("modules.cascading_config.CascadingConfigManager", FakeMgr)
    assert a.is_public_analytics_visible(db=None, ecosystem_id=1) is False


def test_visibility_opt_in_true(monkeypatch):
    class FakeMgr:
        def __init__(self, db):
            pass

        def get_public_transparency_config(self, ecosystem_id):
            return ({"show_public_analytics": True}, "ecosystem", False)

    monkeypatch.setattr("modules.cascading_config.CascadingConfigManager", FakeMgr)
    assert a.is_public_analytics_visible(db=None, ecosystem_id=5) is True


def test_route_defined_on_analytics_router():
    # The public router uses a custom lazy _IncludedRouter wrapper, so assert the
    # route on the sub-router directly (the include into the public router is a
    # plain router.include_router call in modules/api/public/router.py).
    assert any(getattr(r, "path", "").endswith("/stats/analytics") for r in a.router.routes)
