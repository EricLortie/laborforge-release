"""
Type definitions for external skill registries.

Defines data structures for skill metadata, content, and search results
that are shared across all registry adapters.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class SyncPolicy(str, Enum):
    """Sync policy for imported skills."""
    MANUAL = "manual"  # Only sync on explicit user action
    DAILY = "daily"  # Sync once per day via Celery task
    ON_ACCESS = "on_access"  # Check for updates when skill is accessed


class RegistryHealthStatus(str, Enum):
    """Health status for registry connections."""
    UNKNOWN = "unknown"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    DOWN = "down"


@dataclass
class RegistryConfig:
    """Configuration for a skill registry adapter."""
    slug: str
    name: str
    adapter_type: str
    base_url: str
    api_key: Optional[str] = None
    rate_limit_rpm: int = 60
    cache_ttl_seconds: int = 3600
    ecosystem_id: Optional[int] = None
    is_system: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExternalSkillMetadata:
    """
    Lightweight metadata for a skill from an external registry.

    Used in search results and listings without fetching full content.
    """
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = field(default_factory=list)

    # Registry source info
    registry_slug: str = ""
    source_url: Optional[str] = None

    # Popularity/quality signals
    stars: int = 0
    downloads: int = 0
    forks: int = 0
    verified: bool = False

    # Timestamps
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class ExternalSkillContent:
    """
    Full content of a skill from an external registry.

    Contains all data needed to import the skill locally.
    """
    # Identity
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None

    # The actual skill content
    prompt_template: str = ""
    input_schema: Dict[str, Any] = field(default_factory=dict)
    output_format: Optional[str] = None

    # Dependencies
    required_tools: List[str] = field(default_factory=list)
    required_capabilities: List[str] = field(default_factory=list)
    required_bins: List[str] = field(default_factory=list)  # System binaries
    required_env: List[str] = field(default_factory=list)  # Environment variables

    # Metadata
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    icon: Optional[str] = None

    # Attribution
    attribution_text: Optional[str] = None
    source_url: Optional[str] = None

    # Registry info
    registry_slug: str = ""
    checksum: Optional[str] = None  # SHA-256 of canonical content

    # Raw content (for adapter-specific extensions)
    raw_content: Optional[str] = None
    raw_metadata: Dict[str, Any] = field(default_factory=dict)

    # Timestamps
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class RegistrySearchResult:
    """Result from searching an external registry."""
    skills: List[ExternalSkillMetadata]
    total_count: int
    offset: int = 0
    limit: int = 20
    query: str = ""
    category: Optional[str] = None
    registry_slug: str = ""

    # Cursor-based pagination (used by MCP Registry)
    next_cursor: Optional[str] = None

    @property
    def has_more(self) -> bool:
        """Check if there are more results to fetch."""
        # Support both offset-based and cursor-based pagination
        if self.next_cursor:
            return True
        return self.offset + len(self.skills) < self.total_count


@dataclass
class RegistryHealthResult:
    """Result from a registry health check."""
    registry_slug: str
    status: RegistryHealthStatus
    message: Optional[str] = None
    latency_ms: Optional[float] = None
    last_successful_fetch: Optional[datetime] = None
    error: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SkillImportResult:
    """Result from importing a skill from an external registry."""
    success: bool
    skill_id: Optional[int] = None
    skill_slug: Optional[str] = None
    error: Optional[str] = None

    # Import details
    registry_slug: str = ""
    source_slug: str = ""
    source_version: Optional[str] = None
    source_checksum: Optional[str] = None

    # Warnings (e.g., missing dependencies)
    warnings: List[str] = field(default_factory=list)


@dataclass
class SkillSyncResult:
    """Result from syncing an imported skill with its source."""
    success: bool
    skill_id: int
    error: Optional[str] = None

    # Sync status
    was_updated: bool = False
    previous_version: Optional[str] = None
    new_version: Optional[str] = None
    previous_checksum: Optional[str] = None
    new_checksum: Optional[str] = None

    # Changed fields
    changed_fields: List[str] = field(default_factory=list)

    # Warnings
    warnings: List[str] = field(default_factory=list)


@dataclass
class SkillDiffResult:
    """Result from comparing a skill with its external source."""
    skill_id: int
    registry_slug: str
    source_slug: str

    # Diff status
    has_differences: bool = False
    local_version: Optional[str] = None
    remote_version: Optional[str] = None
    local_checksum: Optional[str] = None
    remote_checksum: Optional[str] = None

    # Field-level diffs
    changed_fields: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # {field: {local, remote}}

    # Error if source is unavailable
    error: Optional[str] = None
