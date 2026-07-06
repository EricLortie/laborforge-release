"""Unit tests for snapshot-backed ``GET /api/public/sbom/platform-summary``."""

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.api import sbom as sbom_module


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(sbom_module.router, prefix="/api")
    return TestClient(app)


def test_platform_summary_reads_snapshot_composition(client):
    composition = {
        "format": "CycloneDX 1.6",
        "ecosystems": 2,
        "total_components": 50,
        "total_services": 10,
        "component_types": {"application": 20},
        "signature_coverage_pct": 80.0,
        "ecosystems_detail": [],
    }
    with patch.object(
        sbom_module,
        "_read_platform_composition_from_snapshot",
        return_value=(composition, "2026-06-01T12:00:00+00:00"),
    ):
        response = client.get("/api/public/sbom/platform-summary")

    assert response.status_code == 200
    body = response.json()
    assert body["total_components"] == 50
    assert body["_meta"]["source"] == "snapshot"
    assert body["_meta"]["snapshot_at"] == "2026-06-01T12:00:00+00:00"
    assert "max-age" in response.headers.get("Cache-Control", "")


def test_platform_summary_live_fallback(client):
    composition = {
        "format": "CycloneDX 1.6",
        "ecosystems": 1,
        "total_components": 5,
        "total_services": 1,
        "component_types": {},
        "signature_coverage_pct": 0,
        "ecosystems_detail": [],
    }
    with patch.object(
        sbom_module,
        "_read_platform_composition_from_snapshot",
        return_value=(None, None),
    ), patch.object(
        sbom_module,
        "build_public_platform_composition_summary",
        return_value=composition,
    ):
        response = client.get("/api/public/sbom/platform-summary")

    assert response.status_code == 200
    body = response.json()
    assert body["_meta"]["source"] == "live"
    assert body["total_components"] == 5
