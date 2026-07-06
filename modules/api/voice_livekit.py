"""
LiveKit Voice API Endpoints for LaborForge.

Provides REST endpoints for:
- Creating voice sessions (authenticated and public)
- Getting session status
- Managing session lifecycle

Authentication:
- Authenticated endpoints require JWT token
- Public endpoints use agent chat policy (rate_limited/open)
"""

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm.attributes import flag_modified

from modules.database import get_db
from modules.api.access import can_user_continue_conversation, require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user, get_current_user_optional as get_optional_user
from modules.api.credentials import get_ecosystem_id
from modules.api.discover_helpers import get_client_ip
from modules.models import User, Agent, Conversation, VoiceSession
from modules.livekit.room_manager import LiveKitRoomManager, _agent_voice_enabled
from modules.permissions.access_policy import AccessPolicyChecker
from modules.services.voice_opening_service import VoiceOpeningService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/voice/livekit", tags=["voice-livekit"])


# =============================================================================
# Request/Response Models
# =============================================================================


class CreateSessionRequest(BaseModel):
    """Request to create a new voice session."""
    agent_id: int
    conversation_id: Optional[int] = None
    metadata: Optional[dict] = None


class CreatePublicSessionRequest(BaseModel):
    """Request to create a public voice session."""
    ecosystem_id: int
    conversation_id: Optional[int] = None
    participant_name: Optional[str] = None
    metadata: Optional[dict] = None


class VoiceSessionResponse(BaseModel):
    """Response with voice session connection info."""
    session_id: str
    room_name: str
    token: str
    livekit_url: str
    agent_id: int
    ecosystem_id: int
    user_id: Optional[int] = None
    conversation_id: Optional[int] = None

    class Config:
        from_attributes = True


class SessionStatusResponse(BaseModel):
    """Response with session status."""
    session_id: str
    room_name: str
    status: str
    agent_id: int
    ecosystem_id: int
    user_id: Optional[int] = None
    conversation_id: Optional[int] = None
    started_at: Optional[str] = None


class CreateAgentConversationRequest(BaseModel):
    """Request to create an agent-to-agent voice conversation."""
    agent_a_id: int
    agent_b_id: int
    opening_prompt: str
    metadata: Optional[dict] = None


class AgentConversationParticipant(BaseModel):
    """One agent's session info inside an agent-to-agent conversation."""
    session_id: str
    agent_id: int
    slug: str
    name: str


class AgentConversationResponse(BaseModel):
    """Response for an agent-to-agent voice conversation creation.

    The listener_token is the JWT a browser uses to join the room as a
    read-only spectator. The two participants are the agents themselves;
    they're dispatched server-side by the LiveKit Agent Dispatch API so
    no caller-side connection is needed for them.
    """
    room_name: str
    conversation_id: int
    livekit_url: str
    listener_token: str
    session_a: AgentConversationParticipant
    session_b: AgentConversationParticipant
    dispatched: bool
    dispatch_error: Optional[str] = None
    ended_at: Optional[str] = None
    duration_seconds: Optional[int] = None


async def _prepare_livekit_opening(
    *,
    db,
    session_id: str,
    conversation_id: Optional[int],
    agent: Agent,
    user: Optional[User],
    metadata: Optional[Dict[str, Any]],
) -> None:
    if not conversation_id:
        return

    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        return

    session = db.query(VoiceSession).filter(VoiceSession.session_id == session_id).first()
    if not session:
        return

    opening_service = VoiceOpeningService(db)
    opening_result = await opening_service.maybe_open_conversation(
        conversation=conversation,
        agent=agent,
        user=user,
        surface=(metadata or {}).get("surface"),
    )

    session_metadata = dict(session.session_metadata or {})
    session_metadata["voice_opening"] = {
        "executed": bool(opening_result.get("executed")),
        "surface": opening_result.get("surface"),
        "mode": opening_result.get("mode"),
        "text": opening_result.get("text"),
        "message_id": opening_result.get("message_id"),
        "allow_barge_in": bool((opening_result.get("policy") or {}).get("allow_barge_in", True)),
    }
    session.session_metadata = session_metadata
    flag_modified(session, "session_metadata")
    db.commit()


def _validate_authenticated_conversation_attachment(
    *,
    db,
    conversation_id: Optional[int],
    ecosystem_id: int,
    agent_id: int,
    current_user: User,
) -> None:
    if not conversation_id:
        return

    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if int(conversation.ecosystem_id or 0) != int(ecosystem_id):
        raise HTTPException(status_code=403, detail="Conversation is outside the active ecosystem")
    if int(conversation.agent_id or 0) != int(agent_id):
        raise HTTPException(status_code=400, detail="Conversation does not belong to the requested agent")
    if not can_user_continue_conversation(current_user, conversation):
        raise HTTPException(status_code=403, detail="You cannot continue this conversation")


