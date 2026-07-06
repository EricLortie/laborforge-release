"""
Provider Registry
Manages dynamic loading and registration of LLM providers.
"""

import logging
import importlib
from typing import Dict, Any, Optional, List
from modules.providers.capabilities import CapabilityCatalog
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)

# Global registry of provider entrypoints.
#
# This list is a fallback used by ``is_provider_available`` when the
# cascading-config lookup fails or returns no result for a provider.
# Most providers (openai, anthropic, gemini, mistral, etc.) are
# discovered dynamically via the seeded ``provider_configs`` settings;
# the entries below are the ones we need available at process-start
# *before* the admin ecosystem's settings are fully populated, or in
# paths that call ``is_provider_available`` outside a cascading-config
# context (e.g. ``ecosystem_api_keys.set_api_key`` during the
# local-models overlay's seed-time registration).
_ENTRYPOINTS: Dict[str, str] = {
    # LLM providers with native embedding support
    "openrouter": "modules.providers.openrouter:Client",
    # HuggingFace - supports Inference API (cloud) and local backends (vLLM/TGI/Transformers)
    # Local GPU support via HFBackend.TRANSFORMERS requires additional setup (see hf_model_discovery.py)
    "huggingface": "modules.providers.huggingface:Client",
    # Local Ollama — chat + embeddings. Registered here (not just via
    # cascading config) so the local-models overlay's seed-time call to
    # ``ecosystem_api_keys.set_api_key("ollama", ...)`` succeeds: the
    # overlay fires before the admin ecosystem's provider_configs are
    # fully populated, so ``is_provider_available("ollama")`` was hitting
    # the empty _ENTRYPOINTS fallback and returning False — blocking
    # registration of the local provider with the error "Provider ollama
    # is not supported" (observed in every 2026-05 local-mode reset).
    "ollama": "modules.providers.ollama:Client",
    # Local image-generation engine (LocalAI etc.). Registered here for the
    # SAME reason as ollama above: the local-models overlay's seed-time
    # ``ensure_local_image_provider_credential()`` calls
    # ``set_api_key("openai_compatible", ...)`` BEFORE admin's provider_configs
    # are populated, so ``is_provider_available("openai_compatible")`` hit the
    # empty fallback and returned False — failing the credential write with
    # "Provider openai_compatible is not supported" and leaving local image
    # generation unable to resolve its endpoint. openai-compatible engines speak
    # the OpenAI protocol, so the OpenAI client serves them (with a custom
    # base_url); the actual image path uses ``OpenAICompatibleBackend`` via the
    # image-backend factory, not this client.
    "openai_compatible": "modules.providers.openai:Client",
    # Ensure voice providers appear in UI with proper capability discovery
    "deepgram": "modules.providers.deepgram:Client",
    "elevenlabs": "modules.providers.elevenlabs:Client",
    # Realtime voice providers (single-hop STT + reasoning + TTS)
    "openai_realtime": "modules.providers.realtime.openai:Client",
    "elevenlabs_convai": "modules.providers.realtime.elevenlabs:Client",
}

# Provider capabilities catalog
_CATALOG = CapabilityCatalog()

def register_provider(provider_name: str, entrypoint: str):
    """Register a provider with its entrypoint."""
    _ENTRYPOINTS[provider_name] = entrypoint
    logger.info("Registered provider %s with entrypoint %s", provider_name, entrypoint)

def get_provider_client(provider: str, **kwargs):
    """Get a provider client instance."""
    if provider not in _ENTRYPOINTS:
        raise ValueError(f"Provider {provider} not found in registry")
    
    entrypoint = _ENTRYPOINTS[provider]
    
    try:
        # Dynamic import of the provider module
        module_name, class_name = entrypoint.rsplit(":", 1)
        module = importlib.import_module(module_name)
        client_class = getattr(module, class_name)
        
        # Create client instance
        client = client_class(**kwargs)
        return client
        
    except Exception as e:
        logger.error("Failed to create client for provider %s: %s", provider, e)
        raise

def get_capabilities(provider: str, model: str) -> Optional[Dict[str, Any]]:
    """Get capabilities for a provider/model combination."""
    return _CATALOG.find(provider, model)

