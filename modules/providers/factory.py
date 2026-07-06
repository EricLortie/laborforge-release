# modules/providers/factory.py
from typing import Dict, Any, Optional
from modules.providers.base import BaseLLMClient
from modules.providers.registry import provider_registry
# Note: ecosystem_api_key_manager is used by get_available_providers and validate_provider_setup
# These functions will be migrated to use UnifiedCredentialService in a future update
from modules.ecosystem_api_keys import ecosystem_api_key_manager

# Allowlist of providers that produce a text-generation LLM client. This is the
# canonical answer to "is this provider an LLM?" — anchored on the dispatch
# table below and the LiteLLM unified router. Any provider name registered as
# an API key in the platform that is NOT in this set (heygen, elevenlabs,
# tavily, sendgrid, …) is by construction not a text-gen LLM.
#
# Adding a new LLM provider: extend this set AND add a branch in get_llm_client
# (or rely on LiteLLM dispatch). Adding a non-LLM API integration: do nothing
# here — the default exclusion is correct.
TEXT_GENERATION_PROVIDERS: frozenset[str] = frozenset({
    "openai",
    "anthropic",
    "gemini",
    "ollama",
    "openrouter",
    "huggingface",
    "mistral",
    "cohere",
    "together",
    "perplexity",
    "groq",
    "deepseek",
})


def is_text_generation_provider(provider: Optional[str]) -> bool:
    """Return True iff `provider` resolves to a text-generation LLM client.

    Single source of truth used by the fallback service, the graph factory's
    LLM resolver, and the self-healing integrity check. Tolerant of None /
    casing / whitespace so callers can pass `agent.provider` directly.
    """
    if not provider:
        return False
    return provider.strip().lower() in TEXT_GENERATION_PROVIDERS


# Local, self-hosted LLM backends that serve without any API key. These are the
# "always available for free" providers that make local-first operation
# resilient to a cloud provider's account going down: they need no credential,
# so callers that gate on `has_api_key` must treat them as available, and the
# background/health machinery can fall back to them when a paid cloud circuit
# opens. `openai_compatible` covers LocalAI/LM Studio style OpenAI-shaped
# endpoints reached via a base_url.
KEYLESS_LOCAL_PROVIDERS: frozenset[str] = frozenset({
    "ollama",
    "localai",
    "openai_compatible",
    "lmstudio",
})


def is_keyless_local_provider(provider: Optional[str]) -> bool:
    """Return True iff `provider` is a local backend that serves without a key.

    Tolerant of None / casing / whitespace so callers can pass a raw
    `agent.provider` / config value directly.
    """
    if not provider:
        return False
    return provider.strip().lower() in KEYLESS_LOCAL_PROVIDERS

def get_provider_client(provider: str, cfg: Dict[str, Any], ecosystem_id: int = 1, use_litellm: bool = True, **kwargs) -> BaseLLMClient:
    """
    Create a provider client for non-chat use cases (e.g., listing models/capabilities).
    Ensures provider-specific clients receive API keys and custom_config.
    
    Uses UnifiedCredentialService for credential retrieval with cascading support.
    """
    from modules.database import SessionLocal
    from modules.services.credential_service import UnifiedCredentialService, CredentialExpiredError

    # Deepgram: used for STT model listing and capability detection
    if provider == "deepgram":
        db = SessionLocal()
        try:
            credential_service = UnifiedCredentialService(db, ecosystem_id)
            creds = credential_service.get_provider_credentials(provider)
            if creds.is_expired:
                raise CredentialExpiredError(provider, creds.expires_at)
            api_key = creds.api_key
            custom_config = creds.custom_config or {}
            
            # provider base_url from cfg.config_data if present
            base_url = creds.custom_endpoint
            if not base_url and isinstance(cfg, dict):
                base_url = (cfg.get('config_data') or {}).get('base_url')
        finally:
            db.close()

        from modules.providers.deepgram import Client as DeepgramClient
        # Avoid passing duplicate base_url via both named arg and custom_config
        if isinstance(custom_config, dict) and "base_url" in custom_config:
            try:
                custom_config = dict(custom_config)
                custom_config.pop("base_url", None)
            except Exception:
                pass
        return DeepgramClient(api_key=api_key, base_url=base_url or "https://api.deepgram.com/v1", **custom_config)

    # ElevenLabs (voice) - primarily for TTS listing; keep parity
    if provider == "elevenlabs":
        db = SessionLocal()
        try:
            credential_service = UnifiedCredentialService(db, ecosystem_id)
            creds = credential_service.get_provider_credentials(provider)
            if creds.is_expired:
                raise CredentialExpiredError(provider, creds.expires_at)
            api_key = creds.api_key
            custom_config = creds.custom_config or {}

            # Base URL from creds or cfg if available
            endpoint = creds.custom_endpoint
            if not endpoint and isinstance(cfg, dict):
                endpoint = (cfg.get('config_data') or {}).get('base_url')
        finally:
            db.close()
        from modules.providers.elevenlabs import Client as ElevenLabsClient
        return ElevenLabsClient(api_key=api_key, base_url=endpoint or "https://api.elevenlabs.io/v1", custom_config=custom_config)

    # Fallback to LLM client creation for other providers
    # IMPORTANT: Use keyword arguments to avoid positional mixups (agent_id vs use_litellm).
    return get_llm_client(provider, cfg, ecosystem_id=ecosystem_id, agent_id=None, use_litellm=use_litellm)