def _validate_public_conversation_attachment(
    *,
    db,
    conversation_id: Optional[int],
    ecosystem_id: int,
    agent_id: int,
    user: Optional[User],
) -> None:
    if not conversation_id:
        return

    conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    if int(conversation.ecosystem_id or 0) != int(ecosystem_id):
        raise HTTPException(status_code=403, detail="Conversation is outside the requested ecosystem")
    if int(conversation.agent_id or 0) != int(agent_id):
        raise HTTPException(status_code=400, detail="Conversation does not belong to the requested agent")
    if user:
        if not can_user_continue_conversation(user, conversation):
            raise HTTPException(status_code=403, detail="You cannot continue this conversation")
    elif conversation.created_by_user_id is not None:
        raise HTTPException(status_code=403, detail="Authentication is required to continue this conversation")


# =============================================================================
# Authenticated Endpoints
# =============================================================================


@router.post("/sessions", response_model=VoiceSessionResponse)
async def create_voice_session(
    request: CreateSessionRequest,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id),
):
    """
    Create a new voice session for an authenticated user.

    Requires:
    - Valid JWT token
    - X-Ecosystem-ID header
    - Agent must have voice_enabled=True
    - User must have access to the agent
    """
    try:
        require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
        _validate_authenticated_conversation_attachment(
            db=db,
            conversation_id=request.conversation_id,
            ecosystem_id=ecosystem_id,
            agent_id=request.agent_id,
            current_user=current_user,
        )
        room_manager = LiveKitRoomManager(db)

        session_info = await room_manager.create_voice_session(
            ecosystem_id=ecosystem_id,
            agent_id=request.agent_id,
            user_id=current_user.id,
            conversation_id=request.conversation_id,
            participant_name=current_user.display_name or current_user.email.split("@")[0],
            metadata=request.metadata,
        )

        agent = db.query(Agent).filter(
            Agent.id == request.agent_id,
            Agent.ecosystem_id == ecosystem_id,
        ).first()
        if agent:
            await _prepare_livekit_opening(
                db=db,
                session_id=session_info.session_id,
                conversation_id=session_info.conversation_id,
                agent=agent,
                user=current_user,
                metadata=request.metadata,
            )

        return VoiceSessionResponse(
            session_id=session_info.session_id,
            room_name=session_info.room_name,
            token=session_info.participant_token,
            livekit_url=session_info.livekit_url,
            agent_id=session_info.agent_id,
            ecosystem_id=session_info.ecosystem_id,
            user_id=session_info.user_id,
            conversation_id=session_info.conversation_id,
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to create voice session: {e}")
        raise HTTPException(status_code=500, detail="Failed to create voice session")


@router.post("/agent-conversation", response_model=AgentConversationResponse)
async def create_agent_conversation(
    request: CreateAgentConversationRequest,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id),
):
    """Create a multi-agent voice conversation in a single LiveKit room.

    Both agents are dispatched server-side as distinct participants in
    the same LiveKit room. The first-named agent (``agent_a_id``) speaks
    ``opening_prompt`` to break the silence; the second waits for audio
    and responds. The caller (the authenticated user) gets a read-only
    listener token so a browser can spectate the conversation.

    Use cases:
      - Demo / launch material: two agents have a real voice conversation
        for a human audience.
      - Inbound voice stack test: the agents-talking-to-each-other path
        exercises the same STT → LangGraph → TTS pipeline an inbound
        phone call would, minus the Twilio bridge.

    Limitations (Phase 1):
      - Both agents share one ``Conversation`` row; each writes its turns
        as itself but the LLM context for each agent treats the other's
        TTS-then-STT'd audio as a "user" message. Attribution refinement
        is a follow-up.
      - Turn-taking is VAD-driven via livekit-agents defaults — both
        agents may occasionally try to speak at the same time. Coordinator
        polish is a follow-up.
      - No frontend UI ships in this PR; callers compose against the
        listener_token using existing LiveKit Player components.

    Requires:
      - Valid JWT token + ecosystem membership.
      - Both agents must belong to the same ecosystem and have
        ``voice_enabled=True``.
      - LIVEKIT_API_KEY + LIVEKIT_API_SECRET must be configured for
        explicit dispatch to work.
    """
    try:
        require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

        if not request.opening_prompt or not request.opening_prompt.strip():
            raise HTTPException(
                status_code=400,
                detail="opening_prompt is required to seed the conversation",
            )

        room_manager = LiveKitRoomManager(db)
        result = await room_manager.create_agent_conversation_session(
            ecosystem_id=ecosystem_id,
            agent_a_id=request.agent_a_id,
            agent_b_id=request.agent_b_id,
            opening_prompt=request.opening_prompt.strip(),
            listener_user_id=current_user.id,
            listener_name=(
                current_user.display_name
                or (current_user.email or "").split("@")[0]
            ),
            metadata=request.metadata,
        )

        return AgentConversationResponse(
            room_name=result["room_name"],
            conversation_id=result["conversation_id"],
            livekit_url=result["livekit_url"],
            listener_token=result["listener_token"],
            session_a=AgentConversationParticipant(**result["session_a"]),
            session_b=AgentConversationParticipant(**result["session_b"]),
            dispatched=result["dispatched"],
            dispatch_error=result.get("dispatch_error"),
        )

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to create agent-conversation session: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to create agent-to-agent voice session",
        )