def get_provider_capabilities(ecosystem_id: int, provider: str) -> Dict[str, Any]:
    """Get provider capabilities for specific ecosystem using cascading config."""
    logger.debug(
        "get_provider_capabilities called with ecosystem_id=%s (type=%s), provider=%s (type=%s)",
        ecosystem_id,
        type(ecosystem_id),
        provider,
        type(provider),
    )
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.debug("Loading ecosystem settings for ecosystem_id=%s", ecosystem_id)
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        if provider in provider_configs:
            provider_config = provider_configs[provider]
            # Extract capabilities from provider config (dynamic, not hardcoded)
            capabilities = provider_config.get("capabilities", {})
            return {
                "supports_streaming": capabilities.get("supports_streaming", True),
                "supports_embeddings": capabilities.get("supports_embeddings", True),
                "supports_vision": capabilities.get("supports_vision", False),
                "supports_function_calling": capabilities.get("supports_function_calling", False),
                "supports_tool_calling": capabilities.get("supports_tool_calling", False),
                "supports_audio": capabilities.get("supports_audio", False),
                "supports_tts": capabilities.get("supports_tts", False),
                "supports_stt": capabilities.get("supports_stt", False),
                "text_to_speech": capabilities.get("text_to_speech", False),
                "speech_to_text": capabilities.get("speech_to_text", False),
                "audio_generation": capabilities.get("audio_generation", False),
                "audio_transcription": capabilities.get("audio_transcription", False),
            }
        return {}
    except Exception as e:
        logger.warning("Failed to get provider capabilities for %s in ecosystem %s: %s", provider, ecosystem_id, e)
        return {}

def get_ecosystem_capabilities(ecosystem_id: int, provider: str, model: str) -> Optional[Dict[str, Any]]:
    """Get capabilities for specific ecosystem/provider/model."""
    from modules.providers.capabilities import get_ecosystem_capabilities as get_eco_caps
    return get_eco_caps(ecosystem_id, provider, model)

def list_available_providers(ecosystem_id: int = ADMIN_ECOSYSTEM_ID) -> List[str]:
    """List available providers for specific ecosystem using cascading config."""
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        # Return only enabled providers for this ecosystem
        return [
            provider_name for provider_name, config in provider_configs.items()
            if config.get("is_enabled", True)
        ]
    except Exception as e:
        logger.warning(f"Failed to list available providers for ecosystem {ecosystem_id}: {e}")
        return []

def validate_provider_config(provider: str, model: str, **kwargs) -> bool:
    """Validate provider configuration."""
    capabilities = get_capabilities(provider, model)
    if not capabilities:
        return False
    
    # Validate required parameters
    required_params = capabilities.get("required_params", [])
    for param in required_params:
        if param not in kwargs:
            return False
    
    return True

def get_provider_config(provider: str, ecosystem_id: int = ADMIN_ECOSYSTEM_ID) -> Optional[Dict[str, Any]]:
    """Get provider configuration for specific ecosystem using cascading config."""
    logger.debug(
        "get_provider_config called with provider=%s (type=%s), ecosystem_id=%s (type=%s)",
        provider,
        type(provider),
        ecosystem_id,
        type(ecosystem_id),
    )
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.debug("Loading ecosystem settings for ecosystem_id=%s", ecosystem_id)
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        provider_configs = ecosystem_settings.get("provider_configs", {})
        return provider_configs.get(provider)
    except Exception as e:
        logger.warning("Failed to get provider config for %s in ecosystem %s: %s", provider, ecosystem_id, e)
        return None

def get_provider_entrypoint(provider: str) -> Optional[str]:
    """Get the entrypoint for a provider."""
    return _ENTRYPOINTS.get(provider)

def is_provider_available(provider: str) -> bool:
    """Check whether a provider is available to the platform.

    A provider is available if EITHER:

      1. It's in the hardcoded ``_ENTRYPOINTS`` registry (the platform
         ships a client implementation), OR
      2. The admin ecosystem's ``provider_configs`` (cascading config)
         declares it.

    Order matters: ``_ENTRYPOINTS`` first. The comment at the top of
    this file documents that providers like ``ollama`` are listed in
    ``_ENTRYPOINTS`` SPECIFICALLY so the local-models overlay's
    seed-time call to ``ecosystem_api_keys.set_api_key("ollama", ...)``
    succeeds even before admin's provider_configs are populated. The
    previous "check cascading config first, fall back to entrypoints
    on exception" ordering meant that an EMPTY cascading-config
    result returned False without ever consulting the entrypoints —
    which broke local-mode resets with "Provider ollama is not
    supported" until much later in the seed sequence.
    """
    logger.debug("is_provider_available called with provider=%s (type=%s)", provider, type(provider))

    # 1) Authoritative entrypoint list — any provider with a shipped
    #    client implementation is available regardless of cascading
    #    config state. Cheapest check; do it first.
    if provider in _ENTRYPOINTS:
        return True

    # 2) Cascading config fallback — providers configured per-tenant
    #    that don't have a hardcoded entrypoint (e.g. plug-in providers
    #    added via the settings UI).
    try:
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ADMIN_ECOSYSTEM_ID)
        provider_configs = ecosystem_settings.get("provider_configs", {}) or {}
        is_available = provider in provider_configs
        logger.debug("is_provider_available(%s) returning: %s (via cascading config)", provider, is_available)
        return is_available
    except Exception as e:
        logger.warning("Failed to check provider availability from cascading config: %s", e)

    return False

