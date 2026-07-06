"""
Memory Categories with TTL and Verification Configuration.

Defines memory categories with their default behaviors for:
- Time-to-live (TTL): How long before the memory expires automatically
- Verification requirements: Whether the memory needs re-verification before being trusted
- Importance: Default importance score for the category
- Escalation: Whether recurring occurrences should trigger escalation

This prevents memory feedback loops where agents trust old error memories
without verifying if the issue is still occurring.
"""

from dataclasses import dataclass
from datetime import timedelta
from typing import Optional, Dict
from enum import Enum


class MemoryCategory(str, Enum):
    """Standard memory categories."""
    # Transient operational categories (short TTL, requires verification)
    ERROR_TRANSIENT = "error_transient"
    ERROR_PERSISTENT = "error_persistent"
    BLOCKER_EXTERNAL = "blocker_external"
    OPERATIONAL_STATUS = "operational_status"
    TOOL_FAILURE = "tool_failure"

    # Standard categories (no TTL, no verification needed)
    GENERAL = "general"
    PREFERENCES = "preferences"
    FACTS = "facts"
    OBSERVATIONS = "observations"
    LEARNING = "learning"
    GOALS = "goals"
    CONTEXT = "context"

    # Research/project categories
    RESEARCH_PROJECTS = "research_projects"
    RESEARCH_NOTES = "research_notes"

    # Institutional (no TTL, shared across ecosystem)
    INSTITUTIONAL = "institutional"
    POLICY = "policy"
    TECH_STACK = "tech_stack"

    # Agent Rooms v2 — forum-room participation traces. Low importance
    # because they're operational continuity ("I posted X in room Y, I
    # don't need to post the same thing again"), not strategic context.
    # Authored by the room service-layer on successful post/score writes
    # so an agent remembers what it just did across sessions and across
    # consecutive room runs — without this, the echo guard's
    # similarity check is the ONLY thing standing between an agent and
    # SPASM-style verbatim re-issue.
    ROOM_PARTICIPATION = "room_participation"

    # Forum-room artifacts (propose / finalize). Higher importance than
    # plain participation because finalised artifacts are the room's
    # purpose: they're what the agents were assembled to produce.
    ROOM_ARTIFACT = "room_artifact"


@dataclass
class CategoryConfig:
    """Configuration for a memory category."""
    # Default TTL (None = no expiry)
    default_ttl: Optional[timedelta]
    # Whether memories in this category require verification before being trusted
    requires_verification: bool
    # Default importance score (0.0-1.0)
    default_importance: float
    # Whether recurring occurrences should trigger escalation
    enable_escalation: bool
    # Verification prompt template (if requires_verification is True)
    verification_prompt_template: Optional[str]
    # Description of the category
    description: str


# Category configurations
CATEGORY_CONFIGS: Dict[str, CategoryConfig] = {
    # Transient error categories - short TTL, requires verification
    MemoryCategory.ERROR_TRANSIENT.value: CategoryConfig(
        default_ttl=timedelta(hours=4),
        requires_verification=True,
        default_importance=0.4,
        enable_escalation=True,
        verification_prompt_template="Verify if this error is still occurring: {content}",
        description="Transient errors that should be re-verified after a few hours"
    ),

    MemoryCategory.ERROR_PERSISTENT.value: CategoryConfig(
        default_ttl=timedelta(days=7),
        requires_verification=True,
        default_importance=0.6,
        enable_escalation=True,
        verification_prompt_template="Check if this persistent error has been resolved: {content}",
        description="Persistent errors that may take longer to resolve"
    ),

    MemoryCategory.BLOCKER_EXTERNAL.value: CategoryConfig(
        default_ttl=timedelta(hours=24),
        requires_verification=True,
        default_importance=0.5,
        enable_escalation=True,
        verification_prompt_template="Verify if this external blocker is still active: {content}",
        description="External blockers (API down, service unavailable, etc.)"
    ),

    MemoryCategory.OPERATIONAL_STATUS.value: CategoryConfig(
        default_ttl=timedelta(hours=6),
        requires_verification=True,
        default_importance=0.4,
        enable_escalation=False,
        verification_prompt_template="Verify current operational status: {content}",
        description="Operational status that may change frequently"
    ),

    MemoryCategory.TOOL_FAILURE.value: CategoryConfig(
        default_ttl=timedelta(hours=2),
        requires_verification=True,
        default_importance=0.4,
        enable_escalation=True,
        verification_prompt_template="Test if tool is now working: search_available_tools(query='{tool_name}')",
        description="Tool failures that should be re-tested quickly"
    ),

    # Standard categories - no TTL, no verification
    MemoryCategory.GENERAL.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.5,
        enable_escalation=False,
        verification_prompt_template=None,
        description="General memories"
    ),

    MemoryCategory.PREFERENCES.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.7,
        enable_escalation=False,
        verification_prompt_template=None,
        description="User and agent preferences"
    ),

    MemoryCategory.FACTS.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.6,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Factual information"
    ),

    MemoryCategory.OBSERVATIONS.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.5,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Observations about users, projects, etc."
    ),

    MemoryCategory.LEARNING.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.6,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Things the agent has learned"
    ),

    MemoryCategory.GOALS.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.7,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Goals and objectives"
    ),

    MemoryCategory.CONTEXT.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.5,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Contextual information"
    ),

    # Research categories
    MemoryCategory.RESEARCH_PROJECTS.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.8,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Research project metadata"
    ),

    MemoryCategory.RESEARCH_NOTES.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.6,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Research notes and findings"
    ),

    # Institutional categories
    MemoryCategory.INSTITUTIONAL.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.8,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Institutional knowledge shared across ecosystem"
    ),

    MemoryCategory.POLICY.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.9,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Organizational policies"
    ),

    MemoryCategory.TECH_STACK.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.8,
        enable_escalation=False,
        verification_prompt_template=None,
        description="Technology stack decisions"
    ),

    # Agent Rooms v2 — forum-room participation. Low importance (0.3)
    # because each post/score is operational; keeps these out of the
    # fast-path importance cutoff (0.5) so they're written async and
    # don't slow the room call. No TTL — agent participation history
    # is part of long-term role continuity in the room.
    MemoryCategory.ROOM_PARTICIPATION.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.3,
        enable_escalation=False,
        verification_prompt_template=None,
        description="An agent's record of its own forum-room participation (posts, scores, thread opens / resolves)"
    ),

    # Agent Rooms v2 — proposed / finalised artifacts. Higher importance
    # (0.6) because finalised artifacts ARE the room's purpose; the
    # agent should remember them as anchors for later runs.
    MemoryCategory.ROOM_ARTIFACT.value: CategoryConfig(
        default_ttl=None,
        requires_verification=False,
        default_importance=0.6,
        enable_escalation=False,
        verification_prompt_template=None,
        description="An agent's record of forum-room artifact proposals and finalisations"
    ),
}

