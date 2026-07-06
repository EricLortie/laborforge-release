"""
External Skill Registries Module

Provides adapters for fetching, importing, and syncing skills
from external registries like ClawHub/OpenClaw and MCP Registry.

Key components:
- SkillRegistryFactory: Creates and caches registry adapter instances
- BaseSkillRegistry: Abstract base class for registry adapters
- Adapters: ClawHub, MCP Registry implementations

Usage:
    from modules.registries import SkillRegistryFactory

    # Get adapter for a registry
    adapter = SkillRegistryFactory.get_adapter("clawhub", db, ecosystem_id)

    # Search for skills
    results = await adapter.search("automation", limit=20)

    # Get full skill content
    skill = await adapter.get_skill("my-awesome-skill")
"""

from .base import BaseSkillRegistry
from .cache import RegistryCache
from .errors import (
    AdapterConfigurationError,
    AdapterNotFoundError,
    RegistryAuthenticationError,
    RegistryConnectionError,
    RegistryError,
    RegistryNotEnabledError,
    RegistryNotFoundError,
    RegistryRateLimitError,
    SkillAlreadyExistsError,
    SkillImportError,
    SkillNotFoundError,
    SkillParseError,
    SkillSyncError,
)
from .factory import SkillRegistryFactory
from .types import (
    ExternalSkillContent,
    ExternalSkillMetadata,
    RegistryConfig,
    RegistryHealthResult,
    RegistryHealthStatus,
    RegistrySearchResult,
    SkillDiffResult,
    SkillImportResult,
    SkillSyncResult,
    SyncPolicy,
)

__all__ = [
    # Factory
    "SkillRegistryFactory",
    # Base classes
    "BaseSkillRegistry",
    "RegistryCache",
    # Types
    "ExternalSkillContent",
    "ExternalSkillMetadata",
    "RegistryConfig",
    "RegistryHealthResult",
    "RegistryHealthStatus",
    "RegistrySearchResult",
    "SkillDiffResult",
    "SkillImportResult",
    "SkillSyncResult",
    "SyncPolicy",
    # Errors
    "AdapterConfigurationError",
    "AdapterNotFoundError",
    "RegistryAuthenticationError",
    "RegistryConnectionError",
    "RegistryError",
    "RegistryNotEnabledError",
    "RegistryNotFoundError",
    "RegistryRateLimitError",
    "SkillAlreadyExistsError",
    "SkillImportError",
    "SkillNotFoundError",
    "SkillParseError",
    "SkillSyncError",
]
