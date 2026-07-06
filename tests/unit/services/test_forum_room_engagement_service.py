"""Unit tests for ForumRoomEngagementService.

These tests exercise the engagement-service contract WITHOUT calling
the LLM — the LLM invocation is mocked so the tests verify:

  - LLM-degraded failures fail-open (event marked failed; no raise)
  - JSON parsing handles bare JSON, markdown-fenced JSON, and prose-
    wrapped JSON
  - "silent" / no-parseable-action returns engaged=False, no dispatch
  - Each action type routes to the correct service-layer call with
    the calling agent's identity as the actor (caller-is-actor)
  - Skip-reason logic for outcome events, unknown event types, and
    rooms that are terminated

Full integration (real LLM, real DB, real agents) lives in the
integration tier and runs against a seeded local stack with credits.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def fake_db():
    return MagicMock()


@pytest.fixture
def service(fake_db):
    from modules.services.forum_room_engagement_service import (
        ForumRoomEngagementService,
    )
    return ForumRoomEngagementService(fake_db, ecosystem_id=7)


# ---------------------------------------------------------------------------
# Skip / no-op paths
# ---------------------------------------------------------------------------


class TestEngagementSkipPaths:
    """Events the engagement service deliberately does NOT consume.
    Each returns a structured result with skipped_reason so the
    processor can mark the event accordingly without retrying."""

    def test_skips_finalized_event(self, service):
        event = SimpleNamespace(
            id=1, event_type="room.artifact.finalized",
            target_agent_id=42, room_id=1, payload={},
            room_post_id=None, room_thread_id=None, room_artifact_id=1,
        )
        r = service.engage_for_event(event)
        assert r["engaged"] is False
        assert "not consumed by engagement" in r["skipped_reason"]

    def test_skips_unknown_event_type(self, service):
        event = SimpleNamespace(
            id=1, event_type="message.created",  # V1 chat event
            target_agent_id=42, room_id=None, payload={},
            room_post_id=None, room_thread_id=None, room_artifact_id=None,
        )
        r = service.engage_for_event(event)
        assert r["engaged"] is False
        assert "not consumed" in r["skipped_reason"]

    def test_skips_event_without_target(self, service):
        event = SimpleNamespace(
            id=1, event_type="room.post.created",
            target_agent_id=None,  # missing
            room_id=1, payload={},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
        )
        r = service.engage_for_event(event)
        assert r["engaged"] is False
        assert "target_agent_id" in r["skipped_reason"]

    def test_skips_event_without_room_id(self, service):
        event = SimpleNamespace(
            id=1, event_type="room.post.created",
            target_agent_id=42, room_id=None, payload={},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
        )
        r = service.engage_for_event(event)
        assert r["engaged"] is False
        assert "room_id" in r["skipped_reason"]

    def test_skips_terminated_room(self, service, fake_db):
        from datetime import datetime, timezone

        event = SimpleNamespace(
            id=1, event_type="room.post.created",
            target_agent_id=42, room_id=1, payload={},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
        )
        agent = SimpleNamespace(id=42, name="Test", ecosystem_id=7)
        room = SimpleNamespace(
            id=1, terminated_at=datetime.now(timezone.utc),
        )
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            agent, room,
        ]
        r = service.engage_for_event(event)
        assert r["engaged"] is False
        assert "terminated" in r["skipped_reason"]


# ---------------------------------------------------------------------------
# JSON action parser
# ---------------------------------------------------------------------------


class TestActionParser:
    """The LLM is asked to return only JSON, but models sometimes wrap
    it in fences or prose. Parser must be permissive — extract the
    first balanced object — but reject garbage that doesn't decode."""

    def test_parses_bare_json(self, service):
        r = service._parse_action('{"action": "silent"}')
        assert r == {"action": "silent"}

    def test_parses_markdown_fenced_json(self, service):
        raw = '```json\n{"action": "score", "post_id": 1, "vote": 1}\n```'
        r = service._parse_action(raw)
        assert r["action"] == "score"
        assert r["post_id"] == 1
        assert r["vote"] == 1

    def test_parses_json_with_prose_prefix(self, service):
        raw = (
            "Sure, here is my decision:\n"
            '{"action": "post", "thread_id": 1, "content": "hello"}'
        )
        r = service._parse_action(raw)
        assert r["action"] == "post"
        assert r["thread_id"] == 1

    def test_returns_none_for_no_json(self, service):
        assert service._parse_action("I will stay silent.") is None

    def test_returns_none_for_unbalanced_braces(self, service):
        assert service._parse_action("{not json") is None
        assert service._parse_action("") is None

    def test_returns_none_for_empty(self, service):
        assert service._parse_action(None) is None  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# LLM-degraded fail-open
