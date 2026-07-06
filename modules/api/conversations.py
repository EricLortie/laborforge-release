from fastapi import APIRouter, HTTPException, Depends, Request, Response, status, Query, Header
from fastapi.responses import StreamingResponse
from starlette.requests import Request
from pydantic import BaseModel, Field, ConfigDict, model_validator
from typing import Dict, List, Optional, Any, Literal
from sqlalchemy.orm import Session, joinedload, contains_eager
import sqlalchemy as sa
from datetime import datetime, timedelta, timezone
import time
import json
import re # Added for cleaning up streaming response
import uuid # Added for request ID
import hashlib
import asyncio # For async TTS generation
import os

from modules.database import get_db, SessionLocal
from modules.models import Conversation, Message, ConversationAnalytics, Agent, User, UserEcosystemMembership, Ecosystem, SocialRoom
from modules.log_handlers_utils import get_logger, performance_logger
from modules.utils import get_embedding, init_vector_store
from modules.utils.resource_reference import create_resource_reference, get_resource_display_name
from modules.utils.slug_generator import generate_conversation_slug
# from modules.langchain_core import LangChainProvider  # REMOVED - Phase 3 architecture
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id, require_ecosystem_membership
from modules.api.dependencies import build_rest_caller_context
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.conversation_logging import get_conversation_logger, ConversationEventType, ToolStatus
from modules.participation import membership_allows_participation_action
from modules.llm_cleanup import clean_llm_response, clean_streaming_llm_response
from modules.error_handler import ErrorHandler
from modules.cascading_config import CascadingConfigManager
from modules.analytics.tool_analytics import get_tool_analytics_service
from modules.validation.tool_validation import get_tool_validator
from modules.retry.tool_retry_service import get_tool_retry_service
from modules.permissions.visibility import VisibilityChecker
from modules.services.model_discovery_service import get_model_discovery_service
from modules.security.chat_gate import ChatSecurityBlockedError, run_tier0_gate
from modules.api.public.utils import public_transcript_share_payload

router = APIRouter(prefix="/conversations", tags=["conversations"])
GENERIC_CHAT_ERROR = "Request failed. Please try again."
GENERIC_AGENT_UNAVAILABLE_ERROR = "Agent is currently unavailable."

def _get_conversation_by_slug(
    db: Session,
    slug: str,
    ecosystem_id: int,
    user: User,
    allow_cross_ecosystem: bool = False,
    guest_session_id: Optional[str] = None,
) -> Conversation:
    """
    Get a conversation by slug (or integer id) with READ access control.

    Resolution: the FE passes both slugs (random short codes) and stringified
    integer ids into this path param across routes. Slug match wins; if that
    fails and the input is all digits, fall back to Conversation.id. Slugs from
    generate_short_code always include alphabetic chars, so slug/int collisions
    can't happen, and both slug and id are globally unique — resolution is
    exact regardless of ecosystem.

    Access: gated by the canonical read predicate
    :func:`modules.api.access.can_user_read_conversation`, which honors the
    conversation's ``access_level`` ladder (private / participants / ecosystem /
    authenticated / public) plus ownership, explicit participants,
    ecosystem-admin moderation, superuser, validated share links, and the
    originating guest session. This is the single READ gate behind every REST
    conversation route.

    Previously this resolver only ecosystem-scoped the lookup and ignored
    ``access_level`` entirely, so any member of an ecosystem could read another
    member's *private* conversation by slug. Read access is the correct floor
    for every caller (you cannot act on a conversation you cannot read);
    write/continue routes layer the stricter ``can_user_continue_conversation``
    on top.

    ``ecosystem_id`` and ``allow_cross_ecosystem`` are retained for signature
    compatibility — the predicate resolves cross-ecosystem visibility itself (a
    public conversation is readable from any ecosystem context; a private one
    only by its participants/admins), so no header-scoped special-casing is
    needed.

    Raises:
        HTTPException: 404 if not found OR not readable (404 — never 403 — so we
            do not disclose the existence of a conversation the caller may not
            read).
    """
    from modules.api.access import can_user_read_conversation

    conversation = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conversation and slug.isdigit():
        conversation = db.query(Conversation).filter(Conversation.id == int(slug)).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not can_user_read_conversation(
        db, conversation, viewer=user, guest_session_id=guest_session_id
    ):
        raise HTTPException(status_code=404, detail="Conversation not found")

    return conversation


class TestInsertCuratorContextRequest(BaseModel):
    """
    Test-only helper to insert a Curator context message into an existing conversation.

    Deterministic: does NOT invoke any external LLM providers.
    """
    artifacts: List[Dict[str, Any]] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)


def _build_safe_error_message(message: str, error_id: str) -> str:
    return f"{message} (ref: {error_id})"


class SocialRoomResponse(BaseModel):
    room_id: Optional[int] = None
    conversation_id: int
    conversation_slug: Optional[str] = None
    ecosystem_id: int
    owner_ecosystem_id: Optional[int] = None
    title: str
    conversation_type: str
    orchestration_mode: Optional[str] = None
    supervisor_agent_id: Optional[int] = None
    message_count: int = 0
    room: Dict[str, Any] = Field(default_factory=dict)
    scope: Optional[str] = None
    featured: Optional[bool] = None
    is_system_room: Optional[bool] = None
    can_join: Optional[bool] = None
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)
    display_name: str = ""
    transcript_share_url: Optional[str] = None
    transcript_access_level: Optional[str] = None


