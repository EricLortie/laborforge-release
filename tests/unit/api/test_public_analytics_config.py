"""Tests for GET /api/public/analytics-config."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from modules.constants import ADMIN_ECOSYSTEM_ID


def test_analytics_config_includes_privacy_settings():
    from runtime.api import app

    admin = SimpleNamespace(
        id=ADMIN_ECOSYSTEM_ID,
        slug="admin",
        ga_measurement_id="G-PUBLICTEST1",
        settings={
            "analytics": {
                "ga4": {
                    "privacy": {"respect_dnt": True, "anonymize_ip": True},
                    "tracking": {"page_views": True},
                    "debug_mode": False,
                }
            }
        },
    )

    mock_db = MagicMock()

    with patch("modules.database.get_db", return_value=iter([mock_db])):
        with patch("modules.seed_gcp_analytics.get_ga_config") as mock_get_ga:
            mock_get_ga.return_value = {
                "measurement_id": "G-PUBLICTEST1",
                "tracking": {"page_views": True},
                "privacy": {"respect_dnt": True, "anonymize_ip": True},
                "debug_mode": False,
            }
            client = TestClient(app)
            response = client.get("/api/public/analytics-config")

    assert response.status_code == 200
    body = response.json()
    assert body["system_ga_measurement_id"] == "G-PUBLICTEST1"
    assert body["privacy"]["respect_dnt"] is True
    assert body["browser_tracking_enabled"] is True