# ---------------------------------------------------------------------------


class TestLLMFailOpen:
    """When the LLM call fails, the engagement service must NOT raise.
    It marks the event failed and returns a structured error so the
    processor can advance to the next event."""

    def test_llm_failure_fails_open(self, service, fake_db):
        event = SimpleNamespace(
            id=1, event_type="room.post.created",
            target_agent_id=42, room_id=1,
            payload={"author_agent_id": 99, "thread_id": 1, "content_preview": "hi"},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
        )
        agent = SimpleNamespace(
            id=42, name="Test", ecosystem_id=7, provider="openrouter",
        )
        room = SimpleNamespace(id=1, terminated_at=None)
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            agent, room,
        ]

        with patch(
            "modules.services.agent_rooms_service.get_projected_state_for_agent",
            return_value={
                "success": True, "room": {"slug": "test"},
                "your_membership": {}, "recent_posts": [], "active_artifact": None,
            },
        ), patch.object(
            service, "_invoke_llm", side_effect=RuntimeError("openrouter circuit open"),
        ):
            r = service.engage_for_event(event)

        assert r["engaged"] is False
        assert "llm_unavailable" in (r.get("error") or "")
        assert "openrouter" in (r.get("error") or "").lower()

    def test_unparseable_response_treated_as_silent(self, service, fake_db):
        event = SimpleNamespace(
            id=1, event_type="room.post.created",
            target_agent_id=42, room_id=1,
            payload={"author_agent_id": 99, "thread_id": 1, "content_preview": "hi"},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
        )
        agent = SimpleNamespace(
            id=42, name="Test", ecosystem_id=7, provider="openrouter",
        )
        room = SimpleNamespace(id=1, terminated_at=None)
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            agent, room,
        ]

        with patch(
            "modules.services.agent_rooms_service.get_projected_state_for_agent",
            return_value={
                "success": True, "room": {"slug": "test"},
                "your_membership": {}, "recent_posts": [], "active_artifact": None,
            },
        ), patch.object(
            service, "_invoke_llm",
            return_value="I think I will stay silent here.",
        ):
            r = service.engage_for_event(event)

        # No parseable JSON → treated as silent yield
        assert r["engaged"] is False
        assert r["action"] == "silent"


# ---------------------------------------------------------------------------
# Action dispatch — each action goes to the right service call with
# the agent's identity as the actor.
# ---------------------------------------------------------------------------


