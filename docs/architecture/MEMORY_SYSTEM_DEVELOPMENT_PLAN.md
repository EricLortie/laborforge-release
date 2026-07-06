# Memory System Development Plan

This document outlines the comprehensive plan for enhancing LaborForge's agent memory system. The architecture follows established LaborForge patterns: CascadingConfigManager for configuration, YAML definitions for extensibility, MCP tools for agent access, and SystemIntegrityService for diagnostics.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         MEMORY SYSTEM ARCHITECTURE                          │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  ┌─────────────────────┐    ┌─────────────────────┐                        │
│  │ imports/system/     │    │ imports/ecosystems/ │                        │
│  │ memory_types.yaml   │    │ {slug}/ecosystem.yaml                        │
│  │                     │    │   settings.memory:  │                        │
│  │ - Memory type defs  │    │   - enabled_types   │                        │
│  │ - Schemas           │    │   - type_overrides  │                        │
│  │ - Formation config  │    │                     │                        │
│  └─────────┬───────────┘    └──────────┬──────────┘                        │
│            │                           │                                    │
│            ▼                           ▼                                    │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                    CascadingConfigManager                            │   │
│  │  get_memory_type_config(ecosystem_id, memory_type_slug) → config     │   │
│  │  get_agent_memory_config(ecosystem_id, agent_id) → config            │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│            │                                                                │
│            ▼                                                                │
│  ┌─────────────────────────────────────────────────────────────────────┐   │
│  │                      MemoryTypeRegistry                              │   │
│  │  - Register/lookup memory types (like artifact_registry)             │   │
│  │  - Schema validation per type                                        │   │
│  │  - Version support for evolution                                     │   │
│  └─────────────────────────────────────────────────────────────────────┘   │
│            │                                                                │
│            ▼                                                                │
│  ┌────────────────┐  ┌────────────────┐  ┌────────────────────────────┐   │
│  │ MemoryStore    │  │ MemoryExtractor│  │ MCP Memory Server          │   │
│  │ (pg + pgvector)│  │ (formation)    │  │ - save_agent_memory        │   │
│  │                │  │                │  │ - recall_agent_memory      │   │
│  │ - search()     │  │ - batch()      │  │ - list_memory_types        │   │
│  │ - put()        │  │ - realtime()   │  │ - get_memory_type_config   │   │
│  │ - link()       │  │                │  │                            │   │
│  └────────────────┘  └────────────────┘  └────────────────────────────┘   │
│                                                                             │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Component Design

### 1. Memory Type Registry (`modules/memory/type_registry.py`)

Following the `artifact_registry.py` pattern - versioned types with Pydantic validation.

