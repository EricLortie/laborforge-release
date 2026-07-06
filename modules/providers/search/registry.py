"""
Search Provider Registry

Manages search provider instances and selection logic.
Similar to LLM provider registry.
"""

import yaml
import importlib
import logging
from typing import Dict, Any, List, Optional
from pathlib import Path
from .base import BaseSearchProvider

logger = logging.getLogger(__name__)


class SearchProviderRegistry:
    """
    Registry for search providers.
    
    Manages provider instances, capability-based selection,
    and fallback logic.
    """
    
    def __init__(self):
        self.providers: Dict[str, Dict[str, Any]] = {}
        self.provider_instances: Dict[str, BaseSearchProvider] = {}
        self._load_providers()
    
    def _load_providers(self):
        """Load search providers from YAML configuration."""
        from modules.import_path_resolver import get_system_file
        config_path = get_system_file("search_providers.yaml")
        
        if not config_path.exists():
            logger.warning(f"Search providers config not found: {config_path}")
            return
        
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = yaml.safe_load(f)
            
            providers_config = config.get("providers", {})
            
            for provider_id, provider_config in providers_config.items():
                if provider_config.get("is_active", True):
                    # Add provider_id to config for reference
                    provider_config["provider_id"] = provider_id
                    self.providers[provider_id] = provider_config
                    logger.info(f"Loaded search provider: {provider_config.get('display_name', provider_id)}")
            
            logger.info(f"Loaded {len(self.providers)} search providers")
            
        except Exception as e:
            logger.error(f"Failed to load search providers: {e}")
            import traceback
            logger.error(traceback.format_exc())
    
    def get_provider(
        self,
        ecosystem_id: int,
        provider_id: Optional[str] = None,
        required_capabilities: Optional[List[str]] = None,
        operation_type: Optional[str] = None
    ) -> BaseSearchProvider:
        """
        Get search provider for ecosystem.
        
        Args:
            ecosystem_id: Ecosystem ID
            provider_id: Specific provider ID (or use default)
            required_capabilities: Filter by capabilities (e.g., ["web_search"])
            operation_type: Type of operation ("search", "extract")
        
        Returns:
            Configured search provider instance
        
        Raises:
            ValueError: If provider not found or no provider matches capabilities
        """
        # Determine which provider to use
        if not provider_id:
            provider_id = self._select_provider(
                ecosystem_id=ecosystem_id,
                required_capabilities=required_capabilities,
                operation_type=operation_type
            )
        
        # Check if provider exists
        if provider_id not in self.providers:
            raise ValueError(f"Search provider '{provider_id}' not found or not active")
        
        # Get or create provider instance
        cache_key = f"{ecosystem_id}:{provider_id}"
        
        if cache_key not in self.provider_instances:
            provider_config = self.providers[provider_id]
            self.provider_instances[cache_key] = self._instantiate_provider(
                provider_config,
                ecosystem_id
            )
        
        return self.provider_instances[cache_key]
    
    def _select_provider(
        self,
        ecosystem_id: int,
        required_capabilities: Optional[List[str]] = None,
        operation_type: Optional[str] = None
    ) -> str:
        """
        Select provider based on ecosystem settings and capabilities.
        
        Args:
            ecosystem_id: Ecosystem ID
            required_capabilities: Required capabilities
            operation_type: Type of operation
        
        Returns:
            Provider ID
        """
        # Get ecosystem settings
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        
        # Check if specific provider is configured for this ecosystem
        default_providers = settings.get("default_providers", {})
        
        if operation_type == "search":
            provider_id = default_providers.get("search_provider")
        elif operation_type in ["extract", "content_extraction"]:
            provider_id = default_providers.get("content_extraction_provider")
        else:
            # General default
            provider_id = default_providers.get("search_provider")
        
        # If filtering by capabilities, select best match
        if required_capabilities and not provider_id:
            provider_id = self._select_by_capabilities(
                ecosystem_id,
                required_capabilities
            )
        
        # Fallback to default from config file
        if not provider_id:
            from modules.import_path_resolver import get_system_file
            with open(get_system_file("search_providers.yaml"), 'r') as f:
                config = yaml.safe_load(f)
            
            if operation_type in ["extract", "content_extraction"]:
                provider_id = config.get("defaults", {}).get("content_extraction_provider", "jina_reader")
            else:
                # Last-resort literal mirrors the seeded default
                # (search_providers.yaml defaults.search_provider). This said
                # "tavily" while the YAML, plane policies, and the MCP
                # web_search fallback order were all Brave-first.
                provider_id = config.get("defaults", {}).get("search_provider", "brave")
        
        return provider_id
    
    def _select_by_capabilities(
        self,
        ecosystem_id: int,
        required_capabilities: List[str]
    ) -> str:
        """
        Select provider that matches required capabilities.
        
        Args:
            ecosystem_id: Ecosystem ID
            required_capabilities: Required capabilities
        
        Returns:
            Provider ID
        
        Raises:
            ValueError: If no provider matches capabilities
        """
        # Find providers with all required capabilities
        matching_providers = []
        
        for provider_id, provider_config in self.providers.items():
            provider_caps = provider_config.get("capabilities", [])
            
            if all(cap in provider_caps for cap in required_capabilities):
                priority = provider_config.get("priority", 999)
                matching_providers.append((provider_id, priority))
        
        if not matching_providers:
            raise ValueError(
                f"No search provider found with capabilities: {required_capabilities}. "
                f"Available providers: {list(self.providers.keys())}"
            )
        
        # Sort by priority (lower number = higher priority)
        matching_providers.sort(key=lambda x: x[1])
        
        selected = matching_providers[0][0]
        logger.info(
            f"Selected provider '{selected}' for capabilities {required_capabilities} "
            f"(ecosystem {ecosystem_id})"
        )
        
        return selected
    
    def _instantiate_provider(
        self,
        provider_config: Dict[str, Any],
        ecosystem_id: int
    ) -> BaseSearchProvider:
        """
        Instantiate a search provider from configuration.
        
        Args:
            provider_config: Provider configuration
            ecosystem_id: Ecosystem ID
        
        Returns:
            Provider instance
        """
        provider_type = provider_config.get("provider_type")
        
        if provider_type == "mcp":
            # MCP-based provider
            from .mcp_adapter import MCPSearchProvider
            return MCPSearchProvider(provider_config, ecosystem_id)
        else:
            # Traditional provider (cloud, local)
            client_class_path = provider_config.get("client_class")
            
            if not client_class_path:
                raise ValueError(
                    f"Provider config missing 'client_class': {provider_config.get('provider_id')}"
                )
            
            # Import client class
            module_path, class_name = client_class_path.rsplit(":", 1)
            module = importlib.import_module(module_path)
            client_class = getattr(module, class_name)
            
            # Instantiate
            return client_class(provider_config, ecosystem_id)
    
    def list_providers(
        self,
        ecosystem_id: Optional[int] = None,
        capability: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        List available search providers.
        
        Args:
            ecosystem_id: Filter by ecosystem (check if configured)
            capability: Filter by capability
        
        Returns:
            List of provider info dicts
        """
        providers = []
        
        for provider_id, provider_config in self.providers.items():
            # Filter by capability if specified
            if capability:
                if capability not in provider_config.get("capabilities", []):
                    continue
            
            # Check if configured for ecosystem if specified
            configured = False
            if ecosystem_id:
                try:
                    # Try to get API key
                    provider = self.get_provider(ecosystem_id, provider_id)
                    configured = True
                except:
                    configured = False
            
            providers.append({
                "provider_id": provider_id,
                "display_name": provider_config.get("display_name"),
                "description": provider_config.get("description"),
                "provider_type": provider_config.get("provider_type"),
                "capabilities": provider_config.get("capabilities", []),
                "configured": configured,
                "priority": provider_config.get("priority", 999),
                "cost_per_1000": provider_config.get("cost_config", {}).get("cost_per_1000", 0.0)
            })
        
        # Sort by priority
        providers.sort(key=lambda x: x["priority"])
        
        return providers
    
    def get_fallback_chain(
        self,
        ecosystem_id: int,
        primary_provider: str
    ) -> List[str]:
        """
        Get fallback provider chain.
        
        Args:
            ecosystem_id: Ecosystem ID
            primary_provider: Primary provider to start with
        
        Returns:
            List of provider IDs in fallback order
        """
        # Load fallback chain from config
        from modules.import_path_resolver import get_system_file
        with open(get_system_file("search_providers.yaml"), 'r') as f:
            config = yaml.safe_load(f)
        
        fallback_chain = config.get("defaults", {}).get("fallback_chain", [])
        
        # Ensure primary provider is first
        if primary_provider in fallback_chain:
            fallback_chain.remove(primary_provider)
        
        return [primary_provider] + fallback_chain


# Global registry instance
_registry = None


def get_search_provider_registry() -> SearchProviderRegistry:
    """
    Get global search provider registry instance.
    
    Returns:
        SearchProviderRegistry instance
    """
    global _registry
    
    if _registry is None:
        _registry = SearchProviderRegistry()
    
    return _registry