def get_llm_client(
    provider: str,
    cfg: Dict[str, Any],
    ecosystem_id: int = 1,
    agent_id: Optional[int] = None,
    use_litellm: bool = True,
    check_health: bool = False,
    model: Optional[str] = None,
) -> BaseLLMClient:
    """
    Dynamically create LLM client using UnifiedCredentialService and provider registry.
    Defaults to ecosystem 1 (admin ecosystem) for system operations.

    Credentials are resolved with cascading: ecosystem-specific -> admin ecosystem -> not found.

    Args:
        provider: Provider name (e.g., "openai", "anthropic", "openrouter")
        cfg: Configuration dictionary
        ecosystem_id: Ecosystem ID for credential lookup
        agent_id: Optional agent ID for context
        use_litellm: Whether to use LiteLLM wrapper
        check_health: If True, check provider health before creating client
        model: Optional model name for health check
    """
    import logging
    logger = logging.getLogger(__name__)

    # Check provider health if requested (P1.2)
    # This is an opt-in check that callers can use to fail fast
    if check_health:
        try:
            from modules.services.provider_health_service import (
                is_provider_healthy,
                ProviderHealthService,
            )

            if not is_provider_healthy(provider, model, ecosystem_id):
                health_service = ProviderHealthService()
                circuit_state = health_service.get_circuit_state(provider, model, ecosystem_id)

                logger.warning(
                    f"[FACTORY_HEALTH] Provider {provider}/{model} circuit is "
                    f"{circuit_state.state.value} (last_error: {circuit_state.last_error_type})"
                )

                # Raise an exception so caller knows to handle this
                from modules.providers.llm_errors import LLMTransientError
                raise LLMTransientError(
                    f"Provider {provider} is currently unavailable "
                    f"(circuit: {circuit_state.state.value})",
                    provider=provider,
                    model=model,
                )
        except ImportError:
            pass  # Health service not available, continue
        except Exception as health_err:
            # Log but don't block on health check errors
            logger.debug(f"[FACTORY_HEALTH] Health check failed: {health_err}")

    # Check if provider should use LiteLLM (unless explicitly disabled)
    if use_litellm and _should_use_litellm(provider):
        return _create_litellm_client(provider, cfg, ecosystem_id, agent_id)
    
    # Get provider configuration from registry
    # Check both provider_configs (ecosystem settings) and _ENTRYPOINTS (registered native providers)
    provider_config = provider_registry.get_provider_config(provider)
    provider_entrypoint = provider_registry.get_provider_entrypoint(provider)
    if not provider_config and not provider_entrypoint:
        raise ValueError(f"Provider {provider} is not supported")
    
    # Normalize cfg structure to handle both formats
    if 'providers_config' not in cfg and 'provider_configs' in cfg:
        # Convert from get_all_settings_for_ecosystem format to expected format
        cfg = {
            'providers_config': {
                pname: {
                    'enabled': pconf.get('is_enabled', True),
                    'endpoint': pconf.get('config_data', {}).get('base_url')
                }
                for pname, pconf in cfg.get('provider_configs', {}).items()
            },
            'providers': cfg.get('provider_configs', {})
        }
    
    # Get provider-specific configuration from settings
    pconf = cfg.get("providers_config", {}).get(provider, {})
    
    # Debug logging for endpoint resolution
    import logging
    logger = logging.getLogger(__name__)
    logger.info("=== FACTORY ENDPOINT RESOLUTION DEBUG ===")
    logger.info("Provider: %s", provider)
    logger.info("providers_config: %s", cfg.get("providers_config", {}))
    logger.info("pconf: %s", pconf)
    
    # Check if provider is disabled
    if pconf and not pconf.get("enabled", True):
        raise RuntimeError(f"Provider {provider} is disabled in settings.")

    # Get credentials using UnifiedCredentialService (with cascading)
    from modules.database import SessionLocal
    from modules.services.credential_service import UnifiedCredentialService, CredentialExpiredError

    db = SessionLocal()
    try:
        credential_service = UnifiedCredentialService(db, ecosystem_id)
        creds = credential_service.get_provider_credentials(provider)

        # Check for expired credentials - raise clear error instead of silent failure
        if creds.is_expired:
            raise CredentialExpiredError(provider, creds.expires_at)

        api_key = creds.api_key
        custom_endpoint = creds.custom_endpoint
        custom_config = creds.custom_config or {}

        if creds.source_ecosystem_id and creds.source_ecosystem_id != ecosystem_id:
            logger.info(f"Using cascaded credentials from ecosystem {creds.source_ecosystem_id}")

    finally:
        db.close()

    # Use custom endpoint if provided, otherwise use provider config
    # Handle both old and new provider config structures
    default_endpoint = None
    if provider_config:
        if hasattr(provider_config, 'base_url'):
            # Old structure with direct base_url attribute
            default_endpoint = provider_config.base_url
        elif isinstance(provider_config, dict) and 'config_data' in provider_config:
            # New structure with config_data dict
            default_endpoint = provider_config.get('config_data', {}).get('base_url')
    
    # Provider-specific default endpoints for native provider clients
    PROVIDER_DEFAULT_ENDPOINTS = {
        "openrouter": "https://openrouter.ai/api/v1",
        "openai": "https://api.openai.com/v1",
        "anthropic": "https://api.anthropic.com",
        "mistral": "https://api.mistral.ai/v1",
    }

    endpoint = custom_endpoint or pconf.get("endpoint") or default_endpoint or PROVIDER_DEFAULT_ENDPOINTS.get(provider)

    logger.info("custom_endpoint: %s", custom_endpoint)
    logger.info("pconf.get('endpoint'): %s", pconf.get("endpoint"))
    logger.info("default_endpoint: %s", default_endpoint)
    logger.info("Final resolved endpoint: %s", endpoint)
    logger.info("=== FACTORY ENDPOINT RESOLUTION COMPLETE ===")
    
    # Get model configuration
    pc = cfg["providers"].get(provider, {})
    chat_model = pc.get("chat_model")
    embedding_model = pc.get("embedding_model")
    reasoning_model = pc.get("reasoning_model")
    
    # Create client based on provider
    if provider == "openai":
        from modules.providers.openai import Client as OpenAIClient
        return OpenAIClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "anthropic":
        from modules.providers.anthropic import Client as AnthropicClient
        return AnthropicClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "gemini":
        from modules.providers.gemini_direct import Client as GeminiClient
        return GeminiClient(
            api_key=api_key
        )

    elif provider == "elevenlabs":
        from modules.providers.elevenlabs import Client as ElevenLabsClient
        return ElevenLabsClient(
            api_key=api_key,
            base_url=endpoint or "https://api.elevenlabs.io/v1",
            custom_config=custom_config
        )

    elif provider == "huggingface":
        from modules.providers.huggingface import Client as HuggingFaceClient
        return HuggingFaceClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "openrouter":
        from modules.providers.openrouter import Client as OpenRouterClient
        return OpenRouterClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "mistral":
        from modules.providers.mistral import Client as MistralClient
        return MistralClient(
            api_key=api_key,
            endpoint=endpoint,
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config
        )

    elif provider == "ollama":
        from modules.providers.ollama import Client as OllamaClient
        models_path = cfg.get("local_dev", {}).get("models_path")
        return OllamaClient(
            endpoint=endpoint,
            models_path=models_path
        )

    elif provider == "deepseek":
        # The DeepSeek client is discovery-focused — it implements
        # list_models() against api.deepseek.com/v1/models so the
        # ModelDiscoveryService can keep the provider_models catalog in
        # sync with reality (model retirements, new releases like V4).
        # Chat completions still route through the LiteLLM unified
        # dispatcher; this client raises NotImplementedError on chat().
        from modules.providers.deepseek import Client as DeepSeekClient
        return DeepSeekClient(
            api_key=api_key,
            endpoint=endpoint or "https://api.deepseek.com/v1",
            chat_model=chat_model,
            embedding_model=embedding_model,
            custom_config=custom_config,
        )

    # NOTE: The following providers do NOT have dedicated client implementations.
    # They should be accessed via OpenRouter using the appropriate model prefix:
    #   - cohere: Use openrouter with "cohere/command-r-plus" or similar
    #   - together: Use openrouter with "together/..." models
    #   - perplexity: Use openrouter with "perplexity/..." models
    #   - groq: Use openrouter with "groq/..." models
    #   - azure: Use openrouter or configure via custom endpoint
    #   - bedrock: Use openrouter or configure via custom endpoint
    #
    # OpenRouter provides unified access to 200+ models across all major providers.
    # See: https://openrouter.ai/models

    else:
        raise ValueError(f"Unknown LLM provider: {provider}")

