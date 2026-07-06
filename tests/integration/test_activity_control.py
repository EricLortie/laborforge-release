import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient


@pytest.mark.integration
def test_activity_control_effective_reflects_system_pause(client: TestClient):
    """
    Verify /api/activity-control/effective reflects a system-level pause (ecosystem id=1 settings).

    Deterministic:
    - Uses Postgres schema-isolated DB
    - Does not require external LLM providers
    """
    import jwt

    from modules.api.auth import SECRET
    from modules.database import SessionLocal
    from modules.models import Ecosystem, User, Agent, Conversation, UserEcosystemMembership

    user_email = f"ac-admin-{uuid.uuid4().hex[:8]}@test.local"
    eco_slug = f"ac-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        # Create system ecosystem (id=1) so system pause can be exercised deterministically.
        sys = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if not sys:
            sys = Ecosystem(
                id=1,
                name="Admin Ecosystem",
                slug="admin",
                is_active=True,
                settings={},
            )
            db.add(sys)
            db.commit()
            db.refresh(sys)

        # Set system pause (no block dict => treat as "block all categories")
        sys.settings = {
            **(sys.settings or {}),
            "activity_control": {
                "mode": "paused",
                "reason": "Maintenance window",
            },
        }
        db.commit()

        eco = Ecosystem(name="AC Eco", slug=eco_slug, is_active=True, settings={})
        db.add(eco)
        db.commit()
        db.refresh(eco)
        eco_id = int(eco.id)

        user = User(
            email=user_email,
            username=f"ac_user_{uuid.uuid4().hex[:8]}",
            # Avoid passlib/bcrypt hashing in tests; we issue a JWT directly below.
            hashed_password="test_password_hash",
            is_active=True,
            is_superuser=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        # Membership is optional for superusers, but helps ensure JWT ecosystem claims include the tenant.
        db.add(UserEcosystemMembership(user_id=user.id, ecosystem_id=eco.id, role="admin"))
        db.commit()
        user_id = int(user.id)

        agent = Agent(
            name="AC Agent",
            slug=f"ac-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            is_platform_agent=False,
            provider=None,
            model=None,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)
        agent_id = int(agent.id)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=agent.id,
            langgraph_thread_id=str(uuid.uuid4()),
            status="active",
            visibility="private",
            conversation_type="user-agent",
            execution_paused=False,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        conv_id = int(conv.id)

        token = jwt.encode(
            {
                "sub": str(user_id),
                "email": user.email,
                "exp": datetime.now(timezone.utc) + timedelta(hours=1),
            },
            SECRET,
            algorithm="HS256",
        )
    finally:
        db.close()

    headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco_id)}

    # Fetch effective decisions (should all be blocked by system)
    r = client.get(
        "/api/activity-control/effective",
        headers=headers,
        params={"agent_id": agent_id, "conversation_id": conv_id},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["ecosystem_id"] == eco_id
    assert data["agent_id"] == agent_id
    assert data["conversation_id"] == conv_id

    decisions = data["decisions"]
    assert decisions["interactive_chat"]["allowed"] is False
    assert decisions["interactive_chat"]["scope"] == "system"
    assert "Maintenance" in decisions["interactive_chat"]["reason"]

    assert decisions["mcp_tool_calls"]["allowed"] is False
    assert decisions["mcp_tool_calls"]["scope"] == "system"

    # Cleanup: reset system activity_control so it doesn't leak into other tests.
    db2 = SessionLocal()
    try:
        sys2 = db2.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if sys2:
            sys2.settings = {
                **(sys2.settings or {}),
                "activity_control": {"mode": "active", "reason": "", "block": {}},
            }
            db2.commit()
    finally:
        db2.close()


@pytest.mark.integration
def test_conversation_execution_pause_endpoint(client: TestClient):
    """
    Verify conversation execution pause toggle endpoint:
    PUT /api/conversations/{id}/execution-pause

    Deterministic:
    - No external LLM calls
    - DB writes are isolated to the pytest schema
    """
    import jwt

    from modules.api.auth import SECRET
    from modules.database import SessionLocal
    from modules.models import Ecosystem, User, Agent, Conversation, UserEcosystemMembership

    user_email = f"pause-admin-{uuid.uuid4().hex[:8]}@test.local"
    eco_slug = f"pause-eco-{uuid.uuid4().hex[:8]}"

    db = SessionLocal()
    try:
        # Ensure system activity is active for this test (no leakage from other tests/runs).
        sys = db.query(Ecosystem).filter(Ecosystem.id == 1).first()
        if not sys:
            sys = Ecosystem(id=1, name="Admin Ecosystem", slug="admin", is_active=True, settings={})
            db.add(sys)
            db.commit()
            db.refresh(sys)
        sys.settings = {**(sys.settings or {}), "activity_control": {"mode": "active", "reason": "", "block": {}}}
        db.commit()

        eco = Ecosystem(name="Pause Eco", slug=eco_slug, is_active=True, settings={})
        db.add(eco)
        db.commit()
        db.refresh(eco)
        eco_id = int(eco.id)

        user = User(
            email=user_email,
            username=f"pause_user_{uuid.uuid4().hex[:8]}",
            hashed_password="test_password_hash",
            is_active=True,
            is_superuser=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        user_id = int(user.id)

        db.add(UserEcosystemMembership(user_id=user.id, ecosystem_id=eco.id, role="admin"))
        db.commit()

        agent = Agent(
            name="Pause Agent",
            slug=f"pause-agent-{uuid.uuid4().hex[:8]}",
            ecosystem_id=eco.id,
            enabled=True,
            is_platform_agent=False,
            provider=None,
            model=None,
            tools=[],
            capabilities=[],
        )
        db.add(agent)
        db.commit()
        db.refresh(agent)
        agent_id = int(agent.id)

        conv = Conversation(
            ecosystem_id=eco.id,
            agent_id=agent.id,
            langgraph_thread_id=str(uuid.uuid4()),
            status="active",
            visibility="private",
            conversation_type="user-agent",
            execution_paused=False,
            execution_paused_reason=None,
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        conv_id = int(conv.id)

        token = jwt.encode(
            {
                "sub": str(user_id),
                "email": user.email,
                "exp": datetime.now(timezone.utc) + timedelta(hours=1),
            },
            SECRET,
            algorithm="HS256",
        )
    finally:
        db.close()

    headers = {"Authorization": f"Bearer {token}", "X-Ecosystem-ID": str(eco_id)}

    pause = client.put(
        f"/api/conversations/{conv_id}/execution-pause",
        headers=headers,
        json={"paused": True, "reason": "Operator pause"},
    )
    assert pause.status_code == 200, pause.text
    payload = pause.json()
    assert payload["conversation_id"] == conv_id
    assert payload["execution_paused"] is True
    assert payload["execution_paused_reason"] == "Operator pause"

    # Details should reflect paused state
    details = client.get(f"/api/conversations/{conv_id}/details", headers=headers)
    assert details.status_code == 200, details.text
    d = details.json()
    assert d["execution_paused"] is True
    assert d["execution_paused_reason"] == "Operator pause"

    # Effective gate evaluation should now block interactive chat too (cost-safety).
    eff = client.get(
        "/api/activity-control/effective",
        headers=headers,
        params={"agent_id": agent_id, "conversation_id": conv_id},
    )
    assert eff.status_code == 200, eff.text
    decisions = eff.json()["decisions"]
    assert decisions["interactive_chat"]["allowed"] is False
    assert decisions["interactive_chat"]["scope"] == "conversation"


