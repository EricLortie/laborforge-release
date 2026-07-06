"""
Integration tests for the public Instance Card endpoint.
"""

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    from runtime.api import app
    return TestClient(app)


@pytest.fixture(scope="module")
def db_session():
    from modules.database import SessionLocal
    db = SessionLocal()
    yield db
    db.close()


@pytest.fixture(scope="module", autouse=True)
def ensure_admin_ecosystem(db_session):
    """
    Instance Card identity is stored in admin ecosystem settings (id=1).
    Ensure it exists for the test schema.
    """
    from modules.models import Ecosystem

    admin = db_session.query(Ecosystem).filter(Ecosystem.id == 1).first()
    if not admin:
        admin = Ecosystem(
            id=1,
            name="Admin",
            slug="admin",
            description="Admin ecosystem for tests",
            is_active=True,
            listed=False,
            access_level="private",
            is_system=True,
        )
        db_session.add(admin)
        db_session.commit()

    yield


def test_public_instance_card_shape(client):
    resp = client.get("/api/public/instance")
    assert resp.status_code == 200

    data = resp.json()

    assert data.get("card_version")
    assert data.get("generated_at")
    assert data.get("instance_id")
    assert data.get("public_key")
    assert data.get("signature_algorithm") == "ed25519"
    assert data.get("signature")

    endpoints = data.get("endpoints") or {}
    assert endpoints.get("instance_card_url")
    assert endpoints.get("adp_base")

    # Must not expose secrets
    assert "private_key" not in data
    assert "private_key_b64" not in data


