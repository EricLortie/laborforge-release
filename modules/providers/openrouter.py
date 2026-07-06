"""
OpenRouter Provider Implementation
Supports OpenRouter API for accessing multiple LLM providers.
"""

import logging
import requests
import json
import os
from typing import Dict, Any, List, Optional
from modules.providers.base import BaseLLMClient
from modules.providers.llm_errors import (
    LLMAuthenticationError,
    LLMBudgetError,
    LLMTransientError,
)

# Try to import LangChain OpenAI for integration
try:
    from langchain_openai import ChatOpenAI
    _HAS_LANGCHAIN_OPENAI = True
except ImportError:
    _HAS_LANGCHAIN_OPENAI = False
    logger = logging.getLogger(__name__)
    logger.warning("langchain_openai not available - LangChain integration disabled")

logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

class Client(BaseLLMClient):
    """OpenRouter client for chat completion and embeddings."""
    
    def __init__(self, api_key: str, endpoint: str = "https://openrouter.ai/api/v1", 
                 chat_model: Optional[str] = None, embedding_model: Optional[str] = None,
                 custom_config: Optional[Dict[str, Any]] = None):
        """Initialize OpenRouter client."""
        self.api_key = api_key
        self.endpoint = endpoint.rstrip('/')
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.custom_config = custom_config or {}
        
        # Get base URL dynamically from environment or config, with sensible defaults for local dev
        self.base_url = self._get_base_url()
        
        # Required headers for OpenRouter attribution - ensures requests always have valid headers
        self.http_referer = self.custom_config.get("http_referer") or self.base_url
        self.x_title = self.custom_config.get("x_title") or "LaborForge"
        self.request_timeout = self.custom_config.get("request_timeout", 30)
        
        logger.info(f"Initialized OpenRouter client with endpoint: {endpoint}, base_url: {self.base_url}")
    
    def _get_base_url(self) -> str:
        """Get the base URL dynamically from environment or configuration."""
        # First try to get from custom config
        if self.custom_config and "base_url" in self.custom_config:
            return self.custom_config["base_url"]
        
        # Then try environment variables
        import os
        
        # Check for common environment variables
        if os.getenv("FRONTEND_URL"):
            return os.getenv("FRONTEND_URL")
        if os.getenv("APP_URL"):
            return os.getenv("APP_URL")
        if os.getenv("BASE_URL"):
            return os.getenv("BASE_URL")
        
        # Check for Vite environment variables (frontend)
        if os.getenv("VITE_APP_URL"):
            return os.getenv("VITE_APP_URL")
        
        # Final fallback: use a sensible default based on environment
        # OpenRouter uses this for attribution and rate limiting
        environment = os.getenv("ENVIRONMENT", "development")
        if environment == "production":
            default_url = "https://laborforge.io"
        else:
            default_url = "http://localhost:5173"

        logger.debug(f"OpenRouter using default base_url: {default_url} (set BASE_URL/APP_URL/FRONTEND_URL for custom attribution)")
        return default_url
    
    def list_models(self) -> List[Dict[str, Any]]:
        """
        Dynamic discovery from /models and /models/embeddings endpoints.
        Returns normalized entries your UI can render.
        """
        try:
            models = []
            
            # Fetch general models (chat, completion, vision, etc.)
            response = requests.get(
                f"{self.endpoint}/models",
                headers=self._headers(),
                timeout=self.request_timeout,
            )

            if response.status_code != 200:
                logger.error(
                    "OpenRouter /models failed: status=%s body=%s",
                    response.status_code,
                    response.text[:200],
                )
                response.raise_for_status()

            all_models_data = response.json().get("data", [])
            logger.info(f"OpenRouter: Fetched {len(all_models_data)} models from /models")
            
            # Fetch embedding models from dedicated endpoint
            #
            # OpenRouter API note:
            # - Older docs used /models/embeddings
            # - Current API exposes embedding models at /embeddings/models
            # We support both for backwards compatibility.
            embedding_model_ids = set()
            try:
                # Prefer the modern endpoint
                emb_response = requests.get(
                    f"{self.endpoint}/embeddings/models",
                    headers=self._headers(),
                    timeout=self.request_timeout,
                )

                # Back-compat fallback
                if emb_response.status_code == 404:
                    emb_response = requests.get(
                        f"{self.endpoint}/models/embeddings",
                        headers=self._headers(),
                        timeout=self.request_timeout,
                    )

                if emb_response.status_code == 200:
                    embedding_models = emb_response.json().get("data", [])
                    logger.info(
                        "OpenRouter: Fetched %d embedding models from %s",
                        len(embedding_models),
                        "/embeddings/models" if "/embeddings/models" in emb_response.url else "/models/embeddings",
                    )
                    
                    # Add embedding models to the main list
                    for emb_model in embedding_models:
                        model_id = emb_model.get("id", "")
                        if model_id:
                            embedding_model_ids.add(model_id)
                            
                            # Add to all_models_data if not already present
                            if not any(m.get("id") == model_id for m in all_models_data):
                                all_models_data.append(emb_model)
                                logger.debug(f"OpenRouter: Added embedding model {model_id} from /models/embeddings")
                else:
                    logger.warning(
                        "OpenRouter: embedding models endpoint returned %s (url=%s)",
                        emb_response.status_code,
                        getattr(emb_response, "url", "unknown"),
                    )
            except Exception as emb_error:
                logger.warning(f"OpenRouter: Could not fetch embedding models list: {emb_error}")
            
            logger.info(f"OpenRouter: Total {len(embedding_model_ids)} embedding models from /models/embeddings")
            
            for m in all_models_data:
                arch = m.get("architecture") or {}
                supp = set(m.get("supported_parameters") or [])
                inputs = set(arch.get("input_modalities") or [])
                outputs = set(arch.get("output_modalities") or [])
                
                # Extract model size patterns (e.g., "7B", "13B", "70B", "120B")
                import re
                model_name = m.get("name", m.get("id", ""))
                description = m.get("description", "")
                size_match = re.search(r'(\d+[bB])', model_name.lower() + " " + description)
                model_size = size_match.group(1).upper() if size_match else None
                
                # Detect quantization (e.g., "4bit", "8bit", "16bit", "q4", "q8")
                quant_match = re.search(r'(q4|q8|4bit|8bit|16bit|4-bit|8-bit|16-bit)', 
                                      model_name.lower() + " " + description)
                quantization = quant_match.group(1) if quant_match else None
                
                underlying_vendor = m.get("id", "").split('/')[0] if '/' in m.get("id", "") else "unknown"
                
                # Convert to our standard model format
                model_id = m.get("id", "")
                model_info = {
                    "name": model_id,
                    "display_name": model_name,
                    "description": description,
                    "context_length": m.get("context_length"),
                    "pricing": m.get("pricing"),
                    "top_provider": m.get("top_provider"),
                    "model_size": model_size,
                    "quantization": quantization,
                    "underlying_vendor": underlying_vendor,
                    "capabilities": self._determine_capabilities(supp, inputs, outputs, model_id, embedding_model_ids),
                    "input_types": ["text"] + (["image"] if "image" in inputs else []) + 
                                  (["audio"] if "audio" in inputs else []) + 
                                  (["file"] if "file" in inputs else []),
                    "output_types": ["text"] + (["image"] if "image" in outputs else []),
                    "created": m.get("created"),
                    "supports_function_calling": "tools" in supp or "tool_choice" in supp,
                    "supports_streaming": True,  # OpenRouter chat API supports streaming
                }
                
                # Use base class standardization
                models.append(self._standardize_model_info(model_info))
            
            logger.info(f"Successfully listed {len(models)} OpenRouter models")
            return models
            
        except Exception as e:
            logger.error(f"Failed to list OpenRouter models: {e}")
            return []

    def get_generation(self, generation_id: str) -> Optional[Dict[str, Any]]:
        """Fetch authoritative billing for a single past generation.

        OpenRouter exposes the ACTUAL charged cost of a call at
        ``GET /api/v1/generation?id=<gen-id>`` (the ``data.total_cost`` field,
        in USD). This is the only number that reconciles with the OpenRouter
        invoice for *streamed* completions, where the cost never rides the
        response ``usage`` block (litellm's stream aggregation drops the
        non-standard ``cost`` field — verified live). The endpoint is **free**;
        it does not consume credits.

        Returns the response ``data`` dict on success; ``None`` when the
        generation isn't available yet (404 — OpenRouter finalizes billing a
        few seconds after the call completes, so the caller should retry on a
        later pass) or on any transport error. Never raises: cost
        reconciliation must never break a caller.
        """
        if not generation_id:
            return None
        try:
            resp = requests.get(
                f"{self.endpoint}/generation",
                params={"id": generation_id},
                headers=self._headers(),
                timeout=self.request_timeout,
            )
            if resp.status_code == 404:
                # Not finalized yet (or unknown id) — caller retries next pass.
                return None
            if resp.status_code != 200:
                logger.warning(
                    "OpenRouter /generation failed: id=%s status=%s body=%s",
                    generation_id, resp.status_code, resp.text[:200],
                )
                return None
            return resp.json().get("data") or None
        except Exception as e:
            logger.warning("OpenRouter /generation error for %s: %s", generation_id, e)
            return None

    def _determine_capabilities(self, supported_params: set, input_modalities: set, output_modalities: set,
                               model_id: str = "", embedding_model_ids: set = None) -> List[str]:
        """Determine model capabilities from OpenRouter schema."""
        embedding_model_ids = embedding_model_ids or set()
        capabilities = []
        
        # IMPORTANT: Not all OpenRouter models are chat models!
        # Voyage models are embedding-only, not chat models
        # Check if this model came from /models/embeddings endpoint
        is_embedding_model = model_id in embedding_model_ids
        
        # Also check for embedding indicators in parameters (fallback detection)
        if "embeddings" in supported_params or "embedding" in supported_params:
            capabilities.extend(["embeddings", "embedding", "sentence-similarity"])
            is_embedding_model = True
        
        # If this is from the embeddings endpoint, it's ONLY for embeddings
        if is_embedding_model:
            if not capabilities:  # If not already added from params
                capabilities.extend(["embeddings", "embedding"])
            return capabilities  # Don't add chat/other capabilities for embedding models
        
        # Only add chat capability if NOT an embedding-only model
        capabilities.append("chat")
        
        # Tool and function calling capabilities
        if "tools" in supported_params or "tool_choice" in supported_params:
            capabilities.extend(["function_calling", "tool_calling"])
        
        # Structured outputs
        if "structured_outputs" in supported_params or "response_format" in supported_params:
            capabilities.append("structured_outputs")
        
        # Reasoning capabilities
        if "reasoning" in supported_params or "include_reasoning" in supported_params:
            capabilities.append("reasoning")
        
        # Vision capabilities (image input)
        if "image" in input_modalities:
            capabilities.extend(["vision", "image_analysis", "multimodal"])
        
        # Image generation capabilities (image output)
        if "image" in output_modalities:
            capabilities.extend(["image_generation", "text-to-image", "multimodal"])
        
        # Audio capabilities
        if "audio" in input_modalities:
            capabilities.append("audio_input")
        
        # File capabilities
        if "file" in input_modalities:
            capabilities.append("file_input")
        
        return list(set(capabilities))  # Remove duplicates
    
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """
        Merge the entry from /models with provider endpoints/limits from /models/:author/:slug/endpoints.
        """
        try:
            # Get base model info from list_models
            base = next((m for m in self.list_models() if m.get("name") == model_name), None)
            if not base:
                return {}
            
            # Get additional endpoint details
            if '/' in model_name:
                author, slug = model_name.split("/", 1)
                endpoints_url = f"{self.endpoint}/models/{author}/{slug}/endpoints"
                endpoints = None
                try:
                    response = requests.get(endpoints_url, headers=self._headers(), 
                                         timeout=self.request_timeout)
                    if response.ok:
                        endpoints = response.json().get("data", [])
                except Exception as e:
                    logger.debug(f"Could not fetch endpoints for {model_name}: {e}")
                
                return {
                    "model": base,
                    "endpoints": endpoints,
                    "capabilities": base.get("capabilities", []),
                    "input_types": base.get("input_types", []),
                    "output_types": base.get("output_types", [])
                }
            else:
                return {
                    "model": base,
                    "capabilities": base.get("capabilities", []),
                    "input_types": base.get("input_types", []),
                    "output_types": base.get("output_types", [])
                }
                
        except Exception as e:
            logger.error(f"Failed to get metadata for OpenRouter model {model_name}: {e}")
            return {}
    
    def chat(self, messages: List[Dict[str, str]]) -> str:
        """Chat completion using OpenRouter API."""
        try:
            payload = {
                "model": self.chat_model,
                "messages": messages,
                "max_tokens": self.custom_config.get("max_tokens", 1000),
                "temperature": self.custom_config.get("temperature", 0.7),
                "top_p": self.custom_config.get("top_p", 1.0),
                "stream": False
            }
            
            response = requests.post(
                f"{self.endpoint}/chat/completions",
                headers=self._headers(),
                json=payload,
                timeout=self.request_timeout
            )
            
            if response.status_code == 200:
                result = response.json()
                return result.get("choices", [{}])[0].get("message", {}).get("content", "")
            else:
                logger.error(f"OpenRouter API error: {response.status_code} - {response.text}")
                return f"Error: {response.status_code} - {response.text}"
                
        except Exception as e:
            logger.error(f"Error in OpenRouter chat completion: {e}")
            return f"Error: {str(e)}"
    
    def embeddings(
        self,
        text: str,
        model: Optional[str] = None,
        dimensions: Optional[int] = None,
        **_: Any,
    ) -> List[float]:
        """
        Get embeddings using OpenRouter embedding models (e.g., Voyage models).
        OpenRouter now supports embeddings as of late 2024.
        """
        embedding_model = model or self.embedding_model
        if not embedding_model:
            raise ValueError("No embedding model specified for OpenRouter")
        
        try:
            payload = {
                "model": embedding_model,
                "input": text if isinstance(text, str) else text[0] if isinstance(text, list) else str(text)
            }
            requested_dimensions = (
                dimensions
                if dimensions is not None
                else self.custom_config.get("dimensions")
            )
            if requested_dimensions is not None:
                payload["dimensions"] = int(requested_dimensions)
            
            response = requests.post(
                f"{self.endpoint}/embeddings",
                headers=self._headers(),
                json=payload,
                timeout=self.request_timeout
            )
            
            if response.status_code != 200:
                error_message = (
                    f"OpenRouter embeddings API error: {response.status_code} - {response.text[:300]}"
                )
                status_code = response.status_code
                response_text = (response.text or "").lower()

                if status_code == 402 or "insufficient credits" in response_text or "payment required" in response_text:
                    raise LLMBudgetError(
                        message=error_message,
                        provider="openrouter",
                        model=embedding_model,
                    )
                if status_code in (401, 403) or "unauthorized" in response_text or "forbidden" in response_text:
                    raise LLMAuthenticationError(
                        message=error_message,
                        provider="openrouter",
                        model=embedding_model,
                    )
                if status_code in (429, 502, 503, 504):
                    raise LLMTransientError(
                        message=error_message,
                        provider="openrouter",
                        model=embedding_model,
                    )

                # Raise so upstream jobs persist an actionable error (status + body snippet) to /logging and Content.vector_processing_error.
                raise RuntimeError(error_message)

            result = response.json()
            embeddings = result.get("data", [{}])[0].get("embedding", [])
            if not embeddings:
                raise RuntimeError(f"Empty embedding response from OpenRouter for model {embedding_model}")
            return embeddings
                
        except Exception as e:
            logger.error("Error getting OpenRouter embeddings: %s", e, exc_info=True)
            raise
    
    def test_connection(self) -> Dict[str, Any]:
        """
        Does NOT generate text. Verifies the key and basic API reachability.
        Never raises; returns {ok: bool, ...}.
        """
        out = {"provider": "openrouter", "ok": False, "credits": None}
        try:
            # Keyed test: credits requires Authorization and proves the key is valid.
            response = requests.get(f"{self.endpoint}/credits", headers=self._headers(), 
                                 timeout=self.request_timeout)
            if response.status_code == 200:
                out["ok"] = True
                out["credits"] = response.json().get("data", {})
            else:
                out["error"] = f"{response.status_code} {response.text[:160]}"
        except Exception as e:
            out["error"] = f"{e.__class__.__name__}: {e}"
        return out
    
    def to_langchain_model(self, **kwargs) -> Any:
        """Return a LangChain chat model — delegated through LiteLLM.

        Returning a raw `ChatOpenAI` configured for OpenRouter would bypass
        `litellm.completion` and therefore the unified cost callback.
        Delegation through `LiteLLMUnifiedProvider` ensures every chat call
        produces a `UnifiedCostRecord` with the right ecosystem
        attribution from `call_context`.
        """
        from modules.providers.litellm_cost_callback import langchain_chat_via_litellm
        kwargs.setdefault("model", self.chat_model)
        return langchain_chat_via_litellm("openrouter", **kwargs)
    
    def get_provider_info(self) -> Dict[str, Any]:
        """Get information about the OpenRouter provider configuration."""
        return {
            "provider": "openrouter",
            "endpoint": self.endpoint,
            "chat_model": self.chat_model,
            "embedding_model": self.embedding_model,
            "has_api_key": bool(self.api_key),
            "api_key_length": len(self.api_key) if self.api_key else 0,
            "custom_config": self.custom_config,
            "base_url": self.base_url,
            "http_referer": self.http_referer,
            "x_title": self.x_title
        }
    
    def __str__(self) -> str:
        """String representation of the OpenRouter provider."""
        return f"OpenRouterProvider(endpoint={self.endpoint}, chat_model={self.chat_model})"
    
    def __repr__(self) -> str:
        """Detailed representation of the OpenRouter provider."""
        return f"OpenRouterProvider(api_key={'***' if self.api_key else 'None'}, endpoint={self.endpoint}, chat_model={self.chat_model})"
    
    # Helper: headers for REST calls (discovery/test)
    def _headers(self) -> Dict[str, str]:
        h = {"Accept": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        # Always set OpenRouter attribution headers
        h["HTTP-Referer"] = self.http_referer
        h["X-Title"] = self.x_title
        return h

    # Helper: default headers forwarded by ChatOpenAI/OpenAI client
    def _default_headers_for_openrouter(self) -> Dict[str, str]:
        return {
            key: value
            for key, value in {
                "HTTP-Referer": self.http_referer,
                "X-Title": self.x_title,
            }.items()
            if value
        } 