```python
"""
Memory Type Registry for Dynamic Memory Categories

Architecture:
- Registry maps {memory_type_slug}:{version} → Pydantic model
- Validates memory content against correct schema version
- Supports dynamic registration at runtime
- Enables migration paths for schema evolution
"""

from __future__ import annotations
from typing import Dict, Type, List, Optional
from pydantic import BaseModel, Field
from enum import Enum

# ============================================================================
# MEMORY TYPE SCHEMAS
# ============================================================================

class MemoryTier(str, Enum):
    WORKING = "working"       # Current context, transient
    RECENT = "recent"         # Last 24-48 hours
    ARCHIVAL = "archival"     # Long-term storage
    DORMANT = "dormant"       # Old, rarely accessed


class BaseMemorySchema(BaseModel):
    """Base schema all memory types extend."""
    content: str
    importance: float = Field(ge=0.0, le=1.0, default=0.5)
    tier: MemoryTier = MemoryTier.ARCHIVAL
    metadata: Dict = Field(default_factory=dict)


class SemanticFactMemory(BaseMemorySchema):
    """General facts about entities."""
    memory_type: str = "semantic_fact"
    version: str = "1.0"
    entity_reference: Optional[str] = None  # What entity this fact is about


class SemanticPreferenceMemory(BaseMemorySchema):
    """Preferences and styles."""
    memory_type: str = "semantic_preference"
    version: str = "1.0"
    preference_strength: float = Field(ge=-1.0, le=1.0)  # -1=hate, +1=love


class EpisodicEventMemory(BaseMemorySchema):
    """Specific memorable events/conversations."""
    memory_type: str = "episodic_event"
    version: str = "1.0"
    event_date: Optional[str] = None
    conversation_id: Optional[int] = None
    participants: List[str] = Field(default_factory=list)


class ProceduralWorkflowMemory(BaseMemorySchema):
    """How to perform multi-step tasks."""
    memory_type: str = "procedural_workflow"
    version: str = "1.0"
    steps: List[str] = Field(default_factory=list)
    success_criteria: Optional[str] = None


class EcosystemKnowledgeMemory(BaseMemorySchema):
    """Shared ecosystem-level knowledge."""
    memory_type: str = "ecosystem_knowledge"
    version: str = "1.0"
    visibility: str = "all_agents"  # or "specific_agents", "admins_only"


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

    # Episodic (Long-term experiential)
    "episodic_event": {
        "1.0": EpisodicEventMemory,
    },

    # Procedural (Long-term behavioral)
    "procedural_workflow": {
        "1.0": ProceduralWorkflowMemory,
    },

    # Ecosystem-level
    "ecosystem_knowledge": {
        "1.0": EcosystemKnowledgeMemory,
    },

    # Legacy mappings (backward compatibility)
    "preferences": {"1.0": SemanticPreferenceMemory},
    "facts": {"1.0": SemanticFactMemory},
    "context": {"1.0": BaseMemorySchema},
    "goals": {"1.0": BaseMemorySchema},
}


def get_memory_type_schema(memory_type: str, version: str = "1.0") -> Type[BaseModel]:
    """Get the Pydantic schema for a memory type."""
    if memory_type not in MEMORY_TYPE_REGISTRY:
        raise ValueError(f"Unknown memory type: {memory_type}")
    if version not in MEMORY_TYPE_REGISTRY[memory_type]:
        raise ValueError(f"Unknown version {version} for memory type {memory_type}")
    return MEMORY_TYPE_REGISTRY[memory_type][version]


def register_memory_type(
    memory_type: str,
    version: str,
    schema: Type[BaseModel]
) -> None:
    """Dynamically register a new memory type."""
    if memory_type not in MEMORY_TYPE_REGISTRY:
        MEMORY_TYPE_REGISTRY[memory_type] = {}
    MEMORY_TYPE_REGISTRY[memory_type][version] = schema


def get_supported_memory_types() -> Dict[str, List[str]]:
    """Get all supported memory types and versions."""
    return {
        memory_type: list(versions.keys())
        for memory_type, versions in MEMORY_TYPE_REGISTRY.items()
    }
```

---

### 2. YAML Definitions (`imports/system/memory_types.yaml`)

Following the `mcp_server_definitions.yaml` pattern.