def get_available_providers(ecosystem_id: int = 1) -> Dict[str, Dict[str, Any]]:
    """
    Get all available providers with their configuration and API key status.
    
    This includes:
    - Traditional providers (OpenAI, Anthropic, etc.) from EcosystemAPIKey table
    - MCP-backed providers (HeyGen, Firecrawl, etc.) from MCPServerDefinitions
    
    MCP-backed providers are flagged with is_mcp_backed=True and include
    additional metadata about their MCP server instance status.
    """
    import logging
    logger = logging.getLogger(__name__)
    logger.info("get_available_providers called with ecosystem_id=%s (type=%s)", ecosystem_id, type(ecosystem_id))
    
    from modules.database import SessionLocal
    from modules.models import MCPServerDefinition, MCPDiscoveredTool
    from modules.mcp.instance_manager import MCP_PROVIDER_MAPPING, get_mcp_instance_for_ecosystem
    
    db = SessionLocal()
    try:
        # Get traditional providers from EcosystemAPIKey table
        result = ecosystem_api_key_manager.get_ecosystem_api_keys(db, ecosystem_id)
        logger.info("Traditional providers: %s", list(result.keys()))
        
        # DEBUG: Show detailed structure of first few traditional providers
        for i, (name, data) in enumerate(list(result.items())[:3]):
            logger.info("Traditional provider #%s '%s':", i + 1, name)
            logger.info("    has_api_key: %s", data.get("has_api_key"))
            logger.info("    is_active: %s", data.get("is_active"))
            logger.info(
                "    provider_info keys: %s",
                list(data.get("provider_info", {}).keys()) if "provider_info" in data else "MISSING",
            )
            if 'provider_info' not in data:
                logger.error("    ERROR: provider_info is MISSING for %s!", name)
                # Avoid dumping potentially sensitive blobs into logs.
                logger.error("    Full data keys: %s", list(data.keys()))
        
        # Get MCP-backed provider definitions that should appear as providers.
        # Shared multi-tenant MCP runtimes still appear as tenant-configurable providers.
        mcp_definitions = db.query(MCPServerDefinition).all()
        
        logger.info("Found %s MCP definitions", len(mcp_definitions))
        
        for definition in mcp_definitions:
            # Check if this MCP server has a provider mapping (e.g., "heygen" → "heygen")
            provider_name = None
            for prov, mcp_name in MCP_PROVIDER_MAPPING.items():
                if mcp_name == definition.name:
                    provider_name = prov
                    break
            
            if not provider_name:
                # This MCP server doesn't have a provider mapping, skip it
                # (e.g., internal infrastructure servers)
                logger.debug(f"  Skipping MCP definition '{definition.name}' - no provider mapping")
                continue
            
            logger.info(f"  Processing MCP provider: {provider_name} (definition: {definition.name})")
            
            # CRITICAL: Check if this provider already exists from ecosystem_api_keys
            # If it does, DON'T overwrite it! Just add MCP metadata AND update capabilities.
            if provider_name in result:
                logger.info("MCP-AUGMENT: Provider '%s' already exists from ecosystem_api_keys", provider_name)
                logger.info(
                    "MCP-AUGMENT: BEFORE augmentation - provider_type: %s",
                    result[provider_name].get("provider_info", {}).get("provider_type"),
                )
                logger.info(
                    "MCP-AUGMENT: BEFORE augmentation - capabilities: %s",
                    result[provider_name].get("provider_info", {}).get("capabilities"),
                )
                
                # Check if ecosystem has an instance of this MCP server
                instance = get_mcp_instance_for_ecosystem(db, ecosystem_id, provider_name)
                
                logger.info("MCP-AUGMENT: Found instance: %s", instance is not None)
                
                # Extract capabilities from MCP definition metadata
                capability_metadata = definition.capability_metadata or {}
                logger.info("MCP-AUGMENT: capability_metadata type: %s", type(capability_metadata))
                logger.info(
                    "MCP-AUGMENT: capability_metadata keys: %s",
                    list(capability_metadata.keys()) if isinstance(capability_metadata, dict) else "NOT A DICT",
                )
                
                capabilities_raw = capability_metadata.get("capabilities", {})
                logger.info(
                    "MCP-AUGMENT: Extracted capabilities_raw: %s (type=%s)",
                    capabilities_raw,
                    type(capabilities_raw).__name__,
                )
                
                # Convert capabilities to Record<string, boolean> for UI display
                # Handle both dict format ({"cap": true}) and list format (["cap1", "cap2"])
                capabilities_ui_format = {}
                if isinstance(capabilities_raw, dict):
                    for key, value in capabilities_raw.items():
                        if isinstance(value, bool):
                            capabilities_ui_format[key] = value
                        elif isinstance(value, (int, float)):
                            capabilities_ui_format[key] = value > 0
                        elif isinstance(value, str):
                            capabilities_ui_format[key] = len(value) > 0
                        else:
                            capabilities_ui_format[key] = bool(value)
                elif isinstance(capabilities_raw, list):
                    # Convert list of capability names to dict with True values
                    for cap in capabilities_raw:
                        if isinstance(cap, str):
                            capabilities_ui_format[cap] = True
                
                logger.info("MCP-AUGMENT: Converted capabilities_ui_format: %s", capabilities_ui_format)
                
                # Determine provider_type from capability_metadata
                provider_capability_type = capability_metadata.get("type", "unknown")
                logger.info("MCP-AUGMENT: Extracted provider_capability_type: %s", provider_capability_type)
                
                # Update provider_info with MCP capabilities and type
                result[provider_name]["provider_info"]["capabilities"] = capabilities_ui_format
                result[provider_name]["provider_info"]["provider_type"] = provider_capability_type
                
                logger.info(
                    "MCP-AUGMENT: AFTER augmentation - provider_type: %s",
                    result[provider_name]["provider_info"]["provider_type"],
                )
                logger.info(
                    "MCP-AUGMENT: AFTER augmentation - capabilities: %s",
                    result[provider_name]["provider_info"]["capabilities"],
                )
                
                # Add MCP metadata without overwriting existing provider data
                result[provider_name]["is_mcp_backed"] = True
                result[provider_name]["mcp_metadata"] = {
                    "definition_id": definition.id,
                    "definition_name": definition.name,
                    "transport_type": definition.transport_type,
                    "is_official": definition.is_official,
                    "instance_id": instance.id if instance else None,
                    "instance_status": instance.status if instance else "not_configured",
                    "instance_enabled": instance.enabled if instance else False,
                    "last_health_check": instance.last_health_check.isoformat() if instance and instance.last_health_check else None,
                    "discovered_tool_count": db.query(MCPDiscoveredTool).filter(
                        MCPDiscoveredTool.server_instance_id == instance.id
                    ).count() if instance else 0
                }
                
                logger.info(f"    Augmented existing provider '{provider_name}' with MCP metadata and {len(capabilities_ui_format)} capabilities")
                continue
            
            # Provider doesn't exist from ecosystem_api_keys, so this is MCP-only
            # Check if ecosystem has an instance of this MCP server
            instance = get_mcp_instance_for_ecosystem(db, ecosystem_id, provider_name)
            
            # Extract capabilities from definition metadata
            capability_metadata = definition.capability_metadata or {}
            capabilities_raw = capability_metadata.get("capabilities", {})
            
            # Convert capabilities to Record<string, boolean> for UI display
            # Frontend expects: { "video_generation": true, "text_to_video": true, ... }
            # Handle both dict format ({"cap": true}) and list format (["cap1", "cap2"])
            capabilities_ui_format = {}
            if isinstance(capabilities_raw, dict):
                for key, value in capabilities_raw.items():
                    # Convert to boolean: True if value is True, or if it's a numeric > 0
                    if isinstance(value, bool):
                        capabilities_ui_format[key] = value
                    elif isinstance(value, (int, float)):
                        capabilities_ui_format[key] = value > 0
                    elif isinstance(value, str):
                        capabilities_ui_format[key] = len(value) > 0
                    else:
                        capabilities_ui_format[key] = bool(value)
            elif isinstance(capabilities_raw, list):
                # Convert list of capability names to dict with True values
                for cap in capabilities_raw:
                    if isinstance(cap, str):
                        capabilities_ui_format[cap] = True
            
            # Determine provider_type from capability_metadata or use "mcp" as default
            provider_capability_type = capability_metadata.get("type", "mcp")
            
            # Add NEW MCP-only provider to result
            # MUST match the data structure from ecosystem_api_key_manager.get_ecosystem_api_keys()
            result[provider_name] = {
                "has_api_key": instance is not None,
                "is_active": instance is not None and instance.enabled,
                "custom_endpoint": None,  # MCP servers don't use custom endpoints
                "custom_config": instance.secrets if instance else {},
                "provider_info": {
                    "display_name": definition.display_name,
                    "provider_type": provider_capability_type,  # "video_generation", "content_extraction", etc.
                    "capabilities": capabilities_ui_format  # Record<string, boolean> for UI
                },
                "is_mcp_backed": True,  # Flag for frontend to show MCP badge
                "mcp_metadata": {
                    "definition_id": definition.id,
                    "definition_name": definition.name,
                    "transport_type": definition.transport_type,
                    "is_official": definition.is_official,
                    "instance_id": instance.id if instance else None,
                    "instance_status": instance.status if instance else "not_configured",
                    "instance_enabled": instance.enabled if instance else False,
                    "last_health_check": instance.last_health_check.isoformat() if instance and instance.last_health_check else None,
                    "discovered_tool_count": db.query(MCPDiscoveredTool).filter(
                        MCPDiscoveredTool.server_instance_id == instance.id
                    ).count() if instance else 0
                }
            }
            
            logger.info(f"    Added NEW MCP-only provider '{provider_name}': has_instance={instance is not None}, status={instance.status if instance else 'not_configured'}")
        
        logger.info("get_available_providers final result: %s", list(result.keys()))
        
        # DEBUG: Show final structure of first few providers to verify correctness
        logger.info("FINAL DATA STRUCTURE CHECK:")
        for i, (name, data) in enumerate(list(result.items())[:5]):
            logger.info("  Provider #%s '%s':", i + 1, name)
            logger.info("    has_api_key: %s", data.get("has_api_key"))
            logger.info("    is_active: %s", data.get("is_active"))
            if 'provider_info' in data:
                pinfo = data['provider_info']
                logger.info("    provider_info.display_name: %s", pinfo.get("display_name"))
                logger.info("    provider_info.provider_type: %s", pinfo.get("provider_type"))
                logger.info(
                    "    provider_info.capabilities: %s with %s items",
                    type(pinfo.get("capabilities")),
                    len(pinfo.get("capabilities", {})),
                )
            else:
                logger.error("    ERROR: NO provider_info!")
        
        return result
    finally:
        db.close()

