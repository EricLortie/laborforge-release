"""
Skill Registry Factory

Factory for creating skill registry adapter instances with caching.
Follows the same pattern as SecretsProviderFactory.

Registry Resolution:
1. Look up registry by slug from SkillRegistry table
2. Create appropriate adapter based on adapter_type
3. Cache adapter instances for reuse
"""

import logging
from typing import Any, Dict, List, Optional, Type

from sqlalchemy.orm import Session

from .base import BaseSkillRegistry
from .cache import RegistryCache
from .errors import AdapterNotFoundError, RegistryNotEnabledError, RegistryNotFoundError
from .types import RegistryConfig, RegistryHealthResult

logger = logging.getLogger(__name__)


class SkillRegistryFactory:
    """
    Factory for creating skill registry adapter instances.

    Supports multiple registry types:
    - clawhub: ClawHub/OpenClaw community repository
    - mcp_registry: MCP Registry for MCP tool definitions

    Usage:
        # Get adapter for a registry
        adapter = SkillRegistryFactory.get_adapter("clawhub", db, ecosystem_id)

        # List available registries
        registries = SkillRegistryFactory.list_available_registries(db, ecosystem_id)

        # Check registry health
        health = await SkillRegistryFactory.check_health("clawhub", db, ecosystem_id)
    """

    # Registry of available adapter types
    _adapters: Dict[str, Type[BaseSkillRegistry]] = {}

    # Cached adapter instances: {(registry_slug, ecosystem_id): adapter}
    _instance_cache: Dict[tuple, BaseSkillRegistry] = {}

    # Cache objects for each registry
    _cache_instances: Dict[str, RegistryCache] = {}

    @classmethod
    def register_adapter(cls, adapter_type: str, adapter_class: Type[BaseSkillRegistry]) -> None:
        """
        Register a skill registry adapter implementation.

        Args:
            adapter_type: Adapter type identifier (e.g., "clawhub", "mcp_registry")
            adapter_class: Adapter class implementing BaseSkillRegistry
        """
        cls._adapters[adapter_type] = adapter_class
        logger.debug(f"Registered skill registry adapter: {adapter_type}")

    @classmethod
    def _ensure_adapters_registered(cls) -> None:
        """Ensure default adapters are registered with graceful import fallbacks."""
        # ClawHub adapter
        if "clawhub" not in cls._adapters:
            try:
                from .adapters.clawhub import ClawHubAdapter

                cls.register_adapter("clawhub", ClawHubAdapter)
            except ImportError as e:
                logger.debug(f"ClawHub adapter not available: {e}")

        # MCP Registry adapter
        if "mcp_registry" not in cls._adapters:
            try:
                from .adapters.mcp_registry import MCPRegistryAdapter

                cls.register_adapter("mcp_registry", MCPRegistryAdapter)
            except ImportError as e:
                logger.debug(f"MCP Registry adapter not available: {e}")

    @classmethod
    def _get_registry_config(
        cls, registry_slug: str, db: Session, ecosystem_id: Optional[int] = None
    ) -> RegistryConfig:
        """
        Get registry configuration from database.

        Args:
            registry_slug: Registry identifier
            db: Database session
            ecosystem_id: Optional ecosystem filter

        Returns:
            RegistryConfig for the registry

        Raises:
            RegistryNotFoundError: If registry not found
            RegistryNotEnabledError: If registry is disabled
        """
        from modules.models import SkillRegistry

        # Build query - system registries are available to all ecosystems
        query = db.query(SkillRegistry).filter(SkillRegistry.slug == registry_slug)

        if ecosystem_id is not None:
            query = query.filter(
                (SkillRegistry.ecosystem_id == ecosystem_id)
                | (SkillRegistry.is_system == True)  # noqa: E712
            )
        else:
            # If no ecosystem specified, only return system registries
            query = query.filter(SkillRegistry.is_system == True)  # noqa: E712

        registry = query.first()

        if not registry:
            raise RegistryNotFoundError(registry_slug)

        if not registry.is_enabled:
            raise RegistryNotEnabledError(registry_slug)

        # Resolve API key if specified
        api_key = None
        if registry.api_key_secret:
            api_key = cls._resolve_api_key(registry.api_key_secret, db, ecosystem_id)

        return RegistryConfig(
            slug=registry.slug,
            name=registry.name,
            adapter_type=registry.adapter_type,
            base_url=registry.base_url,
            api_key=api_key,
            rate_limit_rpm=registry.rate_limit_rpm or 60,
            cache_ttl_seconds=registry.cache_ttl_seconds or 3600,
            ecosystem_id=ecosystem_id or registry.ecosystem_id,
            is_system=registry.is_system,
        )

    @classmethod
    def _resolve_api_key(
        cls, secret_ref: str, db: Session, ecosystem_id: Optional[int]
    ) -> Optional[str]:
        """
        Resolve API key from secrets provider.

        Args:
            secret_ref: Secret reference (e.g., "clawhub_api_key")
            db: Database session
            ecosystem_id: Ecosystem ID for secrets resolution

        Returns:
            API key value or None
        """
        try:
            from modules.providers.secrets.factory import SecretsProviderFactory

            provider = SecretsProviderFactory.get_provider(
                ecosystem_id=ecosystem_id or 1, db=db
            )
            return provider.get_secret(secret_ref)
        except Exception as e:
            logger.warning(f"Failed to resolve API key '{secret_ref}': {e}")
            return None

    @classmethod
    def get_adapter(
        cls,
        registry_slug: str,
        db: Session,
        ecosystem_id: Optional[int] = None,
        force_refresh: bool = False,
    ) -> BaseSkillRegistry:
        """
        Get a skill registry adapter instance.

        Args:
            registry_slug: Registry identifier (e.g., "clawhub")
            db: Database session
            ecosystem_id: Ecosystem ID for multi-tenancy
            force_refresh: If True, create new instance ignoring cache

        Returns:
            BaseSkillRegistry adapter instance

        Raises:
            RegistryNotFoundError: If registry not configured
            RegistryNotEnabledError: If registry is disabled
            AdapterNotFoundError: If adapter type not implemented
        """
        cls._ensure_adapters_registered()

        cache_key = (registry_slug, ecosystem_id)

        # Check cache
        if not force_refresh and cache_key in cls._instance_cache:
            return cls._instance_cache[cache_key]

        # Get configuration
        config = cls._get_registry_config(registry_slug, db, ecosystem_id)

        # Check adapter availability
        if config.adapter_type not in cls._adapters:
            raise AdapterNotFoundError(config.adapter_type)

        # Create adapter
        adapter_class = cls._adapters[config.adapter_type]
        adapter = adapter_class(config)

        # Cache instance
        cls._instance_cache[cache_key] = adapter

        logger.info(
            f"Created skill registry adapter: {registry_slug} "
            f"(type={config.adapter_type}, ecosystem={ecosystem_id})"
        )

        return adapter

    @classmethod
    def get_cache(cls, registry_slug: str, default_ttl: int = 3600) -> RegistryCache:
        """
        Get cache instance for a registry.

        Args:
            registry_slug: Registry identifier
            default_ttl: Default cache TTL in seconds

        Returns:
            RegistryCache instance
        """
        if registry_slug not in cls._cache_instances:
            cls._cache_instances[registry_slug] = RegistryCache(registry_slug, default_ttl)
        return cls._cache_instances[registry_slug]

    @classmethod
    def list_available_registries(
        cls, db: Session, ecosystem_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        List available skill registries for an ecosystem.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID

        Returns:
            List of registry info dictionaries
        """
        from modules.models import SkillRegistry

        query = db.query(SkillRegistry).filter(SkillRegistry.is_enabled == True)  # noqa: E712

        if ecosystem_id is not None:
            query = query.filter(
                (SkillRegistry.ecosystem_id == ecosystem_id)
                | (SkillRegistry.is_system == True)  # noqa: E712
            )
        else:
            query = query.filter(SkillRegistry.is_system == True)  # noqa: E712

        registries = query.order_by(SkillRegistry.name).all()

        return [reg.to_dict() for reg in registries]

    @classmethod
    async def check_health(
        cls, registry_slug: str, db: Session, ecosystem_id: Optional[int] = None
    ) -> RegistryHealthResult:
        """
        Check health of a registry.

        Args:
            registry_slug: Registry identifier
            db: Database session
            ecosystem_id: Ecosystem ID

        Returns:
            RegistryHealthResult with status and details
        """
        from datetime import datetime, timezone

        from modules.models import SkillRegistry

        try:
            adapter = cls.get_adapter(registry_slug, db, ecosystem_id)
            result = await adapter.health_check()

            # Update health status in database
            registry = (
                db.query(SkillRegistry)
                .filter(SkillRegistry.slug == registry_slug)
                .first()
            )
            if registry:
                registry.health_status = result.status.value
                registry.last_health_check = datetime.now(timezone.utc)
                registry.health_message = result.message or result.error
                db.commit()

            return result

        except Exception as e:
            logger.error(f"Health check failed for registry '{registry_slug}': {e}")
            from .types import RegistryHealthStatus

            return RegistryHealthResult(
                registry_slug=registry_slug,
                status=RegistryHealthStatus.DOWN,
                error=str(e),
                message=f"Health check failed: {e}",
            )

    @classmethod
    def clear_cache(cls, registry_slug: Optional[str] = None) -> None:
        """
        Clear cached adapter instances.

        Args:
            registry_slug: If provided, only clear cache for this registry.
                          If None, clear entire cache.
        """
        if registry_slug is not None:
            keys_to_remove = [
                key for key in cls._instance_cache if key[0] == registry_slug
            ]
            for key in keys_to_remove:
                del cls._instance_cache[key]
            logger.info(f"Cleared skill registry adapter cache for: {registry_slug}")
        else:
            cls._instance_cache.clear()
            logger.info("Cleared all skill registry adapter caches")

    @classmethod
    def list_adapter_types(cls) -> Dict[str, bool]:
        """
        List available adapter types and their registration status.

        Returns:
            Dictionary mapping adapter types to availability status
        """
        cls._ensure_adapters_registered()

        return {
            "clawhub": "clawhub" in cls._adapters,
            "mcp_registry": "mcp_registry" in cls._adapters,
        }