```yaml
# imports/system/memory_types.yaml
# Memory Type Definitions
#
# Defines available memory types, their schemas, and default configurations.
# Ecosystems enable/configure these types via settings.memory.enabled_types

memory_types:

  # =========================================================================
  # SEMANTIC MEMORY TYPES (Long-term factual knowledge)
  # =========================================================================

  - slug: semantic_fact
    display_name: "Facts"
    description: "General facts about entities - people, places, things, concepts."
    category: semantic
    version: "1.0"
    is_default: true  # Enabled by default for all ecosystems

    formation:
      triggers:
        - type: explicit_statement
          patterns: ["is", "are", "was", "were", "has", "have"]
        - type: personal_fact
          patterns: ["I am", "my name", "I work", "I live"]
      min_importance: 0.4
      batch_eligible: true
      realtime_eligible: true

    injection:
      max_per_prompt: 5
      recency_weight: 0.3
      importance_weight: 0.7

    storage:
      default_tier: archival
      decay_enabled: true
      decay_rate_per_day: 0.001
      prune_threshold: 0.2

  - slug: semantic_preference
    display_name: "Preferences"
    description: "User likes, dislikes, styles, and preferences."
    category: semantic
    version: "1.0"
    is_default: true

    formation:
      triggers:
        - type: preference_expression
          patterns: ["I like", "I love", "I hate", "I prefer", "I don't like"]
        - type: style_preference
          patterns: ["my style", "I usually", "I always"]
      min_importance: 0.5
      batch_eligible: true
      realtime_eligible: true
      realtime_importance_boost: 0.2

    injection:
      max_per_prompt: 3
      recency_weight: 0.2
      importance_weight: 0.8

    storage:
      default_tier: archival
      decay_enabled: false  # Preferences don't decay

  # =========================================================================
  # EPISODIC MEMORY TYPES (Long-term experiential)
  # =========================================================================

  - slug: episodic_event
    display_name: "Events"
    description: "Specific memorable events, conversations, milestones."
    category: episodic
    version: "1.0"
    is_default: false  # Opt-in per ecosystem

    formation:
      triggers:
        - type: workflow_checkpoint
          events: [workflow_completed, major_decision_made, error_recovered]
        - type: milestone
          patterns: ["achieved", "completed", "finished", "reached"]
        - type: significant_conversation
          min_messages: 10
          min_duration_minutes: 5
      min_importance: 0.6
      batch_eligible: false  # Episodic memories formed in realtime only
      realtime_eligible: true

    injection:
      max_per_prompt: 2
      recency_weight: 0.5
      importance_weight: 0.5

    storage:
      default_tier: archival
      decay_enabled: true
      decay_rate_per_day: 0.0005  # Slow decay
      prune_threshold: 0.1

  # =========================================================================
  # PROCEDURAL MEMORY TYPES (Long-term behavioral)
  # =========================================================================

  - slug: procedural_workflow
    display_name: "Workflows"
    description: "How to perform multi-step tasks, learned behaviors."
    category: procedural
    version: "1.0"
    is_default: false  # Opt-in per ecosystem

    formation:
      triggers:
        - type: workflow_success
          description: "After successfully completing a multi-step task"
        - type: explicit_learning
          patterns: ["here's how", "the steps are", "to do this"]
      min_importance: 0.7
      batch_eligible: false
      realtime_eligible: true

    injection:
      max_per_prompt: 2
      context_match_required: true  # Only inject if task matches

    storage:
      default_tier: archival
      decay_enabled: false  # Procedural memories persist

  # =========================================================================
  # ECOSYSTEM MEMORY TYPES (Shared knowledge)
  # =========================================================================

  - slug: ecosystem_knowledge
    display_name: "Ecosystem Knowledge"
    description: "Shared knowledge for all agents in an ecosystem."
    category: ecosystem
    version: "1.0"
    is_default: true
    entity_type: ecosystem  # Not per-user/agent

    formation:
      triggers:
        - type: admin_seeded
          description: "Seeded from ecosystem YAML or admin action"
        - type: ecosystem_event
          description: "Significant ecosystem-level events"
      min_importance: 0.8
      batch_eligible: false
      realtime_eligible: false  # Only via seeding/admin

    injection:
      max_per_prompt: 3
      all_agents: true  # Inject for all agents in ecosystem

    storage:
      default_tier: archival
      decay_enabled: false

  # =========================================================================
  # WORKING MEMORY TYPES (Short-term, transient)
  # =========================================================================

  - slug: working_context
    display_name: "Working Context"
    description: "Current conversation context, active task state."
    category: working
    version: "1.0"
    is_default: true

    formation:
      triggers:
        - type: conversation_turn
          description: "Each conversation interaction"
      min_importance: 0.0  # All context saved
      batch_eligible: false
      realtime_eligible: true

    injection:
      max_per_prompt: 10
      recency_weight: 1.0  # Only recency matters

    storage:
      default_tier: working
      decay_enabled: true
      decay_rate_per_hour: 0.1
      prune_after_hours: 24
      promote_on_access: true  # Move to recent if accessed after conversation

# =========================================================================
# MEMORY FORMATION TRIGGERS (Global Configuration)
# =========================================================================

formation_triggers:

  - slug: explicit_request
    display_name: "Explicit Memory Request"
    description: "User explicitly asks agent to remember something."
    patterns:
      - "remember that"
      - "remember this"
      - "don't forget"
      - "keep in mind"
    importance_boost: 1.0
    memory_types: [semantic_fact, semantic_preference]

  - slug: correction
    display_name: "Correction"
    description: "User corrects a misunderstanding or updates information."
    patterns:
      - "actually"
      - "I meant"
      - "that's not right"
      - "let me correct"
    importance_boost: 0.9
    memory_types: [semantic_fact]
    action: supersede_existing  # Mark old memory as outdated

  - slug: strong_preference
    display_name: "Strong Preference"
    description: "User expresses strong like/dislike."
    patterns:
      - "I really love"
      - "I really hate"
      - "I absolutely"
      - "I definitely"
    importance_boost: 0.85
    memory_types: [semantic_preference]

  - slug: workflow_checkpoint
    display_name: "Workflow Checkpoint"
    description: "Significant point in a multi-step workflow."
    events:
      - workflow_started
      - major_decision_made
      - error_recovered
      - workflow_completed
      - user_feedback_received
    importance_boost: 0.5
    memory_types: [episodic_event, procedural_workflow]

# =========================================================================
# MEMORY LINKING CONFIGURATION
# =========================================================================

linking:
  enabled: false  # Enable in Phase 5

  link_types:
    - slug: related
      description: "Semantically similar content"
      bidirectional: true
    - slug: supports
      description: "This memory provides evidence for another"
      bidirectional: false
    - slug: contradicts
      description: "This memory conflicts with another"
      bidirectional: true
      action: decay_older  # Reduce importance of older memory
    - slug: follows
      description: "Temporal/causal sequence"
      bidirectional: false
    - slug: refines
      description: "This memory updates/clarifies another"
      bidirectional: false

  auto_linking:
    similarity_threshold: 0.7
    max_links_per_memory: 10
    link_on_creation: true
```

