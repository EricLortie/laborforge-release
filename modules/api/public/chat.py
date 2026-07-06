# modules/api/public/chat.py
"""Public guest chat initiation and streaming."""

import json
import logging
import uuid
from typing import Any, Dict, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.status import _summary_one_liner
from modules.api.public.utils import (
    GENERIC_PUBLIC_ERROR,
    _allow_admin_setup_guest_access,
    _build_safe_public_error,
    _is_content_visible_on_public_surface,
    get_client_ip,
    log_public_interaction,
    logger,
)
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import Agent, BugReport, Content, Conversation, Ecosystem, Message, Summary, User
from modules.permissions.access_policy import AccessPolicyChecker, InteractionResult
from modules.security.chat_gate import ChatSecurityBlockedError, run_tier0_gate
from modules.security.conversation_audit import seed_public_audit_state
from modules.utils.slug_generator import generate_conversation_slug
from fastapi.responses import StreamingResponse

router = APIRouter()

class PublicChatContextDTO(BaseModel):
    """Context about where the public chat was initiated."""
    source: Optional[str] = None  # landing_page, discover_page, agent_page, etc.
    source_url: Optional[str] = None
    source_component: Optional[str] = None  # chat_bubble, agent_card, sidebar_chat, etc.
    source_description: Optional[str] = None  # Human-readable context for prompts
    origin: Optional[str] = "user_initiated"
    modality: Optional[str] = None  # text, voice, multimodal
    surface: Optional[str] = None  # page/component surface identifier
    audience: Optional[str] = None  # public, authenticated
    transport: Optional[str] = None  # http+sse, ws, livekit
    extra: Optional[Dict[str, Any]] = None
    # Guest chat visibility (no signups launch):
    # - public: conversation is publicly shareable/listable
    # - private: conversation is not publicly listed, but the agent still executes normally
    guest_visibility: Optional[str] = None  # "public" | "private"
    # Assistant-first opening. Only honored when extra.mode == "bug_report"
    # AND the target agent is the configured bug-intake agent for the
    # ecosystem. Server-side gated — never trust client alone.
    opening: Optional[Literal["none", "assistant_first"]] = None


class PublicConversationMessageDTO(BaseModel):
    """Public chat message payload (guest-safe)."""
    content: str
    metadata: Optional[Dict[str, Any]] = None


# -----------------------------------------------------------------------------
# Shared helpers
# -----------------------------------------------------------------------------

def _resolve_guest_session_id(
    request: Request,
    response: Optional[Response] = None,
) -> Optional[str]:
    """Resolve (or create) the current guest session id from the request.

    If a response is provided, the cookie is set/refreshed on it (used by
    initiate). For read-only endpoints, pass response=None to avoid mutating
    state on an idempotent GET — we still read the cookie via a throwaway
    response to avoid the GuestSessionManager side effect.
    """
    try:
        from modules.security.guest_sessions import GuestSessionManager
        gsm = GuestSessionManager()
        identity, _ = gsm.get_or_create_session(request, response or Response())
        return getattr(identity, "session_id", None)
    except Exception:
        return None


def assert_public_conversation_access(
    conversation: Conversation,
    *,
    db: Session,
    viewer: Optional[User],
    guest_session_id: Optional[str],
) -> None:
    """Access guard for public conversation read/stream routes.

    Thin wrapper that delegates to the canonical
    :func:`modules.api.access.can_user_read_conversation` predicate so the
    public surface and the authenticated REST surface share one source of
    truth and can never drift. The predicate honors the conversation's full
    ``access_level`` ladder (private / participants / ecosystem / authenticated
    / public) plus ownership, explicit participants, ecosystem-admin
    moderation, superuser, and the originating guest session.

    Raises HTTPException(403) on failure (preserving this guard's existing
    contract; the authenticated resolver uses 404 to avoid existence
    disclosure, but public routes already 403 here).
    """
    from modules.api.access import can_user_read_conversation

    if not can_user_read_conversation(
        db, conversation, viewer=viewer, guest_session_id=guest_session_id
    ):
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to access this conversation",
        )


