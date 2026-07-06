"""
Memory Type Registry for Dynamic Memory Categories

Architecture:
- Registry maps {memory_type_slug}:{version} → Pydantic model
- Validates memory content against correct schema version
- Supports dynamic registration at runtime
- Enables migration paths for schema evolution

Follows the artifact_registry.py pattern for versioned type management.
"""

from __future__ import annotations

import logging
from enum import Enum
from typing import Any, Dict, List, Optional, Type, Union

from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)


# ============================================================================
# MEMORY TIER ENUM
# ============================================================================

class MemoryTier(str, Enum):
    """Memory storage tier affecting retrieval and decay behavior."""
    WORKING = "working"       # Current context, transient (hours)
    RECENT = "recent"         # Last 24-48 hours, easily accessible
    ARCHIVAL = "archival"     # Long-term storage, requires search
    DORMANT = "dormant"       # Old, rarely accessed, may be pruned


# ============================================================================
# MEMORY CATEGORIES
# ============================================================================

MEMORY_CATEGORIES = {
    "semantic": "Long-term factual knowledge (facts, preferences, relationships)",
    "episodic": "Long-term experiential memories (events, milestones)",
    "procedural": "Long-term behavioral patterns (workflows, learned behaviors)",
    "ecosystem": "Shared knowledge across all agents in an ecosystem",
    "working": "Short-term transient context (current conversation)",
}


# ============================================================================
# BASE MEMORY SCHEMA
# ============================================================================

class BaseMemorySchema(BaseModel):
    """Base schema all memory types extend."""

    content: str = Field(..., min_length=1, max_length=10000)
    importance: float = Field(ge=0.0, le=1.0, default=0.5)
    tier: MemoryTier = MemoryTier.ARCHIVAL
    metadata: Dict[str, Any] = Field(default_factory=dict)

    # Version tracking for schema evolution
    schema_version: str = "1.0"

    model_config = {
        "extra": "allow",  # Allow extra fields for forward compatibility
    }

    @field_validator("content")
    @classmethod
    def content_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Memory content cannot be empty")
        return v.strip()


# ============================================================================
# SEMANTIC MEMORY SCHEMAS
# ============================================================================

class SemanticFactMemory(BaseMemorySchema):
    """General facts about entities - people, places, things, concepts."""

    memory_type: str = "semantic_fact"

    # Optional entity reference for structured facts
    entity_reference: Optional[str] = None  # e.g., "user:123" or "project:alpha"
    fact_type: Optional[str] = None  # e.g., "location", "occupation", "attribute"

    # Confidence in the fact (user-stated vs inferred)
    confidence: float = Field(ge=0.0, le=1.0, default=0.8)


class SemanticPreferenceMemory(BaseMemorySchema):
    """User likes, dislikes, styles, and preferences."""

    memory_type: str = "semantic_preference"

    # Preference strength: -1.0 = strong dislike, +1.0 = strong like
    preference_strength: float = Field(ge=-1.0, le=1.0, default=0.0)

    # Category of preference
    preference_category: Optional[str] = None  # e.g., "communication_style", "topics", "tools"


class SemanticRelationshipMemory(BaseMemorySchema):
    """How entities relate to each other."""

    memory_type: str = "semantic_relationship"

    # The two entities being related
    source_entity: Optional[str] = None  # e.g., "user:123"
    target_entity: Optional[str] = None  # e.g., "user:456"
    relationship_type: Optional[str] = None  # e.g., "colleague", "manager", "friend"


# ============================================================================
# EPISODIC MEMORY SCHEMAS
# ============================================================================

class EpisodicEventMemory(BaseMemorySchema):
    """Specific memorable events, conversations, milestones."""

    memory_type: str = "episodic_event"
    tier: MemoryTier = MemoryTier.ARCHIVAL

    # Temporal context
    event_date: Optional[str] = None  # ISO date string
    event_type: Optional[str] = None  # e.g., "meeting", "decision", "milestone"

    # Conversation context
    conversation_id: Optional[int] = None

    # Who was involved
    participants: List[str] = Field(default_factory=list)

    # Emotional/significance markers
    emotional_valence: Optional[float] = Field(
        ge=-1.0, le=1.0, default=None
    )  # -1=negative, +1=positive


class EpisodicMilestoneMemory(BaseMemorySchema):
    """Achievements, decisions, turning points."""

    memory_type: str = "episodic_milestone"
    tier: MemoryTier = MemoryTier.ARCHIVAL

    milestone_type: Optional[str] = None  # e.g., "achievement", "decision", "turning_point"
    milestone_date: Optional[str] = None

    # What changed as a result
    impact_description: Optional[str] = None


