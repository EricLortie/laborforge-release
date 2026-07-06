"""
Base class for external workflow registry adapters.

Defines the interface that all workflow registry adapters must implement
for fetching, searching, and transforming workflows from external sources.
"""
import hashlib
import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from .types import RegistryHealthResult, RegistryHealthStatus
from .workflow_types import (
    ExternalWorkflowContent,
    ExternalWorkflowMetadata,
    WorkflowRegistryConfig,
    WorkflowRegistrySearchResult,
    WorkflowConversionResult,
)

logger = logging.getLogger(__name__)


class BaseWorkflowRegistry(ABC):
    """
    Abstract base class for workflow registry adapters.

    Each adapter implements fetching workflows from a specific registry type
    (LangGraph Hub, custom registry, etc.) and transforming them to LaborForge format.
    """

    def __init__(self, config: WorkflowRegistryConfig):
        """
        Initialize the workflow registry adapter.

        Args:
            config: Registry configuration including URL, credentials, and settings.
        """
        self.config = config
        self.slug = config.slug
        self.name = config.name
        self.base_url = config.base_url.rstrip("/")
        self.api_key = config.api_key
        self.rate_limit_rpm = config.rate_limit_rpm
        self.cache_ttl_seconds = config.cache_ttl_seconds

    @property
    def adapter_type(self) -> str:
        """Return the adapter type identifier."""
        return self.config.adapter_type

    @abstractmethod
    async def health_check(self) -> RegistryHealthResult:
        """
        Check the health of the registry connection.

        Returns:
            RegistryHealthResult with status, latency, and any errors.
        """
        pass

    @abstractmethod
    async def search(
        self,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        capabilities: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> WorkflowRegistrySearchResult:
        """
        Search for workflows in the registry.

        Args:
            query: Search query string.
            category: Optional category filter.
            tags: Optional tag filters.
            capabilities: Optional capability filters.
            limit: Maximum number of results.
            offset: Offset for pagination.

        Returns:
            WorkflowRegistrySearchResult with matching workflows.
        """
        pass

    @abstractmethod
    async def get_workflow(self, workflow_slug: str) -> Optional[ExternalWorkflowContent]:
        """
        Fetch full content for a specific workflow.

        Args:
            workflow_slug: The unique identifier of the workflow in this registry.

        Returns:
            ExternalWorkflowContent with full workflow data, or None if not found.
        """
        pass

    @abstractmethod
    async def list_categories(self) -> List[str]:
        """
        List available workflow categories in the registry.

        Returns:
            List of category names.
        """
        pass

    async def get_workflow_metadata(self, workflow_slug: str) -> Optional[ExternalWorkflowMetadata]:
        """
        Fetch lightweight metadata for a workflow.

        Default implementation fetches full content and extracts metadata.
        Adapters may override for efficiency.

        Args:
            workflow_slug: The unique identifier of the workflow.

        Returns:
            ExternalWorkflowMetadata or None if not found.
        """
        content = await self.get_workflow(workflow_slug)
        if not content:
            return None

        return ExternalWorkflowMetadata(
            slug=content.slug,
            name=content.name,
            description=content.description,
            category=content.category,
            author=content.author,
            version=content.version,
            license=content.license,
            tags=content.tags,
            registry_slug=self.slug,
            source_url=content.source_url,
            required_capabilities=content.required_capabilities,
            supported_providers=content.supported_providers,
            complexity_rating=content.complexity_rating,
            estimated_cost_per_run=content.estimated_cost_per_run,
            created_at=content.created_at,
            updated_at=content.updated_at,
        )

    def convert_to_laborforge_format(
        self,
        content: ExternalWorkflowContent
    ) -> WorkflowConversionResult:
        """
        Convert external workflow format to LaborForge ReactFlow/LangGraph format.

        Default implementation assumes content is already in compatible format.
        Adapters should override this for format-specific conversion.

        Args:
            content: External workflow content to convert.

        Returns:
            WorkflowConversionResult with converted definitions.
        """
        # Default: assume format is already compatible
        return WorkflowConversionResult(
            success=True,
            reactflow_definition=content.reactflow_definition,
            langgraph_definition=content.langgraph_definition,
        )

    def validate_node_compatibility(
        self,
        content: ExternalWorkflowContent,
        available_node_types: List[str]
    ) -> List[str]:
        """
        Check if the workflow uses node types available in this platform.

        Args:
            content: Workflow content to validate.
            available_node_types: List of node types available in LaborForge.

        Returns:
            List of missing/unsupported node types.
        """
        missing = []
        for node_type in content.required_node_types:
            if node_type not in available_node_types:
                missing.append(node_type)
        return missing

    def compute_checksum(self, content: ExternalWorkflowContent) -> str:
        """
        Compute a SHA-256 checksum for workflow content.

        Used to detect changes when syncing imported workflows.
        The checksum is computed from canonical fields only.

        Args:
            content: The workflow content to checksum.

        Returns:
            Hex-encoded SHA-256 hash string.
        """
        canonical_data = {
            "slug": content.slug,
            "name": content.name,
            "description": content.description,
            "reactflow_definition": content.reactflow_definition,
            "input_schema": content.input_schema,
            "output_schema": content.output_schema,
            "required_capabilities": sorted(content.required_capabilities),
            "required_node_types": sorted(content.required_node_types),
            "version": content.version,
        }

        canonical_json = json.dumps(canonical_data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    def _make_healthy_result(self, latency_ms: float, details: Dict[str, Any] = None) -> RegistryHealthResult:
        """Helper to create a healthy result."""
        return RegistryHealthResult(
            registry_slug=self.slug,
            status=RegistryHealthStatus.HEALTHY,
            latency_ms=latency_ms,
            details=details or {},
        )

    def _make_error_result(
        self,
        error: str,
        status: RegistryHealthStatus = RegistryHealthStatus.DOWN,
        details: Dict[str, Any] = None,
    ) -> RegistryHealthResult:
        """Helper to create an error result."""
        return RegistryHealthResult(
            registry_slug=self.slug,
            status=status,
            error=error,
            message=error,
            details=details or {},
        )

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__}(slug='{self.slug}', url='{self.base_url}')>"
