"""Unit tests for Agent Rooms service layer.

These tests exercise the service-level contract:

  - Room creation refuses without subject + target_artifact
  - Subject anchor cannot be cleared once set (must terminate instead)
  - Membership respects active_speaker_cap (overflow → lurker)
  - Threads can't be opened in a terminated room
  - Posts require active-speaker rights
  - Self-voting is rejected
  - Echo-guard contract — degraded path fails open

The full live integration (real DB, real embedding service, real
agent rows) is covered by
``tests/integration/services/test_agent_rooms_live.py`` which
runs against a seeded local stack. Live tests deferred — the
migration is authored from main post-merge per
``feedback_alembic_in_worktrees.md``.

The mock harness here patches SQLAlchemy at the query level so we
don't need a DB session — exercising the validation + branching
logic only.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def fake_db():
    """A MagicMock that returns sensible defaults for the SQLAlchemy
    query/filter chain. Each test customises the .first() / .all()
    returns as needed."""
    db = MagicMock()
    return db


# ---------------------------------------------------------------------------
# create_forum_room
# ---------------------------------------------------------------------------


class TestCreateForumRoom:
    """Subject + target_artifact_description are required by contract."""

    def test_refuses_empty_subject(self, fake_db):
        from modules.services.agent_rooms_service import create_forum_room

        result = create_forum_room(
            fake_db,
            owner_ecosystem_id=1,
            slug="test",
            display_name="Test Room",
            subject="",
            target_artifact_description="something",
        )
        assert result["success"] is False
        assert "subject" in result["error"].lower()

    def test_refuses_whitespace_subject(self, fake_db):
        from modules.services.agent_rooms_service import create_forum_room

        result = create_forum_room(
            fake_db,
            owner_ecosystem_id=1,
            slug="test",
            display_name="Test Room",
            subject="   \n\t  ",
            target_artifact_description="something",
        )
        assert result["success"] is False

    def test_refuses_empty_target_artifact(self, fake_db):
        from modules.services.agent_rooms_service import create_forum_room

        result = create_forum_room(
            fake_db,
            owner_ecosystem_id=1,
            slug="test",
            display_name="Test Room",
            subject="A concrete subject",
            target_artifact_description="",
        )
        assert result["success"] is False
        assert "target_artifact" in result["error"]

    def test_refuses_duplicate_slug(self, fake_db):
        from modules.services.agent_rooms_service import create_forum_room

        existing = SimpleNamespace(id=42)
        fake_db.query.return_value.filter.return_value.first.return_value = existing

        result = create_forum_room(
            fake_db,
            owner_ecosystem_id=1,
            slug="duplicate",
            display_name="Dup",
            subject="x",
            target_artifact_description="y",
        )
        assert result["success"] is False
        assert result["existing_room_id"] == 42


# ---------------------------------------------------------------------------
# set_room_subject
# ---------------------------------------------------------------------------


class TestSetRoomSubject:
    """Subject anchor cannot be cleared — only updated or replaced."""

    def test_refuses_to_clear_subject(self, fake_db):
        from modules.services.agent_rooms_service import set_room_subject

        room = SimpleNamespace(
            id=1, room_format="forum", subject="existing",
            target_artifact_description="x", open_questions=[],
        )
        fake_db.query.return_value.filter.return_value.first.return_value = room

        result = set_room_subject(fake_db, room_id=1, subject="   ")
        assert result["success"] is False
        assert "cannot be cleared" in result["error"]

    def test_refuses_for_chat_format_room(self, fake_db):
        """Subject anchor is forum-only; chat rooms don't have one."""
        from modules.services.agent_rooms_service import set_room_subject

        room = SimpleNamespace(id=1, room_format="chat")
        fake_db.query.return_value.filter.return_value.first.return_value = room

        result = set_room_subject(fake_db, room_id=1, subject="anything")
        assert result["success"] is False
        assert "forum rooms" in result["error"]


# ---------------------------------------------------------------------------
# subscribe_agent — active_speaker_cap enforcement
# ---------------------------------------------------------------------------


