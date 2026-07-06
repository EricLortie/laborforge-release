"""Unit tests for the analytics read-provider factory.

Hermetic: the property-ID resolver and the GA client are mocked; verifies the
graceful-absence contract (no provider configured -> None) and the GA4 adapter
threading. No DB, GA dependency, creds, or network.
"""
import modules.seed_gcp_analytics as sga
import modules.services.ga_analytics_client as gac
from modules.providers import analytics as ap


def test_provider_none_when_unconfigured(monkeypatch):
    # get_analytics_provider lazily imports get_ga_property_id from seed_gcp_analytics.
    monkeypatch.setattr(sga, "get_ga_property_id", lambda db, ecosystem_id=None: None)
    assert ap.get_analytics_provider(db=None) is None


def test_provider_ga4_when_configured(monkeypatch):
    monkeypatch.setattr(sga, "get_ga_property_id", lambda db, ecosystem_id=None: "123456789")
    provider = ap.get_analytics_provider(db=None)
    assert isinstance(provider, ap.GoogleAnalyticsProvider)
    assert provider.property_id == "123456789"


def test_ga4_adapter_threads_args_to_client(monkeypatch):
    captured = {}

    def fake_fetch(property_id, window="28d", *, ecosystem=None, ecosystem_dimension=None, **kw):
        captured.update(property_id=property_id, window=window, ecosystem=ecosystem)
        return gac.AudienceReport(available=True, property_id=property_id)

    monkeypatch.setattr(ap, "fetch_audience", fake_fetch)
    provider = ap.GoogleAnalyticsProvider("123456789")
    report = provider.fetch_audience("7d", ecosystem_slug="hipster")

    assert report.available is True
    assert captured == {"property_id": "123456789", "window": "7d", "ecosystem": "hipster"}
