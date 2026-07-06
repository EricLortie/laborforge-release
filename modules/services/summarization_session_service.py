"""
Summarization Session Service

**DEPRECATED in workflow use (2026-05-16). Module retained for future re-instate.**

Originally designed to reuse one persistent Summarizer conversation per
ecosystem across multiple summarization runs ("reduce conversation spam,
preserve agent context, enable compaction testing"). The
`document-summarization` and `conversation-analysis` workflows fed the
session id into AgentCallNode as `reuse_conversation_id`.

Why it was removed from active use:
- AgentCallNode appended a fresh `Summarize this document...` system
  message on every run, and the LLM was sent the full message history
  every turn. After ~30 minutes of activity (the idle window) the
  conversation accumulated hundreds of unrelated system prompts.
- The Summarizer's LLM payload grew large enough that the model would
  duplicate tool calls (`read_document_chunks, read_document_chunks,
  create_summary, create_summary, ...`) and emit `tool_calls` blocks
  whose matching `tool` response messages never landed — orphan
  `tool_call_id`s that strict provider validators (OpenAI direct
  routes, AtlasCloud's adapter for deepseek-v4) reject with
  `AllProvidersFailedError`.
- The intended "conversation compaction" layer was never built. Without
  it, "preserve agent context" is the same thing as "ship a corrupted
  message history."

Re-instate criteria (do all of these BEFORE wiring this back in):
1. AgentCallNode must NOT pass the full conversation history to the
   LLM when `reuse_conversation_id` is set. Either truncate to the
   current run's messages, or treat the conversation as a logical
   container with per-run independent context.
2. A real compaction step must run between runs (rolling summary of
   prior runs, dropping their raw turns), or the session must be hard-
   capped at N messages with auto-rotation.
3. The session must persist tool-call/tool-result pairs atomically —
   never an assistant `tool_calls` block without its matching `tool`
   result messages, even on partial failure.
4. There must be an end-to-end test that runs >20 summarizations
   against a reused session and verifies the payload sent to the
   provider stays well-formed AND under a sensible token budget.

Until those criteria are met, workflows should create fresh
conversations per run (the current state).

Architecture (as-was, for the future re-instate):
- Session conversations live in the ADMIN ecosystem (where Summarizer agent lives)
- This is required for proper tool resolution (system agents need home ecosystem tools)
- session_target_ecosystem_id tracks which ecosystem's content is being processed
- Sessions are reused within a configurable idle threshold
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, Tuple

from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from modules.models import Conversation, Agent, Ecosystem

logger = logging.getLogger(__name__)


class SummarizationSessionService:
    """
    Manages persistent summarization sessions.

    Each ecosystem gets its own session conversation (stored in admin ecosystem)
    that is reused across multiple summarization requests.

    Usage:
        service = SummarizationSessionService(db)
        session = await service.get_or_create_session(
            target_ecosystem_id=5,
            session_type="summarization"
        )
        # Pass session.id to AgentCallNode as reuse_conversation_id
    """

    # Session is considered idle after this duration
    SESSION_IDLE_THRESHOLD_MINUTES = 30

    # Admin ecosystem ID (where system agents live)
    ADMIN_ECOSYSTEM_ID = 1

    def __init__(self, db: Session):
        self.db = db

    def get_or_create_session(
        self,
        target_ecosystem_id: int,
        session_type: str = "summarization",
        agent_slug: str = "summarizer"
    ) -> Tuple[Conversation, bool]:
        """
        Get an active session or create a new one.

        Sessions are scoped to:
        - session_type (e.g., "summarization")
        - target_ecosystem_id (whose content is being processed)

        Returns:
            Tuple of (Conversation, was_created)
            - was_created is True if a new session was created
        """
        # Calculate idle threshold
        idle_threshold = datetime.now(timezone.utc) - timedelta(
            minutes=self.SESSION_IDLE_THRESHOLD_MINUTES
        )

        # Look for an active session
        # Must check both status (conversation status) and session_status (session lifecycle)
        session = self.db.query(Conversation).filter(
            and_(
                Conversation.session_type == session_type,
                Conversation.session_target_ecosystem_id == target_ecosystem_id,
                Conversation.status == "active",
                Conversation.session_status == "active",  # Session lifecycle status
                Conversation.session_visibility == "internal",
                # Session must have recent activity
                or_(
                    Conversation.last_activity_at >= idle_threshold,
                    # Also accept sessions with no activity yet (just created)
                    Conversation.last_activity_at.is_(None)
                )
            )
        ).order_by(Conversation.last_activity_at.desc().nullslast()).first()

        if session:
            logger.info(
                "[SESSION_REUSE] Found active %s session %d for ecosystem %d "
                "(messages: %d, last_activity: %s)",
                session_type,
                session.id,
                target_ecosystem_id,
                session.message_count or 0,
                session.last_activity_at,
            )
            return session, False

        # Create new session
        session = self._create_session(
            target_ecosystem_id=target_ecosystem_id,
            session_type=session_type,
            agent_slug=agent_slug,
        )

        logger.info(
            "[SESSION_CREATE] Created new %s session %d for ecosystem %d",
            session_type,
            session.id,
            target_ecosystem_id,
        )
        return session, True

    def _create_session(
        self,
        target_ecosystem_id: int,
        session_type: str,
        agent_slug: str,
    ) -> Conversation:
        """Create a new session conversation."""
        # Resolve the summarizer (system agent in admin ecosystem), falling
        # back to the admin ecosystem's primary agent when no summarizer is
        # seeded (single-agent / solo installs). The old lookup dead-ended at
        # agent_id=None, which left the session with no agent to run it.
        from modules.services.entity_management.agent_service import AgentService

        svc = AgentService(self.db, ecosystem_id=self.ADMIN_ECOSYSTEM_ID)
        agent = svc.resolve_role_agent(agent_slug)
        agent_id = agent.id if agent else None

        # Get target ecosystem name for title
        target_eco = self.db.query(Ecosystem).filter(
            Ecosystem.id == target_ecosystem_id
        ).first()
        target_name = target_eco.name if target_eco else f"Ecosystem {target_ecosystem_id}"

        # Generate unique identifiers
        session_slug = f"session-{uuid.uuid4().hex[:8]}"
        thread_id = str(uuid.uuid4())

        # Create session conversation in ADMIN ecosystem
        # (where summarizer agent lives, for proper tool resolution)
        session = Conversation(
            slug=session_slug,
            agent_id=agent_id,
            ecosystem_id=self.ADMIN_ECOSYSTEM_ID,  # Admin ecosystem
            title=f"Summarization Session: {target_name}",
            status="active",
            session_status="active",  # Session lifecycle status (checked by graph_executor)
            conversation_type="agent-task",
            conversation_metadata={
                "source": "summarization_session",
                "session_type": session_type,
                "target_ecosystem_id": target_ecosystem_id,
                "target_ecosystem_name": target_name,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "items_processed": 0,
            },
            participants=[
                {"id": agent_id, "type": "agent", "role": "summarizer"}
            ] if agent_id else [],
            langgraph_thread_id=thread_id,
            # Session management fields
            session_type=session_type,
            session_visibility="internal",  # Hidden from user conversation lists
            session_target_ecosystem_id=target_ecosystem_id,
        )

        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)

        return session

    def update_session_activity(
        self,
        session_id: int,
        increment_items: bool = True
    ) -> None:
        """
        Update session activity timestamp and optionally increment items processed.

        Called after each summarization request is processed.
        """
        session = self.db.query(Conversation).filter(
            Conversation.id == session_id
        ).first()

        if not session:
            logger.warning("[SESSION] Cannot update activity: session %d not found", session_id)
            return

        session.last_activity_at = datetime.now(timezone.utc)

        if increment_items:
            metadata = session.conversation_metadata or {}
            metadata["items_processed"] = metadata.get("items_processed", 0) + 1
            metadata["last_item_at"] = datetime.now(timezone.utc).isoformat()
            session.conversation_metadata = metadata

        self.db.commit()

    def get_session_stats(self, session_id: int) -> Dict[str, Any]:
        """Get statistics about a session."""
        session = self.db.query(Conversation).filter(
            Conversation.id == session_id
        ).first()

        if not session:
            return {"error": "Session not found"}

        metadata = session.conversation_metadata or {}

        return {
            "session_id": session.id,
            "session_type": session.session_type,
            "target_ecosystem_id": session.session_target_ecosystem_id,
            "message_count": session.message_count or 0,
            "items_processed": metadata.get("items_processed", 0),
            "created_at": metadata.get("created_at"),
            "last_item_at": metadata.get("last_item_at"),
            "last_activity_at": session.last_activity_at.isoformat() if session.last_activity_at else None,
            "status": session.status,
        }

    def close_session(self, session_id: int, reason: str = "completed") -> None:
        """
        Close a session (mark as archived).

        Closed sessions will not be reused; a new session will be created
        for subsequent requests.
        """
        session = self.db.query(Conversation).filter(
            Conversation.id == session_id
        ).first()

        if not session:
            return

        session.status = "archived"
        session.ended_at = datetime.now(timezone.utc)
        session.ended_reason = reason

        metadata = session.conversation_metadata or {}
        metadata["closed_at"] = datetime.now(timezone.utc).isoformat()
        metadata["close_reason"] = reason
        session.conversation_metadata = metadata

        self.db.commit()

        logger.info(
            "[SESSION_CLOSE] Closed session %d (reason: %s, items: %d)",
            session_id,
            reason,
            metadata.get("items_processed", 0),
        )

    def cleanup_idle_sessions(
        self,
        older_than_minutes: int = 60,
        session_type: Optional[str] = None
    ) -> int:
        """
        Archive sessions that have been idle for too long.

        Returns the number of sessions closed.
        """
        threshold = datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)

        query = self.db.query(Conversation).filter(
            and_(
                Conversation.session_type.isnot(None),
                Conversation.status == "active",
                Conversation.last_activity_at < threshold,
            )
        )

        if session_type:
            query = query.filter(Conversation.session_type == session_type)

        sessions = query.all()

        for session in sessions:
            session.status = "archived"
            session.ended_at = datetime.now(timezone.utc)
            session.ended_reason = "idle_timeout"

            metadata = session.conversation_metadata or {}
            metadata["closed_at"] = datetime.now(timezone.utc).isoformat()
            metadata["close_reason"] = "idle_timeout"
            session.conversation_metadata = metadata

        self.db.commit()

        if sessions:
            logger.info(
                "[SESSION_CLEANUP] Archived %d idle sessions (threshold: %d minutes)",
                len(sessions),
                older_than_minutes,
            )

        return len(sessions)


# Convenience function for workflow nodes
def get_or_create_summarization_session(
    target_ecosystem_id: int,
    session_type: str = "summarization",
) -> Dict[str, Any]:
    """
    Workflow-callable function to get or create a session.

    This function creates its own database session since workflow function_call
    nodes don't inject db automatically.

    Returns dict suitable for workflow state interpolation.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        service = SummarizationSessionService(db)
        session, was_created = service.get_or_create_session(
            target_ecosystem_id=target_ecosystem_id,
            session_type=session_type,
        )

        return {
            "session_conversation_id": session.id,
            "session_thread_id": session.langgraph_thread_id,
            "was_created": was_created,
            "message_count": session.message_count or 0,
        }
    finally:
        db.close()
