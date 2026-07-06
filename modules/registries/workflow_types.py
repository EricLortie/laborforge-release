"""
Type definitions for external workflow registries.

Defines data structures for workflow metadata, content, and search results
that are shared across all workflow registry adapters.
"""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from .types import SyncPolicy, RegistryHealthStatus, RegistryHealthResult


@dataclass
class WorkflowRegistryConfig:
    """Configuration for a workflow registry adapter."""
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
class ExternalWorkflowMetadata:
    """
    Lightweight metadata for a workflow from an external registry.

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

    # Workflow-specific metadata
    node_count: int = 0
    required_capabilities: List[str] = field(default_factory=list)
    supported_providers: List[str] = field(default_factory=list)
    complexity_rating: Optional[int] = None
    estimated_cost_per_run: Optional[float] = None

    # Popularity/quality signals
    stars: int = 0
    downloads: int = 0
    forks: int = 0
    verified: bool = False

    # Timestamps
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


@dataclass
class ExternalWorkflowContent:
    """
    Full content of a workflow from an external registry.

    Contains all data needed to import the workflow locally.
    """
    # Identity
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None

    # The actual workflow definitions
    reactflow_definition: Dict[str, Any] = field(default_factory=dict)
    langgraph_definition: Dict[str, Any] = field(default_factory=dict)
    input_schema: Dict[str, Any] = field(default_factory=dict)
    output_schema: Dict[str, Any] = field(default_factory=dict)

    # Workflow settings
    timeout_seconds: int = 3600
    max_retries: int = 3
    can_be_called_as_subworkflow: bool = True

    # Dependencies and capabilities
    required_capabilities: List[str] = field(default_factory=list)
    supported_providers: List[str] = field(default_factory=list)
    required_node_types: List[str] = field(default_factory=list)
    required_mcp_servers: List[str] = field(default_factory=list)

    # Metadata
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    complexity_rating: Optional[int] = None
    estimated_cost_per_run: Optional[float] = None
    preview_image_url: Optional[str] = None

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
class WorkflowRegistrySearchResult:
    """Result from searching an external workflow registry."""
    workflows: List[ExternalWorkflowMetadata]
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
        return self.offset + len(self.workflows) < self.total_count


@dataclass
class WorkflowImportResult:
    """Result from importing a workflow from an external registry."""
    success: bool
    workflow_id: Optional[int] = None
    workflow_slug: Optional[str] = None
    error: Optional[str] = None

    # Import details
    registry_slug: str = ""
    source_slug: str = ""
    source_version: Optional[str] = None
    source_checksum: Optional[str] = None

    # Warnings (e.g., missing node types)
    warnings: List[str] = field(default_factory=list)

    # Missing dependencies
    missing_node_types: List[str] = field(default_factory=list)
    missing_mcp_servers: List[str] = field(default_factory=list)


@dataclass
class WorkflowSyncResult:
    """Result from syncing an imported workflow with its source."""
    success: bool
    workflow_id: int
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
class WorkflowConversionResult:
    """Result from converting an external workflow format to LaborForge format."""
    success: bool
    reactflow_definition: Optional[Dict[str, Any]] = None
    langgraph_definition: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

    # Conversion warnings
    warnings: List[str] = field(default_factory=list)

    # Unsupported elements
    unsupported_nodes: List[str] = field(default_factory=list)
    unsupported_features: List[str] = field(default_factory=list)
