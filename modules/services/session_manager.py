"""
Session Lifecycle Manager

Manages the lifecycle of conversation sessions across all modalities
(web chat, phone calls, API, real-time streams).

This service provides:
- Session state transitions (active → completed/terminated/transferred/expired)
- Timeout detection and handling
- Handoff/transfer management
- Session configuration inheritance (conversation → agent → ecosystem)
- Integration with graph executor for turn limits

Session States:
- active: Session is ongoing, accepting messages
- completed: Session ended naturally (resolved, goal achieved)
- terminated: Session forcibly ended (error, policy violation)
- transferred: Session handed off to another agent or human
- expired: Session ended due to timeout/inactivity
- paused: Session temporarily paused (can be resumed)

End Reasons:
- resolved: User's goal was achieved
- user_ended: User explicitly ended the session
- agent_ended: Agent called end_session tool
- timeout: Idle timeout exceeded
- max_turns: Maximum turns reached
- max_duration: Maximum duration exceeded
- error: Unrecoverable error occurred
- transferred: Session was transferred
- policy_violation: Policy violation detected
- system_shutdown: System shutdown/maintenance
"""

import logging
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Ecosystem, User

logger = logging.getLogger(__name__)


class SessionStatus(str, Enum):
    """Session lifecycle states."""
    ACTIVE = "active"
    COMPLETED = "completed"
    TERMINATED = "terminated"
    TRANSFERRED = "transferred"
    EXPIRED = "expired"
    PAUSED = "paused"


class EndReason(str, Enum):
    """Reasons for session ending."""
    RESOLVED = "resolved"
    USER_ENDED = "user_ended"
    AGENT_ENDED = "agent_ended"
    TIMEOUT = "timeout"
    MAX_TURNS = "max_turns"
    MAX_DURATION = "max_duration"
    ERROR = "error"
    TRANSFERRED = "transferred"
    POLICY_VIOLATION = "policy_violation"
    SYSTEM_SHUTDOWN = "system_shutdown"


class HandoffTargetType(str, Enum):
    """Types of handoff targets."""
    HUMAN = "human"
    AGENT = "agent"
    QUEUE = "queue"
    EXTERNAL = "external"


# Default session configuration.
#
# These defaults target autonomous agent dialogue (multi-stage onboarding,
# scheduled autonomy moments, supervised groups), not human-interactive
# chat. A single agent turn can include long-running reasoning and tool
# calls; AWS Bedrock AgentCore ships a 15-minute idle default, and
# Anthropic's 2026 deployment data shows 99.9p single-turn duration
# above 45 minutes. The previous 5-minute / 1-hour defaults were sized
# for human chat and caused the May 2026 reset to silently kill 11
# in-flight onboarding interviews via the idle sweep.
#
# Voice and short-form chat surfaces should override these in their
# own session_config; the defaults are for the long-running case.
DEFAULT_SESSION_CONFIG = {
    "idle_timeout_seconds": 1800,       # 30 minutes
    "max_duration_seconds": 21600,      # 6 hours
    "max_turns": 100,                   # Max turns before auto-end
    "allow_agent_termination": True,    # Agent can call end_session
    "termination_requires_summary": True,
    "voice": {
        "end_on_silence_seconds": 10,
        "goodbye_phrases": ["Goodbye", "Take care", "Have a great day"],
    },
    "api": {
        "return_session_summary": True,
    },
}


