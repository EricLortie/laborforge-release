"""
Unified Capability Detection System

This module provides runtime capability detection for different providers and models,
replacing hardcoded model names with dynamic capability testing.
"""

import logging
import requests
import json
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)

class CapabilityType(Enum):
    """Standard capability types across all providers."""
    FUNCTION_CALLING = "function_calling"
    TOOL_USE = "tool_use"
    REASONING = "reasoning"
    STRUCTURED_OUTPUT = "structured_output"
    STREAMING = "streaming"
    VISION = "vision"
    AUDIO = "audio"
    EMBEDDINGS = "embeddings"
    MULTIMODAL = "multimodal"
    CODE_GENERATION = "code_generation"

@dataclass
class CapabilityInfo:
    """Information about a specific capability."""
    name: str
    description: str
    supported: bool
    confidence: float  # 0.0 to 1.0
    detection_method: str  # "api_test", "documentation", "model_name", "fallback"
    last_updated: datetime
    metadata: Dict[str, Any]

class CapabilityDetector:
    """Unified capability detection with runtime testing and caching."""
    
    def __init__(self):
        # Replace in-memory cache with Redis cache manager
        from modules.cache_manager import cache_manager
        self.cache_manager = cache_manager
        self.provider_registry = self._initialize_provider_registry()
        self.detection_methods = self._initialize_detection_methods()
    
    def detect_capabilities(self, provider: str, model: str, ecosystem_id: int = 1) -> Dict[str, bool]:
        """
        Detect capabilities for a provider/model combination by leveraging existing app functionality.
        
        Args:
            provider: Provider name (e.g., "openai", "anthropic")
            model: Model name (e.g., "gpt-4", "claude-3-sonnet")
            ecosystem_id: Ecosystem ID to test provider connectivity (defaults to admin ecosystem)
            
        Returns:
            Dictionary mapping capability names to boolean values
        """
        # Check Redis cache first
        cached_capabilities = self.cache_manager.get_cached_capabilities(provider, model, ecosystem_id)
        if cached_capabilities:
            logger.info(f"Using cached capabilities for {provider}:{model}")
            return cached_capabilities
        
        logger.info(f"Detecting capabilities for {provider}:{model} using ecosystem {ecosystem_id}")
        
        # Test if provider is working by trying to get models
        capabilities = self._test_provider_connectivity(provider, model, ecosystem_id)
        
        # Cache the result in Redis
        self.cache_manager.cache_capabilities(provider, model, capabilities, ecosystem_id)
        
        logger.info(f"Detected capabilities for {provider}:{model}: {capabilities}")
        return capabilities
    
    def _test_provider_connectivity(self, provider: str, model: str, ecosystem_id: int) -> Dict[str, bool]:
        """Test provider connectivity using existing app functionality."""
        try:
            from modules.providers.factory import get_llm_client
            from modules.utils import get_embedding, init_vector_store
            
            # Try to create LLM client (same as the app does)
            from modules.cascading_config import CascadingConfigManager
            
            # Get provider configuration from database
            config_manager = CascadingConfigManager()
            provider_config = config_manager.get_provider_config(ecosystem_id or 1, provider)
            
            # Create a config dict that matches what get_llm_client expects
            cfg = {
                "providers": {
                    provider: {
                        "client_class": provider_config.get("client_class"),
                        "chat_model": provider_config.get("chat_model"),
                        "embedding_model": provider_config.get("embedding_model"),
                        "reasoning_model": provider_config.get("reasoning_model")
                    }
                }
            }
            
            # Rest of the function remains the same
            logger.info(f"Detecting capabilities for provider: {provider}")
            
            try:
                client = get_llm_client(provider, cfg, ecosystem_id=ecosystem_id)
                logger.info(f"Successfully created client for {provider}")
            except Exception as e:
                logger.error(f"Failed to create client for {provider}: {e}")
                return {
                    "text_generation": False,
                    "embedding": False,
                    "image_generation": False,
                    "image_analysis": False,
                    "audio_generation": False,
                    "audio_transcription": False,
                    "video_generation": False,
                    "video_analysis": False,
                    "reasoning": False,
                    "code_generation": False,
                    "multimodal": False
                }
                
            # Test if we can list models (indicates working provider)
            if hasattr(client, 'list_models'):
                models = client.list_models()
                
                # If we can list models, find our specific model and get its capabilities
                if models:
                    target_model = None
                    for m in models:
                        if hasattr(m, 'name') and m.name == model:
                            target_model = m
                            break
                        elif isinstance(m, dict) and m.get('name') == model:
                            target_model = m
                            break
                    
                    if target_model:
                        # Provider is working and model exists - return actual capabilities
                        return self._extract_model_capabilities(provider, target_model)
                    else:
                        # Provider works but model not found - return basic capabilities
                        logger.warning(f"Model {model} not found for provider {provider}")
                        return self._get_basic_provider_capabilities(provider)
                else:
                    # Provider works but no models returned
                    logger.warning(f"No models returned for provider {provider}")
                    return self._get_basic_provider_capabilities(provider)
            else:
                # Provider doesn't support model listing but client was created successfully
                logger.info(f"Provider {provider} doesn't support model listing, assuming basic capabilities")
                return self._get_basic_provider_capabilities(provider)
                
        except Exception as e:
            logger.warning(f"Provider connectivity test failed for {provider}: {e}")
            # Return all False if provider is not working
            return {cap.value: False for cap in CapabilityType}
    
    def _extract_model_capabilities(self, provider: str, model_info) -> Dict[str, bool]:
        """Extract capabilities from model info returned by provider."""
        capabilities = {cap.value: False for cap in CapabilityType}
        
        # Get capabilities from model info
        model_capabilities = []
        if hasattr(model_info, 'capabilities'):
            model_capabilities = model_info.capabilities or []
        elif isinstance(model_info, dict):
            model_capabilities = model_info.get('capabilities', [])
            # OpenRouter normalized flags
            if provider == 'openrouter':
                if model_info.get('supports_function_calling'):
                    capabilities[CapabilityType.FUNCTION_CALLING.value] = True
                    capabilities[CapabilityType.TOOL_USE.value] = True
                if model_info.get('supports_streaming'):
                    capabilities[CapabilityType.STREAMING.value] = True
        
        # Map provider-specific capabilities to our standard ones
        capability_mapping = {
            "streaming": ["streaming", "stream"],
            "function_calling": ["function_calling", "functions", "tools", "function-calling"],
            "tool_use": ["tool_use", "tools", "function_calling", "function-calling"],
            "reasoning": ["reasoning", "logic", "analysis"],
            "structured_output": ["structured_output", "json", "structured"],
            "vision": ["vision", "image", "multimodal"],
            "audio": ["audio", "speech", "tts", "stt"],
            "embeddings": ["embeddings", "embedding", "sentence-similarity"],
            "multimodal": ["multimodal", "vision", "audio"],
            "code_generation": ["code", "programming", "code-generation"]
        }
        
        # Check which capabilities the model supports
        for cap_name, cap_keywords in capability_mapping.items():
            if any(keyword in model_capabilities for keyword in cap_keywords):
                capabilities[cap_name] = True
        
        # Provider-specific defaults (if model has no explicit capabilities)
        if not any(capabilities.values()):
            return self._get_basic_provider_capabilities(provider)
        
        return capabilities
    
    def _get_basic_provider_capabilities(self, provider: str) -> Dict[str, bool]:
        """Get basic capabilities for a working provider (conservative estimates)."""
        capabilities = {cap.value: False for cap in CapabilityType}
        
        # Conservative capabilities that most providers support if they're working
        if provider in ["openai", "anthropic", "gemini", "openrouter", "groq", "deepseek", "mistral"]:
            capabilities.update({
                "streaming": True,
                "reasoning": True,
                "code_generation": True,
                "function_calling": True,
                "tool_use": True,
            })
        elif provider == "ollama":
            capabilities.update({
                "streaming": True,
                "reasoning": True,
                "tool_use": True,
            })
        elif provider == "huggingface":
            capabilities.update({
                "reasoning": True,
                "tool_use": True,
            })
        
        return capabilities
    
    def _runtime_detect_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Test actual model capabilities via API calls."""
        
        try:
            # Get provider-specific detection method
            detection_method = self.detection_methods.get(provider)
            if not detection_method:
                logger.warning(f"No detection method available for provider: {provider}")
                return {}
            
            # Run provider-specific capability tests
            detected_capabilities = detection_method(provider, model, api_key)
            
            # Return detected capabilities if we got any non-empty dict
            if detected_capabilities and isinstance(detected_capabilities, dict) and len(detected_capabilities) > 0:
                return detected_capabilities
            
            return {}
            
        except Exception as e:
            logger.warning(f"Runtime capability detection failed for {provider}:{model}: {e}")
            return {}
    
    def _get_known_capabilities(self, provider: str, model: str) -> Dict[str, bool]:
        """Get known capabilities based on provider and model patterns."""
        capabilities = {cap.value: False for cap in CapabilityType}
        
        # Provider-specific known capabilities
        if provider == "openai":
            capabilities.update(self._get_openai_known_capabilities(model))
        elif provider == "anthropic":
            capabilities.update(self._get_anthropic_known_capabilities(model))
        elif provider == "gemini":
            capabilities.update(self._get_gemini_known_capabilities(model))
        elif provider == "ollama":
            capabilities.update(self._get_ollama_known_capabilities(model))
        elif provider == "huggingface":
            capabilities.update(self._get_huggingface_known_capabilities(model))
        elif provider == "deepseek":
            capabilities.update(self._get_deepseek_known_capabilities(model))
        elif provider == "mistral":
            capabilities.update(self._get_mistral_known_capabilities(model))
        elif provider == "groq":
            capabilities.update(self._get_groq_known_capabilities(model))
        elif provider == "openrouter":
            capabilities.update(self._get_openrouter_known_capabilities(model))
        
        return capabilities
    
    def _get_openai_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known OpenAI model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,  # All OpenAI models support streaming
            CapabilityType.EMBEDDINGS.value: True,  # OpenAI has separate embedding models
        }
        
        # GPT-4 models
        if "gpt-4" in model_lower:
            capabilities.update({
                CapabilityType.FUNCTION_CALLING.value: True,
                CapabilityType.TOOL_USE.value: True,
                CapabilityType.REASONING.value: True,
                CapabilityType.STRUCTURED_OUTPUT.value: True,
                CapabilityType.VISION.value: "vision" in model_lower or "gpt-4o" in model_lower,
                CapabilityType.MULTIMODAL.value: "vision" in model_lower or "gpt-4o" in model_lower,
                CapabilityType.CODE_GENERATION.value: True,
            })
        
        # GPT-3.5 models
        elif "gpt-3.5" in model_lower:
            capabilities.update({
                CapabilityType.FUNCTION_CALLING.value: True,
                CapabilityType.TOOL_USE.value: True,
                CapabilityType.REASONING.value: True,
                CapabilityType.STRUCTURED_OUTPUT.value: True,
                CapabilityType.CODE_GENERATION.value: True,
            })
        
        # Default capabilities for any OpenAI model
        else:
            capabilities.update({
                CapabilityType.REASONING.value: True,
                CapabilityType.CODE_GENERATION.value: True,
            })
        
        return capabilities
    
    def _get_anthropic_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known Anthropic model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
        }
        
        # Claude models
        if "claude" in model_lower:
            capabilities.update({
                CapabilityType.TOOL_USE.value: True,
                CapabilityType.STRUCTURED_OUTPUT.value: True,
                CapabilityType.VISION.value: "vision" in model_lower or "claude-3" in model_lower,
                CapabilityType.MULTIMODAL.value: "vision" in model_lower or "claude-3" in model_lower,
                CapabilityType.CODE_GENERATION.value: True,
            })
        
        return capabilities
    
    def _get_gemini_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known Gemini model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
        }
        
        # Gemini models
        if "gemini" in model_lower:
            capabilities.update({
                CapabilityType.TOOL_USE.value: True,
                CapabilityType.STRUCTURED_OUTPUT.value: True,
                CapabilityType.VISION.value: True,
                CapabilityType.MULTIMODAL.value: True,
                CapabilityType.CODE_GENERATION.value: True,
            })
        
        return capabilities
    
    def _get_ollama_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known Ollama model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
        }
        
        # Llama models
        if "llama" in model_lower:
            capabilities.update({
                CapabilityType.CODE_GENERATION.value: "codellama" in model_lower,
            })
            
            # Llama 3.2+ has better tool support
            if "llama3.2" in model_lower or "llama3.1" in model_lower:
                capabilities.update({
                    CapabilityType.TOOL_USE.value: True,
                })
        
        # Mistral models
        elif "mistral" in model_lower:
            capabilities.update({
                CapabilityType.CODE_GENERATION.value: True,
            })
        
        return capabilities
    
    def _get_huggingface_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known HuggingFace model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.REASONING.value: True,
        }
        
        # Code generation models
        if any(code_model in model_lower for code_model in ["code", "coder", "programming"]):
            capabilities.update({
                CapabilityType.CODE_GENERATION.value: True,
            })
        
        return capabilities
    
    def _get_deepseek_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known DeepSeek model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
            CapabilityType.TOOL_USE.value: True,
            CapabilityType.CODE_GENERATION.value: True,
        }
        
        return capabilities
    
    def _get_mistral_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known Mistral model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
            CapabilityType.TOOL_USE.value: True,
            CapabilityType.CODE_GENERATION.value: True,
        }
        
        return capabilities
    
    def _get_groq_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known Groq model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
        }
        
        return capabilities
    
    def _get_openrouter_known_capabilities(self, model: str) -> Dict[str, bool]:
        """Get known OpenRouter model capabilities."""
        model_lower = model.lower()
        
        capabilities = {
            CapabilityType.STREAMING.value: True,
        }
        
        # OpenRouter supports multiple providers, so capabilities depend on the specific model
        if "gpt-4" in model_lower or "gpt-3.5" in model_lower:
            capabilities.update(self._get_openai_known_capabilities(model))
        elif "claude" in model_lower:
            capabilities.update(self._get_anthropic_known_capabilities(model))
        elif "gemini" in model_lower:
            capabilities.update(self._get_gemini_known_capabilities(model))
        else:
            # Default capabilities for other models
            capabilities.update({
                CapabilityType.REASONING.value: True,
            })
        
        return capabilities
    
    def _initialize_provider_registry(self) -> Dict[str, Any]:
        """Initialize provider registry with supported providers."""
        return {
            "openai": {
                "name": "OpenAI",
                "api_base": "https://api.openai.com/v1",
                "models_endpoint": "/models",
                "capabilities_endpoint": "/models/{model}",
            },
            "anthropic": {
                "name": "Anthropic",
                "api_base": "https://api.anthropic.com",
                "models_endpoint": "/v1/models",
                "capabilities_endpoint": "/v1/models/{model}",
            },
            "gemini": {
                "name": "Google Gemini",
                "api_base": "https://generativelanguage.googleapis.com",
                "models_endpoint": "/v1beta/models",
                "capabilities_endpoint": "/v1beta/models/{model}",
            },
            "ollama": {
                "name": "Ollama",
                "api_base": "http://localhost:11434",
                "models_endpoint": "/api/tags",
                "capabilities_endpoint": "/api/show",
            },
            "huggingface": {
                "name": "HuggingFace",
                "api_base": "https://api-inference.huggingface.co",
                "models_endpoint": "/models",
                "capabilities_endpoint": "/models/{model}",
            },
            "deepseek": {
                "name": "DeepSeek",
                "api_base": "https://api.deepseek.com",
                "models_endpoint": "/v1/models",
                "capabilities_endpoint": "/v1/models/{model}",
            },
            "mistral": {
                "name": "Mistral AI",
                "api_base": "https://api.mistral.ai",
                "models_endpoint": "/v1/models",
                "capabilities_endpoint": "/v1/models/{model}",
            },
            "groq": {
                "name": "Groq",
                "api_base": "https://api.groq.com",
                "models_endpoint": "/openai/v1/models",
                "capabilities_endpoint": "/openai/v1/models/{model}",
            },
            "openrouter": {
                "name": "OpenRouter",
                "api_base": "https://openrouter.ai/api",
                "models_endpoint": "/v1/models",
                "capabilities_endpoint": "/v1/models/{model}",
            },
        }
    
    def _initialize_detection_methods(self) -> Dict[str, callable]:
        """Initialize provider-specific detection methods."""
        return {
            "openai": self._detect_openai_capabilities,
            "anthropic": self._detect_anthropic_capabilities,
            "gemini": self._detect_gemini_capabilities,
            "ollama": self._detect_ollama_capabilities,
            "huggingface": self._detect_huggingface_capabilities,
            "deepseek": self._detect_deepseek_capabilities,
            "mistral": self._detect_mistral_capabilities,
            "groq": self._detect_groq_capabilities,
            "openrouter": self._detect_openrouter_capabilities,
        }
    
    def _detect_openai_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect OpenAI model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/models",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                models_data = response.json()
                model_info = next((m for m in models_data.get("data", []) if m["id"] == model), None)
                
                if model_info:
                    return self._parse_openai_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"OpenAI capability detection failed: {e}")
        
        return {}
    
    def _detect_anthropic_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect Anthropic model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/v1/models",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                models_data = response.json()
                model_info = next((m for m in models_data.get("data", []) if m["id"] == model), None)
                
                if model_info:
                    return self._parse_anthropic_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"Anthropic capability detection failed: {e}")
        
        return {}
    
    def _detect_gemini_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect Gemini model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/v1beta/models",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                models_data = response.json()
                model_info = next((m for m in models_data.get("models", []) if m["name"] == model), None)
                
                if model_info:
                    return self._parse_gemini_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"Gemini capability detection failed: {e}")
        
        return {}
    
    def _detect_ollama_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect Ollama model capabilities via API."""
        try:
            # Get model info
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/api/show",
                params={"name": model},
                timeout=10
            )
            
            if response.status_code == 200:
                model_info = response.json()
                return self._parse_ollama_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"Ollama capability detection failed: {e}")
        
        return {}
    
    def _detect_huggingface_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect HuggingFace model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/models/{model}",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                model_info = response.json()
                return self._parse_huggingface_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"HuggingFace capability detection failed: {e}")
        
        return {}
    
    def _detect_deepseek_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect DeepSeek model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/v1/models",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                models_data = response.json()
                model_info = next((m for m in models_data.get("data", []) if m["id"] == model), None)
                
                if model_info:
                    return self._parse_deepseek_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"DeepSeek capability detection failed: {e}")
        
        return {}
    
    def _detect_mistral_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect Mistral model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/v1/models",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                models_data = response.json()
                model_info = next((m for m in models_data.get("data", []) if m["id"] == model), None)
                
                if model_info:
                    return self._parse_mistral_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"Mistral capability detection failed: {e}")
        
        return {}
    
    def _detect_groq_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect Groq model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/openai/v1/models",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                models_data = response.json()
                model_info = next((m for m in models_data.get("data", []) if m["id"] == model), None)
                
                if model_info:
                    return self._parse_groq_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"Groq capability detection failed: {e}")
        
        return {}
    
    def _detect_openrouter_capabilities(self, provider: str, model: str, api_key: str) -> Dict[str, bool]:
        """Detect OpenRouter model capabilities via API."""
        if not api_key:
            return {}
        
        try:
            headers = {"Authorization": f"Bearer {api_key}"}
            response = requests.get(
                f"{self.provider_registry[provider]['api_base']}/v1/models",
                headers=headers,
                timeout=10
            )
            
            if response.status_code == 200:
                models_data = response.json()
                model_info = next((m for m in models_data.get("data", []) if m["id"] == model), None)
                
                if model_info:
                    return self._parse_openrouter_model_info(model_info)
            
        except Exception as e:
            logger.warning(f"OpenRouter capability detection failed: {e}")
        
        return {}
    
    def _parse_openai_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse OpenAI model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.EMBEDDINGS.value: True,
        }
        
        # Check for function calling support
        if "function_call" in model_info.get("permission", []):
            capabilities[CapabilityType.FUNCTION_CALLING.value] = True
            capabilities[CapabilityType.TOOL_USE.value] = True
        
        # Check for vision support
        if "vision" in model_info.get("id", "").lower():
            capabilities[CapabilityType.VISION.value] = True
            capabilities[CapabilityType.MULTIMODAL.value] = True
        
        # All OpenAI models support reasoning and structured output
        capabilities[CapabilityType.REASONING.value] = True
        capabilities[CapabilityType.STRUCTURED_OUTPUT.value] = True
        capabilities[CapabilityType.CODE_GENERATION.value] = True
        
        return capabilities
    
    def _parse_anthropic_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse Anthropic model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
            CapabilityType.TOOL_USE.value: True,
            CapabilityType.STRUCTURED_OUTPUT.value: True,
            CapabilityType.CODE_GENERATION.value: True,
        }
        
        # Check for vision support
        if "vision" in model_info.get("id", "").lower():
            capabilities[CapabilityType.VISION.value] = True
            capabilities[CapabilityType.MULTIMODAL.value] = True
        
        return capabilities
    
    def _parse_gemini_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse Gemini model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
            CapabilityType.TOOL_USE.value: True,
            CapabilityType.STRUCTURED_OUTPUT.value: True,
            CapabilityType.VISION.value: True,
            CapabilityType.MULTIMODAL.value: True,
            CapabilityType.CODE_GENERATION.value: True,
        }
        
        return capabilities
    
    def _parse_ollama_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse Ollama model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
        }
        
        # Check for code generation
        if "code" in model_info.get("name", "").lower():
            capabilities[CapabilityType.CODE_GENERATION.value] = True
        
        # Check for tool use (available in newer Llama models)
        if "llama3.2" in model_info.get("name", "").lower():
            capabilities[CapabilityType.TOOL_USE.value] = True
        
        return capabilities
    
    def _parse_huggingface_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse HuggingFace model info to extract capabilities."""
        capabilities = {
            CapabilityType.REASONING.value: True,
        }
        
        # Check for code generation
        if "code" in model_info.get("id", "").lower():
            capabilities[CapabilityType.CODE_GENERATION.value] = True
        
        return capabilities
    
    def _parse_deepseek_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse DeepSeek model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
            CapabilityType.TOOL_USE.value: True,
            CapabilityType.CODE_GENERATION.value: True,
        }
        
        return capabilities
    
    def _parse_mistral_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse Mistral model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
            CapabilityType.TOOL_USE.value: True,
            CapabilityType.CODE_GENERATION.value: True,
        }
        
        return capabilities
    
    def _parse_groq_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse Groq model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
            CapabilityType.REASONING.value: True,
        }
        
        return capabilities
    
    def _parse_openrouter_model_info(self, model_info: Dict[str, Any]) -> Dict[str, bool]:
        """Parse OpenRouter model info to extract capabilities."""
        capabilities = {
            CapabilityType.STREAMING.value: True,
        }
        
        # OpenRouter supports multiple providers, so capabilities depend on the specific model
        model_id = model_info.get("id", "").lower()
        
        if "gpt-4" in model_id or "gpt-3.5" in model_id:
            capabilities.update(self._parse_openai_model_info(model_info))
        elif "claude" in model_id:
            capabilities.update(self._parse_anthropic_model_info(model_info))
        elif "gemini" in model_id:
            capabilities.update(self._parse_gemini_model_info(model_info))
        else:
            # Default capabilities for other models
            capabilities[CapabilityType.REASONING.value] = True
        
        return capabilities
    
    def clear_cache(self):
        """Clear the capability cache."""
        # Clear across all ecosystems (capabilities are ecosystem-scoped in keys).
        self.cache_manager.invalidate_capabilities(ecosystem_id=None)
        logger.info("Capability cache cleared")
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        return self.cache_manager.get_cache_stats()

# Global capability detector instance
capability_detector = CapabilityDetector() 