def validate_provider_setup(provider: str, ecosystem_id: int = 1) -> Dict[str, Any]:
    """Validate if a provider is properly configured for an ecosystem."""
    from modules.database import SessionLocal, EcosystemAPIKey
    import requests
    
    db = SessionLocal()
    try:
        has_key = ecosystem_api_key_manager.has_api_key(db, ecosystem_id, provider)
        provider_config = provider_registry.get_provider_config(provider)
        
        # Special handling for Ollama - check if local server is accessible
        if provider == "ollama":
            # Get the configured endpoint from provider config
            if hasattr(provider_config, 'base_url'):
                # Old structure with direct base_url attribute
                endpoint = provider_config.base_url
            elif isinstance(provider_config, dict) and 'config_data' in provider_config:
                # New structure with config_data dict
                endpoint = provider_config.get('config_data', {}).get('base_url')
            else:
                # No endpoint configured - this should fail
                return {
                    "provider": provider,
                    "has_api_key": True,  # Ollama doesn't need API key
                    "is_supported": provider_config is not None,
                    "is_accessible": False,
                    "endpoint": None,
                    "models_count": 0,
                    "config": provider_config.__dict__ if provider_config else None,
                    "capabilities": provider_registry.get_provider_capabilities(ecosystem_id, provider) if provider_config else {},
                    "error": "No endpoint configured for Ollama provider"
                }
            
            # Test if Ollama server is accessible
            try:
                response = requests.get(f"{endpoint}/api/tags", timeout=5)
                is_accessible = response.status_code == 200
                models_count = len(response.json().get("models", [])) if is_accessible else 0
            except:
                is_accessible = False
                models_count = 0
            
            return {
                "provider": provider,
                "has_api_key": True,  # Ollama doesn't need API key
                "is_supported": provider_config is not None,
                "is_accessible": is_accessible,
                "endpoint": endpoint,
                "models_count": models_count,
                "config": provider_config.__dict__ if provider_config else None,
                "capabilities": provider_registry.get_provider_capabilities(ecosystem_id, provider) if provider_config else {}
            }
        else:
            return {
                "provider": provider,
                "has_api_key": has_key,
                "is_supported": provider_config is not None,
                "config": provider_config.__dict__ if provider_config else None,
                "capabilities": provider_registry.get_provider_capabilities(ecosystem_id, provider) if provider_config else {}
            }
    finally:
        db.close()


