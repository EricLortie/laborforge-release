import pytest


@pytest.mark.integration
def test_internal_notices_requires_internal_jwt(test_ecosystem):
    from fastapi.testclient import TestClient

    from runtime.api import app

    client = TestClient(app)

    # No Authorization header -> 401
    resp = client.post(
        "/api/notices/internal/create",
        json={"title": "Test", "message": "Hello", "ecosystem_id": test_ecosystem.id},
        headers={"X-Ecosystem-ID": str(test_ecosystem.id)},
    )
    assert resp.status_code == 401


@pytest.mark.integration
def test_internal_notices_create_list_update_is_programmatic_and_rerunnable(test_ecosystem):
    from fastapi.testclient import TestClient

    from runtime.api import app
    from modules.api.internal_auth import generate_internal_jwt

    client = TestClient(app)

    token = generate_internal_jwt(
        issuer="laborforge-pytest",
        subject="pytest-internal-notices",
        ecosystem_id=test_ecosystem.id,
        scopes=["admin:read"],
        expiry_minutes=5,
    )

    headers = {
        "Authorization": f"Bearer {token}",
        "X-Ecosystem-ID": str(test_ecosystem.id),
    }

    # Create (ecosystem_id omitted -> derived from claims/header)
    create = client.post(
        "/api/notices/internal/create",
        json={"title": "Internal Notice", "message": "Created by test"},
        headers=headers,
    )
    assert create.status_code == 200
    created = create.json()
    assert created["title"] == "Internal Notice"
    assert created["ecosystem_id"] == test_ecosystem.id
    notice_id = created["id"]

    # List (active only)
    listed = client.get("/api/notices/internal/list", headers=headers)
    assert listed.status_code == 200
    ids = {n["id"] for n in listed.json()}
    assert notice_id in ids

    # Deactivate
    updated = client.put(
        f"/api/notices/internal/{notice_id}",
        json={"is_active": False},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["is_active"] is False

    # List again (active only) -> should be absent
    listed2 = client.get("/api/notices/internal/list", headers=headers)
    assert listed2.status_code == 200
    ids2 = {n["id"] for n in listed2.json()}
    assert notice_id not in ids2

    # List include_inactive -> should be present
    listed3 = client.get("/api/notices/internal/list?include_inactive=true", headers=headers)
    assert listed3.status_code == 200
    ids3 = {n["id"] for n in listed3.json()}
    assert notice_id in ids3


@pytest.mark.integration
def test_capability_hints_exposes_degradation_summary(test_ecosystem):
    from fastapi.testclient import TestClient

    from runtime.api import app

    client = TestClient(app)

    response = client.get(f"/api/notices/capability-hints?ecosystem_id={test_ecosystem.id}")
    assert response.status_code == 200

    data = response.json()
    assert "degradation" in data
    assert "active" in data["degradation"]
    assert "blocked_capabilities" in data["degradation"]


