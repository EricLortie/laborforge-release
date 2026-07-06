"""
Base class for external job registry adapters.

Defines the interface that all job registry adapters must implement
for fetching, searching, and transforming jobs from external sources.
"""
import hashlib
import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from .job_types import (
    ExternalJobContent,
    ExternalJobMetadata,
    JobInstallPreview,
    JobRegistryConfig,
    JobSearchResult,
)
from .types import RegistryHealthResult, RegistryHealthStatus

logger = logging.getLogger(__name__)


class BaseJobRegistry(ABC):
    """
    Abstract base class for job registry adapters.

    Each adapter implements fetching jobs from a specific registry type
    (ClawHub Jobs, Job Store, etc.) and transforming them to a common format.
    """

    def __init__(self, config: JobRegistryConfig):
        """
        Initialize the job registry adapter.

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
        limit: int = 20,
        offset: int = 0,
    ) -> JobSearchResult:
        """
        Search for jobs in the registry.

        Args:
            query: Search query string.
            category: Optional category filter.
            tags: Optional tag filters.
            limit: Maximum number of results.
            offset: Offset for pagination.

        Returns:
            JobSearchResult with matching jobs.
        """
        pass

    @abstractmethod
    async def get_job(self, job_slug: str) -> Optional[ExternalJobContent]:
        """
        Fetch full content for a specific job.

        Args:
            job_slug: The unique identifier of the job in this registry.

        Returns:
            ExternalJobContent with full job data, or None if not found.
        """
        pass

    @abstractmethod
    async def list_categories(self) -> List[str]:
        """
        List available job categories in the registry.

        Returns:
            List of category names.
        """
        pass

    async def get_job_metadata(self, job_slug: str) -> Optional[ExternalJobMetadata]:
        """
        Fetch lightweight metadata for a job.

        Default implementation fetches full content and extracts metadata.
        Adapters may override for efficiency.

        Args:
            job_slug: The unique identifier of the job.

        Returns:
            ExternalJobMetadata or None if not found.
        """
        content = await self.get_job(job_slug)
        if not content:
            return None

        # Count tools and MCP servers
        tool_count = len(content.tool_policy.get("always_include", []))
        mcp_requirements = content.mcp_requirements.get("requirements", [])
        mcp_server_count = len(mcp_requirements)

        return ExternalJobMetadata(
            slug=content.slug,
            display_name=content.display_name,
            description=content.description,
            category=content.category,
            author=content.author,
            version=content.version,
            license=content.license,
            tags=content.tags,
            visibility=content.visibility,
            assignability=content.assignability,
            registry_slug=self.slug,
            source_url=content.source_url,
            tool_count=tool_count,
            mcp_server_count=mcp_server_count,
            has_scheduled_tasks=len(content.scheduled_tasks) > 0,
            has_workflow_policy=bool(content.workflow_policy),
            created_at=content.created_at,
            updated_at=content.updated_at,
        )

    async def preview_install(
        self,
        job_slug: str,
        ecosystem_id: int,
        db_session: Any = None,
    ) -> Optional[JobInstallPreview]:
        """
        Generate a preview of what would happen when installing a job.

        This checks MCP requirements against the target ecosystem
        and reports any missing servers.

        Args:
            job_slug: The job to preview.
            ecosystem_id: Target ecosystem for installation.
            db_session: Optional database session for MCP validation.

        Returns:
            JobInstallPreview with installation analysis, or None if job not found.
        """
        content = await self.get_job(job_slug)
        if not content:
            return None

        # Extract required MCP servers
        mcp_requirements = content.mcp_requirements.get("requirements", [])
        required_servers = []
        for req in mcp_requirements:
            if req.get("selectorType") == "mcp_definition":
                server_name = req.get("definitionName", "")
                if server_name:
                    required_servers.append(server_name)

        # Check which servers are missing (requires db_session)
        missing_servers = []
        can_install = True
        if db_session and required_servers:
            # Import here to avoid circular imports
            from modules.yaml_seeder import validate_required_mcp_surfaces

            missing = validate_required_mcp_surfaces(
                db_session,
                ecosystem_id=ecosystem_id,
                mcp_requirements=content.mcp_requirements,
            )
            missing_servers = missing
            can_install = len(missing) == 0

        # Extract tool policy
        included_tools = content.tool_policy.get("always_include", [])
        excluded_tools = content.tool_policy.get("always_exclude", [])

        # Generate warnings
        warnings = []
        if missing_servers:
            warnings.append(
                f"Missing MCP servers: {', '.join(missing_servers)}. "
                "Install will be blocked until servers are configured."
            )

        return JobInstallPreview(
            job_slug=content.slug,
            display_name=content.display_name,
            description=content.description,
            category=content.category,
            version=content.version,
            required_mcp_servers=required_servers,
            missing_mcp_servers=missing_servers,
            can_install=can_install,
            included_tools=included_tools,
            excluded_tools=excluded_tools,
            scheduled_tasks=content.scheduled_tasks,
            warnings=warnings,
        )

    def compute_checksum(self, content: ExternalJobContent) -> str:
        """
        Compute a SHA-256 checksum for job content.

        Used to detect changes when syncing imported jobs.
        The checksum is computed from canonical fields only.

        Args:
            content: The job content to checksum.

        Returns:
            Hex-encoded SHA-256 hash string.
        """
        canonical_data = {
            "slug": content.slug,
            "display_name": content.display_name,
            "description": content.description,
            "category": content.category,
            "visibility": content.visibility,
            "assignability": content.assignability,
            "mcp_requirements": content.mcp_requirements,
            "tool_policy": content.tool_policy,
            "workflow_policy": content.workflow_policy,
            "scheduled_tasks": content.scheduled_tasks,
            "version": content.version,
        }

        canonical_json = json.dumps(canonical_data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    def _make_healthy_result(
        self, latency_ms: float, details: Dict[str, Any] = None
    ) -> RegistryHealthResult:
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