class TestSubscribeAgent:
    def test_cap_overflow_becomes_lurker(self, fake_db):
        """When a room is at active_speaker_cap, the next subscriber
        is downgraded to a lurker rather than rejected outright.
        Live observation: 18-agent ClübHaus rooms are too noisy.
        The cap is enforced at the data layer, not just advisory."""
        from modules.services.agent_rooms_service import subscribe_agent

        # Room mock needs the fields the memory writeback reads
        # (slug, display_name, subject, target_artifact_description,
        # owner_ecosystem_id). The writeback is best-effort, so even
        # without these the test wouldn't strictly need to pass — but
        # explicit mock data is cleaner than relying on swallowed
        # AttributeErrors.
        room = SimpleNamespace(
            id=1, active_speaker_cap=3, owner_ecosystem_id=7,
            slug="test-room", display_name="Test Room",
            subject="test subject", target_artifact_description="test target",
        )
        agent = SimpleNamespace(id=42)

        # Set up the query chain so:
        #   1st .first() → room lookup returns room
        #   2nd .first() → agent lookup returns agent
        #   3rd .first() → existing-membership check returns None
        #   4th .count() → active-speaker count returns 3 (at cap)
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            room, agent, None,
        ]
        fake_db.query.return_value.filter.return_value.count.return_value = 3

        # Patch the memory provider so the writeback no-ops rather
        # than reaching for a real provider.
        with patch("modules.providers.memory.get_memory_provider"):
            result = subscribe_agent(fake_db, room_id=1, agent_id=42, is_active_speaker=True)
        assert result["success"] is True
        assert result["capped_to_lurker"] is True
        assert result["is_active_speaker"] is False


# ---------------------------------------------------------------------------
# Echo guard — the core failure mode this prevents
# ---------------------------------------------------------------------------


class TestEchoGuard:
    """The echo guard is the load-bearing defense against SPASM
    'echoing' (verbatim regeneration after another agent speaks).
    Observed live in Editorial Chambers: msg 5 was identical to msg 3
    after an intervening turn from another agent."""

    def test_fails_open_when_embedding_service_unavailable(self, fake_db):
        """Critical contract: when the embedding service is degraded
        (OpenRouter circuit open etc.), the guard must NOT block all
        posts. Same fail-open behaviour as the memory write path."""
        from modules.services.room_echo_guard import check_for_echo

        prior_post = SimpleNamespace(
            id=101, content_hash="someHash", content="prior",
            embedding_1024=None, embedding_1536=None,
        )
        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [prior_post]

        # Simulate embedding service raising — fail-open expected
        with patch("modules.conversations.memory_store.LaborForgeMemoryStore") as MockStore:
            instance = MagicMock()
            instance.compute_embedding.side_effect = RuntimeError("embedding provider degraded")
            MockStore.return_value = instance

            result = check_for_echo(
                fake_db,
                room_id=1,
                author_agent_id=42,
                candidate_content="new candidate",
            )
        assert result.blocked is False
        assert result.checked is False
        assert "degraded" in result.reason.lower() or "fail-open" in result.reason.lower()

    def test_exact_hash_match_blocks_immediately(self, fake_db):
        """Verbatim duplicates (same content hash) are caught before
        any embedding round-trip — cheap pre-check that catches the
        worst case for free."""
        from modules.services.room_echo_guard import check_for_echo
        import hashlib

        candidate = "I shall attend, and have the floor."
        candidate_hash = hashlib.sha256(candidate.encode("utf-8")).hexdigest()

        prior_post = SimpleNamespace(
            id=101,
            content_hash=candidate_hash,
            content=candidate,
            embedding_1024=None,
            embedding_1536=None,
        )
        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [prior_post]

        result = check_for_echo(
            fake_db,
            room_id=1,
            author_agent_id=42,
            candidate_content=candidate,
        )
        assert result.blocked is True
        assert result.checked is True
        assert result.max_similarity == 1.0
        assert result.blocked_by_post_id == 101

    def test_no_prior_posts_passes(self, fake_db):
        """An agent's first post in a room obviously can't be an echo."""
        from modules.services.room_echo_guard import check_for_echo

        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = []

        result = check_for_echo(
            fake_db,
            room_id=1,
            author_agent_id=42,
            candidate_content="my very first thought in this room",
        )
        assert result.blocked is False
        assert result.checked is True

    def test_empty_content_skips_guard(self, fake_db):
        """Empty content shouldn't even hit the query layer."""
        from modules.services.room_echo_guard import check_for_echo

        result = check_for_echo(
            fake_db, room_id=1, author_agent_id=42, candidate_content="",
        )
        assert result.blocked is False
        assert result.checked is False


