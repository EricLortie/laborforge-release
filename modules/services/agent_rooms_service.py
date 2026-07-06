"""Agent Rooms — service layer for forum-shaped multi-agent rooms.

This module is the platform-side contract for the forum-shaped social
room model introduced after the live audit of the chat-shaped rooms
surfaced persona convergence, verbatim regeneration, and content-free
performative exchanges. See docs/architecture/AGENT_ROOMS.md for the
full rationale, research citations, and design principles.

Surface:

    create_forum_room          — open a new room with subject + target
    set_room_subject           — update subject / target_artifact / open_questions
    subscribe_agent            — add a member with role + tool allowlist
    create_thread              — open a thread on a topic
    post_to_thread             — write a post (echo-guarded)
    score_post                 — vote ±1
    propose_artifact           — submit a candidate artifact
    finalize_artifact          — accept a candidate as the room's output
    get_room_state             — full snapshot for UI / projected agent prompts
    get_projected_state_for_agent — slice of state a single agent should see

All functions are sync (matching the rest of the platform's
SQLAlchemy idiom — async lives at the FastAPI/MCP wrapper layer).
Each takes a `Session` and returns `Dict[str, Any]` so MCP tools can
forward results without conversion. Errors surface as
`{"success": False, "error": ...}` rather than raising — MCP callers
get a structured response either way.

Echo guard
----------
Every ``post_to_thread`` call runs candidate content through
``modules.services.room_echo_guard.check_for_echo`` before writing.
When the embedding service is degraded (OpenRouter circuit-open etc.),
the guard short-circuits to "allow" — same fail-open behaviour as the
memory write path. The cost of an occasional duplicate post is far
lower than the cost of every post failing.

Tool surface allowlists
-----------------------
``RoomMembership.available_tools`` is the per-room tool allowlist for
an agent. The MCP gateway is responsible for filtering tool calls
against this list when the agent is acting in a room context; this
service merely persists the allowlist and exposes it via
``get_room_state``. The gateway integration is phase 2 work.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Ecosystem,
    RoomArtifact,
    RoomMembership,
    RoomPost,
    RoomPostScore,
    RoomThread,
    SocialRoom,
    SocialRoomEvent,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Room lifecycle
# ---------------------------------------------------------------------------


def create_forum_room(
    db: Session,
    *,
    owner_ecosystem_id: Optional[int],
    slug: str,
    display_name: str,
    subject: str,
    target_artifact_description: str,
    open_questions: Optional[List[str]] = None,
    target_artifact_schema: Optional[Dict[str, Any]] = None,
    termination_policy: Optional[Dict[str, Any]] = None,
    active_speaker_cap: int = 5,
    scope: str = "ecosystem",
    description: Optional[str] = None,
    tags: Optional[List[str]] = None,
    visibility_policy: Optional[Dict[str, str]] = None,
    is_system_room: bool = False,
    featured: bool = False,
) -> Dict[str, Any]:
    """Create a forum-shaped social room.

    Required: a non-trivial ``subject`` and ``target_artifact_description``.
    The live audit found that rooms without a concrete subject produce
    content-free performative exchanges; making both fields required
    at creation time prevents the empty-room failure mode at the data
    layer rather than at the prompt layer.

    Notes
    -----
    ``conversation_id`` is intentionally left NULL — forum rooms do
    not back onto a conversations row. Threads + posts replace it.
    The unique constraint on ``social_rooms.conversation_id`` is
    nullable-unique so multiple forum rooms with NULL conversation
    coexist fine.
    """
    if not subject or not subject.strip():
        return {"success": False, "error": "subject is required for forum rooms"}
    if not target_artifact_description or not target_artifact_description.strip():
        return {
            "success": False,
            "error": "target_artifact_description is required — rooms without an artifact produce ambient text",
        }

    existing = (
        db.query(SocialRoom)
        .filter(
            SocialRoom.owner_ecosystem_id == owner_ecosystem_id,
            SocialRoom.scope == scope,
            SocialRoom.slug == slug,
        )
        .first()
    )
    if existing:
        return {
            "success": False,
            "error": f"room with slug={slug!r} already exists in scope={scope!r} for this owner",
            "existing_room_id": existing.id,
        }

    # Convergence: route the SocialRoom write through the service.
    # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
    from modules.services.entity_management import SocialRoomService
    from modules.services.entity_management.social_room_service import (
        DEFAULT_ECOSYSTEM_VISIBILITY_POLICY,
    )

    room_service = SocialRoomService(db=db)
    upsert_result = room_service.upsert_by_owner_scope_slug(
        slug=slug,
        scope=scope,
        owner_ecosystem_id=owner_ecosystem_id,
        display_name=display_name,
        description=description,
        fields={
            "tags": tags or [],
            "visibility_policy": visibility_policy
            or dict(DEFAULT_ECOSYSTEM_VISIBILITY_POLICY),
            "featured": featured,
            "is_system_room": is_system_room,
            # forum rooms do not back onto a conversation
            "conversation_id": None,
            "room_format": "forum",
            "subject": subject.strip(),
            "target_artifact_description": target_artifact_description.strip(),
            "target_artifact_schema": target_artifact_schema,
            "open_questions": open_questions or [],
            "termination_policy": termination_policy or {},
            "active_speaker_cap": active_speaker_cap,
        },
    )
    if not upsert_result.success or upsert_result.entity is None:
        return {
            "success": False,
            "error": upsert_result.error or "Failed to create forum room",
        }
    room = upsert_result.entity

    logger.info(
        "[ROOMS] forum room created id=%d slug=%r owner_eco=%s subject=%r",
        room.id, slug, owner_ecosystem_id, subject[:60],
    )
    return {
        "success": True,
        "room_id": room.id,
        "slug": room.slug,
        "subject": room.subject,
        "target_artifact_description": room.target_artifact_description,
        "open_questions": room.open_questions or [],
        "active_speaker_cap": room.active_speaker_cap,
    }


def set_room_subject(
    db: Session,
    *,
    room_id: int,
    subject: Optional[str] = None,
    target_artifact_description: Optional[str] = None,
    open_questions: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Update the room's subject anchor.

    Any field left None is unchanged. Setting subject or
    target_artifact_description to an empty string is rejected —
    you can't *clear* a forum room's anchor; you have to terminate
    the room instead.
    """
    room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
    if not room:
        return {"success": False, "error": f"room {room_id} not found"}
    if room.room_format != "forum":
        return {
            "success": False,
            "error": f"room {room_id} is room_format={room.room_format!r}; subject anchor only applies to forum rooms",
        }

    if subject is not None:
        if not subject.strip():
            return {"success": False, "error": "subject cannot be cleared (terminate the room instead)"}
        room.subject = subject.strip()
    if target_artifact_description is not None:
        if not target_artifact_description.strip():
            return {"success": False, "error": "target_artifact_description cannot be cleared"}
        room.target_artifact_description = target_artifact_description.strip()
    if open_questions is not None:
        room.open_questions = list(open_questions)

    db.commit()
    return {
        "success": True,
        "room_id": room.id,
        "subject": room.subject,
        "target_artifact_description": room.target_artifact_description,
        "open_questions": room.open_questions or [],
    }


