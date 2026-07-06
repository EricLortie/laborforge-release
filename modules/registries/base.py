"""
Base class for external skill registry adapters.

Defines the interface that all registry adapters must implement
for fetching, searching, and transforming skills from external sources.
"""
import hashlib
import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from .types import (
    ExternalSkillContent,
    ExternalSkillMetadata,
    RegistryConfig,
    RegistryHealthResult,
    RegistryHealthStatus,
    RegistrySearchResult,
)

logger = logging.getLogger(__name__)


class BaseSkillRegistry(ABC):
    """
    Abstract base class for skill registry adapters.

    Each adapter implements fetching skills from a specific registry type
    (ClawHub, MCP Registry, etc.) and transforming them to a common format.
    """

    def __init__(self, config: RegistryConfig):
        """
        Initialize the registry adapter.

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
    ) -> RegistrySearchResult:
        """
        Search for skills in the registry.

        Args:
            query: Search query string.
            category: Optional category filter.
            tags: Optional tag filters.
            limit: Maximum number of results.
            offset: Offset for pagination.

        Returns:
            RegistrySearchResult with matching skills.
        """
        pass

    @abstractmethod
    async def get_skill(self, skill_slug: str) -> Optional[ExternalSkillContent]:
        """
        Fetch full content for a specific skill.

        Args:
            skill_slug: The unique identifier of the skill in this registry.

        Returns:
            ExternalSkillContent with full skill data, or None if not found.
        """
        pass

    @abstractmethod
    async def list_categories(self) -> List[str]:
        """
        List available skill categories in the registry.

        Returns:
            List of category names.
        """
        pass

    async def get_skill_metadata(self, skill_slug: str) -> Optional[ExternalSkillMetadata]:
        """
        Fetch lightweight metadata for a skill.

        Default implementation fetches full content and extracts metadata.
        Adapters may override for efficiency.

        Args:
            skill_slug: The unique identifier of the skill.

        Returns:
            ExternalSkillMetadata or None if not found.
        """
        content = await self.get_skill(skill_slug)
        if not content:
            return None

        return ExternalSkillMetadata(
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
            created_at=content.created_at,
            updated_at=content.updated_at,
        )

    def compute_checksum(self, content: ExternalSkillContent) -> str:
        """
        Compute a SHA-256 checksum for skill content.

        Used to detect changes when syncing imported skills.
        The checksum is computed from canonical fields only.

        Args:
            content: The skill content to checksum.

        Returns:
            Hex-encoded SHA-256 hash string.
        """
        canonical_data = {
            "slug": content.slug,
            "name": content.name,
            "description": content.description,
            "prompt_template": content.prompt_template,
            "input_schema": content.input_schema,
            "output_format": content.output_format,
            "required_tools": sorted(content.required_tools),
            "required_capabilities": sorted(content.required_capabilities),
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
