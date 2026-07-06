"""
Video Editing Provider Factory

Creates provider instances based on configuration.
Supports dynamic provider loading and ecosystem-specific configuration.
"""

import logging
from typing import Dict, Any, Optional, Type

from modules.video_editing.base import VideoEditingProvider
from modules.video_editing.types import ProviderInfo

logger = logging.getLogger(__name__)

# Registry of available providers
_PROVIDER_REGISTRY: Dict[str, Type[VideoEditingProvider]] = {}


def register_provider(name: str, provider_class: Type[VideoEditingProvider]) -> None:
    """
    Register a provider implementation.

    Args:
        name: Provider identifier (e.g., "davinci_resolve").
        provider_class: Provider class.
    """
    _PROVIDER_REGISTRY[name] = provider_class
    logger.debug(f"Registered video editing provider: {name}")


class VideoEditingProviderFactory:
    """
    Factory for creating video editing provider instances.

    Usage:
        # Create provider from name
        provider = await VideoEditingProviderFactory.create("davinci_resolve")

        # Create with config
        provider = await VideoEditingProviderFactory.create(
            "davinci_resolve",
            config={"mcp_server": "davinci-resolve-custom"}
        )

        # Create from ecosystem config
        provider = await VideoEditingProviderFactory.create_for_ecosystem(
            ecosystem_id=1
        )
    """

    @staticmethod
    async def create(
        provider_name: str,
        config: Optional[Dict[str, Any]] = None,
        ecosystem_id: int = 1,
        auto_connect: bool = True
    ) -> VideoEditingProvider:
        """
        Create a provider instance.

        Args:
            provider_name: Provider identifier.
            config: Provider-specific configuration.
            ecosystem_id: Ecosystem ID for MCP server lookup.
            auto_connect: Whether to connect immediately.

        Returns:
            Configured VideoEditingProvider instance.

        Raises:
            ValueError: If provider not found.
            ConnectionError: If auto_connect fails.
        """
        # Lazy import to avoid circular deps
        if not _PROVIDER_REGISTRY:
            VideoEditingProviderFactory._register_builtin_providers()

        if provider_name not in _PROVIDER_REGISTRY:
            available = list(_PROVIDER_REGISTRY.keys())
            raise ValueError(
                f"Unknown video editing provider: {provider_name}. "
                f"Available: {available}"
            )

        provider_class = _PROVIDER_REGISTRY[provider_name]
        # Pass ecosystem_id to provider along with other config
        provider_config = config or {}
        provider_config["ecosystem_id"] = ecosystem_id
        provider = provider_class(**provider_config)

        if auto_connect:
            connected = await provider.connect()
            if not connected:
                raise ConnectionError(
                    f"Failed to connect to {provider_name}. "
                    "Ensure the software is running and accessible."
                )

        return provider

    @staticmethod
    async def create_for_ecosystem(
        ecosystem_id: int,
        auto_connect: bool = True
    ) -> VideoEditingProvider:
        """
        Create provider based on ecosystem configuration.

        Args:
            ecosystem_id: Ecosystem ID.
            auto_connect: Whether to connect immediately.

        Returns:
            Configured provider for the ecosystem.
        """
        # Load ecosystem video editing config
        config = await VideoEditingProviderFactory._get_ecosystem_config(ecosystem_id)

        provider_name = config.get("provider", "davinci_resolve")
        provider_config = config.get("connection", {})

        return await VideoEditingProviderFactory.create(
            provider_name,
            config=provider_config,
            ecosystem_id=ecosystem_id,
            auto_connect=auto_connect
        )

    @staticmethod
    async def list_available_providers() -> Dict[str, ProviderInfo]:
        """
        List all registered providers with their capabilities.

        Returns:
            Dict mapping provider name to ProviderInfo.
        """
        if not _PROVIDER_REGISTRY:
            VideoEditingProviderFactory._register_builtin_providers()

        providers = {}
        for name, provider_class in _PROVIDER_REGISTRY.items():
            # Create instance without connecting to get info
            try:
                provider = provider_class()
                info = await provider.get_provider_info()
                providers[name] = info
            except Exception as e:
                logger.warning(f"Could not get info for provider {name}: {e}")
                providers[name] = ProviderInfo(
                    name=name,
                    display_name=name.replace("_", " ").title(),
                    version="unknown",
                    capabilities=[],
                    connection_type="unknown",
                    platform="unknown"
                )

        return providers

    @staticmethod
    def _register_builtin_providers() -> None:
        """Register built-in provider implementations."""
        try:
            from modules.video_editing.davinci_provider import DaVinciResolveProvider
            register_provider("davinci_resolve", DaVinciResolveProvider)
        except ImportError as e:
            logger.debug(f"DaVinci Resolve provider not available: {e}")

        # Future providers would be registered here:
        # try:
        #     from modules.video_editing.premiere_provider import PremiereProProvider
        #     register_provider("premiere_pro", PremiereProProvider)
        # except ImportError:
        #     pass

    @staticmethod
    async def _get_ecosystem_config(ecosystem_id: int) -> Dict[str, Any]:
        """
        Load video editing configuration for ecosystem.

        Args:
            ecosystem_id: Ecosystem ID.

        Returns:
            Configuration dict.
        """
        try:
            from modules.database import SessionLocal
            from modules.models import EcosystemSetting

            db = SessionLocal()
            try:
                setting = db.query(EcosystemSetting).filter(
                    EcosystemSetting.ecosystem_id == ecosystem_id,
                    EcosystemSetting.key == "video_editing"
                ).first()

                if setting and setting.value:
                    return setting.value

                # Return default config
                return {
                    "provider": "davinci_resolve",
                    "connection": {}
                }
            finally:
                db.close()

        except Exception as e:
            logger.warning(f"Could not load ecosystem video config: {e}")
            return {
                "provider": "davinci_resolve",
                "connection": {}
            }
