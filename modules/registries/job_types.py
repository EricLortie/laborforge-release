"""
Type definitions for external job registries.

Defines data structures for job metadata, content, and search results
that are shared across all job registry adapters.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional


class JobSyncPolicy(str, Enum):
    """Sync policy for imported jobs."""
    MANUAL = "manual"  # Only sync on explicit user action
    DAILY = "daily"  # Sync once per day via Celery task
    ON_ACCESS = "on_access"  # Check for updates when job is accessed


class JobVisibility(str, Enum):
    """Visibility level for jobs."""
    ECOSYSTEM_ONLY = "ecosystem_only"  # Only visible within owner ecosystem
    SYSTEM = "system"  # Visible to all ecosystems
    PUBLIC = "public"  # Visible in public catalog
    SUPERUSER_ONLY = "superuser_only"  # Internal-only visibility


class JobAssignability(str, Enum):
    """Assignability rules for jobs."""
    ANY_AGENT = "any_agent"  # Assignable to any agent
    PLATFORM_AGENTS_ONLY = "platform_agents_only"  # Only for is_platform_agent agents
    NON_PLATFORM_ONLY = "non_platform_only"  # Only for non-platform (tenant) agents


@dataclass
class JobRegistryConfig:
    """Configuration for a job registry adapter."""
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
class ExternalJobMetadata:
    """
    Lightweight metadata for a job from an external registry.

    Used in search results and listings without fetching full content.
    """
    slug: str
    display_name: str
    description: Optional[str] = None
    category: Optional[str] = None
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = field(default_factory=list)

    # Visibility and assignability
    visibility: str = "system"
    assignability: str = "any_agent"

    # Registry source info
    registry_slug: str = ""
    source_url: Optional[str] = None

    # Popularity/quality signals
    stars: int = 0
    installs: int = 0
    forks: int = 0
    verified: bool = False

    # Capability summary
    tool_count: int = 0
    mcp_server_count: int = 0
    has_scheduled_tasks: bool = False
    has_workflow_policy: bool = False

    # Timestamps
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class ExternalJobContent:
    """
    Full content of a job from an external registry.

    Contains all data needed to import the job locally.
    """
    # Identity
    slug: str
    display_name: str
    description: Optional[str] = None
    category: Optional[str] = None

    # Visibility and access
    visibility: str = "system"
    assignability: str = "any_agent"
    owner_scope: str = "system"

    # MCP requirements (capability surface)
    mcp_requirements: Dict[str, Any] = field(default_factory=dict)

    # Tool policy (include/exclude patterns)
    tool_policy: Dict[str, Any] = field(default_factory=dict)

    # Workflow policy (allowed workflows/categories)
    workflow_policy: Dict[str, Any] = field(default_factory=dict)

    # Scheduled tasks (cron-based automation)
    scheduled_tasks: List[Dict[str, Any]] = field(default_factory=list)

    # Publishing state
    is_published: bool = False

    # Seed configuration (default installs/assignments)
    seed_installs: List[str] = field(default_factory=list)
    seed_assignments: List[Dict[str, str]] = field(default_factory=list)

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
class JobSearchResult:
    """Result from searching an external job registry."""
    jobs: List[ExternalJobMetadata]
    total_count: int
    offset: int = 0
    limit: int = 20
    query: str = ""
    category: Optional[str] = None
    registry_slug: str = ""

    # Cursor-based pagination
    next_cursor: Optional[str] = None

    @property
    def has_more(self) -> bool:
        """Check if there are more results to fetch."""
        if self.next_cursor:
            return True
        return self.offset + len(self.jobs) < self.total_count


@dataclass
class JobImportResult:
    """Result from importing a job from an external registry."""
    success: bool
    template_id: Optional[int] = None
    job_slug: Optional[str] = None
    error: Optional[str] = None

    # Import details
    registry_slug: str = ""
    source_slug: str = ""
    source_version: Optional[str] = None
    source_checksum: Optional[str] = None

    # Install/assignment results
    installs_created: int = 0
    assignments_created: int = 0
    installs_blocked: int = 0  # Blocked due to missing MCP requirements

    # Warnings (e.g., missing MCP servers)
    warnings: List[str] = field(default_factory=list)


@dataclass
class JobSyncResult:
    """Result from syncing an imported job with its source."""
    success: bool
    template_id: int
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
class JobDiffResult:
    """Result from comparing a job with its external source."""
    template_id: int
    registry_slug: str
    source_slug: str

    # Diff status
    has_differences: bool = False
    local_version: Optional[str] = None
    remote_version: Optional[str] = None
    local_checksum: Optional[str] = None
    remote_checksum: Optional[str] = None

    # Field-level diffs
    changed_fields: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    # Error if source is unavailable
    error: Optional[str] = None


@dataclass
class JobInstallPreview:
    """Preview information before installing a job."""
    job_slug: str
    display_name: str
    description: Optional[str] = None
    category: Optional[str] = None
    version: Optional[str] = None

    # MCP requirements analysis
    required_mcp_servers: List[str] = field(default_factory=list)
    missing_mcp_servers: List[str] = field(default_factory=list)
    can_install: bool = True

    # Tool policy summary
    included_tools: List[str] = field(default_factory=list)
    excluded_tools: List[str] = field(default_factory=list)

    # Scheduled tasks summary
    scheduled_tasks: List[Dict[str, Any]] = field(default_factory=list)

    # Warnings
    warnings: List[str] = field(default_factory=list)
