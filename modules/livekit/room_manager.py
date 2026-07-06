"""
LiveKit Room Manager for LaborForge.

Manages voice session lifecycle:
- Create rooms with multi-tenant isolation
- Track sessions in database
- Generate participant tokens
- Clean up expired sessions

Session Flow:
    1. Client requests session via API
    2. Room manager creates room and session record
    3. Returns token and connection info to client
    4. Client connects to LiveKit with token
    5. Agent worker joins room and handles voice
    6. Session ends, room cleaned up
"""

import logging
import os
import secrets
from datetime import datetime, timezone
from typing import Optional, Dict, Any, TYPE_CHECKING

from modules.livekit.token_service import LiveKitTokenService

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def _agent_voice_enabled(agent) -> bool:
    """Whether an agent is voice-capable.

    The Agent ORM model doesn't carry a ``voice_enabled`` column —
    voice opt-in lives in the JSON ``settings`` field at
    ``settings.voice.enabled``. Default to True for any agent without
    an explicit setting so unconfigured-but-enabled agents aren't
    silently refused. Operators set ``settings.voice.enabled = false``
    to opt an agent out of voice.

    Earlier code accessed ``agent.voice_enabled`` directly, which
    raised AttributeError because no such column exists. Centralizing
    the lookup here makes the check correct regardless of how the
    setting evolves.
    """
    settings = getattr(agent, "settings", None) or {}
    if not isinstance(settings, dict):
        return True
    voice_settings = settings.get("voice")
    if not isinstance(voice_settings, dict):
        return True
    enabled = voice_settings.get("enabled", True)
    return bool(enabled)


class VoiceSessionInfo:
    """
    Information returned when creating a voice session.
    """

    def __init__(
        self,
        session_id: str,
        room_name: str,
        participant_token: str,
        livekit_url: str,
        agent_id: int,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self.session_id = session_id
        self.room_name = room_name
        self.participant_token = participant_token
        self.livekit_url = livekit_url
        self.agent_id = agent_id
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id
        self.conversation_id = conversation_id
        self.metadata = metadata or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "room_name": self.room_name,
            "token": self.participant_token,
            "livekit_url": self.livekit_url,
            "agent_id": self.agent_id,
            "ecosystem_id": self.ecosystem_id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "metadata": self.metadata,
        }