# ============================================================================
# PROCEDURAL MEMORY SCHEMAS
# ============================================================================

class ProceduralWorkflowMemory(BaseMemorySchema):
    """How to perform multi-step tasks, learned behaviors."""

    memory_type: str = "procedural_workflow"
    tier: MemoryTier = MemoryTier.ARCHIVAL

    # Workflow structure
    steps: List[str] = Field(default_factory=list)

    # Success criteria
    success_criteria: Optional[str] = None

    # Context for when to apply
    trigger_conditions: Optional[str] = None  # When should this be used?

    # Track usage and success
    times_executed: int = Field(ge=0, default=0)
    success_rate: Optional[float] = Field(ge=0.0, le=1.0, default=None)


class ProceduralPreferenceMemory(BaseMemorySchema):
    """Preferred ways of doing things."""

    memory_type: str = "procedural_preference"
    tier: MemoryTier = MemoryTier.ARCHIVAL

    # What task/domain this applies to
    domain: Optional[str] = None  # e.g., "coding", "communication", "scheduling"

    # The preferred approach
    preferred_approach: Optional[str] = None


# ============================================================================
# ECOSYSTEM MEMORY SCHEMAS
# ============================================================================

class EcosystemKnowledgeMemory(BaseMemorySchema):
    """Shared knowledge for all agents in an ecosystem."""

    memory_type: str = "ecosystem_knowledge"
    tier: MemoryTier = MemoryTier.ARCHIVAL

    # Visibility control
    visibility: str = "all_agents"  # "all_agents", "specific_agents", "admins_only"

    # Knowledge category
    knowledge_category: Optional[str] = None  # e.g., "brand_guidelines", "policies", "procedures"

    # Source of the knowledge
    source: Optional[str] = None  # e.g., "seeded", "admin", "learned"


# ============================================================================
# WORKING MEMORY SCHEMAS
# ============================================================================

class WorkingContextMemory(BaseMemorySchema):
    """Current conversation context, active task state."""

    memory_type: str = "working_context"
    tier: MemoryTier = MemoryTier.WORKING

    # Conversation reference
    conversation_id: Optional[int] = None

    # Context type
    context_type: Optional[str] = None  # e.g., "task_state", "topic", "user_intent"

    # Expiration (working memory is transient)
    expires_after_hours: int = Field(ge=1, le=168, default=24)  # 1 hour to 1 week


# ============================================================================
# MEMORY TYPE REGISTRY
# ============================================================================

MEMORY_TYPE_REGISTRY: Dict[str, Dict[str, Type[BaseModel]]] = {
    # Semantic (Long-term factual)
    "semantic_fact": {
        "1.0": SemanticFactMemory,
    },
    "semantic_preference": {
        "1.0": SemanticPreferenceMemory,
    },
    "semantic_relationship": {
        "1.0": SemanticRelationshipMemory,
    },

    # Episodic (Long-term experiential)
    "episodic_event": {
        "1.0": EpisodicEventMemory,
    },
    "episodic_milestone": {
        "1.0": EpisodicMilestoneMemory,
    },

    # Procedural (Long-term behavioral)
    "procedural_workflow": {
        "1.0": ProceduralWorkflowMemory,
    },
    "procedural_preference": {
        "1.0": ProceduralPreferenceMemory,
    },

    # Ecosystem-level
    "ecosystem_knowledge": {
        "1.0": EcosystemKnowledgeMemory,
    },

    # Working (Short-term)
    "working_context": {
        "1.0": WorkingContextMemory,
    },

    # Legacy mappings (backward compatibility with existing 4 categories)
    "preferences": {"1.0": SemanticPreferenceMemory},
    "facts": {"1.0": SemanticFactMemory},
    "context": {"1.0": WorkingContextMemory},
    "goals": {"1.0": BaseMemorySchema},
    "general": {"1.0": BaseMemorySchema},
}

# Memory types that are enabled by default for all ecosystems
DEFAULT_MEMORY_TYPES = [
    "semantic_fact",
    "semantic_preference",
    "ecosystem_knowledge",
    "working_context",
    # Legacy types for backward compatibility
    "preferences",
    "facts",
    "context",
    "goals",
    "general",
]

# Map memory types to their categories
MEMORY_TYPE_CATEGORIES: Dict[str, str] = {
    "semantic_fact": "semantic",
    "semantic_preference": "semantic",
    "semantic_relationship": "semantic",
    "episodic_event": "episodic",
    "episodic_milestone": "episodic",
    "procedural_workflow": "procedural",
    "procedural_preference": "procedural",
    "ecosystem_knowledge": "ecosystem",
    "working_context": "working",
    # Legacy mappings
    "preferences": "semantic",
    "facts": "semantic",
    "context": "working",
    "goals": "semantic",
    "general": "semantic",
}


