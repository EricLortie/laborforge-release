"""
External Agent Provider Registry

Central registry for external agent providers.
Handles provider registration, configuration, and client instantiation.
"""

import logging
from typing import Any, Dict, Optional, Type

from modules.providers.external_agents.types import (
    ExternalAgentClient,
    ExternalAgentConfig,
    ExternalAgentProviderType,
)

logger = logging.getLogger(__name__)


class ExternalAgentRegistry:
    """
    Registry for external agent providers.

    Manages provider registration and client instantiation.
    """

    _instance: Optional["ExternalAgentRegistry"] = None
    _providers: Dict[str, Type[ExternalAgentClient]] = {}
    _configs: Dict[str, ExternalAgentConfig] = {}
    _clients: Dict[str, ExternalAgentClient] = {}

    def __new__(cls) -> "ExternalAgentRegistry":
        """Singleton pattern."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    @classmethod
    def register_provider(
        cls,
        name: str,
        client_class: Type[ExternalAgentClient],
    ) -> None:
        """
        Register an external agent provider.

        Args:
            name: Provider name (e.g., "openclaw", "elevenlabs", "federation")
            client_class: Client class implementing ExternalAgentClient
        """
        cls._providers[name] = client_class
        logger.info(f"[ExternalAgentRegistry] Registered provider: {name}")

    @classmethod
    def configure_provider(
        cls,
        name: str,
        config: ExternalAgentConfig,
    ) -> None:
        """
        Configure an external agent provider.

        Args:
            name: Provider name
            config: Provider configuration
        """
        cls._configs[name] = config
        # Invalidate any existing client
        if name in cls._clients:
            del cls._clients[name]
        logger.info(f"[ExternalAgentRegistry] Configured provider: {name}")

    @classmethod
    def get_client(
        cls,
        name: str,
        config_override: Optional[Dict[str, Any]] = None,
    ) -> Optional[ExternalAgentClient]:
        """
        Get or create a client for the specified provider.

        Args:
            name: Provider name
            config_override: Optional config overrides

        Returns:
            ExternalAgentClient instance or None if provider not found
        """
        # Check if provider is registered
        if name not in cls._providers:
            logger.warning(f"[ExternalAgentRegistry] Provider not registered: {name}")
            return None

        # Check if config exists
        if name not in cls._configs:
            logger.warning(f"[ExternalAgentRegistry] Provider not configured: {name}")
            return None

        config = cls._configs[name]

        # Check if enabled
        if not config.enabled:
            logger.debug(f"[ExternalAgentRegistry] Provider disabled: {name}")
            return None

        # Return cached client if no overrides
        if name in cls._clients and not config_override:
            return cls._clients[name]

        # Create new client
        try:
            client_class = cls._providers[name]
            if config_override:
                # Merge config overrides
                merged_settings = {**config.settings, **config_override}
                config = ExternalAgentConfig(
                    provider_type=config.provider_type,
                    provider_name=config.provider_name,
                    enabled=config.enabled,
                    base_url=config_override.get("base_url", config.base_url),
                    api_key=config_override.get("api_key", config.api_key),
                    timeout_seconds=config_override.get("timeout_seconds", config.timeout_seconds),
                    interaction_mode=config_override.get("interaction_mode", config.interaction_mode),
                    declared_capabilities=config_override.get("declared_capabilities", config.declared_capabilities),
                    elevated_capabilities=config_override.get("elevated_capabilities", config.elevated_capabilities),
                    allowed_mcp_servers=config_override.get("allowed_mcp_servers", config.allowed_mcp_servers),
                    requests_per_minute=config_override.get("requests_per_minute", config.requests_per_minute),
                    tool_calls_per_minute=config_override.get("tool_calls_per_minute", config.tool_calls_per_minute),
                    settings=merged_settings,
                    laborforge_access=config_override.get("laborforge_access", config.laborforge_access),
                )

            client = client_class(config)

            # Cache if no overrides
            if not config_override:
                cls._clients[name] = client

            return client

        except Exception as e:
            logger.exception(f"[ExternalAgentRegistry] Failed to create client for {name}: {e}")
            return None

    @classmethod
    def list_providers(cls) -> Dict[str, Dict[str, Any]]:
        """
        List all registered providers with their status.

        Returns:
            Dict mapping provider name to status info
        """
        result = {}
        for name in cls._providers:
            config = cls._configs.get(name)
            result[name] = {
                "registered": True,
                "configured": config is not None,
                "enabled": config.enabled if config else False,
                "type": config.provider_type.value if config else None,
                "interaction_mode": config.interaction_mode if config else None,
                "capabilities_count": len(config.declared_capabilities) if config else 0,
                "allowed_mcp_servers": config.allowed_mcp_servers if config else [],
            }
        return result

    @classmethod
    def get_provider_config(cls, name: str) -> Optional[ExternalAgentConfig]:
        """
        Get the configuration for a provider.

        Args:
            name: Provider name

        Returns:
            ExternalAgentConfig or None if not found
        """
        _ensure_providers_initialized()
        return cls._configs.get(name)

    @classmethod
    def is_provider_available(cls, name: str) -> bool:
        """Check if a provider is registered, configured, and enabled."""
        if name not in cls._providers:
            return False
        config = cls._configs.get(name)
        return config is not None and config.enabled

    @classmethod
    async def health_check_all(cls) -> Dict[str, bool]:
        """
        Run health checks on all enabled providers.

        Returns:
            Dict mapping provider name to health status
        """
        results = {}
        for name in cls._providers:
            if cls.is_provider_available(name):
                try:
                    client = cls.get_client(name)
                    if client:
                        results[name] = await client.health_check()
                    else:
                        results[name] = False
                except Exception as e:
                    logger.warning(f"[ExternalAgentRegistry] Health check failed for {name}: {e}")
                    results[name] = False
        return results


_initialized = False


def _ensure_providers_initialized() -> None:
    """Lazy initialization of external agent providers from integration packages."""
    global _initialized
    if _initialized:
        return

    _initialized = True
    logger.info("[ExternalAgentRegistry] Lazy-initializing providers from config")

    try:
        from pathlib import Path
        import yaml
        from modules.seed_external_agents import INTEGRATIONS_PACKAGE_DIR

        if not INTEGRATIONS_PACKAGE_DIR.exists():
            logger.debug("[ExternalAgentRegistry] No integration packages found")
            return

        for pkg_dir in sorted(INTEGRATIONS_PACKAGE_DIR.iterdir()):
            if not pkg_dir.is_dir() or pkg_dir.name.startswith("_") or pkg_dir.name.startswith("."):
                continue

            provider_path = Path(pkg_dir) / "provider.yaml"
            if not provider_path.exists():
                continue

            try:
                with open(provider_path, encoding="utf-8") as f:
                    provider_config = yaml.safe_load(f) or {}

                provider_name = str(
                    provider_config.get("slug")
                    or provider_config.get("provider_name")
                    or pkg_dir.name
                ).strip()
                if not provider_name or not provider_config.get("enabled", False):
                    continue

                _register_provider_from_config(provider_name, provider_config)
                logger.info(f"[ExternalAgentRegistry] Registered provider: {provider_name}")
            except Exception as e:
                logger.warning(f"[ExternalAgentRegistry] Failed to register provider from {provider_path}: {e}")

    except Exception as e:
        logger.warning(f"[ExternalAgentRegistry] Lazy initialization failed: {e}")


def _register_provider_from_config(provider_name: str, config: Dict[str, Any]) -> None:
    """Register a provider from YAML config."""
    from modules.providers.external_agents.types import (
        ExternalAgentConfig,
        ExternalAgentProviderType,
    )

    # Map provider type strings to enum
    type_mapping = {
        "local_runtime": ExternalAgentProviderType.LOCAL_RUNTIME,
        "managed_service": ExternalAgentProviderType.MANAGED_SERVICE,
        "a2a_native": ExternalAgentProviderType.A2A_NATIVE,
        "framework": ExternalAgentProviderType.FRAMEWORK,
    }

    provider_type = type_mapping.get(
        config.get("type", "local_runtime"),
        ExternalAgentProviderType.LOCAL_RUNTIME
    )

    # Build base URL
    base_url = config.get("gateway_url") or config.get("api_base_url")

    # Get interaction mode (new field)
    interaction_mode = config.get("interaction_mode", "http_service")

    # Get capabilities from YAML structure
    capabilities_config = config.get("capabilities", {})
    declared_capabilities = capabilities_config.get("declared", [])
    elevated_capabilities = capabilities_config.get("elevated", [])
    allowed_mcp_servers = capabilities_config.get("allowed_mcp_servers", [])

    # Get rate limits from defaults
    defaults = config.get("defaults", {})
    laborforge_access = defaults.get("laborforge_access", {})
    rate_limits = laborforge_access.get("rate_limits", {})

    # Create config object with all new fields
    agent_config = ExternalAgentConfig(
        provider_type=provider_type,
        provider_name=provider_name,
        enabled=config.get("enabled", True),
        base_url=base_url,
        timeout_seconds=defaults.get("timeout_seconds", 30),
        interaction_mode=interaction_mode,
        declared_capabilities=declared_capabilities,
        elevated_capabilities=elevated_capabilities,
        allowed_mcp_servers=allowed_mcp_servers,
        requests_per_minute=rate_limits.get("requests_per_minute", 60),
        tool_calls_per_minute=rate_limits.get("tool_calls_per_minute", 120),
        settings=defaults,
        laborforge_access=laborforge_access,
    )

    # Configure the provider
    ExternalAgentRegistry.configure_provider(provider_name, agent_config)

    logger.info(
        f"[ExternalAgentRegistry] Configured {provider_name}: "
        f"mode={interaction_mode}, capabilities={len(declared_capabilities)}"
    )

    # Register the appropriate adapter class
    if provider_name == "openclaw":
        from modules.providers.external_agents.adapters.openclaw import OpenClawA2AAdapter
        ExternalAgentRegistry.register_provider("openclaw", OpenClawA2AAdapter)
    elif provider_name == "federation":
        try:
            from modules.providers.external_agents.federation.client import FederationClient
            ExternalAgentRegistry.register_provider("federation", FederationClient)
        except ImportError:
            pass
    elif provider_name == "claude_code":
        # Claude Code uses MCP direct mode - no adapter needed
        logger.debug(f"[ExternalAgentRegistry] Claude Code provider registered (MCP direct)")
    elif provider_name == "elevenlabs_convai":
        # ElevenLabs ConvAI adapter pending
        logger.debug(f"[ExternalAgentRegistry] ElevenLabs ConvAI provider registered (adapter pending)")


def get_external_agent_client(
    provider_name: str,
    config_override: Optional[Dict[str, Any]] = None,
) -> Optional[ExternalAgentClient]:
    """
    Convenience function to get an external agent client.

    Args:
        provider_name: Name of the provider (e.g., "openclaw", "federation")
        config_override: Optional configuration overrides

    Returns:
        ExternalAgentClient instance or None
    """
    # Ensure providers are initialized (lazy loading)
    _ensure_providers_initialized()

    return ExternalAgentRegistry.get_client(provider_name, config_override)


def register_builtin_providers() -> None:
    """Register built-in external agent providers."""
    # Import here to avoid circular imports
    try:
        from modules.providers.external_agents.runtimes.openclaw.client import OpenClawClient
        ExternalAgentRegistry.register_provider("openclaw", OpenClawClient)
    except ImportError:
        logger.debug("[ExternalAgentRegistry] OpenClaw client not available")

    try:
        from modules.providers.external_agents.federation.client import FederationClient
        ExternalAgentRegistry.register_provider("federation", FederationClient)
    except ImportError:
        logger.debug("[ExternalAgentRegistry] Federation client not available")