---

### 3. Ecosystem Configuration (`imports/ecosystems/{slug}/ecosystem.yaml`)

Memory settings in the ecosystem's settings section, following CascadingConfigManager pattern.

```yaml
# In ecosystem.yaml settings section
settings:
  # ... other settings ...

  memory:
    # Which memory types are enabled for this ecosystem
    enabled_types:
      - semantic_fact
      - semantic_preference
      - ecosystem_knowledge
      # - episodic_event      # Opt-in
      # - procedural_workflow # Opt-in

    # Per-type overrides (merged with defaults from memory_types.yaml)
    type_overrides:
      semantic_fact:
        injection:
          max_per_prompt: 7  # Override default of 5
      ecosystem_knowledge:
        injection:
          max_per_prompt: 5  # More ecosystem context

    # Formation configuration
    formation:
      realtime_enabled: true
      batch_enabled: true
      batch_interval_minutes: 15
      min_messages_for_batch: 3
      novelty_threshold: 0.7

      # Enable/disable specific triggers
      triggers:
        explicit_request: true
        correction: true
        strong_preference: true
        workflow_checkpoint: false  # Disable for this ecosystem

    # Injection configuration (into agent prompts)
    injection:
      enabled: true
      max_total_memories: 10
      cross_type_search: true
      include_ecosystem_knowledge: true

    # Storage and lifecycle
    storage:
      limits:
        max_memories_per_entity: 1000
        max_memories_per_type: 300
      decay:
        enabled: true
        run_interval_hours: 24
      prune:
        enabled: true
        importance_threshold: 0.2
        age_days: 180

    # Linking (when enabled globally)
    linking:
      enabled: false
      follow_on_retrieval: true
      max_link_depth: 1
```

---

### 4. Agent-Level Overrides

Agents can override ecosystem memory settings via `agent.settings`.

```yaml
# In agents.yaml
agents:
  - slug: the-manager
    # ... other config ...
    settings:
      memory:
        # Enable additional memory types for this agent
        additional_types:
          - episodic_event
          - procedural_workflow

        # Disable certain types
        disabled_types: []

        # Agent-specific overrides
        type_overrides:
          semantic_fact:
            injection:
              max_per_prompt: 10  # This agent gets more context

        # Agent-specific formation
        formation:
          importance_boost: 0.1  # This agent's memories are slightly more important
```