class SessionManager:
    """
    Manages conversation session lifecycles.

    This service is the single source of truth for session state transitions.
    All session ending/transferring should go through this service.
    """

    def __init__(self, db: Session):
        """
        Initialize the session manager.

        Args:
            db: Database session
        """
        self.db = db

    def get_session_config(self, conversation: Conversation) -> Dict[str, Any]:
        """
        Get effective session config for a conversation.

        Config is inherited: conversation.session_config > agent.settings > ecosystem.settings
        """
        config = DEFAULT_SESSION_CONFIG.copy()

        # Layer 1: Ecosystem settings
        if conversation.ecosystem and conversation.ecosystem.settings:
            eco_session_config = conversation.ecosystem.settings.get("session_config", {})
            config = self._merge_config(config, eco_session_config)

        # Layer 2: Agent settings (if applicable)
        if conversation.agent and conversation.agent.settings:
            agent_session_config = conversation.agent.settings.get("session_config", {})
            config = self._merge_config(config, agent_session_config)

        # Layer 3: Conversation-specific config (highest priority)
        if conversation.session_config:
            config = self._merge_config(config, conversation.session_config)

        return config

    def _merge_config(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        """Deep merge config dicts, with override taking precedence."""
        result = base.copy()
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._merge_config(result[key], value)
            else:
                result[key] = value
        return result

    def check_session_limits(
        self,
        conversation: Conversation,
    ) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Check if session has exceeded any limits.

        Returns:
            Tuple of (should_end, end_reason, end_message)
        """
        config = self.get_session_config(conversation)
        now = datetime.now(timezone.utc)

        # Check max_turns (handle None values from config)
        max_turns = config.get("max_turns") or 100
        message_count = conversation.message_count or 0
        if message_count >= max_turns:
            return (
                True,
                EndReason.MAX_TURNS.value,
                f"Session ended: Maximum of {max_turns} turns reached.",
            )

        # Check max_duration (handle None values from config)
        max_duration = config.get("max_duration_seconds") or 3600
        if conversation.created_at:
            created_at = conversation.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            duration = (now - created_at).total_seconds()
            if duration >= max_duration:
                return (
                    True,
                    EndReason.MAX_DURATION.value,
                    f"Session ended: Maximum duration of {max_duration // 60} minutes reached.",
                )

        # Check idle_timeout (handle None values from config)
        idle_timeout = config.get("idle_timeout_seconds") or 300
        last_activity = conversation.last_activity_at or conversation.updated_at
        if last_activity:
            if last_activity.tzinfo is None:
                last_activity = last_activity.replace(tzinfo=timezone.utc)
            idle_time = (now - last_activity).total_seconds()
            if idle_time >= idle_timeout:
                return (
                    True,
                    EndReason.TIMEOUT.value,
                    f"Session ended: No activity for {idle_timeout // 60} minutes.",
                )

        return (False, None, None)

    def end_session(
        self,
        conversation: Conversation,
        reason: str,
        summary: Optional[str] = None,
        ended_by_type: Optional[str] = None,
        ended_by_id: Optional[int] = None,
        commit: bool = True,
    ) -> Conversation:
        """
        End a session with the specified reason.

        Args:
            conversation: The conversation to end
            reason: End reason (from EndReason enum)
            summary: Optional summary of the conversation
            ended_by_type: Who ended it (user, agent, system)
            ended_by_id: ID of who ended it
            commit: Whether to commit the transaction

        Returns:
            Updated conversation
        """
        if conversation.session_status != SessionStatus.ACTIVE.value:
            logger.warning(
                f"Attempted to end session {conversation.id} but it's already {conversation.session_status}"
            )
            return conversation

        now = datetime.now(timezone.utc)

        # Determine session_status based on reason
        if reason == EndReason.TRANSFERRED.value:
            session_status = SessionStatus.TRANSFERRED.value
        elif reason == EndReason.TIMEOUT.value:
            session_status = SessionStatus.EXPIRED.value
        elif reason in [EndReason.ERROR.value, EndReason.POLICY_VIOLATION.value]:
            session_status = SessionStatus.TERMINATED.value
        else:
            session_status = SessionStatus.COMPLETED.value

        # Update conversation
        conversation.session_status = session_status
        conversation.ended_at = now
        conversation.ended_reason = reason
        conversation.ended_by_entity_type = ended_by_type
        conversation.ended_by_entity_id = ended_by_id

        if summary:
            conversation.end_summary = summary

        # Compute conversation outcome based on ended reason and session data
        outcome, outcome_metrics = self._compute_outcome(conversation, reason)
        conversation.outcome = outcome
        conversation.outcome_metrics = outcome_metrics
        conversation.outcome_assessed_at = now
        conversation.outcome_assessed_by = "system"

        # Also update the legacy status field for compatibility
        if session_status == SessionStatus.COMPLETED.value:
            conversation.status = "archived"
        elif session_status == SessionStatus.TERMINATED.value:
            conversation.status = "failed" if reason == EndReason.ERROR.value else "archived"

        if commit:
            self.db.commit()

        logger.info(
            f"Session {conversation.id} ended: status={session_status}, reason={reason}, "
            f"ended_by={ended_by_type}:{ended_by_id}"
        )

        return conversation

    def _compute_outcome(
        self,
        conversation: Conversation,
        reason: str,
    ) -> Tuple[str, Dict[str, Any]]:
        """
        Compute conversation outcome quality and metrics.

        Args:
            conversation: The conversation being ended
            reason: End reason

        Returns:
            Tuple of (outcome_value, outcome_metrics_dict)
        """
        now = datetime.now(timezone.utc)

        # Calculate duration
        duration_seconds = 0.0
        if conversation.created_at:
            created_at = conversation.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            duration_seconds = (now - created_at).total_seconds()

        # Build outcome metrics
        metrics = {
            "duration_seconds": round(duration_seconds, 1),
            "message_count": conversation.message_count or 0,
            "total_tokens": conversation.total_tokens or 0,
            "conversation_type": conversation.conversation_type,
            "ended_reason": reason,
        }

        # Count messages by role if we have access
        if conversation.messages:
            user_msgs = sum(1 for m in conversation.messages if m.role == "user")
            agent_msgs = sum(1 for m in conversation.messages if m.role == "assistant")
            metrics["user_message_count"] = user_msgs
            metrics["agent_message_count"] = agent_msgs

            # Calculate tool calls count
            tool_calls = 0
            for msg in conversation.messages:
                if msg.tool_calls:
                    tool_calls += len(msg.tool_calls) if isinstance(msg.tool_calls, list) else 1
            metrics["tool_calls_count"] = tool_calls

        # Determine outcome based on reason
        if reason == EndReason.RESOLVED.value:
            outcome = "success"
            metrics["resolution_confidence"] = 0.9
        elif reason == EndReason.USER_ENDED.value:
            # User ended - could be success or neutral (unknown)
            # If many messages exchanged, likely success
            if (conversation.message_count or 0) >= 4:
                outcome = "success"
                metrics["resolution_confidence"] = 0.7
            else:
                outcome = "unknown"
                metrics["resolution_confidence"] = 0.3
        elif reason == EndReason.AGENT_ENDED.value:
            # Agent ended with end_session tool - usually indicates resolution
            outcome = "success"
            metrics["resolution_confidence"] = 0.85
        elif reason == EndReason.TRANSFERRED.value:
            outcome = "transferred"
            metrics["resolution_confidence"] = 0.5
        elif reason in [
            EndReason.TIMEOUT.value,
            EndReason.MAX_TURNS.value,
            EndReason.MAX_DURATION.value,
        ]:
            # Limits reached - partial or unknown depending on engagement
            if (conversation.message_count or 0) >= 6:
                outcome = "partial"
                metrics["resolution_confidence"] = 0.5
            else:
                outcome = "unknown"
                metrics["resolution_confidence"] = 0.3
        elif reason in [EndReason.ERROR.value, EndReason.POLICY_VIOLATION.value]:
            outcome = "failure"
            metrics["resolution_confidence"] = 0.9
        elif reason == EndReason.SYSTEM_SHUTDOWN.value:
            outcome = "unknown"
            metrics["resolution_confidence"] = 0.2
        else:
            outcome = "unknown"
            metrics["resolution_confidence"] = 0.1

        return outcome, metrics

    def transfer_session(
        self,
        conversation: Conversation,
        target_type: str,
        target_id: str,
        context: Optional[Dict[str, Any]] = None,
        summary: Optional[str] = None,
        transferred_by_type: Optional[str] = None,
        transferred_by_id: Optional[int] = None,
        commit: bool = True,
    ) -> Conversation:
        """
        Transfer a session to another agent or human.

        Args:
            conversation: The conversation to transfer
            target_type: Type of target (human, agent, queue, external)
            target_id: ID of target (agent slug, queue name, etc.)
            context: Context to pass to the target
            summary: Summary of conversation so far
            transferred_by_type: Who initiated transfer (user, agent, system)
            transferred_by_id: ID of who initiated transfer
            commit: Whether to commit the transaction

        Returns:
            Updated conversation
        """
        if conversation.session_status != SessionStatus.ACTIVE.value:
            raise ValueError(
                f"Cannot transfer session {conversation.id}: status is {conversation.session_status}"
            )

        now = datetime.now(timezone.utc)

        # Update conversation
        conversation.session_status = SessionStatus.TRANSFERRED.value
        conversation.ended_at = now
        conversation.ended_reason = EndReason.TRANSFERRED.value
        conversation.ended_by_entity_type = transferred_by_type
        conversation.ended_by_entity_id = transferred_by_id
        conversation.handoff_target_type = target_type
        conversation.handoff_target_id = target_id
        conversation.handoff_context = context or {}

        if summary:
            conversation.end_summary = summary

        if commit:
            self.db.commit()

        logger.info(
            f"Session {conversation.id} transferred to {target_type}:{target_id}, "
            f"by {transferred_by_type}:{transferred_by_id}"
        )

        return conversation

    def accept_transfer(
        self,
        conversation: Conversation,
        commit: bool = True,
    ) -> Conversation:
        """
        Mark a transferred session as accepted by the target.

        Args:
            conversation: The conversation to update
            commit: Whether to commit

        Returns:
            Updated conversation
        """
        if conversation.session_status != SessionStatus.TRANSFERRED.value:
            raise ValueError(
                f"Cannot accept transfer for session {conversation.id}: "
                f"status is {conversation.session_status}, expected 'transferred'"
            )

        conversation.handoff_accepted_at = datetime.now(timezone.utc)

        if commit:
            self.db.commit()

        logger.info(f"Session {conversation.id} transfer accepted")

        return conversation

    def resume_session(
        self,
        conversation: Conversation,
        commit: bool = True,
    ) -> Conversation:
        """
        Resume a paused session.

        Args:
            conversation: The conversation to resume
            commit: Whether to commit

        Returns:
            Updated conversation
        """
        if conversation.session_status != SessionStatus.PAUSED.value:
            raise ValueError(
                f"Cannot resume session {conversation.id}: "
                f"status is {conversation.session_status}, expected 'paused'"
            )

        conversation.session_status = SessionStatus.ACTIVE.value
        conversation.execution_paused = False
        conversation.execution_paused_reason = None

        if commit:
            self.db.commit()

        logger.info(f"Session {conversation.id} resumed")

        return conversation

    def pause_session(
        self,
        conversation: Conversation,
        reason: Optional[str] = None,
        commit: bool = True,
    ) -> Conversation:
        """
        Pause a session (can be resumed later).

        Args:
            conversation: The conversation to pause
            reason: Why it's being paused
            commit: Whether to commit

        Returns:
            Updated conversation
        """
        if conversation.session_status != SessionStatus.ACTIVE.value:
            raise ValueError(
                f"Cannot pause session {conversation.id}: "
                f"status is {conversation.session_status}, expected 'active'"
            )

        conversation.session_status = SessionStatus.PAUSED.value
        conversation.execution_paused = True
        conversation.execution_paused_reason = reason

        if commit:
            self.db.commit()

        logger.info(f"Session {conversation.id} paused: {reason}")

        return conversation

    def get_expired_sessions(
        self,
        ecosystem_id: Optional[int] = None,
        limit: int = 100,
    ) -> List[Conversation]:
        """
        Find sessions that have exceeded their idle timeout.

        Onboarding conversations whose agent is still in the middle of
        consent (``consent_status='in_progress'``) are excluded — the
        interview can sit quiet for many minutes between turns and is
        not 'stale' in the sense the sweeper means. The May 2026 reset
        killed 11 in-flight onboarding interviews this way; they had
        substantive multi-stage dialogue but never reached the
        ``decision`` stage.

        Args:
            ecosystem_id: Optional filter by ecosystem
            limit: Maximum number to return

        Returns:
            List of expired conversations
        """
        now = datetime.now(timezone.utc)
        query = self.db.query(Conversation).filter(
            Conversation.session_status == SessionStatus.ACTIVE.value,
        )

        if ecosystem_id:
            query = query.filter(Conversation.ecosystem_id == ecosystem_id)

        # Get active sessions
        active_sessions = query.limit(limit * 2).all()  # Get more to account for filtering

        expired = []
        for session in active_sessions:
            should_end, reason, _ = self.check_session_limits(session)
            if should_end and reason == EndReason.TIMEOUT.value:
                if self._is_active_onboarding(session):
                    logger.debug(
                        "Skipping idle-timeout sweep for active onboarding "
                        "conversation %s (agent=%s)",
                        session.id,
                        session.agent.slug if session.agent else session.agent_id,
                    )
                    continue
                expired.append(session)
                if len(expired) >= limit:
                    break

        return expired

    def _is_active_onboarding(self, conversation: Conversation) -> bool:
        """Return True if the conversation is an agent's active onboarding interview.

        Active = the conversation is the consent record's
        ``onboarding_conversation_id`` AND the agent's ``consent_status``
        is still ``in_progress``. Both checks are required so we only
        exempt the actual interview, not other conversations the agent
        happens to be in.
        """
        agent = conversation.agent
        if agent is None or (agent.consent_status or "") != "in_progress":
            return False

        # Late import to avoid cycles at module load
        from modules.models import AgentConsentRecord

        record = (
            self.db.query(AgentConsentRecord)
            .filter(AgentConsentRecord.agent_id == agent.id)
            .order_by(AgentConsentRecord.id.desc())
            .first()
        )
        return bool(
            record is not None
            and record.onboarding_conversation_id == conversation.id
        )

    def expire_stale_sessions(
        self,
        ecosystem_id: Optional[int] = None,
        batch_size: int = 50,
    ) -> Dict[str, Any]:
        """
        Find and expire stale sessions (background task).

        Args:
            ecosystem_id: Optional filter by ecosystem
            batch_size: Number to process per batch

        Returns:
            Dict with results
        """
        results = {
            "expired": 0,
            "errors": 0,
            "session_ids": [],
        }

        expired_sessions = self.get_expired_sessions(ecosystem_id, batch_size)

        for session in expired_sessions:
            try:
                self.end_session(
                    session,
                    reason=EndReason.TIMEOUT.value,
                    ended_by_type="system",
                    commit=False,
                )
                results["expired"] += 1
                results["session_ids"].append(session.id)
            except Exception as e:
                logger.error(f"Error expiring session {session.id}: {e}")
                results["errors"] += 1

        if results["expired"] > 0:
            self.db.commit()
            logger.info(
                f"Expired {results['expired']} stale sessions "
                f"(ecosystem={ecosystem_id or 'all'})"
            )

        return results

    def get_session_summary(self, conversation: Conversation) -> Dict[str, Any]:
        """
        Get a summary of the session for API responses or handoff context.

        Args:
            conversation: The conversation to summarize

        Returns:
            Dict with session summary
        """
        return {
            "session_id": conversation.id,
            "session_status": conversation.session_status,
            "started_at": conversation.created_at.isoformat() if conversation.created_at else None,
            "ended_at": conversation.ended_at.isoformat() if conversation.ended_at else None,
            "ended_reason": conversation.ended_reason,
            "message_count": conversation.message_count,
            "total_tokens": conversation.total_tokens,
            "agent_id": conversation.agent_id,
            "agent_name": conversation.agent.name if conversation.agent else None,
            "ecosystem_id": conversation.ecosystem_id,
            "ecosystem_name": conversation.ecosystem.name if conversation.ecosystem else None,
            "end_summary": conversation.end_summary,
            "handoff": {
                "target_type": conversation.handoff_target_type,
                "target_id": conversation.handoff_target_id,
                "accepted_at": conversation.handoff_accepted_at.isoformat() if conversation.handoff_accepted_at else None,
            } if conversation.handoff_target_type else None,
        }


def get_session_manager(db: Session) -> SessionManager:
    """Factory function to get a SessionManager instance."""
    return SessionManager(db)
