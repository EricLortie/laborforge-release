"""
LiteLLM Configuration Manager for LaborForge

This module handles proper LiteLLM configuration following best practices:
- Environment variable setup
- Provider-specific configuration
- Multi-tenant API key management
- Model name normalization
"""

import os
import logging
from typing import Dict, Any, Optional
from modules.cascading_config import CascadingConfigManager
from modules.ecosystem_api_keys import ecosystem_api_key_manager

logger = logging.getLogger(__name__)

class LiteLLMConfigManager:
    """Manages LiteLLM configuration following best practices."""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
        self.ecosystem_config = self._get_ecosystem_config()
    
    def _get_ecosystem_config(self) -> Dict[str, Any]:
        """Get ecosystem-specific configuration."""
        ecosystem_settings = self.config_manager.get_all_settings_for_ecosystem(self.ecosystem_id)
        return ecosystem_settings.get("provider_configs", {})
    
    def setup_provider(self, provider: str) -> Dict[str, Any]:
        """
        Setup LiteLLM configuration for a specific provider.
        Returns the configuration used for this provider.
        """
        provider_config = self.ecosystem_config.get(provider, {})
        
        # Get API key for this provider
        api_key = self._get_api_key(provider)
        
        # Setup provider-specific environment variables
        env_vars = self._setup_provider_env_vars(provider, api_key, provider_config)
        
        # Setup provider-specific configuration
        config = self._setup_provider_config(provider, provider_config)
        
        logger.info(f"LiteLLM setup for {provider}: API key={'***' if api_key else 'None'}, env_vars={list(env_vars.keys())}")
        
        return {
            "provider": provider,
            "api_key": api_key,
            "env_vars": env_vars,
            "config": config
        }
    
    def _get_api_key(self, provider: str) -> Optional[str]:
        """Get API key for provider from ecosystem configuration.
        
        Uses UnifiedCredentialService which provides cascading:
        ecosystem-specific -> admin ecosystem -> not found
        """
        try:
            from modules.database import SessionLocal
            from modules.services.credential_service import UnifiedCredentialService
            
            db = SessionLocal()
            try:
                credential_service = UnifiedCredentialService(db, self.ecosystem_id)
                return credential_service.get_provider_api_key(provider)
            finally:
                db.close()
        except Exception as e:
            logger.warning(f"Failed to get API key for {provider}: {e}")
            return None
    
    def _setup_provider_env_vars(self, provider: str, api_key: str, provider_config: Dict[str, Any]) -> Dict[str, str]:
        """Setup environment variables for provider following LiteLLM best practices."""
        env_vars = {}

        # Gemini can be routed through Vertex AI depending on environment variables.
        # If the user selected provider="gemini", we should force direct API usage by clearing
        # Vertex-specific environment variables regardless of whether a Gemini key is present.
        # This prevents confusing failures where LiteLLM attempts Vertex auth unintentionally.
        if provider == "gemini":
            vertex_vars = [
                "DEFAULT_VERTEXAI_PROJECT",
                "DEFAULT_VERTEXAI_LOCATION",
                "DEFAULT_GOOGLE_APPLICATION_CREDENTIALS",
                # Common Google ADC env var name as well (defensive; LiteLLM may check it)
                "GOOGLE_APPLICATION_CREDENTIALS",
            ]
            for var in vertex_vars:
                if var in os.environ:
                    del os.environ[var]
                    logger.info("Cleared Vertex AI environment variable for gemini provider: %s", var)

        if not api_key:
            return env_vars
        
        # Provider-specific environment variable mapping
        # LiteLLM env var names: https://docs.litellm.ai/docs/providers
        provider_env_mapping = {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "gemini": "GOOGLE_API_KEY",
            "ollama": "OLLAMA_API_BASE",
            "openrouter": "OPENROUTER_API_KEY",
            "huggingface": "HUGGINGFACE_API_KEY",
            "mistral": "MISTRAL_API_KEY",
            "cohere": "COHERE_API_KEY",
            "together": "TOGETHERAI_API_KEY",  # LiteLLM prefers TOGETHERAI_API_KEY
            "perplexity": "PERPLEXITYAI_API_KEY",  # Note: with 'AI' suffix
            "groq": "GROQ_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "azure": "AZURE_API_KEY",
            "bedrock": None,  # Uses AWS credentials, not a single API key
            "voyage": "VOYAGE_API_KEY",
            "replicate": "REPLICATE_API_KEY",
        }

        env_key = provider_env_mapping.get(provider)
        if env_key:
            if provider == "ollama":
                # For Ollama, set the base URL instead of API key
                endpoint = self._get_ollama_endpoint(provider_config)
                if endpoint:
                    os.environ[env_key] = endpoint
                    env_vars[env_key] = endpoint
            else:
                # For other providers, set the API key
                os.environ[env_key] = api_key
                env_vars[env_key] = api_key

        # Azure requires additional environment variables
        if provider == "azure":
            config_data = provider_config.get("config_data", {})
            if config_data.get("api_base"):
                os.environ["AZURE_API_BASE"] = config_data["api_base"]
                env_vars["AZURE_API_BASE"] = config_data["api_base"]
            if config_data.get("api_version"):
                os.environ["AZURE_API_VERSION"] = config_data["api_version"]
                env_vars["AZURE_API_VERSION"] = config_data["api_version"]

        # Bedrock uses AWS credentials
        if provider == "bedrock":
            config_data = provider_config.get("config_data", {})
            if config_data.get("aws_access_key_id"):
                os.environ["AWS_ACCESS_KEY_ID"] = config_data["aws_access_key_id"]
                env_vars["AWS_ACCESS_KEY_ID"] = "***"
            if config_data.get("aws_secret_access_key"):
                os.environ["AWS_SECRET_ACCESS_KEY"] = config_data["aws_secret_access_key"]
                env_vars["AWS_SECRET_ACCESS_KEY"] = "***"
            if config_data.get("aws_region_name"):
                os.environ["AWS_REGION_NAME"] = config_data["aws_region_name"]
                env_vars["AWS_REGION_NAME"] = config_data["aws_region_name"]

        return env_vars
    
    def _get_ollama_endpoint(self, provider_config: Dict[str, Any]) -> Optional[str]:
        """Get Ollama endpoint from provider configuration."""
        # Check custom endpoint first
        custom_endpoint = provider_config.get("custom_endpoint")
        if custom_endpoint:
            return custom_endpoint
        
        # Check config_data
        config_data = provider_config.get("config_data", {})
        base_url = config_data.get("base_url")
        if base_url:
            return base_url
        
        # Default endpoint
        return "http://host.docker.internal:11434"
    
    def _setup_provider_config(self, provider: str, provider_config: Dict[str, Any]) -> Dict[str, Any]:
        """Setup provider-specific configuration."""
        config = {}

        # Get custom configuration
        custom_config = provider_config.get("custom_config", {})
        config_data = provider_config.get("config_data", {})

        # Merge configurations
        config.update(custom_config)
        config.update(config_data)

        # Provider-specific configuration
        # Each provider may need specific api_base, extra_headers, or other settings
        if provider == "ollama":
            # ALWAYS set api_base for Ollama (required for Docker to reach host.docker.internal)
            # LiteLLM handles the path portion automatically (/v1/chat/completions, /api/embeddings, etc.)
            ollama_endpoint = self._get_ollama_endpoint(provider_config)
            if ollama_endpoint:
                config["api_base"] = ollama_endpoint
            else:
                # Fallback to default (should rarely happen as _get_ollama_endpoint has a default)
                config["api_base"] = "http://host.docker.internal:11434"

        elif provider == "openai":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # OpenAI doesn't need api_base for default endpoint

        elif provider == "anthropic":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # Anthropic doesn't need api_base for default endpoint

        elif provider == "openrouter":
            # OpenRouter requires HTTP-Referer and X-Title headers for all requests
            # Without these, requests fail with 401 "No cookie auth credentials found"
            http_referer = self._get_openrouter_referer()
            x_title = config.get("x_title", "LaborForge")

            config["extra_headers"] = {
                "HTTP-Referer": http_referer,
                "X-Title": x_title,
            }
            logger.info(f"OpenRouter extra_headers configured: HTTP-Referer={http_referer}, X-Title={x_title}")

        elif provider == "azure":
            # Azure OpenAI requires api_base and api_version
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            if config.get("api_version"):
                config["api_version"] = config["api_version"]
            else:
                # Default to a recent stable API version
                config["api_version"] = "2024-02-15-preview"

        elif provider == "mistral":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # Mistral default: https://api.mistral.ai/v1

        elif provider == "cohere":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # Cohere default: https://api.cohere.ai/v1

        elif provider == "together":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # Together default: https://api.together.xyz/v1

        elif provider == "groq":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # Groq default: https://api.groq.com/openai/v1

        elif provider == "huggingface":
            # HuggingFace inference endpoints require api_base
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            elif config.get("inference_endpoint"):
                config["api_base"] = config["inference_endpoint"]
            # Note: HuggingFace Inference API vs Inference Endpoints have different URLs

        elif provider == "bedrock":
            # Bedrock uses AWS region-specific endpoints
            if config.get("aws_region_name"):
                config["aws_region_name"] = config["aws_region_name"]

        elif provider == "perplexity":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # Perplexity default: https://api.perplexity.ai

        elif provider == "deepseek":
            if config.get("base_url"):
                config["api_base"] = config["base_url"]
            # DeepSeek default: https://api.deepseek.com/v1

        return config

    def _get_openrouter_referer(self) -> str:
        """Get the HTTP-Referer URL for OpenRouter requests."""
        # Check environment variables in order of preference
        for env_var in ["FRONTEND_URL", "APP_URL", "BASE_URL"]:
            value = os.environ.get(env_var)
            if value:
                return value

        # Environment-aware default fallback
        environment = os.environ.get("ENVIRONMENT", "development")
        if environment == "production":
            return "https://laborforge.io"
        return "http://localhost:5173"
    
    def normalize_model_name(self, provider: str, model_name: str) -> str:
        """
        Normalize model name for LiteLLM compatibility.
        Follows LiteLLM's standard model naming conventions.
        """
        # For Ollama, preserve the full model name (organization/model)
        if provider == "ollama":
            # Don't modify Ollama model names - they should be used as-is
            pass
        elif "/" in model_name and not model_name.startswith(f"{provider}/"):
            # OpenRouter: vendor/model strings (e.g. openai/gpt-5-mini) are the native model
            # id; never strip to the last segment or LiteLLM mis-routes to the wrong API.
            if provider == "openrouter":
                pass
            elif model_name.startswith(("openai/", "anthropic/", "gemini/", "mistral/", "openrouter/")):
                # Remove any existing provider prefix for other providers
                model_name = model_name.split("/")[-1]
        
        # Apply provider-specific normalization
        if provider == "gemini":
            # Gemini uses gemini/ prefix for direct API
            if not model_name.startswith("gemini/"):
                return f"gemini/{model_name}"
            return model_name
        
        elif provider == "ollama":
            # Ollama: route chat/vision/tool-calling through `ollama_chat/` (uses
            # /api/chat which honors the `tools` parameter and returns proper
            # tool_calls). The legacy `ollama/` prefix routes to /api/generate
            # which can't do function calling — agents end up emitting JSON
            # blobs instead of structured tool calls.
            if model_name.startswith("ollama/") and not model_name.startswith("ollama_chat/"):
                model_name = model_name.replace("ollama/", "ollama_chat/", 1)
            elif not model_name.startswith("ollama_chat/"):
                return f"ollama_chat/{model_name}"
            return model_name
        
        elif provider == "openai":
            # OpenAI uses openai/ prefix
            if not model_name.startswith("openai/"):
                return f"openai/{model_name}"
            return model_name
        
        elif provider == "anthropic":
            # Anthropic uses anthropic/ prefix
            if not model_name.startswith("anthropic/"):
                return f"anthropic/{model_name}"
            return model_name
        
        elif provider == "openrouter":
            # OpenRouter uses openrouter/ prefix
            if not model_name.startswith("openrouter/"):
                return f"openrouter/{model_name}"
            return model_name
        
        elif provider == "huggingface":
            # HuggingFace models use the format: huggingface/organization/model-name
            # Trust the model names from list_models() and just add huggingface/ prefix
            logger.info(f"🔍 HUGGINGFACE NORMALIZATION: Input model_name: '{model_name}'")
            if not model_name.startswith("huggingface/"):
                normalized = f"huggingface/{model_name}"
                logger.info(f"🔍 HUGGINGFACE NORMALIZATION: Normalized to: '{normalized}'")
                return normalized
            logger.info(f"🔍 HUGGINGFACE NORMALIZATION: Already has prefix: '{model_name}'")
            return model_name
        
        elif provider == "mistral":
            # Mistral uses mistral/ prefix
            if not model_name.startswith("mistral/"):
                return f"mistral/{model_name}"
            return model_name
        
        elif provider == "ollama":
            # Ollama uses ollama/ prefix like other providers
            if not model_name.startswith("ollama/"):
                return f"ollama/{model_name}"
            return model_name
        
        # For other providers, add provider prefix
        if not model_name.startswith(f"{provider}/"):
            return f"{provider}/{model_name}"
        
        return model_name
    
    def get_provider_capabilities(self, provider: str) -> Dict[str, Any]:
        """Get provider capabilities from configuration."""
        try:
            from modules.providers.registry import provider_registry
            return provider_registry.get_provider_capabilities(self.ecosystem_id, provider)
        except Exception as e:
            logger.warning(f"Failed to get capabilities for {provider}: {e}")
            return {
                "supports_streaming": True,
                "supports_embeddings": True,
                "supports_vision": False,
                "supports_function_calling": True,
                "supports_tool_calling": True
            }


