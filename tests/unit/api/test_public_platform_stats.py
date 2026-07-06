"""Unit tests for snapshot-first ``GET /api/public/stats``."""

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.api.public import status as status_module


@pytest.fixture(autouse=True)
def _clear_public_stats_cache():
    status_module._PUBLIC_STATS_CACHE.clear()
    status_module._PUBLIC_STATS_CACHE.update({"ts": 0.0, "etag": "", "payload": None})
    yield
    status_module._PUBLIC_STATS_CACHE.clear()
    status_module._PUBLIC_STATS_CACHE.update({"ts": 0.0, "etag": "", "payload": None})


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(status_module.router, prefix="/api/public")
    return TestClient(app)


def test_stats_returns_snapshot_payload_with_meta(client):
    mock_stats = {
        "entities": {"agents": 5, "ecosystems": 2},
        "engagement": {"conversations": 10, "messages": 100},
        "_flat": {"agents": 5, "conversations": 10},
    }
    mock_meta = {
        "source": "snapshot",
        "snapshot_at": "2026-06-01T12:00:00+00:00",
        "snapshot_id": 42,
    }
    with patch.object(
        status_module,
        "resolve_public_platform_stats",
        return_value=(mock_stats, mock_meta),
    ):
        response = client.get("/api/public/stats")

    assert response.status_code == 200
    body = response.json()
    assert body["_meta"]["source"] == "snapshot"
    assert body["_meta"]["snapshot_id"] == 42
    assert body["entities"]["agents"] == 5
    assert response.headers.get("ETag")
    assert "max-age" in response.headers.get("Cache-Control", "")


def test_stats_live_fallback_meta(client):
    mock_stats = {
        "entities": {"agents": 0},
        "engagement": {"conversations": 0},
        "_flat": {},
    }
    mock_meta = {"source": "live", "snapshot_at": None, "snapshot_id": None}
    with patch.object(
        status_module,
        "resolve_public_platform_stats",
        return_value=(mock_stats, mock_meta),
    ):
        response = client.get("/api/public/stats")

    assert response.status_code == 200
    assert response.json()["_meta"]["source"] == "live"


def test_stats_304_on_matching_etag(client):
    mock_stats = {
        "entities": {"agents": 1},
        "engagement": {"conversations": 1},
        "_flat": {"agents": 1},
    }
    mock_meta = {"source": "snapshot", "snapshot_at": "2026-06-01T12:00:00+00:00", "snapshot_id": 1}
    with patch.object(
        status_module,
        "resolve_public_platform_stats",
        return_value=(mock_stats, mock_meta),
    ):
        first = client.get("/api/public/stats")
        etag = first.headers["ETag"]
        second = client.get("/api/public/stats", headers={"If-None-Match": etag})

    assert first.status_code == 200
    assert second.status_code == 304
