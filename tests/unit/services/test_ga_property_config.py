"""Unit tests for the GA4 property-ID seeding/config helpers (read path).

Hermetic: the pure helpers + the api_keys/env resolver (mocked); no DB or network.
"""
from types import SimpleNamespace

from modules import seed_gcp_analytics as sga


def test_validate_property_id():
    assert sga._validate_property_id("123456789") is True
    assert sga._validate_property_id("properties/123456789") is True
    assert sga._validate_property_id("G-ABC12345") is False  # measurement ID, not property
    assert sga._validate_property_id("") is False
    assert sga._validate_property_id("12345") is False  # too short


def test_apply_property_id_writes_settings():
    eco = SimpleNamespace(settings=None)
    sga._apply_property_id(eco, "123456789")
    assert eco.settings["analytics"]["ga4"]["property_id"] == "123456789"


def test_apply_property_id_preserves_existing_ga4():
    eco = SimpleNamespace(settings={"analytics": {"ga4": {"tracking": {"page_views": True}}}})
    sga._apply_property_id(eco, "999999")
    assert eco.settings["analytics"]["ga4"]["tracking"] == {"page_views": True}
    assert eco.settings["analytics"]["ga4"]["property_id"] == "999999"


def test_apply_property_id_noop_when_empty():
    eco = SimpleNamespace(settings={"k": "v"})
    sga._apply_property_id(eco, "")
    assert eco.settings == {"k": "v"}


def test_resolve_property_id_from_api_keys(monkeypatch):
    monkeypatch.setattr(sga, "_load_api_keys_ga_config", lambda: {"property_id": "123456789"})
    pid, source = sga._resolve_platform_property_id({})
    assert pid == "123456789"
    assert source == "api_keys"


def test_resolve_property_id_from_env(monkeypatch):
    monkeypatch.setattr(sga, "_load_api_keys_ga_config", lambda: {})
    monkeypatch.setenv("GA_PROPERTY_ID", "987654321")
    pid, source = sga._resolve_platform_property_id({})
    assert pid == "987654321"
    assert source == "env"


def test_resolve_property_id_none_when_unset(monkeypatch):
    monkeypatch.setattr(sga, "_load_api_keys_ga_config", lambda: {})
    monkeypatch.delenv("GA_PROPERTY_ID", raising=False)
    pid, source = sga._resolve_platform_property_id({})
    assert pid == ""
    assert source is None