---

### 5. CascadingConfigManager Integration

Add methods to CascadingConfigManager for memory configuration.

```python
# In modules/cascading_config.py

class CascadingConfigManager:
    # ... existing methods ...

    def get_memory_type_config(
        self,
        ecosystem_id: int,
        memory_type_slug: str,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get merged configuration for a memory type.

        Cascade order:
        1. System defaults (memory_types.yaml)
        2. Ecosystem settings (settings.memory.type_overrides)
        3. Agent overrides (agent.settings.memory.type_overrides)
        """
        # Load system defaults from YAML
        system_defaults = self._load_memory_type_defaults(memory_type_slug)

        # Get ecosystem-level overrides
        eco_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        eco_memory = eco_settings.get("memory", {})
        eco_overrides = eco_memory.get("type_overrides", {}).get(memory_type_slug, {})

        # Merge ecosystem over system
        merged = self._deep_merge(system_defaults, eco_overrides)

        # Get agent-level overrides if agent_id provided
        if agent_id:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                agent_memory = agent.settings.get("memory", {})
                agent_overrides = agent_memory.get("type_overrides", {}).get(memory_type_slug, {})
                merged = self._deep_merge(merged, agent_overrides)

        return merged

    def get_enabled_memory_types(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None
    ) -> List[str]:
        """
        Get list of enabled memory types for ecosystem/agent.

        Logic:
        1. Start with ecosystem's enabled_types
        2. Add agent's additional_types
        3. Remove agent's disabled_types
        """
        eco_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        eco_memory = eco_settings.get("memory", {})

        enabled = set(eco_memory.get("enabled_types", [
            "semantic_fact",
            "semantic_preference",
            "ecosystem_knowledge",
            "working_context",
        ]))

        if agent_id:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                agent_memory = agent.settings.get("memory", {})
                # Add agent's additional types
                enabled.update(agent_memory.get("additional_types", []))
                # Remove agent's disabled types
                enabled -= set(agent_memory.get("disabled_types", []))

        return list(enabled)

    def get_formation_config(
        self,
        ecosystem_id: int,
        agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Get memory formation configuration.
        """
        defaults = {
            "realtime_enabled": True,
            "batch_enabled": True,
            "batch_interval_minutes": 15,
            "min_messages_for_batch": 3,
            "novelty_threshold": 0.7,
            "triggers": {
                "explicit_request": True,
                "correction": True,
                "strong_preference": True,
                "workflow_checkpoint": True,
            }
        }

        eco_settings = self.get_all_settings_for_ecosystem(ecosystem_id)
        eco_formation = eco_settings.get("memory", {}).get("formation", {})
        merged = self._deep_merge(defaults, eco_formation)

        if agent_id:
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if agent and agent.settings:
                agent_formation = agent.settings.get("memory", {}).get("formation", {})
                merged = self._deep_merge(merged, agent_formation)

        return merged
```

---

### 6. MCP Memory Server Updates

Update `mcp_server/memory_server.py` to expose memory type configuration.