class TestActionDispatch:
    """Verify that each parsed action triggers the right service call,
    and that the calling agent's id is the actor (caller-is-actor
    contract — the engagement service cannot spoof another agent)."""

    def _setup_event_path(self, service, fake_db, action_json: Dict[str, Any]):
        """Common test setup — get the engagement service to the
        dispatch step with a known agent + room."""
        event = SimpleNamespace(
            id=1, event_type="room.post.created",
            target_agent_id=42, room_id=1,
            payload={"author_agent_id": 99, "thread_id": 1, "content_preview": "hi"},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
        )
        agent = SimpleNamespace(
            id=42, name="Test", ecosystem_id=7, provider="openrouter",
        )
        room = SimpleNamespace(id=1, terminated_at=None)
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            agent, room,
        ]
        import json as _json

        return event, patch(
            "modules.services.agent_rooms_service.get_projected_state_for_agent",
            return_value={
                "success": True, "room": {"slug": "test"},
                "your_membership": {}, "recent_posts": [], "active_artifact": None,
            },
        ), patch.object(
            service, "_invoke_llm",
            return_value=_json.dumps(action_json),
        )

    def test_post_action_calls_post_to_thread_with_agent_as_author(
        self, service, fake_db,
    ):
        event, projected, llm = self._setup_event_path(
            service, fake_db,
            {"action": "post", "thread_id": 1, "content": "my new contribution"},
        )
        with projected, llm, patch(
            "modules.services.agent_rooms_service.post_to_thread"
        ) as svc_call:
            svc_call.return_value = {"success": True, "post_id": 999}
            r = service.engage_for_event(event)

        svc_call.assert_called_once()
        # Caller-is-actor: agent.id must be used as author_agent_id
        kwargs = svc_call.call_args.kwargs
        assert kwargs["author_agent_id"] == 42
        assert kwargs["content"] == "my new contribution"
        assert kwargs["thread_id"] == 1
        assert r["engaged"] is True
        assert r["action"] == "post"

    def test_score_action_calls_score_post_with_agent_as_voter(
        self, service, fake_db,
    ):
        event, projected, llm = self._setup_event_path(
            service, fake_db,
            {"action": "score", "post_id": 1, "vote": 1, "reason": "agree"},
        )
        with projected, llm, patch(
            "modules.services.agent_rooms_service.score_post"
        ) as svc_call:
            svc_call.return_value = {"success": True, "post_id": 1, "score_after": 1}
            r = service.engage_for_event(event)

        svc_call.assert_called_once()
        kwargs = svc_call.call_args.kwargs
        assert kwargs["agent_id"] == 42  # the voter is the calling agent
        assert kwargs["post_id"] == 1
        assert kwargs["vote"] == 1
        assert r["engaged"] is True

    def test_propose_action_calls_propose_artifact_as_proposer(
        self, service, fake_db,
    ):
        event, projected, llm = self._setup_event_path(
            service, fake_db,
            {
                "action": "propose_artifact",
                "content_format": "verdict",
                "content": {"verdict": "draft"},
            },
        )
        with projected, llm, patch(
            "modules.services.agent_rooms_service.propose_artifact"
        ) as svc_call:
            svc_call.return_value = {"success": True, "artifact_id": 1}
            r = service.engage_for_event(event)

        svc_call.assert_called_once()
        kwargs = svc_call.call_args.kwargs
        assert kwargs["proposer_agent_id"] == 42
        assert r["engaged"] is True

    def test_invalid_action_returns_structured_error(self, service, fake_db):
        """Garbage actions must not raise — they return a structured
        failure result so the processor can mark the event failed
        without retrying."""
        event, projected, llm = self._setup_event_path(
            service, fake_db,
            {"action": "fly_to_the_moon"},
        )
        with projected, llm:
            r = service.engage_for_event(event)

        assert r["engaged"] is False
        # action got parsed but dispatch refused it
        assert r["dispatch_result"]["success"] is False
        assert "unknown action" in r["dispatch_result"]["error"]

    def test_post_missing_thread_id_falls_back_to_event_thread(
        self, service, fake_db,
    ):
        """If the model doesn't specify thread_id but the event was a
        new-post fanout, use the event's thread as the natural reply
        target. Keeps the LLM's prompt lighter — it doesn't have to
        echo back the trigger info."""
        event, projected, llm = self._setup_event_path(
            service, fake_db,
            {"action": "post", "content": "good point"},  # no thread_id
        )
        with projected, llm, patch(
            "modules.services.agent_rooms_service.post_to_thread"
        ) as svc_call:
            svc_call.return_value = {"success": True, "post_id": 999}
            service.engage_for_event(event)

        kwargs = svc_call.call_args.kwargs
        # Fallback used: event.room_thread_id = 1
        assert kwargs["thread_id"] == 1


# ---------------------------------------------------------------------------
# Prompt construction — verify the agent's identity (persona /
# instructions / public_description) reaches the LLM prompt. Without
# this the LLM responds as a generic "decide what to do" responder
# and every agent sounds the same — the persona-convergence failure
# mode the live audit surfaced.
# ---------------------------------------------------------------------------