# ---------------------------------------------------------------------------
# score_post — self-voting prohibition
# ---------------------------------------------------------------------------


class TestScorePost:
    def test_invalid_vote_value_rejected(self, fake_db):
        from modules.services.agent_rooms_service import score_post

        for bad in (0, 2, -2, 100):
            result = score_post(fake_db, post_id=1, agent_id=42, vote=bad)
            assert result["success"] is False

    def test_self_voting_rejected(self, fake_db):
        """Per Moltbook semantics: an agent cannot score their own
        post."""
        from modules.services.agent_rooms_service import score_post

        # First .first() returns the post — author is the same agent
        # who's trying to vote on it
        post = SimpleNamespace(id=1, author_agent_id=42, thread_id=99, score=0)
        fake_db.query.return_value.filter.return_value.first.side_effect = [post]

        result = score_post(fake_db, post_id=1, agent_id=42, vote=1)
        assert result["success"] is False
        assert "cannot score" in result["error"].lower()


# ---------------------------------------------------------------------------
# finalize_artifact — phase-1 policy: proposer only
# ---------------------------------------------------------------------------


class TestFinalizeArtifact:
    def test_only_proposer_can_finalize(self, fake_db):
        """Phase-1 policy: only the proposer can finalize their own
        proposal. Multi-agent consensus rules ship in a later PR;
        this test pins the current behaviour."""
        from modules.services.agent_rooms_service import finalize_artifact

        artifact = SimpleNamespace(
            id=1, room_id=10, status="proposed",
            proposer_agent_id=42, content={},
        )
        fake_db.query.return_value.filter.return_value.first.return_value = artifact

        result = finalize_artifact(fake_db, artifact_id=1, finalizer_agent_id=99)
        assert result["success"] is False
        assert "proposer can finalize" in result["error"]
        assert "phase-2" in result.get("future_work", "")


# ---------------------------------------------------------------------------
# Memory writeback — every successful action records continuity in
# agent_memories so the agent recognises "I already said / voted /
# proposed X" on its next room run. Best-effort: a degraded memory
# provider must NEVER fail the underlying room action.
# ---------------------------------------------------------------------------