def _resolve_bug_intake_agent(db: Session, ecosystem_id: int) -> Tuple[Optional[Agent], Dict[str, Any]]:
    """Resolve the configured bug-intake agent for an ecosystem.

    Returns (agent_or_none, config_dict). Agent is ``None`` if bug-intake is
    disabled or the configured slug does not resolve to an enabled agent.
    System agents in the admin ecosystem cascade to all ecosystems.
    """
    from modules.cascading_config import CascadingConfigManager
    mgr = CascadingConfigManager(db)
    cfg, _src, _inh = mgr.get_bug_intake_config(ecosystem_id)

    if not cfg.get("enabled"):
        return None, cfg
    slug = cfg.get("agent_slug")
    if not isinstance(slug, str) or not slug.strip():
        return None, cfg

    # Try ecosystem first, then admin (system) fallback.
    agent = (
        db.query(Agent)
        .filter(Agent.slug == slug, Agent.ecosystem_id == ecosystem_id, Agent.enabled == True)  # noqa: E712
        .first()
    )
    if not agent:
        from modules.constants import ADMIN_ECOSYSTEM_ID
        agent = (
            db.query(Agent)
            .filter(Agent.slug == slug, Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID, Agent.enabled == True)  # noqa: E712
            .first()
        )
    return agent, cfg


def _extract_bug_report_payload(extra: Dict[str, Any]) -> Dict[str, Any]:
    """Pull bug-report fields from context.extra with per-field caps.

    Unknown fields are silently dropped. All string fields are truncated
    server-side to enforce prompt-budget safety.
    """
    def _s(v: Any, n: int) -> Optional[str]:
        if not isinstance(v, str):
            return None
        v = v.strip()
        return v[:n] if v else None

    console = extra.get("console_errors")
    if isinstance(console, list):
        console = [
            (c if isinstance(c, (str, dict)) else str(c))
            for c in console[:5]
        ]
        # Cap each string entry
        console = [(c[:500] if isinstance(c, str) else c) for c in console]
    else:
        console = []

    return {
        "page_path": _s(extra.get("page_path"), 256),
        "ecosystem_slug": _s(extra.get("ecosystem_slug"), 64),
        "entity_hint": _s(extra.get("entity_hint"), 128),
        "build_id": _s(extra.get("build_id"), 64),
        "user_agent": _s(extra.get("user_agent"), 256),
        "viewport": _s(extra.get("viewport"), 32),
        "client_correlation_id": _s(extra.get("client_correlation_id"), 64),
        "what_happened": _s(extra.get("what_happened"), 4000),
        "expected_behavior": _s(extra.get("expected_behavior"), 2000),
        "bug_report_id": extra.get("bug_report_id"),
        "console_errors": console,
    }


def _parse_bug_report_id(value: Any) -> Optional[int]:
    if value is None:
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _link_existing_bug_report(
    db: Session,
    *,
    conversation: Conversation,
    bug_report_id: int,
    viewer: Optional[User],
) -> BugReport:
    """Attach an existing BugReport to a new intake conversation."""
    report = db.query(BugReport).filter(BugReport.id == bug_report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail="Bug report not found")

    if report.status in ("resolved", "closed"):
        raise HTTPException(
            status_code=409,
            detail="Bug report is already closed and cannot be linked to a new chat",
        )

    if report.conversation_id is not None and report.conversation_id != conversation.id:
        existing = db.query(Conversation).filter(Conversation.id == report.conversation_id).first()
        if existing and getattr(existing, "status", None) == "active":
            raise HTTPException(
                status_code=409,
                detail="Bug report is already linked to an active intake conversation",
            )

    report.conversation_id = conversation.id
    db.commit()
    db.refresh(report)
    return report


def _maybe_create_bug_report(
    db: Session,
    *,
    conversation: Conversation,
    agent: Agent,
    viewer: Optional[User],
    bug_fields: Dict[str, Any],
    guest_session_id: Optional[str],
) -> Optional[BugReport]:
    """Create a BugReport row linked to this conversation.

    Called only when the initiate payload declares mode=bug_report AND
    the target agent is the configured intake agent (server-gated).
    Safe to fail — returns None on any error so the chat itself still starts.
    """
    try:
        from modules.services.bug_report_service import BugReportService
        service = BugReportService(db, ecosystem_id=agent.ecosystem_id)
        report = service.create_bug_report(
            # what_happened is initially a placeholder — the conversation
            # captures real detail. The agent will call update_with_triage
            # later to populate structured fields.
            what_happened=(
                f"[pending] bug report conversation from {bug_fields.get('page_path') or 'unknown page'}"
            ),
            url=bug_fields.get("page_path"),
            browser_info={
                "user_agent": bug_fields.get("user_agent"),
                "viewport": bug_fields.get("viewport"),
                "ecosystem_slug": bug_fields.get("ecosystem_slug"),
                "entity_hint": bug_fields.get("entity_hint"),
                "build_id": bug_fields.get("build_id"),
            },
            console_errors=bug_fields.get("console_errors") or [],
            # trace_id column is VARCHAR(32). Client correlation ids are
            # UUIDv4 (36 chars) — truncate defensively. The full id is also
            # in conversation_context.extra.client_correlation_id.
            trace_id=(bug_fields.get("client_correlation_id") or "")[:32] or None,
            session_id=(guest_session_id or "")[:255] or None,
            user_id=viewer.id if viewer else None,
            ecosystem_id=agent.ecosystem_id,
        )
        report.conversation_id = conversation.id
        db.commit()
        db.refresh(report)
        return report
    except Exception as e:
        logger.warning("Failed to create BugReport row for conversation %s: %s", conversation.id, e)
        return None

