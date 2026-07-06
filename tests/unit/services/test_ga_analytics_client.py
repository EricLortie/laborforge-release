"""Unit tests for the GA4 Data API read client.

Hermetic: exercises the pure parsers + fail-soft guards with no
`google-analytics-data` dependency, GCP credentials, or network. The module
imports the library lazily, so these run before any image rebuild.
"""
from types import SimpleNamespace

from modules.services import ga_analytics_client as gac


def _row(metric_values, dimension_values=None):
    return SimpleNamespace(
        metric_values=[SimpleNamespace(value=v) for v in metric_values],
        dimension_values=[SimpleNamespace(value=v) for v in (dimension_values or [])],
    )


def test_parse_totals_maps_metrics_in_order():
    out = gac._parse_totals([_row(["123", "45.6"])], ["sessions", "engagementRate"])
    assert out == {"sessions": 123.0, "engagementRate": 45.6}


def test_parse_totals_empty_rows_zeros():
    assert gac._parse_totals([], ["sessions", "activeUsers"]) == {"sessions": 0.0, "activeUsers": 0.0}


def test_parse_totals_tolerates_short_row():
    out = gac._parse_totals([_row(["10"])], ["sessions", "newUsers"])
    assert out["sessions"] == 10.0
    assert out["newUsers"] == 0.0


def test_parse_dimension_builds_key_value():
    rows = [_row(["88"], ["/stats"]), _row(["12"], ["/status"])]
    assert gac._parse_dimension(rows) == [
        {"key": "/stats", "value": 88.0},
        {"key": "/status", "value": 12.0},
    ]


def test_parse_dimension_skips_malformed():
    assert gac._parse_dimension([_row([], []), _row(["5"], ["/ok"])]) == [{"key": "/ok", "value": 5.0}]


def test_normalize_property():
    assert gac._normalize_property("123") == "properties/123"
    assert gac._normalize_property("properties/123") == "properties/123"


def test_fetch_audience_no_property_unavailable():
    r = gac.fetch_audience("")
    assert r.available is False and r.error


def test_fetch_audience_bad_window_unavailable():
    r = gac.fetch_audience("123", window="99y")
    assert r.available is False
    assert "window" in (r.error or "")


def test_fetch_audience_missing_dep_is_fail_soft():
    # No google-analytics-data / creds in the test env: the lazy import (or the
    # API call) raises -> caught -> available=False, never an ImportError.
    r = gac.fetch_audience("123", window="28d")
    assert r.available is False
    assert r.property_id == "properties/123"
    assert r.error


def test_to_dict_shape():
    d = gac.AudienceReport(available=True, property_id="properties/1", window="7d",
                           metrics={"sessions": 1.0}).to_dict()
    assert d["available"] is True
    assert d["propertyId"] == "properties/1"
    assert d["window"] == "7d"
    assert d["metrics"]["sessions"] == 1.0
