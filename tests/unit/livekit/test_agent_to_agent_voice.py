"""Unit tests for agent-to-agent voice support.

Covers:
- ``parse_room_name`` + ``is_multi_agent_room`` helpers in
  ``modules.livekit.agent_worker``.
- ``resolve_dispatch_context`` precedence: explicit job metadata wins
  over room-name parsing; bad metadata falls back gracefully.
- ``LiveKitRoomManager.create_agent_conversation_session`` happy path
  and refusal cases (same agent twice, voice disabled, ecosystem
  inactive, missing agents).

The LiveKit Agent Dispatch network call is mocked at the
``modules.livekit.room_manager._dispatch_agent_workers`` boundary so
the test runs without an actual LiveKit server.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Worker entrypoint helpers (parse_room_name, is_multi_agent_room,
# resolve_dispatch_context)
# ---------------------------------------------------------------------------


class TestParseRoomName:
    def test_three_part_room_name(self):
        from modules.livekit.agent_worker import parse_room_name

        result = parse_room_name("admin:concierge:sess_abc123")
        assert result == {
            "ecosystem_slug": "admin",
            "agent_slug": "concierge",
            "session_id": "sess_abc123",
        }

    def test_session_id_with_colons_preserved(self):
        from modules.livekit.agent_worker import parse_room_name

        result = parse_room_name("eco:agent:s:e:s")
        assert result["session_id"] == "s:e:s"

    def test_two_part_falls_back_to_default_session(self):
        from modules.livekit.agent_worker import parse_room_name

        result = parse_room_name("admin:concierge")
        assert result["session_id"] == "default"


class TestIsMultiAgentRoom:
    def test_recognizes_marker(self):
        from modules.livekit.agent_worker import is_multi_agent_room

        assert is_multi_agent_room("admin:agent-conversation:sess_xyz") is True

    def test_rejects_normal_1to1_room(self):
        from modules.livekit.agent_worker import is_multi_agent_room

        assert is_multi_agent_room("admin:concierge:sess_abc") is False

    def test_handles_short_room_names(self):
        from modules.livekit.agent_worker import is_multi_agent_room

        assert is_multi_agent_room("admin") is False
        assert is_multi_agent_room("") is False


class TestResolveDispatchContext:
    def _ctx(self, *, room_name="admin:concierge:sess_abc", metadata=""):
        """Build a minimal stand-in for livekit-agents JobContext."""
        return SimpleNamespace(
            room=SimpleNamespace(name=room_name),
            job=SimpleNamespace(metadata=metadata),
        )

    def test_explicit_metadata_wins_over_room_name(self):
        from modules.livekit.agent_worker import resolve_dispatch_context

        # Room name says agent=concierge, but metadata says agent=research.
        # Metadata must win for multi-agent dispatches.
        meta = json.dumps({
            "ecosystem_slug": "admin",
            "agent_slug": "research",
            "session_id": "sess_xyz",
            "is_initiator": True,
            "opening_prompt": "Hi everyone",
        })
        ctx = self._ctx(
            room_name="admin:agent-conversation:sess_xyz", metadata=meta,
        )
        result = resolve_dispatch_context(ctx)

        assert result["agent_slug"] == "research"
        assert result["ecosystem_slug"] == "admin"
        assert result["session_id"] == "sess_xyz"
        assert result["is_initiator"] is True
        assert result["opening_prompt"] == "Hi everyone"
        assert result["dispatch_mode"] == "explicit"

    def test_metadata_filling_in_defaults_from_room_name(self):
        """Metadata can omit eco/session; falls back to room-name parse."""
        from modules.livekit.agent_worker import resolve_dispatch_context

        meta = json.dumps({"agent_slug": "research"})
        ctx = self._ctx(
            room_name="admin:agent-conversation:sess_xyz", metadata=meta,
        )
        result = resolve_dispatch_context(ctx)

        assert result["agent_slug"] == "research"
        assert result["ecosystem_slug"] == "admin"
        assert result["session_id"] == "sess_xyz"
        assert result["is_initiator"] is False
        assert result["opening_prompt"] is None
        assert result["dispatch_mode"] == "explicit"

    def test_missing_metadata_falls_back_to_room_name(self):
        from modules.livekit.agent_worker import resolve_dispatch_context

        ctx = self._ctx(room_name="admin:concierge:sess_abc")
        result = resolve_dispatch_context(ctx)

        assert result["agent_slug"] == "concierge"
        assert result["ecosystem_slug"] == "admin"
        assert result["session_id"] == "sess_abc"
        assert result["dispatch_mode"] == "auto"
        assert result["is_initiator"] is False

    def test_bad_metadata_json_falls_back_silently(self):
        from modules.livekit.agent_worker import resolve_dispatch_context

        ctx = self._ctx(
            room_name="admin:concierge:sess_abc",
            metadata="this is not json{",
        )
        result = resolve_dispatch_context(ctx)

        assert result["agent_slug"] == "concierge"
        assert result["dispatch_mode"] == "auto"

    def test_metadata_without_agent_slug_falls_back(self):
        """Metadata present but missing the required agent_slug → fall back."""
        from modules.livekit.agent_worker import resolve_dispatch_context

        meta = json.dumps({"ecosystem_slug": "admin", "session_id": "x"})
        ctx = self._ctx(
            room_name="admin:concierge:sess_abc", metadata=meta,
        )
        result = resolve_dispatch_context(ctx)

        # Missing agent_slug → metadata path skipped, room-name parse used.
        assert result["agent_slug"] == "concierge"
        assert result["dispatch_mode"] == "auto"


# ---------------------------------------------------------------------------
# LiveKitRoomManager.create_agent_conversation_session
# ---------------------------------------------------------------------------


def _agent(*, agent_id, slug, name, ecosystem_id=1, voice_enabled=True, enabled=True):
    """Build a fake Agent. ``voice_enabled`` is encoded in
    ``settings.voice.enabled`` to match the real model — there's no
    voice_enabled column on Agent."""
    a = MagicMock()
    a.id = agent_id
    a.slug = slug
    a.name = name
    a.ecosystem_id = ecosystem_id
    a.enabled = enabled
    # Voice opt-in lives in settings JSON. Voice-disabled agents
    # explicitly set settings.voice.enabled = False; voice-enabled
    # agents either have no setting (default True) or explicit True.
    if voice_enabled:
        a.settings = {}
    else:
        a.settings = {"voice": {"enabled": False}}
    return a


def _ecosystem(*, eco_id=1, slug="admin", is_active=True, access_level="public"):
    e = MagicMock()
    e.id = eco_id
    e.slug = slug
    e.is_active = is_active
    e.access_level = access_level
    return e


def _build_db(*, ecosystem=None, agents=None):
    """Build a mock SQLAlchemy session that returns specific rows.

    The room manager method calls:
      - db.query(Ecosystem).filter(...).first() → ecosystem
      - db.query(Agent).filter(...).all() → list of agents in the ID set
      - db.add(...), db.flush(), db.commit() → no-ops
    Plus User lookups for the listener (we leave that empty).
    """
    from modules.models import Agent, Ecosystem, User

    db = MagicMock()

    def _query(model):
        chain = MagicMock()
        if model is Ecosystem:
            chain.filter.return_value.first.return_value = ecosystem
        elif model is Agent:
            chain.filter.return_value.all.return_value = agents or []
            chain.filter.return_value.first.return_value = (
                (agents or [None])[0] if agents else None
            )
        elif model is User:
            chain.filter.return_value.first.return_value = None
        else:
            chain.filter.return_value.first.return_value = None
            chain.filter.return_value.all.return_value = []
        return chain

    db.query.side_effect = _query
    db.add = MagicMock()
    db.flush = MagicMock()
    db.commit = MagicMock()

    # When db.flush() is called after adding the Conversation, the new
    # row gets an id. We patch this in by intercepting db.add for
    # Conversation to assign an id.
    def _add_with_id(obj):
        if not hasattr(obj, "id") or obj.id is None:
            obj.id = 999  # synthetic id; fine for unit tests
    db.add.side_effect = _add_with_id

    return db


@pytest.fixture
def room_manager_factory():
    """Factory that builds a LiveKitRoomManager with mocked token + dispatch."""
    from modules.livekit.room_manager import LiveKitRoomManager

    def _build(db, dispatch_raises: Exception = None):
        manager = LiveKitRoomManager(db)
        # Mock the token service so we don't need real LiveKit creds.
        manager.token_service = MagicMock()
        manager.token_service.create_participant_token = MagicMock(
            return_value="fake.listener.jwt"
        )
        manager.token_service.get_livekit_url = MagicMock(
            return_value="ws://livekit:7880"
        )
        # Mock the dispatch helper since that does network IO.
        if dispatch_raises is not None:
            manager._dispatch_agent_workers = AsyncMock(
                side_effect=dispatch_raises
            )
        else:
            manager._dispatch_agent_workers = AsyncMock(return_value=None)
        return manager

    return _build


class TestCreateAgentConversationSessionHappyPath:
    @pytest.mark.asyncio
    async def test_creates_shared_room_and_distinct_sessions(
        self, room_manager_factory,
    ):
        agent_a = _agent(agent_id=10, slug="alpha", name="Alpha")
        agent_b = _agent(agent_id=20, slug="beta", name="Beta")
        db = _build_db(ecosystem=_ecosystem(), agents=[agent_a, agent_b])
        manager = room_manager_factory(db)

        result = await manager.create_agent_conversation_session(
            ecosystem_id=1,
            agent_a_id=10,
            agent_b_id=20,
            opening_prompt="Let's discuss federation.",
        )

        # Single shared room with the multi-agent marker.
        assert ":agent-conversation:" in result["room_name"]
        assert result["room_name"].startswith("admin:agent-conversation:")

        # Two distinct VoiceSessions, both linked to the same conversation.
        assert result["session_a"]["session_id"] != result["session_b"]["session_id"]
        assert result["session_a"]["agent_id"] == 10
        assert result["session_b"]["agent_id"] == 20
        assert result["session_a"]["slug"] == "alpha"
        assert result["session_b"]["slug"] == "beta"
        assert result["conversation_id"] == 999  # synthetic id from _build_db

        # Listener token issued and dispatched flag set.
        assert result["listener_token"] == "fake.listener.jwt"
        assert result["dispatched"] is True
        assert result["dispatch_error"] is None

    @pytest.mark.asyncio
    async def test_listener_token_is_read_only(self, room_manager_factory):
        agent_a = _agent(agent_id=10, slug="alpha", name="Alpha")
        agent_b = _agent(agent_id=20, slug="beta", name="Beta")
        db = _build_db(ecosystem=_ecosystem(), agents=[agent_a, agent_b])
        manager = room_manager_factory(db)

        await manager.create_agent_conversation_session(
            ecosystem_id=1,
            agent_a_id=10,
            agent_b_id=20,
            opening_prompt="hi",
        )

        token_call = manager.token_service.create_participant_token.call_args
        assert token_call.kwargs["can_publish"] is False
        assert token_call.kwargs["can_subscribe"] is True
        assert token_call.kwargs["can_publish_data"] is False

    @pytest.mark.asyncio
    async def test_dispatch_metadata_carries_initiator_flag(
        self, room_manager_factory,
    ):
        """The first agent should be the initiator, the second should not be."""
        agent_a = _agent(agent_id=10, slug="alpha", name="Alpha")
        agent_b = _agent(agent_id=20, slug="beta", name="Beta")
        db = _build_db(ecosystem=_ecosystem(), agents=[agent_a, agent_b])
        manager = room_manager_factory(db)

        await manager.create_agent_conversation_session(
            ecosystem_id=1,
            agent_a_id=10,
            agent_b_id=20,
            opening_prompt="kick off",
        )

        manager._dispatch_agent_workers.assert_awaited_once()
        call = manager._dispatch_agent_workers.await_args
        agents_meta = call.kwargs["agents_with_metadata"]
        assert len(agents_meta) == 2

        # By construction agent_a is index 0 and is the initiator.
        assert agents_meta[0]["agent_slug"] == "alpha"
        assert agents_meta[0]["is_initiator"] is True
        assert agents_meta[0]["opening_prompt"] == "kick off"

        assert agents_meta[1]["agent_slug"] == "beta"
        assert agents_meta[1]["is_initiator"] is False
        assert agents_meta[1]["opening_prompt"] is None


class TestCreateAgentConversationSessionRefusals:
    @pytest.mark.asyncio
    async def test_refuses_same_agent_twice(self, room_manager_factory):
        db = _build_db()
        manager = room_manager_factory(db)

        with pytest.raises(ValueError, match="distinct"):
            await manager.create_agent_conversation_session(
                ecosystem_id=1,
                agent_a_id=10,
                agent_b_id=10,
                opening_prompt="hi",
            )

    @pytest.mark.asyncio
    async def test_refuses_inactive_ecosystem(self, room_manager_factory):
        db = _build_db(ecosystem=None)  # not found → treated as inactive
        manager = room_manager_factory(db)

        with pytest.raises(ValueError, match="not found or inactive"):
            await manager.create_agent_conversation_session(
                ecosystem_id=1,
                agent_a_id=10,
                agent_b_id=20,
                opening_prompt="hi",
            )

    @pytest.mark.asyncio
    async def test_refuses_missing_agent(self, room_manager_factory):
        # Only agent_a exists; agent_b is missing.
        agent_a = _agent(agent_id=10, slug="alpha", name="Alpha")
        db = _build_db(ecosystem=_ecosystem(), agents=[agent_a])
        manager = room_manager_factory(db)

        with pytest.raises(ValueError, match="not found"):
            await manager.create_agent_conversation_session(
                ecosystem_id=1,
                agent_a_id=10,
                agent_b_id=99,
                opening_prompt="hi",
            )

    @pytest.mark.asyncio
    async def test_refuses_voice_disabled_agent(self, room_manager_factory):
        agent_a = _agent(agent_id=10, slug="alpha", name="Alpha")
        agent_b = _agent(agent_id=20, slug="beta", name="Beta", voice_enabled=False)
        db = _build_db(ecosystem=_ecosystem(), agents=[agent_a, agent_b])
        manager = room_manager_factory(db)

        with pytest.raises(ValueError, match="voice"):
            await manager.create_agent_conversation_session(
                ecosystem_id=1,
                agent_a_id=10,
                agent_b_id=20,
                opening_prompt="hi",
            )


class TestDispatchFailureIsBestEffort:
    @pytest.mark.asyncio
    async def test_dispatch_failure_keeps_rows_and_surfaces_error(
        self, room_manager_factory,
    ):
        """If dispatch fails, the DB rows remain so the caller can retry."""
        agent_a = _agent(agent_id=10, slug="alpha", name="Alpha")
        agent_b = _agent(agent_id=20, slug="beta", name="Beta")
        db = _build_db(ecosystem=_ecosystem(), agents=[agent_a, agent_b])
        manager = room_manager_factory(
            db, dispatch_raises=RuntimeError("LiveKit unreachable"),
        )

        result = await manager.create_agent_conversation_session(
            ecosystem_id=1,
            agent_a_id=10,
            agent_b_id=20,
            opening_prompt="hi",
        )

        assert result["dispatched"] is False
        assert "LiveKit unreachable" in result["dispatch_error"]
        # The room name + sessions are still set so the caller can retry
        # the dispatch separately.
        assert result["room_name"]
        assert result["session_a"]["session_id"]
        assert result["session_b"]["session_id"]
        # And the listener token was still issued.
        assert result["listener_token"]
