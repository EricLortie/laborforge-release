# modules/providers/ollama.py

import requests
import json
import logging
import re
import os
from typing import List, Dict, Any, Optional, Iterator
from modules.providers.base import BaseLLMClient

logger = logging.getLogger(__name__)


def _extract_context_length(model_info: Dict[str, Any]) -> Optional[int]:
    """Pull the real max context length out of an Ollama `/api/show` response's
    `model_info` block.

    The field is architecture-prefixed (`qwen3.context_length`,
    `llama.context_length`, `gemma3.context_length`, ...) rather than under a
    single fixed key, so this scans for any key ending in `.context_length`
    instead of hardcoding one family. Hardcoding "llama.context_length" (the
    prior behavior) silently returned None for every non-llama-family model —
    which is most of the local model catalog (qwen, gemma, mistral variants,
    etc.) — so `provider_models.context_window` for those models was either
    left blank or never overwritten past whatever a seed step guessed.
    """
    for key, value in (model_info or {}).items():
        if key.endswith(".context_length"):
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
    return None


class Client(BaseLLMClient):
    def __init__(self, endpoint: str = None, models_path: str = None, timeout: float = 300.0):
        """
        Initialize Ollama client with adaptive timeout handling.
        
        Args:
            endpoint: Ollama endpoint URL. If None, uses OLLAMA_ENDPOINT env var,
                     or defaults to host.docker.internal:11434 (Docker-aware default)
            models_path: Optional path to models directory
            timeout: Request timeout in seconds
        """
        # Cascading endpoint resolution:
        # 1. Explicit parameter
        # 2. Environment variable override
        # 3. Docker-aware default (works in containers AND on host)
        if endpoint is None:
            endpoint = os.getenv("OLLAMA_ENDPOINT", "http://host.docker.internal:11434")
        
        self.endpoint = endpoint.rstrip('/')
        self.models_path = models_path
        self.timeout = timeout  # Base timeout - increased to 5 minutes for local LLMs
        
        # Cache embedding test results to avoid re-testing same models
        self._embedding_test_cache = {}
        
        logger.info("=== OLLAMA CLIENT INITIALIZATION ===")
        logger.info("Ollama Client initialized with endpoint: %s", self.endpoint)
        logger.info("Timeout: %s seconds", self.timeout)
        logger.info("Models path: %s", self.models_path)
        logger.info("=== OLLAMA CLIENT INITIALIZATION COMPLETE ===")

    def test_connection(self) -> Dict[str, Any]:
        """
        Zero-cost health check: GET /api/tags.
        Never raises; returns {ok, models_count, version?}.
        """
        logger.info(f"🔍 OLLAMA: Testing connection to endpoint: {self.endpoint}")
        out = {"provider": "ollama", "ok": False, "models_count": 0, "version": None}
        try:
            url = f"{self.endpoint}/api/tags"
            logger.info(f"🔍 OLLAMA: Making health check request to: {url}")
            
            # Test basic connectivity first
            import socket
            from urllib.parse import urlparse
            parsed = urlparse(self.endpoint)
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(5)
                result = sock.connect_ex((parsed.hostname, parsed.port))
                sock.close()
                logger.info(f"🔍 OLLAMA: Socket test to {parsed.hostname}:{parsed.port} - result: {result}")
            except Exception as sock_error:
                logger.warning(f"🔍 OLLAMA: Socket test failed: {sock_error}")
            
            r = requests.get(url, timeout=6)  # Small timeout for health check
            logger.info(f"🔍 OLLAMA: Health check response status: {r.status_code}")
            if r.ok:
                data = r.json() or {}
                models = data.get("models", []) or []
                out["models_count"] = len(models)
                out["ok"] = True
                logger.info(f"🔍 OLLAMA: Health check successful, found {len(models)} models")
            else:
                out["error"] = f"{r.status_code} {r.text[:200]}"
                logger.error(f"🔍 OLLAMA: Health check failed with status {r.status_code}: {r.text[:200]}")
        except Exception as e:
            out["error"] = f"{e.__class__.__name__}: {e}"
            logger.error(f"🔍 OLLAMA: Health check exception: {e}")
        return out

    def to_langchain_model(self, **kwargs):
        """Return a LangChain chat model — delegated through LiteLLM.

        Embeddings still go through the native `OllamaEmbeddings` adapter
        because LiteLLM's embedding wrappers don't surface the same
        capabilities for local Ollama. Chat goes through LiteLLM so the
        unified cost callback fires (Ollama models are free locally but
        we still want the row for usage analytics, multi-tenant
        attribution, and parity with paid providers).
        """
        model = kwargs.get("model")
        purpose = kwargs.pop("purpose", "chat")
        if not model:
            raise ValueError("No model specified for LangChain integration. Please provide a model parameter.")

        if purpose == "embeddings":
            try:
                from langchain_ollama import OllamaEmbeddings
            except ImportError:
                raise ImportError(
                    "langchain-ollama is required for LangChain integration. "
                    "Install with: pip install langchain-ollama"
                )
            return OllamaEmbeddings(
                model=model,
                base_url=self.endpoint,
                **kwargs,
            )

        from modules.providers.litellm_cost_callback import langchain_chat_via_litellm
        return langchain_chat_via_litellm("ollama", **kwargs)

    def list_models(self) -> List[Dict[str, Any]]:
        """List available models from Ollama with dynamic capability detection."""
        logger.info("=== OLLAMA LIST MODELS ===")
        logger.info("Endpoint: %s", self.endpoint)
        logger.info("Timeout: %s seconds", self.timeout)
        
        try:
            url = f"{self.endpoint}/api/tags"
            logger.info("Making request to: %s", url)
            
            response = requests.get(url, timeout=self.timeout)
            logger.info("Response status: %s", response.status_code)
            logger.info("Response headers: %s", dict(response.headers))
            
            response.raise_for_status()
            data = response.json()
            logger.info("Response data keys: %s", list(data.keys()) if data else "None")
            logger.info("Raw response data: %s", data)
            
            models = []
            models_data = data.get("models", [])
            logger.info("Found %d models in response", len(models_data))
            
            if not models_data:
                logger.warning("No models found in Ollama response")
                logger.info("This could mean:")
                logger.info("1. No models are installed in Ollama")
                logger.info("2. Ollama is not running")
                logger.info("3. Ollama is not accessible at %s", self.endpoint)
                logger.info("=== OLLAMA LIST MODELS COMPLETE (NO MODELS) ===")
                return []
            
            for i, model in enumerate(models_data):
                try:
                    logger.info("Processing model %d/%d: %s", i+1, len(models_data), model.get('name', 'Unknown'))
                    logger.info("Model data: %s", model)
                    
                    # Get detailed model info from Ollama
                    model_name = model["name"]
                    model_details = self._get_model_details(model_name)
                    logger.info("Model details for %s: %s", model_name, model_details)
                    
                    # Extract capabilities from model details (pass model name explicitly)
                    capabilities = self._extract_ollama_capabilities(model_details, model_name)
                    logger.info("Extracted capabilities for %s: %s", model_name, capabilities)
                    
                    context_length = _extract_context_length(model_details.get("model_info", {}))

                    model_info = {
                        "name": model["name"],
                        "display_name": model["name"],
                        "context_length": context_length,
                        "capabilities": capabilities,
                        "metadata": {
                            "size": model_details.get("size"),
                            "modified_at": model_details.get("modified_at"),
                            "digest": model_details.get("digest"),
                            "details": model_details.get("details", {})
                        }
                    }

                    logger.info("Created model_info for %s: %s", model['name'], model_info)
                    models.append(model_info)

                except Exception as e:
                    logger.warning("Failed to process Ollama model %s: %s", model.get('name', 'Unknown'), e)
                    logger.warning("Exception details: %s: %s", type(e).__name__, str(e))
                    continue
            
            logger.info("Successfully processed %d models", len(models))
            logger.info("=== OLLAMA LIST MODELS COMPLETE ===")
            return models
            
        except Exception as e:
            logger.error("Failed to list Ollama models: %s", e)
            logger.error("Exception type: %s", type(e).__name__)
            logger.error("Endpoint was: %s", self.endpoint)
            logger.info("=== OLLAMA LIST MODELS FAILED ===")
            return []

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific Ollama model."""
        try:
            model_details = self._get_model_details(model_name)
            model_info = model_details.get("model_info", {})
            context_length = _extract_context_length(model_info)

            return {
                "name": model_name,
                "display_name": model_name,
                "context_length": context_length,
                "model_info": model_info,
                "details": model_details.get("details", {}),
                "capabilities": self._extract_ollama_capabilities(model_details, model_name),
                "size": model_details.get("size"),
                "modified_at": model_details.get("modified_at"),
                "digest": model_details.get("digest")
            }
        except Exception as e:
            logger.error(f"Failed to get metadata for {model_name}: {e}")
            return {"name": model_name, "error": str(e)}
    
    def get_model_context_window(self, model_name: str) -> Optional[int]:
        """
        Get context window size from Ollama's model API.

        Ollama provides accurate context_length in model_info for most models,
        under an architecture-prefixed key (qwen3.context_length,
        llama.context_length, gemma3.context_length, ...).
        """
        try:
            model_details = self._get_model_details(model_name)
            model_info = model_details.get("model_info", {})
            context_length = _extract_context_length(model_info)

            if context_length is not None:
                logger.info(f"Retrieved context window from Ollama for {model_name}: {context_length} tokens")
                return context_length

            logger.warning(f"No context_length found in Ollama model_info for {model_name}")
            return None
        except Exception as e:
            logger.error(f"Failed to get context window from Ollama for {model_name}: {e}")
            return None
    
    def _get_model_details(self, model_name: str) -> Dict[str, Any]:
        """Get detailed model information from Ollama."""
        logger.info("Getting details for model: %s", model_name)
        try:
            url = f"{self.endpoint}/api/show"
            payload = {"name": model_name}
            logger.info("Making /api/show request to: %s with payload: %s", url, payload)
            
            response = requests.post(url, json=payload, timeout=self.timeout)
            logger.info("/api/show response status: %s", response.status_code)
            logger.info("/api/show response headers: %s", dict(response.headers))
            
            if response.status_code != 200:
                logger.warning("/api/show failed for %s: %s %s", model_name, response.status_code, response.text)
                return {}
            
            result = response.json()
            logger.info("/api/show response for %s: %s", model_name, result)
            return result
            
        except Exception as e:
            logger.warning("Failed to get details for %s: %s", model_name, e)
            logger.warning("Exception type: %s", type(e).__name__)
            return {}
    
    def _test_embedding_support(self, model_details: Dict[str, Any], model_name: str) -> bool:
        """
        Test if a model is an embedding model by checking its architecture family.
        
        Ollama embedding models are BERT-based architectures (bert, nomic-bert, etc.),
        while text generation models are decoder-only (llama, qwen, mistral, etc.).
        
        Note: Ollama's /api/embeddings endpoint works for ALL models (extracting internal
        representations), so we can't use that to detect true embedding models. We must
        check the model architecture from /api/show instead.
        
        Returns True if model is designed for embeddings, False otherwise.
        Results are cached to avoid re-checking.
        """
        # Check cache first
        if model_name in self._embedding_test_cache:
            logger.debug(f"Using cached embedding detection for {model_name}: {self._embedding_test_cache[model_name]}")
            return self._embedding_test_cache[model_name]
        
        logger.info(f"Checking if {model_name} is an embedding model via architecture family...")
        
        try:
            # Check model architecture family from model details
            details = model_details.get('details', {})
            families = details.get('families', [])
            family = details.get('family', '')
            
            # BERT-based architectures are embedding models
            # Common embedding families: bert, nomic-bert, bge, jina-embeddings, gte, e5
            embedding_families = {
                'bert', 'nomic-bert', 'bge', 'jina', 'gte', 'e5',
                'sentence-transformers', 'all-minilm', 'instructor'
            }
            
            # Check if any family matches embedding architectures
            is_embedding = False
            for fam in families:
                fam_lower = fam.lower()
                if any(emb_fam in fam_lower for emb_fam in embedding_families):
                    logger.info(f"✓ Model {model_name} is an embedding model (family: {fam})")
                    is_embedding = True
                    break
            
            # Also check the single 'family' field
            if not is_embedding and family:
                family_lower = family.lower()
                if any(emb_fam in family_lower for emb_fam in embedding_families):
                    logger.info(f"✓ Model {model_name} is an embedding model (family: {family})")
                    is_embedding = True
            
            if not is_embedding:
                logger.debug(f"✗ Model {model_name} is NOT an embedding model (families: {families}, family: {family})")
            
            # Cache result
            self._embedding_test_cache[model_name] = is_embedding
            return is_embedding
            
        except Exception as e:
            # Any error means we can't determine, assume not an embedding model
            logger.debug(f"✗ Could not determine embedding support for {model_name}: {type(e).__name__}: {e}")
            self._embedding_test_cache[model_name] = False
            return False
    
    def _extract_ollama_capabilities(self, model_details: Dict[str, Any], model_name: str) -> List[str]:
        """Extract capabilities from Ollama model details with dynamic API-based detection."""
        logger.info("Extracting capabilities from model details for model: %s", model_name)
        logger.debug("Full model_details: %s", model_details)
        
        # Start with no capabilities - will add based on model type
        capabilities = []
        is_embedding_model = False
        
        details = model_details.get("details", {})
        modelfile = model_details.get("modelfile", "")
        params_txt = model_details.get("parameters", "")
        
        logger.info("Model details - details: %s, modelfile: %s...", details, modelfile[:100] if modelfile else "empty")
        
        # DYNAMIC EMBEDDING DETECTION: Check model architecture family
        # Ollama embedding models are BERT-based (bert, nomic-bert, etc.)
        # Text generation models are decoder-only (llama, qwen, mistral, etc.)
        is_embedding_model = self._test_embedding_support(model_details, model_name)
        
        if is_embedding_model:
            capabilities.extend(["embeddings", "embedding", "sentence-similarity"])
            logger.info("Detected embedding model via architecture family, adding embeddings capability")
            # Embedding models don't do text generation - return early
            logger.info(f"Final capabilities: {capabilities}")
            return capabilities
        
        # Only add text_generation if NOT an embedding-only model
        if not is_embedding_model:
            capabilities.append("text_generation")
            logger.info("Added text_generation capability")
        
        # Check for vision support
        families = details.get("families", [])
        if isinstance(families, list):
            logger.info("Found families: %s", families)
            if "clip" in [f.lower() for f in families]:
                capabilities.append("vision")
                logger.info("Added vision capability from clip family")
        
        # Additional vision heuristics
        if not any("vision" in cap.lower() for cap in capabilities):
            if "llava" in model_name or "vision" in model_name or "llava" in modelfile.lower() or "vision" in modelfile.lower():
                capabilities.append("vision")
                logger.info("Added vision capability from model name or modelfile")
        
        # Check for function calling/tools
        if details.get("function_calling") or "function" in modelfile.lower():
            capabilities.append("function_calling")
            logger.info("Added function_calling capability")
        
        # Check for streaming (most Ollama models support this, except embedding models)
        if not is_embedding_model:
            capabilities.append("streaming")
            logger.info("Added streaming capability")
        
        logger.info("Final capabilities: %s", capabilities)
        return capabilities

    def _get_timeout_for_model(self, model: str) -> float:
        """
        Get appropriate timeout based on model size and complexity.
        """
        # Large models need more time
        if any(large_model in model.lower() for large_model in ['70b', '65b', '40b', '30b']):
            return 600.0  # 10 minutes for large models
        elif any(medium_model in model.lower() for medium_model in ['13b', '12b', '10b', '7b']):
            return 300.0  # 5 minutes for medium models
        else:
            return 180.0  # 3 minutes for smaller models

    def chat(self, messages: List[Dict[str, str]], model: Optional[str] = None, temperature: float = 1.0, max_tokens: Optional[int] = None, stream: bool = False) -> str | Iterator[str]:
        """
        Send a chat completion request to Ollama with adaptive timeout handling.
        """
        logger.info("=== OLLAMA CHAT REQUEST ===")
        logger.info("Model: %s", model)
        logger.info("Messages count: %d", len(messages))
        logger.info("Temperature: %s", temperature)
        logger.info("Max tokens: %s", max_tokens)
        logger.info("Stream: %s", stream)
        logger.info("Endpoint: %s", self.endpoint)
        
        if not model:
            logger.error("No model specified for chat")
            raise ValueError("No model specified for chat. Please provide a model parameter.")

        # Get appropriate timeout for this model
        timeout = self._get_timeout_for_model(model)
        logger.info("Calculated timeout: %s seconds", timeout)

        payload = {
            "messages": messages,
            "temperature": temperature,
            "model": model
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens

        logger.info("Request payload: %s", payload)
        logger.info("Making request to: %s/v1/chat/completions", self.endpoint)

        try:
            if stream:
                logger.info("Using streaming mode")
                return self._chat_stream(payload, timeout)
            else:
                logger.info("Using sync mode")
                return self._chat_sync(payload, timeout)
        except requests.exceptions.Timeout:
            logger.error("Ollama request timed out after %s seconds for model %s", timeout, model)
            raise RuntimeError(f"Ollama request timed out after {timeout}s. Model {model} may be too slow or unavailable. Try a smaller model.")
        except Exception as e:
            logger.error("Ollama chat request failed: %s", e)
            logger.error("Exception type: %s", type(e).__name__)
            raise RuntimeError(f"Ollama request failed: {str(e)}")

    def _chat_sync(self, payload: Dict[str, Any], timeout: float) -> str:
        """Synchronous chat request with adaptive timeout."""
        logger.info("Making sync chat request with timeout: %s seconds", timeout)
        
        response = requests.post(
            f"{self.endpoint}/v1/chat/completions",
            json=payload,
            timeout=timeout
        )
        
        logger.info("Sync response status: %s", response.status_code)
        logger.info("Sync response headers: %s", dict(response.headers))
        
        response.raise_for_status()
        data = response.json()
        
        logger.info("Sync response data: %s", data)
        
        if "choices" in data and data["choices"]:
            content = data["choices"][0]["message"]["content"]
            logger.info("Successfully received chat response with %d characters", len(content))
            return content
        else:
            logger.error("No response content in sync response: %s", data)
            raise RuntimeError("No response content from Ollama")

    def _chat_stream(self, payload: Dict[str, Any], timeout: float) -> Iterator[str]:
        """Streaming chat request with adaptive timeout."""
        logger.info("Making stream chat request with timeout: %s seconds", timeout)
        payload["stream"] = True
        
        response = requests.post(
            f"{self.endpoint}/v1/chat/completions",
            json=payload,
            timeout=timeout,
            stream=True
        )
        
        logger.info("Stream response status: %s", response.status_code)
        logger.info("Stream response headers: %s", dict(response.headers))
        
        response.raise_for_status()
        
        chunk_count = 0
        for line in response.iter_lines():
            if line:
                line = line.decode('utf-8')
                if line.startswith('data: '):
                    try:
                        data = json.loads(line[6:])
                        if data.get("choices") and data["choices"][0].get("delta", {}).get("content"):
                            content = data["choices"][0]["delta"]["content"]
                            chunk_count += 1
                            logger.debug("Stream chunk %d: %s", chunk_count, content)
                            yield content
                    except json.JSONDecodeError as e:
                        logger.warning("Failed to parse stream chunk: %s", e)
                        continue
        
        logger.info("Stream completed with %d chunks", chunk_count)

    def chat_stream(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 1.0,
        max_tokens: Optional[int] = None
    ) -> Iterator[str]:
        """
        Send a streaming chat completion request to Ollama.
        Returns an iterator of content chunks.
        """
        return self.chat(messages, model, temperature, max_tokens, stream=True)

    def embeddings(self, text: str, model: Optional[str] = None) -> List[float]:
        """
        Get embeddings for text using Ollama's embedding endpoint.
        Note: This requires a model that supports embeddings.
        """
        logger.info("=== OLLAMA EMBEDDINGS REQUEST ===")
        logger.info("Text length: %d characters", len(text))
        logger.info("Requested model: %s", model)
        logger.info("Endpoint: %s", self.endpoint)
        
        try:
            if not model:
                logger.error("No model specified for embeddings")
                raise ValueError("No model specified for embeddings. Please configure a specific model.")
            
            embedding_model = model
            logger.info("Using model: %s", embedding_model)
            
            payload = {
                "model": embedding_model,
                "prompt": text
            }
            
            logger.info("Request payload: %s", payload)
            logger.info("Making request to: %s/api/embeddings", self.endpoint)
            
            response = requests.post(
                f"{self.endpoint}/api/embeddings",
                json=payload,
                timeout=self.timeout
            )
            
            logger.info("Response status: %s", response.status_code)
            logger.info("Response headers: %s", dict(response.headers))
            
            response.raise_for_status()
            data = response.json()
            
            logger.info("Response data keys: %s", list(data.keys()) if data else "None")
            # Don't log the full embedding array (can be 1000+ dimensions)
            if "embedding" in data:
                logger.debug("Response includes embedding with %d dimensions", len(data["embedding"]))
            else:
                logger.info("Response data: %s", data)
            
            if "embedding" in data:
                embedding = data["embedding"]
                logger.info("Successfully received embedding with %d dimensions", len(embedding))
                logger.info("=== OLLAMA EMBEDDINGS SUCCESS ===")
                return embedding
            else:
                logger.error("No embedding in response data: %s", data)
                raise RuntimeError("No embedding returned from Ollama")
                
        except requests.exceptions.RequestException as e:
            logger.error("Ollama embedding request failed with RequestException: %s", e)
            logger.error("Exception type: %s", type(e).__name__)
            raise RuntimeError(f"Embedding request failed: {str(e)}")
        except Exception as e:
            logger.error("Ollama embedding request failed with Exception: %s", e)
            logger.error("Exception type: %s", type(e).__name__)
            raise RuntimeError(f"Embedding request failed: {str(e)}")

    def get_embedding_dimension(self, model_name: str) -> Optional[int]:
        """Get the embedding dimension for a specific model by testing it."""
        logger.info("=== OLLAMA DIMENSION DETECTION ===")
        logger.info("Testing model: %s", model_name)
        logger.info("Endpoint: %s", self.endpoint)
        
        try:
            # Test with a simple sentence to get actual embedding using the specified model
            test_text = "Test sentence for dimension detection"
            logger.info("Test text: %s", test_text)
            
            test_embedding = self.embeddings(test_text, model=model_name)
            
            if test_embedding and len(test_embedding) > 0:
                dimension = len(test_embedding)
                logger.info("Successfully detected dimension: %d", dimension)
                logger.info("=== OLLAMA DIMENSION DETECTION SUCCESS ===")
                return dimension
            else:
                logger.warning("No embedding returned or empty embedding")
                logger.info("=== OLLAMA DIMENSION DETECTION FAILED ===")
                return None
                
        except Exception as e:
            logger.error("Dimension detection failed with exception: %s", e)
            logger.error("Exception type: %s", type(e).__name__)
            logger.info("=== OLLAMA DIMENSION DETECTION FAILED ===")
            return None

    def _parse_num_ctx(self, params_text: str) -> Optional[int]:
        """Parse num_ctx from parameters text block."""
        if not params_text:
            return None
        
        # Look for num_ctx in parameters
        num_ctx_match = re.search(r"(?m)^\s*(?:PARAMETER\s+)?num_ctx\s+(\d+)\s*$", params_text)
        if num_ctx_match:
            return int(num_ctx_match.group(1))
        return None