```python
# New tools to add to memory_server.py

@mcp.tool()
async def list_memory_types(
    ctx: Context = None
) -> Dict[str, Any]:
    """
    List available memory types for the current ecosystem.

    Returns enabled memory types with their configuration.
    """
    context, error_response = require_mcp_context(ctx, required=["ecosystem_id"])
    if error_response:
        return error_response

    ecosystem_id = context["ecosystem_id"]
    agent_id = context.get("agent_id")

    from modules.cascading_config import CascadingConfigManager
    from modules.memory.type_registry import get_supported_memory_types

    with get_db_session() as db:
        config_manager = CascadingConfigManager(db, ecosystem_id)
        enabled_types = config_manager.get_enabled_memory_types(ecosystem_id, agent_id)

        result = []
        for memory_type in enabled_types:
            type_config = config_manager.get_memory_type_config(
                ecosystem_id, memory_type, agent_id
            )
            result.append({
                "slug": memory_type,
                "display_name": type_config.get("display_name", memory_type),
                "description": type_config.get("description", ""),
                "category": type_config.get("category", "semantic"),
                "injection": type_config.get("injection", {}),
            })

        return {
            "success": True,
            "ecosystem_id": ecosystem_id,
            "memory_types": result,
            "total_enabled": len(result),
        }


@mcp.tool()
async def get_memory_type_config(
    memory_type: str,
    ctx: Context = None
) -> Dict[str, Any]:
    """
    Get detailed configuration for a specific memory type.

    Args:
        memory_type: The memory type slug (e.g., "semantic_fact")

    Returns:
        Full configuration including formation, injection, and storage settings.
    """
    context, error_response = require_mcp_context(ctx, required=["ecosystem_id"])
    if error_response:
        return error_response

    ecosystem_id = context["ecosystem_id"]
    agent_id = context.get("agent_id")

    from modules.cascading_config import CascadingConfigManager

    with get_db_session() as db:
        config_manager = CascadingConfigManager(db, ecosystem_id)

        # Check if type is enabled
        enabled_types = config_manager.get_enabled_memory_types(ecosystem_id, agent_id)
        if memory_type not in enabled_types:
            return {
                "success": False,
                "error": f"Memory type '{memory_type}' is not enabled for this ecosystem",
                "enabled_types": enabled_types,
            }

        type_config = config_manager.get_memory_type_config(
            ecosystem_id, memory_type, agent_id
        )

        return {
            "success": True,
            "memory_type": memory_type,
            "config": type_config,
        }


# Update save_agent_memory to use memory types
@mcp.tool()
async def save_agent_memory(
    content: str,
    memory_type: str = "semantic_fact",  # Changed from category
    importance: float = 0.5,
    metadata: Optional[Dict] = None,
    ctx: Context = None
) -> Dict[str, Any]:
    """
    Save a memory with the specified memory type.

    Args:
        content: The memory content to save
        memory_type: Memory type slug (default: semantic_fact)
        importance: Importance score 0.0-1.0
        metadata: Optional additional metadata
    """
    context, error_response = require_mcp_context(ctx, required=["ecosystem_id", "agent_id"])
    if error_response:
        return error_response

    ecosystem_id = context["ecosystem_id"]
    agent_id = context["agent_id"]

    from modules.cascading_config import CascadingConfigManager
    from modules.memory.type_registry import get_memory_type_schema

    with get_db_session() as db:
        config_manager = CascadingConfigManager(db, ecosystem_id)

        # Validate memory type is enabled
        enabled_types = config_manager.get_enabled_memory_types(ecosystem_id, agent_id)
        if memory_type not in enabled_types:
            return {
                "success": False,
                "error": f"Memory type '{memory_type}' is not enabled",
                "enabled_types": enabled_types,
            }

        # Get type configuration
        type_config = config_manager.get_memory_type_config(
            ecosystem_id, memory_type, agent_id
        )

        # Validate against schema
        try:
            schema_class = get_memory_type_schema(memory_type)
            validated = schema_class(
                content=content,
                importance=importance,
                metadata=metadata or {},
            )
        except Exception as e:
            return {
                "success": False,
                "error": f"Memory validation failed: {str(e)}",
            }

        # Apply type-specific settings
        default_tier = type_config.get("storage", {}).get("default_tier", "archival")

        # Save memory
        memory_store = get_memory_store(db, ecosystem_id)
        memory_id = await memory_store.put(
            content=content,
            memory_type=memory_type,
            importance=importance,
            tier=default_tier,
            entity_type="agent",
            entity_id=agent_id,
            metadata=metadata,
        )

        return {
            "success": True,
            "memory_id": memory_id,
            "memory_type": memory_type,
            "tier": default_tier,
        }
```

---

### 7. SystemIntegrityService Integration

Add memory system checks to `modules/services/system_integrity_service.py`.

