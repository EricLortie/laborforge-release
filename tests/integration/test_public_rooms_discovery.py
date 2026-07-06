"""Regression tests: forum-shape rooms in public rooms discovery.

Forum-shape social rooms (room_format='forum') have conversation_id=NULL by
design — engagement runs through social_room_events / RoomMembership rather
than a backing Conversation (see modules/conversations/social_room_seeder.py,
"Forum-shape room seeding"). The public discovery endpoints used to resolve
rooms through an INNER JOIN to Conversation, which silently hid every
forum-shape room even when visibility_policy.discover == 'public' (observed
live: the seeded flagship room 'clubhaus' was listed in the global catalog
but absent from its own ecosystem's public rooms surface).

Pins behavior on the three public room surfaces:
  - GET /api/public/rooms                     (global catalog; SocialRoom-native)
  - GET /api/public/ecosystems/{slug}/rooms   (must not require a Conversation)
  - GET /api/public/agents/{slug}/rooms       (forum association = RoomMembership)
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from runtime.api import app
from modules.database import SessionLocal
from modules.models import (
    Agent,
    Conversation,
    Ecosystem,
    RoomMembership,
    SocialRoom,
)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def rooms_fixture(db):
    """A public ecosystem holding one chat-shape public room, one forum-shape
    public room (conversation_id=NULL), and one members-only forum room."""
    suffix = uuid.uuid4().hex[:8]

    ecosystem = Ecosystem(
        name=f"Rooms Discovery Test {suffix}",
        slug=f"rooms-disco-{suffix}",
        description="Fixture for public rooms discovery regression tests",
        is_active=True,
        listed=True,
        access_level="public",
    )
    db.add(ecosystem)
    db.flush()

    agent = Agent(
        name=f"Rooms Agent {suffix}",
        slug=f"rooms-agent-{suffix}",
        ecosystem_id=ecosystem.id,
        persona="Fixture agent",
        is_active=True,
        listed=True,
        access_level="public",
    )
    db.add(agent)
    db.flush()

    chat_conv = Conversation(
        ecosystem_id=ecosystem.id,
        slug=f"chat-room-conv-{suffix}",
        agent_id=agent.id,
        title="Chat Room",
        status="active",
        conversation_type="mixed-group",
        access_level="public",
        is_social_room=True,
    )
    db.add(chat_conv)
    db.flush()

    chat_room = SocialRoom(
        owner_ecosystem_id=ecosystem.id,
        scope="ecosystem",
        slug=f"chat-room-{suffix}",
        display_name="Chat Room",
        description="Chat-shape public room",
        tags=["regression"],
        visibility_policy={"discover": "public", "join": "authenticated_any"},
        featured=False,
        is_system_room=False,
        conversation_id=chat_conv.id,
        room_format="chat",
    )
    forum_room = SocialRoom(
        owner_ecosystem_id=ecosystem.id,
        scope="ecosystem",
        slug=f"forum-room-{suffix}",
        display_name="Forum Room",
        description="Forum-shape public room with no backing conversation",
        tags=["regression"],
        visibility_policy={"discover": "public", "join": "authenticated_any"},
        featured=True,
        is_system_room=False,
        conversation_id=None,
        room_format="forum",
        subject="[placeholder] facilitator anchors this",
    )
    members_room = SocialRoom(
        owner_ecosystem_id=ecosystem.id,
        scope="ecosystem",
        slug=f"members-room-{suffix}",
        display_name="Members Room",
        description="Members-only forum room - must stay private",
        tags=["regression"],
        visibility_policy={"discover": "ecosystem_members", "join": "ecosystem_members"},
        featured=False,
        is_system_room=False,
        conversation_id=None,
        room_format="forum",
        subject="[placeholder]",
    )
    db.add_all([chat_room, forum_room, members_room])
    db.flush()

    # Agent is a member of BOTH forum rooms: the public one must surface on
    # the agent's public rooms tab, the members-only one must not (the
    # is_public gate applies to the membership path too).
    db.add(RoomMembership(room_id=forum_room.id, agent_id=agent.id, role="facilitator"))
    db.add(RoomMembership(room_id=members_room.id, agent_id=agent.id, role="editor"))
    db.commit()

    data = {
        "ecosystem": ecosystem,
        "agent": agent,
        "chat_conv": chat_conv,
        "chat_room": chat_room,
        "forum_room": forum_room,
        "members_room": members_room,
    }
    try:
        yield data
    finally:
        room_ids = [chat_room.id, forum_room.id, members_room.id]
        db.query(RoomMembership).filter(RoomMembership.room_id.in_(room_ids)).delete(synchronize_session=False)
        db.query(SocialRoom).filter(SocialRoom.id.in_(room_ids)).delete(synchronize_session=False)
        db.query(Conversation).filter(Conversation.id == chat_conv.id).delete(synchronize_session=False)
        db.query(Agent).filter(Agent.id == agent.id).delete(synchronize_session=False)
        db.query(Ecosystem).filter(Ecosystem.id == ecosystem.id).delete(synchronize_session=False)
        db.commit()


def _room_slugs(payload):
    return {(row.get("room") or {}).get("slug") for row in payload["results"]}


class TestEcosystemRoomsSurface:
    def test_forum_room_without_conversation_is_listed(self, client, rooms_fixture):
        eco = rooms_fixture["ecosystem"]
        resp = client.get(f"/api/public/ecosystems/{eco.slug}/rooms")
        assert resp.status_code == 200, resp.text
        slugs = _room_slugs(resp.json())
        assert rooms_fixture["forum_room"].slug in slugs
        assert rooms_fixture["chat_room"].slug in slugs

    def test_forum_room_row_tolerates_null_conversation(self, client, rooms_fixture):
        eco = rooms_fixture["ecosystem"]
        resp = client.get(f"/api/public/ecosystems/{eco.slug}/rooms")
        assert resp.status_code == 200, resp.text
        rows = {(row.get("room") or {}).get("slug"): row for row in resp.json()["results"]}

        forum_row = rows[rooms_fixture["forum_room"].slug]
        assert forum_row["conversation_id"] is None
        assert forum_row["conversation_slug"] is None
        assert forum_row["message_count"] == 0
        assert forum_row["social_room_id"] == rooms_fixture["forum_room"].id
        assert forum_row["title"] == "Forum Room"

        chat_row = rows[rooms_fixture["chat_room"].slug]
        assert chat_row["conversation_id"] == rooms_fixture["chat_conv"].id
        assert chat_row["conversation_slug"] == rooms_fixture["chat_conv"].slug

    def test_members_only_room_stays_hidden(self, client, rooms_fixture):
        eco = rooms_fixture["ecosystem"]
        resp = client.get(f"/api/public/ecosystems/{eco.slug}/rooms")
        assert resp.status_code == 200, resp.text
        assert rooms_fixture["members_room"].slug not in _room_slugs(resp.json())


class TestAgentRoomsSurface:
    def test_forum_room_surfaces_via_room_membership(self, client, rooms_fixture):
        agent = rooms_fixture["agent"]
        resp = client.get(f"/api/public/agents/{agent.slug}/rooms")
        assert resp.status_code == 200, resp.text
        rows = {(row.get("room") or {}).get("slug"): row for row in resp.json()["results"]}
        assert rooms_fixture["forum_room"].slug in rows
        forum_row = rows[rooms_fixture["forum_room"].slug]
        assert forum_row["conversation_id"] is None
        assert forum_row["social_room_id"] == rooms_fixture["forum_room"].id

    def test_members_only_membership_does_not_leak(self, client, rooms_fixture):
        agent = rooms_fixture["agent"]
        resp = client.get(f"/api/public/agents/{agent.slug}/rooms")
        assert resp.status_code == 200, resp.text
        assert rooms_fixture["members_room"].slug not in _room_slugs(resp.json())


class TestGlobalRoomsCatalog:
    def test_catalog_lists_both_room_shapes(self, client, rooms_fixture):
        resp = client.get("/api/public/rooms", params={"limit": 100})
        assert resp.status_code == 200, resp.text
        slugs = {row["slug"] for row in resp.json()["results"]}
        assert rooms_fixture["forum_room"].slug in slugs
        assert rooms_fixture["chat_room"].slug in slugs
        assert rooms_fixture["members_room"].slug not in slugs
