"""
Memory Provider Factory

Provides factory functions for creating memory provider instances based on
ecosystem configuration. Follows the same pattern as LLM and vector providers.
"""

import logging
import importlib
import os
from typing import Dict, Any, Optional, Type

from sqlalchemy.orm import Session

from modules.providers.memory.base import BaseMemoryProvider

logger = logging.getLogger(__name__)


class MemoryProviderFactory:
    """
    Factory for creating memory provider instances.

    Supports dynamic provider loading based on ecosystem configuration.
    Default provider is 'native' (PostgreSQL-backed LaborForgeMemoryStore).
    """

    # Registry of known providers and their module paths
    _providers: Dict[str, str] = {
        "native": "modules.providers.memory.native.NativeMemoryProvider",
        "mem0": "modules.providers.memory.mem0.Mem0Provider",
        "zep": "modules.providers.memory.zep.ZepProvider",
    }

    # Cache for loaded provider classes
    _provider_classes: Dict[str, Type[BaseMemoryProvider]] = {}

    @classmethod
    def register_provider(cls, name: str, module_path: str) -> None:
        """
        Register a custom memory provider.

        Args:
            name: Provider name (e.g., "custom_mem")
            module_path: Full module path to provider class
                        (e.g., "modules.providers.memory.custom.CustomProvider")
        """
        cls._providers[name] = module_path
        logger.info(f"Registered memory provider: {name} -> {module_path}")

    @classmethod
    def get_available_providers(cls) -> list:
        """Get list of available provider names."""
        return list(cls._providers.keys())

    @classmethod
    def _load_provider_class(cls, provider_name: str) -> Type[BaseMemoryProvider]:
        """
        Dynamically load and cache a provider class.

        Args:
            provider_name: Name of the provider to load

        Returns:
            Provider class

        Raises:
            ValueError: If provider is not registered
            ImportError: If provider module cannot be loaded
        """
        if provider_name not in cls._providers:
            available = ", ".join(cls._providers.keys())
            raise ValueError(
                f"Unknown memory provider '{provider_name}'. "
                f"Available providers: {available}"
            )

        # Return cached class if available
        if provider_name in cls._provider_classes:
            return cls._provider_classes[provider_name]

        # Load the provider class dynamically
        module_path = cls._providers[provider_name]
        module_name, class_name = module_path.rsplit(".", 1)

        try:
            module = importlib.import_module(module_name)
            provider_class = getattr(module, class_name)

            # Validate it's a proper provider
            if not issubclass(provider_class, BaseMemoryProvider):
                raise TypeError(
                    f"Provider class {class_name} must inherit from BaseMemoryProvider"
                )

            # Cache the class
            cls._provider_classes[provider_name] = provider_class
            logger.debug(f"Loaded memory provider class: {provider_name}")

            return provider_class

        except ImportError as e:
            logger.error(f"Failed to import memory provider '{provider_name}': {e}")
            raise ImportError(
                f"Could not import memory provider '{provider_name}' from {module_path}: {e}"
            )
        except AttributeError as e:
            logger.error(f"Provider class not found: {class_name} in {module_name}")
            raise ImportError(
                f"Provider class '{class_name}' not found in module '{module_name}': {e}"
            )

    @classmethod
    def get_provider(
        cls,
        provider_name: str,
        ecosystem_id: int,
        db: Session,
        connection_config: Optional[Dict[str, Any]] = None,
        embedding_model: Optional[str] = None,
    ) -> BaseMemoryProvider:
        """
        Create a memory provider instance.

        Args:
            provider_name: Name of the provider ("native", "mem0", "zep")
            ecosystem_id: Ecosystem ID for multi-tenant isolation
            db: SQLAlchemy database session (required for native provider)
            connection_config: Provider-specific connection configuration
            embedding_model: Embedding model to use (e.g., "openai:text-embedding-3-small")

        Returns:
            Configured BaseMemoryProvider instance

        Raises:
            ValueError: If provider is not registered
            ImportError: If provider cannot be loaded
        """
        provider_class = cls._load_provider_class(provider_name)

        # Build connection config
        config = connection_config or {}

        # For native provider, always include db session
        if provider_name == "native":
            config["db"] = db

        try:
            provider = provider_class(
                ecosystem_id=ecosystem_id,
                connection_config=config,
                embedding_model=embedding_model,
            )
            logger.info(
                f"Created memory provider: {provider_name} for ecosystem {ecosystem_id}"
            )
            return provider

        except Exception as e:
            logger.error(
                f"Failed to create memory provider '{provider_name}' "
                f"for ecosystem {ecosystem_id}: {e}"
            )
            raise


def get_memory_provider(
    db: Session,
    ecosystem_id: int,
    provider_name: Optional[str] = None,
) -> BaseMemoryProvider:
    """
    Convenience function to get a memory provider for an ecosystem.

    Reads provider configuration from CascadingConfigManager if provider_name
    is not explicitly specified.

    Args:
        db: SQLAlchemy database session
        ecosystem_id: Ecosystem ID
        provider_name: Optional explicit provider name (overrides config)

    Returns:
        Configured BaseMemoryProvider instance

    Example:
        from modules.providers.memory import get_memory_provider

        provider = get_memory_provider(db, ecosystem_id)
        results = provider.search(namespace, "query", limit=5)
    """
    from modules.cascading_config import CascadingConfigManager

    config_manager = CascadingConfigManager(db)

    # Get memory provider configuration
    memory_config = config_manager.get_memory_provider_config(ecosystem_id)

    # Use explicit provider if given, otherwise from config
    resolved_provider = provider_name or memory_config.get("provider", "native")

    # Check environment variable override
    env_provider = os.getenv("MEMORY_PROVIDER_DEFAULT")
    if env_provider and not provider_name:
        resolved_provider = env_provider
        logger.debug(
            f"Using MEMORY_PROVIDER_DEFAULT override: {resolved_provider}"
        )

    return MemoryProviderFactory.get_provider(
        provider_name=resolved_provider,
        ecosystem_id=ecosystem_id,
        db=db,
        connection_config=memory_config.get("connection_config", {}),
        embedding_model=memory_config.get("embedding_model"),
    )
