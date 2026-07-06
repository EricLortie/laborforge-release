"""Unit tests for the public ``/api/public/capabilities`` capability-census endpoint.

Hermetic-ish: a tiny FastAPI app is built from just the ``capabilities`` router and exercised
with TestClient — no DB rows or full-app wiring needed. The route reads the real committed
artifact (``frontend/public/capability_census.json``), so these tests also guard that the
artifact stays present, well-formed, and internally consistent.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.api.public import capabilities as cap


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(cap.router)
    return TestClient(app)


def test_load_artifact_reads_committed_file():
    art = cap._load_artifact()
    assert art is not None, "frontend/public/capability_census.json should be committed"
    assert art["_meta"]["schemaVersion"] >= 1
    assert art["summary"]["capabilities"] > 0
    assert art["summary"]["domains"] > 0
    assert isinstance(art["domains"], list) and art["domains"]


def test_artifact_is_internally_consistent():
    """The summary counts must match the per-domain capability rows (so the public number
    can't silently drift from the matrix)."""
    art = cap._load_artifact()
    total = sum(len(d.get("capabilities", [])) for d in art["domains"])
    assert total == art["summary"]["capabilities"]
    # access-cell vocabulary is constrained
    valid = {"yes", "conditional", "none"}
    for d in art["domains"]:
        for c in d["capabilities"]:
            for k in ("publicView", "publicAct", "userView", "userAct", "agentRead", "agentAct"):
                assert c[k] in valid, f"{c['name']}.{k}={c[k]!r}"


def test_route_returns_full_matrix(client):
    r = client.get("/capabilities")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True
    assert body["summary"]["capabilities"] > 0
    assert body["domains"], "full view includes per-domain capabilities"
    assert "liveOverlay" in body
    assert r.headers.get("ETag")
    assert "max-age" in r.headers.get("Cache-Control", "")


def test_route_summary_view_omits_detail(client):
    r = client.get("/capabilities", params={"view": "summary"})
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True
    assert "summary" in body and "liveOverlay" in body
    assert "domains" not in body, "summary view should omit per-capability detail"


def test_route_304_on_matching_etag(client):
    first = client.get("/capabilities")
    etag = first.headers["ETag"]
    second = client.get("/capabilities", headers={"If-None-Match": etag})
    assert second.status_code == 304