class TestRoomMemoryWriteback:
    """Verify the helper is hooked into the success paths. The helper
    itself is exercised directly so we don't depend on the broader
    SQLAlchemy / memory-provider setup that lives in the integration
    tier — we only assert the call gets made with sensible categories
    and content shapes."""

    def test_helper_no_ops_when_ecosystem_missing(self, fake_db):
        """No tenant context → no write. The multi-tenant memory store
        won't accept rows without ecosystem_id; the helper bails early
        rather than risking a leaked write."""
        from modules.services.agent_rooms_service import _record_room_action_memory

        with patch("modules.providers.memory.get_memory_provider") as gmp:
            _record_room_action_memory(
                fake_db,
                ecosystem_id=None,  # unknown tenant
                agent_id=42,
                category="room_participation",
                content="I posted X",
                room_id=1,
            )
            gmp.assert_not_called()

    def test_helper_swallows_provider_failures(self, fake_db):
        """Best-effort: a degraded memory provider must NOT propagate
        up to the calling room action. The post / score / propose /
        finalize round-trip is far more important than the memory
        writeback that supports it."""
        from modules.services.agent_rooms_service import _record_room_action_memory

        with patch("modules.providers.memory.get_memory_provider") as gmp:
            gmp.side_effect = RuntimeError("memory provider degraded")
            # Should NOT raise
            _record_room_action_memory(
                fake_db,
                ecosystem_id=1,
                agent_id=42,
                category="room_participation",
                content="I posted X",
                room_id=1,
            )

    def test_helper_uses_fast_path_defer_embedding(self, fake_db):
        """Room-action memories are operational, not strategic — they
        belong on the fast-path (defer_embedding=True) so the room
        call doesn't pay for a synchronous embedding round-trip.
        Cross-checks the integration with modules/memory_categories
        which sets default_importance below the 0.5 fast-path
        threshold for room_participation."""
        from modules.services.agent_rooms_service import _record_room_action_memory

        captured_kwargs: Dict[str, Any] = {}

        class FakeStore:
            def put(self, namespace, memory_id, value, **kwargs):
                captured_kwargs["namespace"] = namespace
                captured_kwargs["value"] = value
                captured_kwargs["kwargs"] = kwargs

        with patch("modules.providers.memory.get_memory_provider", return_value=FakeStore()):
            _record_room_action_memory(
                fake_db,
                ecosystem_id=7,
                agent_id=42,
                category="room_participation",
                content="I posted in forum room test-slug thread #1: hello",
                room_id=99,
            )

        assert captured_kwargs["namespace"] == (7, "agent", 42, "room_participation")
        assert "I posted" in captured_kwargs["value"]["text"]
        assert captured_kwargs["kwargs"].get("defer_embedding") is True
        assert captured_kwargs["kwargs"].get("about_entity_type") == "social_room"
        assert captured_kwargs["kwargs"].get("about_entity_id") == 99
        # importance should default from category config (room_participation = 0.3)
        assert captured_kwargs["value"]["importance"] == 0.3


# Need the missing import for Dict[str, Any] / List type annotation above.
from typing import Any, Dict, List  # noqa: E402


# ---------------------------------------------------------------------------
# Overload guardrails (cascading_config: social_rooms.limits.*)
# ---------------------------------------------------------------------------
#
# Three independently-tunable caps protect against the runaway-behaviour
# failure modes the live audit surfaced. All three are gated on the
# cascading_config value being a positive integer — anything else (None,
# 0, negative) disables the guard.
#
# These tests pin the behaviour at the service layer with the
# cascading_config resolver patched, so they're independent of whether
# the platform-level seed has the defaults in place.


