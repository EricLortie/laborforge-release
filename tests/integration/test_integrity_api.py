import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.mark.integration
def test_integrity_run_and_latest_platform(client: TestClient):
    """
    Verifies system integrity API is functional and re-runnable:
    - Create superuser
    - Login
    - Run platform integrity report (light)
    - Fetch latest platform report
    """
    from modules.database import SessionLocal
    from modules.models import Agent, Ecosystem, User
    from modules.api.auth import pwd_context

    user_email = f"integrity-su-{uuid.uuid4().hex[:8]}@test.local"
    password = "password"

    db = SessionLocal()
    try:
        # Ensure an Admin Agent exists for follow-up routing (some test schemas start empty)
        eco = db.query(Ecosystem).filter(Ecosystem.slug == "integrity-test-eco").first()
        if not eco:
            eco = Ecosystem(name="Integrity Test Ecosystem", slug="integrity-test-eco", is_active=True)
            db.add(eco)
            db.commit()
            db.refresh(eco)

        admin_agent = db.query(Agent).filter(Agent.slug == "admin", Agent.is_platform_agent == True).first()  # noqa: E712
        if not admin_agent:
            admin_agent = Agent(
                name="Admin Agent",
                slug="admin",
                is_platform_agent=True,
                ecosystem_id=eco.id,
                enabled=True,
                tools=[],
                capabilities=[],
            )
            db.add(admin_agent)
            db.commit()

        user = User(
            email=user_email,
            username=f"integrity_su_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=True,
        )
        db.add(user)
        db.commit()
    finally:
        db.close()

    login = client.post("/api/auth/login", json={"email": user_email, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": "1"}

    run = client.post("/api/integrity/run", headers=headers, json={"scope": "platform", "mode": "light"})
    assert run.status_code == 200, run.text
    payload = run.json()
    assert payload["success"] is True
    assert "report_id" in payload

    latest = client.get("/api/integrity/latest?scope=platform", headers=headers)
    assert latest.status_code == 200, latest.text
    latest_payload = latest.json()
    assert latest_payload["scope"] == "platform"
    assert "status" in latest_payload
    assert "summary" in latest_payload

    # Follow-up task endpoint should create (or skip if recently created) a task for Admin Agent
    report_id = int(latest_payload["id"])
    follow = client.post(f"/api/integrity/{report_id}/followup", headers=headers)
    assert follow.status_code == 200, follow.text
    follow_payload = follow.json()
    assert follow_payload["success"] is True
    assert follow_payload["status"] in ("created", "skipped")
    assert "task_id" in follow_payload

    # Idempotency: calling again should skip
    follow2 = client.post(f"/api/integrity/{report_id}/followup", headers=headers)
    assert follow2.status_code == 200, follow2.text
    follow2_payload = follow2.json()
    assert follow2_payload["success"] is True
    assert follow2_payload["status"] == "skipped"
    assert "task_id" in follow2_payload


@pytest.mark.integration
def test_integrity_internal_latest_requires_internal_jwt(client: TestClient):
    """
    Verifies the internal integrity endpoint requires internal JWT auth.
    """
    # No Authorization header
    resp = client.get("/api/integrity/internal/latest?scope=platform")
    assert resp.status_code == 401