```python
# Add to SystemIntegrityService class

def _check_memory_system_health(
    self,
    *,
    scope: IntegrityScope,
    ecosystem_id: Optional[int] = None
) -> List[CheckResult]:
    """
    Check memory system health.

    Tier: INFORMATIONAL
    """
    checks = []

    # 1. Check memory type definitions loaded
    try:
        from modules.memory.type_registry import get_supported_memory_types
        types = get_supported_memory_types()
        if len(types) < 4:  # Minimum expected
            checks.append(CheckResult(
                check_key="memory.type_definitions",
                status="warn",
                message=f"Only {len(types)} memory types defined (expected >= 4)",
                recommendations=["Check memory_types.yaml is properly seeded"],
            ))
        else:
            checks.append(CheckResult(
                check_key="memory.type_definitions",
                status="pass",
                message=f"{len(types)} memory types defined",
            ))
    except Exception as e:
        checks.append(CheckResult(
            check_key="memory.type_definitions",
            status="fail",
            message=f"Failed to load memory type registry: {e}",
        ))

    # 2. Check memory extraction running
    try:
        from modules.models import MemoryExtractionTracking
        recent_extractions = self.db.query(MemoryExtractionTracking).filter(
            MemoryExtractionTracking.last_extraction_at >= utcnow() - timedelta(hours=1)
        ).count()

        if scope == "platform":
            if recent_extractions == 0:
                checks.append(CheckResult(
                    check_key="memory.extraction_running",
                    status="warn",
                    message="No memory extractions in last hour",
                    recommendations=["Check Celery Beat is running memory_extraction task"],
                ))
            else:
                checks.append(CheckResult(
                    check_key="memory.extraction_running",
                    status="pass",
                    message=f"{recent_extractions} conversations had extraction in last hour",
                ))
    except Exception as e:
        checks.append(CheckResult(
            check_key="memory.extraction_running",
            status="fail",
            message=f"Failed to check extraction status: {e}",
        ))

    # 3. Check memory storage limits
    if ecosystem_id:
        try:
            from modules.models import AgentMemory
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(self.db, ecosystem_id)
            memory_config = config_manager.get_agent_memory_config(ecosystem_id)
            max_per_entity = memory_config.get("limits", {}).get("max_memories_per_entity", 1000)

            # Check if any entity is near limit
            high_count = self.db.execute(text("""
                SELECT entity_type, entity_id, COUNT(*) as cnt
                FROM agent_memories
                WHERE ecosystem_id = :eco_id
                GROUP BY entity_type, entity_id
                HAVING COUNT(*) > :threshold
            """), {"eco_id": ecosystem_id, "threshold": max_per_entity * 0.8}).fetchall()

            if high_count:
                checks.append(CheckResult(
                    check_key="memory.storage_limits",
                    status="warn",
                    message=f"{len(high_count)} entities approaching memory limit (>80%)",
                    details={"entities": [dict(row) for row in high_count[:5]]},
                    recommendations=["Run memory consolidation", "Increase limits if needed"],
                ))
            else:
                checks.append(CheckResult(
                    check_key="memory.storage_limits",
                    status="pass",
                    message="All entities within memory limits",
                ))
        except Exception as e:
            checks.append(CheckResult(
                check_key="memory.storage_limits",
                status="fail",
                message=f"Failed to check storage limits: {e}",
            ))

    return checks
```

---

### 8. Database Migration

```python
# alembic/versions/xxxx_add_memory_type_system.py

def upgrade():
    # Add memory_type column (distinct from legacy category)
    op.add_column('agent_memories', sa.Column(
        'memory_type',
        sa.String(50),
        nullable=True,
        server_default='semantic_fact'
    ))

    # Add tier column
    op.add_column('agent_memories', sa.Column(
        'tier',
        sa.String(20),
        nullable=True,
        server_default='archival'
    ))

    # Add temporal context for episodic memories
    op.add_column('agent_memories', sa.Column(
        'temporal_context',
        postgresql.JSONB,
        nullable=True
    ))

    # Create memory_links table for A-MEM style linking
    op.create_table(
        'memory_links',
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('source_memory_id', sa.String(36), nullable=False),
        sa.Column('target_memory_id', sa.String(36), nullable=False),
        sa.Column('link_type', sa.String(50), nullable=False),
        sa.Column('strength', sa.Float, server_default='0.5'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=func.now()),
        sa.ForeignKeyConstraint(['source_memory_id'], ['agent_memories.memory_id']),
        sa.ForeignKeyConstraint(['target_memory_id'], ['agent_memories.memory_id']),
    )

    op.create_index('ix_memory_links_source', 'memory_links', ['source_memory_id'])
    op.create_index('ix_memory_links_target', 'memory_links', ['target_memory_id'])

    # Migrate existing categories to memory_types
    op.execute("""
        UPDATE agent_memories SET memory_type = CASE
            WHEN category = 'preferences' THEN 'semantic_preference'
            WHEN category = 'facts' THEN 'semantic_fact'
            WHEN category = 'context' THEN 'semantic_fact'
            WHEN category = 'goals' THEN 'semantic_fact'
            ELSE 'semantic_fact'
        END
        WHERE memory_type IS NULL
    """)


def downgrade():
    op.drop_table('memory_links')
    op.drop_column('agent_memories', 'temporal_context')
    op.drop_column('agent_memories', 'tier')
    op.drop_column('agent_memories', 'memory_type')
```