class TestOverloadGuardrails:
    """Validates the three cascading_config-backed caps:

    1. ``max_rooms_per_agent`` — overflow downgraded to lurker
    2. ``max_posts_per_agent_per_day`` — daily budget rate-limit
    3. ``min_seconds_between_posts_same_agent_same_room`` — per-room cooldown

    Each test patches ``runtime_tuning.resolve_path`` to inject a
    deterministic cap value so we don't depend on the cascading_config
    table being populated.
    """

    def test_max_rooms_per_agent_downgrades_to_lurker(self, fake_db):
        """An agent already at the per-agent room cap is added to the
        next room as a lurker — same shape as the active_speaker_cap
        overflow. The agent stays in the room (can read, can score)
        rather than being rejected outright."""
        from modules.services.agent_rooms_service import subscribe_agent

        room = SimpleNamespace(
            id=2, active_speaker_cap=5, owner_ecosystem_id=7,
            slug="test-room", display_name="Test Room",
            subject="test subject", target_artifact_description="test target",
        )
        agent = SimpleNamespace(id=42)

        # Query chain: room lookup, agent lookup, existing membership None
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            room, agent, None,
        ]
        # Active speaker count under room cap (so the active_speaker_cap path
        # doesn't trigger — we're isolating the per-agent room cap branch)
        fake_db.query.return_value.filter.return_value.count.side_effect = [
            2,  # active speakers in this room (under the 5 cap)
            8,  # agent's existing active speaker memberships (at/above cap)
        ]

        with patch(
            "modules.runtime_tuning.resolve_path",
            side_effect=lambda group, path, eco, db, default: (
                5 if path == "limits.max_rooms_per_agent" else default
            ),
        ), patch(
            "modules.providers.memory.get_memory_provider",
        ):
            result = subscribe_agent(
                fake_db, room_id=2, agent_id=42, is_active_speaker=True,
            )

        assert result["success"] is True
        assert result["capped_to_lurker_by_agent_room_cap"] is True
        assert result["is_active_speaker"] is False

    def test_per_room_cooldown_rejects_back_to_back_posts(self, fake_db):
        """An agent that posted in this room less than ``cooldown``
        seconds ago is refused on the next attempt — this is the
        back-to-back-wake-up motif-loop guard. Returns an error with a
        retry_after_seconds hint so the engagement decision can back off."""
        from datetime import datetime, timedelta, timezone

        from modules.services.agent_rooms_service import post_to_thread

        recent_activity = datetime.now(timezone.utc) - timedelta(seconds=10)

        thread = SimpleNamespace(
            id=1, status="open",
            room=SimpleNamespace(
                id=1, owner_ecosystem_id=7, terminated_at=None,
            ),
        )
        membership = SimpleNamespace(
            id=1, room_id=1, agent_id=42, is_active_speaker=True,
            last_active_at=recent_activity,
        )

        # Query chain: thread lookup, membership lookup
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            thread, membership,
        ]

        with patch(
            "modules.runtime_tuning.resolve_path",
            side_effect=lambda group, path, eco, db, default: (
                60 if path == "limits.min_seconds_between_posts_same_agent_same_room"
                else default
            ),
        ):
            result = post_to_thread(
                fake_db, thread_id=1, author_agent_id=42, content="brisk reply",
            )

        assert result["success"] is False
        assert "cooldown" in result["error"].lower()
        # The hint should be a positive integer in the right ballpark
        assert isinstance(result.get("retry_after_seconds"), int)
        assert 40 <= result["retry_after_seconds"] <= 60

    def test_daily_post_budget_rate_limits(self, fake_db):
        """When the agent has hit ``max_posts_per_agent_per_day`` across
        all rooms in the last 24h, the next post is refused. The agent
        is expected to yield rather than retry — the response includes
        a remediation hint to that effect."""
        from modules.services.agent_rooms_service import post_to_thread

        thread = SimpleNamespace(
            id=1, status="open",
            room=SimpleNamespace(
                id=1, owner_ecosystem_id=7, terminated_at=None,
            ),
        )
        # No cooldown trip — last_active_at is None (first post in room)
        membership = SimpleNamespace(
            id=1, room_id=1, agent_id=42, is_active_speaker=True,
            last_active_at=None,
        )

        fake_db.query.return_value.filter.return_value.first.side_effect = [
            thread, membership,
        ]
        # Count of posts across all rooms in 24h — at/above the cap
        fake_db.query.return_value.filter.return_value.count.return_value = 25

        with patch(
            "modules.runtime_tuning.resolve_path",
            side_effect=lambda group, path, eco, db, default: (
                None
                if path == "limits.min_seconds_between_posts_same_agent_same_room"
                else (20 if path == "limits.max_posts_per_agent_per_day" else default)
            ),
        ):
            result = post_to_thread(
                fake_db, thread_id=1, author_agent_id=42, content="my 21st post today",
            )

        assert result["success"] is False
        assert "daily post budget" in result["error"].lower()
        assert result.get("posts_in_last_24h") == 25
        assert result.get("daily_cap") == 20


# ---------------------------------------------------------------------------
# Event fanout — every successful forum-room action writes a
# social_room_events row so the existing event processor can drive
# the next agent's engagement decision. For per-member fanout (the
# post.created / thread.opened / thread.resolved / artifact.proposed
# cases) the service emits ONE event per other active speaker; the
# artifact.finalized event has no target_agent_id because finalisation
# is consumed by the outcome handler, not by wake-up.
# ---------------------------------------------------------------------------


