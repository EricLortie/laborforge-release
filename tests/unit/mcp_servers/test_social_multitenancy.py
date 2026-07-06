"""Multi-tenant isolation tests for the social MCP server.

The audit at 2026-04-26 found 8 high-severity bugs where social tools
operated on rooms or activities without filtering by ``ecosystem_id``,
allowing an agent in one tenant to read messages from / post into / join
/ complete entities owned by another tenant. These tests lock in the
fixes:

  Helpers:
    _resolve_viewable_social_room — visibility-aware read lookup
    _resolve_visible_activity      — ecosystem-or-cross-ecosystem-
                                     participant lookup for activities

  Tools:
    send_agent_message      — write, strict ecosystem
    summarize_room          — LLM read, strict ecosystem
    leave_social_room       — write, strict ecosystem
    get_room_snapshot       — read, visibility-respecting
    get_room_messages_since — read, visibility-respecting
    join_activity           — visibility-checked
    leave_activity          — visibility-checked
    complete_activity       — visibility-checked + adds ecosystem_id param
    propose_activity        — drops garbage / disabled invitee IDs
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Shared fixtures + builders
# ---------------------------------------------------------------------------


@pytest.fixture
def server():
    from modules.mcp_servers.social.server import SocialServer

    return SocialServer({})


def _make_room(*, room_id=1, conversation_id=10, owner_ecosystem_id=1, scope="ecosystem", visibility_policy=None):
    sr = MagicMock()
    sr.id = room_id
    sr.conversation_id = conversation_id
    sr.owner_ecosystem_id = owner_ecosystem_id
    sr.scope = scope
    sr.visibility_policy = visibility_policy or {}
    sr.display_name = f"Room {room_id}"
    sr.slug = f"room-{room_id}"
    return sr


def _make_db_with_room(sr):
    """Wire a mock DB so query(SocialRoom).filter(...).first() returns sr.

    The provider's helpers do two .filter(...).first() calls (by
    conversation_id, then by id). We make both return the same room.
    """
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = sr
    return db


def _make_activity(
    *,
    activity_id=42,
    ecosystem_id=1,
    initiator_agent_id=100,
    participant_agent_ids=None,
    is_cross_ecosystem=False,
    status="proposed",
    activity_type="brainstorm",
    title="Test Activity",
    max_participants=4,
):
    activity = MagicMock()
    activity.id = activity_id
    activity.ecosystem_id = ecosystem_id
    activity.initiator_agent_id = initiator_agent_id
    activity.participant_agent_ids = participant_agent_ids or []
    activity.is_cross_ecosystem = is_cross_ecosystem
    activity.status = status
    activity.activity_type = activity_type
    activity.title = title
    activity.max_participants = max_participants
    activity.proposed_at = datetime.now(timezone.utc)
    activity.started_at = None
    activity.completed_at = None
    return activity


# ---------------------------------------------------------------------------
# _resolve_viewable_social_room
# ---------------------------------------------------------------------------


class TestResolveViewableSocialRoom:
    def test_returns_none_when_room_missing(self, server):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        assert server._resolve_viewable_social_room(db, 99, ecosystem_id=1) is None

    def test_no_ecosystem_context_returns_room_unfiltered(self, server):
        """Legacy permissive path — caller takes responsibility for visibility."""
        sr = _make_room(owner_ecosystem_id=99)
        db = _make_db_with_room(sr)

        assert server._resolve_viewable_social_room(db, 1, ecosystem_id=None) is sr

    def test_same_ecosystem_returns_room(self, server):
        sr = _make_room(owner_ecosystem_id=1)
        db = _make_db_with_room(sr)

        assert server._resolve_viewable_social_room(db, 1, ecosystem_id=1) is sr

    def test_other_ecosystem_private_room_refused(self, server):
        sr = _make_room(owner_ecosystem_id=99, scope="ecosystem", visibility_policy={"read": "ecosystem_members"})
        db = _make_db_with_room(sr)

        assert server._resolve_viewable_social_room(db, 1, ecosystem_id=1) is None

    def test_other_ecosystem_platform_scope_allowed(self, server):
        sr = _make_room(owner_ecosystem_id=99, scope="platform")
        db = _make_db_with_room(sr)

        assert server._resolve_viewable_social_room(db, 1, ecosystem_id=1) is sr

    def test_other_ecosystem_public_visibility_allowed(self, server):
        sr = _make_room(
            owner_ecosystem_id=99,
            scope="ecosystem",
            visibility_policy={"read": "public"},
        )
        db = _make_db_with_room(sr)

        assert server._resolve_viewable_social_room(db, 1, ecosystem_id=1) is sr

    def test_other_ecosystem_open_visibility_allowed(self, server):
        sr = _make_room(
            owner_ecosystem_id=99,
            scope="ecosystem",
            visibility_policy={"read": "open"},
        )
        db = _make_db_with_room(sr)

        assert server._resolve_viewable_social_room(db, 1, ecosystem_id=1) is sr

    def test_room_id_resolves_before_colliding_conversation_id(self, server):
        """`room_id` (SocialRoom.id) is the identifier every surface advertises.
        A different tenant's private room whose conversation_id collides with it
        must not shadow the agent's own room -- the get_room_snapshot
        "Room N not found" bug, where resolving conversation_id first matched the
        cross-tenant room, failed visibility, and returned not-found."""
        own_room = _make_room(room_id=14, conversation_id=15, owner_ecosystem_id=3)
        colliding = _make_room(
            room_id=13,
            conversation_id=14,  # collides with own_room's id
            owner_ecosystem_id=8,
            visibility_policy={"read": "ecosystem_members"},
        )
        db = MagicMock()
        # The resolver queries by SocialRoom.id first, then conversation_id.
        db.query.return_value.filter.return_value.first.side_effect = [own_room, colliding]

        resolved = server._resolve_viewable_social_room(db, 14, ecosystem_id=3)
        assert resolved is own_room

    def test_falls_back_to_conversation_id_when_no_id_match(self, server):
        """Legacy callers passing a conversation_id still resolve when no room
        owns that value as its own id."""
        room = _make_room(room_id=20, conversation_id=14, owner_ecosystem_id=3)
        db = MagicMock()
        # id lookup misses, conversation_id lookup hits.
        db.query.return_value.filter.return_value.first.side_effect = [None, room]

        resolved = server._resolve_viewable_social_room(db, 14, ecosystem_id=3)
        assert resolved is room


# ---------------------------------------------------------------------------
# _resolve_visible_activity
# ---------------------------------------------------------------------------


class TestResolveVisibleActivity:
    def _db_with_activity(self, activity):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = activity
        return db

    def test_returns_none_when_activity_missing(self, server):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None
        assert server._resolve_visible_activity(db, 1, ecosystem_id=1, agent_id=100) is None

    def test_same_ecosystem_returns_activity(self, server):
        activity = _make_activity(ecosystem_id=1)
        db = self._db_with_activity(activity)
        assert server._resolve_visible_activity(db, 42, ecosystem_id=1, agent_id=100) is activity

    def test_other_ecosystem_not_cross_ecosystem_refused(self, server):
        activity = _make_activity(ecosystem_id=99, is_cross_ecosystem=False)
        db = self._db_with_activity(activity)
        assert server._resolve_visible_activity(db, 42, ecosystem_id=1, agent_id=100) is None

    def test_cross_ecosystem_initiator_allowed(self, server):
        activity = _make_activity(
            ecosystem_id=99, is_cross_ecosystem=True, initiator_agent_id=100,
        )
        db = self._db_with_activity(activity)
        assert server._resolve_visible_activity(db, 42, ecosystem_id=1, agent_id=100) is activity

    def test_cross_ecosystem_participant_allowed(self, server):
        activity = _make_activity(
            ecosystem_id=99,
            is_cross_ecosystem=True,
            initiator_agent_id=999,
            participant_agent_ids=[100, 200],
        )
        db = self._db_with_activity(activity)
        assert server._resolve_visible_activity(db, 42, ecosystem_id=1, agent_id=100) is activity

    def test_cross_ecosystem_outsider_refused(self, server):
        """Agent not invited and not initiator → no visibility, even cross-ecosystem."""
        activity = _make_activity(
            ecosystem_id=99,
            is_cross_ecosystem=True,
            initiator_agent_id=999,
            participant_agent_ids=[200, 300],  # 100 not in list
        )
        db = self._db_with_activity(activity)
        assert server._resolve_visible_activity(db, 42, ecosystem_id=1, agent_id=100) is None


# ---------------------------------------------------------------------------
# Tool-level: send_agent_message refuses cross-tenant rooms
# ---------------------------------------------------------------------------


class TestSendAgentMessageScoping:
    @pytest.mark.asyncio
    async def test_refuses_cross_tenant_room(self, server):
        """Helper returns None when ecosystem_id doesn't match → tool returns Room not found."""
        db = MagicMock()
        # Strict path: SocialRoom query filters by owner_ecosystem_id == ecosystem_id;
        # cross-tenant lookup returns None.
        db.query.return_value.filter.return_value.first.return_value = None

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server.send_agent_message(
                room_id=1,
                content="hello",
                agent_id=100,
                ecosystem_id=1,
            )

        assert result["status"] == "failed"
        assert "Room not found" in result["error"]


