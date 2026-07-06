"""
Canonical conversation type definitions.

All conversation types should be referenced through this module to ensure consistency.
Types use kebab-case (hyphens) consistently.

Usage:
    from modules.conversations.conversation_types import ConversationType

    # Use enum values
    conversation_type = ConversationType.USER_AGENT

    # Check membership
    if conversation_type in ConversationType.single_agent_types():
        ...

    # Get value for DB storage
    conv.conversation_type = ConversationType.AGENT_TASK.value
"""

from enum import Enum
from typing import Set


class ConversationType(str, Enum):
    """
    All valid conversation types in the system.

    Naming convention: kebab-case (hyphens, not underscores)
    Enum names: SCREAMING_SNAKE_CASE

    Note: Shareability is NOT a conversation type - it's tracked via:
    - access_level (private, public, etc.)
    - share_link_token
    - public_directory_listed
    """

    # =========================================================================
    # SINGLE-AGENT TYPES (use unified single-agent graph)
    # =========================================================================

    # Standard user-to-agent chat via UI/API
    USER_AGENT = "user-agent"

    # System-initiated autonomous agent work (scheduled tasks, background jobs, generated content)
    AGENT_TASK = "agent-task"

    # Phone/SMS modality conversations (Twilio integration)
    SMS = "sms"

    # Agent's persistent reflection journal (thoughts, planning, autonomy)
    JOURNAL = "journal"

    # Workflow execution context (agent acting within a workflow)
    WORKFLOW = "workflow"

    # Deferred response for quota-blocked agents (async continuation)
    DEFERRED = "deferred"

    # Social room conversations (persistent multi-participant rooms)
    SOCIAL_ROOM = "social-room"

    # A2A Protocol task execution (federated agent-to-agent tasks)
    A2A_TASK = "a2a-task"

    # System-initiated monitoring/integrity conversations (health checks, alerts)
    SYSTEM_MONITORING = "system-monitoring"

    # System-initiated recovery conversations for failed scheduled tasks.
    # Created by tasks/scheduled_tasks.py + tasks/task_recovery.py when a
    # scheduled task crosses the failure threshold; the ecosystem's primary
    # agent is asked to investigate, remediate, or acknowledge. Uses the
    # single-agent graph — one recovery alert, one agent response.
    TASK_RECOVERY = "task_recovery"

    # =========================================================================
    # MULTI-AGENT TYPES (use multi-agent graph with orchestration)
    # =========================================================================

    # Multiple agents with human supervisor (centralized orchestration)
    SUPERVISED_GROUP = "supervised-group"

    # Multiple agents collaborating peer-to-peer (decentralized orchestration)
    NETWORK_GROUP = "network-group"

    # Humans and agents together (hybrid orchestration)
    MIXED_GROUP = "mixed-group"

    # =========================================================================
    # AGENT-TO-AGENT TYPE (direct agent communication)
    # =========================================================================

    # Direct agent-to-agent conversation
    AGENT_AGENT = "agent-agent"

    # =========================================================================
    # CLASS METHODS FOR TYPE GROUPING
    # =========================================================================

    @classmethod
    def single_agent_types(cls) -> Set["ConversationType"]:
        """Types that use the unified single-agent graph."""
        return {
            cls.USER_AGENT,
            cls.AGENT_TASK,
            cls.SMS,
            cls.JOURNAL,
            cls.WORKFLOW,
            cls.DEFERRED,
            cls.SOCIAL_ROOM,
            cls.A2A_TASK,
            cls.SYSTEM_MONITORING,
            cls.TASK_RECOVERY,
        }

    @classmethod
    def multi_agent_types(cls) -> Set["ConversationType"]:
        """Types that use the multi-agent graph with orchestration."""
        return {
            cls.SUPERVISED_GROUP,
            cls.NETWORK_GROUP,
            cls.MIXED_GROUP,
        }

    @classmethod
    def agent_to_agent_types(cls) -> Set["ConversationType"]:
        """Types for direct agent-to-agent communication."""
        return {cls.AGENT_AGENT}

    @classmethod
    def all_types(cls) -> Set["ConversationType"]:
        """All valid conversation types."""
        return cls.single_agent_types() | cls.multi_agent_types() | cls.agent_to_agent_types()

    @classmethod
    def values(cls) -> Set[str]:
        """All valid conversation type string values."""
        return {t.value for t in cls.all_types()}

    @classmethod
    def is_valid(cls, value: str) -> bool:
        """Check if a string is a valid conversation type."""
        return value in cls.values()

    @classmethod
    def validate(cls, value: str) -> str:
        """
        Validate a conversation type string.

        Args:
            value: The conversation type to validate

        Returns:
            The validated value (unchanged)

        Raises:
            ValueError: If the value is not a valid conversation type
        """
        if not cls.is_valid(value):
            raise ValueError(
                f"Invalid conversation type: '{value}'. "
                f"Valid types: {sorted(cls.values())}"
            )
        return value


# Convenience aliases for string values (for use in code, YAML configs, tests, etc.)
USER_AGENT = ConversationType.USER_AGENT.value
AGENT_TASK = ConversationType.AGENT_TASK.value
SMS = ConversationType.SMS.value
JOURNAL = ConversationType.JOURNAL.value
WORKFLOW = ConversationType.WORKFLOW.value
DEFERRED = ConversationType.DEFERRED.value
SOCIAL_ROOM = ConversationType.SOCIAL_ROOM.value
A2A_TASK = ConversationType.A2A_TASK.value
SYSTEM_MONITORING = ConversationType.SYSTEM_MONITORING.value
TASK_RECOVERY = ConversationType.TASK_RECOVERY.value
SUPERVISED_GROUP = ConversationType.SUPERVISED_GROUP.value
NETWORK_GROUP = ConversationType.NETWORK_GROUP.value
MIXED_GROUP = ConversationType.MIXED_GROUP.value
AGENT_AGENT = ConversationType.AGENT_AGENT.value


# Sets for easy membership checking (pre-computed for performance)
SINGLE_AGENT_TYPE_VALUES = {t.value for t in ConversationType.single_agent_types()}
MULTI_AGENT_TYPE_VALUES = {t.value for t in ConversationType.multi_agent_types()}
AGENT_TO_AGENT_TYPE_VALUES = {t.value for t in ConversationType.agent_to_agent_types()}
ALL_TYPE_VALUES = ConversationType.values()
