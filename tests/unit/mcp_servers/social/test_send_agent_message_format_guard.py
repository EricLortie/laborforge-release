"""Pin the regression: `send_agent_message` must error cleanly against
a forum-format room instead of crashing on the missing backing
conversation.

Live trace (2026-05-23 reset):

    Room 7 (ClübHaus): room_format='forum', conversation_id=None
    conv = sr.conversation  # → None
    Message(conversation_id=conv.id, ...)  # AttributeError: 'NoneType' object has no attribute 'id'

SocialRoom has two formats:
    - chat  → backed by a Conversation; messages are Message rows
              against that conversation. send_agent_message serves this.
    - forum → not backed by a conversation; threads+posts are
              RoomThread + RoomPost. room_create_thread + room_post
              serve this (see ForumRoomToolsMixin).

The guard added in this file's PR detects forum rooms at the start of
send_agent_message and returns a structured error pointing at the
right tool surface, so the calling LLM can self-correct on its next
turn instead of hitting an internal-server-error.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from modules.database import SessionLocal
from modules.mcp_servers.social.server import SocialServer
from modules.models import Agent, Conversation, Ecosystem, SocialRoom


@pytest.fixture
def db(db_session):
    """Alias to the shared SAVEPOINT-isolated session (tests/_db_isolation.py).

    Earlier runs leaked ``format-guard-eco-*`` ecosystems into the live
    dev DB. With the shared fixture, even commits inside the test body
    only flush to a savepoint that the outer transaction rolls back.
    """
    return db_session


@pytest.fixture
def ecosystem(db):
    e = Ecosystem(
        name=f"FormatGuardEco-{uuid4().hex[:6]}",
        slug=f"format-guard-eco-{uuid4().hex[:6]}",
        description="format-guard test eco",
        is_active=True,
        settings={},
    )
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


@pytest.fixture
def agent_in_eco(db, ecosystem):
    a = Agent(
        name=f"FmtAgent-{uuid4().hex[:6]}",
        slug=f"fmt-agent-{uuid4().hex[:6]}",
        ecosystem_id=ecosystem.id,
        is_active=True,
        provider="openrouter",
        model="deepseek/deepseek-v4-pro",
    )
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def _make_forum_room(db, ecosystem):
    """Forum-format room: no backing conversation, threads + posts only."""
    r = SocialRoom(
        owner_ecosystem_id=ecosystem.id,
        slug=f"forum-room-{uuid4().hex[:6]}",
        display_name="Test Forum Room",
        room_format="forum",
        conversation_id=None,
        scope="ecosystem",
        visibility_policy={
            "join": "ecosystem_members",
            "post": "ecosystem_members",
        },
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _make_chat_room(db, ecosystem):
    """Chat-format room: backed by a Conversation, messages chronological."""
    conv = Conversation(
        ecosystem_id=ecosystem.id,
        slug=f"test-chat-{uuid4().hex[:6]}",
        title="Test Chat Room backing convo",
    )
    db.add(conv)
    db.flush()

    r = SocialRoom(
        owner_ecosystem_id=ecosystem.id,
        slug=f"chat-room-{uuid4().hex[:6]}",
        display_name="Test Chat Room",
        room_format="chat",
        conversation_id=conv.id,
        scope="ecosystem",
        visibility_policy={
            "join": "ecosystem_members",
            "post": "ecosystem_members",
        },
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


@pytest.mark.asyncio
async def test_send_agent_message_against_forum_room_returns_structured_error(
    db, ecosystem, agent_in_eco
):
    """The regression: forum-format room must not crash; must return a
    clear error pointing at the right tool surface."""
    forum = _make_forum_room(db, ecosystem)

    server = SocialServer()
    result = await server.send_agent_message(
        room_id=forum.id,
        content="this should fail cleanly",
        agent_id=agent_in_eco.id,
        ecosystem_id=ecosystem.id,
    )

    assert result.get("status") == "failed"
    assert "forum" in (result.get("error") or "").lower()
    # The error must point at the actual forum tools so the LLM can
    # self-correct on its next turn.
    assert "room_create_thread" in (result.get("error") or "")
    assert "room_post" in (result.get("error") or "")
    assert result.get("room_format") == "forum"
    assert result.get("room_id") == forum.id


@pytest.mark.asyncio
async def test_send_agent_message_against_chat_room_passes_format_guard(
    db, ecosystem, agent_in_eco, monkeypatch
):
    """Chat-format rooms must still pass the new format guard (regression
    check on the happy path). The downstream activity/limit checks may
    still reject the call, but the format guard must not."""
    chat = _make_chat_room(db, ecosystem)

    # Stub the downstream gates so we isolate the format check.
    from modules.services import activity_threshold_service
    monkeypatch.setattr(
        activity_threshold_service,
        "check_room_activity",
        lambda *a, **kw: MagicMock(should_post=True, reason=None, metrics={}),
    )
    from modules.services import agent_activity_limit_service
    monkeypatch.setattr(
        agent_activity_limit_service,
        "check_agent_activity_limit",
        lambda *a, **kw: MagicMock(
            allowed=True, reason=None, posts_today=0, posts_this_hour=0,
            retry_after_seconds=0, engagement_multiplier=1.0,
        ),
    )
    from modules.services import task_value_estimator
    monkeypatch.setattr(
        task_value_estimator,
        "estimate_task_value",
        lambda *a, **kw: MagicMock(
            should_execute=True, reason=None, value=1.0, factors={}, suggestions=[],
        ),
    )

    server = SocialServer()
    result = await server.send_agent_message(
        room_id=chat.id,
        content="happy path",
        agent_id=agent_in_eco.id,
        ecosystem_id=ecosystem.id,
    )

    # Must NOT be the format-guard rejection. The call should either
    # succeed (writes a Message) or fail for a different reason
    # (cooldown, value, etc.) — never the format-guard error.
    err = (result.get("error") or "")
    assert "forum-format" not in err
    assert result.get("room_format") != "forum"


@pytest.mark.asyncio
async def test_chat_room_with_missing_backing_conversation_errors_cleanly(
    db, ecosystem, agent_in_eco
):
    """Defensive: a chat-format row whose backing conversation_id points
    at a non-existent Conversation must error cleanly (not crash on
    `None.id`). Shouldn't happen in seeded data — the test pins the
    safety net so a future seed bug surfaces as an error message
    instead of a 500."""
    r = SocialRoom(
        owner_ecosystem_id=ecosystem.id,
        slug=f"broken-chat-{uuid4().hex[:6]}",
        display_name="Broken Chat Room",
        room_format="chat",
        conversation_id=None,  # ← the broken state
        scope="ecosystem",
        visibility_policy={"join": "ecosystem_members", "post": "ecosystem_members"},
    )
    db.add(r)
    db.commit()
    db.refresh(r)

    server = SocialServer()
    result = await server.send_agent_message(
        room_id=r.id,
        content="this room is broken",
        agent_id=agent_in_eco.id,
        ecosystem_id=ecosystem.id,
    )

    assert result.get("status") == "failed"
    err = (result.get("error") or "").lower()
    assert "no backing" in err or "missing" in err or "integrity" in err