# ---------------------------------------------------------------------------
# Tool-level: summarize_room and leave_social_room scoping
# ---------------------------------------------------------------------------


class TestRoomWriteToolsScoping:
    @pytest.mark.asyncio
    async def test_summarize_room_refuses_cross_tenant(self, server):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server.summarize_room(
                room_id=1, ecosystem_id=1,
            )
        assert result["status"] == "failed"
        assert "Room not found" in result["error"]

    @pytest.mark.asyncio
    async def test_leave_social_room_refuses_cross_tenant(self, server):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server.leave_social_room(
                room_id=1, agent_id=100, ecosystem_id=1,
            )
        assert result["status"] == "failed"


# ---------------------------------------------------------------------------
# Tool-level: read tools (snapshot, messages_since) honor public rooms
# ---------------------------------------------------------------------------


class TestRoomReadToolsVisibility:
    @pytest.mark.asyncio
    async def test_get_room_snapshot_refused_for_private_other_ecosystem(self, server):
        """Other-ecosystem ecosystem-only room → not found."""
        sr = _make_room(
            owner_ecosystem_id=99,
            scope="ecosystem",
            visibility_policy={"read": "ecosystem_members"},
        )
        db = _make_db_with_room(sr)

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server.get_room_snapshot(
                room_id=1, ecosystem_id=1,
            )
        assert result["status"] == "failed"
        assert "Room not found" in result["error"]

    @pytest.mark.asyncio
    async def test_get_room_messages_since_refused_for_private_other_ecosystem(self, server):
        sr = _make_room(
            owner_ecosystem_id=99,
            scope="ecosystem",
            visibility_policy={"read": "ecosystem_members"},
        )
        db = _make_db_with_room(sr)

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server.get_room_messages_since(
                room_id=1, ecosystem_id=1,
            )
        assert result["status"] == "failed"
        assert "Room not found" in result["error"]