# ============================================================================
# REGISTRY FUNCTIONS
# ============================================================================

def get_memory_type_schema(
    memory_type: str,
    version: str = "1.0"
) -> Type[BaseModel]:
    """
    Get the Pydantic schema for a memory type.

    Args:
        memory_type: The memory type slug (e.g., "semantic_fact")
        version: Schema version (default "1.0")

    Returns:
        The Pydantic model class for validation

    Raises:
        ValueError: If memory type or version not found
    """
    if memory_type not in MEMORY_TYPE_REGISTRY:
        raise ValueError(
            f"Unknown memory type: {memory_type}. "
            f"Available types: {list(MEMORY_TYPE_REGISTRY.keys())}"
        )

    versions = MEMORY_TYPE_REGISTRY[memory_type]
    if version not in versions:
        raise ValueError(
            f"Unknown version {version} for memory type {memory_type}. "
            f"Available versions: {list(versions.keys())}"
        )

    return versions[version]


def register_memory_type(
    memory_type: str,
    version: str,
    schema: Type[BaseModel],
    category: Optional[str] = None
) -> None:
    """
    Dynamically register a new memory type.

    This allows ecosystems or plugins to add custom memory types
    at runtime without modifying the core registry.

    Args:
        memory_type: Unique slug for the memory type
        version: Schema version string
        schema: Pydantic model class
        category: Optional category (semantic, episodic, etc.)
    """
    if memory_type not in MEMORY_TYPE_REGISTRY:
        MEMORY_TYPE_REGISTRY[memory_type] = {}

    MEMORY_TYPE_REGISTRY[memory_type][version] = schema

    if category:
        MEMORY_TYPE_CATEGORIES[memory_type] = category

    logger.info(f"Registered memory type: {memory_type} v{version}")


def get_supported_memory_types() -> Dict[str, List[str]]:
    """
    Get all supported memory types and their versions.

    Returns:
        Dict mapping memory type slugs to list of available versions
    """
    return {
        memory_type: list(versions.keys())
        for memory_type, versions in MEMORY_TYPE_REGISTRY.items()
    }


def get_default_memory_types() -> List[str]:
    """
    Get memory types that are enabled by default.

    Returns:
        List of memory type slugs that are on by default
    """
    return DEFAULT_MEMORY_TYPES.copy()


def get_memory_type_category(memory_type: str) -> Optional[str]:
    """
    Get the category for a memory type.

    Args:
        memory_type: The memory type slug

    Returns:
        Category string or None if not categorized
    """
    return MEMORY_TYPE_CATEGORIES.get(memory_type)


def validate_memory_content(
    memory_type: str,
    content: str,
    importance: float = 0.5,
    metadata: Optional[Dict[str, Any]] = None,
    version: str = "1.0",
    **kwargs
) -> BaseModel:
    """
    Validate memory content against the appropriate schema.

    Args:
        memory_type: The memory type slug
        content: The memory content text
        importance: Importance score 0.0-1.0
        metadata: Optional metadata dict
        version: Schema version
        **kwargs: Additional fields for the specific memory type

    Returns:
        Validated Pydantic model instance

    Raises:
        ValueError: If validation fails
    """
    schema_class = get_memory_type_schema(memory_type, version)

    data = {
        "content": content,
        "importance": importance,
        "metadata": metadata or {},
        **kwargs
    }

    try:
        return schema_class(**data)
    except Exception as e:
        raise ValueError(f"Memory validation failed for {memory_type}: {e}")


def is_legacy_memory_type(memory_type: str) -> bool:
    """
    Check if a memory type is a legacy type for backward compatibility.

    Args:
        memory_type: The memory type slug

    Returns:
        True if this is a legacy type that maps to a new type
    """
    return memory_type in ["preferences", "facts", "context", "goals", "general"]


def get_canonical_memory_type(memory_type: str) -> str:
    """
    Get the canonical (new) memory type for a legacy type.

    Args:
        memory_type: The memory type slug (may be legacy)

    Returns:
        The canonical memory type slug
    """
    legacy_mappings = {
        "preferences": "semantic_preference",
        "facts": "semantic_fact",
        "context": "working_context",
        "goals": "semantic_fact",
        "general": "semantic_fact",
    }
    return legacy_mappings.get(memory_type, memory_type)
