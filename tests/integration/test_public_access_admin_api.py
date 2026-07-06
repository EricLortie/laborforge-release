"""Integration tests for public-access observability admin APIs."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from modules.api.auth import get_current_superuser
from runtime.api import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def superuser_override():
    fake = SimpleNamespace(id=1, is_superuser=True, is_active=True)
    app.dependency_overrides[get_current_superuser] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_current_superuser, None)


class TestPublicAccessAdminAPI:
    def test_rate_limits_requires_auth(self, client: TestClient) -> None:
        response = client.get("/api/admin/public-access/rate-limits")
        assert response.status_code in (401, 403)

    def test_rate_limits_superuser(self, client: TestClient, superuser_override) -> None:
        _ = superuser_override
        with patch(
            "modules.api.public_access.list_active_rate_limit_windows",
            return_value=[{"id": 1, "identifier": "user_1", "depleted": False}],
        ):
            response = client.get("/api/admin/public-access/rate-limits")
        assert response.status_code == 200
        body = response.json()
        assert "items" in body
        assert len(body["items"]) == 1

    def test_rate_limit_events_superuser(self, client: TestClient, superuser_override) -> None:
        _ = superuser_override
        with patch(
            "modules.api.public_access.list_rate_limit_events",
            return_value={"total": 0, "items": []},
        ):
            response = client.get("/api/admin/public-access/rate-limit-events?hours=24")
        assert response.status_code == 200
        assert response.json()["items"] == []

    def test_correlation_superuser(self, client: TestClient, superuser_override) -> None:
        _ = superuser_override
        with patch(
            "modules.api.public_access.get_public_access_correlation",
            return_value={
                "success": True,
                "window": None,
                "recent_chat_starts": 0,
                "recent_events_by_trigger": {},
                "linked_conversations": [],
            },
        ):
            response = client.get("/api/admin/public-access/correlation?agent_id=1")
        assert response.status_code == 200
        assert response.json()["success"] is True
