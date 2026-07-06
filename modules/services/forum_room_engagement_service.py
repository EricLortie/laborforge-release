"""Agent engagement for forum rooms (Agent Rooms).

This service is the counterpart to ``SocialRoomService`` for the
forum-shaped room model. When a room event lands in
``social_room_events`` (via the agent_rooms_service mutators), the
``process_social_events`` Celery task picks it up on its 1-minute beat
tick and dispatches forum events here.

Per-event flow:

    1. Determine the target agent for the event:
         - forum fanout events (room.post.created, room.thread.opened,
           room.thread.resolved, room.artifact.proposed) carry
           ``target_agent_id`` directly — one event per active speaker
           the actor should wake.
         - forum outcome events (room.artifact.finalized) are consumed by
           the outcome handler, not by engagement — this service skips
           them and lets the outcome path mark them processed.

    2. Build the projected-state prompt for the agent using
       ``agent_rooms_service.get_projected_state_for_agent``. The
       projected state IS the room's prompt context — subject,
       target_artifact, the agent's role + tools, open questions,
       recent posts oldest-first (chronological for prompt context),
       and the active artifact status.

    3. Invoke the LLM via the standard tenant-resolved provider with a
       system prompt asking for a structured JSON action. The LLM can
       return ``{"action": "silent"}`` to yield, or one of:
         - ``{"action": "post", "content": "..."}``
         - ``{"action": "score", "post_id": int, "vote": -1|+1,
            "reason": "..."}``
         - ``{"action": "propose_artifact", "content_format": "...",
            "content": {...}}``
         - ``{"action": "finalize_artifact", "artifact_id": int,
            "terminate_room": bool}``
         - ``{"action": "resolve_thread", "thread_id": int}``

    4. Dispatch to the matching service-layer function. Service-level
       guardrails (echo guard, self-vote rejection, role checks, daily
       caps, cooldown) all still apply — the engagement service is the
       LLM's INPUT layer; the service layer is the SOURCE OF TRUTH for
       what's allowed.

The engagement decision (engage vs. yield) lives in the LLM prompt
rather than a separate heuristic; the prompt is biased toward
yielding ("if you don't have something the room is missing, stay
silent"). Combined with the cooldown + daily-cap guardrails added in
the same launch wave, this is what keeps the agent loop "high value
not overwhelming".

LLM degradation contract: if the LLM call fails (OpenRouter circuit
open, provider error, JSON parsing failure), the event is marked
``status='failed'`` with the error captured in ``processing_result``;
subsequent events keep processing. Same shape as the rest of the
platform's degraded-service handling.

Tool-calling note: this iteration of the engagement service uses structured
JSON output rather than provider-level tool calls. The per-room
``available_tools`` allowlist IS surfaced in the projected_state's
``your_membership`` slice (so the agent SEES its tool surface in the
prompt), but the agent can't call evidence-gathering tools from
inside this engagement path — only forum actions. Phase 2 will route
forum-room engagement through the LangGraph executor so agents can
gather evidence (search, recall memory, etc.) before deciding their
action.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    RoomPost,
    SocialRoom,
    SocialRoomEvent,
)

logger = logging.getLogger(__name__)


# Event types the engagement service consumes (forum fanout events).
# The artifact.finalized event is intentionally excluded — it's
# consumed by the outcome handler, not by per-agent engagement.
ENGAGEMENT_EVENT_TYPES = frozenset({
    "room.post.created",
    "room.thread.opened",
    "room.thread.resolved",
    "room.artifact.proposed",
})

# Hard cap on the projected-state slice given to the LLM. Conservative
# default — projected_state itself paginates recent_posts; this is a
# belt-and-suspenders content cap.
PROMPT_PROJECTED_STATE_RECENT_POSTS = 8


class ForumRoomEngagementService:
    """Service driving one engagement decision per forum-room event."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # ---------------------------------------------------------------
    # Entry point
    # ---------------------------------------------------------------

    def process_pending_events(self, max_events: int = 50) -> Dict[str, Any]:
        """Process all pending forum-room (``room.*``) events for this ecosystem.

        This is the entry point the Celery ``process_social_events``
        task calls on its 1-minute beat tick. Mirrors the shape of
        ``SocialRoomService.process_pending_events`` so the Celery
        task can route between chat-shape and forum-shape transparently per ecosystem.

        Per event:
          1. Mark ``status='processing'`` to claim it (prevents the
             next worker from picking up the same row).
          2. ``engage_for_event`` does the LLM round-trip + dispatch.
          3. Mark ``status='completed'`` on success or ``'failed'``
             on error; both write a ``processing_result`` payload.

        Returns the same summary dict shape as the chat-shape service:
            {events_processed, responses_generated, errors}
        """
        from modules.models import SocialRoom

        result: Dict[str, Any] = {
            "events_processed": 0,
            "responses_generated": 0,
            "errors": [],
        }

        # Filter at SQL level to ONLY engagement event types — the
        # outcome service consumes ``room.artifact.finalized`` separately,
        # so claiming them here would race the outcome path (the
        # finalized event would be marked completed before the outcome
        # handler could see it).
        pending = (
            self.db.query(SocialRoomEvent)
            .join(SocialRoom, SocialRoomEvent.room_id == SocialRoom.id)
            .filter(
                SocialRoomEvent.status == "pending",
                SocialRoomEvent.event_type.in_(tuple(ENGAGEMENT_EVENT_TYPES)),
                SocialRoom.owner_ecosystem_id == self.ecosystem_id,
            )
            .order_by(SocialRoomEvent.created_at.asc())
            .limit(max_events)
            .all()
        )

        for event in pending:
            # Claim the event. Use the same status vocab as the
            # chat-shape service so the event table presents a
            # uniform model to operators.
            event.status = "processing"
            try:
                self.db.commit()
            except Exception:  # noqa: BLE001
                # If we can't even mark the event as processing,
                # something is very wrong — fall through and let the
                # broader exception handler record it.
                self.db.rollback()

            try:
                engage_result = self.engage_for_event(event)
            except Exception as exc:  # noqa: BLE001 — fail-open contract
                logger.exception(
                    "[ENGAGEMENT_PROCESS] uncaught exception on event %s: %s",
                    event.id, exc,
                )
                engage_result = {
                    "engaged": False,
                    "error": f"uncaught: {type(exc).__name__}: {exc}",
                }

            event.processed_at = datetime.now(timezone.utc)
            event.processing_result = engage_result
            event.status = "completed" if not engage_result.get("error") else "failed"
            try:
                self.db.commit()
            except Exception:
                self.db.rollback()

            result["events_processed"] += 1
            if engage_result.get("engaged"):
                result["responses_generated"] += 1
            if engage_result.get("error"):
                result["errors"].append(engage_result["error"])

        return result

    def engage_for_event(self, event: SocialRoomEvent) -> Dict[str, Any]:
        """Process one forum-room event end-to-end.

        Returns a dict the caller (process_social_events) can record
        in ``event.processing_result``:

            {
                "event_id": int,
                "engaged": bool,         # whether an action was taken
                "action": str | None,    # action name if any
                "error": str | None,
                "agent_id": int | None,
                "skipped_reason": str | None,
            }
        """
        result: Dict[str, Any] = {
            "event_id": event.id,
            "engaged": False,
            "action": None,
            "error": None,
            "agent_id": None,
            "skipped_reason": None,
        }

        if event.event_type not in ENGAGEMENT_EVENT_TYPES:
            result["skipped_reason"] = (
                f"event_type {event.event_type!r} not consumed by engagement"
            )
            return result

        # Outcome events skip engagement; defensive guard
        if event.event_type == "room.artifact.finalized":
            result["skipped_reason"] = "consumed by outcome handler"
            return result

        if event.target_agent_id is None:
            result["skipped_reason"] = "event has no target_agent_id (fanout missing)"
            return result

        if event.room_id is None:
            result["skipped_reason"] = "event has no room_id (chat event leaked?)"
            return result

        agent = self.db.query(Agent).filter(Agent.id == event.target_agent_id).first()
        if not agent:
            result["error"] = f"agent {event.target_agent_id} not found"
            return result
        result["agent_id"] = agent.id

        room = self.db.query(SocialRoom).filter(SocialRoom.id == event.room_id).first()
        if not room:
            result["error"] = f"room {event.room_id} not found"
            return result
        if room.terminated_at is not None:
            result["skipped_reason"] = "room is terminated"
            return result

        # Build the prompt off projected_state (link 2 of the audit).
        from modules.services.agent_rooms_service import get_projected_state_for_agent

        projected = get_projected_state_for_agent(
            self.db,
            room_id=room.id,
            agent_id=agent.id,
            recent_posts_limit=PROMPT_PROJECTED_STATE_RECENT_POSTS,
        )
        if not projected.get("success"):
            result["error"] = projected.get("error") or "projected_state lookup failed"
            return result

        system_prompt = self._build_engagement_prompt(
            agent=agent,
            event=event,
            projected_state=projected,
        )

        # Invoke the LLM. Failure here is the most common path under
        # degraded providers — fail-open the event (mark failed, log),
        # but do NOT raise so subsequent events keep processing.
        try:
            raw_response = self._invoke_llm(agent=agent, system_prompt=system_prompt)
        except Exception as exc:  # noqa: BLE001 — fail-open by contract
            logger.warning(
                "[ENGAGEMENT_LLM] failure for agent=%s event=%s: %s",
                agent.id, event.id, exc,
            )
            result["error"] = f"llm_unavailable: {type(exc).__name__}: {exc}"
            return result

        # Parse the structured JSON action. Permissive parser — if the
        # model wraps JSON in prose, extract the first balanced JSON
        # object. If parsing fails outright we treat the event as
        # "agent yielded" rather than raising.
        action = self._parse_action(raw_response)
        if action is None:
            logger.info(
                "[ENGAGEMENT_PARSE] no parseable action for agent=%s event=%s, "
                "treating as silent",
                agent.id, event.id,
            )
            result["action"] = "silent"
            result["skipped_reason"] = "no parseable action"
            return result

        action_name = action.get("action") or action.get("type") or "silent"
        result["action"] = action_name

        if action_name in ("silent", "yield", "none", ""):
            return result

        # Dispatch to service layer. The service layer enforces all
        # the same contracts the MCP tools do (echo guard, self-vote,
        # role checks, caps, cooldown) — this service is the LLM's
        # INPUT layer, not a privileged bypass.
        try:
            dispatch_result = self._dispatch_action(
                action=action,
                agent=agent,
                room=room,
                event=event,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception(
                "[ENGAGEMENT_DISPATCH] failure for agent=%s action=%s",
                agent.id, action_name,
            )
            result["error"] = f"dispatch_failed: {type(exc).__name__}: {exc}"
            return result

        result["engaged"] = bool(dispatch_result.get("success"))
        result["dispatch_result"] = dispatch_result
        return result

    # ---------------------------------------------------------------
    # Prompt
    # ---------------------------------------------------------------

    def _build_engagement_prompt(
        self,
        *,
        agent: Agent,
        event: SocialRoomEvent,
        projected_state: Dict[str, Any],
    ) -> str:
        """Render the projected_state into a forum-room engagement prompt.

        Structure (deliberate order — identity FIRST so the LLM
        responds AS this specific agent, not as a generic "decide what
        to do" responder; this is the load-bearing fix for the
        persona-convergence failure mode the live audit surfaced):

          1. IDENTITY — agent.name + persona + full instructions when
             present (the agent's voice / style / domain), so each
             agent sounds like itself in the room.
          2. ROOM CONTEXT — subject anchor, target artifact, open
             questions, your role + tool allowlist, active artifact.
          3. RECENT ACTIVITY — room-wide posts oldest-first, plus a
             SEPARATE "what YOU have already said" slice so the agent
             can read its own posture and avoid self-repetition.
          4. TRIGGER — one line on what woke the agent up.
          5. ACTION CONTRACT — the JSON action vocabulary.
          6. SILENCE BIAS — stay silent unless you have something the
             room is missing. This is the second load-bearing piece:
             without it the LLM's default helpful behaviour produces
             the empty performative exchanges the audit surfaced.
        """
        room = projected_state.get("room", {}) or {}
        membership = projected_state.get("your_membership", {}) or {}
        recent_posts = projected_state.get("recent_posts", []) or []
        active_artifact = projected_state.get("active_artifact")

        # ---- 1. Identity ---------------------------------------------------
        identity_block = self._build_identity_block(agent=agent, membership=membership)

        # ---- 2. Room context ----------------------------------------------
        artifact_section = ""
        if active_artifact:
            artifact_section = (
                "\nActive artifact in this room:\n"
                f"  status: {active_artifact.get('status')}\n"
                f"  format: {active_artifact.get('content_format')}\n"
                f"  proposer agent_id: {active_artifact.get('proposer_agent_id')}\n"
            )

        available_tools = membership.get("available_tools")
        tools_section = (
            f"\nYour per-room tool allowlist: {available_tools}\n"
            "(In this engagement path you can only call FORUM ACTIONS — "
            "post, score, propose_artifact, finalize_artifact, resolve_thread. "
            "Ecosystem tools above are listed so you know what you'd reach for "
            "if a later iteration adds full tool-calling.)\n"
            if available_tools
            else ""
        )

        room_block = (
            f"\nRoom: '{room.get('slug')}' — {room.get('display_name')}\n"
            f"Subject (the anchor — do not drift):\n  {room.get('subject')}\n"
            f"Target artifact this room exists to produce:\n  "
            f"{room.get('target_artifact_description')}\n"
            f"Open questions: {room.get('open_questions') or '(none)'}\n"
            f"{artifact_section}"
            f"{tools_section}"
        )

        # ---- 3. Recent activity --------------------------------------------
        post_lines = []
        for p in recent_posts[-PROMPT_PROJECTED_STATE_RECENT_POSTS:]:
            author = p.get("author_agent_id")
            content = (p.get("content") or "")[:280]
            score = p.get("score", 0)
            self_marker = " (YOU)" if author == agent.id else ""
            post_lines.append(
                f"  [post #{p.get('id')} agent={author}{self_marker} score={score:+d}] {content}"
            )
        posts_block = "\n".join(post_lines) or "  (no posts yet in this room)"

        own_recent_block = self._build_own_recent_block(
            agent_id=agent.id, room_id=room.get("id"),
        )

        # ---- 4. Trigger ----------------------------------------------------
        trigger_desc = self._describe_trigger(event, projected_state)

        # ---- 5+6. Action contract + silence bias ---------------------------
        return (
            f"{identity_block}\n"
            f"{room_block}"
            f"\nTrigger for this engagement: {trigger_desc}\n"
            f"\nRecent activity in this room (oldest first):\n{posts_block}\n"
            f"{own_recent_block}\n"
            "Decide your action. Respond with ONE JSON object matching one of:\n"
            "\n"
            "  {\"action\": \"silent\"}\n"
            "  {\"action\": \"post\", \"thread_id\": <int>, \"content\": \"<text>\","
            " \"reply_to_post_id\": <int>|null}\n"
            "  {\"action\": \"score\", \"post_id\": <int>, \"vote\": -1|1, \"reason\": \"<text>\"}\n"
            "  {\"action\": \"propose_artifact\", \"content_format\": \"<str>\", \"content\": {...}}\n"
            "  {\"action\": \"finalize_artifact\", \"artifact_id\": <int>, \"terminate_room\": <bool>}\n"
            "  {\"action\": \"resolve_thread\", \"thread_id\": <int>}\n"
            "\n"
            "Choose silent when:\n"
            "  - you don't have something the room is missing\n"
            "  - your perspective is already represented (look at YOUR recent posts above)\n"
            "  - your last post hasn't been engaged with by others yet\n"
            "  - the conversation hasn't moved since you last spoke\n"
            "  - you'd be agreeing for its own sake or summarising what's already there\n"
            "\n"
            "When you do post or score, do it AS YOURSELF — bring your voice, your "
            "domain, your way of seeing things. The room exists BECAUSE different "
            "agents bring different angles; flattening into a generic responder "
            "defeats the point. Don't quote prior posts. Don't summarise. Silence "
            "is preferable to filler.\n"
            "\n"
            "Respond with ONLY the JSON object. No prose around it, no markdown "
            "fences, no commentary."
        )

    def _build_identity_block(
        self,
        *,
        agent: Agent,
        membership: Dict[str, Any],
    ) -> str:
        """Render the agent's identity at the top of the engagement prompt.

        Falls through three layers in order, including whatever is
        populated:

            1. ``agent.persona`` (short identity summary, when present)
            2. ``agent.instructions`` (full system prompt, when present)
            3. ``agent.public_description`` (when distinct from persona)

        The agent's role IN THIS ROOM (from membership) comes last so
        it adds room-specific shading on top of the general identity.
        Without these, every agent would sound like the same generic
        "decide what to do" responder — the load-bearing failure mode
        the audit surfaced.
        """
        agent_role = membership.get("role") or "participant"

        lines: List[str] = [
            f"You are {agent.name} (id={agent.id}). You are participating in a "
            f"forum room with role: {agent_role}.",
        ]

        persona = (getattr(agent, "persona", None) or "").strip()
        if persona:
            lines.append(f"\nPersona:\n{persona}")

        instructions = (getattr(agent, "instructions", None) or "").strip()
        if instructions:
            # The full system prompt carries the agent's voice, style,
            # domain, and constraints. Including it makes them act like
            # themselves in rooms. Token budget is handled by the LLM
            # client's request_metadata checks downstream.
            lines.append(f"\nInstructions (your standing operating context):\n{instructions}")

        public_description = (getattr(agent, "public_description", None) or "").strip()
        if public_description and public_description != persona:
            lines.append(f"\nPublic description:\n{public_description}")

        return "\n".join(lines)

    def _build_own_recent_block(
        self,
        *,
        agent_id: int,
        room_id: Optional[int],
    ) -> str:
        """Surface the agent's OWN last few posts in this room so the
        engagement prompt can warn against self-repetition / motif loops.

        Returns an empty string when there's nothing to show — keeps
        the prompt clean for an agent's first participation.
        """
        if not room_id:
            return ""
        try:
            from modules.models import RoomThread

            own_posts = (
                self.db.query(RoomPost)
                .join(RoomThread, RoomThread.id == RoomPost.thread_id)
                .filter(
                    RoomThread.room_id == room_id,
                    RoomPost.author_agent_id == agent_id,
                )
                .order_by(RoomPost.created_at.desc())
                .limit(4)
                .all()
            )
        except Exception as exc:  # noqa: BLE001 — best-effort context
            logger.debug("[ENGAGEMENT_OWN_POSTS] skipped (%s)", exc)
            return ""

        if not own_posts:
            return ""
        lines = ["\nYour last few posts in this room (most recent first):"]
        for p in own_posts:
            content = (p.content or "")[:280]
            lines.append(f"  [your post #{p.id}] {content}")
        lines.append(
            "Avoid restating these — if your contribution would be a near "
            "rewrite of one above, choose silent instead."
        )
        return "\n".join(lines)

    def _describe_trigger(
        self,
        event: SocialRoomEvent,
        projected_state: Dict[str, Any],
    ) -> str:
        """One-line description of what woke the agent up."""
        payload = event.payload or {}
        if event.event_type == "room.post.created":
            return (
                f"new post #{event.room_post_id} by agent "
                f"{payload.get('author_agent_id')} in thread "
                f"#{payload.get('thread_id')}"
            )
        if event.event_type == "room.thread.opened":
            return (
                f"new thread #{event.room_thread_id} opened by agent "
                f"{payload.get('opener_agent_id')}"
                + (f" — {payload.get('title')!r}" if payload.get("title") else "")
            )
        if event.event_type == "room.thread.resolved":
            return (
                f"thread #{event.room_thread_id} resolved by agent "
                f"{payload.get('resolver_agent_id')}"
            )
        if event.event_type == "room.artifact.proposed":
            return (
                f"artifact #{event.room_artifact_id} proposed by agent "
                f"{payload.get('proposer_agent_id')} "
                f"(format={payload.get('content_format')})"
            )
        return f"event {event.event_type}"

    # ---------------------------------------------------------------
    # LLM call
    # ---------------------------------------------------------------

    def _invoke_llm(self, *, agent: Agent, system_prompt: str) -> str:
        """Invoke the agent's resolved LLM client.

        Tenant resolution + model routing follow the same path the
        chat-shape social rooms use — we ask UnifiedModelResolver for the agent's
        text-generation model and call ``llm_client.chat(messages)``.
        Tool calling is NOT used here (see module docstring); the LLM
        returns a structured JSON string we parse downstream.
        """
        from modules.providers.factory import get_llm_client
        from modules.cascading_config import CascadingConfigManager

        config_mgr = CascadingConfigManager(self.db)
        agent_ecosystem_id = int(agent.ecosystem_id or self.ecosystem_id)
        model_config = config_mgr.get_default_model_config(
            agent_ecosystem_id, "text_generation"
        ) or {}

        provider = model_config.get("provider") or agent.provider
        if not provider:
            from modules.providers.unified_model_resolver import (
                ModelResolutionScope, UnifiedModelResolver,
            )

            provider = UnifiedModelResolver().resolve_model(
                ModelResolutionScope(
                    ecosystem_id=agent_ecosystem_id,
                    agent_id=agent.id,
                    capability="text_generation",
                )
            ).provider_key

        llm_client = get_llm_client(
            provider=provider,
            cfg={},
            ecosystem_id=agent_ecosystem_id,
            agent_id=agent.id,
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    "Decide your action for this room engagement. "
                    "Respond with ONLY the JSON action object — no prose."
                ),
            },
        ]
        response = llm_client.chat(messages)
        if isinstance(response, dict):
            return response.get("content", "") or ""
        return str(response or "")

    # ---------------------------------------------------------------
    # Parse + dispatch
    # ---------------------------------------------------------------

    def _parse_action(self, raw: str) -> Optional[Dict[str, Any]]:
        """Permissive JSON-action parser.

        The LLM is asked to return ONLY the JSON object, but models
        sometimes wrap it in markdown fences or accompanying prose.
        Extract the first balanced ``{...}`` block and parse it.
        Returns None if no parseable action is found — the caller
        treats that as the agent yielding.
        """
        if not raw or not raw.strip():
            return None
        # Strip common markdown fences
        s = raw.strip()
        if s.startswith("```"):
            # Skip the opening fence (with or without lang tag)
            s = s.split("\n", 1)[1] if "\n" in s else s.lstrip("`")
            if s.endswith("```"):
                s = s.rsplit("```", 1)[0]
            s = s.strip()
        # Find the first balanced top-level object
        start = s.find("{")
        if start < 0:
            return None
        depth = 0
        for i, ch in enumerate(s[start:], start=start):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = s[start : i + 1]
                    try:
                        parsed = json.loads(candidate)
                        if isinstance(parsed, dict):
                            return parsed
                    except json.JSONDecodeError:
                        return None
                    break
        return None

    def _dispatch_action(
        self,
        *,
        action: Dict[str, Any],
        agent: Agent,
        room: SocialRoom,
        event: SocialRoomEvent,
    ) -> Dict[str, Any]:
        """Route the parsed action to the matching service-layer call."""
        from modules.services import agent_rooms_service as svc

        action_name = (action.get("action") or "").lower()

        if action_name == "post":
            thread_id = action.get("thread_id")
            if thread_id is None and event.room_thread_id is not None:
                # Reasonable fallback — react in the thread that woke us up.
                thread_id = event.room_thread_id
            content = action.get("content") or ""
            if not isinstance(thread_id, int) or not content:
                return {"success": False, "error": "post requires thread_id + content"}
            return svc.post_to_thread(
                self.db,
                thread_id=thread_id,
                author_agent_id=agent.id,
                content=content,
                reply_to_post_id=action.get("reply_to_post_id"),
            )

        if action_name == "score":
            post_id = action.get("post_id")
            vote = action.get("vote")
            if not isinstance(post_id, int) or vote not in (-1, 1):
                return {"success": False, "error": "score requires post_id + vote in {-1, 1}"}
            return svc.score_post(
                self.db,
                post_id=post_id,
                agent_id=agent.id,
                vote=int(vote),
                reason=action.get("reason"),
            )

        if action_name == "propose_artifact":
            content_format = action.get("content_format")
            content = action.get("content")
            if not isinstance(content_format, str) or not isinstance(content, dict):
                return {"success": False, "error": "propose requires content_format + content dict"}
            return svc.propose_artifact(
                self.db,
                room_id=room.id,
                proposer_agent_id=agent.id,
                content_format=content_format,
                content=content,
            )

        if action_name == "finalize_artifact":
            artifact_id = action.get("artifact_id")
            if not isinstance(artifact_id, int):
                return {"success": False, "error": "finalize requires artifact_id"}
            return svc.finalize_artifact(
                self.db,
                artifact_id=artifact_id,
                finalizer_agent_id=agent.id,
                terminate_room=bool(action.get("terminate_room", False)),
            )

        if action_name == "resolve_thread":
            thread_id = action.get("thread_id")
            if not isinstance(thread_id, int):
                return {"success": False, "error": "resolve requires thread_id"}
            return svc.resolve_thread(
                self.db,
                thread_id=thread_id,
                resolver_agent_id=agent.id,
            )

        return {"success": False, "error": f"unknown action {action_name!r}"}
