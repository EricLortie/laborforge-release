"""
Music Provider Factory - Creates and manages provider instances.

Supports provider caching per ecosystem to avoid duplicate connections.
"""

import logging
from typing import Dict, Any, Optional, Type

from .base import BaseMusicProvider

logger = logging.getLogger(__name__)

# Provider registry - maps provider_id to class
_PROVIDER_REGISTRY: Dict[str, Type[BaseMusicProvider]] = {}

# Provider instance cache - (provider_id, ecosystem_id) -> instance
_PROVIDER_CACHE: Dict[tuple, BaseMusicProvider] = {}


def register_provider(provider_class: Type[BaseMusicProvider]) -> Type[BaseMusicProvider]:
    """Decorator to register a music provider class."""
    _PROVIDER_REGISTRY[provider_class.PROVIDER_ID] = provider_class
    logger.info(f"Registered music provider: {provider_class.PROVIDER_ID}")
    return provider_class


class MusicProviderFactory:
    """
    Factory for creating and caching music provider instances.

    Usage:
        provider = MusicProviderFactory.get_provider("lyria", ecosystem_id=1)
        stream = await provider.start_stream(params)
    """

    @classmethod
    def get_provider(
        cls,
        provider_id: str,
        ecosystem_id: int = 1,
        config: Optional[Dict[str, Any]] = None,
    ) -> BaseMusicProvider:
        """
        Get or create a provider instance.

        Providers are cached per (provider_id, ecosystem_id) tuple to enable
        session sharing within an ecosystem.
        """
        cache_key = (provider_id, ecosystem_id)

        if cache_key in _PROVIDER_CACHE:
            return _PROVIDER_CACHE[cache_key]

        # Ensure providers are loaded
        cls._load_providers()

        if provider_id not in _PROVIDER_REGISTRY:
            raise ValueError(f"Unknown music provider: {provider_id}. "
                           f"Available: {list(_PROVIDER_REGISTRY.keys())}")

        provider_class = _PROVIDER_REGISTRY[provider_id]
        instance = provider_class(ecosystem_id, config)

        _PROVIDER_CACHE[cache_key] = instance
        logger.info(f"Created music provider instance: {provider_id} for ecosystem {ecosystem_id}")

        return instance

    @classmethod
    def get_available_providers(cls) -> Dict[str, Dict[str, Any]]:
        """Get info about all available providers."""
        cls._load_providers()

        return {
            provider_id: {
                "display_name": provider_class.DISPLAY_NAME,
                "supports_streaming": provider_class.SUPPORTS_STREAMING,
                "supports_tracks": provider_class.SUPPORTS_TRACKS,
            }
            for provider_id, provider_class in _PROVIDER_REGISTRY.items()
        }

    @classmethod
    def clear_cache(cls, ecosystem_id: Optional[int] = None) -> None:
        """Clear provider cache for an ecosystem or all."""
        global _PROVIDER_CACHE

        if ecosystem_id is None:
            _PROVIDER_CACHE = {}
        else:
            keys_to_remove = [
                key for key in _PROVIDER_CACHE
                if key[1] == ecosystem_id
            ]
            for key in keys_to_remove:
                del _PROVIDER_CACHE[key]

    @classmethod
    def _load_providers(cls) -> None:
        """Load all provider modules to trigger registration."""
        if _PROVIDER_REGISTRY:
            return  # Already loaded

        try:
            from modules.providers.music.providers import lyria
        except ImportError as e:
            logger.warning(f"Could not load Lyria provider: {e}")

        try:
            from modules.providers.music.providers import mubert
        except ImportError as e:
            logger.debug(f"Could not load Mubert provider: {e}")