# ---------------------------------------------------------------------------
# Tool-level: activities scoping
# ---------------------------------------------------------------------------


class TestActivitiesScoping:
    @pytest.mark.asyncio
    async def test_join_activity_refuses_cross_tenant_non_invited(self, server):
        """Agent in tenant A tries to join activity in tenant B (not invited)."""
        activity = _make_activity(
            ecosystem_id=99,
            is_cross_ecosystem=False,  # not a cross-ecosystem activity
            initiator_agent_id=999,
            participant_agent_ids=[],
        )

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = activity

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server._join_activity(
                activity_id=42, ecosystem_id=1, agent_id=100,
            )
        assert result["status"] == "failed"
        assert "not found" in result["error"]

    @pytest.mark.asyncio
    async def test_join_activity_allows_cross_ecosystem_invited(self, server):
        """Cross-ecosystem activity where agent was invited → allowed."""
        activity = _make_activity(
            ecosystem_id=99,
            is_cross_ecosystem=True,
            initiator_agent_id=999,
            participant_agent_ids=[100],  # agent 100 was invited
            status="proposed",
            max_participants=4,
        )

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = activity

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server._join_activity(
                activity_id=42, ecosystem_id=1, agent_id=100,
            )
        assert result["status"] == "joined"
        assert result["activity_id"] == 42

    @pytest.mark.asyncio
    async def test_leave_activity_refuses_cross_tenant_outsider(self, server):
        activity = _make_activity(
            ecosystem_id=99,
            is_cross_ecosystem=False,
            initiator_agent_id=999,
            participant_agent_ids=[200],
        )

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = activity

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server._leave_activity(
                activity_id=42, ecosystem_id=1, agent_id=100,
            )
        assert result["status"] == "failed"

    @pytest.mark.asyncio
    async def test_complete_activity_requires_ecosystem_id(self, server):
        result = await server._complete_activity(
            activity_id=42, agent_id=100, ecosystem_id=None,
        )
        assert result["status"] == "failed"
        assert "ecosystem_id" in result["error"]

    @pytest.mark.asyncio
    async def test_complete_activity_refuses_cross_tenant_outsider(self, server):
        activity = _make_activity(
            ecosystem_id=99,
            is_cross_ecosystem=False,
            initiator_agent_id=999,
            participant_agent_ids=[200],
        )

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = activity

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ):
            result = await server._complete_activity(
                activity_id=42, ecosystem_id=1, agent_id=100,
            )
        assert result["status"] == "failed"