def get_registered_providers() -> List[str]:
    """Get list of registered provider names from cascading config instead of empty _ENTRYPOINTS."""
    logger.debug("get_registered_providers called")
    
    try:
        # Get providers from cascading config instead of empty _ENTRYPOINTS
        from modules.cascading_config import CascadingConfigManager
        config_manager = CascadingConfigManager()
        logger.debug("Loading ecosystem settings for admin ecosystem (default)")
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ADMIN_ECOSYSTEM_ID)  # Use admin ecosystem as default
        provider_configs = ecosystem_settings.get("provider_configs", {})
        
        result = list(provider_configs.keys())
        logger.info("get_registered_providers returning from cascading config: %s", result)
        return result
    except Exception as e:
        logger.warning(f"Failed to get providers from cascading config: {e}")
        # Fallback to _ENTRYPOINTS (which is empty)
        result = list(_ENTRYPOINTS.keys())
        logger.info("get_registered_providers fallback to _ENTRYPOINTS: %s", result)
        return result

def get_entrypoints() -> Dict[str, str]:
    """Get the current entrypoints dictionary."""
    return _ENTRYPOINTS.copy()

# Create a provider registry instance for compatibility
import logging
logger = logging.getLogger(__name__)
logger.info("Creating provider_registry with _ENTRYPOINTS: %s", _ENTRYPOINTS)

# Create a simple object with the functions bound as static methods
class ProviderRegistry:
    @staticmethod
    def get_provider_client(provider: str, **kwargs):
        from modules.providers.factory import get_provider_client as factory_get_provider_client
        return factory_get_provider_client(provider, **kwargs)
    
    @staticmethod
    def get_capabilities(provider: str, model: str):
        from modules.providers.registry import get_capabilities as registry_get_capabilities
        return registry_get_capabilities(provider, model)
    
    @staticmethod
    def get_provider_capabilities(ecosystem_id: int, provider: str):
        from modules.providers.registry import get_provider_capabilities as registry_get_provider_capabilities
        return registry_get_provider_capabilities(ecosystem_id, provider)
    
    @staticmethod
    def get_ecosystem_capabilities(ecosystem_id: int, provider: str, model: str):
        from modules.providers.registry import get_ecosystem_capabilities as registry_get_ecosystem_capabilities
        return registry_get_ecosystem_capabilities(ecosystem_id, provider, model)
    
    @staticmethod
    def list_available_providers(ecosystem_id: int = ADMIN_ECOSYSTEM_ID):
        from modules.providers.registry import list_available_providers as registry_list_available_providers
        return registry_list_available_providers(ecosystem_id)
    
    @staticmethod
    def validate_provider_config(provider: str, model: str, **kwargs):
        from modules.providers.registry import validate_provider_config as registry_validate_provider_config
        return registry_validate_provider_config(provider, model, **kwargs)
    
    @staticmethod
    def get_provider_config(provider: str, ecosystem_id: int = ADMIN_ECOSYSTEM_ID):
        from modules.providers.registry import get_provider_config as registry_get_provider_config
        return registry_get_provider_config(provider, ecosystem_id)
    
    @staticmethod
    def get_provider_entrypoint(provider: str):
        from modules.providers.registry import get_provider_entrypoint as registry_get_provider_entrypoint
        return registry_get_provider_entrypoint(provider)
    
    @staticmethod
    def is_provider_available(provider: str):
        from modules.providers.registry import is_provider_available as registry_is_provider_available
        return registry_is_provider_available(provider)
    
    @staticmethod
    def get_registered_providers():
        from modules.providers.registry import get_registered_providers as registry_get_registered_providers
        return registry_get_registered_providers()
    
    @staticmethod
    def get_entrypoints():
        from modules.providers.registry import get_entrypoints as registry_get_entrypoints
        return registry_get_entrypoints()

provider_registry = ProviderRegistry() 