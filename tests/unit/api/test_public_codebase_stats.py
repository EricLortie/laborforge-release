"""Unit tests for the public ``/api/public/stats/codebase`` endpoint.

Hermetic-ish: a tiny FastAPI app is built from just the ``codebase_stats`` router
and exercised with TestClient — no DB rows or full-app wiring needed. The route
reads the real committed artifact (``frontend/public/codebase_stats.json``), so
these tests also guard that the artifact stays present and well-formed.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.api.public import codebase_stats as cbs


@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(cbs.router)
    return TestClient(app)


def test_freshness_logic():
    assert cbs._freshness("abc123", "abc123") is True
    assert cbs._freshness("abc123", "def456") is False
    assert cbs._freshness(None, "def456") is False  # comparable but no artifact commit
    assert cbs._freshness("abc123", None) is None    # deploy commit unknown
    assert cbs._freshness(None, None) is None


def test_load_artifact_reads_committed_file():
    art = cbs._load_artifact()
    assert art is not None, "frontend/public/codebase_stats.json should be committed"
    assert art["scale"]["firstPartyCodeLines"] > 0
    assert art["_meta"]["schemaVersion"] >= 1


def test_route_returns_artifact_with_freshness(client):
    r = client.get("/stats/codebase")
    assert r.status_code == 200
    body = r.json()
    assert body["available"] is True
    assert body["scale"]["firstPartyCodeLines"] > 0
    # the endpoint augments _meta without recomputing the stats
    assert "fresh" in body["_meta"]
    assert "deployCommit" in body["_meta"]
    assert r.headers.get("ETag")
    assert "max-age" in r.headers.get("Cache-Control", "")


def test_route_304_on_matching_etag(client):
    first = client.get("/stats/codebase")
    etag = first.headers["ETag"]
    second = client.get("/stats/codebase", headers={"If-None-Match": etag})
    assert second.status_code == 304