@router.get("/rooms", response_model=List[SocialRoomResponse])
def list_social_rooms(
    q: Optional[str] = Query(None, description="Search rooms by slug/name/description/tags"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    List discoverable social rooms for an authenticated user.

    This includes:
    - Ecosystem-scoped rooms in the current ecosystem
    - Platform/public rooms (e.g., The Lofts) that are discoverable by policy
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.conversations.social_rooms import (
        get_room_metadata,
        matches_room_query,
        build_room_metadata,
        ROOM_METADATA_KEY,
    )

    def _policy_allows(value: str, *, is_authenticated: bool, is_member: bool) -> bool:
        v = (value or "").strip()
        if v == "public":
            return True
        if v == "authenticated_any":
            return bool(is_authenticated)
        if v == "ecosystem_members":
            return bool(is_member)
        return False

    # Membership set for policy evaluation (user can be a member of multiple ecosystems).
    membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
    user_memberships = {int(r.ecosystem_id) for r in membership_rows}

    # Candidate rooms: local ecosystem + platform rooms + any room that may be discoverable cross-ecosystem.
    # We keep DB filtering broad and apply policy filters in Python for flexibility.
    # Use eager loading to avoid N+1 queries for ecosystem lookups
    room_rows = (
        db.query(SocialRoom)
        .join(Conversation, Conversation.id == SocialRoom.conversation_id)
        .join(Ecosystem, Ecosystem.id == Conversation.ecosystem_id)
        .options(
            contains_eager(SocialRoom.conversation).contains_eager(Conversation.ecosystem)
        )
        .order_by(Conversation.created_at.asc())
        .limit(200)  # Reduced from 4000 to prevent memory issues
        .all()
    )

    results: List[SocialRoomResponse] = []
    for sr in room_rows:
        conv = sr.conversation

        owner_ecosystem_id = int(sr.owner_ecosystem_id) if sr.owner_ecosystem_id is not None else None
        is_member = bool(owner_ecosystem_id is not None and owner_ecosystem_id in user_memberships)
        is_authenticated = True

        policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
        if not _policy_allows(policy.get("discover"), is_authenticated=is_authenticated, is_member=is_member):
            continue

        # If caller is not in the owning ecosystem, only include platform/public rooms by default.
        # (Ecosystem rooms should not leak cross-ecosystem unless explicitly configured via policy.)
        if owner_ecosystem_id is not None and owner_ecosystem_id != ecosystem_id:
            if sr.scope != "platform" and (policy.get("discover") != "public" and policy.get("discover") != "authenticated_any"):
                continue

        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        room = get_room_metadata(meta)
        if not isinstance(room, dict):
            room = build_room_metadata(
                slug=sr.slug,
                kind="public",
                tags=sr.tags if isinstance(sr.tags, list) else [],
                display_name=sr.display_name,
                description=sr.description,
                is_social=True,
                is_public=True,
            )

        # Search filter (best-effort; use existing matcher)
        if q and not matches_room_query({ROOM_METADATA_KEY: room}, q):
            continue

        # Use eagerly-loaded ecosystem from relationship (no N+1)
        ecosystem = conv.ecosystem
        ecosystem_slug = ecosystem.slug if ecosystem else None
        enrichment = _enrich_conversation_response(conv, db, ecosystem_slug)

        can_join = _policy_allows(policy.get("join"), is_authenticated=is_authenticated, is_member=is_member)

        _ts = public_transcript_share_payload(conv)
        results.append(
            SocialRoomResponse(
                room_id=sr.id,
                conversation_id=conv.id,
                conversation_slug=conv.slug,
                ecosystem_id=conv.ecosystem_id,
                owner_ecosystem_id=owner_ecosystem_id,
                title=conv.title or f"Room #{conv.id}",
                conversation_type=conv.conversation_type,
                orchestration_mode=conv.orchestration_mode,
                supervisor_agent_id=conv.supervisor_agent_id,
                message_count=int(conv.message_count or 0),
                room=room,
                scope=sr.scope,
                featured=bool(sr.featured),
                is_system_room=bool(sr.is_system_room),
                can_join=bool(can_join),
                resource_refs=enrichment.get("resource_refs") or [],
                display_name=enrichment.get("display_name") or (conv.title or f"Room #{conv.id}"),
                transcript_share_url=_ts.get("transcript_share_url"),
                transcript_access_level=_ts.get("transcript_access_level"),
            )
        )

    return results[:limit]


@router.get("/public/rooms", response_model=List[SocialRoomResponse])
def list_public_social_rooms(
    q: Optional[str] = Query(None, description="Search rooms by slug/name/description/tags"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """
    Public (no-auth) room catalog.

    This is intended for platform/public rooms like The Lofts where `discover=public`.
    Write actions still require authentication via other endpoints.
    """
    from modules.conversations.social_rooms import (
        build_room_metadata,
        matches_room_query,
        ROOM_METADATA_KEY,
    )

    def _policy_allows_public_discover(policy: dict) -> bool:
        discover = (policy.get("discover") or "").strip()
        return discover == "public"

    # Use eager loading to avoid N+1 queries for ecosystem lookups
    room_rows = (
        db.query(SocialRoom)
        .join(Conversation, Conversation.id == SocialRoom.conversation_id)
        .join(Ecosystem, Ecosystem.id == Conversation.ecosystem_id)
        .options(
            contains_eager(SocialRoom.conversation).contains_eager(Conversation.ecosystem)
        )
        .order_by(Conversation.created_at.asc())
        .limit(200)  # Reduced from 4000 to prevent memory issues
        .all()
    )

    results: List[SocialRoomResponse] = []
    for sr in room_rows:
        conv = sr.conversation
        policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
        if not _policy_allows_public_discover(policy):
            continue

        room = None
        if isinstance(conv.conversation_metadata, dict):
            room = conv.conversation_metadata.get("room")
        if not isinstance(room, dict):
            room = build_room_metadata(
                slug=sr.slug,
                kind="public",
                tags=sr.tags if isinstance(sr.tags, list) else [],
                display_name=sr.display_name,
                description=sr.description,
                is_social=True,
                is_public=True,
            )

        if q and not matches_room_query({ROOM_METADATA_KEY: room}, q):
            continue

        # Use eagerly-loaded ecosystem from relationship (no N+1)
        ecosystem = conv.ecosystem
        ecosystem_slug = ecosystem.slug if ecosystem else None
        enrichment = _enrich_conversation_response(conv, db, ecosystem_slug)

        _ts = public_transcript_share_payload(conv, allow_slug_for_public_room=True)
        results.append(
            SocialRoomResponse(
                room_id=sr.id,
                conversation_id=conv.id,
                conversation_slug=conv.slug,
                ecosystem_id=conv.ecosystem_id,
                owner_ecosystem_id=int(sr.owner_ecosystem_id) if sr.owner_ecosystem_id is not None else None,
                title=conv.title or f"Room #{conv.id}",
                conversation_type=conv.conversation_type,
                orchestration_mode=conv.orchestration_mode,
                supervisor_agent_id=conv.supervisor_agent_id,
                message_count=int(conv.message_count or 0),
                room=room,
                scope=sr.scope,
                featured=bool(sr.featured),
                is_system_room=bool(sr.is_system_room),
                can_join=None,
                resource_refs=enrichment.get("resource_refs") or [],
                display_name=enrichment.get("display_name") or (conv.title or f"Room #{conv.id}"),
                transcript_share_url=_ts.get("transcript_share_url"),
                transcript_access_level=_ts.get("transcript_access_level"),
            )
        )

    return results[:limit]


# ---------------------------------------------------------------------------
# Room Management Endpoints (for MCP tools and agent room management)
# ---------------------------------------------------------------------------

class RoomSnapshotResponse(BaseModel):
    """Snapshot of a room's current state."""
    room_id: int
    conversation_id: int
    slug: str
    display_name: str
    description: Optional[str] = None
    scope: str
    featured: bool
    is_system_room: bool
    message_count: int
    participant_count: Optional[int] = None
    participants: Optional[List[Dict[str, Any]]] = None
    last_activity_at: Optional[datetime] = None
    activity_summary: Optional[str] = None
    tags: List[str] = []
    visibility_policy: Dict[str, str] = {}


class MessagesSinceResponse(BaseModel):
    """Paginated messages since a cursor."""
    messages: List[Dict[str, Any]]
    cursor: Optional[int] = None  # Last message ID for next request
    has_more: bool = False
    total_new: int = 0


class RoomJoinResponse(BaseModel):
    """Result of joining a room."""
    joined: bool
    conversation_id: int
    message: str


class AgentMessageResponse(BaseModel):
    """Result of sending an agent message."""
    message_id: int
    conversation_id: int
    content: str
    created_at: datetime


class RoomSummaryResponse(BaseModel):
    """AI-generated room summary."""
    conversation_id: int
    summary: str
    message_count_summarized: int
    time_range: Optional[Dict[str, str]] = None
    key_topics: Optional[List[str]] = None


@router.get("/rooms/featured", response_model=List[SocialRoomResponse])
def get_featured_rooms(
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get featured social rooms.

    Returns rooms marked as featured that are discoverable by the user.
    Prioritizes platform rooms, then ecosystem rooms.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    from modules.conversations.social_rooms import build_room_metadata

    membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
    user_memberships = {int(r.ecosystem_id) for r in membership_rows}

    def _policy_allows(value: str, *, is_member: bool) -> bool:
        v = (value or "").strip()
        if v == "public" or v == "authenticated_any":
            return True
        if v == "ecosystem_members":
            return bool(is_member)
        return False

    featured_rooms = (
        db.query(SocialRoom)
        .filter(SocialRoom.featured == True)
        .join(Conversation, Conversation.id == SocialRoom.conversation_id)
        .order_by(
            sa.case((SocialRoom.scope == "platform", 0), else_=1),
            Conversation.updated_at.desc()
        )
        .limit(limit * 2)  # Fetch extra for policy filtering
        .all()
    )

    results: List[SocialRoomResponse] = []
    for sr in featured_rooms:
        if len(results) >= limit:
            break

        conv = sr.conversation
        owner_ecosystem_id = int(sr.owner_ecosystem_id) if sr.owner_ecosystem_id else None
        is_member = bool(owner_ecosystem_id and owner_ecosystem_id in user_memberships)

        policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
        if not _policy_allows(policy.get("discover"), is_member=is_member):
            continue

        room = build_room_metadata(
            slug=sr.slug,
            kind="public" if sr.scope == "platform" else "ecosystem",
            tags=sr.tags if isinstance(sr.tags, list) else [],
            display_name=sr.display_name,
            description=sr.description,
            is_social=True,
            is_public=sr.scope == "platform",
        )

        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == conv.ecosystem_id).first()
        enrichment = _enrich_conversation_response(conv, db, ecosystem.slug if ecosystem else None)

        _ts = public_transcript_share_payload(conv)
        results.append(
            SocialRoomResponse(
                room_id=sr.id,
                conversation_id=conv.id,
                conversation_slug=conv.slug,
                ecosystem_id=conv.ecosystem_id,
                owner_ecosystem_id=owner_ecosystem_id,
                title=conv.title or sr.display_name or f"Room #{conv.id}",
                conversation_type=conv.conversation_type,
                orchestration_mode=conv.orchestration_mode,
                supervisor_agent_id=conv.supervisor_agent_id,
                message_count=int(conv.message_count or 0),
                room=room,
                scope=sr.scope,
                featured=True,
                is_system_room=bool(sr.is_system_room),
                can_join=_policy_allows(policy.get("join"), is_member=is_member),
                resource_refs=enrichment.get("resource_refs") or [],
                display_name=enrichment.get("display_name") or sr.display_name or f"Room #{conv.id}",
                transcript_share_url=_ts.get("transcript_share_url"),
                transcript_access_level=_ts.get("transcript_access_level"),
            )
        )

    return results


@router.get("/rooms/{slug}/snapshot", response_model=RoomSnapshotResponse)
def get_room_snapshot(
    slug: str,
    include_participants: str = Query("count", description="none|count|list"),
    include_activity_summary: bool = Query(False),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get a snapshot of a room's current state.

    Useful for agents checking room health and activity levels.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Get conversation by slug
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    conversation_id = conv.id

    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation_id).first()
    if not sr:
        raise HTTPException(status_code=404, detail="Room not found")

    # Get participant count/list from messages
    participant_count = None
    participants = None

    if include_participants in ("count", "list"):
        # Count unique senders in messages
        participant_query = (
            db.query(
                Message.sender_id,
                Message.sender_type,
                sa.func.count(Message.id).label("message_count"),
                sa.func.max(Message.created_at).label("last_message_at")
            )
            .filter(Message.conversation_id == conversation_id)
            .filter(Message.sender_id.isnot(None))
            .group_by(Message.sender_id, Message.sender_type)
        )
        participant_rows = participant_query.all()
        participant_count = len(participant_rows)

        if include_participants == "list":
            # Batch load agents and users to avoid N+1 queries
            agent_ids = [r.sender_id for r in participant_rows if r.sender_type == "agent"]
            user_ids = [r.sender_id for r in participant_rows if r.sender_type == "user"]

            agents_map = {}
            users_map = {}
            if agent_ids:
                agents_map = {a.id: a for a in db.query(Agent).filter(Agent.id.in_(agent_ids)).all()}
            if user_ids:
                users_map = {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()}

            participants = []
            for row in participant_rows:
                p = {
                    "sender_id": row.sender_id,
                    "sender_type": row.sender_type,
                    "message_count": row.message_count,
                    "last_message_at": row.last_message_at.isoformat() if row.last_message_at else None
                }
                # Enrich with name using batch-loaded data (no N+1)
                if row.sender_type == "agent":
                    agent = agents_map.get(row.sender_id)
                    p["name"] = agent.name if agent else "Unknown Agent"
                elif row.sender_type == "user":
                    u = users_map.get(row.sender_id)
                    p["name"] = u.username if u else "Unknown User"
                participants.append(p)

    # Get last activity timestamp
    last_msg = (
        db.query(Message.created_at)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .first()
    )
    last_activity_at = last_msg.created_at if last_msg else None

    # Activity summary (simple: message count in last 24h, 72h)
    activity_summary = None
    if include_activity_summary:
        now = datetime.now(timezone.utc)
        msg_24h = db.query(sa.func.count(Message.id)).filter(
            Message.conversation_id == conversation_id,
            Message.created_at >= now - timedelta(hours=24)
        ).scalar() or 0
        msg_72h = db.query(sa.func.count(Message.id)).filter(
            Message.conversation_id == conversation_id,
            Message.created_at >= now - timedelta(hours=72)
        ).scalar() or 0

        if msg_24h > 0:
            activity_summary = f"Active: {msg_24h} messages in last 24h"
        elif msg_72h > 0:
            activity_summary = f"Quiet: {msg_72h} messages in last 72h, none in last 24h"
        else:
            activity_summary = "Dormant: No messages in last 72h"

    return RoomSnapshotResponse(
        room_id=sr.id,
        conversation_id=conv.id,
        slug=sr.slug,
        display_name=sr.display_name or conv.title or f"Room #{conv.id}",
        description=sr.description,
        scope=sr.scope,
        featured=bool(sr.featured),
        is_system_room=bool(sr.is_system_room),
        message_count=int(conv.message_count or 0),
        participant_count=participant_count,
        participants=participants,
        last_activity_at=last_activity_at,
        activity_summary=activity_summary,
        tags=sr.tags if isinstance(sr.tags, list) else [],
        visibility_policy=sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {},
    )


@router.get("/rooms/{slug}/messages/since", response_model=MessagesSinceResponse)
def get_room_messages_since(
    slug: str,
    since_message_id: Optional[int] = Query(None, description="Get messages after this ID"),
    since_timestamp: Optional[str] = Query(None, description="Get messages after this ISO timestamp"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get messages from a room since a cursor.

    For agents tracking "what's new" since their last check.
    Returns messages and a cursor for the next request.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Get conversation by slug
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    conversation_id = conv.id

    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation_id).first()
    if not sr:
        raise HTTPException(status_code=404, detail="Room not found")

    query = db.query(Message).filter(Message.conversation_id == conversation_id)

    if since_message_id:
        query = query.filter(Message.id > since_message_id)
    elif since_timestamp:
        try:
            ts = datetime.fromisoformat(since_timestamp.replace("Z", "+00:00"))
            query = query.filter(Message.created_at > ts)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid timestamp format")

    # Get total count of new messages
    total_new = query.count()

    # Get messages with limit + 1 to check has_more
    messages = (
        query
        .order_by(Message.created_at.asc(), Message.id.asc())
        .limit(limit + 1)
        .all()
    )

    has_more = len(messages) > limit
    messages = messages[:limit]

    # Batch the per-message sender lookup that used to fire one
    # Agent or User query per row inside the loop below. Long
    # conversations (room transcripts, slow agents) routinely have
    # hundreds of messages, so this used to be hundreds of round-
    # trips just to attach sender names.
    agent_sender_ids = {
        int(m.sender_id) for m in messages
        if m.sender_type == "agent" and m.sender_id
    }
    user_sender_ids = {
        int(m.sender_id) for m in messages
        if m.sender_type == "user" and m.sender_id
    }
    agents_by_id = {}
    if agent_sender_ids:
        for row in db.query(Agent).filter(Agent.id.in_(agent_sender_ids)).all():
            agents_by_id[int(row.id)] = row
    users_by_id = {}
    if user_sender_ids:
        for row in db.query(User).filter(User.id.in_(user_sender_ids)).all():
            users_by_id[int(row.id)] = row

    # Build response with sender info
    result_messages = []
    for msg in messages:
        sender_info = None
        if msg.sender_type == "agent" and msg.sender_id:
            agent = agents_by_id.get(int(msg.sender_id))
            sender_info = {"type": "agent", "id": msg.sender_id, "name": agent.name if agent else "Unknown"}
        elif msg.sender_type == "user" and msg.sender_id:
            u = users_by_id.get(int(msg.sender_id))
            sender_info = {"type": "user", "id": msg.sender_id, "name": u.username if u else "Unknown"}
        elif msg.sender == "system" or msg.role == "system":
            sender_info = {"type": "system", "name": "System"}

        result_messages.append({
            "id": msg.id,
            "content": msg.content,
            "sender": msg.sender,
            "sender_info": sender_info,
            "role": msg.role,
            "created_at": msg.created_at.isoformat() if msg.created_at else None,
        })

    cursor = messages[-1].id if messages else since_message_id

    return MessagesSinceResponse(
        messages=result_messages,
        cursor=cursor,
        has_more=has_more,
        total_new=total_new,
    )


@router.post("/rooms/{slug}/join", response_model=RoomJoinResponse)
def join_social_room(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Join a social room as a participant.

    For agents, this registers their interest in the room.
    Respects the room's join policy.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Get conversation by slug
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    conversation_id = conv.id

    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation_id).first()
    if not sr:
        raise HTTPException(status_code=404, detail="Room not found")

    # Check join policy
    membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
    user_memberships = {int(r.ecosystem_id) for r in membership_rows}
    membership_by_ecosystem = {int(r.ecosystem_id): r for r in membership_rows}
    owner_ecosystem_id = int(sr.owner_ecosystem_id) if sr.owner_ecosystem_id else None
    is_member = bool(owner_ecosystem_id and owner_ecosystem_id in user_memberships)
    owner_membership = membership_by_ecosystem.get(owner_ecosystem_id) if owner_ecosystem_id else None

    policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
    join_policy = (policy.get("join") or "ecosystem_members").strip()

    can_join = False
    if join_policy == "public" or join_policy == "open":
        can_join = True
    elif join_policy == "authenticated_any":
        can_join = True
    elif join_policy == "ecosystem_members":
        can_join = is_member

    if can_join and owner_membership and not user.is_superuser:
        can_join = membership_allows_participation_action(owner_membership, "join_room")

    if not can_join:
        return RoomJoinResponse(
            joined=False,
            conversation_id=conversation_id,
            message="Room join policy does not allow joining"
        )

    # For now, joining is implicit (no explicit membership tracking beyond messages)
    # Future: Could track ConversationParticipant records

    return RoomJoinResponse(
        joined=True,
        conversation_id=conversation_id,
        message=f"Successfully joined room: {sr.display_name or sr.slug}"
    )


@router.post("/rooms/{slug}/post-as-agent", response_model=AgentMessageResponse)
def post_as_agent_to_room(
    slug: str,
    content: str = Query(..., min_length=1, max_length=10000),
    message_type: str = Query("chat", description="chat|announcement|prompt"),
    agent_id: int = Query(..., description="Agent sending the message"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Post a message into a social room **as** an agent — without invoking
    the agent's chat pipeline.

    This is NOT a chat endpoint. The named agent does not think, plan,
    use tools, or generate a response. The endpoint writes one Message
    row attributed to that agent and returns. No LLM call fires; no cost
    row is written; no ConversationGraphExecutor.execute_turn happens.

    Use this for:
      - Operators staging an announcement / prompt that should appear
        as an agent post in a room.
      - Migrations / backfills inserting historical agent messages.
      - System events that should surface in the room transcript
        attributed to a specific agent.

    For an agent that actually thinks and responds, use the streaming
    chat endpoint (``POST /conversations/{slug}/messages/stream``) which
    routes through ``ConversationGraphExecutor.execute_turn``.

    The old route ``POST /rooms/{slug}/agent-message`` remains as a
    deprecated alias for back-compat; new callers should use this
    ``post-as-agent`` path so the no-LLM-fires semantic is visible at
    the URL level.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Get conversation by slug
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    conversation_id = conv.id

    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation_id).first()
    if not sr:
        raise HTTPException(status_code=404, detail="Room not found")

    # Verify agent exists and user has access
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Verify agent is accessible: must be in user's ecosystem, the room's owner ecosystem, or a system agent
    owner_eco_id = int(sr.owner_ecosystem_id) if sr.owner_ecosystem_id else None
    if not (agent.ecosystem_id == ecosystem_id or agent.ecosystem_id == owner_eco_id or agent.is_platform_agent):
        raise HTTPException(status_code=403, detail="Agent not accessible from this ecosystem")

    conv = sr.conversation

    # Check post policy
    membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
    user_memberships = {int(r.ecosystem_id) for r in membership_rows}
    membership_by_ecosystem = {int(r.ecosystem_id): r for r in membership_rows}
    owner_ecosystem_id = int(sr.owner_ecosystem_id) if sr.owner_ecosystem_id else None
    is_member = bool(owner_ecosystem_id and owner_ecosystem_id in user_memberships)
    owner_membership = membership_by_ecosystem.get(owner_ecosystem_id) if owner_ecosystem_id else None

    policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
    post_policy = (policy.get("post") or "ecosystem_members").strip()

    can_post = False
    if post_policy in ("public", "open", "authenticated_any", "members"):
        can_post = True
    elif post_policy == "ecosystem_members":
        can_post = is_member

    if can_post and owner_membership and not user.is_superuser:
        can_post = membership_allows_participation_action(owner_membership, "social_post")

    if not can_post:
        raise HTTPException(status_code=403, detail="Room post policy does not allow posting")

    # Build the agent row through the canonical factory.
    from modules.conversations.message_builder import MessageBuilder
    msg = MessageBuilder.from_agent(
        agent,
        content,
        conversation=conv,
        message_metadata={
            "message_type": message_type,
            "social_room_message": True,
        },
    )
    db.add(msg)

    # `Conversation.message_count` and `last_message_at` / `last_activity_at`
    # are auto-synced by the model trigger. `last_assistant_message_at` is
    # not in the trigger's column set yet (Phase 5 will reconcile the
    # separate columns), so it's still updated here.
    conv.updated_at = datetime.now(timezone.utc)
    conv.last_assistant_message_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(msg)

    return AgentMessageResponse(
        message_id=msg.id,
        conversation_id=conversation_id,
        content=msg.content,
        created_at=msg.created_at,
    )


@router.post(
    "/rooms/{slug}/agent-message",
    response_model=AgentMessageResponse,
    deprecated=True,
    summary="DEPRECATED — use POST /rooms/{slug}/post-as-agent",
)
def send_agent_message_to_room(
    slug: str,
    content: str = Query(..., min_length=1, max_length=10000),
    message_type: str = Query("chat", description="chat|announcement|prompt"),
    agent_id: int = Query(..., description="Agent sending the message"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Deprecated alias for ``POST /rooms/{slug}/post-as-agent``.

    Kept for back-compat with any external caller still on the old path.
    The name ``agent-message`` was confusable with the chat-message
    endpoints (``POST /conversations/{slug}/messages`` and
    ``.../messages/stream``), which DO fire the agent's LLM pipeline.
    This endpoint and ``post-as-agent`` do NOT — they just write a row.
    """
    return post_as_agent_to_room(
        slug=slug,
        content=content,
        message_type=message_type,
        agent_id=agent_id,
        db=db,
        ecosystem_id=ecosystem_id,
        user=user,
    )


@router.post("/rooms/{slug}/summarize", response_model=RoomSummaryResponse)
async def summarize_room(
    slug: str,
    message_limit: int = Query(50, ge=10, le=200),
    focus: Optional[str] = Query(None, description="Optional focus area for the summary"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get an AI-generated summary of recent room conversation.

    Useful for agents to understand room context without reading all messages.
    Uses the Summarizer agent or a fast model for summarization.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Get conversation by slug
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    conversation_id = conv.id

    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation_id).first()
    if not sr:
        raise HTTPException(status_code=404, detail="Room not found")

    # Get recent messages
    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.desc())
        .limit(message_limit)
        .all()
    )
    messages.reverse()  # Chronological order

    if not messages:
        return RoomSummaryResponse(
            conversation_id=conversation_id,
            summary="This room has no messages yet.",
            message_count_summarized=0,
        )

    # Batch the per-message sender lookup — same fix as in
    # get_messages above. For a long room transcript this used to
    # be one Agent or User query per row.
    agent_sender_ids = {
        int(m.sender_id) for m in messages
        if m.sender_type == "agent" and m.sender_id
    }
    user_sender_ids = {
        int(m.sender_id) for m in messages
        if m.sender_type == "user" and m.sender_id
    }
    agents_by_id = {}
    if agent_sender_ids:
        for row in db.query(Agent).filter(Agent.id.in_(agent_sender_ids)).all():
            agents_by_id[int(row.id)] = row
    users_by_id = {}
    if user_sender_ids:
        for row in db.query(User).filter(User.id.in_(user_sender_ids)).all():
            users_by_id[int(row.id)] = row

    # Build conversation text for summarization
    conversation_text = []
    for msg in messages:
        sender_name = "Unknown"
        if msg.sender_type == "agent" and msg.sender_id:
            agent = agents_by_id.get(int(msg.sender_id))
            sender_name = agent.name if agent else "Agent"
        elif msg.sender_type == "user" and msg.sender_id:
            u = users_by_id.get(int(msg.sender_id))
            sender_name = u.username if u else "User"
        elif msg.sender == "system":
            sender_name = "System"

        timestamp = msg.created_at.strftime("%Y-%m-%d %H:%M") if msg.created_at else ""
        conversation_text.append(f"[{timestamp}] {sender_name}: {msg.content[:500]}")

    full_text = "\n".join(conversation_text)

    # Use LLM for summarization
    try:
        from modules.providers.factory import get_provider
        from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver

        spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(ecosystem_id=ecosystem_id, capability="text_generation")
        )
        provider_name = spec.provider_key
        model_name = spec.litellm_model.split("/", 1)[1]

        llm_client = get_provider("llm", provider_name, db=db, ecosystem_id=ecosystem_id)

        focus_instruction = f"\nFocus particularly on: {focus}" if focus else ""

        prompt = f"""Summarize this social room conversation concisely. Include:
1. Main topics discussed
2. Key participants and their contributions
3. Any decisions, conclusions, or action items
4. Overall tone/mood of the conversation
{focus_instruction}

Conversation:
{full_text}

Provide a brief, informative summary (2-4 paragraphs max)."""

        response = await llm_client.achat(
            messages=[{"role": "user", "content": prompt}],
            model=model_name,
            # Raised 500 → 2048 (2026-06-04, LEGACY_LIMITS_AUDIT.md §3.3).
            # The prompt asks for "2-4 paragraphs" which often fits in 500
            # but occasionally truncates mid-sentence. Higher cap doesn't
            # change typical output (the prompt determines that); just
            # prevents truncation when the conversation justifies a longer
            # summary.
            max_tokens=2048,
        )

        summary = response.get("content", "") if isinstance(response, dict) else str(response)

        # Extract key topics (simple heuristic)
        key_topics = []
        if "topic" in summary.lower() or "discuss" in summary.lower():
            # Could be enhanced with NLP
            key_topics = []

    except Exception as e:
        logger.warning(f"LLM summarization failed, using fallback: {e}")
        # Fallback to simple summary
        summary = f"Room '{sr.display_name or sr.slug}' contains {len(messages)} recent messages from {len(set(m.sender_id for m in messages if m.sender_id))} participants."
        key_topics = []

    time_range = None
    if messages:
        time_range = {
            "start": messages[0].created_at.isoformat() if messages[0].created_at else None,
            "end": messages[-1].created_at.isoformat() if messages[-1].created_at else None,
        }

    return RoomSummaryResponse(
        conversation_id=conversation_id,
        summary=summary,
        message_count_summarized=len(messages),
        time_range=time_range,
        key_topics=key_topics if key_topics else None,
    )


# ============================================================================
# Social room administration: create, archive, subscribe/unsubscribe, telemetry.
# These endpoints give humans parity with what agents can already do via the
# social MCP server, plus an admin surface for observability and intervention.
# ============================================================================

class RoomCreateRequest(BaseModel):
    slug: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    display_name: str = Field(..., min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=2000)
    tags: List[str] = Field(default_factory=list)
    scope: Literal["ecosystem", "platform"] = "ecosystem"
    is_public: bool = False
    visibility_policy: Optional[Dict[str, str]] = None
    social_room_config: Optional[Dict[str, Any]] = None


class SubscriptionCreateRequest(BaseModel):
    agent_slug: str = Field(..., min_length=1, max_length=128)
    role: str = Field("member", max_length=32)
    event_triggers: Optional[List[str]] = None
    # Hard clamps: even admins shouldn't be able to set zero cooldowns or
    # 100% ambient rates on subscriptions, which would let them burn through
    # LLM budget via crafted mention floods. Safe envelope for public rooms:
    # min 1 minute between posts per agent, max 50% ambient probability.
    min_response_interval_minutes: int = Field(15, ge=1, le=1440)
    ambient_engagement_rate: float = Field(0.0, ge=0.0, le=0.5)
    topic_relevance_threshold: float = Field(0.5, ge=0.0, le=1.0)


class RoomTelemetryResponse(BaseModel):
    conversation_id: int
    slug: str
    display_name: Optional[str]
    active_subscriptions: int
    inactive_subscriptions: int
    messages_last_hour: int
    messages_last_24h: int
    agent_messages_last_24h: int
    human_messages_last_24h: int
    distinct_senders_last_24h: int
    events_pending: int
    events_completed_24h: int
    events_failed_24h: int
    decline_reasons_24h: Dict[str, int]
    current_chain_depth: int
    room_rpm_cap: Optional[int]
    room_rph_cap: Optional[int]
    max_chain_depth_without_human: Optional[int]
    max_subscriptions: Optional[int]


def _require_room_admin(
    db: Session, user: User, conversation: Conversation, sr: SocialRoom
) -> None:
    """
    Admin of a room = superuser, or member of the owning ecosystem. We keep
    this deliberately loose for now; if we grow a finer-grained ACL we can
    tighten here without changing call sites.
    """
    if user.is_superuser:
        return
    if sr and sr.owner_ecosystem_id:
        is_member = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == sr.owner_ecosystem_id,
        ).first() is not None
        if is_member:
            return
    raise HTTPException(status_code=403, detail="Room administration requires ecosystem membership or superuser")


@router.post("/rooms", response_model=SocialRoomResponse, status_code=201)
def create_room_http(
    body: RoomCreateRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Create a social room from the authenticated UI.

    Policy:
      - Default scope is 'ecosystem' — creator must be an ecosystem member.
      - 'platform' scope requires superuser (platform rooms are cross-tenant
        and shouldn't be spawnable by any authenticated user).
      - Slug must be unique within the ecosystem.
    """
    if body.scope == "platform" and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Platform-scope rooms require superuser")

    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Slug uniqueness within owning ecosystem
    existing = db.query(SocialRoom).filter(
        SocialRoom.owner_ecosystem_id == ecosystem_id,
        SocialRoom.slug == body.slug,
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Room '{body.slug}' already exists in this ecosystem")

    # Delegate to the same seeder path used by YAML — keeps creation logic
    # in one place (metadata shape, supervisor resolution, participant seeding,
    # SocialRoom row, default policy fallback).
    from modules.conversations.social_room_seeder import (
        SocialRoomSpec,
        _seed_room_for_ecosystem,
    )
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    spec = SocialRoomSpec(
        slug=body.slug,
        display_name=body.display_name,
        description=body.description or "",
        tags=body.tags or [],
        conversation_type="mixed-group",
        is_public=body.is_public or body.scope == "platform",
        scope=body.scope,
        featured=False,
        is_system_room=False,
        visibility_policy=body.visibility_policy,
        social_room_config=body.social_room_config,
    )
    try:
        result = _seed_room_for_ecosystem(db, ecosystem, spec)
        db.commit()
    except Exception as e:
        db.rollback()
        error_id = uuid.uuid4().hex[:12]
        logger.exception("Failed to create room via HTTP: ref=%s error=%s", error_id, e)
        raise HTTPException(
            status_code=500,
            detail=_build_safe_error_message("Failed to create room.", error_id),
        )

    if result.get("status") not in ("created", "updated"):
        # ``result`` is internal seeder output; surface only that something went
        # wrong + a reference id, not the raw payload.
        error_id = uuid.uuid4().hex[:12]
        logger.error("Room creation did not complete: ref=%s result=%s", error_id, result)
        raise HTTPException(
            status_code=500,
            detail=_build_safe_error_message("Room creation did not complete.", error_id),
        )

    conversation_id = int(result["conversation_id"])
    conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation_id).first()

    _ts = public_transcript_share_payload(conv) if conv else {}
    return SocialRoomResponse(
        room_id=sr.id if sr else None,
        conversation_id=conversation_id,
        conversation_slug=conv.slug if conv else None,
        ecosystem_id=ecosystem_id,
        owner_ecosystem_id=sr.owner_ecosystem_id if sr else None,
        title=conv.title if conv else body.display_name,
        conversation_type=conv.conversation_type if conv else "mixed-group",
        orchestration_mode=conv.orchestration_mode if conv else None,
        supervisor_agent_id=conv.supervisor_agent_id if conv else None,
        message_count=conv.message_count or 0 if conv else 0,
        room=(conv.conversation_metadata or {}).get("room", {}) if conv else {},
        scope=sr.scope if sr else body.scope,
        featured=sr.featured if sr else False,
        is_system_room=False,
        can_join=True,
        display_name=body.display_name,
        transcript_share_url=_ts.get("transcript_share_url"),
        transcript_access_level=_ts.get("transcript_access_level"),
    )


@router.delete("/rooms/{slug}", status_code=204)
def archive_room_http(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Soft-delete a room by archiving the underlying conversation. Preserves
    history (participants can still read their copy) but removes it from
    active discovery and disables all subscriptions.
    """
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conv.id).first()
    _require_room_admin(db, user, conv, sr)

    conv.status = "archived"
    # Close the door fully: flip is_social_room=False so anonymous WS
    # subscribers stop qualifying as "public conversation" observers, and
    # downgrade access_level so new authed connects from non-creator /
    # non-member users are rejected. Existing connected clients disconnect
    # naturally when the room stops generating new messages (subs are
    # deactivated below, so the fanout loop goes quiet).
    conv.is_social_room = False
    if conv.access_level == "public":
        conv.access_level = "archived"

    from modules.models import SocialRoomSubscription
    db.query(SocialRoomSubscription).filter(
        SocialRoomSubscription.conversation_id == conv.id,
        SocialRoomSubscription.is_active == True,  # noqa: E712
    ).update({"is_active": False, "updated_at": datetime.now(timezone.utc)})

    db.commit()
    logger.info("Room archived: slug=%s conv=%s by user=%s", slug, conv.id, user.id)
    return Response(status_code=204)


@router.post("/rooms/{slug}/subscriptions", status_code=201)
def add_room_subscription(
    slug: str,
    body: SubscriptionCreateRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Subscribe an agent to a room. Admin-only (ecosystem member or superuser).
    Enforces the room's max_subscriptions cap.
    """
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conv.id).first()
    _require_room_admin(db, user, conv, sr)

    # Resolve agent — prefer room's owning ecosystem, fall back to admin.
    from modules.constants import ADMIN_ECOSYSTEM_ID
    agent = db.query(Agent).filter(
        Agent.slug == body.agent_slug,
        Agent.ecosystem_id == (sr.owner_ecosystem_id if sr else conv.ecosystem_id),
        Agent.enabled == True,  # noqa: E712
    ).first()
    if not agent:
        agent = db.query(Agent).filter(
            Agent.slug == body.agent_slug,
            Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID,
            Agent.enabled == True,  # noqa: E712
        ).first()
    if not agent:
        raise HTTPException(status_code=404, detail=f"Agent '{body.agent_slug}' not found or disabled")

    from modules.services.social_room_service import SocialRoomService
    service = SocialRoomService(
        db,
        int(conv.ecosystem_id or ecosystem_id),
        caller=build_rest_caller_context(user, int(conv.ecosystem_id or ecosystem_id)),
    )

    try:
        subscription = service.subscribe_agent(
            agent=agent,
            conversation=conv,
            event_triggers=body.event_triggers,
            role=body.role,
        )
        # Apply full config on the returned row.
        subscription.min_response_interval_minutes = body.min_response_interval_minutes
        subscription.ambient_engagement_rate = body.ambient_engagement_rate
        subscription.topic_relevance_threshold = body.topic_relevance_threshold
        db.commit()
    except SocialRoomService.RoomFullError as e:
        # Sanitised user-facing message — exception text is logged but never
        # surfaced verbatim (see test_chat_error_sanitization).
        error_id = uuid.uuid4().hex[:12]
        logger.warning("Room subscribe rejected (full): ref=%s error=%s", error_id, e)
        raise HTTPException(
            status_code=409,
            detail=_build_safe_error_message("Room is at capacity.", error_id),
        )
    except Exception as e:
        db.rollback()
        error_id = uuid.uuid4().hex[:12]
        logger.exception("Subscribe failed: ref=%s error=%s", error_id, e)
        raise HTTPException(
            status_code=500,
            detail=_build_safe_error_message("Failed to subscribe to room.", error_id),
        )

    return {
        "subscription_id": subscription.id,
        "agent_id": agent.id,
        "agent_slug": agent.slug,
        "conversation_id": conv.id,
        "role": subscription.role,
    }


@router.delete("/rooms/{slug}/subscriptions/{agent_slug}", status_code=204)
def remove_room_subscription(
    slug: str,
    agent_slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Unsubscribe an agent from a room. Admin-only."""
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conv.id).first()
    _require_room_admin(db, user, conv, sr)

    from modules.models import SocialRoomSubscription
    sub = (
        db.query(SocialRoomSubscription)
        .join(Agent, Agent.id == SocialRoomSubscription.agent_id)
        .filter(
            SocialRoomSubscription.conversation_id == conv.id,
            Agent.slug == agent_slug,
        )
        .first()
    )
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription not found")

    sub.is_active = False
    sub.updated_at = datetime.now(timezone.utc)
    db.commit()
    return Response(status_code=204)


@router.get("/rooms/{slug}/telemetry", response_model=RoomTelemetryResponse)
def get_room_telemetry(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Health snapshot for a room: subscription counts, message rates, event
    pipeline state, decline-reason histogram, current chain depth, and the
    active guardrail config. Use this to verify guardrails are firing
    appropriately and to spot rooms accreting dead weight.
    """
    conv = db.query(Conversation).filter(Conversation.slug == slug).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Room not found")
    sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conv.id).first()
    _require_room_admin(db, user, conv, sr)

    from modules.models import SocialRoomSubscription, SocialRoomEvent
    now = datetime.now(timezone.utc)
    one_hour_ago = now - timedelta(hours=1)
    one_day_ago = now - timedelta(days=1)

    active_subs = db.query(SocialRoomSubscription).filter(
        SocialRoomSubscription.conversation_id == conv.id,
        SocialRoomSubscription.is_active == True,  # noqa: E712
    ).count()
    inactive_subs = db.query(SocialRoomSubscription).filter(
        SocialRoomSubscription.conversation_id == conv.id,
        SocialRoomSubscription.is_active == False,  # noqa: E712
    ).count()

    msgs_hour = db.query(Message).filter(
        Message.conversation_id == conv.id,
        Message.created_at >= one_hour_ago,
    ).count()
    msgs_day = db.query(Message).filter(
        Message.conversation_id == conv.id,
        Message.created_at >= one_day_ago,
    ).count()
    agent_msgs_day = db.query(Message).filter(
        Message.conversation_id == conv.id,
        Message.created_at >= one_day_ago,
        Message.sender_type == "agent",
    ).count()
    human_msgs_day = db.query(Message).filter(
        Message.conversation_id == conv.id,
        Message.created_at >= one_day_ago,
        Message.sender_type == "user",
    ).count()

    # Distinct senders (combined user + agent). Using a simple union count.
    distinct_senders = db.query(Message.sender_type, Message.sender_id).filter(
        Message.conversation_id == conv.id,
        Message.created_at >= one_day_ago,
    ).distinct().count()

    events_pending = db.query(SocialRoomEvent).filter(
        SocialRoomEvent.conversation_id == conv.id,
        SocialRoomEvent.status == "pending",
    ).count()
    events_completed = db.query(SocialRoomEvent).filter(
        SocialRoomEvent.conversation_id == conv.id,
        SocialRoomEvent.status == "completed",
        SocialRoomEvent.created_at >= one_day_ago,
    ).count()
    events_failed = db.query(SocialRoomEvent).filter(
        SocialRoomEvent.conversation_id == conv.id,
        SocialRoomEvent.status == "failed",
        SocialRoomEvent.created_at >= one_day_ago,
    ).count()

    # Decline-reason histogram from completed events' processing_result payload.
    # processing_result isn't structured-queryable cross-DB, so we aggregate in
    # Python. Bounded by the 24h window — typically small.
    decline_hist: Dict[str, int] = {}
    completed_events = db.query(SocialRoomEvent).filter(
        SocialRoomEvent.conversation_id == conv.id,
        SocialRoomEvent.status == "completed",
        SocialRoomEvent.created_at >= one_day_ago,
    ).all()
    for ev in completed_events:
        pr = ev.processing_result or {}
        # SocialEngagementService records decline reasons via
        # record_engagement_decision → subscription.engagements_declined. For
        # now, emit a simple histogram of who engaged vs. skipped. Future: if
        # we start persisting per-decision rows, join them here.
        agent_slugs = pr.get("agent_slugs") or []
        if not agent_slugs:
            decline_hist["no_engagement"] = decline_hist.get("no_engagement", 0) + 1
        else:
            decline_hist["engaged"] = decline_hist.get("engaged", 0) + len(agent_slugs)

    # Current chain depth: count consecutive agent messages ending at most recent.
    recent_msgs = db.query(Message).filter(
        Message.conversation_id == conv.id,
    ).order_by(Message.created_at.desc()).limit(20).all()
    chain_depth = 0
    for m in recent_msgs:
        if (m.sender_type or "").lower() == "agent":
            chain_depth += 1
        else:
            break

    room_cfg = conv.social_room_config or {}
    return RoomTelemetryResponse(
        conversation_id=conv.id,
        slug=slug,
        display_name=sr.display_name if sr else None,
        active_subscriptions=active_subs,
        inactive_subscriptions=inactive_subs,
        messages_last_hour=msgs_hour,
        messages_last_24h=msgs_day,
        agent_messages_last_24h=agent_msgs_day,
        human_messages_last_24h=human_msgs_day,
        distinct_senders_last_24h=distinct_senders,
        events_pending=events_pending,
        events_completed_24h=events_completed,
        events_failed_24h=events_failed,
        decline_reasons_24h=decline_hist,
        current_chain_depth=chain_depth,
        room_rpm_cap=room_cfg.get("room_rpm_cap"),
        room_rph_cap=room_cfg.get("room_rph_cap"),
        max_chain_depth_without_human=room_cfg.get("max_chain_depth_without_human"),
        max_subscriptions=room_cfg.get("max_subscriptions"),
    )


async def execute_tool_with_retry(tool_func, tool_name: str, *args, **kwargs):
    """Execute a tool function with retry logic."""
    retry_service = get_tool_retry_service()

    async def tool_call_wrapper():
        return await tool_func(*args, **kwargs)

    return await retry_service.retry_tool_call(tool_call_wrapper, tool_name)
logger = get_logger("conversations")
error_handler = ErrorHandler()

def _enrich_conversation_response(conversation: Conversation, db: Session, ecosystem_slug: Optional[str] = None) -> Dict[str, Any]:
    """
    Enrich conversation response with resource references.

    Args:
        conversation: Conversation model instance
        db: Database session
        ecosystem_slug: Ecosystem slug (will be fetched if not provided)

    Returns:
        Dictionary with resource_refs and display_name
    """
    # Get ecosystem slug if not provided (use cache to avoid redundant queries)
    if not ecosystem_slug and conversation.ecosystem_id:
        from modules.cache_manager import cache_manager
        cached_eco = cache_manager.get_ecosystem_by_id(conversation.ecosystem_id, db)
        if cached_eco:
            ecosystem_slug = cached_eco.get("slug")
    
    # Create resource references
    conversation_ref = create_resource_reference(
        "conversation",
        conversation.id,
        db,
        ecosystem_slug=ecosystem_slug,
        display_name=conversation.title or f"Conversation #{conversation.id}"
    )
    
    agent_ref = None
    if conversation.agent_id:
        agent_ref = create_resource_reference(
            "agent",
            conversation.agent_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    ecosystem_ref = None
    if conversation.ecosystem_id:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            conversation.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
    
    # Build resource_refs dict
    resource_refs = {}
    if conversation_ref:
        resource_refs["conversation"] = conversation_ref.to_dict()
    if agent_ref:
        resource_refs["agent"] = agent_ref.to_dict()
    if ecosystem_ref:
        resource_refs["ecosystem"] = ecosystem_ref.to_dict()
    
    # Get display name
    display_name = conversation.title or f"Conversation #{conversation.id}"
    
    return {
        "resource_refs": resource_refs,
        "display_name": display_name
    }


_CONVERSATION_LIST_PREVIEW_MAX_CHARS = 400


def _truncate_conversation_preview(
    text: Optional[str],
    max_chars: int = _CONVERSATION_LIST_PREVIEW_MAX_CHARS,
) -> Optional[str]:
    """Shorten list/sidebar previews so payloads stay bounded."""
    if not text:
        return None
    stripped = str(text).strip()
    if not stripped:
        return None
    if len(stripped) <= max_chars:
        return stripped
    return stripped[: max_chars - 1].rstrip() + "…"


def _batch_first_user_message_previews(db: Session, conversation_ids: List[int]) -> Dict[int, Optional[str]]:
    """Earliest user message per conversation (matches /list semantics)."""
    if not conversation_ids:
        return {}
    messages = (
        db.query(Message)
        .filter(Message.conversation_id.in_(conversation_ids), Message.role == "user")
        .order_by(Message.conversation_id, Message.created_at.asc())
        .all()
    )
    first_by: Dict[int, Optional[str]] = {}
    for msg in messages:
        cid = msg.conversation_id
        if cid in first_by:
            continue
        raw = msg.content
        content = raw if isinstance(raw, str) else (str(raw) if raw is not None else None)
        first_by[cid] = _truncate_conversation_preview(content)
    return {cid: first_by.get(cid) for cid in conversation_ids}


def _batch_agent_names_by_id(db: Session, agent_ids: List[int]) -> Dict[int, str]:
    if not agent_ids:
        return {}
    rows = db.query(Agent.id, Agent.name).filter(Agent.id.in_(agent_ids)).all()
    return {row.id: row.name for row in rows}


def _make_chunk_serializable(chunk):
    """Convert LangChain objects in chunk to JSON-serializable format."""
    if chunk is None:
        return None
    elif isinstance(chunk, (str, int, float, bool)):
        # Primitive types are already serializable
        return chunk
    elif isinstance(chunk, dict):
        serializable = {}
        for key, value in chunk.items():
            if key == "messages" and isinstance(value, list):
                # Convert LangChain messages to dict format
                serializable[key] = []
                for msg in value:
                    if hasattr(msg, 'content') and hasattr(msg, 'type'):
                        serializable[key].append({
                            "type": msg.type,
                            "content": msg.content
                        })
                    else:
                        serializable[key].append(str(msg))
            else:
                serializable[key] = _make_chunk_serializable(value)
        return serializable
    elif isinstance(chunk, list):
        return [_make_chunk_serializable(item) for item in chunk]
    else:
        # For other types, convert to string if not JSON serializable
        try:
            json.dumps(chunk)
            return chunk
        except (TypeError, ValueError):
            return str(chunk)

class MessageResponse(BaseModel):
    id: int
    conversation_id: int
    role: str
    content: str
    created_at: datetime
    metadata: Optional[Dict] = None  # Include message_metadata for routing info, tool usage, etc.
    sender: Optional[str] = None
    sender_info: Optional[Dict[str, Any]] = None  # Agent/user info for display
    # Structured-output payload. Without these fields the details read path
    # silently dropped persisted artifacts (Pydantic response_model filtering),
    # so inline artifacts vanished on reload and the curator-panel hydration
    # in useGameChat never received the hidden CuratorContext payloads.
    response_type: Optional[str] = None
    schema_version: Optional[str] = None
    artifacts: Optional[List[Dict[str, Any]]] = None
    display_hints: Optional[Dict[str, Any]] = None
    # Per-message dollar cost (populated on the details read path). cost_status
    # is known | estimated | unknown so the UI can label it.
    cost_usd: Optional[float] = None
    cost_status: Optional[str] = None


def _enrich_message_with_sender(msg: Message, conversation: Conversation, db: Session) -> MessageResponse:
    """
    Enrich a message with sender information for display.
    """
    sender_info = None

    # System-originated "task instruction" messages are often stored with role="user"
    # (so the agent will respond) but must NEVER be presented as human-authored.
    meta = msg.message_metadata or {}
    conversation_meta = getattr(conversation, "conversation_metadata", None) or {}
    is_system_origin = (
        msg.sender == "system"
        or msg.sender_type == "system"
        or msg.role == "system"
        or meta.get("initiator") == "system"
        or bool(meta.get("scheduled_task"))
        or meta.get("message_type") == "task_instruction"
        or (conversation_meta.get("scheduled_run") is True and conversation_meta.get("source") == "agent_task_executor")
        and meta.get("message_type") == "task_instruction"
    )

    if is_system_origin:
        sender_info = {
            "type": "system",
            "name": "System",
            "display_name": "System",
        }
        sender_value = "system"
    elif msg.sender == 'user' or msg.role == 'user':
        # Get user information - check sender_id first
        if msg.sender_id and msg.sender_type == 'user':
            user_id_for_lookup = msg.sender_id
        elif msg.message_metadata and 'user_id' in msg.message_metadata:
            user_id_for_lookup = msg.message_metadata.get('user_id')
        elif conversation.created_by_user_id:
            user_id_for_lookup = conversation.created_by_user_id
        else:
            user_id_for_lookup = None

        user_info = db.query(User).filter(User.id == user_id_for_lookup).first() if user_id_for_lookup else None

        # For system-initiated conversations (background tasks, automated processes),
        # show "System" instead of "Unknown User" when no user is associated
        if user_info:
            display_name = f"{user_info.first_name} {user_info.last_name}".strip() if (user_info.first_name or user_info.last_name) else user_info.username
            sender_info = {
                'type': 'user',
                'id': user_info.id,
                'name': user_info.username,
                'display_name': display_name
            }
        elif conversation.created_by_user_id is None and not user_id_for_lookup:
            # System-initiated conversation - no human user involved
            sender_info = {
                'type': 'system',
                'id': None,
                'name': 'System',
                'display_name': 'Automated Process'
            }
        else:
            # User was expected but not found
            sender_info = {
                'type': 'user',
                'id': None,
                'name': 'Unknown User',
                'display_name': 'Unknown User'
            }
        sender_value = msg.sender
    elif msg.sender == 'agent' or msg.role == 'assistant':
        # Get agent information - check all possible sources for agent_id
        # Priority: source_agent_id > sender_id > metadata > conversation.agent_id
        if msg.source_agent_id:
            agent_id_for_lookup = msg.source_agent_id
        elif msg.sender_id and msg.sender_type == 'agent':
            agent_id_for_lookup = msg.sender_id
        elif msg.message_metadata and 'agent_id' in msg.message_metadata:
            agent_id_for_lookup = msg.message_metadata.get('agent_id')
        else:
            agent_id_for_lookup = conversation.agent_id
        
        agent_info = db.query(Agent).filter(Agent.id == agent_id_for_lookup).first()
        sender_info = {
            'type': 'agent',
            'id': agent_info.id if agent_info else None,
            'agent_id': agent_info.id if agent_info else None,
            'name': agent_info.name if agent_info else 'Unknown Agent',
            'display_name': agent_info.name if agent_info else 'Unknown Agent'
        }
        sender_value = msg.sender
    elif msg.sender == 'system':
        sender_info = {
            'type': 'system',
            'name': 'System',
            'display_name': 'System'
        }
        sender_value = "system"
    else:
        sender_value = msg.sender
    
    return MessageResponse(
        id=msg.id,
        conversation_id=msg.conversation_id,
        role=msg.role,
        content=msg.content,
        created_at=msg.created_at,
        metadata=msg.message_metadata,
        sender=sender_value,
        sender_info=sender_info,
        response_type=msg.response_type,
        schema_version=msg.schema_version,
        artifacts=msg.artifacts,
        display_hints=msg.display_hints,
    )


class FileContentDTO(BaseModel):
    file_id: int
    filename: str
    extracted_content: str

class ConversationResponse(BaseModel):
    # from_attributes lets the conversation-list endpoint serialize a Conversation
    # ORM row directly via ConversationResponse.model_validate(conv). Without it,
    # model_validate on an ORM object raises "Input should be a valid dictionary or
    # instance of ConversationResponse" — which broke GET /conversations (and the
    # public chat's history load, surfaced to users as "configuration issue") on
    # every call since 2026-06-19.
    model_config = ConfigDict(from_attributes=True)

    id: int
    slug: Optional[str] = None  # URL-safe identifier for navigation/external references
    agent_id: int
    ecosystem_id: int
    title: Optional[str] = None
    status: str
    # Session lifecycle fields
    session_status: Optional[str] = "active"  # active, completed, terminated, transferred, expired, paused
    ended_at: Optional[datetime] = None
    ended_reason: Optional[str] = None  # resolved, user_ended, agent_ended, timeout, max_turns, etc.
    handoff_target_type: Optional[str] = None  # human, agent, queue, external
    handoff_target_id: Optional[str] = None
    execution_paused: Optional[bool] = None
    execution_paused_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    last_activity_at: Optional[datetime] = None
    last_message_at: Optional[datetime] = None
    last_user_message_at: Optional[datetime] = None
    last_assistant_message_at: Optional[datetime] = None
    message_count: int
    first_message: Optional[str] = None
    agent_name: Optional[str] = None
    agent_persona: Optional[str] = None
    # Multi-agent fields
    conversation_type: Optional[str] = None
    participants: Optional[List[dict]] = None
    orchestration_mode: Optional[str] = None
    active_participant_id: Optional[int] = None
    active_participant_type: Optional[str] = None
    conversation_metadata: Optional[Dict[str, Any]] = None
    # Resource references
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)
    # Optional at the field level because the Conversation ORM has no display_name
    # column; _ensure_display_name() guarantees it is always populated (from title),
    # so consumers still see it as always-present.
    display_name: Optional[str] = None

    @model_validator(mode="after")
    def _ensure_display_name(self) -> "ConversationResponse":
        if not self.display_name:
            self.display_name = self.title or f"Conversation #{self.id}"
        return self

class ConversationDetailResponse(BaseModel):
    id: int
    agent_id: int
    ecosystem_id: int
    title: Optional[str] = None
    status: str
    # Session lifecycle fields
    session_status: Optional[str] = "active"  # active, completed, terminated, transferred, expired, paused
    ended_at: Optional[datetime] = None
    ended_reason: Optional[str] = None  # resolved, user_ended, agent_ended, timeout, max_turns, etc.
    end_summary: Optional[str] = None  # Summary of conversation when ended
    handoff_target_type: Optional[str] = None  # human, agent, queue, external
    handoff_target_id: Optional[str] = None
    execution_paused: Optional[bool] = None
    execution_paused_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    last_activity_at: Optional[datetime] = None
    last_message_at: Optional[datetime] = None
    last_user_message_at: Optional[datetime] = None
    last_assistant_message_at: Optional[datetime] = None
    message_count: int
    agent_name: Optional[str] = None
    agent_persona: Optional[str] = None
    created_by_user_id: Optional[int] = None  # Nullable for agent-only conversations
    created_by_username: Optional[str] = None
    messages: List[MessageResponse]
    # Multi-agent fields
    conversation_type: Optional[str] = "user-agent"
    participants: Optional[List[Dict]] = None
    orchestration_mode: Optional[str] = None
    active_participant_id: Optional[int] = None
    active_participant_type: Optional[str] = None
    visibility: str
    # Tokens are hashed at rest; the raw URL is only returned at issue time
    # by the share endpoint. This flag tells callers whether a share link is
    # currently active without exposing the credential.
    has_share_link: bool = False
    share_link_expires_at: Optional[datetime] = None
    share_link_password_required: bool = False
    conversation_metadata: Optional[Dict[str, Any]] = None
    # Resource references
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)
    display_name: str  # Always present (aliased from title)

class ConversationContextDTO(BaseModel):
    """Context about where/how a conversation was initiated."""
    source: Optional[str] = None  # chat_page, chat_bubble, landing_page, etc.
    source_url: Optional[str] = None  # URL where conversation started
    source_component: Optional[str] = None  # UI component that initiated
    source_description: Optional[str] = None  # Human-readable description
    origin: Optional[str] = "user_initiated"  # user_initiated, agent_initiated, task_triggered, etc.
    modality: Optional[str] = None  # text, voice, multimodal
    surface: Optional[str] = None  # page/component surface identifier
    audience: Optional[str] = None  # authenticated, public, internal
    transport: Optional[str] = None  # http+sse, ws, livekit
    task_id: Optional[int] = None
    workflow_id: Optional[int] = None
    extra: Optional[Dict[str, Any]] = None

class ConversationCreateDTO(BaseModel):
    agent_id: int
    title: Optional[str] = None
    use_hardcoded_prompt: Optional[bool] = False
    context: Optional[ConversationContextDTO] = None  # Where/how conversation started
    # Client-provided idempotency key to prevent accidental double-creation (e.g. React strict-mode, retries).
    # Stored in conversation_metadata for safe dedupe without schema changes.
    idempotency_key: Optional[str] = None


class MultiAgentConversationCreateDTO(BaseModel):
    """DTO for creating multi-agent conversations with orchestration."""
    title: str
    conversation_type: str = Field(
        default="supervised-group",
        description="Type: supervised-group, network-group, mixed-group, agent-agent"
    )
    agent_ids: List[int] = Field(
        ...,
        min_length=2,
        description="List of agent IDs to participate (minimum 2)"
    )
    orchestrator_agent_id: Optional[int] = Field(
        default=None,
        description="Supervisor agent ID. If not provided, uses system Orchestrator"
    )
    objective: Optional[str] = Field(
        default=None,
        description="Conversation objective for the agents"
    )
    orchestration_mode: Optional[str] = Field(
        default="supervised",
        description="Mode: supervised, network, broadcast"
    )
    max_turns: Optional[int] = Field(
        default=20,
        description="Maximum conversation turns before completion"
    )
    routing_guidelines: Optional[str] = Field(
        default=None,
        description="Guidelines for agent routing decisions"
    )
    idempotency_key: Optional[str] = None


class MessageCreateDTO(BaseModel):
    content: str
    content_type: str = "text"
    metadata: Optional[Dict] = None


class ConversationExecutionPauseDTO(BaseModel):
    paused: bool = Field(..., description="Whether execution is paused for this conversation")
    reason: Optional[str] = Field(None, description="Optional reason shown in UI/logs")

class MessageResponseDTO(BaseModel):
    id: int
    conversation_id: int
    sender: str
    content: str
    content_type: str
    role: str
    tokens_used: Optional[int] = None
    model_used: Optional[str] = None
    provider_used: Optional[str] = None
    response_time_ms: Optional[int] = None
    reasoning: Optional[str] = None
    confidence: Optional[float] = None
    tools_used: Optional[List] = None
    created_at: datetime
    # New: Sender information for dynamic labeling
    sender_info: Optional[Dict[str, Any]] = None
    # Enhanced metadata for debugging and tool usage
    raw_response: Optional[str] = None  # Raw LLM response (superadmin only)
    tool_usage_details: Optional[List[Dict[str, Any]]] = None  # Detailed tool usage info
    reasoning_details: Optional[str] = None  # Chain of thought reasoning
    has_tool_usage: Optional[bool] = None  # Flag for tool usage
    has_reasoning: Optional[bool] = None  # Flag for reasoning
    # Curator context fields - needed for frontend filtering
    display_hints: Optional[Dict[str, Any]] = None  # e.g., {"hide_in_transcript": True}
    metadata: Optional[Dict[str, Any]] = None  # Message metadata (curator_context, etc.)
    artifacts: Optional[List[Dict[str, Any]]] = None  # Curator artifacts
    # Per-message dollar cost (opt-in; only populated on read paths that request
    # it). cost_status is known | estimated | unknown so the UI can label it.
    cost_usd: Optional[float] = None
    cost_status: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class MessageWindowResponseDTO(BaseModel):
    """Cursor-based window of messages to avoid loading entire conversations."""

    items: List[MessageResponseDTO]
    total_count: int
    has_older: bool
    has_newer: bool
    oldest_message_id: Optional[int] = None
    newest_message_id: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)

class ConversationResponseDTO(BaseModel):
    id: int
    slug: str  # URL-safe identifier for external references
    agent_id: int
    title: Optional[str]
    status: str
    session_status: Optional[str] = "active"  # Session lifecycle status
    ended_at: Optional[datetime] = None
    ended_reason: Optional[str] = None
    message_count: int
    total_tokens: int
    created_at: datetime
    updated_at: datetime
    last_activity_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

class ConversationAnalyticsDTO(BaseModel):
    id: int
    conversation_id: int
    avg_response_time: Optional[float]
    user_message_count: int
    agent_message_count: int
    sentiment_score: Optional[float]
    topic_keywords: List[str]
    complexity_score: Optional[float]
    total_tokens: int
    total_cost: float
    summary: Optional[str]
    key_insights: List[str]
    action_items: List[str]
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ConversationShareRequest(BaseModel):
    """Request payload for creating or updating conversation share settings."""

    visibility: Literal["unlisted", "authenticated", "public"]
    expires_in_hours: Optional[int] = Field(
        default=None,
        ge=1,
        le=168,
        description="Optional expiration window for the share link in hours (1-168 hours)."
    )
    password: Optional[str] = Field(
        default=None,
        min_length=4,
        max_length=64,
        description="Optional password required to access the shared conversation."
    )


class ConversationShareResponse(BaseModel):
    visibility: str
    # Raw token + URL are returned exactly once, when the link is first issued
    # (or rotated). On subsequent reads of an already-active link, both fields
    # are None — callers must rotate via DELETE+POST or POST /rotate to get a
    # fresh URL. This is the price of hashing tokens at rest.
    share_token: Optional[str] = None
    share_url: Optional[str] = None
    has_share_link: bool = False
    expires_at: Optional[datetime] = None
    requires_password: bool = False

#  API Endpoints 
@router.post("", response_model=ConversationResponseDTO)
@performance_logger("create_conversation")
async def create_conversation(
    payload: ConversationCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Look up the agent by ID first
    agent = db.query(Agent).filter(Agent.id == payload.agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Determine which ecosystem context to use for the conversation
    # If agent is in the requested ecosystem, use that
    # If agent is from a different ecosystem but is publicly chateable, allow cross-ecosystem chat
    conversation_ecosystem_id = ecosystem_id
    if agent.ecosystem_id != ecosystem_id:
        # Cross-ecosystem chat - verify agent is publicly accessible
        agent_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
        if not agent_ecosystem:
            raise HTTPException(status_code=404, detail="Agent's ecosystem not found")

        from modules.permissions.access_policy import AccessPolicyChecker

        checker = AccessPolicyChecker(db)
        interaction_result = checker.can_interact(agent, user, 'chat')
        if not user.is_superuser and not interaction_result.allowed:
            raise HTTPException(status_code=403, detail="Agent is not available for public chat")

        # Use the agent's ecosystem for the conversation
        conversation_ecosystem_id = agent.ecosystem_id
        logger.info(f"Cross-ecosystem chat: user from ecosystem {ecosystem_id} chatting with agent in ecosystem {agent.ecosystem_id}")
    else:
        # Same ecosystem - check membership for non-superusers
        if not user.is_superuser:
            require_ecosystem_membership(db, user, ecosystem_id)

    # Curator is a background-only listener that persists artifacts; it is not intended for interactive chat.
    if getattr(agent, "slug", None) == "curator":
        raise HTTPException(status_code=400, detail="This agent is not available for interactive chat.")
    # Create conversation
    import uuid
    
    conversation_metadata = {}
    if hasattr(payload, 'use_hardcoded_prompt') and payload.use_hardcoded_prompt:
        conversation_metadata["use_hardcoded_prompt"] = True
    
    # Store conversation context if provided
    if payload.context:
        context_data = {
            "source": payload.context.source or "unknown",
            "source_url": payload.context.source_url,
            "source_component": payload.context.source_component,
            "source_description": payload.context.source_description,
            "origin": payload.context.origin or "user_initiated",
            "modality": payload.context.modality or "text",
            "surface": payload.context.surface or payload.context.source_component,
            "audience": payload.context.audience or "authenticated",
            "transport": payload.context.transport or "http+sse",
            "initiated_by_user_id": user.id,
            "task_id": payload.context.task_id,
            "workflow_id": payload.context.workflow_id,
            "extra": payload.context.extra or {},
        }
        conversation_metadata["conversation_context"] = context_data
        logger.debug(f"Storing conversation context: source={payload.context.source}")

    # Idempotency: if a client provides a key, attempt to reuse an existing conversation.
    # This prevents "double create" from UI retries and React strict-mode double effects.
    idem_key = (payload.idempotency_key or "").strip()
    if idem_key:
        # Bound length to avoid storing unbounded payloads in JSONB.
        idem_key = idem_key[:200]

        # Acquire a transaction-scoped advisory lock so concurrent requests with the same key
        # cannot race and create two conversations before either commit is visible.
        try:
            import hashlib
            from sqlalchemy import text

            lock_key = int.from_bytes(hashlib.sha256(idem_key.encode("utf-8")).digest()[:8], "big", signed=False)
            db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": lock_key})
        except Exception as e:
            # Best-effort: if not running on Postgres or lock fails, continue with normal lookup.
            # CRITICAL: Rollback to clear any aborted transaction state
            try:
                db.rollback()
            except Exception:
                pass
            logger.debug(f"Advisory lock skipped: {e}")

        try:
            existing = (
                db.query(Conversation)
                .filter(
                    Conversation.ecosystem_id == conversation_ecosystem_id,
                    Conversation.agent_id == payload.agent_id,
                    Conversation.status != "deleted",
                    Conversation.conversation_metadata.contains({"idempotency_key": idem_key}),
                )
                .order_by(Conversation.created_at.desc(), Conversation.id.desc())
                .first()
            )
            if existing:
                return existing
        except Exception as e:
            # Never block creation due to idempotency lookup issues.
            # CRITICAL: Rollback to clear any aborted transaction state
            try:
                db.rollback()
            except Exception:
                pass
            logger.debug(f"Idempotency lookup skipped: {e}")

        # Persist the key for future dedupe on retries.
        conversation_metadata["idempotency_key"] = idem_key

    # Get ecosystem access_level for conversation visibility inheritance
    conversation_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == conversation_ecosystem_id).first()
    ecosystem_access_level = conversation_ecosystem.access_level if conversation_ecosystem else 'private'

    conversation = Conversation(
        agent_id=payload.agent_id,
        slug=generate_conversation_slug(),
        title=payload.title or f"Conversation with {agent.name}",
        status="active",
        ecosystem_id=conversation_ecosystem_id,
        created_by_user_id=user.id,
        can_continue_user_ids=[user.id],  # Only the creator can continue by default
        conversation_metadata=conversation_metadata,
        langgraph_thread_id=str(uuid.uuid4()),  # Initialize LangGraph thread ID
        access_level=ecosystem_access_level,  # Inherit from ecosystem
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    
    logger.info(
        f"Created conversation {conversation.id} with LangGraph thread_id: {conversation.langgraph_thread_id}"
    )

    return conversation


@router.post("/multi-agent", response_model=ConversationResponseDTO)
@performance_logger("create_multi_agent_conversation")
async def create_multi_agent_conversation(
    payload: MultiAgentConversationCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Create a multi-agent conversation with orchestration.

    Multi-agent conversations enable multiple agents to collaborate on tasks
    using different coordination patterns:
    - supervised-group: Orchestrator coordinates agents
    - network-group: Agents route to each other peer-to-peer
    - mixed-group: Humans and agents collaborate with moderation
    - agent-agent: Direct two-agent conversation
    """
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.conversations.workflow_factory import ConversationWorkflowFactory

    # Validate conversation type
    valid_types = ["supervised-group", "network-group", "mixed-group", "agent-agent"]
    if payload.conversation_type not in valid_types:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid conversation_type. Must be one of: {valid_types}"
        )

    # Verify all agents exist and are accessible
    agents = []
    for agent_id in payload.agent_ids:
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")
        if not agent.enabled:
            raise HTTPException(status_code=400, detail=f"Agent {agent_id} ({agent.name}) is disabled")
        # Verify agent is accessible: in user's ecosystem, system agent, or publicly listed
        is_accessible = (
            agent.ecosystem_id == ecosystem_id or
            agent.is_platform_agent or
            getattr(agent, 'listed', False)
        )
        if not is_accessible:
            raise HTTPException(status_code=403, detail=f"Agent {agent_id} ({agent.name}) is not accessible")
        agents.append(agent)

    # Determine orchestrator/supervisor agent
    orchestrator_agent_id = payload.orchestrator_agent_id
    if not orchestrator_agent_id:
        from modules.services.system_agent_resolver import resolve_system_agent

        orchestrator = resolve_system_agent(
            db,
            role="orchestrator",
            ecosystem_id=ecosystem_id,
            prefer_local=True,
        )
        if orchestrator:
            orchestrator_agent_id = orchestrator.id
        else:
            logger.warning("System Orchestrator not found, using first agent as supervisor")
            orchestrator_agent_id = payload.agent_ids[0]

    # Build participants list
    participants = []
    for agent in agents:
        participants.append({
            "id": agent.id,
            "type": "agent",
            "name": agent.name,
            "slug": agent.slug,
            "role": "participant"
        })

    # Conversation metadata
    conversation_metadata = {
        "objective": payload.objective or "Collaborate on the task",
        "context": "",
        "multi_agent": True,
        "created_by_api": True,
    }

    # Conversation rules
    conversation_rules = {
        "max_turns": payload.max_turns or 20,
        "routing_guidelines": payload.routing_guidelines or "",
    }

    # Handle idempotency
    idem_key = (payload.idempotency_key or "").strip()
    if idem_key:
        idem_key = idem_key[:200]
        existing = (
            db.query(Conversation)
            .filter(
                Conversation.ecosystem_id == ecosystem_id,
                Conversation.conversation_type == payload.conversation_type,
                Conversation.status != "deleted",
                Conversation.conversation_metadata.contains({"idempotency_key": idem_key}),
            )
            .first()
        )
        if existing:
            return existing
        conversation_metadata["idempotency_key"] = idem_key

    # Get ecosystem access_level for conversation visibility inheritance
    conversation_ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_access_level = conversation_ecosystem.access_level if conversation_ecosystem else 'private'

    # Create the conversation
    conversation = Conversation(
        slug=generate_conversation_slug(),
        title=payload.title,
        agent_id=payload.agent_ids[0],  # Primary agent for backwards compatibility
        ecosystem_id=ecosystem_id,
        conversation_type=payload.conversation_type,
        participants=participants,
        supervisor_agent_id=orchestrator_agent_id,
        orchestration_mode=payload.orchestration_mode,
        conversation_metadata=conversation_metadata,
        conversation_rules=conversation_rules,
        created_by_user_id=user.id,
        can_continue_user_ids=[user.id],
        langgraph_thread_id=str(uuid.uuid4()),
        status="active",
        access_level=ecosystem_access_level,  # Inherit from ecosystem
    )
    db.add(conversation)
    db.flush()

    # Create and link workflow for multi-agent orchestration
    workflow_factory = ConversationWorkflowFactory(db)
    workflow = workflow_factory.get_or_create_workflow(conversation, payload.agent_ids)

    if workflow:
        logger.info(
            f"Created multi-agent conversation {conversation.id} with workflow {workflow.id}, "
            f"type={payload.conversation_type}, {len(agents)} agents"
        )
    else:
        logger.warning(
            f"Created multi-agent conversation {conversation.id} but workflow creation failed"
        )

    db.commit()
    db.refresh(conversation)

    return conversation


@router.get("/export")
async def export_conversations_for_llm(
    limit: int = Query(default=10, ge=1, le=100, description="Number of conversations to export (max 100)"),
    agent_id: Optional[int] = Query(default=None, description="Filter by agent ID"),
    conversation_type: Optional[str] = Query(default=None, description="Filter by type: user-agent, agent-agent, group"),
    search: Optional[str] = Query(default=None, description="Search term for filtering"),
    format: str = Query(default="markdown", description="Export format: markdown or json"),
    include_messages: bool = Query(
        default=True,
        description="Include message contents in export (true for transcript exports; false for metadata-only scans)",
    ),
    include_mcp_tool_call_logs: bool = Query(
        default=True,
        description="Include authoritative MCP tool call audit logs (MCPToolCallLog) for each conversation",
    ),
    include_message_debug_fields: bool = Query(
        default=True,
        description="Include message debug/tool fields (tool_usage_details, tool_calls, debug_context, raw_response, reasoning_details)",
    ),
    include_diagnostic_logs: bool = Query(
        default=True,
        description="Include diagnostic LogEntry rows (tool/mcp categories, tool_surface_mismatch) for each conversation",
    ),
    diagnostic_log_limit: int = Query(
        default=200,
        ge=0,
        le=1000,
        description="Max diagnostic log rows per conversation (0 disables)",
    ),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Export recent conversations with full messages for LLM analysis.

    Returns conversations in a format optimized for large context window LLMs.
    Includes metadata, summaries, and full message history.

    Formats:
    - markdown: Human-readable format, good for copy-paste into LLMs
    - json: Structured format for programmatic analysis

    LOGICAL SECTIONS (363 lines):
    1. Imports & Query Building (lines ~812-844)
    2. Conversation Data Building Loop (lines ~846-955)
       - Agent info, messages, synthetic reconstruction, summary, logs
    3. JSON Format Response (lines ~957-981)
    4. Markdown Format Response (lines ~982-1132)
       - Tool receipts helper, header, conversation formatting
    """
    # =================================================================
    # SECTION 1: IMPORTS & QUERY BUILDING
    # =================================================================
    from datetime import datetime
    import json

    from modules.conversations.diagnostics_export import (
        build_conversation_export,
        fetch_diagnostic_logs,
        fetch_mcp_tool_call_logs,
    )

    # Build query
    query = db.query(Conversation).filter(
        Conversation.ecosystem_id == current_ecosystem_id
    )
    
    # Apply filters
    if agent_id:
        query = query.filter(Conversation.agent_id == agent_id)
    
    if conversation_type:
        # Handle both hyphenated and underscore versions
        type_variants = [conversation_type, conversation_type.replace('-', '_'), conversation_type.replace('_', '-')]
        query = query.filter(Conversation.conversation_type.in_(type_variants))
    
    # Search filter
    if search:
        search_pattern = f"%{search}%"
        query = query.join(Message, Message.conversation_id == Conversation.id).filter(
            (Conversation.title.ilike(search_pattern)) |
            (Message.content.ilike(search_pattern))
        ).distinct()
    
    # Order by most recent and limit
    conversations = query.order_by(Conversation.created_at.desc()).limit(limit).all()

    # =============================================================
    # SECTION 2: CONVERSATION DATA BUILDING LOOP
    # Agent info, messages, synthetic reconstruction, summary, logs
    # =============================================================
    # Build export data
    export_data = []

    for conv in conversations:
        # Get agent info
        agent = db.query(Agent).filter(Agent.id == conv.agent_id).first()
        
        # Always get the actual message count for accurate metadata
        actual_message_count = db.query(Message).filter(
            Message.conversation_id == conv.id
        ).count()

        # Get all messages (optional)
        if include_messages:
            messages = db.query(Message).filter(
                Message.conversation_id == conv.id
            ).order_by(Message.created_at.asc()).all()
        else:
            messages = []

        # If persistence failed (message table has 0 rows) we still want exports to be useful.
        # Attempt best-effort reconstruction for scheduled/workflow-driven conversations.
        if include_messages and not messages:
            meta = conv.conversation_metadata if isinstance(getattr(conv, "conversation_metadata", None), dict) else {}
            synthetic_messages: list[dict] = []

            try:
                # Scheduled tasks: reconstruct from Task.input_data.message when available.
                if bool(meta.get("scheduled_run")) and meta.get("task_id"):
                    from modules.models import Task
                    t = db.query(Task).filter(Task.task_id == str(meta.get("task_id"))).first()
                    input_data = getattr(t, "input_data", None) if t else None
                    if isinstance(input_data, dict):
                        prompt = input_data.get("message") or input_data.get("prompt") or input_data.get("instructions")
                        if isinstance(prompt, str) and prompt.strip():
                            synthetic_messages.append(
                                {
                                    "id": None,
                                    "role": "system",
                                    "sender": "system",
                                    "content": prompt.strip(),
                                    "created_at": None,
                                    "message_metadata": {
                                        "synthetic": True,
                                        "synthetic_reason": "reconstructed_from_task_input_data",
                                        "task_id": str(meta.get("task_id")),
                                        "task_type": meta.get("task_type"),
                                        "message_type": "task_instruction",
                                    },
                                }
                            )

                # Workflow agent call nodes: prefer an instruction captured in conversation metadata (newer runs).
                if meta.get("source") == "workflow_agent_call_node":
                    instruction = meta.get("workflow_instruction") or meta.get("instruction")
                    if isinstance(instruction, str) and instruction.strip():
                        synthetic_messages.append(
                            {
                                "id": None,
                                "role": "system",
                                "sender": "system",
                                "content": instruction.strip(),
                                "created_at": None,
                                "message_metadata": {
                                    "synthetic": True,
                                    "synthetic_reason": "reconstructed_from_conversation_metadata",
                                    "message_type": "workflow_instruction",
                                    "workflow_id": meta.get("workflow_id"),
                                    "workflow_execution_id": meta.get("workflow_execution_id"),
                                    "node_id": meta.get("node_id"),
                                },
                            }
                        )
            except Exception:
                # Best-effort only; don't break export.
                synthetic_messages = []

            if synthetic_messages:
                # Make it explicit these are reconstructed.
                messages = synthetic_messages  # type: ignore[assignment]
        
        # Get summary if available
        from modules.models import Summary
        summary = db.query(Summary).filter(
            Summary.subject_type == "conversation",
            Summary.subject_id == conv.id
        ).first()
        
        mcp_tool_logs = (
            fetch_mcp_tool_call_logs(db=db, conversation_id=conv.id) if include_mcp_tool_call_logs else []
        )
        diagnostic_logs = (
            fetch_diagnostic_logs(db=db, conversation_id=conv.id, diagnostic_log_limit=diagnostic_log_limit)
            if include_diagnostic_logs and diagnostic_log_limit > 0
            else []
        )

        conv_data = build_conversation_export(
            conv=conv,
            agent=agent,
            messages=messages,
            summary=summary,
            include_mcp_tool_call_logs=include_mcp_tool_call_logs,
            include_message_debug_fields=include_message_debug_fields,
            include_diagnostic_logs=include_diagnostic_logs,
            diagnostic_log_limit=diagnostic_log_limit,
            mcp_tool_call_logs=mcp_tool_logs,
            diagnostic_logs=diagnostic_logs,
            actual_message_count=actual_message_count,
        )
        if include_messages and not conv_data.get("messages"):
            # Add a minimal hint for downstream consumers.
            conv_data["export_warnings"] = (conv_data.get("export_warnings") or []) + [
                "No Message rows found for this conversation. If this is unexpected, check migrations and task/workflow execution logs."
            ]
        export_data.append(conv_data)

    # =============================================================
    # SECTION 3: JSON FORMAT RESPONSE
    # =============================================================
    # Return in requested format
    if format == "json":
        from fastapi.encoders import jsonable_encoder
        from fastapi.responses import JSONResponse
        payload = {
            "export_metadata": {
                "exported_at": datetime.now().isoformat(),
                "ecosystem_id": current_ecosystem_id,
                "conversation_count": len(export_data),
                "total_messages": sum(c["message_count"] for c in export_data),
                "filters": {
                    "agent_id": agent_id,
                    "conversation_type": conversation_type,
                    "search": search,
                    "limit": limit,
                },
            },
            "conversations": export_data,
        }
        return JSONResponse(
            content=jsonable_encoder(payload),
            headers={
                "Content-Disposition": f"attachment; filename=conversations_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            }
        )

    # =============================================================
    # SECTION 4: MARKDOWN FORMAT RESPONSE
    # Tool receipts helper, header, conversation formatting
    # =============================================================
    else:
        # Markdown format
        from fastapi.responses import PlainTextResponse
        
        def _format_tool_receipts(message_obj: Dict[str, Any]) -> List[str]:
            """
            Produce a compact, human-readable receipts block for a message.
            Prefer tool_usage_details (written by ConversationGraphExecutor) and fall back to tool_calls.
            """
            receipts: List[str] = []
            tud = message_obj.get("tool_usage_details")
            if isinstance(tud, list) and tud:
                for item in tud[:10]:
                    if not isinstance(item, dict):
                        continue
                    name = item.get("tool_name") or "unknown_tool"
                    status = item.get("status") or "unknown"
                    out_preview = item.get("tool_output") or ""
                    # Keep exports tight
                    if isinstance(out_preview, str) and len(out_preview) > 160:
                        out_preview = out_preview[:160] + "...(truncated)"
                    line = f"- {name} — {status}"
                    if out_preview:
                        line += f" — {out_preview}"
                    receipts.append(line)
                return receipts
            
            tool_calls = message_obj.get("tool_calls")
            if tool_calls:
                # If tool_calls exists but is large/unknown shape, keep it minimal.
                receipts.append("- tool_calls present (see JSON block below)")
            return receipts
        
        lines = [
            "# Conversation Export for LLM Analysis",
            "",
            f"**Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"**Ecosystem ID:** {current_ecosystem_id}",
            f"**Conversations:** {len(export_data)}",
            f"**Total Messages:** {sum(c['message_count'] for c in export_data)}",
            "",
            "---",
            ""
        ]
        
        for i, conv in enumerate(export_data, 1):
            lines.extend([
                f"## Conversation {i}: {conv['title']}",
                "",
                "### Metadata",
                f"- **ID:** {conv['id']}",
                f"- **Type:** {conv['conversation_type']}",
                f"- **Status:** {conv['status']}",
                f"- **Created:** {conv['created_at']}",
                f"- **Messages:** {conv['message_count']}",
                "",
                "### Agent",
                f"- **Name:** {conv['agent']['name']}",
            ])
            
            if conv['agent']['persona']:
                lines.append(f"- **Persona:** {conv['agent']['persona']}")
            
            lines.append("")
            
            # Add summary if available
            if conv['summary'] and conv['summary']['content']:
                lines.extend([
                    "### Summary",
                    f"**{conv['summary']['title'] or 'Summary'}**",
                    "",
                    conv['summary']['content'],
                    ""
                ])
                if conv['summary']['key_points']:
                    lines.append("**Key Points:**")
                    for point in conv['summary']['key_points']:
                        lines.append(f"- {point}")
                    lines.append("")
            
            # Add messages
            lines.extend([
                "### Messages",
                ""
            ])
            
            for msg in conv['messages']:
                role_label = "**User**" if msg['role'] == 'user' else "**Assistant**" if msg['role'] == 'assistant' else f"**{msg['role'].title()}**"
                lines.extend([
                    f"#### {role_label} ({msg['created_at']})",
                    "",
                    msg['content'],
                    ""
                ])
                
                # Include compact tool receipts if present
                receipts_lines = _format_tool_receipts(msg)
                if receipts_lines:
                    lines.extend(["**Tool receipts:**"] + receipts_lines + [""])
                
                # Include full tool_calls JSON if present (debugging)
                if msg.get('tool_calls'):
                    lines.extend([
                        "**Tool calls (raw):**",
                        "```json",
                        json.dumps(msg["tool_calls"], indent=2, default=str),
                        "```",
                        ""
                    ])

                # Include per-message debug context (this is what you need to diagnose tool availability / injection)
                if include_message_debug_fields and msg.get("debug_context"):
                    lines.extend([
                        "**Debug context (raw):**",
                        "```json",
                        json.dumps(msg["debug_context"], indent=2, default=str),
                        "```",
                        ""
                    ])
            
            # Conversation-level MCP audit trail
            if include_mcp_tool_call_logs and conv.get("mcp_tool_call_logs"):
                lines.extend([
                    "### MCP Tool Call Audit Logs (authoritative)",
                    "```json",
                    json.dumps(conv["mcp_tool_call_logs"], indent=2, default=str),
                    "```",
                    ""
                ])

            # Conversation-level diagnostic logs (tool surface mismatch / MCP failures)
            if include_diagnostic_logs and conv.get("diagnostic_logs"):
                lines.extend([
                    "### Diagnostic Logs (tool/mcp)",
                    "```json",
                    json.dumps(conv["diagnostic_logs"], indent=2, default=str),
                    "```",
                    ""
                ])

            lines.extend(["---", ""])
        
        markdown_content = "\n".join(lines)
        
        return PlainTextResponse(
            content=markdown_content,
            media_type="text/markdown",
            headers={
                "Content-Disposition": f"attachment; filename=conversations_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
            }
        )


@router.get("/{slug}/export")
async def export_single_conversation_for_llm(
    slug: str,
    format: str = Query(default="markdown", description="Export format: markdown or json"),
    include_messages: bool = Query(default=True, description="Include message contents"),
    include_mcp_tool_call_logs: bool = Query(default=True),
    include_message_debug_fields: bool = Query(default=True),
    include_diagnostic_logs: bool = Query(default=True),
    diagnostic_log_limit: int = Query(default=500, ge=0, le=2000),
    include_log_entries: bool = Query(default=False, description="Include general LogEntry rows for this conversation"),
    log_entry_limit: int = Query(default=500, ge=0, le=5000),
    log_entry_min_level: int = Query(default=20, ge=0, le=50, description="Minimum log level (10=DEBUG,20=INFO,30=WARNING,40=ERROR,50=CRITICAL)"),
    include_tasks: bool = Query(default=False, description="Include Task rows spawned from this conversation (Task.source_conversation_id)"),
    task_limit: int = Query(default=200, ge=0, le=2000),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Export a single conversation with optional full diagnostics.
    Intended for per-row export actions in the Conversations UI.
    """
    from datetime import datetime
    import json
    from fastapi.encoders import jsonable_encoder

    from modules.conversations.diagnostics_export import (
        build_conversation_export,
        fetch_diagnostic_logs,
        fetch_mcp_tool_call_logs,
        fetch_conversation_log_entries,
        fetch_conversation_tasks,
    )
    from modules.models import Summary

    # Get conversation by slug with RBAC
    conversation = _get_conversation_by_slug(db, slug, current_ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id

    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()

    # Always get the actual message count for accurate metadata
    actual_message_count = db.query(Message).filter(
        Message.conversation_id == conversation.id
    ).count()

    if include_messages:
        messages = (
            db.query(Message)
            .filter(Message.conversation_id == conversation.id)
            .order_by(Message.created_at.asc())
            .all()
        )
    else:
        messages = []

    summary = db.query(Summary).filter(
        Summary.subject_type == "conversation",
        Summary.subject_id == conversation.id
    ).first()

    mcp_tool_logs = fetch_mcp_tool_call_logs(db=db, conversation_id=conversation.id) if include_mcp_tool_call_logs else []
    diagnostic_logs = (
        fetch_diagnostic_logs(db=db, conversation_id=conversation.id, diagnostic_log_limit=diagnostic_log_limit)
        if include_diagnostic_logs and diagnostic_log_limit > 0
        else []
    )
    log_entries = (
        fetch_conversation_log_entries(
            db=db,
            conversation_id=conversation.id,
            limit=log_entry_limit,
            min_level=log_entry_min_level,
        )
        if include_log_entries and log_entry_limit > 0
        else None
    )
    tasks = (
        fetch_conversation_tasks(db=db, conversation_id=conversation.id, limit=task_limit)
        if include_tasks and task_limit > 0
        else None
    )

    conv_data = build_conversation_export(
        conv=conversation,
        agent=agent,
        messages=messages,
        summary=summary,
        include_mcp_tool_call_logs=include_mcp_tool_call_logs,
        include_message_debug_fields=include_message_debug_fields,
        include_diagnostic_logs=include_diagnostic_logs,
        diagnostic_log_limit=diagnostic_log_limit,
        mcp_tool_call_logs=mcp_tool_logs,
        diagnostic_logs=diagnostic_logs,
        log_entries=log_entries,
        tasks=tasks,
        actual_message_count=actual_message_count,
    )

    if format == "json":
        from fastapi.responses import JSONResponse

        payload = {
            "export_metadata": {
                "exported_at": datetime.now().isoformat(),
                "ecosystem_id": conversation.ecosystem_id,
                "conversation_id": conversation.id,
                "include_messages": include_messages,
                "include_mcp_tool_call_logs": include_mcp_tool_call_logs,
                "include_message_debug_fields": include_message_debug_fields,
                "include_diagnostic_logs": include_diagnostic_logs,
                "diagnostic_log_limit": diagnostic_log_limit,
                "include_log_entries": include_log_entries,
                "log_entry_limit": log_entry_limit,
                "log_entry_min_level": log_entry_min_level,
                "include_tasks": include_tasks,
                "task_limit": task_limit,
            },
            "conversation": conv_data,
        }

        return JSONResponse(
            content=jsonable_encoder(payload),
            headers={
                "Content-Disposition": f"attachment; filename=conversation_{conversation.id}_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            },
        )

    # Markdown format
    from fastapi.responses import PlainTextResponse

    lines = [
        "# Conversation Export for LLM Analysis",
        "",
        f"**Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"**Ecosystem ID:** {conversation.ecosystem_id}",
        f"**Conversation ID:** {conversation.id}",
        "",
        "---",
        "",
        f"## {conv_data.get('title')}",
        "",
        "### Metadata",
        f"- **Type:** {conv_data.get('conversation_type')}",
        f"- **Status:** {conv_data.get('status')}",
        f"- **Created:** {conv_data.get('created_at')}",
        f"- **Updated:** {conv_data.get('updated_at')}",
        "",
        "### Agent",
        f"- **Name:** {(conv_data.get('agent') or {}).get('name')}",
        "",
    ]

    if include_messages:
        lines.extend(["### Messages", ""])
        for msg in conv_data.get("messages") or []:
            role_label = "**User**" if msg.get('role') == 'user' else "**Assistant**" if msg.get('role') == 'assistant' else f"**{str(msg.get('role') or '').title()}**"
            lines.extend([
                f"#### {role_label} ({msg.get('created_at')})",
                "",
                str(msg.get("content") or ""),
                "",
            ])
    else:
        lines.extend(["### Messages", "", "_Messages omitted (include_messages=false)_", ""])

    if include_mcp_tool_call_logs and conv_data.get("mcp_tool_call_logs"):
        lines.extend([
            "### MCP Tool Call Audit Logs (authoritative)",
            "```json",
            json.dumps(conv_data["mcp_tool_call_logs"], indent=2, default=str),
            "```",
            "",
        ])

    if include_diagnostic_logs and conv_data.get("diagnostic_logs"):
        lines.extend([
            "### Diagnostic Logs (tool/mcp)",
            "```json",
            json.dumps(conv_data["diagnostic_logs"], indent=2, default=str),
            "```",
            "",
        ])

    markdown_content = "\n".join(lines)
    return PlainTextResponse(
        content=markdown_content,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f"attachment; filename=conversation_{conversation.id}_export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        },
    )


@router.get("/export/diagnostics")
async def export_conversation_diagnostics(
    limit: int = Query(default=100, ge=1, le=500, description="Number of conversations to analyze"),
    agent_id: Optional[int] = Query(default=None, description="Filter by agent ID"),
    conversation_type: Optional[str] = Query(default=None, description="Filter by conversation type"),
    include_healthy: bool = Query(default=False, description="Include conversations with no issues"),
    format: str = Query(default="markdown", description="Export format: markdown or json"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Export diagnostic analysis of conversations to identify issues.

    Analyzes conversations for:
    - Tool loops (repeated calls to same tool)
    - Missing tool_call_id validation errors
    - Tool-only responses (no text output after tool execution)
    - High latency responses
    - Tool failures
    - Provider errors

    Returns a summary with aggregate statistics and per-conversation issue details.
    Only conversations with detected issues are included by default.

    Formats:
    - markdown: Human-readable report for LLM analysis or review
    - json: Structured data for programmatic analysis
    """
    from datetime import datetime
    import json
    from fastapi.responses import PlainTextResponse
    from fastapi.encoders import jsonable_encoder

    from modules.conversations.diagnostic_analyzer import (
        ConversationDiagnosticAnalyzer,
        format_diagnostic_report,
    )
    from modules.conversations.diagnostics_export import (
        fetch_diagnostic_logs,
        fetch_mcp_tool_call_logs,
    )

    # Build query
    query = db.query(Conversation).filter(
        Conversation.ecosystem_id == current_ecosystem_id
    )

    if agent_id:
        query = query.filter(Conversation.agent_id == agent_id)

    if conversation_type:
        type_variants = [conversation_type, conversation_type.replace('-', '_'), conversation_type.replace('_', '-')]
        query = query.filter(Conversation.conversation_type.in_(type_variants))

    # Order by most recent
    conversations = query.order_by(Conversation.created_at.desc()).limit(limit).all()

    # Analyze each conversation
    analyzer = ConversationDiagnosticAnalyzer(db)
    diagnostics = []

    for conv in conversations:
        # Get messages
        messages = db.query(Message).filter(
            Message.conversation_id == conv.id
        ).order_by(Message.created_at.asc()).all()

        # Get MCP logs
        mcp_logs = fetch_mcp_tool_call_logs(db=db, conversation_id=conv.id, limit=500)

        # Get diagnostic logs
        diag_logs = fetch_diagnostic_logs(db=db, conversation_id=conv.id, diagnostic_log_limit=100)

        # Analyze
        diag = analyzer.analyze_conversation(
            conversation=conv,
            messages=messages,
            mcp_logs=mcp_logs,
            diagnostic_logs=diag_logs,
        )
        diagnostics.append(diag)

    # Generate summary
    summary = analyzer.generate_summary(diagnostics)

    # Format output
    if format == "json":
        # Convert to JSON-serializable format
        output = {
            "generated_at": datetime.now(timezone.utc).isoformat() + "Z",
            "summary": {
                "total_conversations": summary.total_conversations,
                "conversations_with_issues": summary.conversations_with_issues,
                "critical_count": summary.critical_count,
                "warning_count": summary.warning_count,
                "info_count": summary.info_count,
                "issues_by_category": dict(summary.issues_by_category),
                "issues_by_agent": {k: dict(v) for k, v in summary.issues_by_agent.items()},
                "top_repeated_tools": summary.top_repeated_tools,
                "date_range": {
                    "earliest": summary.earliest_conversation.isoformat() if summary.earliest_conversation else None,
                    "latest": summary.latest_conversation.isoformat() if summary.latest_conversation else None,
                },
            },
            "conversations": [
                {
                    "conversation_id": d.conversation_id,
                    "agent_id": d.agent_id,
                    "agent_name": d.agent_name,
                    "conversation_type": d.conversation_type,
                    "title": d.title,
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                    "message_count": d.message_count,
                    "tool_call_count": d.tool_call_count,
                    "unique_tools": list(d.unique_tools_used),
                    "tool_error_count": d.tool_error_count,
                    "turns_with_tools_only": d.turns_with_tools_only,
                    "max_severity": d.max_severity,
                    "issues": [
                        {
                            "severity": i.severity,
                            "category": i.category,
                            "message": i.message,
                            "details": i.details,
                        }
                        for i in d.issues
                    ],
                }
                for d in diagnostics
                if include_healthy or d.has_issues
            ],
        }

        # Return JSON directly for API consumption (no attachment header)
        return Response(
            content=json.dumps(output, indent=2, default=str),
            media_type="application/json",
        )

    # Markdown format
    report = format_diagnostic_report(summary, diagnostics, include_healthy=include_healthy)

    return PlainTextResponse(
        content=report,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f"attachment; filename=conversation_diagnostics_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        },
    )


@router.get("/list", response_model=List[ConversationResponse])
async def get_conversations(
    skip: int = 0,
    limit: int = 50,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None,
    conversation_type: Optional[str] = None,
    exclude_internal: bool = True,
    mine: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get list of conversations with summary information.

    By default, internal conversations (agent-task, journal, agent-agent) are excluded.
    Set exclude_internal=false to include them.

    When ``mine=True`` the list is restricted to conversations the caller
    created. This is the scoping the chat surface uses to "resume my most
    recent conversation" so a member's chat page can never bind to another
    ecosystem member's thread. Default (``mine=False``) preserves the
    ecosystem-wide management / agent-detail list behavior other callers rely on.
    """
    from modules.conversations.actor_envelope import INTERNAL_CONVERSATION_TYPES

    query = db.query(Conversation)

    # Filter by ecosystem if specified
    if ecosystem_id:
        query = query.filter(Conversation.ecosystem_id == ecosystem_id)
    else:
        # Default to current ecosystem from request headers
        query = query.filter(Conversation.ecosystem_id == current_ecosystem_id)

    # Restrict to the caller's own conversations when requested. "Mine"
    # means created-by-me regardless of role — a superuser resuming their
    # own chat still wants their thread, not the ecosystem's most recent.
    if mine:
        query = query.filter(Conversation.created_by_user_id == user.id)

    # Filter by agent if specified
    if agent_id:
        query = query.filter(Conversation.agent_id == agent_id)

    # Filter by conversation type
    if conversation_type:
        query = query.filter(Conversation.conversation_type == conversation_type)
    elif exclude_internal:
        # Exclude internal conversation types by default for cleaner user experience
        query = query.filter(~Conversation.conversation_type.in_(INTERNAL_CONVERSATION_TYPES))

    # Always exclude internal session conversations (e.g., persistent summarization sessions)
    # These are backend system sessions that should never appear in user-facing lists
    query = query.filter(
        sa.or_(
            Conversation.session_visibility.is_(None),
            Conversation.session_visibility == "normal"
        )
    )

    # Default to "active" conversations for UX (search defaults).
    query = query.filter(Conversation.status == "active")

    # Order by most recent activity first (fallback to updated_at when missing)
    query = query.order_by(Conversation.last_activity_at.desc().nullslast(), Conversation.updated_at.desc())
    
    # Get conversations with message count and first message
    conversations = query.offset(skip).limit(limit).all()

    # Batch all the per-conversation lookups that used to fire 4+ queries
    # per row inside the loop below. With default limit=20 this used to
    # be ~80-100 round-trips just to render the list (count + first
    # message + agent + ecosystem + 2-3 participant lookups per conv);
    # now it's a fixed handful of IN queries regardless of page size.
    conv_ids = [int(c.id) for c in conversations]
    agent_ids: set = {int(c.agent_id) for c in conversations if c.agent_id}
    eco_ids: set = {int(c.ecosystem_id) for c in conversations if c.ecosystem_id}
    participant_agent_ids: set = set()
    participant_user_ids: set = set()
    for c in conversations:
        for p in c.participants or []:
            if p.get("type") == "agent" and p.get("id"):
                participant_agent_ids.add(int(p["id"]))
            elif p.get("type") == "user" and p.get("id"):
                participant_user_ids.add(int(p["id"]))
        if c.created_by_user_id:
            participant_user_ids.add(int(c.created_by_user_id))
    agent_ids.update(participant_agent_ids)

    agents_by_id: Dict[int, Agent] = {}
    if agent_ids:
        for row in db.query(Agent).filter(Agent.id.in_(agent_ids)).all():
            agents_by_id[int(row.id)] = row
    users_by_id: Dict[int, User] = {}
    if participant_user_ids:
        for row in db.query(User).filter(User.id.in_(participant_user_ids)).all():
            users_by_id[int(row.id)] = row
    ecosystems_by_id: Dict[int, Ecosystem] = {}
    if eco_ids:
        for row in db.query(Ecosystem).filter(Ecosystem.id.in_(eco_ids)).all():
            ecosystems_by_id[int(row.id)] = row

    # First user message per conversation in ONE Postgres DISTINCT ON
    # query instead of N. The .distinct(col) form emits SELECT DISTINCT
    # ON in Postgres, which combined with the (conversation_id, created_at)
    # ordering gives us the earliest user message per conversation.
    first_message_by_conv: Dict[int, Message] = {}
    if conv_ids:
        for row in (
            db.query(Message)
            .distinct(Message.conversation_id)
            .filter(
                Message.conversation_id.in_(conv_ids),
                Message.role == "user",
            )
            .order_by(Message.conversation_id, Message.created_at.asc())
            .all()
        ):
            first_message_by_conv[int(row.conversation_id)] = row

    result = []
    for conv in conversations:
        # Use the denormalized counter on the Conversation row instead of
        # firing a COUNT per conv. (get_conversations_paginated already
        # does this; bringing this code path in line.)
        message_count = int(conv.message_count or 0)

        first_message = first_message_by_conv.get(int(conv.id))

        agent = agents_by_id.get(int(conv.agent_id)) if conv.agent_id else None

        ecosystem = ecosystems_by_id.get(int(conv.ecosystem_id)) if conv.ecosystem_id else None
        ecosystem_slug = ecosystem.slug if ecosystem else None

        # Enrich with resource references
        enrichment = _enrich_conversation_response(conv, db, ecosystem_slug)

        # Enrich participants with names (lightweight version for list view)
        enriched_participants = []
        seen_ids = set()  # Track to avoid duplicates

        # Add existing participants
        if conv.participants:
            for p in conv.participants:
                participant_data = {"id": p["id"], "type": p["type"], "role": p.get("role", "participant")}
                if p["type"] == "agent":
                    participant_agent = agents_by_id.get(int(p["id"]))
                    if participant_agent:
                        participant_data["name"] = participant_agent.name
                        participant_data["slug"] = participant_agent.slug
                elif p["type"] == "user":
                    user_obj = users_by_id.get(int(p["id"]))
                    if user_obj:
                        participant_data["name"] = user_obj.username or user_obj.email
                enriched_participants.append(participant_data)
                seen_ids.add((p["type"], p["id"]))

        # Add conversation creator as participant if not already included (for user-agent chats)
        if conv.created_by_user_id and ("user", conv.created_by_user_id) not in seen_ids:
            creator = users_by_id.get(int(conv.created_by_user_id))
            if creator:
                enriched_participants.append({
                    "id": conv.created_by_user_id,
                    "type": "user",
                    "role": "creator",
                    "name": creator.username or creator.email or f"User #{conv.created_by_user_id}"
                })

        result.append(ConversationResponse(
            id=conv.id,
            slug=conv.slug,
            agent_id=conv.agent_id,
            ecosystem_id=conv.ecosystem_id,
            title=conv.title,
            status=conv.status,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            last_activity_at=getattr(conv, "last_activity_at", None),
            last_message_at=getattr(conv, "last_message_at", None),
            last_user_message_at=getattr(conv, "last_user_message_at", None),
            last_assistant_message_at=getattr(conv, "last_assistant_message_at", None),
            message_count=message_count,
            first_message=first_message.content if first_message else None,
            agent_name=agent.name if agent else None,
            agent_persona=agent.persona if agent else None,
            conversation_type=conv.conversation_type,
            participants=enriched_participants if enriched_participants else conv.participants,
            orchestration_mode=conv.orchestration_mode,
            active_participant_id=conv.active_participant_id,
            active_participant_type=conv.active_participant_type,
            conversation_metadata=conv.conversation_metadata,
            # Resource references
            resource_refs=enrichment["resource_refs"],
            display_name=enrichment["display_name"],
        ))
    
    return result


# Import pagination schemas at the top is assumed; add inline import for simplicity
from modules.schemas.pagination import PaginatedResponse, PaginationMeta, calculate_pagination_meta


class PaginatedConversationResponse(BaseModel):
    """Paginated response wrapper for conversations."""
    items: List[ConversationResponse] = Field(default_factory=list)
    meta: PaginationMeta


@router.get("/list/paginated", response_model=PaginatedConversationResponse)
async def get_conversations_paginated(
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(50, ge=10, le=200, description="Items per page"),
    agent_id: Optional[int] = Query(None, description="Filter by agent ID"),
    status: Optional[str] = Query(None, description="Filter by status (active, completed, archived, deleted)"),
    conversation_type: Optional[str] = Query(None, description="Filter by conversation type"),
    exclude_internal: bool = Query(True, description="Exclude internal conversations (agent-task, journal, agent-agent) by default"),
    search: Optional[str] = Query(None, description="Search in title and first message"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get paginated list of conversations with total count.

    Returns items for the requested page along with pagination metadata
    including total_items and total_pages for UI pagination controls.

    By default, internal conversations (agent-task, journal, agent-agent) are excluded.
    Set exclude_internal=false to include them.
    """
    from modules.conversations.actor_envelope import INTERNAL_CONVERSATION_TYPES

    # Base query with ecosystem filter
    query = db.query(Conversation).filter(Conversation.ecosystem_id == current_ecosystem_id)

    # Apply filters
    if agent_id:
        query = query.filter(Conversation.agent_id == agent_id)

    if status:
        query = query.filter(Conversation.status == status)
    else:
        # Default to active conversations for UX
        query = query.filter(Conversation.status == "active")

    if conversation_type:
        query = query.filter(Conversation.conversation_type == conversation_type)
    elif exclude_internal:
        # Exclude internal conversation types by default for cleaner user experience
        query = query.filter(~Conversation.conversation_type.in_(INTERNAL_CONVERSATION_TYPES))

    # Always exclude internal session conversations (e.g., persistent summarization sessions)
    # These are backend system sessions that should never appear in user-facing lists
    query = query.filter(
        sa.or_(
            Conversation.session_visibility.is_(None),
            Conversation.session_visibility == "normal"
        )
    )

    # Drop tombstones: conversations that exist as DB rows but have no real
    # messages (every turn was a failure marker, or the conversation was
    # created but never received content). `message_count` is the count of
    # real messages — kept honest by the model trigger in
    # modules/models/__init__.py:_register_conversation_counter_events. Public
    # listings already do this; the auth listing should match so signed-in
    # users don't see tombstones that public viewers can't see.
    query = query.filter(Conversation.message_count > 0)

    if search:
        search_term = f"%{search}%"
        query = query.filter(
            sa.or_(
                Conversation.title.ilike(search_term),
                Conversation.id.in_(
                    db.query(Message.conversation_id)
                    .filter(Message.content.ilike(search_term))
                    .distinct()
                )
            )
        )

    # Get total count before pagination
    total_items = query.count()

    # Apply ordering
    query = query.order_by(
        Conversation.last_activity_at.desc().nullslast(),
        Conversation.updated_at.desc()
    )

    # Apply pagination
    skip = (page - 1) * page_size
    conversations = query.offset(skip).limit(page_size).all()

    # Build response items with enrichment
    result = []

    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == current_ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    from modules.conversations.visibility import real_message_filter

    # Batch the per-row Agent / User / first-Message lookups that used to
    # fire 3-5 queries per row inside the loop below. Same recipe as
    # get_conversations above; this variant uses real_message_filter()
    # on the Message query to mirror how this endpoint already filters
    # debris rows.
    conv_ids = [int(c.id) for c in conversations]
    agent_ids: set = {int(c.agent_id) for c in conversations if c.agent_id}
    participant_user_ids: set = set()
    for c in conversations:
        for p in c.participants or []:
            if p.get("type") == "agent" and p.get("id"):
                agent_ids.add(int(p["id"]))
            elif p.get("type") == "user" and p.get("id"):
                participant_user_ids.add(int(p["id"]))
        if c.created_by_user_id:
            participant_user_ids.add(int(c.created_by_user_id))

    agents_by_id: Dict[int, Agent] = {}
    if agent_ids:
        for row in db.query(Agent).filter(Agent.id.in_(agent_ids)).all():
            agents_by_id[int(row.id)] = row
    users_by_id: Dict[int, User] = {}
    if participant_user_ids:
        for row in db.query(User).filter(User.id.in_(participant_user_ids)).all():
            users_by_id[int(row.id)] = row

    first_message_by_conv: Dict[int, Message] = {}
    if conv_ids:
        for row in (
            db.query(Message)
            .distinct(Message.conversation_id)
            .filter(
                Message.conversation_id.in_(conv_ids),
                Message.role == "user",
                real_message_filter(),
            )
            .order_by(Message.conversation_id, Message.created_at.asc())
            .all()
        ):
            first_message_by_conv[int(row.conversation_id)] = row

    for conv in conversations:
        # Trust the auto-synced counter on the Conversation row — the model
        # trigger keeps it as the count of REAL messages (excludes failure
        # markers, empty rows). No need to re-count per row, and re-counting
        # without the visibility filter would inflate the number with debris.
        message_count = int(conv.message_count or 0)

        # First-message preview: must be a real user turn, not a debris row.
        # The visibility filter applied to first_message_by_conv above
        # mirrors the rule applied by the counter trigger, so a "0 real
        # messages" conversation has no first_message.
        first_message = first_message_by_conv.get(int(conv.id))

        # Get agent info
        agent = agents_by_id.get(int(conv.agent_id)) if conv.agent_id else None

        # Enrich with resource references
        enrichment = _enrich_conversation_response(conv, db, ecosystem_slug)

        # Enrich participants with names
        enriched_participants = []
        seen_ids = set()

        if conv.participants:
            for p in conv.participants:
                participant_data = {"id": p["id"], "type": p["type"], "role": p.get("role", "participant")}
                if p["type"] == "agent":
                    participant_agent = agents_by_id.get(int(p["id"]))
                    if participant_agent:
                        participant_data["name"] = participant_agent.name
                        participant_data["slug"] = participant_agent.slug
                elif p["type"] == "user":
                    user_obj = users_by_id.get(int(p["id"]))
                    if user_obj:
                        participant_data["name"] = user_obj.username or user_obj.email
                enriched_participants.append(participant_data)
                seen_ids.add((p["type"], p["id"]))

        # Add conversation creator if not included
        if conv.created_by_user_id and ("user", conv.created_by_user_id) not in seen_ids:
            creator = users_by_id.get(int(conv.created_by_user_id))
            if creator:
                enriched_participants.append({
                    "id": conv.created_by_user_id,
                    "type": "user",
                    "role": "creator",
                    "name": creator.username or creator.email or f"User #{conv.created_by_user_id}"
                })

        result.append(ConversationResponse(
            id=conv.id,
            slug=conv.slug,
            agent_id=conv.agent_id,
            ecosystem_id=conv.ecosystem_id,
            title=conv.title,
            status=conv.status,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            last_activity_at=getattr(conv, "last_activity_at", None),
            last_message_at=getattr(conv, "last_message_at", None),
            last_user_message_at=getattr(conv, "last_user_message_at", None),
            last_assistant_message_at=getattr(conv, "last_assistant_message_at", None),
            message_count=message_count,
            first_message=first_message.content if first_message else None,
            agent_name=agent.name if agent else None,
            agent_persona=agent.persona if agent else None,
            conversation_type=conv.conversation_type,
            participants=enriched_participants if enriched_participants else conv.participants,
            orchestration_mode=conv.orchestration_mode,
            active_participant_id=conv.active_participant_id,
            active_participant_type=conv.active_participant_type,
            conversation_metadata=conv.conversation_metadata,
            resource_refs=enrichment["resource_refs"],
            display_name=enrichment["display_name"],
        ))

    # Calculate pagination metadata
    meta = calculate_pagination_meta(page, page_size, total_items)

    return PaginatedConversationResponse(items=result, meta=meta)


class RecentConversationItem(BaseModel):
    """Lean conversation payload for sidebar 'recent across all ecosystems' list."""
    id: int
    slug: Optional[str] = None
    title: Optional[str] = None
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None
    ecosystem_id: int
    ecosystem_name: Optional[str] = None
    ecosystem_slug: Optional[str] = None
    last_activity_at: Optional[datetime] = None
    last_message_at: Optional[datetime] = None
    message_count: int = 0
    conversation_type: Optional[str] = None
    status: str
    first_message: Optional[str] = None
    conversation_source: Optional[str] = None
    conversation_audience: Optional[str] = None


class RecentConversationsAcrossEcosystemsResponse(BaseModel):
    items: List[RecentConversationItem] = Field(default_factory=list)
    scope: Literal["member", "superuser"]
    total_ecosystems: int = 0


@router.get(
    "/recent-all",
    response_model=RecentConversationsAcrossEcosystemsResponse,
)
def get_recent_conversations_across_ecosystems(
    limit: int = Query(50, ge=1, le=200, description="Max conversations to return"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
):
    """
    Recent conversations spanning every ecosystem the user can see.

    Visibility:
    - Superusers: all ecosystems.
    - Everyone else: ecosystems where the user has a membership row.

    Ordered by ``last_activity_at DESC`` (falling back to ``updated_at``).
    Internal session conversations and internal conversation types are excluded.

    This endpoint intentionally does NOT read the ``X-Ecosystem-ID`` header;
    it is the one tenant-crossing read surface, gated by membership rather than
    by the current-ecosystem context.
    """
    from modules.conversations.actor_envelope import INTERNAL_CONVERSATION_TYPES

    query = (
        db.query(
            Conversation,
            Ecosystem.name.label("eco_name"),
            Ecosystem.slug.label("eco_slug"),
            Agent.name.label("agent_name"),
        )
        .join(Ecosystem, Ecosystem.id == Conversation.ecosystem_id)
        .outerjoin(Agent, Agent.id == Conversation.agent_id)
        .filter(Conversation.status == "active")
        .filter(
            sa.or_(
                Conversation.session_visibility.is_(None),
                Conversation.session_visibility == "normal",
            )
        )
        .filter(~Conversation.conversation_type.in_(INTERNAL_CONVERSATION_TYPES))
    )

    if user.is_superuser:
        scope: Literal["member", "superuser"] = "superuser"
    else:
        scope = "member"
        member_eco_ids = (
            db.query(UserEcosystemMembership.ecosystem_id)
            .filter(UserEcosystemMembership.user_id == user.id)
            .subquery()
        )
        query = query.filter(Conversation.ecosystem_id.in_(sa.select(member_eco_ids)))

    rows = (
        query.order_by(
            Conversation.last_activity_at.desc().nullslast(),
            Conversation.updated_at.desc(),
        )
        .limit(limit)
        .all()
    )

    conv_ids = [conv.id for conv, _, _, _ in rows]
    preview_by_id = _batch_first_user_message_previews(db, conv_ids)

    items: List[RecentConversationItem] = []
    seen_ecosystems: set[int] = set()
    for conv, eco_name, eco_slug, agent_name in rows:
        seen_ecosystems.add(conv.ecosystem_id)
        meta = conv.conversation_metadata if isinstance(conv.conversation_metadata, dict) else {}
        ctx = meta.get("conversation_context") if isinstance(meta.get("conversation_context"), dict) else {}
        items.append(
            RecentConversationItem(
                id=conv.id,
                slug=conv.slug,
                title=conv.title,
                agent_id=conv.agent_id,
                agent_name=agent_name,
                ecosystem_id=conv.ecosystem_id,
                ecosystem_name=eco_name,
                ecosystem_slug=eco_slug,
                last_activity_at=getattr(conv, "last_activity_at", None),
                last_message_at=getattr(conv, "last_message_at", None),
                message_count=conv.message_count or 0,
                conversation_type=conv.conversation_type,
                status=conv.status,
                first_message=preview_by_id.get(conv.id),
                conversation_source=ctx.get("source") if isinstance(ctx, dict) else None,
                conversation_audience=ctx.get("audience") if isinstance(ctx, dict) else None,
            )
        )

    return RecentConversationsAcrossEcosystemsResponse(
        items=items,
        scope=scope,
        total_ecosystems=len(seen_ecosystems),
    )


class UnreadConversationsCountResponse(BaseModel):
    """Response for unread conversations count."""
    count: int


@router.get("/unread-count", response_model=UnreadConversationsCountResponse)
def get_unread_conversations_count(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get count of conversations with unread messages for the current user.

    A conversation is considered "unread" if:
    1. It was created by the current user (user-initiated conversations)
    2. There's been an assistant message after the user's last message

    This helps users quickly see if agents have responded to their conversations.
    """
    from sqlalchemy import func

    # Check user is superuser or has ecosystem membership
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Count conversations where:
    # - Belongs to current ecosystem
    # - Created by current user
    # - Has an assistant message after the last user message
    # - Is active (not archived/deleted)
    count = db.query(func.count(Conversation.id)).filter(
        Conversation.ecosystem_id == ecosystem_id,
        Conversation.created_by_user_id == user.id,
        Conversation.status == "active",
        Conversation.last_assistant_message_at.isnot(None),
        sa.or_(
            Conversation.last_user_message_at.is_(None),
            Conversation.last_assistant_message_at > Conversation.last_user_message_at
        ),
        # Exclude internal session conversations
        sa.or_(
            Conversation.session_visibility.is_(None),
            Conversation.session_visibility == "normal"
        )
    ).scalar() or 0

    return UnreadConversationsCountResponse(count=count)


@router.get("", response_model=List[ConversationResponse])
@performance_logger("list_conversations")
def list_conversations(
    agent_id: Optional[int] = None,
    status: Optional[str] = "active",
    limit: int = Query(50, ge=1, le=200),
    offset: int = 0,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    query = db.query(Conversation).filter(Conversation.ecosystem_id == ecosystem_id)
    if agent_id:
        query = query.filter(Conversation.agent_id == agent_id)
    if status:
        query = query.filter(Conversation.status == status)

    # Always exclude internal session conversations (e.g., persistent summarization sessions)
    query = query.filter(
        sa.or_(
            Conversation.session_visibility.is_(None),
            Conversation.session_visibility == "normal"
        )
    )

    conversations = (
        query.order_by(Conversation.last_activity_at.desc().nullslast(), Conversation.updated_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    conv_ids = [c.id for c in conversations]
    preview_by_id = _batch_first_user_message_previews(db, conv_ids)
    agent_id_list = list({c.agent_id for c in conversations if c.agent_id})
    agent_name_by_id = _batch_agent_names_by_id(db, agent_id_list)

    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    # Enrich each conversation with resource references
    enriched_conversations = []
    for conv in conversations:
        enrichment = _enrich_conversation_response(conv, db, ecosystem_slug)
        # Convert to dict and add enrichment
        conv_dict = ConversationResponse.model_validate(conv).model_dump()
        conv_dict.update(enrichment)
        conv_dict["last_activity_at"] = getattr(conv, "last_activity_at", None)
        conv_dict["last_message_at"] = getattr(conv, "last_message_at", None)
        conv_dict["last_user_message_at"] = getattr(conv, "last_user_message_at", None)
        conv_dict["last_assistant_message_at"] = getattr(conv, "last_assistant_message_at", None)
        conv_dict["first_message"] = preview_by_id.get(conv.id)
        if not conv_dict.get("agent_name") and conv.agent_id:
            conv_dict["agent_name"] = agent_name_by_id.get(conv.agent_id)
        enriched_conversations.append(ConversationResponse(**conv_dict))

    return enriched_conversations

@router.get("/{slug}", response_model=ConversationResponseDTO)
@performance_logger("get_conversation")
def get_conversation(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Use helper for slug-based lookup with access control
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    # Enrich with resource references
    enrichment = _enrich_conversation_response(conversation, db, ecosystem_slug)
    
    # Build response
    response_dict = {
        "id": conversation.id,
        "agent_id": conversation.agent_id,
        "title": conversation.title,
        "status": conversation.status,
        "message_count": conversation.message_count,
        "total_tokens": conversation.total_tokens,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
    }
    response_dict.update(enrichment)

    return ConversationResponseDTO(**response_dict)


class ConversationRenameRequest(BaseModel):
    """Rename a conversation."""
    title: str = Field(..., min_length=1, max_length=300, description="New human-readable conversation title")


class ConversationRenameResponse(BaseModel):
    success: bool
    slug: str
    title: str


@router.patch("/{slug}", response_model=ConversationRenameResponse)
async def rename_conversation(
    slug: str,
    body: ConversationRenameRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Rename a conversation.

    Gated by the *write* predicate (creator or authorized continuer), matching
    the operating-mode endpoint. Updates both ``title`` and the aliased
    ``display_name`` so listings and the chat header stay in sync.
    """
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)

    if not can_user_continue_conversation(user, conversation):
        raise HTTPException(
            status_code=403,
            detail="Only the conversation creator or an authorized continuer can rename it.",
        )

    new_title = (body.title or "").strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")

    conversation.title = new_title
    if hasattr(conversation, "display_name"):
        conversation.display_name = new_title
    conversation.updated_at = datetime.now(timezone.utc)
    db.commit()

    return ConversationRenameResponse(success=True, slug=slug, title=new_title)


@router.post("/{slug}/share", response_model=ConversationShareResponse)
def create_conversation_share(
    slug: str,
    share_request: ConversationShareRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Create or update a share link for a conversation.

    On first issuance (no active hash on the row), returns the raw URL exactly
    once. On subsequent updates of an already-active share, ``share_token``
    and ``share_url`` are ``None`` and ``has_share_link`` signals the link is
    still live — callers that want a fresh URL must DELETE then re-POST to
    rotate.
    """
    from modules.security.token_security import generate_share_token

    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)

    if not _can_manage_conversation_share(user, conversation, db):
        raise HTTPException(status_code=403, detail="You do not have permission to manage sharing for this conversation")

    # Issue a new raw token only if the conversation doesn't already have one.
    # The plaintext is returned to the caller once; the database holds only the hash.
    if conversation.share_link_token_hash:
        raw_token: Optional[str] = None
        issued_url: Optional[str] = None
    else:
        raw_token, token_hash = generate_share_token()
        conversation.share_link_token_hash = token_hash
        issued_url = f"/api/public/conversations/{raw_token}"

    conversation.visibility = share_request.visibility

    if share_request.expires_in_hours:
        conversation.share_link_expires_at = datetime.now(timezone.utc) + timedelta(hours=share_request.expires_in_hours)
    else:
        conversation.share_link_expires_at = None

    if share_request.password:
        conversation.share_link_password_hash = _hash_share_password(share_request.password)
    else:
        conversation.share_link_password_hash = None

    db.commit()
    db.refresh(conversation)

    return ConversationShareResponse(
        visibility=conversation.visibility,
        share_token=raw_token,
        share_url=issued_url,
        has_share_link=bool(conversation.share_link_token_hash),
        expires_at=conversation.share_link_expires_at,
        requires_password=bool(conversation.share_link_password_hash)
    )


class OperatingModeSetRequest(BaseModel):
    """Set (or, with null, clear) the active operating mode on a conversation."""
    mode_slug: Optional[str] = Field(
        None, description="Operating-mode slug to activate, or null to clear."
    )
    pinned: bool = Field(
        False,
        description=(
            "Pin the mode (B-1): withhold the agent's enter_mode/exit_mode tools so it "
            "cannot leave the mode itself — only this endpoint can change it. Ignored when clearing."
        ),
    )


class OperatingModeSetResponse(BaseModel):
    success: bool
    mode_slug: Optional[str] = None
    pinned: Optional[bool] = None
    message: str


@router.put("/{slug}/operating-mode", response_model=OperatingModeSetResponse)
async def set_conversation_operating_mode(
    slug: str,
    mode_request: OperatingModeSetRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Set or clear the active operating mode on a conversation (Capability A / A9).

    The mode lives in ``conversation_metadata["operating_mode"]`` and is read by the
    runtime resolver at the start of each turn, so the change applies from the
    agent's NEXT turn. Gated by the *write* predicate (creator or authorized
    continuer) and additionally by the conversation agent's ``mode_policy`` (a user
    can only put the agent into a mode the agent is allowed to use).
    """
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)

    if not can_user_continue_conversation(user, conversation):
        raise HTTPException(
            status_code=403,
            detail="Only the conversation creator or an authorized continuer can change the operating mode.",
        )

    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
    if agent is None:
        raise HTTPException(status_code=404, detail="Conversation agent not found")

    from modules.conversations.mode_activation import (
        set_operating_mode,
        clear_operating_mode,
        instrument_mode_transition,
    )

    slug_value = (mode_request.mode_slug or "").strip()
    if slug_value:
        result = set_operating_mode(db, agent, conversation, slug_value, pinned=mode_request.pinned)
        action = "entered"
    else:
        result = clear_operating_mode(db, conversation)
        action = "exited"

    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Failed to set operating mode")

    # Durable LogEntry + monitoring event (best-effort; never blocks the response).
    try:
        effective = result.get("mode_slug") or result.get("previous_mode")
        if effective:
            await instrument_mode_transition(db, agent, conversation, effective, action)
    except Exception:
        logger.debug("operating-mode transition instrumentation failed (non-fatal)", exc_info=True)

    return OperatingModeSetResponse(
        success=True,
        mode_slug=result.get("mode_slug"),
        pinned=result.get("pinned"),
        message=result.get("message", "Operating mode updated."),
    )


class OperatingModeEscalationRequest(BaseModel):
    """Approve or deny a pending mode-escalation request (Capability A / C-2)."""
    decision: str = Field(..., description="'approve' or 'deny'")
    pinned: bool = Field(
        True,
        description="When approving, keep the escalated mode pinned (the operator can unpin later via the mode-set endpoint). Ignored on deny.",
    )


@router.post("/{slug}/operating-mode/escalation", response_model=OperatingModeSetResponse)
async def resolve_conversation_mode_escalation(
    slug: str,
    body: OperatingModeEscalationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Approve or deny a pinned agent's mode-escalation request (Capability A / C-2).

    A pinned agent can call ``request_mode_change`` to ask for a wider mode; that
    request rides ``conversation_metadata["mode_escalation"]``. This endpoint is the
    operator's grant: on ``approve`` it sets the requested mode (kept pinned by
    default) via the same A6 helper; on ``deny`` it clears the request. Gated by the
    *write* predicate (creator / authorized continuer), like the mode-set endpoint.
    Applies from the agent's NEXT turn.
    """
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)

    if not can_user_continue_conversation(user, conversation):
        raise HTTPException(
            status_code=403,
            detail="Only the conversation creator or an authorized continuer can resolve a mode escalation.",
        )

    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
    if agent is None:
        raise HTTPException(status_code=404, detail="Conversation agent not found")

    decision = (body.decision or "").strip().lower()
    if decision not in ("approve", "deny"):
        raise HTTPException(status_code=400, detail="decision must be 'approve' or 'deny'")

    from modules.conversations.mode_activation import (
        resolve_mode_escalation,
        instrument_mode_transition,
    )

    result = resolve_mode_escalation(db, agent, conversation, decision, pinned=body.pinned)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error") or "Failed to resolve mode escalation")

    # Durable LogEntry + monitoring event (best-effort; never blocks the response).
    try:
        action = "escalation_approved" if decision == "approve" else "escalation_denied"
        effective = result.get("mode_slug") or result.get("target_mode")
        if effective:
            await instrument_mode_transition(db, agent, conversation, effective, action)
    except Exception:
        logger.debug("mode-escalation instrumentation failed (non-fatal)", exc_info=True)

    return OperatingModeSetResponse(
        success=True,
        mode_slug=result.get("mode_slug"),
        pinned=result.get("pinned"),
        message=result.get("message", "Mode escalation resolved."),
    )


@router.delete("/{slug}/share", status_code=status.HTTP_204_NO_CONTENT)
def revoke_conversation_share(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Revoke any active share link for a conversation."""
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)

    if not _can_manage_conversation_share(user, conversation, db):
        raise HTTPException(status_code=403, detail="You do not have permission to manage sharing for this conversation")

    conversation.visibility = "private"
    conversation.share_link_token_hash = None
    conversation.share_link_expires_at = None
    conversation.share_link_password_hash = None

    db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)

@router.post("/{slug}/messages", response_model=MessageResponseDTO)
@performance_logger("add_message")
async def add_message(
    slug: str,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Add a message to a conversation and generate agent response.

    LOGICAL SECTIONS (232 lines):
    1. Authorization & Validation (lines ~1649-1688)
    2. Agent Retrieval & Lifecycle (lines ~1690-1700)
    3. @Mention Parsing & Conversation Upgrade (lines ~1702-1745)
    4. Graph Executor Execution (lines ~1747-1793)
    5. Post-Execution: Mention Notifications (lines ~1795-1829)
    6. Response Retrieval & Model Observability (lines ~1831-1873)
    """
    # =================================================================
    # SECTION 1: AUTHORIZATION & VALIDATION
    # =================================================================
    # Check if user is superuser - they can add messages in any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id  # Use integer ID for internal operations

    logger.info(f"Adding message to conversation {conversation_id}")

    try:
        tier0_metadata = run_tier0_gate(
            content=message.content,
            ecosystem_id=ecosystem_id,
            conversation_id=conversation_id,
            user_id=user.id,
        )
    except ChatSecurityBlockedError as blocked:
        raise HTTPException(status_code=400, detail=blocked.message)
    if tier0_metadata:
        if not message.metadata:
            message.metadata = {}
        message.metadata["security_tier0"] = tier0_metadata
    if not message.metadata:
        message.metadata = {}
    message.metadata.setdefault(
        "telemetry",
        {
            "modality": "text",
            "surface": "conversation_message",
            "audience": "authenticated",
            "transport": "http",
        },
    )

    # Validate any client-supplied slash commands against the per-conversation
    # catalog. Bad refs go to message.metadata["rejected_commands"] for audit;
    # validated refs land in message.metadata["validated_commands"] for the
    # Phase 4 handlers + graph executor to consume.
    from modules.services.command_intent import attach_validated_commands as _attach_cmds
    message.metadata = _attach_cmds(
        message.metadata,
        db,
        int(conversation.ecosystem_id or ecosystem_id),
        conversation.agent_id,
    )

    # Cross-ecosystem posting: a conversation's own participants (creator /
    # can_continue_user_ids) may always post — cross-ecosystem chat homes the
    # conversation in the agent's ecosystem (see create_conversation). For
    # everyone else it is only allowed for platform/social rooms that allow it
    # by policy.
    if (
        not user.is_superuser
        and int(conversation.ecosystem_id or 0) != int(ecosystem_id)
        and not can_user_continue_conversation(user, conversation)
    ):
        sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
        if not sr:
            raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")

        policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
        post_policy = (policy.get("post") or "").strip()
        membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
        user_memberships = {int(r.ecosystem_id) for r in membership_rows}
        is_member = bool(sr.owner_ecosystem_id is not None and int(sr.owner_ecosystem_id) in user_memberships)
        is_authenticated = True
        allowed = (
            (post_policy == "authenticated_any" and is_authenticated)
            or (post_policy == "ecosystem_members" and is_member)
        )
        # TODO(rooms-public-posting): post_policy == "public" is accepted by the
        # agent-message endpoint (line ~802) but not by user-driven posting paths.
        # If/when we wire anonymous posting (probably with a moderation-agent
        # gate per docs/architecture/GAME_VOICE_PREVIEW_PLAN.md style), accept
        # "public" here too. Until then, surface the not-yet-built status to the
        # user instead of a generic permission denial.
        if not allowed:
            if post_policy == "public":
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "Public (anonymous) posting in this room is configured but not yet "
                        "enabled. Sign in to post, or contact the room owner."
                    ),
                )
            raise HTTPException(status_code=403, detail="You do not have permission to post in this room")

    # Check if user can continue this conversation
    if not user.is_superuser:
        # Platform rooms are designed for broad participation; rely on SocialRoom policy above.
        sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
        if not (sr and sr.scope == "platform"):
            if not can_user_continue_conversation(user, conversation):
                raise HTTPException(status_code=403, detail="You cannot continue this conversation. Only the creator or authorized users can continue it.")
    
    if conversation.status != "active":
        raise HTTPException(status_code=400, detail="Conversation is not active")

    # =============================================================
    # SECTION 2: AGENT RETRIEVAL & LIFECYCLE
    # =============================================================
    # Get agent
    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Lifecycle enforcement: archived/expired agents cannot execute
    try:
        from modules.agents.lifecycle import validate_agent_execution
        validate_agent_execution(agent=agent)
    except ValueError as e:
        error_id = uuid.uuid4().hex[:12]
        logger.warning("Agent lifecycle blocked request: ref=%s error=%s", error_id, e)
        raise HTTPException(
            status_code=403,
            detail=_build_safe_error_message(GENERIC_AGENT_UNAVAILABLE_ERROR, error_id),
        )

    # =============================================================
    # SECTION 3: @MENTION PARSING & CONVERSATION UPGRADE
    # =============================================================
    # Parse @mentions from message content (A2A)
    from modules.services.mention_parser import MentionParser
    from modules.services.conversation_upgrade import ConversationUpgradeService
    
    mentioned_agents_data = []
    try:
        mentions = MentionParser.parse_mentions(
            content=message.content,
            current_ecosystem_id=ecosystem_id,
            db=db
        )
        
        if mentions:
            mentioned_agent_ids = MentionParser.extract_mentioned_agent_ids(mentions)
            logger.info(
                f"Parsed {len(mentions)} @mentions in message: "
                f"{MentionParser.format_mentions_for_display(mentions)}"
            )
            
            # Store mention data for message
            mentioned_agents_data = mentions
            
            # Upgrade conversation to multi-agent if needed
            upgrade_result = ConversationUpgradeService.upgrade_to_multi_agent(
                conversation=conversation,
                mentioned_agent_ids=mentioned_agent_ids,
                db=db
            )
            
            if upgrade_result["upgraded"]:
                logger.info(
                    f"Upgraded conversation {conversation_id} from {upgrade_result['previous_type']} "
                    f"to {upgrade_result['new_type']} (added {upgrade_result['participants_added']} participants)"
                )
            else:
                logger.info(
                    f"Added {upgrade_result['participants_added']} mentioned agents "
                    f"to conversation {conversation_id} (type: {upgrade_result['new_type']}, "
                    f"workflow_available: {upgrade_result['workflow_available']})"
                )
            
    except Exception as e:
        logger.error(f"Failed to process @mentions: {e}", exc_info=True)
        # Non-fatal error - continue with message creation

    # =============================================================
    # SECTION 4: GRAPH EXECUTOR EXECUTION
    # =============================================================
    # Unified execution: route through the same LangGraph pipeline as streaming.
    # IMPORTANT: ConversationGraphExecutor persists both the user and assistant messages.
    from modules.conversations.graph_executor import ConversationGraphExecutor

    executor = ConversationGraphExecutor(db)
    response_parts: List[str] = []
    from modules.conversations.chat_surface import (
        ChatSurface,
        default_turn_metadata,
    )
    _buffered_metadata = default_turn_metadata(
        ChatSurface.AUTH_BUFFERED,
        extra={
            **(message.metadata or {}),
            "has_mentions": len(mentioned_agents_data) > 0,
            "mention_count": len(mentioned_agents_data),
            "mentioned_agents": mentioned_agents_data,
        },
    )

    # Phase 4: prepend the slash-command intent prefix to the user message,
    # same as the streaming handler. /config applies its override here.
    from modules.services.command_handlers import synthesize_command_intent_prefix
    _cmd_prefix = synthesize_command_intent_prefix(
        (message.metadata or {}).get("validated_commands"),
        db,
        int(conversation.ecosystem_id or ecosystem_id),
        conversation.id,
        conversation.agent_id,
    )
    _user_message_for_turn = (
        f"{_cmd_prefix}\n\n{message.content}" if _cmd_prefix else message.content
    )

    try:
        async for chunk in executor.execute_turn(
            conversation=conversation,
            user_message=_user_message_for_turn,
            user=user,
            metadata=_buffered_metadata,
        ):
            if isinstance(chunk, dict) and chunk.get("type") == "message" and chunk.get("content"):
                response_parts.append(str(chunk["content"]))
    except Exception as e:
        # Map known limitation states to appropriate HTTP responses
        try:
            from modules.providers.llm_errors import LLMRateLimitedError, LLMAuthenticationError
            from modules.conversations.consent_gate import AgentConsentNotGrantedError

            if isinstance(e, AgentConsentNotGrantedError):
                # Agent hasn't completed (or has declined) consent — surface as
                # 403 with the structured body so callers (and operators)
                # can see the consent state and the recovery path.
                raise HTTPException(
                    status_code=403,
                    detail=e.to_response_body(),
                ) from e

            if isinstance(e, LLMRateLimitedError):
                retry_after_s = getattr(e, "retry_after_s", None)
                headers = {}
                if isinstance(retry_after_s, (int, float)) and retry_after_s > 0:
                    headers["Retry-After"] = str(int(retry_after_s))
                raise HTTPException(
                    status_code=429,
                    detail="Model request rate limited. Please retry shortly.",
                    headers=headers or None,
                ) from e

            if isinstance(e, LLMAuthenticationError):
                raise HTTPException(
                    status_code=503,
                    detail="Model provider authentication is unavailable.",
                ) from e
        except HTTPException:
            raise
        except Exception:
            pass

        raise

    response_text = "".join(response_parts).strip()

    # =============================================================
    # SECTION 5: POST-EXECUTION: MENTION NOTIFICATIONS
    # =============================================================
    # Retrieve the user message persisted by the unified executor (for mention notifications, auditability, etc.)
    persisted_user_message = (
        db.query(Message)
        .filter(Message.conversation_id == conversation.id, Message.role == "user")
        .order_by(Message.created_at.desc())
        .first()
    )

    # Notify mentioned agents after persistence so notifications can reference a real Message row
    if mentioned_agents_data and persisted_user_message:
        try:
            from modules.services.agent_mention_notification import AgentMentionNotificationService

            notification_result = await AgentMentionNotificationService.notify_mentioned_agents(
                mentions=mentioned_agents_data,
                conversation=conversation,
                message=persisted_user_message,
                db=db,
            )

            if notification_result.get("notified"):
                logger.info(
                    f"Notified {len(notification_result['notified'])} mentioned agents "
                    f"in conversation {conversation_id}"
                )

            if notification_result.get("failed"):
                logger.warning(
                    f"Failed to notify {len(notification_result['failed'])} agents "
                    f"in conversation {conversation_id}"
                )
        except Exception as e:
            logger.warning("Mention notifications failed (non-fatal): %s", str(e))

    # =============================================================
    # SECTION 6: RESPONSE RETRIEVAL & MODEL OBSERVABILITY
    # =============================================================
    # The LangGraph executor persists the assistant message; return the latest assistant message for convenience.
    agent_response = (
        db.query(Message)
        .filter(Message.conversation_id == conversation.id, Message.role == "assistant")
        .order_by(Message.created_at.desc())
        .first()
    )
    if not agent_response:
        # Fallback for safety (should be rare)
        agent_response = Message(
            conversation_id=conversation_id,
            sender="agent",
            sender_type="agent",
            sender_id=agent.id,
            content=response_text,
            content_type="text",
            role="assistant",
            tokens_used=0,
            model_used=agent.model,
            provider_used=agent.provider,
            message_metadata={"agent_id": agent.id, "agent_name": agent.name},
        )
        db.add(agent_response)
        db.commit()
        db.refresh(agent_response)
    db.refresh(agent_response)

    # Opportunistic model observability: mark the used model as seen and refresh pricing/caps if possible
    try:
        if agent_response.provider_used and agent_response.model_used:
            get_model_discovery_service(db).observe_model_use(
                ecosystem_id=ecosystem_id,
                provider=agent_response.provider_used,
                model_name=agent_response.model_used,
                model_id=None,
                agent_id=conversation.agent_id,
                conversation_id=conversation.id,
                message_id=agent_response.id,
                metadata={"streaming_type": "non_stream"},
            )
    except Exception as e:
        logger.warning("Model observe-on-use failed (non-fatal): %s", str(e))
    
    logger.info(f"Added message to conversation {conversation_id}")
    # Build the DTO explicitly: returning the ORM row would make Pydantic
    # read ``Message.metadata`` (the SQLAlchemy declarative ``MetaData()``
    # registry on the Base class) instead of ``message.message_metadata``.
    # ``include_internal=True`` preserves the prior pass-through behaviour
    # for failure-intercepted / empty assistant rows the executor may have
    # persisted (e.g. activity_blocked turns).
    return _build_message_response_dtos(
        db, conversation, [agent_response], include_internal=True
    )[0]

@router.post("/{slug}/messages/save", response_model=MessageResponseDTO)
@performance_logger("save_message")
async def save_message(
    slug: str,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = conversation.id
    logger.info(f"Saving message to conversation {conversation_id}")
    
    if conversation.status != "active":
        raise HTTPException(status_code=400, detail="Conversation is not active")

    # Build the user row through the canonical factory so sender,
    # sender_type, sender_id, role, and conversation_type are set
    # uniformly across every save path.
    from modules.conversations.message_builder import MessageBuilder
    saved_message = MessageBuilder.from_user(
        user,
        message.content,
        conversation=conversation,
        content_type=message.content_type,
        message_metadata=message.metadata or {},
    )
    db.add(saved_message)
    db.commit()
    db.refresh(saved_message)

    # Auto-title from the first user message while the title is still a
    # system-assigned placeholder. Deterministic (no LLM); skips internal
    # conversation types. Never overwrites an explicit title or a user rename.
    from modules.conversations.actor_envelope import INTERNAL_CONVERSATION_TYPES
    from modules.conversations.title_utils import (
        derive_conversation_title,
        is_default_title,
    )
    if (
        conversation.conversation_type not in INTERNAL_CONVERSATION_TYPES
        and is_default_title(conversation.title)
    ):
        derived_title = derive_conversation_title(message.content)
        if derived_title:
            conversation.title = derived_title
            if hasattr(conversation, "display_name"):
                conversation.display_name = derived_title

    # `Conversation.message_count` is auto-synced by the model trigger
    # at modules/models/__init__.py:_register_conversation_counter_events;
    # no manual increment needed. updated_at is touched here for the
    # listing's "recently updated" sort even though the trigger also
    # bumps last_activity_at.
    conversation.updated_at = datetime.now(timezone.utc)
    db.commit()
    
    logger.info(f"Saved message to conversation {conversation_id}")
    # See the matching comment in ``add_message``: returning the ORM row
    # would make Pydantic read ``Message.metadata`` (SQLAlchemy declarative
    # registry) instead of ``message.message_metadata``.
    return _build_message_response_dtos(
        db, conversation, [saved_message], include_internal=True
    )[0]


class TruncateFromMessageResponse(BaseModel):
    success: bool
    deleted_count: int
    conversation_slug: str


@router.post("/{slug}/messages/{message_id}/truncate", response_model=TruncateFromMessageResponse)
async def truncate_conversation_from_message(
    slug: str,
    message_id: int,
    include_target: bool = Query(
        True,
        description=(
            "Delete the target message itself too (edit-and-resend). False keeps "
            "it and drops only later turns (regenerate the assistant reply)."
        ),
    ),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete a message and every message after it in the conversation.

    The server-side half of edit-and-resend / regenerate. The UI already drops
    the superseded tail locally, but without this the rows survived in the DB and
    reappeared on reload (history desync). Gated by the *write* predicate
    (creator or authorized continuer), matching the other mutation routes.

    Rows are deleted one at a time rather than via a bulk ``DELETE`` so the
    Conversation counter trigger (``modules/models/__init__.py``) fires per row
    and recomputes ``message_count`` / ``last_activity_at`` honestly.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)

    if not can_user_continue_conversation(user, conversation):
        raise HTTPException(
            status_code=403,
            detail="Only the conversation creator or an authorized continuer can edit its history.",
        )

    target = (
        db.query(Message)
        .filter(Message.id == message_id, Message.conversation_id == conversation.id)
        .first()
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Message not found in this conversation")

    id_filter = Message.id >= message_id if include_target else Message.id > message_id
    # Delete tail-first so per-row ORM deletes (which fire the counter trigger)
    # never transiently violate ordering assumptions.
    to_delete = (
        db.query(Message)
        .filter(Message.conversation_id == conversation.id, id_filter)
        .order_by(Message.id.desc())
        .all()
    )
    for row in to_delete:
        db.delete(row)

    conversation.updated_at = datetime.now(timezone.utc)
    db.commit()

    return TruncateFromMessageResponse(
        success=True,
        deleted_count=len(to_delete),
        conversation_slug=getattr(conversation, "slug", None) or slug,
    )


@router.get("/{slug}/commands")
def list_chat_commands(
    slug: str,
    q: Optional[str] = Query(None, description="Fuzzy filter across name/ref/description/tags"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Slash-command catalog for the given conversation.

    Returns a merged, ranked list of skills + workflows + MCP tools + built-in
    chat-control commands, scoped to the conversation's ecosystem and (for
    tools) the active agent. Powers the `/` autocomplete in GameChatInput.
    """
    from modules.schemas.chat_commands import CommandCatalogResponse
    from modules.services.command_catalog import CommandCatalogService

    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    # Scope the catalog to the conversation's ecosystem (handles cross-eco chat
    # where the user's header ecosystem differs from the conversation owner's).
    catalog_ecosystem_id = int(conversation.ecosystem_id or ecosystem_id)
    catalog = CommandCatalogService(db, catalog_ecosystem_id)
    items = catalog.build(agent_id=conversation.agent_id, query=q, limit=limit)
    return CommandCatalogResponse(items=items, total=len(items), query=q)


@router.get("/{slug}/can-continue")
@performance_logger("check_can_continue_conversation")
def check_can_continue_conversation(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Check if the current user can continue a conversation."""
    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id
    logger.info(f"check_can_continue_conversation called for conversation {conversation_id} by user {user.id} (superuser: {user.is_superuser})")

    post_disabled_reason = None
    # Superusers can always continue
    if user.is_superuser:
        can_continue = True
    elif (
        int(conversation.ecosystem_id or 0) != int(ecosystem_id)
        and not can_user_continue_conversation(user, conversation)
    ):
        # Cross-ecosystem participation by non-participants is only supported
        # for SocialRoom conversations that allow posting by policy. The
        # conversation's own participants (creator / can_continue_user_ids)
        # fall through to the standard check below — cross-ecosystem chat
        # homes the conversation in the agent's ecosystem.
        sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
        if not sr:
            raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")

        policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
        post_policy = (policy.get("post") or "").strip()
        membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
        user_memberships = {int(r.ecosystem_id) for r in membership_rows}
        is_member = bool(sr.owner_ecosystem_id is not None and int(sr.owner_ecosystem_id) in user_memberships)
        is_authenticated = True
        can_continue = (
            (post_policy == "authenticated_any" and is_authenticated)
            or (post_policy == "ecosystem_members" and is_member)
        )
        # TODO(rooms-public-posting): post_policy == "public" is configured here
        # but anonymous posting isn't wired (see line ~3700). Surface that as a
        # "coming soon" hint so the UI can show a proper banner instead of a
        # disabled composer with no explanation.
        post_disabled_reason = (
            "anonymous_posting_not_yet_enabled" if post_policy == "public" and not can_continue else None
        )
    else:
        can_continue = can_user_continue_conversation(user, conversation)
        post_disabled_reason = None
    logger.info(f"can_user_continue_conversation returned: {can_continue}")

    result = {
        "can_continue": can_continue,
        "conversation_id": conversation_id,
        "slug": slug,
        "user_id": user.id,
        "is_superuser": user.is_superuser,
        "created_by_user_id": conversation.created_by_user_id,
        "can_continue_user_ids": conversation.can_continue_user_ids or [],
        "post_disabled_reason": post_disabled_reason,
    }

    logger.info(f"Returning result: {result}")
    return result

@router.get("/{slug}/stats")
@performance_logger("get_conversation_stats")
def get_conversation_stats(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Get conversation statistics including token usage, file count, and tools."""
    try:
        # Get conversation by slug
        conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)
        conversation_id = conversation.id
        
        # Get agent and tools count
        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        tools_count = 0
        if agent and agent.tools:
            tools_count = len(agent.tools) if isinstance(agent.tools, list) else 0
        
        # Get file count for this conversation
        from modules.models import Content
        file_count = db.query(Content).filter(
            Content.conversation_id == conversation_id,
            Content.ecosystem_id == ecosystem_id
        ).count()
        
        # Get model context capabilities if available
        model_context_limit = 128000  # Default
        model_metadata = {}
        if agent and agent.model and agent.provider:
            try:
                from modules.providers.capability_detector import CapabilityDetector
                
                # Try to fetch actual model metadata from the provider
                try:
                    from modules.providers.factory import ProviderFactory
                    provider_client = ProviderFactory.get_llm_client(
                        ecosystem_id=ecosystem_id,
                        provider=agent.provider,
                        model=agent.model
                    )
                    if provider_client and hasattr(provider_client, 'get_model_metadata'):
                        model_metadata = provider_client.get_model_metadata(agent.model) or {}
                        logger.debug(f"Fetched model metadata for {agent.provider}/{agent.model}: context_length={model_metadata.get('context_length')}")
                except Exception as meta_error:
                    logger.debug(f"Could not fetch model metadata: {meta_error}")
                
                # Now detect context caps with real metadata
                context_caps = CapabilityDetector.detect_context_caps(
                    agent.provider, 
                    agent.model, 
                    model_metadata
                )
                if context_caps:
                    model_context_limit = context_caps.max_context
                    logger.debug(f"Detected context caps for {agent.provider}/{agent.model}: max_context={model_context_limit}")
            except Exception as e:
                logger.warning(f"Could not detect context caps for {agent.provider}/{agent.model}: {e}")
        
        # Calculate comprehensive token usage for full context window
        context_analysis = _calculate_full_context_tokens(conversation_id, agent, db)
        current_tokens = context_analysis["total_tokens"]
        
        # Use the model_context_limit from CapabilityDetector (more accurate) if it's larger
        # than the one from comprehensive token counter (which uses a hardcoded dictionary)
        comprehensive_context_limit = context_analysis["context_limit"]
        final_context_limit = max(model_context_limit, comprehensive_context_limit)
        
        # Recalculate usage percentage with accurate context limit
        usage_percentage = (current_tokens / final_context_limit * 100) if final_context_limit > 0 else 0.0
        
        from modules.services.chat_session_hud_service import build_chat_session_hud

        hud = build_chat_session_hud(
            db,
            conversation=conversation,
            agent=agent,
            viewer=user,
            include_action_quota=True,
            include_cost=True,
        ).to_dict()

        return {
            "conversation_id": conversation_id,
            "current_tokens": current_tokens,
            "model_context_limit": final_context_limit,  # Use the more accurate limit
            "tools_count": tools_count,
            "file_count": file_count,
            "context_usage_percentage": usage_percentage,  # Use recalculated percentage
            "token_breakdown": context_analysis["breakdown"].__dict__ if context_analysis["breakdown"] else None,
            "conversation_history_count": context_analysis["conversation_history_count"],
            "tool_schema_count": context_analysis["tool_count"],
            "hud": hud,
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting conversation stats: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


@router.get("/{slug}/attachments")
@performance_logger("get_conversation_attachments")
def get_conversation_attachments(
    slug: str,
    include_deleted: bool = Query(False, description="Include soft-deleted attachments"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """List attachments (Content rows + size) tied to a single conversation.

    Drives the attachment manager UI (delete/restore individual files inside
    a conversation). Soft-deleted rows are filtered out by default; pass
    include_deleted=true to surface them with their deleted_at timestamp.
    """
    from modules.models import Content, FileRecord
    from modules.utils.resource_reference import create_resource_reference

    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)

    q = db.query(Content).filter(
        Content.conversation_id == conversation.id,
        Content.ecosystem_id == ecosystem_id,
    )
    if not include_deleted:
        q = q.filter(Content.deleted_at.is_(None))

    rows = q.order_by(Content.uploaded_at.desc()).all()

    # Resolve sizes via FileRecord.canonical_key == Content.path. One round-trip.
    paths = [c.path for c in rows if c.path]
    file_meta: Dict[str, Dict[str, Any]] = {}
    if paths:
        for fr in db.query(FileRecord).filter(
            FileRecord.ecosystem_id == ecosystem_id,
            FileRecord.canonical_key.in_(paths),
        ).all():
            file_meta[fr.canonical_key] = {
                "size_bytes": int(fr.size_bytes or 0),
                "content_type": fr.content_type,
                "lf_kind": fr.lf_kind,
                "legal_hold": bool(fr.lf_legal_hold),
            }

    items: List[Dict[str, Any]] = []
    total_bytes = 0
    for c in rows:
        meta = file_meta.get(c.path or "", {})
        size_bytes = int(meta.get("size_bytes", 0))
        if c.deleted_at is None:
            total_bytes += size_bytes
        items.append({
            "content_id": c.id,
            "filename": c.filename,
            "uploaded_at": c.uploaded_at.isoformat() if c.uploaded_at else None,
            "size_bytes": size_bytes,
            "content_type": meta.get("content_type"),
            "lf_kind": meta.get("lf_kind"),
            "legal_hold": meta.get("legal_hold", False),
            "deleted_at": c.deleted_at.isoformat() if c.deleted_at else None,
            "deleted_reason": c.deleted_reason,
            "vector_processing_status": c.vector_processing_status,
        })

    return {
        "conversation_id": conversation.id,
        "conversation_slug": slug,
        "total_count": len(items),
        "live_count": sum(1 for i in items if i["deleted_at"] is None),
        "live_size_bytes": total_bytes,
        "attachments": items,
    }


async def _hard_purge_conversation_async(
    db: Session,
    conversation: Conversation,
    ecosystem_id: int,
    purge_attachments: bool = True,
) -> Dict[str, int]:
    """Destructively remove a conversation and (optionally) its chat attachments.

    Cascade order matters — kids must die before parents while messages.conversation_id
    has no DB-level CASCADE (FK migration is deferred until alembic heads merge):

        1. Hard-purge chat-attachment Content (storage object + RAG cleanup +
           Content row) via the existing _hard_purge_content_async cascade.
           Library content (lf_kind != 'chat_attachment') is left orphaned
           with conversation_id NULLed — it survives because the Content
           model has SET NULL semantics for that FK conceptually (FK clause
           updated in this PR, but until the migration lands we NULL it
           manually here).
        2. Detach surviving Content rows from this conversation.
        3. Cancel pending RAG / processing tasks tied to messages.
        4. Delete dependent rows (messages, scratchpad, analytics, participants,
           notifications, mcp_call_log, etc.). Tables with explicit CASCADE
           FKs cascade automatically when the conversation row is deleted;
           the rest get explicit deletes here.
        5. Delete the conversation row.

    `purge_attachments=False` skips step 1 — attachments are merely detached
    via step 2 and survive in the library. Used when an admin wants to
    "delete the conversation but keep the artifacts".

    Returns a counter dict for the response body.
    """
    from modules.models import Content, Message
    from modules.api.content import _hard_purge_content_async

    counts = {
        "attachments_purged": 0,
        "attachments_detached": 0,
        "messages_deleted": 0,
    }

    # 1. Walk attachments
    attachments = db.query(Content).filter(
        Content.conversation_id == conversation.id,
        Content.ecosystem_id == ecosystem_id,
    ).all()

    for content in attachments:
        # Skip rows already mid-purge or already gone
        if content.purged_at is not None:
            continue

        is_chat_attachment = False
        if content.path:
            from modules.models import FileRecord
            fr = db.query(FileRecord).filter(
                FileRecord.canonical_key == content.path,
                FileRecord.ecosystem_id == ecosystem_id,
            ).first()
            if fr is not None and fr.lf_kind == "chat_attachment":
                is_chat_attachment = True
            if fr is not None and fr.lf_legal_hold:
                # Legal hold blocks purge; just detach so the file row survives
                content.conversation_id = None
                counts["attachments_detached"] += 1
                continue

        if purge_attachments and is_chat_attachment:
            try:
                await _hard_purge_content_async(db, content, ecosystem_id)
                counts["attachments_purged"] += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Conversation purge: failed to hard-purge content %s: %s",
                    content.id, exc,
                )
                # Fallback: detach so we don't leave a dangling FK
                content.conversation_id = None
                counts["attachments_detached"] += 1
        else:
            content.conversation_id = None
            counts["attachments_detached"] += 1

    db.flush()

    # 2. Drop messages explicitly (FK CASCADE migration is deferred).
    deleted_msgs = db.query(Message).filter(
        Message.conversation_id == conversation.id
    ).delete(synchronize_session=False)
    counts["messages_deleted"] = int(deleted_msgs or 0)

    # 3. Drop the conversation row. Sibling tables that already have
    #    ondelete=CASCADE on conversation_id (participants, scratchpad,
    #    chunkcitation, social_room, conversation_memory, a2a_task,
    #    artifact_files) cascade here. Tables with SET NULL (audit_log,
    #    cost_transaction, voice_session, sub_agent_execution, federated
    #    invocation traces) also handle themselves.
    db.delete(conversation)
    db.commit()

    logger.info(
        "Conversation %s (slug=%s) hard-purged: %s",
        conversation.id, conversation.slug, counts,
    )
    return counts


@router.delete(
    "/{slug}",
    status_code=status.HTTP_200_OK,
    responses={
        404: {"description": "Conversation not found"},
        423: {"description": "An attachment is under legal hold"},
    },
)
async def delete_conversation(
    slug: str,
    hard: bool = Query(False, description="Hard-purge immediately. False archives instead."),
    keep_attachments: bool = Query(False, description="On hard-purge, leave attachments orphaned in library instead of purging chat_attachments."),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Delete a conversation.

    Default (`hard=false`) marks the conversation `status='deleted'` and
    `archived_at=now()` — recoverable via existing archive flows.

    `?hard=true` runs the destructive cascade: hard-purges chat attachments
    (with their storage objects + vector chunks/docs), detaches library
    content (`lf_kind != 'chat_attachment'`), drops messages, then deletes
    the conversation row. Reserved for admin-initiated force-delete and
    GDPR purges. Caller is responsible — the bytes are gone.

    `?hard=true&keep_attachments=true` keeps every attachment around in
    the library (just detaches `conversation_id`) and only drops the
    conversation + messages.

    Refused with 423 Locked if any attachment FileRecord has
    `lf_legal_hold=true` (its row will be detached but not purged, and
    the conversation purge will refuse to proceed).
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)

    # Legal-hold pre-check: if any attachment is held, refuse hard-purge
    if hard:
        from modules.models import Content, FileRecord
        held = (
            db.query(FileRecord)
            .join(Content, Content.path == FileRecord.canonical_key)
            .filter(
                Content.conversation_id == conversation.id,
                Content.ecosystem_id == ecosystem_id,
                FileRecord.lf_legal_hold == True,  # noqa: E712
            )
            .first()
        )
        if held is not None:
            raise HTTPException(
                status_code=423,
                detail=(
                    "Conversation has an attachment under legal hold "
                    "(FileRecord.lf_legal_hold=true). Lift the hold first "
                    "or pass keep_attachments=true to detach instead."
                ),
            )

        try:
            counts = await _hard_purge_conversation_async(
                db, conversation, ecosystem_id,
                purge_attachments=not keep_attachments,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error(f"Hard purge failed for conversation {slug}: {exc}", exc_info=True)
            raise HTTPException(status_code=500, detail="Failed to hard-purge conversation")
        return {
            "message": "Conversation permanently purged",
            "slug": slug,
            "hard": True,
            **counts,
        }

    # Soft-delete path: mark deleted + archived_at; keep row + attachments
    if conversation.status == "deleted":
        return {
            "message": "Conversation already soft-deleted",
            "slug": slug,
            "status": "deleted",
        }

    conversation.status = "deleted"
    conversation.archived_at = datetime.now(timezone.utc)
    if hasattr(conversation, "lifecycle_status"):
        conversation.lifecycle_status = "archived"
    db.commit()

    return {
        "message": "Conversation soft-deleted (recoverable via archive)",
        "slug": slug,
        "status": "deleted",
        "archived_at": conversation.archived_at.isoformat(),
    }


@router.post("/{slug}/resume")
async def resume_conversation(
    slug: str,
    action: str = Query(..., description="Action: 'approve' or 'deny'"),
    thread_id: Optional[str] = Query(None, description="Thread ID from interrupt"),
    notification_id: Optional[int] = Query(None, description="Notification ID"),
    approval_id: Optional[int] = Query(None, description="Alias for notification_id used by approval UI surfaces"),
    reason: Optional[str] = Query(None, description="Optional approval or denial reason"),
    ecosystem_id: int = Query(..., description="Ecosystem ID"),
    db: Session = Depends(get_db),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> Dict[str, Any]:
    """
    Resume a paused conversation execution after tool approval/denial.

    Supports both human and agent reviewers.
    Human users: Must be authenticated via current_active_user
    Agents: Must provide valid internal JWT in Authorization header
    """
    try:
        from modules.api.internal_auth import verify_internal_jwt
        from modules.services.runtime_approval_service import ConversationApprovalDecisionService

        # Try to get user from auth (for human approvals)
        reviewer_user_id = None
        reviewer_agent_id = None

        # Try agent authentication first (check Authorization header for internal JWT)
        if authorization and authorization.startswith("Bearer "):
            token = authorization[7:]
            try:
                jwt_payload = verify_internal_jwt(token)
                reviewer_agent_id = jwt_payload.get("agent_id")
                logger.info(f"Resume request from agent {reviewer_agent_id}")
            except Exception:
                # Not a valid agent JWT, try user auth below
                pass

        # If no agent authentication, try user authentication (regular JWT)
        if not reviewer_agent_id and authorization and authorization.startswith("Bearer "):
            try:
                import jwt
                from modules.api.auth import SECRET
                from modules.models import User
                token = authorization[7:]
                payload = jwt.decode(token, SECRET, algorithms=["HS256"])
                user_id = int(payload.get("sub"))
                user = db.query(User).filter(User.id == user_id).first()
                if user:
                    reviewer_user_id = user.id
                    logger.info(f"Resume request from human user {reviewer_user_id}")
            except Exception:
                pass

        # If still no reviewer found, require authentication
        if not reviewer_user_id and not reviewer_agent_id:
            raise HTTPException(
                status_code=401,
                detail="Authentication required (user session or agent JWT in Authorization header)"
            )

        # Get conversation by slug
        conversation = db.query(Conversation).filter(
            Conversation.slug == slug,
            Conversation.ecosystem_id == ecosystem_id
        ).first()

        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        service = ConversationApprovalDecisionService(db)
        return await service.decide(
            action=action,
            ecosystem_id=ecosystem_id,
            conversation=conversation,
            thread_id=thread_id,
            notification_id=notification_id,
            approval_id=approval_id,
            reviewer_user_id=reviewer_user_id,
            reviewer_agent_id=reviewer_agent_id,
            reason=reason,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to resume conversation {slug}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail="Failed to resume execution"
        )

@router.get("/{slug}/messages", response_model=List[MessageResponseDTO])
@performance_logger("get_messages")
def get_messages(
    slug: str,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    # Get conversation by slug with access control
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id

    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
        .offset(offset)
        .limit(limit)
        .all()
    )

    return _build_message_response_dtos(db, conversation, messages, include_costs=True)


def _resolve_tools_used(
    tools_used: Optional[List],
    tool_usage_details: Optional[List],
) -> Optional[List]:
    """Backfill legacy tools_used from tool_usage_details when empty."""
    if tools_used:
        return tools_used
    if not tool_usage_details or not isinstance(tool_usage_details, list):
        return tools_used
    names = [
        detail.get("tool_name")
        for detail in tool_usage_details
        if isinstance(detail, dict) and detail.get("tool_name")
    ]
    return names or tools_used


def _build_message_response_dtos(
    db: Session,
    conversation: Conversation,
    messages: List[Message],
    include_internal: bool = False,
    include_costs: bool = False,
) -> List[MessageResponseDTO]:
    """Shared DTO builder for message list endpoints.

    Args:
        db: Database session
        conversation: The conversation these messages belong to
        messages: List of Message objects to convert
        include_internal: If False (default), filters out platform debris
            (LLM-failure markers, empty content) and internal system
            messages like context_reset_summary. The auth and public
            transcript surfaces should look the same — no debris on either,
            no asymmetry between signed-in and signed-out viewers. Set
            True only from admin/forensic call sites.
        include_costs: If True, populate per-message cost_usd/cost_status via
            the record-first cost resolver. Opt-in because it does an extra
            cost-record query; enable on read paths (message list/window), not
            the streaming/save hot path.
    """
    from modules.conversations.visibility import is_real_message

    costs_by_msg: Dict[int, Any] = {}
    if include_costs:
        try:
            from modules.services.llm_cost_service import resolve_message_costs

            costs_by_msg = resolve_message_costs(db, messages)
        except Exception:
            logger.debug("per-message cost resolution failed (non-fatal)", exc_info=True)
            costs_by_msg = {}

    result: List[MessageResponseDTO] = []
    for msg in messages:
        # Filter out platform debris and internal system messages unless
        # explicitly requested. Two separate concerns:
        #   1. is_real_message hides failure-intercept markers and empty
        #      rows — same rule as the public transcript endpoint and the
        #      Conversation.message_count counter trigger.
        #   2. context_reset_summary hides the internal context-management
        #      summaries injected by the conversation summarizer; they
        #      have real content but are not part of the user-visible
        #      conversation.
        if not include_internal:
            if not is_real_message(msg):
                continue
            metadata = msg.message_metadata or {}
            if metadata.get("context_reset_summary"):
                continue
        sender_info = None

        if msg.sender == "user":
            if msg.message_metadata and "user_id" in msg.message_metadata:
                user_id_for_lookup = msg.message_metadata.get("user_id")
            elif msg.sender_id:
                user_id_for_lookup = msg.sender_id
            else:
                user_id_for_lookup = None

            user_info = db.query(User).filter(User.id == user_id_for_lookup).first() if user_id_for_lookup else None

            # For system-initiated conversations (background tasks, automated processes),
            # show "System" instead of "Unknown User" when no user is associated
            if user_info:
                display_name = (
                    f"{user_info.first_name} {user_info.last_name}".strip()
                    if (user_info.first_name or user_info.last_name)
                    else user_info.username
                )
                sender_info = {
                    "type": "user",
                    "id": user_info.id,
                    "name": user_info.username,
                    "display_name": display_name,
                }
            elif conversation.created_by_user_id is None and not user_id_for_lookup:
                # System-initiated conversation - no human user involved
                sender_info = {
                    "type": "system",
                    "id": None,
                    "name": "System",
                    "display_name": "Automated Process",
                }
            else:
                # User was expected but not found
                sender_info = {
                    "type": "user",
                    "id": None,
                    "name": "Unknown User",
                    "display_name": "Unknown User",
                }
        elif msg.sender == "agent":
            if msg.source_agent_id:
                agent_id_for_lookup = msg.source_agent_id
            elif msg.sender_id and msg.sender_type == "agent":
                agent_id_for_lookup = msg.sender_id
            elif msg.message_metadata and "agent_id" in msg.message_metadata:
                agent_id_for_lookup = msg.message_metadata.get("agent_id")
            else:
                agent_id_for_lookup = conversation.agent_id

            agent_info = db.query(Agent).filter(Agent.id == agent_id_for_lookup).first()
            sender_info = {
                "type": "agent",
                "id": agent_info.id if agent_info else None,
                "agent_id": agent_info.id if agent_info else None,
                "name": agent_info.name if agent_info else "Unknown Agent",
                "display_name": agent_info.name if agent_info else "Unknown Agent",
            }
        elif msg.sender == "system":
            sender_info = {"type": "system", "name": "System", "display_name": "System"}

        tool_usage_details = msg.tool_usage_details
        if not tool_usage_details and msg.message_metadata:
            tool_usage_details = msg.message_metadata.get("tool_usage_details")

        reasoning_details = msg.reasoning_details
        if not reasoning_details and msg.message_metadata:
            reasoning_details = msg.message_metadata.get("reasoning_details")

        raw_response = msg.raw_response
        if not raw_response and msg.message_metadata:
            raw_response = msg.message_metadata.get("raw_response")

        tools_used = _resolve_tools_used(msg.tools_used, tool_usage_details)

        computed_cost = costs_by_msg.get(msg.id) if include_costs else None
        cost_usd = computed_cost.cost_usd if computed_cost else None
        cost_status = computed_cost.status if computed_cost else None

        result.append(
            MessageResponseDTO(
                id=msg.id,
                conversation_id=msg.conversation_id,
                sender=msg.sender,
                content=msg.content,
                content_type=msg.content_type,
                role=msg.role,
                tokens_used=msg.tokens_used,
                model_used=msg.model_used,
                provider_used=msg.provider_used,
                response_time_ms=msg.response_time_ms,
                reasoning=msg.reasoning,
                confidence=msg.confidence,
                tools_used=tools_used,
                created_at=msg.created_at,
                sender_info=sender_info,
                tool_usage_details=tool_usage_details,
                has_tool_usage=bool(tool_usage_details and len(tool_usage_details) > 0),
                reasoning_details=reasoning_details,
                has_reasoning=bool(reasoning_details),
                raw_response=raw_response,
                # Curator context fields for frontend filtering
                display_hints=msg.display_hints,
                metadata=msg.message_metadata,
                artifacts=msg.artifacts,
                cost_usd=cost_usd,
                cost_status=cost_status,
            )
        )
    return result


@router.get("/{slug}/messages/window", response_model=MessageWindowResponseDTO)
@performance_logger("get_messages_window")
def get_messages_window(
    slug: str,
    limit: int = 200,
    anchor_message_id: Optional[int] = None,
    before_message_id: Optional[int] = None,
    after_message_id: Optional[int] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    limit = int(max(1, min(limit, 500)))

    # Get conversation by slug with access control
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id

    # Additional cross-ecosystem permission checks for social rooms. The
    # conversation's own participants (creator / can_continue_user_ids) are
    # exempt — cross-ecosystem chat homes the conversation in the agent's
    # ecosystem (see create_conversation).
    if (
        not user.is_superuser
        and int(conversation.ecosystem_id or 0) != int(ecosystem_id)
        and not can_user_continue_conversation(user, conversation)
    ):
        sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
        if not sr:
            raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")

        policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
        discover = (policy.get("discover") or "").strip()
        membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
        user_memberships = {int(r.ecosystem_id) for r in membership_rows}
        is_member = bool(sr.owner_ecosystem_id is not None and int(sr.owner_ecosystem_id) in user_memberships)
        is_authenticated = True
        allowed = (
            (discover == "public")
            or (discover == "authenticated_any" and is_authenticated)
            or (discover == "ecosystem_members" and is_member)
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="You do not have access to this conversation")

    total_count = int(
        db.query(sa.func.count(Message.id)).filter(Message.conversation_id == conversation_id).scalar() or 0
    )

    def _get_anchor_row(mid: int) -> Optional[tuple[datetime, int]]:
        row = (
            db.query(Message.created_at, Message.id)
            .filter(Message.conversation_id == conversation_id, Message.id == mid)
            .first()
        )
        if not row or row[0] is None:
            return None
        return (row[0], int(row[1]))

    if before_message_id is not None and after_message_id is not None:
        raise HTTPException(status_code=400, detail="Provide only one of before_message_id or after_message_id")

    msgs: List[Message] = []

    if before_message_id is not None:
        anchor = _get_anchor_row(int(before_message_id))
        if anchor is None:
            raise HTTPException(status_code=404, detail="before_message_id not found in conversation")
        ts, mid = anchor
        msgs = (
            db.query(Message)
            .filter(
                Message.conversation_id == conversation_id,
                sa.or_(Message.created_at < ts, sa.and_(Message.created_at == ts, Message.id < mid)),
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
            .all()
        )
        msgs.reverse()
    elif after_message_id is not None:
        anchor = _get_anchor_row(int(after_message_id))
        if anchor is None:
            raise HTTPException(status_code=404, detail="after_message_id not found in conversation")
        ts, mid = anchor
        msgs = (
            db.query(Message)
            .filter(
                Message.conversation_id == conversation_id,
                sa.or_(Message.created_at > ts, sa.and_(Message.created_at == ts, Message.id > mid)),
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
            .limit(limit)
            .all()
        )
    elif anchor_message_id is not None:
        anchor = _get_anchor_row(int(anchor_message_id))
        if anchor is None:
            raise HTTPException(status_code=404, detail="anchor_message_id not found in conversation")
        ts, mid = anchor
        before_n = max(0, (limit - 1) // 2)
        after_n = max(0, limit - 1 - before_n)

        older = (
            db.query(Message)
            .filter(
                Message.conversation_id == conversation_id,
                sa.or_(Message.created_at < ts, sa.and_(Message.created_at == ts, Message.id < mid)),
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(before_n)
            .all()
        )
        older.reverse()

        anchor_msg = (
            db.query(Message)
            .filter(Message.conversation_id == conversation_id, Message.id == mid)
            .first()
        )
        newer = (
            db.query(Message)
            .filter(
                Message.conversation_id == conversation_id,
                sa.or_(Message.created_at > ts, sa.and_(Message.created_at == ts, Message.id > mid)),
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
            .limit(after_n)
            .all()
        )
        msgs = [*older, *([anchor_msg] if anchor_msg is not None else []), *newer]
    else:
        msgs = (
            db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
            .all()
        )
        msgs.reverse()

    oldest_id = int(msgs[0].id) if msgs else None
    newest_id = int(msgs[-1].id) if msgs else None

    has_older = False
    has_newer = False
    if msgs:
        oldest_ts = msgs[0].created_at
        newest_ts = msgs[-1].created_at
        if oldest_ts is not None and oldest_id is not None:
            has_older = (
                db.query(Message.id)
                .filter(
                    Message.conversation_id == conversation_id,
                    sa.or_(
                        Message.created_at < oldest_ts,
                        sa.and_(Message.created_at == oldest_ts, Message.id < oldest_id),
                    ),
                )
                .limit(1)
                .first()
                is not None
            )
        if newest_ts is not None and newest_id is not None:
            has_newer = (
                db.query(Message.id)
                .filter(
                    Message.conversation_id == conversation_id,
                    sa.or_(
                        Message.created_at > newest_ts,
                        sa.and_(Message.created_at == newest_ts, Message.id > newest_id),
                    ),
                )
                .limit(1)
                .first()
                is not None
            )

    return MessageWindowResponseDTO(
        items=_build_message_response_dtos(db, conversation, msgs, include_costs=True),
        total_count=total_count,
        has_older=bool(has_older),
        has_newer=bool(has_newer),
        oldest_message_id=oldest_id,
        newest_message_id=newest_id,
    )

@router.get("/{slug}/analytics", response_model=ConversationAnalyticsDTO)
@performance_logger("get_conversation_analytics")
def get_conversation_analytics(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = conversation.id

    analytics = db.query(ConversationAnalytics).filter(
        ConversationAnalytics.conversation_id == conversation_id
    ).first()

    if not analytics:
        raise HTTPException(status_code=404, detail="Analytics not found")

    return analytics

#  Helper Functions 

def can_user_continue_conversation(user: User, conversation: Conversation) -> bool:
    """Check if a user can continue a conversation."""
    # Only the creator can continue their own conversation
    if conversation.created_by_user_id == user.id:
        return True
    
    # Check if user is in the can_continue_user_ids list (for future flexibility)
    if conversation.can_continue_user_ids and user.id in conversation.can_continue_user_ids:
        return True
    
    return False


def _hash_share_password(password: str) -> str:
    """Hash a share link password for secure storage."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def _can_manage_conversation_share(user: User, conversation: Conversation, db: Session) -> bool:
    """Determine whether the user may manage sharing for the given conversation."""

    if user.is_superuser:
        return True

    if conversation.created_by_user_id and conversation.created_by_user_id == user.id:
        return True

    # Explicitly allowed continuers (e.g. delegated access on long-running or agent threads).
    if conversation.can_continue_user_ids and user.id in conversation.can_continue_user_ids:
        return True

    if conversation.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == conversation.ecosystem_id).first()
        if ecosystem:
            checker = VisibilityChecker(db)
            if checker._is_ecosystem_owner_or_admin(ecosystem, user):
                return True

    # Moderators on the conversation participant list (when present).
    try:
        from modules.models import ConversationParticipant

        row = (
            db.query(ConversationParticipant)
            .filter(
                ConversationParticipant.conversation_id == conversation.id,
                ConversationParticipant.participant_id == user.id,
                ConversationParticipant.participant_type == "user",
                ConversationParticipant.status == "active",
            )
            .first()
        )
        if row and getattr(row, "role", None) in ("moderator", "admin"):
            return True
    except Exception:
        pass

    return False

@router.post("/{slug}/messages/stream")
@performance_logger("add_message_stream")
async def add_message_stream(
    slug: str,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Add a message to a conversation and stream the agent response.

    Uses unified LangGraph executor for all conversation types:
    - user-agent: Single agent with tools and memory
    - supervised-group: Multi-agent with orchestrator coordination
    - network-group: Peer-to-peer multi-agent
    - agent-agent: Private agent-to-agent
    - mixed-group: Users and agents collaborating
    """
    from modules.conversations.graph_executor import ConversationGraphExecutor
    from fastapi.responses import StreamingResponse
    import json

    try:
        # Check ecosystem membership (superusers may operate cross-ecosystem)
        if not user.is_superuser:
            require_ecosystem_membership(db, user, ecosystem_id)

        # Get conversation by slug
        conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
        conversation_id = conversation.id

        try:
            tier0_metadata = run_tier0_gate(
                content=message.content,
                ecosystem_id=ecosystem_id,
                conversation_id=conversation_id,
                user_id=user.id,
            )
        except ChatSecurityBlockedError as blocked:
            raise HTTPException(status_code=400, detail=blocked.message)
        if tier0_metadata:
            if not message.metadata:
                message.metadata = {}
            message.metadata["security_tier0"] = tier0_metadata
        if not message.metadata:
            message.metadata = {}
        message.metadata.setdefault(
            "telemetry",
            {
                "modality": "text",
                "surface": "conversation_message_stream",
                "audience": "authenticated",
                "transport": "sse",
            },
        )

        # Validate any client-supplied slash commands — same flow as add_message.
        from modules.services.command_intent import attach_validated_commands as _attach_cmds
        message.metadata = _attach_cmds(
            message.metadata,
            db,
            int(conversation.ecosystem_id or ecosystem_id),
            conversation.agent_id,
        )

        # Conversation already retrieved above
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")

        # Cross-ecosystem posting: a conversation's own participants (creator /
        # can_continue_user_ids) may always post — cross-ecosystem chat homes
        # the conversation in the agent's ecosystem (see create_conversation).
        # For everyone else it is only allowed for SocialRoom conversations
        # that allow it by policy. Superusers are exempt (parity with
        # add_message; this gate previously ran for superusers too and 404'd
        # every cross-ecosystem first message).
        if (
            not user.is_superuser
            and int(conversation.ecosystem_id or 0) != int(ecosystem_id)
            and not can_user_continue_conversation(user, conversation)
        ):
            sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
            if not sr:
                raise HTTPException(status_code=404, detail="Conversation not found in this ecosystem")

            policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
            post_policy = (policy.get("post") or "").strip()
            membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
            user_memberships = {int(r.ecosystem_id) for r in membership_rows}
            is_member = bool(sr.owner_ecosystem_id is not None and int(sr.owner_ecosystem_id) in user_memberships)
            is_authenticated = True
            allowed = (
                (post_policy == "authenticated_any" and is_authenticated)
                or (post_policy == "ecosystem_members" and is_member)
            )
            # TODO(rooms-public-posting): see line ~3700 — same coming-soon path.
            if not allowed:
                if post_policy == "public":
                    raise HTTPException(
                        status_code=503,
                        detail=(
                            "Public (anonymous) posting in this room is configured but not yet "
                            "enabled. Sign in to post, or contact the room owner."
                        ),
                    )
                raise HTTPException(status_code=403, detail="You do not have permission to post in this room")

        if not user.is_superuser:
            sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
            if not (sr and sr.scope == "platform"):
                if not can_user_continue_conversation(user, conversation):
                    raise HTTPException(
                        status_code=403,
                        detail="You cannot continue this conversation. Only the creator or authorized users can continue it.",
                    )

        logger.info(
            f"Streaming message to conversation {conversation_id}, "
            f"type: {conversation.conversation_type}, "
            f"thread_id: {conversation.langgraph_thread_id}"
        )

        # Lifecycle enforcement: archived/expired agents cannot execute
        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")
        try:
            from modules.agents.lifecycle import validate_agent_execution
            validate_agent_execution(agent=agent)
        except ValueError as e:
            error_id = uuid.uuid4().hex[:12]
            logger.warning("Agent lifecycle blocked stream request: ref=%s error=%s", error_id, e)
            raise HTTPException(
                status_code=403,
                detail=_build_safe_error_message(GENERIC_AGENT_UNAVAILABLE_ERROR, error_id),
            )

        # Check degradation status (platform, ecosystem, agent)
        from modules.services.degradation_message_service import check_agent_availability
        from fastapi.responses import JSONResponse

        degradation_response = check_agent_availability(
            db, agent.id, agent.name, conversation.ecosystem_id
        )
        if degradation_response:
            return JSONResponse(status_code=503, content=degradation_response)

        # Create graph executor
        executor = ConversationGraphExecutor(db)

        # Server-side stream timeout. Without this, a half-open TCP can
        # leave the backend running indefinitely while the client gives
        # up after its own silence timeout — wasted LLM tokens and a row
        # that gets persisted but never seen. The cap must exceed the
        # per-call LLM ceiling (LLM_REQUEST_TIMEOUT_SECONDS=900) so a
        # legitimate slow local-model generation doesn't trip this gate
        # before the LLM itself completes; we give the full turn 20 min
        # so a chain of two model calls or a long-context generation can
        # finish. Client AbortController should be raised to match.
        from modules.conversations.chat_surface import (
            ChatSurface,
            STREAM_TIMEOUT_S as _SHARED_STREAM_TIMEOUT_S,
            default_turn_metadata,
        )
        STREAM_TIMEOUT_S = _SHARED_STREAM_TIMEOUT_S

        # Merge the surface-canonical defaults under the caller's metadata
        # (activity_category=interactive_chat, telemetry.surface=auth_streamed).
        # Authenticated streaming previously sent metadata through unchanged;
        # the helper fills in the missing tags so the cost classifier and
        # reporting pipelines see the same shape every surface produces.
        _turn_metadata = default_turn_metadata(
            ChatSurface.AUTH_STREAMED,
            extra=message.metadata if isinstance(message.metadata, dict) else None,
        )

        # Synthesize the slash-command intent prefix from validated commands.
        # Phase 4: prepend it to the user message inside a clear envelope so
        # the agent can act on the user's explicit intent without parsing
        # structured data. /config applies its override here as a side effect.
        from modules.services.command_handlers import synthesize_command_intent_prefix
        _cmd_prefix = synthesize_command_intent_prefix(
            (message.metadata or {}).get("validated_commands"),
            db,
            int(conversation.ecosystem_id or ecosystem_id),
            conversation.id,
            conversation.agent_id,
        )
        _user_message_for_turn = (
            f"{_cmd_prefix}\n\n{message.content}" if _cmd_prefix else message.content
        )

        # Define streaming generator
        async def generate():
            turn_iter = None
            try:
                # Live-view activity bus tap (gated; off by default so normal
                # chat pays nothing). The import is guarded so a missing or
                # broken producer module can never break streaming chat. See
                # docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
                try:
                    from modules.conversations.activity_bus import (
                        activity_bus,
                        activity_bus_enabled,
                    )
                    _activity_bus_on = activity_bus_enabled()
                except Exception:
                    activity_bus = None
                    _activity_bus_on = False

                # Transient queue-status hint (status_brief artifact) so the
                # "Thinking…" phase shows model availability rather than an
                # opaque spinner. Fail-soft: None → skip.
                from modules.conversations.queue_status import build_llm_queue_status_event
                _queue_status = build_llm_queue_status_event()
                if _queue_status is not None:
                    yield f"data: {json.dumps(_queue_status)}\n\n"
                turn_iter = executor.execute_turn(
                    conversation=conversation,
                    user_message=_user_message_for_turn,
                    user=user,
                    metadata=_turn_metadata,
                )
                # asyncio.wait_for around an async-iterator pull, not the
                # iterator itself, so a slow chunk doesn't kill the whole
                # turn — only an over-budget total turn does. Each pull
                # has its own budget; cumulative budget is enforced via
                # _start time check below.
                _start = asyncio.get_event_loop().time()
                _turn_iter = turn_iter.__aiter__()
                while True:
                    if asyncio.get_event_loop().time() - _start > STREAM_TIMEOUT_S:
                        logger.warning(
                            "[STREAM_TIMEOUT] Turn for conversation %s exceeded "
                            "%ss; aborting server-side.",
                            conversation_id, STREAM_TIMEOUT_S,
                        )
                        timeout_chunk = {
                            "type": "error",
                            "error": "Stream timed out — the agent did not finish in time. Please retry.",
                            "category": "timeout",
                            "retryable": True,
                            "conversation_id": conversation_id,
                        }
                        yield f"data: {json.dumps(timeout_chunk)}\n\n"
                        # Best-effort cancel of the upstream iterator.
                        try:
                            await turn_iter.aclose()
                        except Exception:
                            pass
                        return
                    try:
                        chunk = await asyncio.wait_for(
                            _turn_iter.__anext__(),
                            timeout=STREAM_TIMEOUT_S,
                        )
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        # Single-pull timeout (an LLM call that hung).
                        # Emit a clear chunk and stop; the partial-
                        # content persistence in graph_executor's error
                        # handler will save what was yielded so far.
                        logger.warning(
                            "[STREAM_TIMEOUT] Single chunk exceeded %ss for "
                            "conversation %s; aborting.",
                            STREAM_TIMEOUT_S, conversation_id,
                        )
                        timeout_chunk = {
                            "type": "error",
                            "error": "Stream stalled — no chunk received within the timeout. Please retry.",
                            "category": "timeout",
                            "retryable": True,
                            "conversation_id": conversation_id,
                        }
                        yield f"data: {json.dumps(timeout_chunk)}\n\n"
                        try:
                            await turn_iter.aclose()
                        except Exception:
                            pass
                        return
                    # Best-effort fan-out to the live-view activity bus. Never
                    # raises into the operator stream; off by default.
                    if _activity_bus_on:
                        try:
                            await activity_bus.publish_event(str(conversation.id), chunk)
                        except Exception:
                            pass

                    # Format as Server-Sent Events
                    yield f"data: {json.dumps(chunk)}\n\n"

                # NOTE: streaming_complete is now emitted by ConversationGraphExecutor
                # after saving messages to DB, so we don't need a separate done signal.
                # The frontend handles streaming_complete to finalize the message.
                
            except Exception as e:
                # Graceful handling for known limitation states (rate limits / cooldowns / quotas),
                # while still emitting a final SSE error chunk for the UI.
                try:
                    from modules.providers.llm_errors import LLMRateLimitedError, QuotaExhaustedError

                    # Handle quota exhaustion (internal platform limits)
                    if isinstance(e, QuotaExhaustedError):
                        logger.warning(
                            "Agent quota exhausted during streaming: agent_id=%s reason=%s retry_after_s=%s",
                            getattr(e, "agent_id", None),
                            getattr(e, "reason", None),
                            getattr(e, "retry_after_s", None),
                        )
                        error_chunk = {
                            "type": "quota_exhausted",
                            "error": e.to_user_message(),
                            "retry_after_s": getattr(e, "retry_after_s", None),
                            "quota_type": getattr(e, "quota_type", "action_points"),
                            "conversation_id": conversation_id,
                        }
                        yield f"data: {json.dumps(error_chunk)}\n\n"
                        return

                    # Handle LLM provider rate limits
                    if isinstance(e, LLMRateLimitedError):
                        logger.warning(
                            "LLM rate limited during streaming: provider=%s model=%s retry_after_s=%s error=%s",
                            getattr(e, "provider", None),
                            getattr(e, "model", None),
                            getattr(e, "retry_after_s", None),
                            str(e),
                        )
                        error_chunk = {
                            "type": "rate_limited",
                            "error": "Model request rate limited. Please retry shortly.",
                            "retry_after_s": getattr(e, "retry_after_s", None),
                            "conversation_id": conversation_id,
                        }
                        yield f"data: {json.dumps(error_chunk)}\n\n"
                        return
                except Exception:
                    # Fall through to generic error chunk.
                    pass

                error_id = uuid.uuid4().hex[:12]
                logger.error("Error in streaming generator: ref=%s error=%s", error_id, e)
                error_chunk = {
                    "type": "error",
                    "error": _build_safe_error_message(GENERIC_CHAT_ERROR, error_id),
                    "conversation_id": conversation_id,
                }
                yield f"data: {json.dumps(error_chunk)}\n\n"
            finally:
                # Deterministically close the upstream turn iterator. On a client
                # disconnect (the Stop button aborts the fetch), Starlette calls
                # aclose() on this generator, raising GeneratorExit at the yield
                # above. Without this finally the LLM stream would be orphaned and
                # keep generating server-side — wasted tokens for output nobody
                # sees. Closing it propagates the cancel into execute_turn so the
                # provider call actually stops and its partial-content
                # persistence runs. aclose() is idempotent, so the timeout paths
                # that already closed it are unaffected.
                if turn_iter is not None:
                    try:
                        await turn_iter.aclose()
                    except Exception:
                        pass

        # Return streaming response
        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no"
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        error_id = uuid.uuid4().hex[:12]
        logger.error("Error in add_message_stream: ref=%s error=%s", error_id, e)
        raise HTTPException(
            status_code=500,
            detail=_build_safe_error_message(GENERIC_CHAT_ERROR, error_id),
        )


@router.post("/{slug}/analyze")
@performance_logger("analyze_conversation")
async def analyze_conversation(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Trigger analysis of a conversation (for future meta-agent work)."""
    require_ecosystem_membership(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = conversation.id
    
    # Get all messages
    messages = db.query(Message).filter(
        Message.conversation_id == conversation_id
    ).order_by(Message.created_at.asc()).all()
    
    # Debug logging
    user_messages = [m for m in messages if m.role == 'user']
    agent_messages = [m for m in messages if m.role == 'assistant']
    logger.info(f"Conversation {conversation_id}: {len(user_messages)} user messages, {len(agent_messages)} agent messages")
    
    # Get agent info
    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
    
    # Calculate basic analytics
    user_messages = [m for m in messages if m.sender == "user"]
    agent_messages = [m for m in messages if m.sender == "agent"]
    
    total_tokens = sum(m.tokens_used or 0 for m in messages)
    avg_response_time = None
    if agent_messages:
        response_times = [m.response_time_ms for m in agent_messages if m.response_time_ms]
        if response_times:
            avg_response_time = sum(response_times) / len(response_times)
    
    # Create or update analytics
    analytics = db.query(ConversationAnalytics).filter(
        ConversationAnalytics.conversation_id == conversation_id
    ).first()
    
    if not analytics:
        analytics = ConversationAnalytics(conversation_id=conversation_id)
        db.add(analytics)
    
    analytics.user_message_count = len(user_messages)
    analytics.agent_message_count = len(agent_messages)
    analytics.avg_response_time = avg_response_time
    analytics.total_tokens = total_tokens
    analytics.updated_at = datetime.now(timezone.utc)
    
    db.commit()
    
    logger.info(f"Analyzed conversation {conversation_id}")
    return {"status": "success", "message": "Conversation analyzed"}

@router.get("/by-agent/{agent_id}", response_model=List[ConversationResponse])
async def get_conversations_by_agent(
    agent_id: int,
    skip: int = 0,
    limit: int = 20,
    mine: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get conversations for a specific agent.

    Pass ``mine=true`` to restrict to the caller's own conversations — the
    chat surface uses this to resume the user's own most recent thread
    without ever surfacing another ecosystem member's conversation.
    """
    return await get_conversations(
        skip=skip,
        limit=limit,
        agent_id=agent_id,
        mine=mine,
        ecosystem_id=current_ecosystem_id,
        db=db,
        user=user,
        current_ecosystem_id=current_ecosystem_id
    )

@router.get("/{slug}/details", response_model=ConversationDetailResponse)
async def get_conversation_details(
    slug: str,
    include_messages: bool = True,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    current_ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Get detailed conversation information (optionally including messages)."""
    # Get conversation by slug with access control
    conversation = _get_conversation_by_slug(db, slug, current_ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id

    # Additional cross-ecosystem permission checks for SocialRoom
    if conversation.ecosystem_id != current_ecosystem_id and not user.is_superuser:
        sr = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
        if not sr:
            raise HTTPException(status_code=403, detail="Access denied")

        policy = sr.visibility_policy if isinstance(sr.visibility_policy, dict) else {}
        discover = (policy.get("discover") or "").strip()
        membership_rows = db.query(UserEcosystemMembership).filter(UserEcosystemMembership.user_id == user.id).all()
        user_memberships = {int(r.ecosystem_id) for r in membership_rows}
        is_member = bool(sr.owner_ecosystem_id is not None and int(sr.owner_ecosystem_id) in user_memberships)
        is_authenticated = True
        allowed = (
            (discover == "public")
            or (discover == "authenticated_any" and is_authenticated)
            or (discover == "ecosystem_members" and is_member)
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Access denied")
    
    # Total message count (authoritative for large conversations)
    total_messages = int(
        db.query(sa.func.count(Message.id)).filter(Message.conversation_id == conversation_id).scalar() or 0
    )

    messages: list[Message] = []
    if include_messages:
        messages = (
            db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
            .all()
        )

    # Suppress legacy duplicate task prompt messages:
    # Older scheduled-task runs sometimes persisted both:
    #   1) role="system" instruction, and
    #   2) an identical role="user" copy (used to trigger the agent)
    #
    # That "user" copy is misleading (suggests human involvement) and redundant.
    # Since this app is pre-launch and wipe-heavy, we can safely hide the duplicate in the UI response
    # without mutating stored data.
    conversation_meta = getattr(conversation, "conversation_metadata", None) or {}
    if conversation_meta.get("scheduled_run") is True and conversation_meta.get("source") == "agent_task_executor":
        filtered: list[Message] = []
        prev: Message | None = None
        for msg in messages:
            if prev and prev.content and msg.content:
                same_content = prev.content.strip() == msg.content.strip()
                close_in_time = False
                try:
                    close_in_time = abs((msg.created_at - prev.created_at).total_seconds()) <= 5
                except Exception:
                    close_in_time = False

                prev_is_system = prev.role == "system" or prev.sender == "system"
                cur_looks_like_dup_trigger = (
                    msg.role == "user"
                    and (msg.sender is None or msg.sender == "user")
                    and (msg.message_metadata is None or msg.message_metadata == {})
                )

                if same_content and close_in_time and prev_is_system and cur_looks_like_dup_trigger:
                    # Skip the redundant copy.
                    continue

            filtered.append(msg)
            prev = msg

        messages = filtered
    
    logger.info(f"Conversation {conversation_id}: include_messages={include_messages}, total_messages={total_messages}")
    
    # Get agent info
    agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
    
    # Get creator info
    creator = db.query(User).filter(User.id == conversation.created_by_user_id).first()
    
    # Enrich participant data with names and metadata
    enriched_participants = []
    if conversation.participants:
        for p in conversation.participants:
            participant_data = {"id": p["id"], "type": p["type"], "role": p.get("role", "participant")}
            
            if p["type"] == "agent":
                agent_obj = db.query(Agent).filter(Agent.id == p["id"]).first()
                if agent_obj:
                    participant_data["name"] = agent_obj.name
                    participant_data["persona"] = agent_obj.persona
                    participant_data["capabilities"] = agent_obj.capabilities
                    participant_data["provider"] = agent_obj.provider
                    participant_data["model"] = agent_obj.model
            elif p["type"] == "user":
                user_obj = db.query(User).filter(User.id == p["id"]).first()
                if user_obj:
                    participant_data["name"] = user_obj.username or user_obj.email
                    participant_data["email"] = user_obj.email
            
            enriched_participants.append(participant_data)
    
    # Get ecosystem slug for enrichment
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == conversation.ecosystem_id).first()
    ecosystem_slug = ecosystem.slug if ecosystem else None

    # Enrich with resource references
    enrichment = _enrich_conversation_response(conversation, db, ecosystem_slug)

    # Build enriched messages with per-message cost. Costs are batch-resolved
    # once (record-first, catalog fallback) so the live chat can show a $ per
    # turn; best-effort so a cost failure never breaks the transcript load.
    enriched_messages: list = []
    if include_messages:
        _costs: dict = {}
        try:
            from modules.services.llm_cost_service import resolve_message_costs

            _costs = resolve_message_costs(db, messages)
        except Exception:
            logger.debug("details per-message cost resolution failed (non-fatal)", exc_info=True)
            _costs = {}
        for msg in messages:
            mr = _enrich_message_with_sender(msg, conversation, db)
            computed = _costs.get(msg.id)
            if computed is not None:
                mr.cost_usd = computed.cost_usd
                mr.cost_status = computed.status
            enriched_messages.append(mr)

    return ConversationDetailResponse(
        id=conversation.id,
        agent_id=conversation.agent_id,
        ecosystem_id=conversation.ecosystem_id,
        title=conversation.title,
        status=conversation.status,
        execution_paused=bool(getattr(conversation, "execution_paused", False)),
        execution_paused_reason=getattr(conversation, "execution_paused_reason", None),
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        last_activity_at=getattr(conversation, "last_activity_at", None),
        last_message_at=getattr(conversation, "last_message_at", None),
        last_user_message_at=getattr(conversation, "last_user_message_at", None),
        last_assistant_message_at=getattr(conversation, "last_assistant_message_at", None),
        message_count=total_messages,
        agent_name=agent.name if agent else None,
        agent_persona=agent.persona if agent else None,
        created_by_user_id=conversation.created_by_user_id,
        created_by_username=creator.username if creator else None,
        messages=enriched_messages if include_messages else [],
        # Multi-agent fields
        conversation_type=conversation.conversation_type,
        participants=enriched_participants,  # Use enriched data with agent names
        orchestration_mode=conversation.orchestration_mode,
        active_participant_id=conversation.active_participant_id,
        active_participant_type=conversation.active_participant_type,
        visibility=conversation.visibility,
        has_share_link=bool(conversation.share_link_token_hash),
        share_link_expires_at=conversation.share_link_expires_at,
        share_link_password_required=bool(conversation.share_link_password_hash),
        conversation_metadata=conversation.conversation_metadata,
        # Resource references
        resource_refs=enrichment["resource_refs"],
        display_name=enrichment["display_name"]
    )


@router.put("/{slug}/execution-pause")
async def set_conversation_execution_pause(
    slug: str,
    body: ConversationExecutionPauseDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Pause or resume autonomous execution for a conversation.

    This is a cost-safety control: when paused, background executors and other
    automated categories will not advance the conversation.
    """
    from modules.api.access import require_ecosystem_admin_or_superuser

    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = conversation.id

    paused = bool(body.paused)
    reason = (body.reason or "").strip() if isinstance(body.reason, str) else None

    conversation.execution_paused = paused
    conversation.execution_paused_reason = reason if paused else None

    # Keep status aligned with execution pause for visibility, without overwriting terminal states.
    try:
        if paused and conversation.status == "active":
            conversation.status = "paused"
        if not paused and conversation.status == "paused":
            conversation.status = "active"
    except Exception:
        pass

    db.commit()
    db.refresh(conversation)

    return {
        "conversation_id": conversation.id,
        "execution_paused": bool(conversation.execution_paused),
        "execution_paused_reason": conversation.execution_paused_reason,
        "status": conversation.status,
    }

@router.post("/{slug}/clone")
@performance_logger("clone_conversation")
async def clone_conversation(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Clone a conversation - create a new conversation with all messages from the original."""
    require_ecosystem_membership(db, user, ecosystem_id)

    # Get original conversation by slug
    original_conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = original_conversation.id
    
    # Create new conversation - inherit access_level from original
    new_conversation = Conversation(
        agent_id=original_conversation.agent_id,
        slug=generate_conversation_slug(),
        ecosystem_id=ecosystem_id,
        title=f"Copy of {original_conversation.title or f'Conversation {conversation_id}'}",
        status="active",
        created_by_user_id=user.id,
        can_continue_user_ids=[user.id],
        original_conversation_id=original_conversation.original_conversation_id or original_conversation.id,
        cloned_from_conversation_id=conversation_id,
        conversation_lineage=original_conversation.conversation_lineage + [conversation_id] if original_conversation.conversation_lineage else [conversation_id],
        access_level=original_conversation.access_level,  # Inherit from original
    )
    
    db.add(new_conversation)
    db.flush()  # Get the new conversation ID
    
    # Copy all messages from the original conversation
    original_messages = db.query(Message).filter(
        Message.conversation_id == conversation_id
    ).order_by(Message.created_at).all()
    
    for msg in original_messages:
        new_message = Message(
            conversation_id=new_conversation.id,
            sender=msg.sender,
            sender_type=msg.sender_type,
            sender_id=msg.sender_id,
            source_agent_id=msg.source_agent_id,
            content=msg.content,
            content_type=msg.content_type,
            role=msg.role,
            tokens_used=msg.tokens_used,
            model_used=msg.model_used,
            provider_used=msg.provider_used,
            response_time_ms=msg.response_time_ms,
            message_metadata=msg.message_metadata,
            reasoning=msg.reasoning,
            confidence=msg.confidence,
            tools_used=msg.tools_used,
            created_at=msg.created_at
        )
        db.add(new_message)
    
    # `message_count` is auto-synced by the model trigger as each
    # cloned Message inserts; trust that. We only own total_tokens
    # which the trigger doesn't track.
    new_conversation.total_tokens = sum(msg.tokens_used or 0 for msg in original_messages)

    db.commit()
    db.refresh(new_conversation)
    
    return {
        "message": "Conversation cloned successfully",
        "new_conversation_slug": new_conversation.slug,
        "original_conversation_slug": original_conversation.slug,
        "message_count": new_conversation.message_count,
        "total_tokens": new_conversation.total_tokens
    }


@router.post("/{slug}/file-content")
async def add_file_content_to_conversation(
    slug: str,
    file_content: FileContentDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Add extracted file content to conversation context for immediate agent discussion."""

    # Check if user is superuser - they can add content to any conversation
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id

    logger.info(f"Adding file content to conversation {conversation_id}: {file_content.filename}")
    
    # Check if user can continue this conversation
    if not can_user_continue_conversation(user, conversation):
        raise HTTPException(status_code=403, detail="You cannot add content to this conversation. Only the creator or authorized users can continue it.")
    
    if conversation.status != "active":
        raise HTTPException(status_code=400, detail="Conversation is not active")
    
    try:
        # Create context message with file content
        context_message = Message(
            conversation_id=conversation_id,
            sender="system",
            sender_type="system",
            content=f"File content from {file_content.filename}:\n\n{file_content.extracted_content}",
            content_type="file_context",
            role="system",
            message_metadata={
                "file_id": file_content.file_id,
                "filename": file_content.filename,
                "content_type": "file_context",
                "source": "file_upload"
            }
        )
        
        db.add(context_message)
        db.commit()
        db.refresh(context_message)

        # `message_count` is auto-synced by the model trigger.
        conversation.updated_at = datetime.now(timezone.utc)
        db.commit()

        logger.info(f"File content added to conversation {conversation_id} as message {context_message.id}")
        
        return {
            "success": True,
            "message": "File content added to conversation context",
            "message_id": context_message.id,
            "filename": file_content.filename
        }
        
    except Exception as e:
        logger.error(f"Failed to add file content to conversation {conversation_id}: {e}")
        raise HTTPException(status_code=500, detail="Failed to add file content")


def _clean_final_data_for_db(final_data: Dict[str, Any]) -> Dict[str, Any]:
    """Clean final_data to remove non-serializable objects."""
    import json
    
    # Defensive check: if final_data is not a dict, wrap it
    if not isinstance(final_data, dict):
        logger.warning(f"_clean_final_data_for_db received non-dict: {type(final_data)} - wrapping in dict")
        final_data = {"content": str(final_data)}
    
    def clean_value(value):
        """Recursively clean values to ensure JSON serialization."""
        if value is None:
            return None
        elif isinstance(value, (str, int, float, bool)):
            return value
        elif isinstance(value, (list, tuple)):
            return [clean_value(item) for item in value]
        elif isinstance(value, dict):
            return {key: clean_value(val) for key, val in value.items()}
        else:
            # For complex objects, try to convert to string or remove
            try:
                # Try to serialize and deserialize to ensure it's clean
                json.dumps(value)
                return value
            except (TypeError, ValueError):
                # If it can't be serialized, convert to string representation
                return str(value)
    
    return {key: clean_value(value) for key, value in final_data.items()}

def _save_streaming_response_to_db(
    conversation_id: int,
    agent_id: int,
    final_data: Dict[str, Any],
    db_session: Session
) -> Message:
    """Save streaming response to database using existing Message model."""
    
    try:
        logger.info(f"Saving streaming response to database: conversation_id={conversation_id}, agent_id={agent_id}, content_length={len(final_data.get('content', ''))}")
        
        # Clean the final_data to remove non-serializable objects
        cleaned_data = _clean_final_data_for_db(final_data)
        
        # Token accounting: prefer precomputed tokens from the streaming state, fallback to a simple estimate.
        tokens_used = 0
        try:
            tokens_used = int(cleaned_data.get("tokens_used") or 0)
        except Exception:
            tokens_used = 0
        if tokens_used <= 0:
            tokens_used = len(str(cleaned_data.get("content") or "")) // 4
        
        # Create agent message with tool usage
        agent_message = Message(
            conversation_id=conversation_id,
            sender="agent",
            sender_type="agent",
            sender_id=agent_id,
            content=cleaned_data["content"],
            content_type="text",
            role="assistant",

            # Tool usage fields (using existing Message model fields)
            has_tool_calls=cleaned_data.get("has_tool_calls", False),
            tool_calls=cleaned_data.get("tool_calls"),
            tool_usage_details=cleaned_data.get("tool_usage_details"),
            
            # Performance metrics
            tokens_used=tokens_used,
            response_time_ms=cleaned_data.get("duration_ms", 0),
            
            # Reasoning and debugging
            reasoning=cleaned_data.get("reasoning"),
            raw_response=cleaned_data.get("raw_response"),
            debug_context=cleaned_data.get("debug_context"),
            
            # Agent-to-agent conversation support
            conversation_type=cleaned_data.get("conversation_type", "user-agent"),
            source_agent_id=cleaned_data.get("source_agent_id"),
            target_agent_id=cleaned_data.get("target_agent_id"),
            
            # Agent metadata
            message_metadata={
                "agent_id": agent_id,
                "streaming_response": True,
                "tool_count": len(cleaned_data.get("tool_usage_details", [])),
                "session_metadata": cleaned_data.get("debug_context", {}).get("session_metadata", {})
            }
        )
        
        db_session.add(agent_message)
        db_session.commit()
        db_session.refresh(agent_message)
        
        # `message_count` is auto-synced by the model trigger; only the
        # token total and updated_at need manual maintenance here.
        conversation = db_session.query(Conversation).filter(Conversation.id == conversation_id).first()
        if conversation:
            conversation.total_tokens += tokens_used
            conversation.updated_at = datetime.now(timezone.utc)
            db_session.commit()
        
        logger.info(f"Successfully saved streaming response to database: message_id={agent_message.id}, conversation_id={conversation_id}")
        return agent_message
        
    except Exception as e:
        logger.error(f"Error saving streaming response to database: {e}")
        db_session.rollback()
        raise


def _calculate_full_context_tokens(conversation_id: int, agent: Agent, db: Session) -> Dict[str, Any]:
    """Calculate comprehensive token count for the full LLM context window."""
    from modules.services.comprehensive_token_counter import comprehensive_token_counter
    
    try:
        # Get conversation history
        messages = db.query(Message).filter(
            Message.conversation_id == conversation_id
        ).order_by(Message.created_at.asc()).all()
        
        # Convert to message format for token counting
        conversation_history = []
        for msg in messages:
            conversation_history.append({
                "role": msg.role,
                "content": msg.content
            })
        
        # Get agent instructions
        agent_instructions = agent.instructions or agent.persona or ""
        
        # Get ecosystem prompt
        config_manager = CascadingConfigManager()
        ecosystem_prompt = config_manager.get_ecosystem_prompt(agent.ecosystem_id)
        
        # Get tool schemas if agent has tools
        tool_schemas = []
        if agent.tools:
            from modules.tools.schemas import get_all_tool_schemas
            from modules.providers.tool_adapters import clean_tool_schema_for_provider
            
            for tool_name in agent.tools:
                base_schema = get_all_tool_schemas().get(tool_name)
                if base_schema:
                    cleaned_schema = clean_tool_schema_for_provider(base_schema, agent.provider)
                    tool_schemas.append(cleaned_schema)
        
        # Calculate comprehensive token breakdown
        breakdown = comprehensive_token_counter.calculate_full_context_tokens(
            model=agent.model,
            provider=agent.provider,
            agent_instructions=agent_instructions,
            ecosystem_prompt=ecosystem_prompt,
            conversation_history=conversation_history,
            tool_schemas=tool_schemas
        )
        
        # Get context window usage (pass provider for more accurate detection)
        context_limit, usage_percentage = comprehensive_token_counter.estimate_context_window_usage(
            breakdown.total_tokens, agent.model, agent.provider
        )
        
        return {
            "breakdown": breakdown,
            "context_limit": context_limit,
            "usage_percentage": usage_percentage,
            "total_tokens": breakdown.total_tokens,
            "conversation_history_count": len(conversation_history),
            "tool_count": len(tool_schemas)
        }
        
    except Exception as e:
        error_id = uuid.uuid4().hex[:12]
        logger.error("Error calculating full context tokens: ref=%s error=%s", error_id, e)
        # Return fallback data
        return {
            "breakdown": None,
            "context_limit": 128000,
            "usage_percentage": 0.0,
            "total_tokens": 0,
            "conversation_history_count": 0,
            "tool_count": 0,
            "error": _build_safe_error_message("Token estimation unavailable", error_id),
        }


@router.get("/multi-agent/list", response_model=List[ConversationResponse])
@performance_logger("list_multi_agent_conversations")
async def list_multi_agent_conversations(
    skip: int = 0,
    limit: int = 50,
    conversation_type: Optional[str] = None,
    orchestration_mode: Optional[str] = None,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    List multi-agent conversations for the current ecosystem.
    
    Filters:
    - conversation_type: supervised-group, network-group, mixed-group
    - orchestration_mode: supervised, network, broadcast
    """
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)
    
    query = db.query(Conversation).filter(
        Conversation.ecosystem_id == ecosystem_id,
        Conversation.conversation_type != "user-agent"  # Exclude standard conversations
    )
    
    if conversation_type:
        query = query.filter(Conversation.conversation_type == conversation_type)
    
    if orchestration_mode:
        query = query.filter(Conversation.orchestration_mode == orchestration_mode)
    
    conversations = query.order_by(Conversation.updated_at.desc()).offset(skip).limit(limit).all()
    
    return [
        ConversationResponse(
            id=conv.id,
            slug=conv.slug,
            agent_id=conv.agent_id or 0,  # Multi-agent may not have single agent_id
            ecosystem_id=conv.ecosystem_id,
            title=conv.title,
            status=conv.status,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            message_count=db.query(Message).filter(Message.conversation_id == conv.id).count(),
            first_message=(lambda m: m.content if m else None)(db.query(Message).filter(Message.conversation_id == conv.id).order_by(Message.created_at.asc()).first()),
            agent_name=None,  # Multi-agent doesn't have single agent
            agent_persona=None
        )
        for conv in conversations
    ]


@router.get("/{slug}/participants")
@performance_logger("get_conversation_participants")
async def get_conversation_participants(
    slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get participants for a conversation (agents and users).

    Returns enriched participant data with names and metadata.
    """
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user, allow_cross_ecosystem=True)
    conversation_id = conversation.id
    
    participants = conversation.participants or []
    
    # Enrich participant data
    enriched_participants = []
    for p in participants:
        participant_data = {"id": p["id"], "type": p["type"], "role": p.get("role", "participant")}
        
        if p["type"] == "agent":
            agent = db.query(Agent).filter(Agent.id == p["id"]).first()
            if agent:
                participant_data["name"] = agent.name
                participant_data["persona"] = agent.persona
                participant_data["capabilities"] = agent.capabilities
                participant_data["provider"] = agent.provider
                participant_data["model"] = agent.model
        elif p["type"] == "user":
            user_obj = db.query(User).filter(User.id == p["id"]).first()
            if user_obj:
                participant_data["name"] = user_obj.username or user_obj.email
                participant_data["email"] = user_obj.email
        
        enriched_participants.append(participant_data)
    
    return {
        "conversation_id": conversation_id,
        "conversation_type": conversation.conversation_type,
        "orchestration_mode": conversation.orchestration_mode,
        "participants": enriched_participants,
        "supervisor_agent_id": conversation.supervisor_agent_id,
        "active_participant_id": conversation.active_participant_id,
        "active_participant_type": conversation.active_participant_type
    }


@router.post("/{slug}/participants/add")
@performance_logger("add_conversation_participant")
async def add_conversation_participant(
    slug: str,
    participant_id: int,
    participant_type: str,  # "user" or "agent"
    role: str = "participant",
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Add a new participant to a multi-agent conversation.
    """
    if not user.is_superuser:
        require_ecosystem_membership(db, user, ecosystem_id)

    # Get conversation by slug
    conversation = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = conversation.id
    
    # Check if conversation allows adding participants
    if conversation.conversation_type == "user-agent":
        raise HTTPException(status_code=400, detail="Cannot add participants to standard user-agent conversations")
    
    # Validate participant exists
    if participant_type == "agent":
        participant = db.query(Agent).filter(Agent.id == participant_id, Agent.ecosystem_id == ecosystem_id).first()
        if not participant:
            raise HTTPException(status_code=404, detail="Agent not found")
    elif participant_type == "user":
        participant = db.query(User).filter(User.id == participant_id).first()
        if not participant:
            raise HTTPException(status_code=404, detail="User not found")
    else:
        raise HTTPException(status_code=400, detail="Invalid participant type")
    
    # Add to participants list
    participants = conversation.participants or []
    
    # Check if already a participant
    if any(p["id"] == participant_id and p["type"] == participant_type for p in participants):
        raise HTTPException(status_code=400, detail="Already a participant")
    
    participants.append({
        "id": participant_id,
        "type": participant_type,
        "role": role
    })
    
    conversation.participants = participants
    
    # Create ConversationParticipant record
    from modules.models import ConversationParticipant
    conv_participant = ConversationParticipant(
        conversation_id=conversation_id,
        participant_id=participant_id,
        participant_type=participant_type,
        role=role,
        join_order=len(participants),
        status="active"
    )
    db.add(conv_participant)
    
    db.commit()
    
    logger.info(f"Added {participant_type} {participant_id} to conversation {conversation_id}")
    
    return {
        "success": True,
        "conversation_id": conversation_id,
        "participant_id": participant_id,
        "participant_type": participant_type
    }


@router.post("/{slug}/_test/insert-curator-context", include_in_schema=False)
def _test_insert_curator_context_message(
    slug: str,
    payload: TestInsertCuratorContextRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    TEST_MODE only.

    Inserts a Curator context message into a conversation so UI can be tested deterministically
    without invoking external LLM providers.
    """
    if os.getenv("TEST_MODE", "").strip().lower() != "true":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    # Get conversation by slug
    conv = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = conv.id

    from modules.services.entity_management.agent_service import AgentService

    curator = AgentService(db, ecosystem_id=ecosystem_id).resolve_role_agent(
        "curator", require_enabled=True
    )
    curator_agent_id = int(curator.id) if curator else None

    msg = Message(
        conversation_id=int(conversation_id),
        sender="agent",
        role="assistant",
        content_type="text",
        content="",
        created_at=datetime.now(timezone.utc),
        source_agent_id=curator_agent_id,
        sender_id=curator_agent_id,
        sender_type="agent",
        response_type="CuratorContext:1.0",
        artifacts=payload.artifacts,
        display_hints={"surface": "context_panel", "hide_in_transcript": True},
        message_metadata={
            "curator_context": True,
            "keywords": payload.keywords,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    db.add(msg)
    db.commit()
    db.refresh(msg)

    return {"success": True, "message_id": int(msg.id), "conversation_id": int(conversation_id)}


# =============================================================================
# MCP Task Tracking Endpoints (for frontend progress visibility)
# =============================================================================


class MCPTaskStatusResponse(BaseModel):
    """MCP Task status for frontend polling."""
    task_id: str
    tool_name: str
    state: str  # working, input_required, completed, failed, cancelled
    progress: Optional[float] = None  # 0.0 to 1.0
    message: Optional[str] = None
    created_at: str
    updated_at: str

    model_config = ConfigDict(from_attributes=True)


@router.get("/{slug}/mcp-tasks", response_model=List[MCPTaskStatusResponse])
async def get_conversation_mcp_tasks(
    slug: str,
    active_only: bool = Query(True, description="Only return non-terminal tasks"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Get MCP tasks associated with a conversation.

    This endpoint allows the frontend to poll for active Curator tasks
    and display progress via MCPTaskProgress components.

    Returns tasks created by the Curator for this conversation.
    """
    from modules.models import Task, MCPTask

    # Get conversation by slug
    conv = _get_conversation_by_slug(db, slug, ecosystem_id, user)
    conversation_id = conv.id

    # Get Task records for this conversation that have mcp_task_id in metadata
    # Include both Curator (contextual artifacts) and Summarizer (conversation analysis) tasks
    ECOSYSTEM_ROLE_TASK_TYPES = ["curator_artifacts", "auto_summarization"]

    tasks_query = (
        db.query(Task)
        .filter(
            Task.source_conversation_id == conversation_id,
            Task.task_type.in_(ECOSYSTEM_ROLE_TASK_TYPES),
        )
    )

    if active_only:
        tasks_query = tasks_query.filter(
            Task.status.in_(["pending", "scheduled", "running", "queued"])
        )

    tasks_query = tasks_query.order_by(Task.created_at.desc()).limit(10)
    tasks = tasks_query.all()

    # Map task types to tool names for fallback responses
    TASK_TYPE_TO_TOOL = {
        "curator_artifacts": "curator_generate_artifacts",
        "auto_summarization": "summarizer_generate_summary",
    }
    TASK_TYPE_TO_LABEL = {
        "curator_artifacts": "Curator analysis",
        "auto_summarization": "Summarization",
    }

    results = []
    for task in tasks:
        metadata = task.task_metadata or {}
        mcp_task_id = metadata.get("mcp_task_id")

        if mcp_task_id:
            # Get the MCPTask for progress info
            mcp_task = db.query(MCPTask).filter(MCPTask.task_id == mcp_task_id).first()
            if mcp_task:
                results.append(MCPTaskStatusResponse(
                    task_id=mcp_task.task_id,
                    tool_name=mcp_task.tool_name,
                    state=mcp_task.state,
                    progress=mcp_task.progress,
                    message=mcp_task.message,
                    created_at=mcp_task.created_at.isoformat() if mcp_task.created_at else "",
                    updated_at=mcp_task.updated_at.isoformat() if mcp_task.updated_at else "",
                ))
        else:
            # Fallback: create a synthetic response from Task record
            state_map = {
                "pending": "working",
                "scheduled": "working",
                "running": "working",
                "queued": "working",
                "completed": "completed",
                "failed": "failed",
                "cancelled": "cancelled",
            }
            tool_name = TASK_TYPE_TO_TOOL.get(task.task_type, "ecosystem_role_agent")
            label = TASK_TYPE_TO_LABEL.get(task.task_type, "Background task")
            results.append(MCPTaskStatusResponse(
                task_id=task.task_id,
                tool_name=tool_name,
                state=state_map.get(task.status, "working"),
                progress=None,
                message=f"{label}: {task.status}",
                created_at=task.created_at.isoformat() if task.created_at else "",
                updated_at=task.updated_at.isoformat() if task.updated_at else "",
            ))

    return results


