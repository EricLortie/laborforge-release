"""Integration tests for the self-description HTTP routes (llms.txt projections).

Mounts just the llms_full router and drives the real routes through a TestClient,
sharing one DB session with the route via a get_db override so a created test
ecosystem is visible end-to-end (flushed, never committed — no pollution).
Assertions are instance-portable: this runs unchanged on dev, fed, or prod.
"""

from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from modules.api.llms_full import router
from modules.database import SessionLocal, get_db
from modules.models import Ecosystem


@pytest.fixture
def db():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


@pytest.fixture
def client(db) -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db  # route shares the test's session
    return TestClient(app)


@pytest.fixture
def public_eco(db) -> Ecosystem:
    eco = Ecosystem(
        name="SD Test Eco",
        slug="sd-test-" + uuid.uuid4().hex[:8],
        is_active=True,
        listed=True,
        access_level="public",
        description="A self-description integration test ecosystem.",
    )
    db.add(eco)
    db.flush()  # visible within this session; rolled back in db teardown
    return eco


def test_platform_llms_txt_route(client: TestClient):
    r = client.get("/llms.txt")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert body.startswith("# LaborForge")
    assert "## Agent-to-agent interop" in body  # dynamic, richer than the old static file
    assert "max-age" in r.headers.get("cache-control", "")
    assert "/api/public/agents" in body and "/.well-known/ai-plugin.json" in body


def test_ecosystem_llms_txt_404_for_unknown(client: TestClient):
    r = client.get("/api/public/ecosystems/definitely-not-a-real-eco-xyz123/llms.txt")
    assert r.status_code == 404


def test_ecosystem_llms_txt_200_for_public(client: TestClient, public_eco: Ecosystem):
    r = client.get(f"/api/public/ecosystems/{public_eco.slug}/llms.txt")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert body.startswith("# SD Test Eco")
    assert f"/api/public/ecosystems/{public_eco.slug}/content" in body
    assert "/llms.txt" in body  # links back to the platform front door


def test_ecosystem_llms_txt_404_for_unlisted(client: TestClient, db):
    # Fail-closed: a private/unlisted ecosystem is not disclosed.
    eco = Ecosystem(
        name="Private Eco",
        slug="sd-private-" + uuid.uuid4().hex[:8],
        is_active=True,
        listed=False,  # not listed
        access_level="private",
        description="should not be exposed",
    )
    db.add(eco)
    db.flush()
    r = client.get(f"/api/public/ecosystems/{eco.slug}/llms.txt")
    assert r.status_code == 404


# --- JSON projector routes (slice 3) ---------------------------------------


def test_platform_self_description_json(client: TestClient):
    r = client.get("/api/public/self-description")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    j = r.json()
    assert j["scope"] == "platform"
    assert j["name"] == "LaborForge"
    assert j["sections"] and j["llms_txt"].endswith("/llms.txt")


def test_ecosystem_self_description_json_404_for_unknown(client: TestClient):
    r = client.get("/api/public/ecosystems/no-such-eco-zzz123/self-description")
    assert r.status_code == 404


def test_ecosystem_self_description_json_200(client: TestClient, public_eco: Ecosystem):
    r = client.get(f"/api/public/ecosystems/{public_eco.slug}/self-description")
    assert r.status_code == 200
    j = r.json()
    assert j["scope"] == f"ecosystem:{public_eco.slug}"
    assert j["name"] == "SD Test Eco"
    assert j["llms_txt"].endswith(f"/api/public/ecosystems/{public_eco.slug}/llms.txt")


# --- subdomain-aware /llms.txt (slice 4: ecosystem addressing) --------------


def test_llms_txt_no_subdomain_serves_platform(client: TestClient):
    r = client.get("/llms.txt")
    assert r.status_code == 200
    assert r.text.startswith("# LaborForge")


def test_llms_txt_subdomain_serves_ecosystem(client: TestClient, public_eco: Ecosystem):
    r = client.get("/llms.txt", headers={"X-Ecosystem-Slug": public_eco.slug})
    assert r.status_code == 200
    assert r.text.startswith(f"# {public_eco.name}")  # the ecosystem front door, not platform
    assert f"/api/public/ecosystems/{public_eco.slug}/content" in r.text


def test_llms_txt_nonpublic_subdomain_falls_back_to_platform(client: TestClient, db):
    # A private/unlisted subdomain must not 404 the root nor disclose the tenant.
    eco = Ecosystem(
        name="Private Sub Eco",
        slug="sd-priv-sub-" + uuid.uuid4().hex[:8],
        is_active=True,
        listed=False,
        access_level="private",
        description="should not appear",
    )
    db.add(eco)
    db.flush()
    r = client.get("/llms.txt", headers={"X-Ecosystem-Slug": eco.slug})
    assert r.status_code == 200
    assert r.text.startswith("# LaborForge")  # falls back to the platform map
    assert eco.name not in r.text