def _should_use_litellm(provider: str) -> bool:
    """Determine if provider should use LiteLLM."""
    return provider in TEXT_GENERATION_PROVIDERS


def _create_litellm_client(provider: str, cfg: Dict[str, Any], ecosystem_id: int, agent_id: Optional[int] = None) -> BaseLLMClient:
    """Create LiteLLM-based client using the new unified architecture."""
    try:
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider
        
        # Create LiteLLM unified provider
        return LiteLLMUnifiedProvider(
            provider=provider,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            **cfg
        )
    except ImportError as e:
        raise ImportError(f"LiteLLM is required for {provider} provider: {e}")
    except Exception as e:
        raise RuntimeError(f"Failed to create LiteLLM client for {provider}: {e}")


def _extract_model_from_config(provider: str, cfg: Dict[str, Any]) -> str:
    """Extract model name from configuration - now handled by UnifiedModelResolver."""
    # This method is no longer needed as UnifiedModelResolver handles model resolution
    # But we keep it for backward compatibility
    providers = cfg.get("providers", {})
    provider_config = providers.get(provider, {})

    # Try different model keys
    model = (provider_config.get("chat_model") or
             provider_config.get("embedding_model") or
             provider_config.get("reasoning_model"))

    if not model:
        # Let the ModelResolver handle this
        return None

    return model