# Legacy category mapping (for backwards compatibility)
LEGACY_CATEGORY_MAPPING = {
    "error": MemoryCategory.ERROR_TRANSIENT.value,
    "operational": MemoryCategory.OPERATIONAL_STATUS.value,
    "blocker": MemoryCategory.BLOCKER_EXTERNAL.value,
}


def get_category_config(category: str) -> CategoryConfig:
    """
    Get configuration for a memory category.

    Falls back to GENERAL config for unknown categories.
    Handles legacy category names.
    """
    # Check for legacy mapping
    if category in LEGACY_CATEGORY_MAPPING:
        category = LEGACY_CATEGORY_MAPPING[category]

    return CATEGORY_CONFIGS.get(
        category,
        CATEGORY_CONFIGS[MemoryCategory.GENERAL.value]
    )


def detect_error_category(content: str) -> Optional[str]:
    """
    Detect if content indicates an error and return appropriate category.

    Used to auto-categorize memories when not explicitly specified.
    """
    content_lower = content.lower()

    # Tool failures (check first - most specific)
    tool_failure_patterns = [
        'tool not found', 'tool failed', 'tool unavailable', 'no tool',
        'not found in available tools', 'tool error', 'tool not available',
        'could not find tool', 'missing tool'
    ]
    if any(pattern in content_lower for pattern in tool_failure_patterns):
        return MemoryCategory.TOOL_FAILURE.value

    # External blockers
    blocker_patterns = [
        'api down', 'service unavailable', 'connection refused', 'timeout',
        'connection error', 'network error', 'unreachable', 'connection failed'
    ]
    if any(pattern in content_lower for pattern in blocker_patterns):
        return MemoryCategory.BLOCKER_EXTERNAL.value

    # General errors
    error_patterns = ['error', 'failed', 'exception', 'broken', 'crash']
    if any(pattern in content_lower for pattern in error_patterns):
        return MemoryCategory.ERROR_TRANSIENT.value

    # Operational status
    status_patterns = ['blocked', 'waiting', 'pending', 'stuck', 'unavailable']
    if any(pattern in content_lower for pattern in status_patterns):
        return MemoryCategory.OPERATIONAL_STATUS.value

    return None


def calculate_expires_at(category: str, custom_ttl: Optional[timedelta] = None):
    """
    Calculate expiration timestamp for a memory.

    Args:
        category: Memory category
        custom_ttl: Optional custom TTL to override category default

    Returns:
        Expiration datetime or None if no TTL
    """
    from datetime import datetime, timezone

    config = get_category_config(category)
    ttl = custom_ttl or config.default_ttl

    if ttl is None:
        return None

    return datetime.now(timezone.utc) + ttl


# Escalation thresholds (occurrence_count triggers)
ESCALATION_THRESHOLDS = {
    "save_memory": 1,      # 1st occurrence: Save memory
    "schedule_followup": 2, # 2nd occurrence: Schedule followup
    "create_project": 3,    # 3rd occurrence: Create research project
    "escalate_admin": 4,    # 4th occurrence: Escalate to admin
    "contact_human": 5,     # 5th occurrence: Contact human
}


def get_escalation_action(occurrence_count: int) -> Optional[str]:
    """
    Get the recommended escalation action based on occurrence count.

    Returns:
        Action name or None if no action needed
    """
    for action, threshold in sorted(ESCALATION_THRESHOLDS.items(), key=lambda x: x[1], reverse=True):
        if occurrence_count >= threshold:
            return action
    return None