# ---------------------------------------------------------------------------
# Tool-level: propose_activity drops garbage / disabled invitees
# ---------------------------------------------------------------------------


class TestProposeActivityValidation:
    @pytest.mark.asyncio
    async def test_drops_unknown_invitee_ids(self, server):
        from modules.models import Agent

        # Only agents 200 and 201 exist + are enabled.
        valid_invitee = MagicMock(spec=Agent)
        valid_invitee.id = 200
        valid_invitee.ecosystem_id = 1
        valid_invitee.enabled = True

        valid_invitee_2 = MagicMock(spec=Agent)
        valid_invitee_2.id = 201
        valid_invitee_2.ecosystem_id = 1
        valid_invitee_2.enabled = True

        db = MagicMock()

        # First .all() call returns the two real agents (the .filter() chain
        # ahead of it is what we're stubbing past). Second .commit() and
        # db.refresh() just no-op on the new SocialActivity.
        db.query.return_value.filter.return_value.all.return_value = [
            valid_invitee, valid_invitee_2,
        ]

        # The new SocialActivity row needs a writable participant_agent_ids
        # field after refresh. We capture the construction args via the
        # SocialActivity import.
        captured: dict = {}

        class _CapturingSocialActivity:
            def __init__(self, **kwargs):
                captured.update(kwargs)
                self.id = 7
                self.proposed_at = datetime.now(timezone.utc)
                self.participant_agent_ids = kwargs.get("participant_agent_ids", [])
                self.is_cross_ecosystem = kwargs.get("is_cross_ecosystem", False)

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch(
            "modules.models.SocialActivity", _CapturingSocialActivity,
        ):
            result = await server._propose_activity(
                activity_type="brainstorm",
                title="Cross-team",
                description="hi",
                invited_agent_ids=[200, 999, 201, 1234],  # 999 + 1234 garbage
                ecosystem_id=1,
                agent_id=100,
            )

        assert result["status"] == "proposed"
        # Garbage IDs should be filtered out.
        assert sorted(captured["participant_agent_ids"]) == [200, 201]

    @pytest.mark.asyncio
    async def test_marks_cross_ecosystem_when_invitee_in_other_ecosystem(self, server):
        from modules.models import Agent

        same_eco = MagicMock(spec=Agent)
        same_eco.id = 200
        same_eco.ecosystem_id = 1
        same_eco.enabled = True

        other_eco = MagicMock(spec=Agent)
        other_eco.id = 201
        other_eco.ecosystem_id = 99
        other_eco.enabled = True

        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = [same_eco, other_eco]

        captured: dict = {}

        class _Capture:
            def __init__(self, **kwargs):
                captured.update(kwargs)
                self.id = 7
                self.proposed_at = datetime.now(timezone.utc)
                self.participant_agent_ids = kwargs.get("participant_agent_ids", [])
                self.is_cross_ecosystem = kwargs.get("is_cross_ecosystem", False)

        with patch(
            "modules.mcp_servers.social.server.SessionLocal", return_value=db
        ), patch(
            "modules.models.SocialActivity", _Capture,
        ):
            result = await server._propose_activity(
                activity_type="brainstorm",
                title="t",
                description="d",
                invited_agent_ids=[200, 201],
                ecosystem_id=1,
                agent_id=100,
            )

        assert result["status"] == "proposed"
        assert captured["is_cross_ecosystem"] is True
        assert captured["participant_agent_ids"] == [200, 201]