---

## Implementation Phases

### Phase 1: Foundation (Current Focus)
- [x] Architecture documentation
- [ ] Create `modules/memory/type_registry.py`
- [ ] Create `imports/system/memory_types.yaml`
- [ ] Add CascadingConfigManager methods
- [ ] Database migration for memory_type, tier columns
- [ ] Update MCP memory tools

### Phase 2: Formation Triggers
- [ ] Create `modules/memory/formation_trigger.py`
- [ ] Integrate with graph_executor for realtime formation
- [ ] Add workflow checkpoint hooks
- [ ] Update batch extractor to use new types

### Phase 3: Ecosystem Memory
- [ ] Add ecosystem entity_type support
- [ ] Create ecosystem memory seeding in YAML
- [ ] Update injection to include ecosystem knowledge

### Phase 4: Memory Tiering
- [ ] Implement tier transitions
- [ ] Add ContextWindowManager
- [ ] Create tier promotion/demotion background task

### Phase 5: Dynamic Linking
- [ ] Enable linking in configuration
- [ ] Implement auto-linking on memory creation
- [ ] Add graph-aware retrieval
- [ ] Create link maintenance background task

### Phase 6: pgvector Migration
- [ ] Add embedding_vector column
- [ ] Migrate existing embeddings
- [ ] Update search to use <=> operator
- [ ] Create HNSW index

---

## File Structure

```
modules/
├── memory/
│   ├── __init__.py
│   ├── type_registry.py          # Memory type registry (like artifact_registry)
│   ├── formation_trigger.py      # Realtime memory formation
│   ├── tier_manager.py           # Working/recent/archival tier logic
│   └── link_manager.py           # Memory linking (Phase 5)
├── conversations/
│   ├── memory_store.py           # Update for new types
│   ├── memory_extractor.py       # Update for new types
│   └── memory_management.py      # Update for tiers
├── cascading_config.py           # Add memory config methods
└── services/
    └── system_integrity_service.py  # Add memory checks

imports/
├── system/
│   └── memory_types.yaml         # Memory type definitions
└── ecosystems/
    └── {slug}/
        └── ecosystem.yaml        # settings.memory section

mcp_server/
└── memory_server.py              # Add new tools
```

---

## Testing Plan

### Unit Tests (`tests/unit/memory/`)
- `test_type_registry.py` - Registry operations, schema validation
- `test_formation_trigger.py` - Trigger detection logic
- `test_tier_manager.py` - Tier transitions

### Integration Tests (`tests/integration/memory/`)
- `test_memory_config_cascade.py` - Config from system → ecosystem → agent
- `test_memory_formation.py` - End-to-end memory creation
- `test_mcp_memory_tools.py` - MCP tool integration

### Diagnostics Tests
- `test_memory_integrity_checks.py` - SystemIntegrityService memory checks

---

## Related Documentation

- [CascadingConfigManager](../features/CASCADING_CONFIG.md)
- [MCP Infrastructure](../features/mcp-integration/README.md)
- [System Integrity](./SYSTEM_INTEGRITY_CHECKS.md)
- [Artifact Registry](../../modules/conversations/artifact_registry.py)