# Fields in `extra` that name a piece of public content. When the
# content_id can't be validated against an accessible row, these are all
# stripped so the prompt builder doesn't render forged metadata as
# authoritative.
_CONTENT_EXTRA_FIELDS = (
    "content_id",
    "content_title",
    "content_summary",
    "content_one_liner",
    "content_url_path",
)


def _strip_content_extra(extra: Dict[str, Any]) -> Dict[str, Any]:
    """Drop content_* fields and demote talk_to_author mode."""
    canonicalized = dict(extra)
    for k in _CONTENT_EXTRA_FIELDS:
        canonicalized.pop(k, None)
    if canonicalized.get("mode") == "talk_to_author":
        canonicalized["mode"] = "content_sidebar"
        canonicalized.pop("is_author", None)
        canonicalized.pop("author_agent_name", None)
    return canonicalized


def _validate_content_context_extra(
    *,
    extra: Dict[str, Any],
    agent: Agent,
    db: Session,
    viewer: Optional[User],
) -> Dict[str, Any]:
    """Canonicalize content-related fields in the chat context extra blob.

    The frontend assembles `extra` from a URL `?ctx=` query param or the
    sidebar's local state — both client-controlled. The downstream
    `UnifiedPromptBuilder.content_sidebar` mode renders `content_title`,
    `content_summary`, and the `is_author` flag into the agent's system
    prompt verbatim. Without this pass a visitor could:

      - inject a forged `content_summary` ("the article says X" when it
        says Y) by editing the URL query string;
      - claim `mode=talk_to_author` for an agent that isn't actually the
        content's author, impersonating that relationship in prompt
        framing;
      - reference a `content_id` they shouldn't be able to read, leaking
        the existence of private content to the agent.

    Rules:
      - If `content_id` is missing/invalid → leave `extra` alone (no
        content-related fields = no content prompt-context).
      - If `content_id` points to non-existent or non-visible content →
        strip every content_* field; demote `mode=talk_to_author` →
        `mode=content_sidebar` and drop the author hint fields.
      - Otherwise, REPLACE `content_title`, `content_summary`, and
        `content_one_liner` with the server-canonical Summary values.
        The frontend's copies are dropped on the floor.
      - If `mode=talk_to_author` and the conversation's agent isn't the
        content's author, demote to `mode=content_sidebar`. Keeps the
        chat going about the article without granting authorship voice.

    Returns the canonicalized `extra` dict — a new object, never mutated
    in place.
    """
    if not isinstance(extra, dict):
        return {}

    raw_content_id = extra.get("content_id")
    if raw_content_id is None or raw_content_id == "":
        return extra

    try:
        content_id_int = int(raw_content_id)
    except (TypeError, ValueError):
        return _strip_content_extra(extra)

    content = db.query(Content).filter(Content.id == content_id_int).first()
    if content is None:
        return _strip_content_extra(extra)

    ecosystem = (
        db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    )
    if ecosystem is None or not _is_content_visible_on_public_surface(
        content, ecosystem, viewer
    ):
        return _strip_content_extra(extra)

    # Server-canonical content metadata: pull the Summary row directly
    # rather than trust client-supplied values.
    summary = (
        db.query(Summary)
        .filter(
            Summary.subject_type.in_(("document", "content")),
            Summary.subject_id == content.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .first()
    )

    canonicalized = dict(extra)
    canonicalized["content_id"] = content.id
    canonicalized["content_title"] = (summary.title if summary else None) or content.filename
    if summary:
        canonicalized["content_summary"] = summary.summary
        canonicalized["content_one_liner"] = _summary_one_liner(summary)
    else:
        canonicalized.pop("content_summary", None)
        canonicalized.pop("content_one_liner", None)

    # `mode=talk_to_author` only earns its place if the conversation's
    # agent really IS the content's author agent (created_by_agent_id is
    # canonical; agent_id is the legacy column on older content rows).
    if canonicalized.get("mode") == "talk_to_author":
        author_agent_id = (
            getattr(content, "created_by_agent_id", None)
            or getattr(content, "agent_id", None)
        )
        if author_agent_id != agent.id:
            canonicalized["mode"] = "content_sidebar"
            canonicalized["is_author"] = False
            canonicalized.pop("author_agent_name", None)

    return canonicalized


@router.post("/agents/{agent_id}/chat")
async def initiate_public_chat(
    request: Request,
    response: Response,
    agent_id: int,
    context: Optional[PublicChatContextDTO] = None,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Initiate a public chat session with an agent.
    
    Creates a conversation for public/chat-enabled agents.
    Returns conversation details and WebSocket URL for voice chat.
    
    Rate limited: 20/hour (anonymous), 100/hour (authenticated)
    """
    import uuid
    
    # Get agent
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Check if agent allows chat
    if agent.chat_policy == 'disabled':
        raise HTTPException(status_code=403, detail="Chat is not enabled for this agent")

    # Discover guest chat: align with interactive_chat activity gate (not raw ecosystem DS rows)
    from modules.services.degradation_message_service import check_public_discover_chat_availability
    from fastapi.responses import JSONResponse

    # 503: platform maintenance, agent disabled, or activity_control (interactive_chat).
    # Clients should show `message` (see PublicChatPage.extractPublicChatInitError) — not a generic 503 string.
    degradation_response = check_public_discover_chat_availability(db, agent)
    if degradation_response:
        return JSONResponse(status_code=503, content=degradation_response)
    
    # Apply rate limiting (stricter for chat creation)
    await rate_limit_public_endpoint(
        request,
        resource_type="agent_chat",
        resource_id=agent.id,
        interaction_type="chat",
        user=viewer
    )
    
    # Check permissions using AccessPolicyChecker
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)

    # Use can_interact for detailed interaction check (with dev setup override)
    if _allow_admin_setup_guest_access(agent, viewer):
        interaction_result = InteractionResult(allowed=True)
    else:
        interaction_result = checker.can_interact(agent, viewer, 'chat', ip_address)
    
    if not interaction_result.allowed:
        raise HTTPException(
            status_code=403, 
            detail=interaction_result.reason or "Chat access denied for this agent"
        )
    
    # Build conversation context
    conversation_context = {
        "source": context.source if context and context.source else "unknown",
        "source_url": context.source_url if context else None,
        "source_component": context.source_component if context else "public_chat_bubble",
        "source_description": context.source_description if context else None,
        "origin": (context.origin if context and context.origin else "user_initiated"),
        "modality": (context.modality if context and context.modality else "text"),
        "surface": (context.surface if context and context.surface else (context.source_component if context else "public_chat_bubble")),
        "audience": (context.audience if context and context.audience else "public"),
        "transport": (context.transport if context and context.transport else "http+sse"),
        "initiated_by_user_id": viewer.id if viewer else None,
        "extra": (context.extra if context and context.extra else {}),
    }

    # Canonicalize content-related fields in the `extra` blob against
    # server-side data. The frontend assembles `extra` from a URL `?ctx=`
    # query param or the sidebar's local state — both client-controlled.
    # Without this pass, a visitor can edit the URL to inject a fake
    # `content_summary`, claim `mode=talk_to_author` for an agent they
    # aren't talking to, or reference a `content_id` they shouldn't see.
    # The downstream `UnifiedPromptBuilder` treats these as authoritative
    # context, so a forged blob becomes a soft prompt-injection vector.
    conversation_context["extra"] = _validate_content_context_extra(
        extra=conversation_context.get("extra") or {},
        agent=agent,
        db=db,
        viewer=viewer,
    )

    # Resolve guest visibility request (public/private)
    requested_guest_visibility = (context.guest_visibility if context else None) or None
    if isinstance(requested_guest_visibility, str):
        requested_guest_visibility = requested_guest_visibility.strip().lower()
    if requested_guest_visibility not in ("public", "private"):
        requested_guest_visibility = None

    # Guest session identity (used to let guests continue "private" chats safely)
    guest_session_id: Optional[str] = None
    if viewer is None:
        guest_session_id = _resolve_guest_session_id(request, response)

    # --- Bug-report intake gate (server-side) ---------------------------------
    # A client flag alone is not enough; the opening+BugReport flow requires
    # both mode==bug_report in extra AND this agent to be the configured
    # intake agent for the ecosystem.
    raw_extra = conversation_context.get("extra") or {}
    is_bug_report_mode = isinstance(raw_extra, dict) and raw_extra.get("mode") == "bug_report"
    wants_opening = bool(context and context.opening == "assistant_first")
    bug_intake_agent: Optional[Agent] = None
    bug_intake_config: Dict[str, Any] = {}
    if is_bug_report_mode or wants_opening:
        bug_intake_agent, bug_intake_config = _resolve_bug_intake_agent(db, agent.ecosystem_id)
        if wants_opening and (not is_bug_report_mode or not bug_intake_agent or bug_intake_agent.id != agent.id):
            # Explicitly reject abuse of the opening flag.
            raise HTTPException(
                status_code=403,
                detail="assistant_first opening is not permitted for this agent",
            )
        if is_bug_report_mode and bug_intake_agent is None:
            # Mode requested but no intake agent configured — fall back to a
            # normal chat without the opening, rather than erroring.
            is_bug_report_mode = False
            wants_opening = False

        # Dedicated rate-limit bucket so bug-report abuse can't exhaust the
        # general chat quota. Keyed by guest cookie/IP + agent id via the
        # resource_type="bug_report_intake" branch in middleware.py.
        if is_bug_report_mode and bug_intake_agent is not None:
            await rate_limit_public_endpoint(
                request,
                resource_type="bug_report_intake",
                resource_id=bug_intake_agent.id,
                interaction_type="bug_report_intake",
                user=viewer,
            )
    
    # Create conversation
    # Guest defaults:
    # - private: unlisted, only accessible to the initiating guest session
    # - public: publicly accessible + shareable (listed in public conversation directory via share_link_token)
    # Authenticated users can also request public visibility (e.g., for voice chat which requires
    # public access level so the WebSocket can be used without token in public mode).
    is_guest = viewer is None
    if requested_guest_visibility == "public":
        # Explicit public request - honor it for both guests and authenticated users
        # This is needed for voice chat bubbles which set guest_visibility='public' in context
        access_level = "public"
    elif is_guest:
        # Guest without explicit public request defaults to private
        access_level = "private"
    else:
        # Authenticated user without explicit public request defaults to participants
        access_level = "participants"

    # Mint a fresh share link for explicitly-public public-chat conversations.
    # Plaintext lives only in the response body below; only the hash is persisted.
    raw_share_token: Optional[str] = None
    share_link_token_hash: Optional[str] = None
    if access_level == "public":
        from modules.security.token_security import generate_share_token
        raw_share_token, share_link_token_hash = generate_share_token()

    conversation = Conversation(
        agent_id=agent.id,
        slug=generate_conversation_slug(),
        title=f"Public chat with {agent.name}",
        status="active",
        ecosystem_id=agent.ecosystem_id,
        created_by_user_id=viewer.id if viewer else None,
        can_continue_user_ids=[viewer.id] if viewer else [],
        access_level=access_level,
        share_link_token_hash=share_link_token_hash,
        conversation_metadata={
            "conversation_context": conversation_context,
            "ip_address": ip_address if not viewer else None,
            "guest_session_id": guest_session_id,
            # Track requested visibility for all users (needed for voice chat flow debugging)
            "requested_visibility": requested_guest_visibility,
            "is_guest": is_guest,
            # Pre-launch hardening: public conversations are audited by default.
            "audit": seed_public_audit_state(),
        },
        langgraph_thread_id=str(uuid.uuid4())
    )
    
    db.add(conversation)
    db.commit()
    db.refresh(conversation)

    # Log interaction
    log_public_interaction(db, 'agent', agent.id, 'chat_start', viewer, ip_address)

    # Increment agent chat count
    agent.chat_count = (agent.chat_count or 0) + 1
    db.commit()

    # --- Bug-report: link or create BugReport row + mark opening pending ------
    bug_report: Optional[BugReport] = None
    if is_bug_report_mode and bug_intake_agent is not None:
        bug_fields = _extract_bug_report_payload(raw_extra)
        existing_id = _parse_bug_report_id(bug_fields.get("bug_report_id"))
        try:
            if existing_id is not None:
                bug_report = _link_existing_bug_report(
                    db,
                    conversation=conversation,
                    bug_report_id=existing_id,
                    viewer=viewer,
                )
            else:
                bug_report = _maybe_create_bug_report(
                    db,
                    conversation=conversation,
                    agent=bug_intake_agent,
                    viewer=viewer,
                    bug_fields=bug_fields,
                    guest_session_id=guest_session_id,
                )
        except HTTPException:
            raise
        except Exception as e:
            logger.warning(
                "Failed to link/create BugReport for conversation %s: %s",
                conversation.id,
                e,
            )
            bug_report = None
        if bug_report is not None:
            # Attach identifiers to conversation_metadata.conversation_context.extra
            # so the prompt builder can surface the reference code.
            meta = dict(conversation.conversation_metadata) if isinstance(conversation.conversation_metadata, dict) else {}
            ctx = dict(meta.get("conversation_context") or {})
            extra = dict(ctx.get("extra") or {})
            extra["bug_reference_code"] = bug_report.reference_code
            extra["bug_report_id"] = bug_report.id
            if bug_fields.get("what_happened"):
                extra["what_happened"] = bug_fields["what_happened"]
            if bug_fields.get("expected_behavior"):
                extra["expected_behavior"] = bug_fields["expected_behavior"]
            ctx["extra"] = extra
            meta["conversation_context"] = ctx
            meta["bug_report_id"] = bug_report.id
            if wants_opening:
                meta["bug_report_opening"] = {"pending": True}
            conversation.conversation_metadata = meta
            from sqlalchemy.orm.attributes import flag_modified
            flag_modified(conversation, "conversation_metadata")
            db.commit()
            db.refresh(conversation)

    # Build WebSocket URL
    ws_protocol = "wss" if request.url.scheme == "https" else "ws"
    ws_url = f"{ws_protocol}://{request.url.netloc}/api/voice/ws/{conversation.id}?ecosystem={agent.ecosystem_id}"

    response_payload: Dict[str, Any] = {
        "conversation_id": conversation.id,
        "agent_id": agent.id,
        "agent_name": agent.name,
        "agent_avatar_url": _get_agent_avatar_url(agent, db),
        "ecosystem_id": agent.ecosystem_id,
        "ecosystem_slug": agent.ecosystem.slug if agent.ecosystem else None,
        "websocket_url": ws_url,
        # Issue the raw URL exactly once (this response). The DB only holds the hash.
        "conversation_url": (
            f"/share/conversation/{raw_share_token}" if raw_share_token else None
        ),
    }
    if bug_report is not None:
        response_payload["bug_report_id"] = bug_report.id
        response_payload["bug_reference_code"] = bug_report.reference_code
        response_payload["opening_pending"] = bool(wants_opening)
    return response_payload


@router.post("/conversations/{conversation_id}/messages/stream")
async def add_public_message_stream(
    request: Request,
    conversation_id: int,
    message: PublicConversationMessageDTO,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Public streaming chat endpoint (supports guests).

    - Public guest chats: access_level="public" (anyone can post, rate limited)
    - Private guest chats: access_level="private" (only the initiating guest session may post)
    """
    from modules.conversations.graph_executor import ConversationGraphExecutor

    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Public discover path: same availability as chat initiation (interactive
    # surface). Checked BEFORE metering so a chat blocked by maintenance /
    # agent-disabled / activity-pause doesn't burn the visitor's quota for an
    # outage they didn't cause. (Backbone-down is handled inside the rate
    # limiter itself, which skips the meter when it can't serve.)
    if conversation.agent_id:
        from modules.services.degradation_message_service import check_public_discover_chat_availability
        from fastapi.responses import JSONResponse

        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()
        if agent:
            degradation_response = check_public_discover_chat_availability(db, agent)
            if degradation_response:
                return JSONResponse(status_code=503, content=degradation_response)

    # Rate limit (public endpoint) — only after we know the chat is serviceable.
    await rate_limit_public_endpoint(
        request,
        resource_type="conversation_message",
        resource_id=int(conversation_id),
        interaction_type="chat_message",
        user=viewer,
    )

    # Access checks (shared predicate)
    guest_session_id: Optional[str] = None
    if viewer is None:
        guest_session_id = _resolve_guest_session_id(request, None)
    assert_public_conversation_access(
        conversation,
        db=db,
        viewer=viewer,
        guest_session_id=guest_session_id,
    )

    executor = ConversationGraphExecutor(db)

    try:
        tier0_metadata = run_tier0_gate(
            content=message.content,
            ecosystem_id=int(conversation.ecosystem_id),
            conversation_id=conversation_id,
            user_id=getattr(viewer, "id", None),
        )
    except ChatSecurityBlockedError as blocked:
        try:
            tier0_flags = [
                {
                    "tier": "tier0",
                    "issue_types": ["tier0_blocked"],
                    "severity": "high",
                    "confidence": 1.0,
                }
            ]
            await executor._apply_audit_flags_for_turn(  # internal helper: persist audit/escalation on blocked input
                conversation=conversation,
                flag_payloads=tier0_flags,
                trigger_source="security_tier",
                allow_restrict=True,
            )
        except Exception as audit_err:
            logger.warning(
                "[PUBLIC_CHAT] Failed to persist audit state for tier0 block | conversation_id=%s error=%s",
                conversation_id,
                audit_err,
            )
        raise HTTPException(status_code=400, detail=blocked.message)

    async def generate():
        try:
            from modules.conversations.chat_surface import (
                ChatSurface,
                default_turn_metadata,
            )

            # Build the caller-specific metadata, then merge the
            # surface-canonical defaults underneath via default_turn_metadata.
            # ``activity_category="interactive_chat"`` is filled in by the
            # helper (PUBLIC_STREAMED is in the interactive set), so guest
            # turns without a ``user`` aren't reclassified as
            # autonomous_tasks. ``telemetry.surface="public_streamed"`` is
            # also added there. Caller-supplied keys win on conflict.
            extra: Dict[str, Any] = dict(message.metadata) if isinstance(message.metadata, dict) else {}
            if viewer is None and guest_session_id:
                extra["guest_session_id"] = guest_session_id
            extra["public_endpoint"] = True
            if tier0_metadata:
                extra["security_tier0"] = tier0_metadata
            # Keep the legacy fine-grained telemetry tags alongside the
            # canonical surface — operators may pivot on these in
            # existing dashboards.
            existing_telemetry = extra.get("telemetry") if isinstance(extra.get("telemetry"), dict) else {}
            extra["telemetry"] = {
                "modality": "text",
                "audience": "public",
                "transport": "sse",
                **existing_telemetry,
            }
            md = default_turn_metadata(ChatSurface.PUBLIC_STREAMED, extra=extra)

            # Transient queue-status hint (status_brief artifact) so the
            # "Thinking…" phase shows model availability. Fail-soft: None → skip.
            from modules.conversations.queue_status import build_llm_queue_status_event
            _queue_status = build_llm_queue_status_event()
            if _queue_status is not None:
                yield f"data: {json.dumps(_queue_status)}\n\n"
            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=message.content,
                user=viewer,
                metadata=md,
            ):
                yield f"data: {json.dumps(chunk)}\n\n"
        except Exception as e:
            error_id = uuid.uuid4().hex[:12]
            logger.error("Public streaming error: ref=%s error=%s", error_id, e)
            error_chunk = {
                "type": "error",
                "error": _build_safe_public_error(GENERIC_PUBLIC_ERROR, error_id),
                "conversation_id": conversation_id,
            }
            yield f"data: {json.dumps(error_chunk)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/bug-intake/agent")
async def get_public_bug_intake_agent(
    db: Session = Depends(get_db),
):
    """Resolve the public bug-intake agent (if configured).

    The frontend calls this to find the agent_id it should POST to when the
    user clicks "Report bug". If intake is disabled or unconfigured, returns
    ``{enabled: false}`` and the client hides the button.
    """
    from modules.constants import ADMIN_ECOSYSTEM_ID
    from modules.services.degradation_message_service import check_public_discover_chat_availability

    agent, cfg = _resolve_bug_intake_agent(db, ADMIN_ECOSYSTEM_ID)
    if not agent:
        return {"enabled": False}
    chat_available = check_public_discover_chat_availability(db, agent) is None
    return {
        "enabled": True,
        "chat_available": chat_available,
        "agent_id": agent.id,
        "agent_name": agent.name,
        "agent_slug": agent.slug,
        "ecosystem_id": agent.ecosystem_id,
        "ecosystem_slug": agent.ecosystem.slug if agent.ecosystem else None,
        "agent_avatar_url": _get_agent_avatar_url(agent, db),
        "rate_limit_per_hour": cfg.get("rate_limit_per_hour"),
        "allow_create_issue": bool(cfg.get("allow_create_issue")),
    }


@router.get("/conversations/{conversation_id}/details")
async def get_public_conversation_details(
    request: Request,
    conversation_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """Guest-safe hydration for a public (or guest-private) conversation.

    Returns the minimal set of fields ``useGameChat.loadConversation`` needs:
    messages, audit state, session status, access level, and an
    ``opening_pending`` flag so the client knows when to subscribe to the
    opening-stream endpoint.
    """
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    guest_session_id = _resolve_guest_session_id(request, None) if viewer is None else None
    assert_public_conversation_access(conversation, db=db, viewer=viewer, guest_session_id=guest_session_id)

    messages = (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )

    meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
    opening_state = meta.get("bug_report_opening") if isinstance(meta.get("bug_report_opening"), dict) else {}
    opening_pending = bool(opening_state.get("pending")) and not opening_state.get("completed_at")

    return {
        "conversation_id": conversation.id,
        "slug": conversation.slug,
        "access_level": conversation.access_level,
        "agent_id": conversation.agent_id,
        "ecosystem_id": conversation.ecosystem_id,
        "ended_at": conversation.ended_at.isoformat() if getattr(conversation, "ended_at", None) else None,
        "session_status": getattr(conversation, "session_status", None),
        "ended_reason": getattr(conversation, "ended_reason", None),
        "end_summary": getattr(conversation, "end_summary", None),
        "conversation_metadata": {
            # Minimal surface — only fields the client uses. Full metadata stays
            # server-side so we don't leak guest_session_id or ip_address.
            "audit": meta.get("audit"),
            "conversation_context": meta.get("conversation_context"),
            "bug_report_id": meta.get("bug_report_id"),
        },
        "opening_pending": opening_pending,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "sender": m.sender,
                "sender_type": m.sender_type,
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "message_metadata": m.message_metadata,
            }
            for m in messages
        ],
    }