class TestEngagementPromptHasAgentIdentity:
    """The load-bearing fix for 'every agent sounds the same' — the
    engagement prompt MUST include each agent's persona and
    instructions verbatim so each one sounds like itself in rooms."""

    def test_identity_block_includes_persona_and_instructions(self, service):
        agent = SimpleNamespace(
            id=42, name="Gödel's Phenomena Analyst",
            persona="You see formal-systems structure in cultural patterns.",
            instructions=(
                "Your voice is precise but irreverent. You quote Hofstadter "
                "when it actually helps. You do NOT pad with hedges."
            ),
            public_description="A logic-tinted cultural commentator.",
        )
        membership = {"role": "Specialist — formal systems"}
        block = service._build_identity_block(agent=agent, membership=membership)

        assert agent.name in block
        assert "Specialist — formal systems" in block
        assert "formal-systems structure" in block            # persona text
        assert "Hofstadter" in block                          # instructions text
        assert "logic-tinted cultural commentator" in block   # public_description

    def test_identity_block_handles_missing_fields(self, service):
        agent = SimpleNamespace(
            id=7, name="Minimal",
            persona=None, instructions=None, public_description=None,
        )
        block = service._build_identity_block(agent=agent, membership={})
        assert "Minimal" in block
        # Should not crash and should not include blank sections.
        assert "Persona:" not in block
        assert "Instructions" not in block
        assert "Public description" not in block

    def test_identity_block_skips_duplicate_public_description(self, service):
        """When public_description equals persona, don't repeat it —
        keeps the prompt clean and avoids the LLM treating the
        duplication as emphasis."""
        same_text = "A specialist in cultural analysis."
        agent = SimpleNamespace(
            id=7, name="Test",
            persona=same_text, instructions=None,
            public_description=same_text,
        )
        block = service._build_identity_block(agent=agent, membership={})
        assert block.count(same_text) == 1

    def test_engagement_prompt_starts_with_identity_then_room_context(self, service):
        """Identity block must come BEFORE room context — the LLM
        should bind to its own identity first, then read the room.
        Reversing the order makes the LLM treat the room as primary
        and the persona as decoration."""
        agent = SimpleNamespace(
            id=42, name="Test Agent",
            persona="A distinctive voice.",
            instructions=None,
            public_description=None,
        )
        event = SimpleNamespace(
            id=1, event_type="room.post.created",
            target_agent_id=42, room_id=1,
            payload={"author_agent_id": 99, "thread_id": 1, "content_preview": "hi"},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
        )
        projected = {
            "room": {"id": 1, "slug": "t", "display_name": "T",
                     "subject": "subj", "target_artifact_description": "ta",
                     "open_questions": []},
            "your_membership": {"role": "Test role"},
            "recent_posts": [],
            "active_artifact": None,
        }
        with patch.object(service, "_build_own_recent_block", return_value=""):
            prompt = service._build_engagement_prompt(
                agent=agent, event=event, projected_state=projected,
            )

        identity_idx = prompt.find("Test Agent")
        subject_idx = prompt.find("subj")
        assert identity_idx >= 0 and subject_idx >= 0
        assert identity_idx < subject_idx, (
            "Identity must come before room context — see docstring on "
            "_build_engagement_prompt for rationale."
        )


# ---------------------------------------------------------------------------
# process_pending_events — the entry point the Celery task uses to
# drive ecosystem-scoped batches. Verify that the result summary
# matches the chat-shape service's contract so the task can route
# between chat-shape and forum-shape transparently.
# ---------------------------------------------------------------------------


class TestProcessPendingEvents:
    def test_empty_queue_returns_zero_summary(self, service, fake_db):
        """No pending V2 events → empty summary, no engagement calls."""
        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = []

        r = service.process_pending_events(max_events=10)
        assert r == {"events_processed": 0, "responses_generated": 0, "errors": []}

    def test_each_pending_event_drives_one_engagement(self, service, fake_db):
        """For each pending row the service picks up, it should:
          - mark processing → completed/failed
          - call engage_for_event once
          - record the result in processing_result
        """
        event_a = SimpleNamespace(
            id=1, event_type="room.post.created", status="pending",
            target_agent_id=42, room_id=1, payload={},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
            processed_at=None, processing_result=None,
        )
        event_b = SimpleNamespace(
            id=2, event_type="room.thread.opened", status="pending",
            target_agent_id=43, room_id=1, payload={},
            room_post_id=None, room_thread_id=2, room_artifact_id=None,
            processed_at=None, processing_result=None,
        )

        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [event_a, event_b]

        engage_calls = []

        def fake_engage(event):
            engage_calls.append(event.id)
            return {
                "event_id": event.id, "engaged": True,
                "action": "post", "error": None,
            }

        with patch.object(service, "engage_for_event", side_effect=fake_engage):
            r = service.process_pending_events(max_events=10)

        assert engage_calls == [1, 2]
        assert r["events_processed"] == 2
        assert r["responses_generated"] == 2
        # Both events should now be marked completed
        assert event_a.status == "completed"
        assert event_b.status == "completed"
        assert event_a.processed_at is not None
        assert event_b.processed_at is not None

    def test_engagement_exception_marks_event_failed(self, service, fake_db):
        """An uncaught exception inside engage_for_event is contained
        — the event is marked failed and the loop continues with the
        next event. Same fail-open shape as the LLM call inside
        engage_for_event."""
        event = SimpleNamespace(
            id=1, event_type="room.post.created", status="pending",
            target_agent_id=42, room_id=1, payload={},
            room_post_id=1, room_thread_id=1, room_artifact_id=None,
            processed_at=None, processing_result=None,
        )

        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [event]

        with patch.object(
            service, "engage_for_event",
            side_effect=RuntimeError("kaboom"),
        ):
            r = service.process_pending_events(max_events=10)

        assert r["events_processed"] == 1
        assert r["responses_generated"] == 0
        assert event.status == "failed"
        assert "kaboom" in (event.processing_result.get("error") or "")
        assert "kaboom" in (r["errors"][0] or "")