def ensure_litellm_provider_ready(*, ecosystem_id: int, provider: Optional[str], model: Optional[str] = None) -> Dict[str, Any]:
    """
    Ensure this process is configured to call LiteLLM for the given provider.

    Why this exists:
    - Interactive chat usually initializes a provider client that calls LiteLLMConfigManager.setup_provider(),
      which sets env vars like OPENROUTER_API_KEY.
    - Some non-chat paths (workflows, background services) call `litellm.*` directly and therefore may run
      without those env vars set, causing OpenRouter to fall back to cookie auth and fail.

    This helper is intentionally provider-agnostic:
    - It only sets env vars if the credential exists for that ecosystem.
    - It also installs the LiteLLM prefix/priority guard so direct litellm calls get the same protections.
    """
    # Best-effort provider inference from model prefix if provider isn't provided.
    provider_key: str = (provider or "").strip().lower()
    if (not provider_key) and isinstance(model, str) and "/" in model:
        provider_key = model.split("/", 1)[0].strip().lower()
    if not provider_key:
        provider_key = "unknown"

    # Ensure our global LiteLLM wrappers are installed (safe to call multiple times).
    try:
        from modules.providers.litellm_prefix_guard import install_prefix_guard
        install_prefix_guard()
    except Exception:
        # Never fail a call path due to guard installation.
        pass

    # Ensure the LiteLLM cost callback is registered so every completion
    # produces a UnifiedCostRecord. Idempotent.
    try:
        from modules.providers.litellm_cost_callback import install_cost_callback
        install_cost_callback()
    except Exception:
        pass

    # Guard against litellm ollama_chat JSON+function-call AttributeError on
    # multi-turn chat when tools are bound. Idempotent; also installed at API
    # startup and in Celery workers.
    try:
        from modules.providers.litellm_ollama_chat_patch import install_ollama_chat_patch
        install_ollama_chat_patch()
    except Exception:
        pass

    # Apply provider env var configuration (api key, endpoints, etc.) for this process.
    try:
        mgr = LiteLLMConfigManager(ecosystem_id)
        return mgr.setup_provider(provider_key)
    except Exception:
        return {"provider": provider_key, "api_key": None, "env_vars": {}, "config": {}}
