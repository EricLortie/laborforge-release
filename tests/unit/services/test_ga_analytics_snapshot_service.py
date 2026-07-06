"""Unit tests for GaAnalyticsSnapshotService.

Hermetic: a fake DB captures the row; the provider is faked. Verifies the
fail-soft contract (unavailable fetch -> no write) and field mapping. No real DB
or network (the real-Postgres roundtrip is covered by the Phase 2 migration smoke).
"""
from modules.services.ga_analytics_client import AudienceReport
from modules.services.ga_analytics_snapshot_service import GaAnalyticsSnapshotService


class FakeDB:
    def __init__(self):
        self.added = []
        self.committed = 0

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.committed += 1


class FakeProvider:
    property_id = "555555"

    def __init__(self, report):
        self._report = report
        self.calls = []

    def fetch_audience(self, window="28d", *, ecosystem_slug=None):
        self.calls.append((window, ecosystem_slug))
        return self._report


def test_generate_and_save_persists_available():
    db = FakeDB()
    report = AudienceReport(
        available=True, property_id="555555", window="28d",
        metrics={"sessions": 3.0}, top_pages=[{"key": "/x", "value": 1.0}],
        top_countries=[], fetch_ms=10,
    )
    svc = GaAnalyticsSnapshotService(db)
    row = svc.generate_and_save(FakeProvider(report), scope="platform", window="28d")

    assert row is not None
    assert db.added == [row]
    assert db.committed == 1
    assert row.scope == "platform"
    assert row.window == "28d"
    assert row.property_id == "555555"
    assert row.metrics == {"sessions": 3.0}
    assert row.breakdowns == {"topPages": [{"key": "/x", "value": 1.0}], "topCountries": []}
    assert row.generation_ms == 10


def test_generate_and_save_skips_unavailable():
    db = FakeDB()
    svc = GaAnalyticsSnapshotService(db)
    row = svc.generate_and_save(FakeProvider(AudienceReport(available=False, error="down")), scope="platform")

    assert row is None
    assert db.added == []
    assert db.committed == 0


def test_generate_and_save_ecosystem_scope_threads_slug():
    db = FakeDB()
    report = AudienceReport(available=True, property_id="555555", metrics={}, top_pages=[], top_countries=[])
    provider = FakeProvider(report)
    svc = GaAnalyticsSnapshotService(db)
    row = svc.generate_and_save(
        provider, scope="ecosystem", window="7d", ecosystem_id=42, ecosystem_slug="hipster"
    )

    assert provider.calls == [("7d", "hipster")]
    assert row.scope == "ecosystem"
    assert row.ecosystem_id == 42
    assert row.window == "7d"
