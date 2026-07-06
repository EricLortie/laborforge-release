"""Outcome handler for finalized forum-room artifacts (Agent Rooms).

When ``finalize_artifact`` succeeds it writes a single
``room.artifact.finalized`` event to ``social_room_events`` (no
per-agent fanout — finalisation is the room's PURPOSE, not something
other agents react to via wake-up). This service consumes that event
on the next ``process_social_events`` Celery tick and writes the
artifact through to a downstream surface that survives beyond the
room itself.

The launch surface is **one route**: an ecosystem-wide institutional
memory recording that "room X produced artifact Y". The memory is
namespaced on the ROOM (not the finalizer) so any agent that later
asks "what has room X produced?" can find it via the normal memory
recall path, regardless of whether they were a participant.

Real downstream channels — content-pipeline integration, user-
facing notifications, tenant artifact registries — wait for actual
consumers. When one of those lands it plugs in next to the
institutional memory write in ``_handle_finalized_event``; no
extension-point indirection is shipped until there's something
concrete to dispatch.

Fail-open contract: an outcome handler that can't reach its
downstream MUST NOT block the event queue. Failures are logged,
the event is marked failed with the error captured, and processing
moves on. The institutional memory write is best-effort; the room's
record of the finalization (RoomArtifact.status='finalized',
finalized_at, etc.) is already committed by the time the event
fires.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import (
    RoomArtifact,
    SocialRoom,
    SocialRoomEvent,
)

logger = logging.getLogger(__name__)


# The single event type this service consumes. Distinct from the
# engagement service's set so the two can run side-by-side off the
# same SocialRoomEvent table without racing each other.
OUTCOME_EVENT_TYPES = frozenset({"room.artifact.finalized"})


class ForumRoomOutcomeService:
    """Service that routes finalized forum-room artifacts downstream."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # ---------------------------------------------------------------
    # Entry point
    # ---------------------------------------------------------------

    def process_pending_events(self, max_events: int = 50) -> Dict[str, Any]:
        """Process pending ``room.artifact.finalized`` events for this ecosystem.

        Mirrors the ``process_pending_events`` shape that the chat-shape
        service and the engagement service both expose so the
        Celery task can call all three uniformly.

        Returns ``{events_processed, responses_generated, errors}``.
        ``responses_generated`` counts downstream routes that actually
        ran (memory writes, future content-pipeline enqueues, etc.).
        """
        result: Dict[str, Any] = {
            "events_processed": 0,
            "responses_generated": 0,
            "errors": [],
        }

        pending = (
            self.db.query(SocialRoomEvent)
            .join(SocialRoom, SocialRoomEvent.room_id == SocialRoom.id)
            .filter(
                SocialRoomEvent.status == "pending",
                SocialRoomEvent.event_type.in_(tuple(OUTCOME_EVENT_TYPES)),
                SocialRoom.owner_ecosystem_id == self.ecosystem_id,
            )
            .order_by(SocialRoomEvent.created_at.asc())
            .limit(max_events)
            .all()
        )

        for event in pending:
            event.status = "processing"
            try:
                self.db.commit()
            except Exception:  # noqa: BLE001
                self.db.rollback()

            try:
                outcome_result = self._handle_finalized_event(event)
            except Exception as exc:  # noqa: BLE001 — fail-open contract
                logger.exception(
                    "[OUTCOME_HANDLER] uncaught exception on event %s: %s",
                    event.id, exc,
                )
                outcome_result = {
                    "routes_triggered": 0,
                    "error": f"uncaught: {type(exc).__name__}: {exc}",
                }

            event.processed_at = datetime.now(timezone.utc)
            event.processing_result = outcome_result
            event.status = "completed" if not outcome_result.get("error") else "failed"
            try:
                self.db.commit()
            except Exception:
                self.db.rollback()

            result["events_processed"] += 1
            result["responses_generated"] += int(outcome_result.get("routes_triggered", 0))
            if outcome_result.get("error"):
                result["errors"].append(outcome_result["error"])

        return result

    # ---------------------------------------------------------------
    # Per-event routing
    # ---------------------------------------------------------------

    def _handle_finalized_event(self, event: SocialRoomEvent) -> Dict[str, Any]:
        """Route a single ``room.artifact.finalized`` event downstream.

        Returns a structured result that goes into
        ``event.processing_result``:

            {
                "artifact_id": int | None,
                "routes_triggered": int,
                "institutional_memory_written": bool,
                "content_format": str | None,
                "error": str | None,
            }
        """
        result: Dict[str, Any] = {
            "artifact_id": event.room_artifact_id,
            "routes_triggered": 0,
            "institutional_memory_written": False,
            "content_format": None,
            "error": None,
        }

        if event.room_artifact_id is None:
            result["error"] = "finalized event has no room_artifact_id"
            return result

        artifact = (
            self.db.query(RoomArtifact)
            .filter(RoomArtifact.id == event.room_artifact_id)
            .first()
        )
        if not artifact:
            result["error"] = f"artifact {event.room_artifact_id} not found"
            return result
        result["content_format"] = artifact.content_format

        room = (
            self.db.query(SocialRoom)
            .filter(SocialRoom.id == event.room_id)
            .first()
        )
        if not room:
            result["error"] = f"room {event.room_id} not found"
            return result

        # The ecosystem-wide record that "this room produced X" so any
        # agent that queries memory later can find the artifact even
        # if it wasn't a participant in the room. Only downstream route
        # at launch; when a real downstream consumer (content pipeline,
        # user notification, artifact registry) ships, it plugs in
        # here next to the memory write — no need for an indirection
        # layer until there's something to dispatch.
        wrote_memory = self._write_institutional_memory(
            room=room, artifact=artifact, event_payload=event.payload or {},
        )
        if wrote_memory:
            result["institutional_memory_written"] = True
            result["routes_triggered"] += 1

        return result

    # ---------------------------------------------------------------
    # Route 1 — institutional memory
    # ---------------------------------------------------------------

    def _write_institutional_memory(
        self,
        *,
        room: SocialRoom,
        artifact: RoomArtifact,
        event_payload: Dict[str, Any],
    ) -> bool:
        """Write an ecosystem-wide memory recording this finalization.

        Uses the ``room_artifact`` category (already defined in
        modules/memory_categories.py with no TTL, no verification) and
        flags ``is_institutional=True`` so the memory is shared across
        every agent in the ecosystem — not just the finalizer.

        Best-effort: returns False on any failure rather than raising,
        and the rest of the outcome handler continues.
        """
        try:
            import uuid as _uuid

            from modules.providers.memory import get_memory_provider

            store = get_memory_provider(self.db, self.ecosystem_id)

            # The memory store's namespace tuple is
            # (ecosystem_id, entity_type, entity_id, category). For an
            # institutional artifact memory the entity is the room
            # itself (so a "what did room X produce?" recall keys off
            # the room).
            namespace = (
                self.ecosystem_id,
                "social_room",
                room.id,
                "room_artifact",
            )
            memory_id = str(_uuid.uuid4())

            content_summary = self._summarize_artifact_content(artifact)
            finalizer_id = event_payload.get("finalizer_agent_id")
            terminated = bool(event_payload.get("terminated_room", False))

            value = {
                "text": (
                    f"Forum room '{room.slug}' finalised artifact #{artifact.id} "
                    f"(format={artifact.content_format})"
                    + (" — and the room was terminated" if terminated else "")
                    + (f". Finalised by agent {finalizer_id}." if finalizer_id else ".")
                    + f"\nSubject of the room: {room.subject or '(unset)'}"
                    + f"\nTarget artifact description: {room.target_artifact_description or '(unset)'}"
                    + f"\nContent summary: {content_summary}"
                ),
                "importance": 0.7,  # higher than per-agent room_artifact memories — this is the room's product
                "saved_at": datetime.now(timezone.utc).isoformat(),
            }

            store.put(
                namespace,
                memory_id,
                value,
                defer_embedding=False,  # full path — this is searched later by downstream consumers
                about_entity_type="social_room",
                about_entity_id=room.id,
                is_institutional=True,
            )
            return True
        except Exception as exc:  # noqa: BLE001 — best-effort
            logger.warning(
                "[OUTCOME_MEMORY] institutional memory write skipped for "
                "room=%d artifact=%d: %s",
                room.id, artifact.id, exc,
            )
            return False

    def _summarize_artifact_content(self, artifact: RoomArtifact) -> str:
        """One-line readable summary of the artifact's content for the
        institutional memory text."""
        if not artifact.content:
            return "(empty content)"
        if isinstance(artifact.content, dict):
            # Pull out a 'verdict' / 'summary' / 'text' field if present;
            # fall back to the first key's value.
            for k in ("verdict", "summary", "text", "title", "abstract"):
                v = artifact.content.get(k)
                if isinstance(v, str) and v:
                    return v[:500]
            # Otherwise stringify the dict with bounded length
            try:
                import json as _json
                blob = _json.dumps(artifact.content, default=str)
                return (blob[:500] + "...") if len(blob) > 500 else blob
            except Exception:
                return str(artifact.content)[:500]
        return str(artifact.content)[:500]

