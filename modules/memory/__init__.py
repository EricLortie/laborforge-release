"""
Memory System Module

Provides extensible memory types, formation triggers, and tier management
for the LaborForge agent memory system.
"""

from modules.memory.type_registry import (
    MemoryTier,
    BaseMemorySchema,
    SemanticFactMemory,
    SemanticPreferenceMemory,
    EpisodicEventMemory,
    ProceduralWorkflowMemory,
    EcosystemKnowledgeMemory,
    WorkingContextMemory,
    MEMORY_TYPE_REGISTRY,
    get_memory_type_schema,
    register_memory_type,
    get_supported_memory_types,
    get_default_memory_types,
    validate_memory_content,
    get_memory_type_category,
    MEMORY_CATEGORIES,
)

__all__ = [
    # Enums
    "MemoryTier",
    # Schemas
    "BaseMemorySchema",
    "SemanticFactMemory",
    "SemanticPreferenceMemory",
    "EpisodicEventMemory",
    "ProceduralWorkflowMemory",
    "EcosystemKnowledgeMemory",
    "WorkingContextMemory",
    # Registry
    "MEMORY_TYPE_REGISTRY",
    "get_memory_type_schema",
    "register_memory_type",
    "get_supported_memory_types",
    "get_default_memory_types",
    "validate_memory_content",
    "get_memory_type_category",
    "MEMORY_CATEGORIES",
]
