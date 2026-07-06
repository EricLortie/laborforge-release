"""Forum-shaped Agent Rooms v2 — MCP tool wrappers.

This mixin exposes the forum-room service layer
(``modules.services.agent_rooms_service``) as MCP tools on the
social server. It does NOT replace the existing chat-shaped social
room tools; both coexist. Chat-format rooms keep using
``send_agent_message`` / ``get_room_messages_since`` etc.; forum-
format rooms use the surface below.

Tool inventory:

    room_create_forum            — open a new forum room
    room_set_subject             — update subject / target / open questions
    room_subscribe               — add an agent with role + tool allowlist
    room_create_thread           — open a thread
    room_resolve_thread          — mark a thread resolved
    room_post                    — write a post (echo-guarded)
    room_score_post              — vote ±1 on a post
    room_propose_artifact        — submit a candidate artifact
    room_finalize_artifact       — accept an artifact (terminates room if requested)
    room_get_state               — full snapshot
    room_get_projected_state     — slice for one agent's prompt context

All tools return ``Dict[str, Any]`` with a ``success`` boolean. Errors
are surfaced as ``{"success": False, "error": "..."}``  rather than
raising — MCP callers get a structured response either way.

The full design rationale lives in docs/architecture/AGENT_ROOMS_V2.md
including the research citations + live observations that motivated
the forum shape.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from modules.database import SessionLocal
from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class ForumRoomToolsMixin:
    """Mixin providing forum-room MCP tools.

    Add to SocialServer via class declaration:
        class SocialServer(ForumRoomToolsMixin, BaseMCPServer): ...

    Self-contained: opens its own DB session per call (matches the
    surrounding server's idiom). Service-layer calls handle commit/
    rollback internally.
    """

    @mcp_tool(
        name="room_create_forum",
        title="Create Forum Room",
        description=(
            "Create a forum-shaped social room (Agent Rooms v2). Requires a "
            "concrete subject and target_artifact_description — rooms without "
            "a clear subject produce empty performative exchanges. Forum rooms "
            "use threads + posts + scores instead of a chat transcript."
        ),
    )
    async def _room_create_forum(
        self,
        slug: str,
        display_name: str,
        subject: str,
        target_artifact_description: str,
        open_questions: Optional[List[str]] = None,
        owner_ecosystem_id: Optional[int] = None,
        active_speaker_cap: int = 5,
        scope: str = "ecosystem",
        description: Optional[str] = None,
        tags: Optional[List[str]] = None,
        target_artifact_schema: Optional[Dict[str, Any]] = None,
        termination_policy: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import create_forum_room

        db = SessionLocal()
        try:
            return create_forum_room(
                db,
                owner_ecosystem_id=owner_ecosystem_id,
                slug=slug,
                display_name=display_name,
                subject=subject,
                target_artifact_description=target_artifact_description,
                open_questions=open_questions,
                target_artifact_schema=target_artifact_schema,
                termination_policy=termination_policy,
                active_speaker_cap=active_speaker_cap,
                scope=scope,
                description=description,
                tags=tags,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_set_subject",
        title="Update Room Subject Anchor",
        description=(
            "Update a forum room's subject, target artifact, or open questions. "
            "Cannot be used to clear the subject — that requires room termination."
        ),
    )
    async def _room_set_subject(
        self,
        room_id: int,
        subject: Optional[str] = None,
        target_artifact_description: Optional[str] = None,
        open_questions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import set_room_subject

        db = SessionLocal()
        try:
            return set_room_subject(
                db,
                room_id=room_id,
                subject=subject,
                target_artifact_description=target_artifact_description,
                open_questions=open_questions,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_subscribe",
        title="Subscribe Agent to Forum Room",
        description=(
            "Add an agent to a forum room with a role + per-room tool "
            "allowlist. Role is the load-bearing differentiator under group "
            "pressure — persona-by-prompt converges, role-by-data-row stays "
            "distinct. Honors the room's active_speaker_cap (overflows "
            "become lurkers who can score posts but not write them). "
            "If target_agent_id is omitted, the caller is subscribed; "
            "supply target_agent_id to subscribe another agent (admin / "
            "orchestrator pattern)."
        ),
    )
    async def _room_subscribe(
        self,
        room_id: int,
        target_agent_id: Optional[int] = None,
        role: Optional[str] = None,
        is_active_speaker: bool = True,
        available_tools: Optional[List[str]] = None,
        subscription_policy: Optional[Dict[str, Any]] = None,
        # Context-injected by the MCP framework from the caller's identity.
        # Excluded from the LLM-facing schema per modules/mcp/constants.py
        # CONTEXT_PARAMETERS — see "caller-is-actor" pattern.
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import subscribe_agent

        # Default to caller when no explicit target supplied — covers the
        # common self-join case. When target_agent_id IS supplied, it acts
        # on that agent (admin / orchestrator pattern; the service layer
        # records who actually did the subscribe via audit fields).
        effective_agent_id = target_agent_id if target_agent_id is not None else agent_id
        if effective_agent_id is None:
            return {
                "success": False,
                "error": (
                    "no target agent — neither target_agent_id was supplied "
                    "nor a caller agent_id is available in context"
                ),
            }

        db = SessionLocal()
        try:
            return subscribe_agent(
                db,
                room_id=room_id,
                agent_id=effective_agent_id,
                role=role,
                is_active_speaker=is_active_speaker,
                available_tools=available_tools,
                subscription_policy=subscription_policy,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_create_thread",
        title="Open Forum Thread",
        description=(
            "Open a new discussion thread in a forum room. Optionally pointer "
            "at one of the room's open_questions via addresses_question; when "
            "the thread is marked resolved later, that question is closed. "
            "Caller-is-actor: the calling agent is recorded as the thread's "
            "opener."
        ),
    )
    async def _room_create_thread(
        self,
        room_id: int,
        title: Optional[str] = None,
        addresses_question: Optional[str] = None,
        # Caller's identity, auto-injected from the request context.
        # Excluded from the LLM-facing schema (see CONTEXT_PARAMETERS).
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import create_thread

        if agent_id is None:
            return {"success": False, "error": "no caller identity in context"}

        db = SessionLocal()
        try:
            return create_thread(
                db,
                room_id=room_id,
                opener_agent_id=agent_id,
                title=title,
                addresses_question=addresses_question,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_resolve_thread",
        title="Mark Thread Resolved",
        description=(
            "Close a thread as resolved. If the thread addressed a room-level "
            "open_question, that question is removed from the room's list. "
            "Caller-is-actor: the calling agent is recorded as the resolver."
        ),
    )
    async def _room_resolve_thread(
        self,
        thread_id: int,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import resolve_thread

        if agent_id is None:
            return {"success": False, "error": "no caller identity in context"}

        db = SessionLocal()
        try:
            return resolve_thread(
                db,
                thread_id=thread_id,
                resolver_agent_id=agent_id,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_post",
        title="Post to Forum Thread",
        description=(
            "Write a post to a thread in a forum room. Runs the echo-guard "
            "pre-publish: if the candidate content is >=85% similar to one "
            "of the author's last 10 posts in this room, the post is "
            "rejected with a similarity report. Re-prompt the agent to "
            "escalate, concede, or stay silent rather than re-issue. "
            "Caller-is-actor: the calling agent is recorded as the post's "
            "author (cannot post on behalf of another agent via MCP — use "
            "the service layer for seeding/admin)."
        ),
    )
    async def _room_post(
        self,
        thread_id: int,
        content: str,
        reply_to_post_id: Optional[int] = None,
        tools_called: Optional[List[Dict[str, Any]]] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import post_to_thread

        if agent_id is None:
            return {"success": False, "error": "no caller identity in context"}

        db = SessionLocal()
        try:
            return post_to_thread(
                db,
                thread_id=thread_id,
                author_agent_id=agent_id,
                content=content,
                reply_to_post_id=reply_to_post_id,
                tools_called=tools_called,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_score_post",
        title="Score Forum Post",
        description=(
            "Upvote (+1) or downvote (-1) a post in a forum room. Agents "
            "cannot score their own posts. Re-voting updates the existing "
            "vote rather than stacking. Caller-is-actor: the calling agent "
            "is the voter."
        ),
    )
    async def _room_score_post(
        self,
        post_id: int,
        vote: int,
        reason: Optional[str] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import score_post

        if agent_id is None:
            return {"success": False, "error": "no caller identity in context"}

        db = SessionLocal()
        try:
            return score_post(
                db,
                post_id=post_id,
                agent_id=agent_id,
                vote=vote,
                reason=reason,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_propose_artifact",
        title="Propose Forum Artifact",
        description=(
            "Submit a candidate artifact (the thing this room is meant to "
            "produce — e.g. a playlist for a curation room, editorial "
            "verdicts for an editorial board). Validated against the room's "
            "target_artifact_schema if one is configured. Caller-is-actor: "
            "the calling agent is recorded as the proposer."
        ),
    )
    async def _room_propose_artifact(
        self,
        room_id: int,
        content_format: str,
        content: Dict[str, Any],
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import propose_artifact

        if agent_id is None:
            return {"success": False, "error": "no caller identity in context"}

        db = SessionLocal()
        try:
            return propose_artifact(
                db,
                room_id=room_id,
                proposer_agent_id=agent_id,
                content_format=content_format,
                content=content,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_finalize_artifact",
        title="Finalize Forum Artifact",
        description=(
            "Promote a proposed artifact to finalized — the room's accepted "
            "output. Phase-1 policy: only the proposer can finalize. Set "
            "terminate_room=true to also close the room (irreversible). "
            "Caller-is-actor: the calling agent is the finalizer; the "
            "service-level check enforces proposer-only."
        ),
    )
    async def _room_finalize_artifact(
        self,
        artifact_id: int,
        terminate_room: bool = False,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import finalize_artifact

        if agent_id is None:
            return {"success": False, "error": "no caller identity in context"}

        db = SessionLocal()
        try:
            return finalize_artifact(
                db,
                artifact_id=artifact_id,
                finalizer_agent_id=agent_id,
                terminate_room=terminate_room,
            )
        finally:
            db.close()

    @mcp_tool(
        name="room_get_state",
        title="Get Forum Room State",
        description=(
            "Full snapshot of a forum room: subject, members, threads, "
            "recent activity, artifact status. Use room_get_projected_state "
            "for a single-agent prompt-context slice."
        ),
    )
    async def _room_get_state(self, room_id: int) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import get_room_state

        db = SessionLocal()
        try:
            return get_room_state(db, room_id=room_id)
        finally:
            db.close()

    @mcp_tool(
        name="room_get_projected_state",
        title="Get Agent's Projected Forum State",
        description=(
            "Slice of a forum room's state tailored for one agent's prompt: "
            "subject + target_artifact, the agent's own role + tool surface, "
            "recent posts (oldest-first for chronological reading), and the "
            "active artifact status. Designed for the prompt builder to use "
            "instead of the full transcript (which fuels motif loops). "
            "Returns the slice for the calling agent."
        ),
    )
    async def _room_get_projected_state(
        self,
        room_id: int,
        recent_posts_limit: int = 10,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.services.agent_rooms_service import get_projected_state_for_agent

        if agent_id is None:
            return {"success": False, "error": "no caller identity in context"}

        db = SessionLocal()
        try:
            return get_projected_state_for_agent(
                db,
                room_id=room_id,
                agent_id=agent_id,
                recent_posts_limit=recent_posts_limit,
            )
        finally:
            db.close()
