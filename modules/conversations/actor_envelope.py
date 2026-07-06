"""
Actor Envelope System for Multi-Actor Conversations

This module provides a unified model for distinguishing between different types
of actors (humans, agents, system) in conversations, ensuring the LLM always
knows who is speaking.

ARCHITECTURE:
=============

LLM Protocol Roles vs Actor Attribution
---------------------------------------
These are two SEPARATE concerns that should not be conflated:

1. **LLM Protocol Roles** (`system` / `user` / `assistant`):
   - These define the MESSAGE DIRECTION in the LLM prompt
   - `user` = input to the model (request/prompt)
   - `assistant` = output from the model (response)
   - `system` = configuration/instructions
   - These roles are INDEPENDENT of who the actual actor is

2. **Actor Attribution** (`sender_type`, `sender_id`, `ActorEnvelope`):
   - These define WHO ACTUALLY SENT the message in your platform
   - `sender_type` = "user" | "agent" | "system"
   - `sender_id` = ID of the actor (user ID or agent ID)
   - Used for: permissions, quotas, UI display, audit trails

Why This Matters for Agent-to-Agent
-----------------------------------
When Agent A sends a message to Agent B:
- The DB Message has: `sender_type="agent"`, `sender_id=A.id`, `role="user"`
- Agent B's LLM receives it as a "user" role message (input to respond to)
- But Agent B should KNOW it's from Agent A, not a human

Solution: Actor Envelope
------------------------
We inject actor metadata into the message content/metadata so the recipient
LLM always knows who is speaking, regardless of the LLM protocol role.

Example prompt to Agent B:
```
[From: Agent "Orchestrator" (ID: 5)]
Please analyze the current workflow and report status.
```

This way:
- LLM role = "user" (it's input to respond to)
- Actor = Agent Orchestrator (so B knows it's not a human)

Usage:
------
    from modules.conversations.actor_envelope import (
        ActorType, ConversationType, build_actor_envelope,
        annotate_message_with_actor, is_agent_actor
    )

    # Build envelope for display
    envelope = build_actor_envelope(
        sender_type="agent",
        sender_id=5,
        sender_name="Orchestrator"
    )
    # envelope.prefix = "[From: Agent 'Orchestrator' (ID: 5)]"

    # Annotate a message for LLM consumption
    annotated = annotate_message_with_actor(
        content="Please analyze workflow",
        sender_type="agent",
        sender_id=5,
        sender_name="Orchestrator"
    )
    # annotated = "[From: Agent 'Orchestrator' (ID: 5)]\nPlease analyze workflow"
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Dict, Any, Literal

logger = logging.getLogger(__name__)


# =============================================================================
# TYPE CONSTANTS
# =============================================================================

class ActorType(str, Enum):
    """
    Types of actors that can send messages.
    
    Used in Message.sender_type and for routing/permissions.
    """
    USER = "user"           # Human user
    AGENT = "agent"         # AI agent
    SYSTEM = "system"       # Platform system (scheduler, internal workflows)
    
    def is_human(self) -> bool:
        """Check if this actor type represents a human."""
        return self == ActorType.USER
    
    def is_automated(self) -> bool:
        """Check if this actor type represents automated/AI."""
        return self in (ActorType.AGENT, ActorType.SYSTEM)


class ConversationType(str, Enum):
    """
    Types of conversations.
    
    Used in Conversation.conversation_type for routing and quota policies.
    """
    USER_AGENT = "user-agent"          # Human <-> Agent (standard chat)
    AGENT_AGENT = "agent-agent"        # Agent <-> Agent (autonomous)
    JOURNAL = "journal"                # Agent self-reflection/journaling
    SUPERVISED_GROUP = "supervised-group"  # Multi-agent with supervisor
    NETWORK_GROUP = "network-group"    # Multi-agent peer network
    MIXED_GROUP = "mixed-group"        # Mixed human and agent group
    
    def is_autonomous(self) -> bool:
        """Check if this conversation type is fully autonomous (no humans)."""
        return self in (
            ConversationType.AGENT_AGENT,
            ConversationType.JOURNAL,
            ConversationType.SUPERVISED_GROUP,
            ConversationType.NETWORK_GROUP,
        )
    
    def involves_humans(self) -> bool:
        """Check if this conversation type includes human participants."""
        return self in (
            ConversationType.USER_AGENT,
            ConversationType.MIXED_GROUP,
        )


# Type aliases for static typing
SenderType = Literal["user", "agent", "system"]
ConvType = Literal[
    "user-agent", "agent-agent", "journal",
    "supervised-group", "network-group", "mixed-group"
]


# =============================================================================
# ACTOR ENVELOPE
# =============================================================================

@dataclass
class ActorEnvelope:
    """
    Metadata envelope describing who sent a message.
    
    Used to annotate messages so LLMs know the true actor identity,
    independent of the LLM protocol role (user/assistant).
    """
    sender_type: SenderType
    sender_id: Optional[int]
    sender_name: Optional[str]
    
    # Computed fields
    prefix: str = ""           # Human-readable prefix for LLM
    is_human: bool = False     # Quick check
    is_agent: bool = False     # Quick check
    is_system: bool = False    # Quick check
    
    def __post_init__(self):
        self.is_human = self.sender_type == "user"
        self.is_agent = self.sender_type == "agent"
        self.is_system = self.sender_type == "system"
        
        # Build human-readable prefix
        if self.is_human:
            name_part = f" '{self.sender_name}'" if self.sender_name else ""
            id_part = f" (ID: {self.sender_id})" if self.sender_id else ""
            self.prefix = f"[From: User{name_part}{id_part}]"
        elif self.is_agent:
            name_part = f" '{self.sender_name}'" if self.sender_name else ""
            id_part = f" (ID: {self.sender_id})" if self.sender_id else ""
            self.prefix = f"[From: Agent{name_part}{id_part}]"
        elif self.is_system:
            name_part = f" ({self.sender_name})" if self.sender_name else ""
            self.prefix = f"[System{name_part}]"
        else:
            self.prefix = "[Unknown Actor]"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "sender_type": self.sender_type,
            "sender_id": self.sender_id,
            "sender_name": self.sender_name,
            "is_human": self.is_human,
            "is_agent": self.is_agent,
            "is_system": self.is_system,
        }


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def build_actor_envelope(
    sender_type: SenderType,
    sender_id: Optional[int] = None,
    sender_name: Optional[str] = None
) -> ActorEnvelope:
    """
    Build an ActorEnvelope from message metadata.
    
    Args:
        sender_type: Type of sender ("user", "agent", "system")
        sender_id: ID of the sender (user ID or agent ID)
        sender_name: Display name of the sender
    
    Returns:
        ActorEnvelope with computed fields
    
    Example:
        >>> envelope = build_actor_envelope("agent", 5, "Orchestrator")
        >>> envelope.prefix
        "[From: Agent 'Orchestrator' (ID: 5)]"
    """
    return ActorEnvelope(
        sender_type=sender_type,
        sender_id=sender_id,
        sender_name=sender_name
    )


def annotate_message_with_actor(
    content: str,
    sender_type: SenderType,
    sender_id: Optional[int] = None,
    sender_name: Optional[str] = None,
    include_for_humans: bool = False
) -> str:
    """
    Annotate a message with actor context for LLM consumption.
    
    This prepends an actor envelope to the message content so the LLM
    knows who is speaking, especially important for agent-to-agent.
    
    Args:
        content: Original message content
        sender_type: Type of sender
        sender_id: ID of the sender
        sender_name: Display name of the sender
        include_for_humans: If True, also annotate human messages (default: only annotate non-human)
    
    Returns:
        Annotated message with actor prefix
    
    Example:
        >>> annotated = annotate_message_with_actor(
        ...     "Analyze workflow",
        ...     sender_type="agent",
        ...     sender_id=5,
        ...     sender_name="Orchestrator"
        ... )
        >>> print(annotated)
        [From: Agent 'Orchestrator' (ID: 5)]
        Analyze workflow
    """
    # For human users, we typically don't need to annotate (it's the default)
    # unless explicitly requested
    if sender_type == "user" and not include_for_humans:
        return content
    
    envelope = build_actor_envelope(sender_type, sender_id, sender_name)
    
    # Don't double-annotate
    if content.strip().startswith("[From:") or content.strip().startswith("[System"):
        return content
    
    return f"{envelope.prefix}\n{content}"


def is_agent_actor(sender_type: Optional[str]) -> bool:
    """Check if sender_type represents an agent."""
    return sender_type == "agent"


def is_human_actor(sender_type: Optional[str]) -> bool:
    """Check if sender_type represents a human user."""
    return sender_type == "user"


def is_system_actor(sender_type: Optional[str]) -> bool:
    """Check if sender_type represents the system."""
    return sender_type == "system"


def is_autonomous_conversation(conversation_type: Optional[str]) -> bool:
    """
    Check if a conversation type is fully autonomous (no human actors).

    These conversations should be treated differently for:
    - Quota/rate limiting (different pools)
    - Logging/auditing (automated actions)
    - UI display (show as agent-to-agent)
    """
    autonomous_types = {
        "agent-agent",
        "journal",
        "supervised-group",
        "network-group",
    }
    return conversation_type in autonomous_types


# Internal conversation types where error messages should NOT be persisted
# to the conversation (they pollute logs and confuse exports/UI)
INTERNAL_CONVERSATION_TYPES = {
    "agent-task",      # Scheduled/system-initiated tasks
    "journal",         # Agent self-reflection journals
    "agent-agent",     # Private agent-to-agent conversations
}


def is_internal_conversation(conversation_type: Optional[str]) -> bool:
    """
    Check if a conversation type is internal/system-facing.

    Internal conversations:
    - Should NOT persist verbose error messages (just log them)
    - Are not shown in user-facing conversation lists by default
    - May have different retention policies

    Args:
        conversation_type: The conversation type string

    Returns:
        True if this is an internal conversation type
    """
    return conversation_type in INTERNAL_CONVERSATION_TYPES


def should_persist_error_messages(conversation_type: Optional[str]) -> bool:
    """
    Determine if error messages should be persisted to a conversation.

    For user-facing conversations, errors should be shown so users know what happened.
    For internal/system conversations, errors just pollute the logs and should only
    be logged to the logging system, not persisted as conversation messages.

    Args:
        conversation_type: The conversation type string

    Returns:
        True if error messages should be saved to the conversation
    """
    # User-facing conversations should show errors
    if conversation_type in ("user-agent", "mixed-group"):
        return True

    # Supervised/network groups - persist errors for visibility
    if conversation_type in ("supervised-group", "network-group"):
        return True

    # Internal types - don't persist error spam
    if is_internal_conversation(conversation_type):
        return False

    # Default: persist for safety
    return True


def get_actor_context_for_llm(
    message: "Message",  # type: ignore  # Forward ref
    db: "Session" = None  # type: ignore  # Forward ref
) -> Optional[ActorEnvelope]:
    """
    Extract actor context from a database Message for LLM consumption.
    
    Args:
        message: Database Message object
        db: Optional database session to look up actor names
    
    Returns:
        ActorEnvelope if actor context is available, None otherwise
    """
    sender_type = getattr(message, 'sender_type', None)
    sender_id = getattr(message, 'sender_id', None)
    
    if not sender_type:
        return None
    
    # Try to get sender name
    sender_name = None
    if db and sender_id:
        try:
            if sender_type == "agent":
                from modules.models import Agent
                agent = db.query(Agent).filter(Agent.id == sender_id).first()
                if agent:
                    sender_name = agent.name
            elif sender_type == "user":
                from modules.models import User
                user = db.query(User).filter(User.id == sender_id).first()
                if user:
                    sender_name = user.username or user.email
        except Exception as e:
            logger.debug(f"Could not resolve actor name for {sender_type}/{sender_id}: {e}")
    
    return build_actor_envelope(sender_type, sender_id, sender_name)


# =============================================================================
# CONVERSATION CONTEXT
# =============================================================================

@dataclass
class ConversationContext:
    """
    Context about a conversation for quota/permission decisions.
    
    Encapsulates all the metadata needed to make decisions about:
    - Rate limiting (different pools for autonomous vs interactive)
    - Permissions (what actions are allowed)
    - Quotas (action point costs)
    """
    conversation_type: ConvType
    is_autonomous: bool
    involves_humans: bool
    initiator_type: SenderType
    initiator_id: Optional[int]
    
    # Derived from conversation metadata
    is_scheduled: bool = False          # Initiated by scheduler
    is_internal_workflow: bool = False  # Initiated by internal workflow API
    is_user_initiated: bool = False     # Initiated by human action
    
    @classmethod
    def from_conversation(
        cls,
        conversation: "Conversation",  # type: ignore
        triggering_sender_type: Optional[SenderType] = None
    ) -> "ConversationContext":
        """
        Build context from a Conversation object.
        
        Args:
            conversation: Database Conversation object
            triggering_sender_type: Who triggered this specific turn
        """
        conv_type = conversation.conversation_type or "user-agent"
        metadata = conversation.conversation_metadata or {}
        
        return cls(
            conversation_type=conv_type,
            is_autonomous=is_autonomous_conversation(conv_type),
            involves_humans=conv_type in ("user-agent", "mixed-group"),
            initiator_type=triggering_sender_type or "user",
            initiator_id=None,  # Could be extracted from metadata
            is_scheduled=metadata.get("scheduled", False) or metadata.get("scheduled_task", False),
            is_internal_workflow=metadata.get("created_by_internal_workflow", False) or metadata.get("internal_workflow_initiation", False),
            is_user_initiated=triggering_sender_type == "user",
        )