class LiveKitRoomManager:
    """
    Manages LiveKit rooms and voice sessions.

    Handles the full lifecycle of voice sessions including:
    - Session creation with token generation
    - Database persistence for tracking
    - Room cleanup on session end
    """

    def __init__(self, db: "Session"):
        """
        Initialize the room manager.

        Args:
            db: SQLAlchemy database session
        """
        self.db = db
        self.token_service = LiveKitTokenService()

    async def create_voice_session(
        self,
        ecosystem_id: int,
        agent_id: int,
        user_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        participant_name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> VoiceSessionInfo:
        """
        Create a new voice session for an agent conversation.

        Args:
            ecosystem_id: Ecosystem for the session
            agent_id: Agent to interact with
            user_id: Optional authenticated user ID
            conversation_id: Optional existing conversation to continue
            participant_name: Display name for the user
            metadata: Additional session metadata

        Returns:
            VoiceSessionInfo with connection details and token
        """
        from modules.models import Agent, Ecosystem, User, Conversation, VoiceSession

        # Validate ecosystem
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == ecosystem_id,
            Ecosystem.is_active == True
        ).first()
        if not ecosystem:
            raise ValueError(f"Ecosystem {ecosystem_id} not found or inactive")

        # Validate agent
        agent = self.db.query(Agent).filter(
            Agent.id == agent_id,
            Agent.ecosystem_id == ecosystem_id,
            Agent.enabled == True
        ).first()
        if not agent:
            raise ValueError(f"Agent {agent_id} not found, disabled, or not in ecosystem")

        # Check agent voice capability. Voice opt-in lives in the
        # agent's settings JSON under ``settings.voice.enabled``;
        # agents without an explicit setting default to voice-capable
        # so the platform doesn't silently refuse for unconfigured
        # agents. Operators who want to disable voice for a specific
        # agent set ``settings.voice.enabled = false``.
        if not _agent_voice_enabled(agent):
            raise ValueError(f"Agent {agent.name} does not have voice enabled")

        # Get or create participant identity
        if user_id:
            user = self.db.query(User).filter(User.id == user_id).first()
            participant_identity = f"user_{user_id}"
            if not participant_name and user:
                participant_name = user.display_name or user.email.split("@")[0]
        else:
            # Anonymous participant
            participant_identity = f"anon_{secrets.token_urlsafe(8)}"
            participant_name = participant_name or "Guest"

        # Generate session ID
        session_id = f"sess_{secrets.token_urlsafe(16)}"

        # Generate room name
        room_name = self.token_service.generate_room_name(
            ecosystem_slug=ecosystem.slug,
            agent_slug=agent.slug,
            session_id=session_id,
        )

        # Create participant token
        token_metadata = {
            "ecosystem_id": ecosystem_id,
            "agent_id": agent_id,
            "user_id": user_id,
        }

        participant_token = self.token_service.create_participant_token(
            room_name=room_name,
            participant_identity=participant_identity,
            participant_name=participant_name,
            metadata=str(token_metadata),
        )

        # Create or get conversation for this session
        if conversation_id:
            conversation = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
            if not conversation:
                raise ValueError("Conversation not found")
            if int(conversation.ecosystem_id or 0) != int(ecosystem_id):
                raise ValueError("Conversation is outside the requested ecosystem")
            if int(conversation.agent_id or 0) != int(agent_id):
                raise ValueError("Conversation does not belong to the requested agent")
            if user_id is not None and conversation.created_by_user_id not in (None, user_id):
                allowed_user_ids = getattr(conversation, "can_continue_user_ids", None) or []
                if user_id not in allowed_user_ids:
                    raise ValueError("Conversation cannot be continued by this user")
            if user_id is None and conversation.created_by_user_id is not None:
                raise ValueError("Authentication is required to continue this conversation")
        else:
            # Create new conversation for this voice session
            conversation = Conversation(
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                created_by_user_id=user_id,
                title=f"Voice chat with {agent.name}",
                metadata={"voice_session": True, "livekit": True},
            )
            self.db.add(conversation)
            self.db.flush()
            conversation_id = conversation.id

        # Create voice session record
        voice_session = VoiceSession(
            session_id=session_id,
            room_name=room_name,
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            conversation_id=conversation_id,
            status="created",
            session_metadata=metadata or {},
        )
        self.db.add(voice_session)
        self.db.commit()

        logger.info(
            "Created voice session %s for agent %s in ecosystem %s",
            session_id,
            agent.slug,
            ecosystem.slug,
        )

        return VoiceSessionInfo(
            session_id=session_id,
            room_name=room_name,
            participant_token=participant_token,
            livekit_url=self.token_service.get_livekit_url(),
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            user_id=user_id,
            conversation_id=conversation_id,
            metadata=metadata,
        )

    async def create_agent_conversation_session(
        self,
        ecosystem_id: int,
        agent_a_id: int,
        agent_b_id: int,
        opening_prompt: str,
        listener_user_id: Optional[int] = None,
        listener_name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Create a multi-agent voice conversation in a single LiveKit room.

        Both agents join the same room as distinct framework-managed
        participants, each running its own STT → LangGraph → TTS pipeline.
        They share one ``Conversation`` row so each agent's LangGraph
        context sees the other agent's turns. A read-only listener token
        is also returned so a browser can spectate.

        Architecture:
          - One shared ``Conversation`` of metadata-tagged kind
            ``agent_conversation`` so callers can filter for these later.
          - Two ``VoiceSession`` rows (one per agent), both linked to
            the same conversation.
          - Two explicit-dispatch jobs (one per agent), each with JSON
            metadata identifying which agent the job runs as. ``agent_a``
            is the initiator and speaks ``opening_prompt`` first; ``agent_b``
            waits for audio.
          - One listener token issued for the same room with
            ``can_publish=False``.

        Args:
            ecosystem_id: Both agents must belong to this ecosystem.
            agent_a_id: First agent. Speaks the opening prompt.
            agent_b_id: Second agent. Waits, then responds.
            opening_prompt: Text agent_a speaks at the start to break
                silence and seed the conversation.
            listener_user_id: Optional user identity for the listener
                token. Anonymous if None.
            listener_name: Display name for the listener participant.
            metadata: Optional additional metadata to attach to both
                voice-session rows (under ``session_metadata``).

        Returns:
            Dict with:
              - room_name
              - conversation_id
              - session_a: {session_id, agent_id, slug}
              - session_b: {session_id, agent_id, slug}
              - listener_token
              - livekit_url
              - dispatched: bool — whether agent dispatches were sent
                to the LiveKit Agent Dispatch API. False if dispatch
                failed (the rows are still created so the caller can
                retry).
              - dispatch_error: Optional[str]

        Raises:
            ValueError: If ecosystem missing/inactive, either agent
                missing/disabled/voice-disabled, or the two agents
                resolve to the same row.
        """
        from modules.models import Agent, Ecosystem, User, Conversation, VoiceSession

        if agent_a_id == agent_b_id:
            raise ValueError("agent_a_id and agent_b_id must be distinct")

        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == ecosystem_id,
            Ecosystem.is_active == True,  # noqa: E712
        ).first()
        if not ecosystem:
            raise ValueError(f"Ecosystem {ecosystem_id} not found or inactive")

        agents = (
            self.db.query(Agent)
            .filter(
                Agent.id.in_([agent_a_id, agent_b_id]),
                Agent.ecosystem_id == ecosystem_id,
                Agent.enabled == True,  # noqa: E712
            )
            .all()
        )
        agents_by_id = {a.id: a for a in agents}
        agent_a = agents_by_id.get(agent_a_id)
        agent_b = agents_by_id.get(agent_b_id)
        if not agent_a or not agent_b:
            missing = [
                aid for aid in (agent_a_id, agent_b_id) if aid not in agents_by_id
            ]
            raise ValueError(
                f"Agent(s) not found, disabled, or outside ecosystem: {missing}"
            )

        for agent in (agent_a, agent_b):
            if not _agent_voice_enabled(agent):
                raise ValueError(
                    f"Agent {agent.slug!r} does not have voice enabled"
                )

        # Shared room — name carries the multi-agent marker so the
        # entrypoint knows to read job metadata rather than parse the
        # room name. The listener token uses this same room name.
        session_token = secrets.token_urlsafe(16)
        room_name = f"{ecosystem.slug}:agent-conversation:{session_token}"

        # Shared conversation. We don't set agent_id to either of the
        # two agents — both will write to it as themselves through the
        # LangGraph executor, and the metadata flag lets downstream
        # code recognize it as a multi-agent conversation.
        ecosystem_access_level = ecosystem.access_level if ecosystem else "private"
        shared_metadata = {
            "voice_session": True,
            "livekit": True,
            "kind": "agent_conversation",
            "agent_a_id": agent_a.id,
            "agent_b_id": agent_b.id,
            "agent_a_slug": agent_a.slug,
            "agent_b_slug": agent_b.slug,
            "opening_prompt": opening_prompt,
            **(metadata or {}),
        }
        conversation = Conversation(
            ecosystem_id=ecosystem_id,
            agent_id=agent_a.id,  # primary author for joins; both write
            created_by_user_id=listener_user_id,
            title=f"Voice: {agent_a.name} × {agent_b.name}",
            metadata=shared_metadata,
            access_level=ecosystem_access_level,
        )
        self.db.add(conversation)
        self.db.flush()
        conversation_id = conversation.id

        def _make_voice_session(agent: Agent) -> VoiceSession:
            session_id = f"sess_{secrets.token_urlsafe(16)}"
            voice_session = VoiceSession(
                session_id=session_id,
                room_name=room_name,
                agent_id=agent.id,
                ecosystem_id=ecosystem_id,
                user_id=None,  # Agent-to-agent has no user actor
                conversation_id=conversation_id,
                status="created",
                session_metadata={
                    "kind": "agent_conversation",
                    "peer_agent_id": (
                        agent_b.id if agent.id == agent_a.id else agent_a.id
                    ),
                    **(metadata or {}),
                },
            )
            self.db.add(voice_session)
            return voice_session

        voice_session_a = _make_voice_session(agent_a)
        voice_session_b = _make_voice_session(agent_b)
        self.db.commit()

        # Listener token — read-only spectator. Issued for the same
        # room name as the agents.
        listener_identity = (
            f"listener_{listener_user_id}"
            if listener_user_id is not None
            else f"listener_{secrets.token_urlsafe(8)}"
        )
        if listener_user_id and not listener_name:
            user = self.db.query(User).filter(User.id == listener_user_id).first()
            if user:
                listener_name = user.display_name or (user.email or "").split("@")[0]
        listener_token = self.token_service.create_participant_token(
            room_name=room_name,
            participant_identity=listener_identity,
            participant_name=listener_name or "Listener",
            can_publish=False,
            can_subscribe=True,
            can_publish_data=False,
        )

        # Dispatch the two agent workers. Both target the same room,
        # each carries its own metadata so the entrypoint can pick the
        # right agent identity. We do this best-effort — if the dispatch
        # fails (e.g. LiveKit is offline), we still return the rows so
        # the caller can retry the dispatch separately.
        dispatch_error = None
        dispatched = False
        try:
            await self._dispatch_agent_workers(
                room_name=room_name,
                ecosystem_slug=ecosystem.slug,
                agents_with_metadata=[
                    {
                        "agent_slug": agent_a.slug,
                        "session_id": voice_session_a.session_id,
                        "is_initiator": True,
                        "opening_prompt": opening_prompt,
                    },
                    {
                        "agent_slug": agent_b.slug,
                        "session_id": voice_session_b.session_id,
                        "is_initiator": False,
                        "opening_prompt": None,
                    },
                ],
            )
            dispatched = True
        except Exception as exc:  # noqa: BLE001 — best-effort
            dispatch_error = str(exc)
            logger.exception(
                "[LIVEKIT] Failed to dispatch agent workers for room %s",
                room_name,
            )

        logger.info(
            "Created agent-conversation voice session: room=%s agents=(%s, %s) "
            "ecosystem=%s dispatched=%s",
            room_name,
            agent_a.slug,
            agent_b.slug,
            ecosystem.slug,
            dispatched,
        )

        return {
            "room_name": room_name,
            "conversation_id": conversation_id,
            "session_a": {
                "session_id": voice_session_a.session_id,
                "agent_id": agent_a.id,
                "slug": agent_a.slug,
                "name": agent_a.name,
            },
            "session_b": {
                "session_id": voice_session_b.session_id,
                "agent_id": agent_b.id,
                "slug": agent_b.slug,
                "name": agent_b.name,
            },
            "listener_token": listener_token,
            "livekit_url": self.token_service.get_livekit_url(),
            "dispatched": dispatched,
            "dispatch_error": dispatch_error,
        }

    async def _dispatch_agent_workers(
        self,
        room_name: str,
        ecosystem_slug: str,
        agents_with_metadata: list,
    ) -> None:
        """Dispatch one agent worker per agent into a shared room.

        Uses the LiveKit Agent Dispatch API. Each dispatch carries
        JSON-encoded metadata that the worker entrypoint reads via
        ``resolve_dispatch_context`` to determine which agent it should
        run as.

        Raises on the first dispatch error so the caller can surface it
        and decide whether to retry. Any partial dispatches (some succeeded,
        one failed) are left in place — the caller may call this again
        to dispatch only the missing ones in a future iteration.
        """
        import json
        from livekit import api

        api_key = os.getenv("LIVEKIT_API_KEY")
        api_secret = os.getenv("LIVEKIT_API_SECRET")
        # Server-to-server URL (e.g. ws://livekit:7880 inside the Docker
        # network). Listener tokens use the EXTERNAL url
        # (wss://laborforge.localhost/livekit) so browsers can connect via the
        # nginx proxy; the API container itself talks to LiveKit directly
        # by container DNS.
        livekit_url = self.token_service.get_internal_url()
        if not api_key or not api_secret:
            raise RuntimeError(
                "LIVEKIT_API_KEY and LIVEKIT_API_SECRET must be set to "
                "dispatch multi-agent voice workers"
            )

        async with api.LiveKitAPI(livekit_url, api_key, api_secret) as lk:
            for agent_meta in agents_with_metadata:
                metadata_json = json.dumps(
                    {
                        "ecosystem_slug": ecosystem_slug,
                        **agent_meta,
                    }
                )
                # ``agent_name`` must match the WorkerOptions registration
                # in modules/livekit/agent_worker.py:main(). Without it
                # the LiveKit Agent Dispatch API rejects the request with
                # "no matching worker registered."
                request = api.CreateAgentDispatchRequest(
                    agent_name="laborforge-voice",
                    room=room_name,
                    metadata=metadata_json,
                )
                await lk.agent_dispatch.create_dispatch(request)

    async def start_session(self, session_id: str) -> bool:
        """
        Mark a session as started (participant connected).

        Args:
            session_id: Session ID to update

        Returns:
            True if session was updated, False if not found
        """
        from modules.models import VoiceSession

        session = self.db.query(VoiceSession).filter(
            VoiceSession.session_id == session_id
        ).first()

        if session:
            session.status = "active"
            session.started_at = datetime.now(timezone.utc)
            self.db.commit()
            logger.info("Voice session %s started", session_id)
            return True

        return False

    async def end_session(
        self,
        session_id: str,
        duration_seconds: Optional[int] = None,
    ) -> bool:
        """
        Mark a session as ended and clean up.

        Args:
            session_id: Session ID to end
            duration_seconds: Optional session duration

        Returns:
            True if session was updated, False if not found
        """
        from modules.models import VoiceSession

        session = self.db.query(VoiceSession).filter(
            VoiceSession.session_id == session_id
        ).first()

        if session:
            session.status = "ended"
            session.ended_at = datetime.now(timezone.utc)

            # Calculate duration if not provided
            if duration_seconds:
                session.duration_seconds = duration_seconds
            elif session.started_at:
                delta = datetime.now(timezone.utc) - session.started_at
                session.duration_seconds = int(delta.total_seconds())

            self.db.commit()
            logger.info(
                "Voice session %s ended (duration: %ss)",
                session_id,
                session.duration_seconds,
            )
            return True

        return False

    async def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """
        Get session information.

        Args:
            session_id: Session ID to look up

        Returns:
            Session data dict or None if not found
        """
        from modules.models import VoiceSession

        session = self.db.query(VoiceSession).filter(
            VoiceSession.session_id == session_id
        ).first()

        if session:
            return {
                "session_id": session.session_id,
                "room_name": session.room_name,
                "agent_id": session.agent_id,
                "ecosystem_id": session.ecosystem_id,
                "user_id": session.user_id,
                "conversation_id": session.conversation_id,
                "status": session.status,
                "started_at": session.started_at.isoformat() if session.started_at else None,
                "ended_at": session.ended_at.isoformat() if session.ended_at else None,
                "duration_seconds": session.duration_seconds,
                "metadata": session.session_metadata,
            }

        return None

    async def get_active_sessions_for_agent(
        self,
        agent_id: int,
    ) -> list:
        """
        Get all active sessions for an agent.

        Args:
            agent_id: Agent to query

        Returns:
            List of active session dicts
        """
        from modules.models import VoiceSession

        sessions = self.db.query(VoiceSession).filter(
            VoiceSession.agent_id == agent_id,
            VoiceSession.status.in_(["created", "active"])
        ).all()

        return [
            {
                "session_id": s.session_id,
                "room_name": s.room_name,
                "user_id": s.user_id,
                "status": s.status,
                "started_at": s.started_at.isoformat() if s.started_at else None,
            }
            for s in sessions
        ]
