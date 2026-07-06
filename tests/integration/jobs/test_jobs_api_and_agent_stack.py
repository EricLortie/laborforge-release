import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.mark.integration
@pytest.mark.jobs
def test_jobs_catalog_install_and_agent_assignment(client: TestClient):
    """
    Gold-standard Jobs coverage:
    - Create ecosystem + superuser
    - Create JobTemplate (+ initial JobRelease) via /api/jobs
    - Verify it appears in /api/jobs/catalog
    - Install into ecosystem via /api/ecosystems/{slug}/jobs/install
    - Attach install to an agent via /api/agents/{id}/jobs
    - Verify agent assignments via /api/agents/{id}/jobs (jobs router)

    This is deterministic and does not require any LLM provider.
    """
    from modules.database import SessionLocal
    from modules.models import Ecosystem, User, UserEcosystemMembership
    from modules.api.auth import pwd_context

    eco_slug = f"eco-{uuid.uuid4().hex[:8]}"
    user_email = f"jobs-admin-{uuid.uuid4().hex[:8]}@test.local"
    password = "password"

    db = SessionLocal()
    try:
        ecosystem = Ecosystem(name="Jobs Test Ecosystem", slug=eco_slug, is_active=True)
        db.add(ecosystem)
        db.commit()
        db.refresh(ecosystem)
        ecosystem_id = ecosystem.id

        user = User(
            email=user_email,
            username=f"jobs_admin_{uuid.uuid4().hex[:8]}",
            hashed_password=pwd_context.hash(password),
            is_active=True,
            is_superuser=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        # Add membership (helps ensure JWT claims include ecosystem)
        db.add(UserEcosystemMembership(user_id=user.id, ecosystem_id=ecosystem_id, role="admin"))
        db.commit()
    finally:
        db.close()

    # Login
    login = client.post("/api/auth/login", json={"email": user_email, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]

    headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(ecosystem_id)}

    # Create a local job template (+ initial release 1.0.0)
    job_slug = f"job-{uuid.uuid4().hex[:8]}"
    create_job = client.post(
        "/api/jobs",
        headers=headers,
        json={
            "slug": job_slug,
            "display_name": "Test Job",
            "description": "Job used for automated tests",
            "category": "Testing",
            "visibility": "ecosystem_only",
            "assignability": "any_agent",
            "mcp_requirements": {"requirements": []},
            "tool_policy": {"always_include": [], "always_exclude": [], "fallback_to_all": True},
        },
    )
    assert create_job.status_code == 201, create_job.text
    template_id = create_job.json()["template"]["id"]

    # Catalog should contain the template (installed=false initially)
    catalog = client.get("/api/jobs/catalog", headers=headers)
    assert catalog.status_code == 200, catalog.text
    templates = catalog.json()
    found = next((t for t in templates if t["id"] == template_id), None)
    assert found is not None
    assert found["installed"] is False
    assert found["slug"] == job_slug

    # Install the job into the ecosystem
    install = client.post(
        f"/api/ecosystems/{eco_slug}/jobs/install",
        headers=headers,
        json={"template_id": template_id},
    )
    assert install.status_code == 201, install.text
    install_id = install.json()["id"]
    assert install.json()["ecosystem_id"] == ecosystem_id
    assert install.json()["template"]["id"] == template_id

    # Catalog should now show installed=true for that template
    catalog2 = client.get("/api/jobs/catalog", headers=headers)
    assert catalog2.status_code == 200, catalog2.text
    templates2 = catalog2.json()
    found2 = next((t for t in templates2 if t["id"] == template_id), None)
    assert found2 is not None
    assert found2["installed"] is True

    # Create an agent (no provider/model needed)
    agent_slug = f"agent-{uuid.uuid4().hex[:8]}"
    create_agent = client.post(
        "/api/agents",
        headers=headers,
        json={
            "name": "Jobs Test Agent",
            "slug": agent_slug,
            "ecosystem_id": ecosystem_id,
            "persona": "Agent used for jobs API tests",
            "instructions": "N/A",
            "provider": None,
            "model": None,
            "tools": [],
            "capabilities": [],
            "confidence": 0.5,
            "memory_scope": "session",
            "enabled": True,
        },
    )
    assert create_agent.status_code in (200, 201), create_agent.text
    agent_id = create_agent.json()["id"]

    # Attach install to agent via job stack endpoint
    assign = client.put(
        f"/api/agents/{agent_id}/jobs",
        headers=headers,
        json={
            "assignments": [
                {"job_install_id": install_id, "stack_order": 0, "assignment_overrides": {}}
            ]
        },
    )
    assert assign.status_code == 200, assign.text
    assignments = assign.json()
    assert len(assignments) == 1
    assert assignments[0]["agent_id"] == agent_id
    assert assignments[0]["job_install"]["id"] == install_id
    assert assignments[0]["job_install"]["template"]["id"] == template_id

    # Read back via GET agent jobs
    read = client.get(f"/api/agents/{agent_id}/jobs", headers=headers)
    assert read.status_code == 200, read.text
    read_assignments = read.json()
    assert len(read_assignments) == 1
    assert read_assignments[0]["job_install"]["id"] == install_id


