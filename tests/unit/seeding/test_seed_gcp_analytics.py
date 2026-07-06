"""Tests for env-driven GA4 seeding (no hardcoded measurement IDs in YAML)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.seed_gcp_analytics import (
    _validate_measurement_id,
    seed_gcp_analytics,
    verify_ga_analytics_seed,
)


def test_validate_measurement_id_accepts_ga4_format():
    assert _validate_measurement_id("G-H2VMX8VP3V") is True
    assert _validate_measurement_id("UA-123456-1") is False
    assert _validate_measurement_id("") is False


def test_seed_gcp_analytics_applies_api_keys_yaml(monkeypatch, tmp_path):
    api_keys = tmp_path / "config" / "api_keys.yaml"
    api_keys.parent.mkdir(parents=True)
    api_keys.write_text(
        "google_analytics:\n  measurement_id: G-APIKEYS1234\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("modules.seed_gcp_analytics.PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("GA_MEASUREMENT_ID", raising=False)
    monkeypatch.delenv("LABORFORGE_GA_MEASUREMENT_IDS", raising=False)

    admin = SimpleNamespace(
        id=ADMIN_ECOSYSTEM_ID,
        slug="admin",
        ga_measurement_id=None,
        settings={},
    )

    db = MagicMock()
    db.query.return_value.all.return_value = [admin]
    db.query.return_value.filter.return_value.first.return_value = admin
    db.query.return_value.filter.return_value.count.return_value = 1

    summary = seed_gcp_analytics(db)

    assert summary["configured"] is True
    assert summary["source"] == "api_keys"
    assert admin.ga_measurement_id == "G-APIKEYS1234"


def test_seed_gcp_analytics_applies_env_measurement_id(monkeypatch, tmp_path):
    monkeypatch.setattr("modules.seed_gcp_analytics.PROJECT_ROOT", tmp_path)
    monkeypatch.setenv("GA_MEASUREMENT_ID", "G-TESTENV1234")
    monkeypatch.delenv("LABORFORGE_GA_MEASUREMENT_IDS", raising=False)

    admin = SimpleNamespace(
        id=ADMIN_ECOSYSTEM_ID,
        slug="admin",
        ga_measurement_id=None,
        settings={},
    )

    db = MagicMock()
    db.query.return_value.all.return_value = [admin]
    db.query.return_value.filter.return_value.first.return_value = admin
    db.query.return_value.filter.return_value.count.return_value = 1

    summary = seed_gcp_analytics(db)

    assert summary["configured"] is True
    assert summary["source"] == "env"
    assert admin.ga_measurement_id == "G-TESTENV1234"
    assert admin.settings.get("analytics", {}).get("ga4", {}).get("privacy", {}).get("respect_dnt") is True
    db.commit.assert_called()


def test_seed_gcp_analytics_skips_when_env_unset(monkeypatch, tmp_path):
    monkeypatch.setattr("modules.seed_gcp_analytics.PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("GA_MEASUREMENT_ID", raising=False)
    monkeypatch.delenv("LABORFORGE_GA_MEASUREMENT_IDS", raising=False)

    admin = SimpleNamespace(
        id=ADMIN_ECOSYSTEM_ID,
        slug="admin",
        ga_measurement_id=None,
        settings={},
    )

    db = MagicMock()
    db.query.return_value.all.return_value = [admin]
    db.query.return_value.filter.return_value.first.return_value = admin
    db.query.return_value.filter.return_value.count.return_value = 0

    summary = seed_gcp_analytics(db)

    assert summary["configured"] is False
    assert summary.get("skipped_reason") == "no_measurement_id"
    assert admin.ga_measurement_id is None


def test_verify_ga_analytics_seed_warns_on_production_without_id(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")

    admin = SimpleNamespace(id=ADMIN_ECOSYSTEM_ID, ga_measurement_id=None)
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = admin
    db.query.return_value.filter.return_value.count.return_value = 0

    result = verify_ga_analytics_seed(db)

    assert result["configured"] is False
    assert result["status"] == "missing"
    assert len(result["warnings"]) == 1


def test_verify_ga_analytics_seed_ok_when_configured(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("GA_MEASUREMENT_ID", "G-TESTENV1234")

    admin = SimpleNamespace(id=ADMIN_ECOSYSTEM_ID, ga_measurement_id="G-TESTENV1234")
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = admin
    db.query.return_value.filter.return_value.count.return_value = 1

    result = verify_ga_analytics_seed(db)

    assert result["configured"] is True
    assert result["status"] == "ok"
    assert result["warnings"] == []
