"""
VM Provider Factory.

Creates and caches VM provider instances per (provider_id, ecosystem_id) tuple.
Follows the same factory pattern as other LaborForge providers.
"""

from typing import Any, Dict, List, Optional, Type
import logging

from modules.providers.vm_provisioning.base import BaseVMProvider

logger = logging.getLogger(__name__)

# Global registry of provider classes
_PROVIDER_REGISTRY: Dict[str, Type[BaseVMProvider]] = {}

# Cache of provider instances per (provider_id, ecosystem_id)
_PROVIDER_CACHE: Dict[tuple, BaseVMProvider] = {}


def register_provider(provider_class: Type[BaseVMProvider]) -> Type[BaseVMProvider]:
    """
    Decorator to register a VM provider class.

    Usage:
        @register_provider
        class DockerVMProvider(BaseVMProvider):
            PROVIDER_ID = "docker"
            ...
    """
    provider_id = provider_class.PROVIDER_ID
    _PROVIDER_REGISTRY[provider_id] = provider_class
    logger.info(f"Registered VM provider: {provider_id} ({provider_class.DISPLAY_NAME})")
    return provider_class


def get_available_providers() -> Dict[str, Dict[str, Any]]:
    """
    Get information about all available providers.

    Returns:
        Dict mapping provider_id to provider info
    """
    _load_providers()

    return {
        provider_id: {
            "provider_id": provider_id,
            "display_name": provider_class.DISPLAY_NAME,
            "supports_gpu": provider_class.SUPPORTS_GPU,
            "supports_snapshots": provider_class.SUPPORTS_SNAPSHOTS,
        }
        for provider_id, provider_class in _PROVIDER_REGISTRY.items()
    }


class VMProviderFactory:
    """
    Factory for creating and caching VM provider instances.

    Providers are cached per (provider_id, ecosystem_id) for efficiency.
    """

    @classmethod
    def get_provider(
        cls,
        provider_id: str,
        ecosystem_id: int = 1,
        config: Optional[Dict[str, Any]] = None,
        force_new: bool = False,
    ) -> BaseVMProvider:
        """
        Get or create a provider instance.

        Args:
            provider_id: Provider identifier (docker, gcp, aws)
            ecosystem_id: Ecosystem for multi-tenant isolation
            config: Optional provider-specific configuration
            force_new: Force creating a new instance (bypass cache)

        Returns:
            Provider instance

        Raises:
            ValueError: If provider_id is not registered
        """
        cache_key = (provider_id, ecosystem_id)

        # Return cached instance if available and not forcing new
        if not force_new and cache_key in _PROVIDER_CACHE:
            return _PROVIDER_CACHE[cache_key]

        # Ensure providers are loaded
        _load_providers()

        # Check if provider exists
        if provider_id not in _PROVIDER_REGISTRY:
            available = list(_PROVIDER_REGISTRY.keys())
            raise ValueError(
                f"Unknown VM provider: {provider_id}. Available: {available}"
            )

        # Create new instance
        provider_class = _PROVIDER_REGISTRY[provider_id]
        instance = provider_class(ecosystem_id, config)

        # Cache it
        _PROVIDER_CACHE[cache_key] = instance

        logger.debug(
            f"Created VM provider instance: {provider_id} for ecosystem {ecosystem_id}"
        )
        return instance

    @classmethod
    def get_provider_class(cls, provider_id: str) -> Optional[Type[BaseVMProvider]]:
        """Get a provider class without instantiating."""
        _load_providers()
        return _PROVIDER_REGISTRY.get(provider_id)

    @classmethod
    def list_providers(cls) -> List[str]:
        """List all registered provider IDs."""
        _load_providers()
        return list(_PROVIDER_REGISTRY.keys())

    @classmethod
    def clear_cache(cls, ecosystem_id: Optional[int] = None) -> int:
        """
        Clear provider cache.

        Args:
            ecosystem_id: If provided, only clear for this ecosystem

        Returns:
            Number of instances cleared
        """
        global _PROVIDER_CACHE

        if ecosystem_id is None:
            count = len(_PROVIDER_CACHE)
            _PROVIDER_CACHE = {}
            logger.info(f"Cleared all VM provider cache ({count} instances)")
            return count

        keys_to_remove = [
            key for key in _PROVIDER_CACHE if key[1] == ecosystem_id
        ]
        for key in keys_to_remove:
            del _PROVIDER_CACHE[key]

        logger.info(
            f"Cleared VM provider cache for ecosystem {ecosystem_id} ({len(keys_to_remove)} instances)"
        )
        return len(keys_to_remove)

    @classmethod
    def is_provider_available(cls, provider_id: str) -> bool:
        """Check if a provider is registered."""
        _load_providers()
        return provider_id in _PROVIDER_REGISTRY


def _load_providers() -> None:
    """
    Load all provider modules to trigger registration.

    This imports provider modules which use @register_provider decorator.
    """
    if _PROVIDER_REGISTRY:
        # Already loaded
        return

    # Import provider modules to trigger @register_provider
    try:
        from modules.providers.vm_provisioning.providers import docker
        logger.debug("Loaded Docker VM provider")
    except ImportError as e:
        logger.warning(f"Could not load Docker VM provider: {e}")

    try:
        from modules.providers.vm_provisioning.providers import local
        logger.debug("Loaded Local VM provider")
    except ImportError as e:
        logger.debug(f"Local VM provider not available: {e}")

    # Cloud providers - optional, may not have dependencies installed
    try:
        from modules.providers.vm_provisioning.providers import gcp
        logger.debug("Loaded GCP VM provider")
    except ImportError as e:
        logger.debug(f"GCP VM provider not available: {e}")

    try:
        from modules.providers.vm_provisioning.providers import aws
        logger.debug("Loaded AWS VM provider")
    except ImportError as e:
        logger.debug(f"AWS VM provider not available: {e}")