@router.get("/sessions/{session_id}", response_model=SessionStatusResponse)
async def get_session_status(
    session_id: str,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get the status of a voice session.

    Only the session owner or superusers can view session status.
    """
    room_manager = LiveKitRoomManager(db)
    session = await room_manager.get_session(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Check ownership
    if not current_user.is_superuser and session.get("user_id") != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to view this session")

    return SessionStatusResponse(**session)


@router.post("/sessions/{session_id}/end")
async def end_voice_session(
    session_id: str,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    End a voice session.

    Only the session owner or superusers can end a session.
    """
    room_manager = LiveKitRoomManager(db)
    session = await room_manager.get_session(session_id)

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Check ownership
    if not current_user.is_superuser and session.get("user_id") != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to end this session")

    success = await room_manager.end_session(session_id)
    if not success:
        raise HTTPException(status_code=500, detail="Failed to end session")

    return {"status": "ended", "session_id": session_id}


# =============================================================================
# Public Endpoints (for rate_limited/open agents)
# =============================================================================


@router.post("/sessions/public/{agent_slug}", response_model=VoiceSessionResponse)
async def create_public_voice_session(
    agent_slug: str,
    http_request: Request,
    request: CreatePublicSessionRequest,
    db=Depends(get_db),
    user: Optional[User] = Depends(get_optional_user),
):
    """
    Create a voice session for a public agent.

    For agents with chat_policy='rate_limited' or 'open'.
    No authentication required, but rate limiting applies.

    Args:
        agent_slug: Agent slug to chat with
        request: Session creation request with ecosystem_id
    """
    # Look up agent by slug in the specified ecosystem
    agent = db.query(Agent).filter(
        Agent.slug == agent_slug,
        Agent.ecosystem_id == request.ecosystem_id,
        Agent.enabled == True,
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Check agent voice capability (settings.voice.enabled — the Agent model
    # has no voice_enabled column; see _agent_voice_enabled)
    if not _agent_voice_enabled(agent):
        raise HTTPException(status_code=400, detail="Agent does not support voice")

    checker = AccessPolicyChecker(db)
    interaction_result = checker.can_interact(agent, user, 'chat', get_client_ip(http_request))
    if not interaction_result.allowed:
        status_code = 401 if agent.chat_policy in ("authenticated", "members_only") and not user else 403
        raise HTTPException(status_code=status_code, detail=interaction_result.reason or "Voice chat not available")

    try:
        _validate_public_conversation_attachment(
            db=db,
            conversation_id=request.conversation_id,
            ecosystem_id=request.ecosystem_id,
            agent_id=agent.id,
            user=user,
        )
        room_manager = LiveKitRoomManager(db)

        session_info = await room_manager.create_voice_session(
            ecosystem_id=request.ecosystem_id,
            agent_id=agent.id,
            user_id=user.id if user else None,
            conversation_id=request.conversation_id,
            participant_name=request.participant_name or "Guest",
            metadata=request.metadata,
        )

        await _prepare_livekit_opening(
            db=db,
            session_id=session_info.session_id,
            conversation_id=session_info.conversation_id,
            agent=agent,
            user=user,
            metadata=request.metadata,
        )

        return VoiceSessionResponse(
            session_id=session_info.session_id,
            room_name=session_info.room_name,
            token=session_info.participant_token,
            livekit_url=session_info.livekit_url,
            agent_id=session_info.agent_id,
            ecosystem_id=session_info.ecosystem_id,
            user_id=session_info.user_id,
            conversation_id=session_info.conversation_id,
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to create public voice session: {e}")
        raise HTTPException(status_code=500, detail="Failed to create voice session")


# =============================================================================
# Agent Session Management (for internal use)
# =============================================================================


@router.get("/agents/{agent_id}/sessions")
async def get_agent_active_sessions(
    agent_id: int,
    db=Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id),
):
    """
    Get active voice sessions for an agent.

    Requires ecosystem admin or superuser.
    """
    from modules.models import UserEcosystemMembership

    # Check if user is ecosystem admin or superuser
    if not current_user.is_superuser:
        membership = db.query(UserEcosystemMembership).filter(
            UserEcosystemMembership.user_id == current_user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
            UserEcosystemMembership.role.in_(["owner", "admin"]),
        ).first()

        if not membership:
            raise HTTPException(
                status_code=403,
                detail="Admin access required"
            )

    room_manager = LiveKitRoomManager(db)
    sessions = await room_manager.get_active_sessions_for_agent(agent_id)

    return {
        "agent_id": agent_id,
        "active_sessions": sessions,
        "count": len(sessions),
    }
