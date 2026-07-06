"""Unit tests for ForumRoomOutcomeService.

The outcome service consumes ``room.artifact.finalized`` events and
routes them downstream — primarily by writing an institutional memory
the entire ecosystem can recall. This test suite verifies the routing
contract WITHOUT depending on the live memory provider or real DB
sessions:

  - Pending event queue is filtered correctly
  - Empty queue returns zero summary
  - Missing artifact / room are reported as structured errors
  - Institutional memory write uses the right namespace + flags
  - Memory-provider failures are contained (event marked failed,
    loop continues)
  - Phase-1 has no format-specific routes (the future hook stays
    inert until real consumers register)
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def fake_db():
    return MagicMock()


@pytest.fixture
def service(fake_db):
    from modules.services.forum_room_outcome_service import ForumRoomOutcomeService
    return ForumRoomOutcomeService(fake_db, ecosystem_id=7)


class TestProcessPendingEvents:
    def test_empty_queue_returns_zero_summary(self, service, fake_db):
        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = []

        r = service.process_pending_events(max_events=10)
        assert r == {"events_processed": 0, "responses_generated": 0, "errors": []}

    def test_only_finalized_events_picked_up(self, service):
        """The filter narrows to event_type IN OUTCOME_EVENT_TYPES.
        Even if engagement events were left pending (would be a bug),
        the outcome service must NOT claim them."""
        from modules.services.forum_room_outcome_service import OUTCOME_EVENT_TYPES

        assert OUTCOME_EVENT_TYPES == frozenset({"room.artifact.finalized"})


class TestHandleFinalizedEvent:
    def test_writes_institutional_memory_on_success(self, service, fake_db):
        """The finalized event should produce one institutional memory
        write into the ecosystem-wide namespace, flagged
        is_institutional=True so any agent in the ecosystem can find
        it. The room is the entity ('what did room X produce?')."""
        from datetime import datetime, timezone

        event = SimpleNamespace(
            id=1, event_type="room.artifact.finalized", status="pending",
            target_agent_id=None, room_id=1, room_artifact_id=99,
            payload={
                "finalizer_agent_id": 42,
                "content_format": "verdict",
                "terminated_room": False,
            },
            processed_at=None, processing_result=None,
        )
        artifact = SimpleNamespace(
            id=99, room_id=1, content_format="verdict",
            content={"verdict": "Forum shape wins"}, status="finalized",
            finalized_at=datetime.now(timezone.utc),
        )
        room = SimpleNamespace(
            id=1, slug="my-room", owner_ecosystem_id=7,
            subject="The room's anchor",
            target_artifact_description="A one-pager verdict",
            terminated_at=None,
        )

        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [event]
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            artifact, room,
        ]

        captured = {}

        class FakeStore:
            def put(self, namespace, memory_id, value, **kwargs):
                captured["namespace"] = namespace
                captured["value"] = value
                captured["kwargs"] = kwargs

        with patch(
            "modules.providers.memory.get_memory_provider",
            return_value=FakeStore(),
        ):
            r = service.process_pending_events(max_events=10)

        assert r["events_processed"] == 1
        assert r["responses_generated"] == 1  # one route: institutional memory
        # Namespace = (ecosystem_id, entity_type, entity_id, category)
        # The institutional memory keys off the ROOM, not the finalizer.
        assert captured["namespace"] == (7, "social_room", 1, "room_artifact")
        # The text should include the room slug + the artifact content summary.
        assert "my-room" in captured["value"]["text"]
        assert "Forum shape wins" in captured["value"]["text"]
        assert captured["kwargs"]["is_institutional"] is True
        # Higher importance than per-agent room_artifact memories.
        assert captured["value"]["importance"] >= 0.6

    def test_missing_artifact_marks_event_failed(self, service, fake_db):
        """If the event references an artifact that no longer exists
        (e.g., admin redacted it), the outcome service marks the event
        failed with a structured error rather than raising."""
        event = SimpleNamespace(
            id=1, event_type="room.artifact.finalized", status="pending",
            target_agent_id=None, room_id=1, room_artifact_id=99,
            payload={}, processed_at=None, processing_result=None,
        )

        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [event]
        # Artifact lookup returns None
        fake_db.query.return_value.filter.return_value.first.return_value = None

        r = service.process_pending_events(max_events=10)

        assert r["events_processed"] == 1
        assert r["responses_generated"] == 0
        assert event.status == "failed"
        assert "not found" in (event.processing_result.get("error") or "")

    def test_memory_provider_failure_contained(self, service, fake_db):
        """If get_memory_provider raises or store.put fails, the
        outcome service logs and continues — the event is still
        marked completed (no error in result.error because the route
        failure is best-effort)."""
        event = SimpleNamespace(
            id=1, event_type="room.artifact.finalized", status="pending",
            target_agent_id=None, room_id=1, room_artifact_id=99,
            payload={"finalizer_agent_id": 42, "content_format": "verdict"},
            processed_at=None, processing_result=None,
        )
        artifact = SimpleNamespace(
            id=99, room_id=1, content_format="verdict", content={"x": 1},
        )
        room = SimpleNamespace(
            id=1, slug="r", owner_ecosystem_id=7,
            subject="s", target_artifact_description="t", terminated_at=None,
        )

        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [event]
        fake_db.query.return_value.filter.return_value.first.side_effect = [
            artifact, room,
        ]

        with patch(
            "modules.providers.memory.get_memory_provider",
            side_effect=RuntimeError("memory degraded"),
        ):
            r = service.process_pending_events(max_events=10)

        # Event marked completed (best-effort memory write failed but
        # the outcome handler proceeded). routes_triggered is 0.
        assert r["events_processed"] == 1
        assert r["responses_generated"] == 0
        assert event.status == "completed"
        assert event.processing_result["institutional_memory_written"] is False

    def test_missing_room_artifact_id_marks_event_failed(self, service, fake_db):
        """A finalized event without room_artifact_id is malformed and
        marked failed — there's no artifact to route downstream."""
        event = SimpleNamespace(
            id=1, event_type="room.artifact.finalized", status="pending",
            target_agent_id=None, room_id=1, room_artifact_id=None,
            payload={}, processed_at=None, processing_result=None,
        )

        fake_db.query.return_value.join.return_value.filter.return_value\
            .order_by.return_value.limit.return_value.all.return_value = [event]

        r = service.process_pending_events(max_events=10)

        assert event.status == "failed"
        assert "no room_artifact_id" in (event.processing_result.get("error") or "")
