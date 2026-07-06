"""
Provider Detection Service

Detects which provider should be used to access a model, handling:
- Direct providers (single shop): ollama, elevenlabs, openai, etc.
- Proxy providers (multi shop): openrouter, etc.
- Nested models: google/gemini-2.5-flash-image (original provider/model)
- Model suffixes: bge-m3:latest, etc.
"""

import logging
from typing import Optional, Tuple, List, Set
from modules.services.model_name_parser import ModelNameParser

logger = logging.getLogger(__name__)


class ProviderDetector:
    """
    Detects the correct provider to use for a model, handling proxy services
    and nested model formats.
    
    This class is fully dynamic - it does not hardcode provider names.
    Instead, it detects proxy providers and original providers from:
    1. Provider configurations (provider_configs)
    2. Model name formats (nested models indicate proxy providers)
    3. Ecosystem settings
    """
    
    @staticmethod
    def detect_hosting_provider(
        model_string: str,
        ecosystem_settings: dict,
        capability: str
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Detect which provider should be used to access a model.
        
        Args:
            model_string: Model string in any format (e.g., "google:gemini-2.5-flash-image",
                         "openrouter:google/gemini-2.5-flash-image", "ollama:bge-m3:latest")
            ecosystem_settings: Ecosystem settings dict with provider_configs
            capability: Capability name (e.g., "image_generation", "text_generation")
        
        Returns:
            Tuple of (hosting_provider, normalized_model) where:
            - hosting_provider: The provider to use for API calls (e.g., "openrouter", "ollama")
            - normalized_model: The normalized model name for that provider
        """
        if not model_string or not isinstance(model_string, str):
            return None, None
        
        # Parse the model string
        provider, model = ModelNameParser.parse_provider_model(model_string)
        
        if not provider or not model:
            logger.warning(f"Could not parse model string: {model_string}")
            return None, None
        
        # Check if model is nested (contains '/')
        is_nested = '/' in model
        
        # Dynamically detect if provider is a proxy provider
        # A proxy provider is one that can host models from other providers (nested format)
        is_proxy = ProviderDetector._is_proxy_provider(provider, ecosystem_settings)
        
        # Dynamically detect if provider is an original provider
        # An original provider is one that creates models (appears in nested model names)
        is_original = ProviderDetector._is_original_provider(provider, model, ecosystem_settings)
        
        # Case 1: Already correctly formatted (proxy:original/model)
        if is_proxy and is_nested:
            logger.debug(f"Model already correctly formatted: {model_string}")
            return provider, model
        
        # Case 2: Direct provider with direct model (no nesting)
        if not is_nested and not is_proxy:
            # This is a direct provider (ollama, elevenlabs, etc.)
            logger.debug(f"Direct provider model: {provider}:{model}")
            return provider, model
        
        # Case 3: Original provider with nested model (should be via proxy)
        # Example: "google:gemini-2.5-flash-image" but model should be "google/gemini-2.5-flash-image"
        if is_original and not is_nested:
            # Check if this model is available via a proxy provider
            hosting_provider = ProviderDetector._find_proxy_for_model(
                provider, model, ecosystem_settings, capability
            )
            
            if hosting_provider:
                # Normalize model to nested format
                normalized_model = f"{provider}/{model}"
                logger.info(
                    f"Detected model '{model_string}' should be accessed via '{hosting_provider}'. "
                    f"Normalized to: {hosting_provider}:{normalized_model}"
                )
                return hosting_provider, normalized_model
        
        # Case 4: Original provider with nested model (explicit nesting)
        # Example: "google:google/gemini-2.5-flash-image" (redundant but valid)
        if is_original and is_nested:
            # Model already has original provider prefix, but provider is original
            # Check if available via proxy
            hosting_provider = ProviderDetector._find_proxy_for_model(
                provider, model, ecosystem_settings, capability
            )
            
            if hosting_provider:
                logger.info(
                    f"Model '{model_string}' should be accessed via '{hosting_provider}'. "
                    f"Using model as-is: {model}"
                )
                return hosting_provider, model
        
        # Default: use provider as-is
        logger.debug(f"Using provider as-is: {provider}:{model}")
        return provider, model
    
    @staticmethod
    def _is_proxy_provider(provider_name: str, ecosystem_settings: dict) -> bool:
        """
        Dynamically determine if a provider is a proxy provider (multi-vendor).
        
        A proxy provider is one that:
        1. Is enabled and has an API key configured
        2. Supports nested model formats (provider/model)
        
        Args:
            provider_name: Provider name to check
            ecosystem_settings: Ecosystem settings with provider_configs
        
        Returns:
            True if provider appears to be a proxy provider
        """
        provider_configs = ecosystem_settings.get("provider_configs", {})
        provider_config = provider_configs.get(provider_name.lower(), {})

        # Seeded catalog marks multi-vendor gateways explicitly (OpenRouter).
        if str(provider_config.get("provider_type", "")).strip().lower() == "proxy":
            if provider_config.get("is_enabled", False):
                api_key = provider_config.get("api_key")
                if api_key and api_key != "placeholder":
                    return True
        
        # Check if provider is enabled and has API key
        if not provider_config.get("is_enabled", False):
            return False
        
        api_key = provider_config.get("api_key")
        if not api_key or api_key == "placeholder":
            return False
        
        # Check if provider supports nested models by checking capabilities
        # Proxy providers typically support multiple model vendors
        capabilities = provider_config.get("capabilities", {})
        
        # If provider has nested model support indicator, it's a proxy
        if isinstance(capabilities, dict):
            if capabilities.get("supports_nested_models", False):
                return True
            # Check if provider supports multiple vendors
            if capabilities.get("multi_vendor", False):
                return True
        
        # Heuristic: Check if any capability_models use nested format with this provider
        # If models like "google/gemini" are stored and provider is "openrouter", it's a proxy
        capability_models = ecosystem_settings.get("capability_models", {})
        for capability, model_entry in capability_models.items():
            if isinstance(model_entry, str) and '/' in model_entry:
                # Model has nested format - check if this provider is the one configured
                default_providers = ecosystem_settings.get("default_providers", {})
                if default_providers.get(capability) == provider_name.lower():
                    # This provider is configured for a nested model - likely a proxy
                    logger.debug(
                        f"Provider '{provider_name}' appears to be a proxy "
                        f"(configured for nested model '{model_entry}')"
                    )
                    return True
        
        return False
    
    @staticmethod
    def _is_original_provider(provider_name: str, model_name: str, ecosystem_settings: dict) -> bool:
        """
        Dynamically determine if a provider is an original provider (model creator).
        
        An original provider is one that:
        1. Creates models (appears in nested model names like "google/gemini")
        2. Is not a proxy provider
        
        Args:
            provider_name: Provider name to check
            model_name: Model name (may contain nested format)
            ecosystem_settings: Ecosystem settings
        
        Returns:
            True if provider appears to be an original provider
        """
        # If model is nested (contains '/'), the first part is likely an original provider
        if '/' in model_name:
            nested_provider = model_name.split('/')[0].lower()
            if nested_provider == provider_name.lower():
                return True
        
        # If provider is a proxy, it's not an original provider
        if ProviderDetector._is_proxy_provider(provider_name, ecosystem_settings):
            return False
        
        # If provider is configured and enabled, and not a proxy, assume it's original
        # This is a conservative heuristic - we can refine this later
        provider_configs = ecosystem_settings.get("provider_configs", {})
        provider_config = provider_configs.get(provider_name.lower(), {})
        
        if provider_config.get("is_enabled", False):
            api_key = provider_config.get("api_key")
            if api_key and api_key != "placeholder":
                # Not a proxy, has config - likely an original provider
                return True
        
        return False
    
    @staticmethod
    def _find_proxy_for_model(
        original_provider: str,
        model_name: str,
        ecosystem_settings: dict,
        capability: str
    ) -> Optional[str]:
        """
        Find which proxy provider can access this model.
        
        Checks:
        1. Provider configs for configured proxy providers
        2. API key availability
        3. Capability support
        
        Args:
            original_provider: Original provider name (e.g., "google", "anthropic")
            model_name: Model name (e.g., "gemini-2.5-flash-image")
            ecosystem_settings: Ecosystem settings
            capability: Capability name
        
        Returns:
            Proxy provider name if found, None otherwise
        """
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        # Dynamically find all proxy providers from configs
        for proxy_name, proxy_config in provider_configs.items():
            # Skip if not a proxy provider
            if not ProviderDetector._is_proxy_provider(proxy_name, ecosystem_settings):
                continue
            
            # Check if provider is enabled
            if not proxy_config.get("is_enabled", False):
                continue
            
            # Check if API key is configured
            api_key = proxy_config.get("api_key")
            if not api_key or api_key == "placeholder":
                continue
            
            # Check if provider supports this capability
            capabilities = proxy_config.get("capabilities", {})
            capability_key = f"supports_{capability}" if not capability.startswith("supports_") else capability
            
            # Map capability names
            capability_mapping = {
                "image_generation": ["supports_image_generation", "image_generation", "text-to-image"],
                "text_generation": ["supports_streaming", "chat", "text-generation"],
                "embedding": ["supports_embeddings", "embeddings"],
                "reasoning": ["supports_reasoning", "reasoning"],
            }
            
            supported = False
            if isinstance(capabilities, dict):
                # Check all possible capability keys
                check_keys = capability_mapping.get(capability, [capability_key, capability])
                supported = any(capabilities.get(key, False) for key in check_keys)
            elif isinstance(capabilities, list):
                supported = capability in capabilities or capability_key in capabilities
            
            if supported:
                logger.debug(
                    f"Found proxy provider '{proxy_name}' for {original_provider}/{model_name} "
                    f"(capability: {capability})"
                )
                return proxy_name
        
        logger.debug(
            f"No proxy provider found for {original_provider}/{model_name} "
            f"(capability: {capability})"
        )
        return None
    
    @staticmethod
    def normalize_model_for_provider(
        provider: str,
        model: str
    ) -> str:
        """
        Normalize model name for a specific provider.
        
        Handles:
        - OpenRouter: Converts colon format to slash format for nested models
        - Ollama: Preserves suffixes like :latest
        - Direct providers: Returns as-is
        
        Args:
            provider: Provider name
            model: Model name (may contain colons or slashes)
        
        Returns:
            Normalized model name
        """
        if not provider or not model:
            return model
        
        provider_lower = provider.lower()
        
        # Proxy providers (like OpenRouter): Convert colon format to slash format for nested models
        # Check if this provider supports nested models (proxy provider)
        # We can't check ecosystem_settings here, so we use a heuristic:
        # If model has colon format and provider name suggests proxy, convert to nested
        if ':' in model and '/' not in model:
            # Check if it looks like original_provider:model
            parts = model.split(':', 1)
            if len(parts) == 2:
                original_provider = parts[0].lower()
                model_name = parts[1]
                
                # If the model part contains the original provider name, it's likely nested
                # Convert to nested format for proxy providers
                # This is a heuristic - proxy providers typically use nested format
                normalized = f"{parts[0]}/{model_name}"
                logger.debug(f"Normalized proxy provider model: {model} -> {normalized}")
                return normalized
        
        # Other providers: return as-is (preserves suffixes like :latest)
        return model