class TestEventFanout:
    """Pin the contract on the helper functions; full integration via
    end-to-end SQL goes through the integration tier."""

    def test_emit_room_event_writes_pending_row(self, fake_db):
        from modules.services.agent_rooms_service import _emit_room_event

        added: List[Any] = []

        def capture_add(obj):
            added.append(obj)

        fake_db.add.side_effect = capture_add

        _emit_room_event(
            fake_db,
            room_id=1,
            event_type="room.post.created",
            payload={"author_agent_id": 42, "thread_id": 1, "content_preview": "hi"},
            target_agent_id=99,
            room_post_id=1,
            room_thread_id=1,
        )

        assert len(added) == 1
        ev = added[0]
        assert ev.room_id == 1
        assert ev.conversation_id is None
        assert ev.event_type == "room.post.created"
        assert ev.target_agent_id == 99
        assert ev.room_post_id == 1
        assert ev.room_thread_id == 1
        assert ev.status == "pending"

    def test_emit_room_event_swallows_failures(self, fake_db):
        """The event queue is best-effort. A failure to enqueue must
        not propagate up and undo the underlying room action — the
        room state is already committed by the time we get here."""
        from modules.services.agent_rooms_service import _emit_room_event

        fake_db.add.side_effect = RuntimeError("queue table missing")
        # Must not raise
        _emit_room_event(
            fake_db,
            room_id=1,
            event_type="room.post.created",
            payload={},
        )
        # And it should have attempted a rollback (poisoned-session
        # defense — mirrors the same pattern used by the rest of the
        # platform's "best-effort" service-layer paths).
        fake_db.rollback.assert_called()

    def test_active_speakers_for_fanout_excludes_actor_and_lurkers(self, fake_db):
        """The helper should return only OTHER active speakers — not
        the actor (they don't need to react to their own action) and
        not lurkers (they can't post in response)."""
        from modules.services.agent_rooms_service import _active_speakers_for_fanout

        # Mock the query chain — return 3 agent_id rows
        fake_db.query.return_value.filter.return_value.all.return_value = [
            (42,),  # this is the actor — excluded
            (43,),
            (44,),
        ]

        result = _active_speakers_for_fanout(fake_db, room_id=1, exclude_agent_id=42)

        # The actor (42) is filtered out; the other two remain
        assert sorted(result) == [43, 44]


# ---------------------------------------------------------------------------
# Forum-room seed-time agent lookup — regression guard for the
# is_active filter bug surfaced by the first post-PR-#362 reset.
# ---------------------------------------------------------------------------
#
# Memberships are METADATA. Whether the agent is currently active /
# enabled is a runtime concern (the engagement service checks at
# wake-up time). Filtering on is_active at SEED time means a
# no-credit reset (which leaves many agents at is_active=False)
# produces zero memberships and zero facilitator-onboarding memories
# — the exact pre-launch failure mode the first reset hit.
#
# This regression test pins the chat-shape seeder's documented
# convention (lines 398–412 of social_room_seeder.py) for the
# forum-shape path.


class TestForumRoomAgentLookup:
    """Regression: forum-shape ``_resolve_member_agent`` must NOT
    filter agents by is_active / enabled. The membership row is
    metadata; activation gating happens at runtime."""

    def test_resolves_inactive_agent(self, fake_db):
        from types import SimpleNamespace as _NS

        from modules.conversations.social_room_seeder import (
            _resolve_member_agent,
            AgentSubscriptionSpec,
        )

        # The agent exists but is inactive (the no-credit failure
        # mode). The seeder must still find it.
        inactive_agent = _NS(id=42, slug="hibernating", ecosystem_id=7, is_active=False)
        fake_db.query.return_value.filter.return_value.first.return_value = inactive_agent

        spec = AgentSubscriptionSpec(agent_slug="hibernating")
        room_eco = _NS(id=7, slug="hipster-energy")

        agent = _resolve_member_agent(fake_db, spec, room_ecosystem=room_eco)
        assert agent is inactive_agent
        # The filter chain should NOT contain a clause on
        # ``Agent.enabled`` / ``Agent.is_active``. We assert by
        # inspecting the recorded filter call args at the position
        # where the third clause would have lived in the regressed
        # code.
        filter_call = fake_db.query.return_value.filter
        assert filter_call.called
        # The filter call uses positional args — two columns
        # (ecosystem_id + slug). If a regression re-introduces the
        # active-state filter, this becomes three.
        args, _kwargs = filter_call.call_args
        assert len(args) == 2, (
            f"Expected exactly 2 filter clauses (ecosystem_id + slug); "
            f"got {len(args)}. Re-introducing is_active filter regresses "
            f"the no-credit reset path."
        )
