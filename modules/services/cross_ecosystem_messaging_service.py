"""
Cross-Ecosystem Agent Messaging Service

Enables direct agent-to-agent communication across ecosystem boundaries.
This extends the within-ecosystem messaging to allow agents from different
ecosystems to collaborate directly.

Security model:
- Both ecosystems must have cross_ecosystem_messaging enabled in settings
- System agents from admin ecosystem can message any agent
- Regular agents can message agents in ecosystems with explicit allowlist
"""

import logging
import uuid
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Ecosystem, Message
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.utils.slug_generator import generate_conversation_slug
from modules.conversations.conversation_types import ConversationType

logger = logging.getLogger(__name__)


class CrossEcosystemMessagingService:
    """
    Service for managing agent-to-agent communication across ecosystems.

    Provides:
    - Authorization checks for cross-ecosystem messaging
    - Conversation creation spanning ecosystems
    - Message routing between agents in different ecosystems
    """

    def __init__(self, db: Session):
        """
        Initialize the service.

        Args:
            db: Database session
        """
        self.db = db

    def can_message_cross_ecosystem(
        self,
        source_agent: Agent,
        target_agent: Agent,
    ) -> tuple[bool, Optional[str]]:
        """
        Check if cross-ecosystem messaging is allowed between two agents.

        Args:
            source_agent: The agent sending the message
            target_agent: The agent receiving the message

        Returns:
            Tuple of (is_allowed, denial_reason)
        """
        source_ecosystem = source_agent.ecosystem
        target_ecosystem = target_agent.ecosystem

        if not source_ecosystem or not target_ecosystem:
            return False, "One or both agents have no ecosystem association"

        # Same ecosystem - always allowed (handled by regular messaging)
        if source_ecosystem.id == target_ecosystem.id:
            return True, None

        # System agents from admin ecosystem can message anyone
        if source_ecosystem.id == ADMIN_ECOSYSTEM_ID:
            if source_agent.is_platform_agent:
                return True, None

        # Check source ecosystem allows outbound cross-ecosystem messaging
        source_settings = source_ecosystem.settings or {}
        source_messaging_config = source_settings.get("cross_ecosystem_messaging", {})

        if not source_messaging_config.get("enabled", False):
            return False, f"Ecosystem '{source_ecosystem.name}' does not allow cross-ecosystem messaging"

        outbound_mode = source_messaging_config.get("outbound", "none")
        if outbound_mode == "none":
            return False, f"Ecosystem '{source_ecosystem.name}' does not allow outbound cross-ecosystem messages"

        if outbound_mode == "allowlist":
            allowed_ecosystems = source_messaging_config.get("outbound_allowlist", [])
            if target_ecosystem.id not in allowed_ecosystems and target_ecosystem.slug not in allowed_ecosystems:
                return False, f"Ecosystem '{target_ecosystem.name}' is not in the outbound allowlist"

        # Check target ecosystem accepts inbound cross-ecosystem messaging
        target_settings = target_ecosystem.settings or {}
        target_messaging_config = target_settings.get("cross_ecosystem_messaging", {})

        if not target_messaging_config.get("enabled", False):
            return False, f"Ecosystem '{target_ecosystem.name}' does not accept cross-ecosystem messages"

        inbound_mode = target_messaging_config.get("inbound", "none")
        if inbound_mode == "none":
            return False, f"Ecosystem '{target_ecosystem.name}' does not accept inbound cross-ecosystem messages"

        if inbound_mode == "allowlist":
            allowed_ecosystems = target_messaging_config.get("inbound_allowlist", [])
            if source_ecosystem.id not in allowed_ecosystems and source_ecosystem.slug not in allowed_ecosystems:
                return False, f"Ecosystem '{source_ecosystem.name}' is not in the inbound allowlist"

        # Check target agent accepts cross-ecosystem messages
        target_settings = target_agent.settings or {}
        if target_settings.get("reject_cross_ecosystem_messages", False):
            return False, f"Agent '{target_agent.name}' has disabled cross-ecosystem messaging"

        return True, None

    def get_or_create_cross_ecosystem_conversation(
        self,
        source_agent: Agent,
        target_agent: Agent,
    ) -> Conversation:
        """
        Find or create a conversation for cross-ecosystem agent communication.

        Cross-ecosystem conversations:
        - Are stored in the target agent's ecosystem
        - Have special metadata marking them as cross-ecosystem
        - Track the source ecosystem for audit purposes

        Args:
            source_agent: The agent initiating/continuing the conversation
            target_agent: The target agent

        Returns:
            Conversation instance
        """
        # Look for existing cross-ecosystem conversation between these agents
        existing = self.db.query(Conversation).filter(
            Conversation.conversation_type == ConversationType.AGENT_AGENT.value,
            Conversation.agent_id == target_agent.id,
            Conversation.status == "active",
        ).all()

        for conv in existing:
            metadata = conv.conversation_metadata or {}
            if metadata.get("is_cross_ecosystem") and metadata.get("initiator_agent_id") == source_agent.id:
                return conv

        # Create new cross-ecosystem conversation
        # Cross-ecosystem agent-to-agent conversations are private (internal communication)
        conversation = Conversation(
            slug=generate_conversation_slug(),
            langgraph_thread_id=str(uuid.uuid4()),
            ecosystem_id=target_agent.ecosystem_id,  # Stored in target's ecosystem
            agent_id=target_agent.id,
            title=f"Cross-Ecosystem: {source_agent.name} ({source_agent.ecosystem.name}) ↔ {target_agent.name}",
            conversation_type=ConversationType.AGENT_AGENT.value,
            status="active",
            access_level="private",  # Agent-to-agent internal communication
            conversation_metadata={
                "is_cross_ecosystem": True,
                "initiator_agent_id": source_agent.id,
                "initiator_agent_name": source_agent.name,
                "initiator_ecosystem_id": source_agent.ecosystem_id,
                "initiator_ecosystem_name": source_agent.ecosystem.name,
                "target_agent_id": target_agent.id,
                "target_agent_name": target_agent.name,
                "target_ecosystem_id": target_agent.ecosystem_id,
                "target_ecosystem_name": target_agent.ecosystem.name,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.db.add(conversation)
        self.db.flush()

        logger.info(
            f"Created cross-ecosystem conversation {conversation.id}: "
            f"{source_agent.name} ({source_agent.ecosystem.name}) -> "
            f"{target_agent.name} ({target_agent.ecosystem.name})"
        )

        return conversation

    def send_cross_ecosystem_message(
        self,
        source_agent_id: int,
        target_agent_id: int,
        message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Send a message from an agent in one ecosystem to an agent in another.

        Args:
            source_agent_id: The sending agent's ID
            target_agent_id: The target agent's ID
            message: The message content
            context: Optional context metadata

        Returns:
            Dict with status and conversation info
        """
        # Load source + target with structured availability response.
        # Distinguishes not_found / disabled / consent_pending / etc.
        # so callers can branch on the actual reason instead of
        # treating every miss as permanent.
        from modules.services.agent_resolution_service import (
            resolve_agent_for_action,
        )

        source_resolution = resolve_agent_for_action(
            self.db, agent_id=source_agent_id
        )
        if not source_resolution.is_available:
            # Re-tag the error so the caller can tell source vs target
            # at a glance — same structured payload otherwise.
            response = dict(source_resolution.error_response)
            response["role"] = "source"
            return response
        source_agent = source_resolution.agent

        target_resolution = resolve_agent_for_action(
            self.db, agent_id=target_agent_id
        )
        if not target_resolution.is_available:
            response = dict(target_resolution.error_response)
            response["role"] = "target"
            return response
        target_agent = target_resolution.agent

        # Check if cross-ecosystem messaging is allowed
        is_allowed, denial_reason = self.can_message_cross_ecosystem(source_agent, target_agent)
        if not is_allowed:
            return {"status": "error", "error": denial_reason}

        # Get or create the cross-ecosystem conversation
        conversation = self.get_or_create_cross_ecosystem_conversation(source_agent, target_agent)

        # Create the message
        msg = Message(
            conversation_id=conversation.id,
            role="user",  # From target agent's perspective, this is incoming
            content=message,
            sender="agent",
            message_metadata={
                "sender_type": "agent",
                "sender_agent_id": source_agent.id,
                "sender_agent_name": source_agent.name,
                "sender_ecosystem_id": source_agent.ecosystem_id,
                "sender_ecosystem_name": source_agent.ecosystem.name,
                "is_cross_ecosystem": True,
                "context": context,
            }
        )
        self.db.add(msg)
        self.db.commit()

        # Queue task for target agent to process
        response_pending = False
        try:
            from modules.tasks.agent_messaging_tasks import process_incoming_agent_message
            process_incoming_agent_message.delay(
                conversation_id=conversation.id,
                message_id=msg.id,
                target_agent_id=target_agent.id,
                source_agent_id=source_agent.id,
                ecosystem_id=target_agent.ecosystem_id,  # Process in target's ecosystem
            )
            response_pending = True
        except Exception as task_error:
            logger.warning(f"Failed to queue cross-ecosystem response task: {task_error}")

        logger.info(
            f"Cross-ecosystem message sent: {source_agent.name} -> {target_agent.name} "
            f"(conv={conversation.id}, msg={msg.id})"
        )

        # Same reply-check guidance as the same-ecosystem
        # send_message_to_agent tool. Without this, callers
        # consistently misread `response_pending: true` as "the target
        # may already be unreachable" instead of "queued for async
        # processing." See the same-ecosystem path in
        # modules/mcp_servers/collaboration/server.py for the full
        # context (F11 in the 2026-06-03 friction audit).
        poll_hint = (
            "Target agent processes the message asynchronously. "
            "Typical reply latency is 30-120 s for short responses, "
            "longer when the target invokes its own tools. Poll for "
            f"the reply with get_conversation_messages("
            f"target_conversation_id={conversation.id}). Do NOT "
            "conclude the target is unreachable from a single "
            "response_pending=true return — that flag only means "
            "the platform accepted the message into the queue, not "
            "that the target has had time to reply."
        )

        return {
            "status": "success",
            "conversation_id": conversation.id,
            "message_id": msg.id,
            "source_agent": {
                "id": source_agent.id,
                "name": source_agent.name,
                "ecosystem": source_agent.ecosystem.name,
            },
            "target_agent": {
                "id": target_agent.id,
                "name": target_agent.name,
                "ecosystem": target_agent.ecosystem.name,
            },
            "response_pending": response_pending,
            "delivery_mode": "asynchronous",
            "reply_check_hint": poll_hint,
            "message": f"Cross-ecosystem message queued for {target_agent.name} in {target_agent.ecosystem.name}; reply will arrive asynchronously",
        }

    def list_cross_ecosystem_conversations(
        self,
        agent_id: int,
        direction: str = "both",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """
        List cross-ecosystem conversations for an agent.

        Args:
            agent_id: The agent's ID
            direction: "inbound" (messages to this agent), "outbound" (messages from), or "both"
            limit: Maximum conversations to return

        Returns:
            List of conversation summaries
        """
        conversations = []

        if direction in ("both", "inbound"):
            # Conversations where this agent is the target
            inbound = self.db.query(Conversation).filter(
                Conversation.conversation_type == ConversationType.AGENT_AGENT.value,
                Conversation.agent_id == agent_id,
                Conversation.conversation_metadata.op("->")("is_cross_ecosystem").astext == "true",
            ).limit(limit // 2 if direction == "both" else limit).all()

            for conv in inbound:
                metadata = conv.conversation_metadata or {}
                conversations.append({
                    "conversation_id": conv.id,
                    "direction": "inbound",
                    "other_agent_id": metadata.get("initiator_agent_id"),
                    "other_agent_name": metadata.get("initiator_agent_name"),
                    "other_ecosystem_name": metadata.get("initiator_ecosystem_name"),
                    "message_count": conv.message_count,
                    "last_activity_at": conv.last_activity_at.isoformat() if conv.last_activity_at else None,
                    "status": conv.status,
                })

        if direction in ("both", "outbound"):
            # Conversations where this agent initiated
            all_agent_convs = self.db.query(Conversation).filter(
                Conversation.conversation_type == ConversationType.AGENT_AGENT.value,
                Conversation.conversation_metadata.op("->")("initiator_agent_id").astext == str(agent_id),
                Conversation.conversation_metadata.op("->")("is_cross_ecosystem").astext == "true",
            ).limit(limit // 2 if direction == "both" else limit).all()

            for conv in all_agent_convs:
                metadata = conv.conversation_metadata or {}
                conversations.append({
                    "conversation_id": conv.id,
                    "direction": "outbound",
                    "other_agent_id": metadata.get("target_agent_id"),
                    "other_agent_name": metadata.get("target_agent_name"),
                    "other_ecosystem_name": metadata.get("target_ecosystem_name"),
                    "message_count": conv.message_count,
                    "last_activity_at": conv.last_activity_at.isoformat() if conv.last_activity_at else None,
                    "status": conv.status,
                })

        return conversations


def get_cross_ecosystem_messaging_service(db: Session) -> CrossEcosystemMessagingService:
    """Factory function for CrossEcosystemMessagingService."""
    return CrossEcosystemMessagingService(db)