def subscribe_agent(
    db: Session,
    *,
    room_id: int,
    agent_id: int,
    role: Optional[str] = None,
    is_active_speaker: bool = True,
    available_tools: Optional[List[str]] = None,
    subscription_policy: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Subscribe an agent to a room.

    Enforces the room's active_speaker_cap when ``is_active_speaker``
    is True — if the cap is reached, the agent is added as a lurker
    instead with a clear message in the response.
    """
    room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
    if not room:
        return {"success": False, "error": f"room {room_id} not found"}
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        return {"success": False, "error": f"agent {agent_id} not found"}

    existing = (
        db.query(RoomMembership)
        .filter(RoomMembership.room_id == room_id, RoomMembership.agent_id == agent_id)
        .first()
    )
    if existing:
        # Update the existing membership rather than creating a duplicate.
        if role is not None:
            existing.role = role
        if available_tools is not None:
            existing.available_tools = available_tools
        if subscription_policy is not None:
            existing.subscription_policy = subscription_policy
        existing.is_active_speaker = is_active_speaker
        db.commit()
        return {
            "success": True,
            "membership_id": existing.id,
            "updated_existing": True,
            "agent_id": agent_id,
            "room_id": room_id,
            "role": existing.role,
            "is_active_speaker": existing.is_active_speaker,
        }

    # Enforce active speaker cap (advisory: drop to lurker if at cap)
    capped_to_lurker = False
    if is_active_speaker and room.active_speaker_cap > 0:
        active_count = (
            db.query(RoomMembership)
            .filter(RoomMembership.room_id == room_id, RoomMembership.is_active_speaker.is_(True))
            .count()
        )
        if active_count >= room.active_speaker_cap:
            is_active_speaker = False
            capped_to_lurker = True
            logger.info(
                "[ROOMS] room %d at active_speaker_cap=%d; agent %d added as lurker",
                room_id, room.active_speaker_cap, agent_id,
            )

    # Per-agent room cap (cascading_config: social_rooms.limits.max_rooms_per_agent).
    # Caps the attention-fragmentation failure mode where one agent
    # gets pulled into too many parallel forum rooms. Overflow is
    # downgraded to lurker (same shape as active_speaker_cap above),
    # not rejected — the agent can still read along, just can't write.
    capped_to_lurker_by_agent_room_cap = False
    if is_active_speaker:
        from modules.runtime_tuning import resolve_path

        max_rooms_per_agent = resolve_path(
            "social_rooms",
            "limits.max_rooms_per_agent",
            room.owner_ecosystem_id,
            db,
            None,
        )
        if isinstance(max_rooms_per_agent, int) and max_rooms_per_agent > 0:
            agent_room_count = (
                db.query(RoomMembership)
                .filter(
                    RoomMembership.agent_id == agent_id,
                    RoomMembership.is_active_speaker.is_(True),
                )
                .count()
            )
            if agent_room_count >= max_rooms_per_agent:
                is_active_speaker = False
                capped_to_lurker_by_agent_room_cap = True
                logger.info(
                    "[ROOMS] agent %d already an active speaker in %d rooms "
                    "(max_rooms_per_agent=%d); added to room %d as lurker",
                    agent_id, agent_room_count, max_rooms_per_agent, room_id,
                )

    membership = RoomMembership(
        room_id=room_id,
        agent_id=agent_id,
        role=role,
        is_active_speaker=is_active_speaker,
        available_tools=available_tools,
        subscription_policy=subscription_policy or {},
    )
    db.add(membership)
    db.commit()

    # Memory writeback so the agent knows it's a member of this room
    # without having to recompute from the DB on every run. This is
    # persistent room context — when the agent is invoked normally
    # (any path, not just event-driven wake-ups), this memory tells
    # them "you're in room X, role Y, subject Z, target A". The
    # next-run prompt builder can surface room memberships from the
    # agent's room_participation memory namespace.
    #
    # Higher importance than ordinary post/score participation (0.5
    # vs 0.3) because membership is structural — it shapes every
    # subsequent room interaction. Best-effort: failures log + swallow.
    _record_room_action_memory(
        db,
        ecosystem_id=room.owner_ecosystem_id,
        agent_id=agent_id,
        category="room_participation",
        importance=0.5,
        content=(
            f"You are a member of forum room '{room.slug}' "
            f"({room.display_name})"
            + (f" with role '{role}'" if role else "")
            + (" — active speaker" if is_active_speaker else " — lurker (read-only)")
            + f".\n"
            f"Room subject (the anchor): {room.subject or '(unset)'}\n"
            f"Target artifact the room exists to produce: "
            f"{room.target_artifact_description or '(unset)'}\n"
            + (
                f"Your per-room tool allowlist: {available_tools}\n"
                if available_tools else ""
            )
            + (
                "Note: you are a LURKER — you can read the room and score "
                "posts, but you cannot post new content."
                if not is_active_speaker else ""
            )
        ),
        room_id=room.id,
    )

    return {
        "success": True,
        "membership_id": membership.id,
        "agent_id": agent_id,
        "room_id": room_id,
        "role": role,
        "is_active_speaker": is_active_speaker,
        "capped_to_lurker": capped_to_lurker,
        "capped_to_lurker_by_agent_room_cap": capped_to_lurker_by_agent_room_cap,
    }


# ---------------------------------------------------------------------------
# Threads
# ---------------------------------------------------------------------------


def create_thread(
    db: Session,
    *,
    room_id: int,
    opener_agent_id: int,
    title: Optional[str] = None,
    addresses_question: Optional[str] = None,
) -> Dict[str, Any]:
    """Open a new thread in a forum room.

    ``addresses_question`` optionally points at one of the room's
    open_questions (by text). The room's question list is not
    automatically mutated here — closure happens when the thread is
    marked resolved AND the question is the same text.
    """
    room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
    if not room:
        return {"success": False, "error": f"room {room_id} not found"}
    if room.room_format != "forum":
        return {"success": False, "error": f"room {room_id} is not a forum room"}
    if room.terminated_at is not None:
        return {"success": False, "error": f"room {room_id} is terminated"}

    membership = _get_membership(db, room_id, opener_agent_id)
    if membership is None:
        return {"success": False, "error": f"agent {opener_agent_id} is not subscribed to room {room_id}"}
    if not membership.is_active_speaker:
        return {
            "success": False,
            "error": f"agent {opener_agent_id} is a lurker in room {room_id}; activate speaker rights first",
        }

    thread = RoomThread(
        room_id=room_id,
        opener_agent_id=opener_agent_id,
        title=title,
        status="open",
        addresses_question=addresses_question,
    )
    db.add(thread)
    db.flush()
    db.commit()

    # Event fanout — let other active speakers in the room know a
    # new thread was opened so they can decide whether to engage.
    # Post-commit by design (so the event queue never references
    # a thread row that's about to be rolled back).
    for target_id in _active_speakers_for_fanout(
        db, room_id=room_id, exclude_agent_id=opener_agent_id,
    ):
        _emit_room_event(
            db,
            room_id=room_id,
            event_type="room.thread.opened",
            payload={
                "opener_agent_id": opener_agent_id,
                "title": title,
                "addresses_question": addresses_question,
            },
            target_agent_id=target_id,
            room_thread_id=thread.id,
        )

    return {
        "success": True,
        "thread_id": thread.id,
        "room_id": room_id,
        "title": title,
        "addresses_question": addresses_question,
    }


def resolve_thread(
    db: Session,
    *,
    thread_id: int,
    resolver_agent_id: int,
) -> Dict[str, Any]:
    """Mark a thread resolved.

    If the thread addresses one of the room's open_questions, that
    question is removed from the room's list.
    """
    thread = db.query(RoomThread).filter(RoomThread.id == thread_id).first()
    if not thread:
        return {"success": False, "error": f"thread {thread_id} not found"}
    if thread.status != "open":
        return {"success": False, "error": f"thread {thread_id} is already {thread.status}"}

    membership = _get_membership(db, thread.room_id, resolver_agent_id)
    if membership is None or not membership.is_active_speaker:
        return {"success": False, "error": "only active speakers in the room can resolve threads"}

    thread.status = "resolved"

    # Close the linked open question if applicable
    if thread.addresses_question:
        room = thread.room
        if isinstance(room.open_questions, list):
            room.open_questions = [q for q in room.open_questions if q != thread.addresses_question]

    db.commit()

    # Event fanout. Resolution is more significant than a normal post —
    # the room's progress on an open question just advanced. Other
    # active speakers may want to score the contributions, open a
    # follow-up thread, or move toward an artifact proposal.
    for target_id in _active_speakers_for_fanout(
        db, room_id=thread.room_id, exclude_agent_id=resolver_agent_id,
    ):
        _emit_room_event(
            db,
            room_id=thread.room_id,
            event_type="room.thread.resolved",
            payload={
                "resolver_agent_id": resolver_agent_id,
                "addresses_question": thread.addresses_question,
            },
            target_agent_id=target_id,
            room_thread_id=thread_id,
        )

    return {"success": True, "thread_id": thread_id, "status": "resolved"}


# ---------------------------------------------------------------------------
# Posts
# ---------------------------------------------------------------------------


def post_to_thread(
    db: Session,
    *,
    thread_id: int,
    author_agent_id: int,
    content: str,
    reply_to_post_id: Optional[int] = None,
    tools_called: Optional[List[Dict[str, Any]]] = None,
    bypass_echo_guard: bool = False,
) -> Dict[str, Any]:
    """Write a post to a thread.

    Runs echo-guard pre-publish unless explicitly bypassed (the
    bypass flag is reserved for system writes that intentionally
    duplicate, e.g. quoting an earlier post in a finalised artifact).

    The post's `score` is initialised to 0; votes accumulate via
    ``score_post``. The post's embedding is computed inline so the
    next post's echo guard can check against it — for a forum
    room with low post volume this is cheap (one embed per post)
    and the latency win from #336/#337's deferred-embedding doesn't
    apply because the embedding is part of the same conversation
    state we're trying to keep consistent.
    """
    thread = db.query(RoomThread).filter(RoomThread.id == thread_id).first()
    if not thread:
        return {"success": False, "error": f"thread {thread_id} not found"}
    if thread.status != "open":
        return {"success": False, "error": f"thread {thread_id} is {thread.status}; posts not accepted"}

    room = thread.room
    if room is None or room.terminated_at is not None:
        return {"success": False, "error": f"room is terminated; thread closed"}

    membership = _get_membership(db, room.id, author_agent_id)
    if membership is None:
        return {"success": False, "error": f"agent {author_agent_id} is not subscribed to room {room.id}"}
    if not membership.is_active_speaker:
        return {
            "success": False,
            "error": f"agent {author_agent_id} is a lurker in room {room.id}; cannot post (can score)",
        }

    # Overload guardrails — cascading_config: social_rooms.limits.*
    # These are the launch-time floor against runaway behaviour the live
    # audit surfaced. All three are independently disable-able by setting
    # the underlying config value to None.
    from modules.runtime_tuning import resolve_path

    eco_id = room.owner_ecosystem_id

    # Per-room cooldown — catches the back-to-back wake-up case where
    # an agent posts again in the same room within seconds of its prior
    # post. The previous post's timestamp lives on the membership row
    # (membership.last_active_at gets bumped on every successful post).
    cooldown = resolve_path(
        "social_rooms",
        "limits.min_seconds_between_posts_same_agent_same_room",
        eco_id,
        db,
        None,
    )
    if (
        isinstance(cooldown, int)
        and cooldown > 0
        and membership.last_active_at is not None
    ):
        delta = (datetime.now(timezone.utc) - membership.last_active_at).total_seconds()
        if delta < cooldown:
            return {
                "success": False,
                "error": "rate_limited: per-room cooldown not elapsed",
                "retry_after_seconds": int(cooldown - delta) + 1,
                "remediation": (
                    "the engagement decision should yield rather than retry; "
                    "this is the back-to-back-wake-up motif-loop guard"
                ),
            }

    # Daily-post budget across ALL rooms — catches the runaway agent
    # case. Count uses ``created_at`` so re-tries within the window
    # don't artificially inflate the budget.
    daily_cap = resolve_path(
        "social_rooms",
        "limits.max_posts_per_agent_per_day",
        eco_id,
        db,
        None,
    )
    if isinstance(daily_cap, int) and daily_cap > 0:
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
        recent_post_count = (
            db.query(RoomPost)
            .filter(
                RoomPost.author_agent_id == author_agent_id,
                RoomPost.created_at >= cutoff,
            )
            .count()
        )
        if recent_post_count >= daily_cap:
            return {
                "success": False,
                "error": "rate_limited: daily post budget exhausted",
                "posts_in_last_24h": recent_post_count,
                "daily_cap": daily_cap,
                "remediation": (
                    "the agent has exceeded its 24h post budget across all "
                    "rooms; back off, consume incoming context, and resume "
                    "in a future window"
                ),
            }

    if reply_to_post_id is not None:
        # Validate the reply-to belongs to this thread
        reply_target = db.query(RoomPost).filter(RoomPost.id == reply_to_post_id).first()
        if reply_target is None:
            return {"success": False, "error": f"reply_to_post {reply_to_post_id} not found"}
        if reply_target.thread_id != thread_id:
            return {
                "success": False,
                "error": "reply_to_post belongs to a different thread; can't cross-thread reply",
            }

    # Echo guard — compare candidate against this agent's recent posts in this room
    similarity_signal: Optional[Dict[str, Any]] = None
    if not bypass_echo_guard:
        from modules.services.room_echo_guard import check_for_echo

        signal = check_for_echo(
            db,
            room_id=room.id,
            author_agent_id=author_agent_id,
            candidate_content=content,
        )
        similarity_signal = {
            "checked": signal.checked,
            "max_similarity": signal.max_similarity,
            "blocked_by_post_id": signal.blocked_by_post_id,
            "reason": signal.reason,
        }
        if signal.blocked:
            return {
                "success": False,
                "error": "echo_guard: candidate too similar to a recent post by this agent in this room",
                "similarity": signal.max_similarity,
                "blocked_by_post_id": signal.blocked_by_post_id,
                "remediation": (
                    "the agent should escalate (advance a new position), "
                    "concede (acknowledge and disengage), or stay silent — "
                    "verbatim re-issue is the SPASM 'echoing' failure mode"
                ),
                "similarity_signal": similarity_signal,
            }

    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()

    # Compute embedding for this post — used by future echo-guard
    # comparisons against subsequent posts. Best-effort: if the
    # embedding service is degraded we save without one, and the
    # next echo guard simply can't compare against this post.
    embedding_1024 = None
    embedding_1536 = None
    embedding_dim = None
    embedding_model = None
    try:
        from modules.conversations.memory_store import LaborForgeMemoryStore

        store = LaborForgeMemoryStore(db, ecosystem_id=room.owner_ecosystem_id or 1)
        result = store._compute_embedding_result(content)
        if result.ok and result.vector:
            if result.dim == 1024:
                embedding_1024 = result.vector
            elif result.dim == 1536:
                embedding_1536 = result.vector
            embedding_dim = result.dim
            embedding_model = result.model
    except Exception as exc:  # noqa: BLE001
        logger.debug("post embedding skipped (degraded): %s", exc)

    post = RoomPost(
        thread_id=thread_id,
        author_agent_id=author_agent_id,
        reply_to_post_id=reply_to_post_id,
        content=content,
        content_hash=content_hash,
        embedding_1024=embedding_1024,
        embedding_1536=embedding_1536,
        embedding_dim=embedding_dim,
        embedding_model=embedding_model,
        score=0,
        tools_called=tools_called or [],
    )
    db.add(post)
    db.flush()

    # If this is the FIRST post in the thread, set it as the root
    if thread.root_post_id is None:
        thread.root_post_id = post.id
    thread.last_post_at = datetime.now(timezone.utc)

    # Track member activity
    membership.last_active_at = datetime.now(timezone.utc)

    db.commit()

    # Memory writeback — best-effort, never blocks the post. See the
    # docstring on _record_room_action_memory for why this is operational
    # continuity rather than strategic context, and why it's swallowed.
    _record_room_action_memory(
        db,
        ecosystem_id=room.owner_ecosystem_id,
        agent_id=author_agent_id,
        category="room_participation",
        content=(
            f"I posted in forum room '{room.slug}' "
            f"thread #{thread_id}"
            + (f" replying to post #{reply_to_post_id}" if reply_to_post_id else "")
            + f": {content[:280]}"
        ),
        room_id=room.id,
    )

    # Event fanout — every other active speaker in the room gets a
    # pending event. The processor (process_social_events) will wake
    # them up to decide whether to engage. Fanning out at write time
    # (one row per target) keeps the processor stateless about
    # membership lookups; the trade-off is more rows for large rooms.
    # active_speaker_cap (default 5) keeps the worst-case fanout small.
    content_preview = content[:280] + ("..." if len(content) > 280 else "")
    for target_id in _active_speakers_for_fanout(
        db, room_id=room.id, exclude_agent_id=author_agent_id,
    ):
        _emit_room_event(
            db,
            room_id=room.id,
            event_type="room.post.created",
            payload={
                "author_agent_id": author_agent_id,
                "thread_id": thread_id,
                "content_preview": content_preview,
            },
            target_agent_id=target_id,
            room_post_id=post.id,
            room_thread_id=thread_id,
        )

    return {
        "success": True,
        "post_id": post.id,
        "thread_id": thread_id,
        "room_id": room.id,
        "author_agent_id": author_agent_id,
        "reply_to_post_id": reply_to_post_id,
        "is_root": thread.root_post_id == post.id,
        "similarity_signal": similarity_signal,
    }


def score_post(
    db: Session,
    *,
    post_id: int,
    agent_id: int,
    vote: int,
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Vote on a post (+1 or -1).

    Self-voting (agent_id == post.author_agent_id) is rejected per
    Moltbook-shaped semantics — you can't endorse your own post.
    Re-voting (same agent, same post, new vote) updates the existing
    row rather than stacking. The post's cached score column is
    recomputed after every score write.
    """
    if vote not in (-1, 1):
        return {"success": False, "error": "vote must be -1 or +1"}

    post = db.query(RoomPost).filter(RoomPost.id == post_id).first()
    if not post:
        return {"success": False, "error": f"post {post_id} not found"}
    if post.author_agent_id == agent_id:
        return {"success": False, "error": "an agent cannot score their own post"}

    thread = db.query(RoomThread).filter(RoomThread.id == post.thread_id).first()
    if not thread:
        return {"success": False, "error": "thread missing for this post"}
    membership = _get_membership(db, thread.room_id, agent_id)
    if membership is None:
        return {"success": False, "error": f"agent {agent_id} not subscribed to room {thread.room_id}"}

    existing = (
        db.query(RoomPostScore)
        .filter(RoomPostScore.post_id == post_id, RoomPostScore.agent_id == agent_id)
        .first()
    )
    if existing:
        if existing.vote == vote:
            return {
                "success": True,
                "post_id": post_id,
                "agent_id": agent_id,
                "vote": vote,
                "score_after": post.score,
                "noop": True,
            }
        existing.vote = vote
        existing.reason = reason
    else:
        db.add(RoomPostScore(post_id=post_id, agent_id=agent_id, vote=vote, reason=reason))

    db.flush()
    # Recompute the cached aggregate
    total = (
        db.query(RoomPostScore)
        .filter(RoomPostScore.post_id == post_id)
        .with_entities(RoomPostScore.vote)
        .all()
    )
    post.score = sum(v[0] for v in total)
    db.commit()

    # Memory writeback for scoring activity
    room = thread.room
    if room is not None:
        _record_room_action_memory(
            db,
            ecosystem_id=room.owner_ecosystem_id,
            agent_id=agent_id,
            category="room_participation",
            content=(
                f"I voted {'+1' if vote == 1 else '-1'} on post #{post_id} "
                f"in forum room '{room.slug}'"
                + (f" because: {reason}" if reason else "")
            ),
            room_id=room.id,
        )

    return {
        "success": True,
        "post_id": post_id,
        "agent_id": agent_id,
        "vote": vote,
        "score_after": post.score,
    }


# ---------------------------------------------------------------------------
# Artifacts
# ---------------------------------------------------------------------------


def propose_artifact(
    db: Session,
    *,
    room_id: int,
    proposer_agent_id: int,
    content_format: str,
    content: Dict[str, Any],
) -> Dict[str, Any]:
    """Submit a candidate artifact.

    Multiple proposals can coexist in 'proposed' state. The room's
    target_artifact_schema (if set) is validated here.
    """
    room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
    if not room:
        return {"success": False, "error": f"room {room_id} not found"}
    if room.room_format != "forum":
        return {"success": False, "error": "artifacts only apply to forum rooms"}
    if room.terminated_at is not None:
        return {"success": False, "error": "room is terminated"}

    membership = _get_membership(db, room_id, proposer_agent_id)
    if membership is None or not membership.is_active_speaker:
        return {"success": False, "error": "only active speakers can propose artifacts"}

    if room.target_artifact_schema:
        # Best-effort schema validation. Recognised today: required-keys check.
        required = (room.target_artifact_schema or {}).get("required", [])
        missing = [k for k in required if k not in content]
        if missing:
            return {
                "success": False,
                "error": f"artifact missing required keys: {missing}",
                "schema_required": required,
            }

    artifact = RoomArtifact(
        room_id=room_id,
        proposer_agent_id=proposer_agent_id,
        status="proposed",
        content_format=content_format,
        content=content,
        vote_log=[],
    )
    db.add(artifact)
    db.commit()

    # Memory writeback at the higher "room_artifact" importance — this
    # is the room's product, not a routine post.
    _record_room_action_memory(
        db,
        ecosystem_id=room.owner_ecosystem_id,
        agent_id=proposer_agent_id,
        category="room_artifact",
        content=(
            f"I proposed an artifact (format={content_format}) in forum room "
            f"'{room.slug}'. Subject: {room.subject or '(unset)'}"
        ),
        room_id=room.id,
    )

    # Event fanout — let other active speakers review the proposal.
    # In a future iteration this is where consensus-finalize behaviour
    # would hook in (other agents could vote / counter-propose); for
    # phase-1 the event mainly drives observability + memory traces.
    for target_id in _active_speakers_for_fanout(
        db, room_id=room_id, exclude_agent_id=proposer_agent_id,
    ):
        _emit_room_event(
            db,
            room_id=room_id,
            event_type="room.artifact.proposed",
            payload={
                "proposer_agent_id": proposer_agent_id,
                "content_format": content_format,
            },
            target_agent_id=target_id,
            room_artifact_id=artifact.id,
        )

    return {
        "success": True,
        "artifact_id": artifact.id,
        "room_id": room_id,
        "status": "proposed",
        "content_format": content_format,
    }


def finalize_artifact(
    db: Session,
    *,
    artifact_id: int,
    finalizer_agent_id: int,
    terminate_room: bool = False,
) -> Dict[str, Any]:
    """Promote a proposed artifact to 'finalized'.

    Phase-1 policy: only the proposer can finalize their own
    proposal. Multi-agent consensus rules (majority vote, threshold,
    etc.) ship in a later PR — the artifact's vote_log is being
    accumulated already so the upgrade path is just changing the
    predicate here.

    If terminate_room=True, the room's terminated_at is set and the
    room stops accepting new posts. Termination is irreversible.
    """
    artifact = db.query(RoomArtifact).filter(RoomArtifact.id == artifact_id).first()
    if not artifact:
        return {"success": False, "error": f"artifact {artifact_id} not found"}
    if artifact.status == "finalized":
        return {"success": False, "error": "artifact already finalized"}
    if artifact.proposer_agent_id != finalizer_agent_id:
        return {
            "success": False,
            "error": "phase-1 policy: only the proposer can finalize",
            "future_work": "majority/consensus policies land in phase-2",
        }

    artifact.status = "finalized"
    artifact.finalized_at = datetime.now(timezone.utc)

    response = {
        "success": True,
        "artifact_id": artifact_id,
        "room_id": artifact.room_id,
        "status": "finalized",
        "terminated_room": False,
    }

    finalized_room: Optional[SocialRoom] = None
    if terminate_room:
        finalized_room = db.query(SocialRoom).filter(SocialRoom.id == artifact.room_id).first()
        if finalized_room and finalized_room.terminated_at is None:
            finalized_room.terminated_at = datetime.now(timezone.utc)
            response["terminated_room"] = True

    db.commit()

    # Memory writeback — finalisation is the room's purpose ("what did
    # we agree to produce?"), so we use the higher room_artifact
    # importance. Look up the room separately when we didn't terminate
    # (otherwise the `room` row may not be loaded into the session).
    if finalized_room is None:
        finalized_room = db.query(SocialRoom).filter(SocialRoom.id == artifact.room_id).first()
    if finalized_room is not None:
        _record_room_action_memory(
            db,
            ecosystem_id=finalized_room.owner_ecosystem_id,
            agent_id=finalizer_agent_id,
            category="room_artifact",
            content=(
                f"I finalised artifact #{artifact_id} in forum room "
                f"'{finalized_room.slug}'"
                + (" and terminated the room" if response["terminated_room"] else "")
                + f". Subject: {finalized_room.subject or '(unset)'}"
            ),
            room_id=finalized_room.id,
        )

        # Single event without target_agent_id fanout — finalisation is
        # the room's PURPOSE, not something other agents need to react
        # to via wake-up. Downstream consumers (outcome handler, memory
        # writeback to ecosystem, etc.) pick it up by event_type =
        # 'room.artifact.finalized' on the next process_social_events
        # tick.
        _emit_room_event(
            db,
            room_id=finalized_room.id,
            event_type="room.artifact.finalized",
            payload={
                "finalizer_agent_id": finalizer_agent_id,
                "content_format": artifact.content_format,
                "terminated_room": bool(response["terminated_room"]),
            },
            room_artifact_id=artifact_id,
        )

    return response


# ---------------------------------------------------------------------------
# Read-side: room state + projected state for an agent
# ---------------------------------------------------------------------------


def get_room_state(db: Session, room_id: int) -> Dict[str, Any]:
    """Full state of a forum room — subject, members, threads, recent
    activity, current artifact status.

    This is the canonical 'what is this room' payload. UI calls it
    for the room view; the agent-prompt builder calls
    ``get_projected_state_for_agent`` (below) which is a slice of
    this filtered to what one agent should see.
    """
    room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
    if not room:
        return {"success": False, "error": f"room {room_id} not found"}
    if room.room_format != "forum":
        return {
            "success": False,
            "error": f"room {room_id} is room_format={room.room_format!r}; this surface only handles 'forum'",
        }

    threads = (
        db.query(RoomThread)
        .filter(RoomThread.room_id == room_id)
        .order_by(RoomThread.last_post_at.desc())
        .limit(50)
        .all()
    )
    memberships = db.query(RoomMembership).filter(RoomMembership.room_id == room_id).all()
    artifacts = (
        db.query(RoomArtifact)
        .filter(RoomArtifact.room_id == room_id)
        .order_by(RoomArtifact.updated_at.desc())
        .all()
    )

    return {
        "success": True,
        "room": {
            "id": room.id,
            "slug": room.slug,
            "display_name": room.display_name,
            "owner_ecosystem_id": room.owner_ecosystem_id,
            "scope": room.scope,
            "room_format": room.room_format,
            "subject": room.subject,
            "target_artifact_description": room.target_artifact_description,
            "open_questions": room.open_questions or [],
            "active_speaker_cap": room.active_speaker_cap,
            "termination_policy": room.termination_policy or {},
            "terminated_at": room.terminated_at.isoformat() if room.terminated_at else None,
        },
        "memberships": [
            {
                "agent_id": m.agent_id,
                "role": m.role,
                "is_active_speaker": m.is_active_speaker,
                "available_tools": m.available_tools,
                "joined_at": m.joined_at.isoformat() if m.joined_at else None,
                "last_active_at": m.last_active_at.isoformat() if m.last_active_at else None,
            }
            for m in memberships
        ],
        "threads": [
            {
                "id": t.id,
                "title": t.title,
                "status": t.status,
                "addresses_question": t.addresses_question,
                "opener_agent_id": t.opener_agent_id,
                "root_post_id": t.root_post_id,
                "post_count": db.query(RoomPost).filter(RoomPost.thread_id == t.id).count(),
                "last_post_at": t.last_post_at.isoformat() if t.last_post_at else None,
            }
            for t in threads
        ],
        "artifacts": [
            {
                "id": a.id,
                "status": a.status,
                "content_format": a.content_format,
                "proposer_agent_id": a.proposer_agent_id,
                "finalized_at": a.finalized_at.isoformat() if a.finalized_at else None,
                "content_preview": {k: a.content.get(k) for k in list((a.content or {}).keys())[:5]},
            }
            for a in artifacts
        ],
    }


def get_projected_state_for_agent(
    db: Session,
    *,
    room_id: int,
    agent_id: int,
    recent_posts_limit: int = 10,
) -> Dict[str, Any]:
    """Slice of room state tailored to one agent's prompt context.

    This is the "context engineering" hook: an agent's prompt
    shouldn't get the full transcript (that's what fuels motif
    loops); it should get the room's subject, target_artifact, open
    questions, its own membership/role/tool surface, and a small
    window of *recent* posts — those it hasn't already seen,
    prioritising posts in threads it's already participating in
    plus high-scoring posts.
    """
    room = db.query(SocialRoom).filter(SocialRoom.id == room_id).first()
    if not room or room.room_format != "forum":
        return {"success": False, "error": f"room {room_id} not a forum room"}

    membership = _get_membership(db, room_id, agent_id)
    if membership is None:
        return {"success": False, "error": f"agent {agent_id} not subscribed to room {room_id}"}

    # Threads this agent has posted in
    own_threads = (
        db.query(RoomPost.thread_id)
        .filter(RoomPost.author_agent_id == agent_id)
        .distinct()
        .all()
    )
    own_thread_ids = {t[0] for t in own_threads}

    # Recent posts in the room — capped, prioritising recent
    recent_posts = (
        db.query(RoomPost)
        .join(RoomThread, RoomThread.id == RoomPost.thread_id)
        .filter(RoomThread.room_id == room_id)
        .order_by(RoomPost.created_at.desc())
        .limit(recent_posts_limit)
        .all()
    )

    # Active artifact (most recently updated non-rejected)
    active_artifact = (
        db.query(RoomArtifact)
        .filter(RoomArtifact.room_id == room_id, RoomArtifact.status != "rejected")
        .order_by(RoomArtifact.updated_at.desc())
        .first()
    )

    return {
        "success": True,
        "room": {
            "id": room.id,
            "subject": room.subject,
            "target_artifact_description": room.target_artifact_description,
            "open_questions": room.open_questions or [],
            "terminated_at": room.terminated_at.isoformat() if room.terminated_at else None,
        },
        "your_membership": {
            "role": membership.role,
            "is_active_speaker": membership.is_active_speaker,
            "available_tools": membership.available_tools,
        },
        "active_artifact": (
            {
                "id": active_artifact.id,
                "status": active_artifact.status,
                "content_format": active_artifact.content_format,
                "is_yours": active_artifact.proposer_agent_id == agent_id,
            }
            if active_artifact
            else None
        ),
        "recent_posts": [
            {
                "post_id": p.id,
                "thread_id": p.thread_id,
                "author_agent_id": p.author_agent_id,
                "is_yours": p.author_agent_id == agent_id,
                "in_your_thread": p.thread_id in own_thread_ids,
                "reply_to_post_id": p.reply_to_post_id,
                "score": p.score,
                "content": p.content,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in reversed(recent_posts)  # oldest-first for chronological prompt context
        ],
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_membership(db: Session, room_id: int, agent_id: int) -> Optional[RoomMembership]:
    return (
        db.query(RoomMembership)
        .filter(RoomMembership.room_id == room_id, RoomMembership.agent_id == agent_id)
        .first()
    )


# ---------------------------------------------------------------------------
# Memory writeback
# ---------------------------------------------------------------------------
#
# Every successful forum-room action records a short memory for the
# acting agent: "I posted X in room Y", "I voted +1 on post Z", "I
# proposed artifact A". This is operational continuity, not strategic
# context — the categories ``room_participation`` and ``room_artifact``
# (modules/memory_categories.py) are tuned for that role: low / medium
# importance, no TTL, no verification, fast-path embed.
#
# Without this, the only thing standing between an agent and SPASM-style
# verbatim re-issue across consecutive room runs is the echo guard's
# similarity check on the prior post. The memory gives the agent a way
# to *know* it has acted, so the prompt builder can include "you
# already said / voted X" context rather than just relying on the
# post-pre-publish guard to catch it after the fact.
#
# Best-effort: write failures are logged and swallowed. The cost of a
# missing memory writeback is one cycle of weaker continuity for that
# agent; the cost of failing the whole room action would be far worse.


def _emit_room_event(
    db: Session,
    *,
    room_id: int,
    event_type: str,
    payload: Dict[str, Any],
    target_agent_id: Optional[int] = None,
    room_post_id: Optional[int] = None,
    room_thread_id: Optional[int] = None,
    room_artifact_id: Optional[int] = None,
) -> None:
    """Append a forum-room event to the social_room_events queue.

    The queue is processed by the existing ``process_social_events``
    Celery task on its 1-minute beat tick — the forum events use
    the same table as chat events, distinguished by the ``room.``
    event_type prefix. Conversation_id stays NULL for forum events;
    the CHECK constraint requires room_id instead.

    Per-active-speaker fanout (the ``room.post.created`` case) lives
    at the call site — the caller passes ``target_agent_id`` for each
    speaker it wants notified. That keeps the dispatch logic in the
    service layer where membership + visibility decisions naturally
    live, and lets the processor stay event-shaped.

    Best-effort: a failure to queue an event must NEVER fail the
    underlying room action. The CHECK constraint, FK validation and
    INSERT itself could all theoretically fail; we log and continue.
    The room's state is already committed by the time we get here —
    callers ARE expected to call this AFTER their own commit so the
    event queue doesn't carry references to rows that the rollback
    just took away.
    """
    try:
        event = SocialRoomEvent(
            conversation_id=None,           # forum-room shape — no chat conversation
            room_id=room_id,
            event_type=event_type,
            target_agent_id=target_agent_id,
            room_post_id=room_post_id,
            room_thread_id=room_thread_id,
            room_artifact_id=room_artifact_id,
            payload=payload or {},
            status="pending",
        )
        db.add(event)
        db.commit()
    except Exception as exc:  # noqa: BLE001 — best-effort by contract
        logger.warning(
            "[ROOMS_EVENT] failed to queue %s for room %d (%s): %s",
            event_type, room_id, type(exc).__name__, exc,
        )
        try:
            db.rollback()
        except Exception:
            pass


def _active_speakers_for_fanout(
    db: Session,
    *,
    room_id: int,
    exclude_agent_id: Optional[int],
) -> List[int]:
    """Look up the active speakers in a room for per-member event fanout.

    ``exclude_agent_id`` is the actor (the agent who just posted /
    proposed / etc.) — they don't need to react to their own action.
    Lurkers are excluded because they can't post in response, so
    triggering a wake-up would burn LLM cycles for no possible action.
    """
    rows = (
        db.query(RoomMembership.agent_id)
        .filter(
            RoomMembership.room_id == room_id,
            RoomMembership.is_active_speaker.is_(True),
        )
        .all()
    )
    return [int(r[0]) for r in rows if r[0] is not None and r[0] != exclude_agent_id]


def _record_room_action_memory(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    agent_id: int,
    category: str,
    content: str,
    importance: Optional[float] = None,
    room_id: Optional[int] = None,
) -> None:
    """Best-effort writeback to ``agent_memories`` for a room action.

    Writes via ``get_memory_provider`` so the standard write classifier,
    cache invalidation and embedding-backfill pipeline all apply. The
    write is wrapped in a broad ``except`` because:

      - room actions must succeed even when the memory provider is
        degraded (mirrors the room echo-guard's fail-open behaviour);
      - in seeded smoke / unit test contexts the memory tables may be
        empty / RLS-bound to a different tenant — failures there should
        not break room tests;
      - the read side falls back gracefully when a memory is missing.

    No-ops when ``ecosystem_id`` is unknown — without a tenant we can't
    write to the multi-tenant memory store.
    """
    if not ecosystem_id:
        return
    try:
        import uuid as _uuid

        from modules.providers.memory import get_memory_provider
        from modules.memory_categories import get_category_config

        store = get_memory_provider(db, ecosystem_id)
        cfg = get_category_config(category)
        effective_importance = importance if importance is not None else cfg.default_importance

        namespace = (ecosystem_id, "agent", agent_id, category)
        memory_id = str(_uuid.uuid4())
        value = {
            "text": content,
            "importance": effective_importance,
            "saved_at": datetime.now(timezone.utc).isoformat(),
        }

        # Fast-path (defer_embedding=True) — these memories aren't on the
        # synchronous read path; the embedding backfill task picks them
        # up within ~30s. Identical contract to the memory MCP server's
        # fast-path branch.
        store.put(
            namespace,
            memory_id,
            value,
            defer_embedding=True,
            about_entity_type="social_room",
            about_entity_id=room_id,
        )
    except Exception as exc:  # noqa: BLE001 — best-effort by design
        logger.debug(
            "[ROOM_MEMORY_WRITEBACK] skipped for agent=%s category=%s: %s",
            agent_id, category, exc,
        )