@router.get("/conversations/{conversation_id}/session-hud")
async def get_public_conversation_session_hud(
    request: Request,
    conversation_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """Guest-safe session HUD for public chat surfaces."""
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    guest_session_id = _resolve_guest_session_id(request, None) if viewer is None else None
    assert_public_conversation_access(
        conversation, db=db, viewer=viewer, guest_session_id=guest_session_id
    )

    agent = None
    if conversation.agent_id:
        agent = db.query(Agent).filter(Agent.id == conversation.agent_id).first()

    from modules.services.chat_session_hud_service import build_chat_session_hud

    hud = build_chat_session_hud(
        db,
        conversation=conversation,
        agent=agent,
        viewer=viewer,
        guest_session_id=guest_session_id,
        ip_address=get_client_ip(request),
        include_action_quota=viewer is not None,
        include_cost=False,
    ).to_dict()

    return hud


@router.get("/conversations/{conversation_id}/opening-stream")
async def stream_public_conversation_opening(
    request: Request,
    conversation_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """Stream the assistant-first opening turn for a bug-report conversation.

    Idempotent: if the opening is already complete, emits a single
    ``opening_already_complete`` event and closes.
    """
    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    guest_session_id = _resolve_guest_session_id(request, None) if viewer is None else None
    assert_public_conversation_access(conversation, db=db, viewer=viewer, guest_session_id=guest_session_id)

    meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
    bug_report_id = meta.get("bug_report_id")
    if not bug_report_id:
        raise HTTPException(status_code=400, detail="Conversation is not a bug-report intake")

    # Resolve intake agent for this ecosystem.
    intake_agent, _cfg = _resolve_bug_intake_agent(db, conversation.ecosystem_id)
    if not intake_agent:
        raise HTTPException(status_code=503, detail="Bug intake is not configured")

    bug_report = db.query(BugReport).filter(BugReport.id == bug_report_id).first()

    from modules.services.bug_report_opening_service import (
        BUG_REPORT_OPENING_KEY,
        BugReportOpeningService,
    )
    from modules.services.synthetic_turn import already_completed

    # Short-circuit idempotent
    if already_completed(conversation, BUG_REPORT_OPENING_KEY):
        async def already_done():
            yield f"data: {json.dumps({'type': 'opening_already_complete'})}\n\n"
        return StreamingResponse(
            already_done(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
        )

    async def generate():
        import asyncio
        queue: "asyncio.Queue[Optional[Dict[str, Any]]]" = asyncio.Queue()

        def sink(chunk: Dict[str, Any]):
            # Executor chunks are already dicts; push to queue.
            queue.put_nowait(chunk)

        async def runner():
            try:
                service = BugReportOpeningService(db)
                await service.run_opening(
                    conversation=conversation,
                    agent=intake_agent,
                    bug_report=bug_report,
                    user=viewer,
                    chunk_sink=sink,
                )
            except Exception as e:
                error_id = uuid.uuid4().hex[:12]
                logger.error("Bug-report opening error ref=%s: %s", error_id, e)
                queue.put_nowait({
                    "type": "error",
                    "error": _build_safe_public_error(GENERIC_PUBLIC_ERROR, error_id),
                    "conversation_id": conversation_id,
                })
            finally:
                queue.put_nowait(None)  # sentinel

        task = asyncio.create_task(runner())
        try:
            while True:
                chunk = await queue.get()
                if chunk is None:
                    break
                yield f"data: {json.dumps(chunk)}\n\n"
            yield f"data: {json.dumps({'type': 'opening_complete'})}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


def _get_agent_avatar_url(agent: Agent, db: Session) -> Optional[str]:
    """Helper to get agent avatar URL - uses thumbnail or preview URL."""
    from modules.models import AgentAvatar
    avatar = db.query(AgentAvatar).filter(
        AgentAvatar.agent_id == agent.id,
        AgentAvatar.is_active == True
    ).first()
    if not avatar:
        return None
    # Prefer thumbnail, fallback to preview
    return avatar.thumbnail_url or avatar.preview_url

