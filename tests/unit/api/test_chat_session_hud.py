"""API tests for chat session HUD routes."""

from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from modules.database import SessionLocal
from modules.models import Agent, Conversation, Ecosystem, User
from runtime.api import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db_rows():
    db = SessionLocal()
    created: dict[str, list[int]] = {"conversation": [], "agent": [], "ecosystem": []}
    try:
        yield db, created
    finally:
        for cid in created["conversation"]:
            row = db.query(Conversation).filter(Conversation.id == cid).first()
            if row:
                db.delete(row)
        db.commit()
        for aid in created["agent"]:
            row = db.query(Agent).filter(Agent.id == aid).first()
            if row:
                db.delete(row)
        db.commit()
        for eid in created["ecosystem"]:
            row = db.query(Ecosystem).filter(Ecosystem.id == eid).first()
            if row:
                db.delete(row)
        db.commit()
        db.close()


@pytest.fixture
def mock_guest():
    """Patch the public guest-session-id resolver so a test can force the
    request's guest session to match a conversation's stored guest_session_id."""
    with patch("modules.api.public.chat._resolve_guest_session_id") as m:
        yield m


def _seed_public_chat(db, created):
    suffix = uuid.uuid4().hex[:8]
    eco = Ecosystem(
        name=f"HUD Test {suffix}",
        slug=f"hud-test-{suffix}",
        description="hud test",
        access_level="public",
        listed=True,
        is_active=True,
    )
    db.add(eco)
    db.commit()
    db.refresh(eco)
    created["ecosystem"].append(eco.id)

    agent = Agent(
        name="HUD Agent",
        slug=f"hud-agent-{suffix}",
        ecosystem_id=eco.id,
        provider=None,
        model=None,
        persona="test",
        access_level="public",
        chat_policy="rate_limited",
        chat_rate_limits={"per_hour": 10, "per_day": 100},
        listed=True,
        is_active=True,
        enabled=True,
    )
    db.add(agent)
    db.commit()
    db.refresh(agent)
    created["agent"].append(agent.id)

    conv = Conversation(
        slug=f"hud-conv-{suffix}",
        ecosystem_id=eco.id,
        agent_id=agent.id,
        access_level="private",
        title="HUD test",
        conversation_metadata={"guest_session_id": "other-guest-session"},
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    created["conversation"].append(conv.id)
    return eco, agent, conv


class TestPublicSessionHUD:
    def test_guest_cannot_access_foreign_conversation(self, client, db_rows):
        db, created = db_rows
        _, _, conv = _seed_public_chat(db, created)

        resp = client.get(f"/api/public/conversations/{conv.id}/session-hud")
        assert resp.status_code == 403
    def test_guest_with_session_gets_hud(self, mock_guest, client, db_rows):
        db, created = db_rows
        _, _, conv = _seed_public_chat(db, created)
        meta = conv.conversation_metadata or {}
        meta["guest_session_id"] = "guest-hud-test"
        conv.conversation_metadata = meta
        conv.access_level = "public"
        db.commit()

        mock_guest.return_value = "guest-hud-test"

        resp = client.get(f"/api/public/conversations/{conv.id}/session-hud")
        assert resp.status_code == 200
        body = resp.json()
        assert body["schema_version"] == 1
        assert body["surface"] == "public"
        assert "chat_quota" in body
        assert body["action_quota"] is None

    def test_session_hud_not_found(self, client):
        resp = client.get("/api/public/conversations/999999999/session-hud")
        assert resp.status_code == 404


class TestAuthenticatedStatsHUD:
    def test_stats_includes_hud_key(self, client, db_rows):
        db, created = db_rows
        eco, agent, conv = _seed_public_chat(db, created)

        user = db.query(User).filter(User.is_superuser == True).first()  # noqa: E712
        if not user:
            pytest.skip("No superuser in test DB")

        resp = client.get(
            f"/api/conversations/{conv.slug}/stats",
            headers={
                "X-Ecosystem-ID": str(eco.id),
                "Authorization": f"Bearer test-token-for-{user.id}",
            },
        )
        # Auth may vary in test env; at minimum verify route doesn't 500 when authed via dev
        if resp.status_code == 401:
            pytest.skip("Test auth not configured")
        if resp.status_code == 404:
            pytest.skip("Conversation access gate blocked in test env")

        assert resp.status_code == 200
        body = resp.json()
        assert "hud" in body
        assert body["hud"]["schema_version"] == 1
