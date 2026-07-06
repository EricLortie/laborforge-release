"""
Pydantic schemas for External Skills API.

Provides request/response models for external skill registries including
search, preview, import, and sync operations.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, ConfigDict


# =============================================================================
# REGISTRY SCHEMAS
# =============================================================================


class RegistryResponse(BaseModel):
    """Registry information."""
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    adapter_type: str
    base_url: str
    rate_limit_rpm: int = 60
    cache_ttl_seconds: int = 3600
    ecosystem_id: Optional[int] = None
    is_system: bool = False
    is_enabled: bool = True
    health_status: str = "unknown"
    last_health_check: Optional[datetime] = None
    health_message: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class RegistryListResponse(BaseModel):
    """List of registries."""
    registries: List[RegistryResponse]
    total: int


class RegistryCreateRequest(BaseModel):
    """Request to create a new skill registry."""
    slug: str = Field(..., description="Unique identifier for the registry")
    name: str = Field(..., description="Display name")
    description: Optional[str] = Field(None, description="Registry description")
    adapter_type: str = Field(
        ...,
        description="Adapter type: clawhub, mcp_registry, or generic_http",
    )
    base_url: str = Field(..., description="Base URL for the registry API")
    api_key_secret: Optional[str] = Field(
        None,
        description="Secret reference for API key (stored in secrets provider)",
    )
    rate_limit_rpm: int = Field(60, description="Rate limit in requests per minute")
    cache_ttl_seconds: int = Field(3600, description="Cache TTL in seconds")
    is_system: bool = Field(
        False,
        description="If true, available to all ecosystems (superuser only)",
    )
    is_enabled: bool = Field(True, description="Whether the registry is enabled")


class RegistryUpdateRequest(BaseModel):
    """Request to update a skill registry."""
    name: Optional[str] = None
    description: Optional[str] = None
    base_url: Optional[str] = None
    api_key_secret: Optional[str] = None
    rate_limit_rpm: Optional[int] = None
    cache_ttl_seconds: Optional[int] = None
    is_enabled: Optional[bool] = None


class RegistryHealthResponse(BaseModel):
    """Registry health check result."""
    registry_slug: str
    status: str  # unknown, healthy, degraded, down
    message: Optional[str] = None
    latency_ms: Optional[float] = None
    last_successful_fetch: Optional[datetime] = None
    error: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)


# =============================================================================
# EXTERNAL SKILL SCHEMAS
# =============================================================================


class ExternalSkillMetadataResponse(BaseModel):
    """Lightweight metadata for an external skill."""
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    registry_slug: str
    source_url: Optional[str] = None
    stars: int = 0
    downloads: int = 0
    forks: int = 0
    verified: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ExternalSkillSearchResponse(BaseModel):
    """Search results from an external registry."""
    skills: List[ExternalSkillMetadataResponse]
    total_count: int
    offset: int = 0
    limit: int = 20
    query: str
    category: Optional[str] = None
    registry_slug: str
    has_more: bool = False


class ExternalSkillPreviewResponse(BaseModel):
    """Full preview of an external skill."""
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    prompt_template: str
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_format: Optional[str] = None
    required_tools: List[str] = Field(default_factory=list)
    required_capabilities: List[str] = Field(default_factory=list)
    required_bins: List[str] = Field(default_factory=list)
    required_env: List[str] = Field(default_factory=list)
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = None
    attribution_text: Optional[str] = None
    source_url: Optional[str] = None
    registry_slug: str
    checksum: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ExternalSkillCategoriesResponse(BaseModel):
    """Categories from an external registry."""
    categories: List[str]
    registry_slug: str


# =============================================================================
# IMPORT SCHEMAS
# =============================================================================


class ExternalSkillImportRequest(BaseModel):
    """Request to import an external skill."""
    skill_slug: str = Field(..., description="Skill identifier in the registry")
    visibility: str = Field(
        default="ecosystem",
        description="Visibility of imported skill: ecosystem, system, or public",
    )
    sync_policy: str = Field(
        default="manual",
        description="Sync policy: manual, daily, or on_access",
    )
    local_slug: Optional[str] = Field(
        None,
        description="Custom local slug (optional, defaults to source slug)",
    )


class ExternalSkillImportResponse(BaseModel):
    """Result of skill import."""
    success: bool
    skill_id: Optional[int] = None
    skill_slug: Optional[str] = None
    error: Optional[str] = None
    registry_slug: str
    source_slug: str
    source_version: Optional[str] = None
    source_checksum: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)


# =============================================================================
# SYNC SCHEMAS
# =============================================================================


class SkillSyncResponse(BaseModel):
    """Result of skill sync operation."""
    success: bool
    skill_id: int
    error: Optional[str] = None
    was_updated: bool = False
    previous_version: Optional[str] = None
    new_version: Optional[str] = None
    previous_checksum: Optional[str] = None
    new_checksum: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class SkillDiffResponse(BaseModel):
    """Difference between local and external skill."""
    skill_id: int
    registry_slug: str
    source_slug: str
    has_differences: bool = False
    local_version: Optional[str] = None
    remote_version: Optional[str] = None
    local_checksum: Optional[str] = None
    remote_checksum: Optional[str] = None
    changed_fields: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    error: Optional[str] = None


# =============================================================================
# IMPORTED SKILLS SCHEMAS
# =============================================================================


class ImportedSkillResponse(BaseModel):
    """Information about an imported skill."""
    id: int
    slug: str
    name: str
    source_registry: str
    source_slug: str
    source_version: Optional[str] = None
    sync_policy: str
    last_synced_at: Optional[datetime] = None
    is_active: bool


class ImportedSkillsListResponse(BaseModel):
    """List of imported skills."""
    skills: List[ImportedSkillResponse]
    total: int


# =============================================================================
# UNIFIED SEARCH SCHEMAS
# =============================================================================


class UnifiedSkillResult(BaseModel):
    """A skill from any source (local or external registry)."""
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    author: Optional[str] = None
    version: Optional[str] = None
    tags: List[str] = Field(default_factory=list)

    # Source information
    source: str = Field(
        ...,
        description="Source of the skill: 'local', 'clawhub', 'mcp-registry', etc.",
    )
    source_url: Optional[str] = None

    # Local skill fields (when source='local')
    id: Optional[int] = Field(None, description="Local skill ID (if imported)")
    is_imported: bool = Field(
        False,
        description="True if this is an imported skill (source != 'local' but exists locally)",
    )

    # External skill fields (when source != 'local')
    registry_slug: Optional[str] = None
    stars: int = 0
    downloads: int = 0
    verified: bool = False


class UnifiedSearchResponse(BaseModel):
    """
    Unified search results across local and external registries.

    Results are grouped by source for easy filtering.
    """
    results: List[UnifiedSkillResult]
    total_count: int
    query: str
    category: Optional[str] = None

    # Breakdown by source
    local_count: int = 0
    external_counts: Dict[str, int] = Field(
        default_factory=dict,
        description="Count of results per external registry",
    )

    # Search metadata
    registries_searched: List[str] = Field(
        default_factory=list,
        description="List of registries that were searched",
    )
    errors: Dict[str, str] = Field(
        default_factory=dict,
        description="Any errors encountered during search, keyed by registry slug",
    )
