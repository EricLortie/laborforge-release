"""
HuggingFace Provider Implementation

Supports multiple deployment modes:
- HuggingFace Inference API (cloud, serverless)
- Custom endpoints (vLLM, TGI with OpenAI-compatible API)
- Local transformers (direct GPU inference - future work)

Features:
- Chat completion with streaming
- Embeddings via sentence-transformers models
- Tool calling via hf_tool_adapters.py
- LangChain/LangGraph integration via to_langchain_model()
- Model discovery via hf_model_discovery.py

Configuration:
- Set HUGGINGFACE_API_KEY for Inference API access
- Set HF_LOCAL_ENDPOINT for vLLM/TGI endpoints
- See provider_configs.yaml for full options

Related modules:
- hf_model_discovery.py: Model discovery and capability detection
- hf_tool_adapters.py: Backend-specific tool calling
- hf_chat_templates.py: Chat template handling
- tasks/model_sync_tasks.py: Automated model sync
"""

import logging
import requests
import json
from typing import Dict, Any, List, Optional
from modules.providers.base import BaseLLMClient

# Import for LangChain compatibility
try:
    from langchain_core.language_models.base import BaseLanguageModel
except ImportError:
    # Fallback for older LangChain versions
    try:
        from langchain.schema.language_model import BaseLanguageModel
    except ImportError:
        # If neither works, use Any as fallback
        BaseLanguageModel = Any

# Try to import the official HuggingFace packages
try:
    from huggingface_hub import HfApi, HfHubHTTPError
    _HAS_HF_HUB = True
except ImportError:
    _HAS_HF_HUB = False
    logger = logging.getLogger(__name__)
    logger.warning("huggingface_hub not available - using fallback API calls")

try:
    from langchain_huggingface import (
        HuggingFaceEndpoint,
        ChatHuggingFace,
        HuggingFaceEndpointEmbeddings,
    )
    _HAS_LANGCHAIN_HF = True
except ImportError:
    _HAS_LANGCHAIN_HF = False
    logger = logging.getLogger(__name__)
    logger.warning("langchain_huggingface not available - LangChain integration disabled")

# Optional: community embeddings via Inference API as a fallback
try:
    from langchain_community.embeddings import HuggingFaceInferenceAPIEmbeddings
    _HAS_COMMUNITY_EMBED = True
except ImportError:
    _HAS_COMMUNITY_EMBED = False

logger = logging.getLogger(__name__)

# Capability mapping (Hub pipeline_tag -> provider capabilities)
HF_TASK_TO_CAPS = {
    "text-generation": {"chat", "completion"},
    "text2text-generation": {"chat", "completion"},
    "conversational": {"chat"},
    "text-embedding": {"embeddings"},
    "feature-extraction": {"embeddings"},
    "sentence-similarity": {"embeddings"},
    "text-to-image": {"image_generation"},
    "image-to-image": {"image_generation"},
}

# For LLM tasks, pick the Hugging Face endpoint task to send
HF_TASK_TO_ENDPOINT_TASK = {
    "text-generation": "text-generation",
    "text2text-generation": "text-generation",  # endpoint expects text-generation; it handles seq2seq models too
    "conversational": "text-generation",
}

class Client(BaseLLMClient):
    """HuggingFace client for chat completion and embeddings."""
    
    def __init__(self, api_key: str, endpoint: str = "https://api-inference.huggingface.co", 
                 chat_model: Optional[str] = None, embedding_model: Optional[str] = None,
                 custom_config: Optional[Dict[str, Any]] = None):
        """Initialize HuggingFace client."""
        self.api_key = api_key
        self.endpoint = endpoint.rstrip('/')
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        # Only require embedding_model for actual embedding operations, not for model discovery
        # self.embedding_model will be None until explicitly set for embedding operations
        self.custom_config = custom_config or {}
        
        # Initialize HfApi if available
        if _HAS_HF_HUB:
            self._api = HfApi(token=api_key if api_key else None)
        else:
            self._api = None
        
        # Normalize model names to ensure they're in the correct format
        if self.embedding_model:
            self.embedding_model = self._normalize_model_name(self.embedding_model)
        
        self.headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        
        logger.info(f"Initialized HuggingFace client with endpoint: {endpoint}")
        if self.embedding_model:
            logger.info(f"Embedding model: {self.embedding_model}")
        else:
            logger.info("No embedding model set - will be required for embedding operations")
    
    def get_tool_adapter(self, model_id: str) -> Optional[Any]:
        """Get the appropriate tool adapter for a HuggingFace model."""
        try:
            from modules.providers.hf_tool_adapters import get_hf_tool_adapter
            from modules.providers.hf_model_discovery import HFBackend
            
            # Try to determine backend from model metadata
            backend = None
            try:
                from modules.providers.hf_model_discovery import get_hf_discovery_service
                discovery_service = get_hf_discovery_service()
                model_info = discovery_service.get_model_metadata(model_id)
                if model_info:
                    backend = model_info.backend
            except Exception as e:
                logger.debug(f"Could not determine backend for {model_id}: {e}")
            
            # Get the appropriate adapter
            adapter = get_hf_tool_adapter(model_id, backend)
            logger.info(f"Using {adapter.__class__.__name__} for {model_id}")
            return adapter
            
        except ImportError:
            logger.warning("HF tool adapters not available")
            return None
        except Exception as e:
            logger.error(f"Error getting tool adapter for {model_id}: {e}")
            return None
    
    def _normalize_model_name(self, model_name: str) -> str:
        """Normalize model name to ensure it's in the correct format for HuggingFace API."""
        # Remove any provider prefixes
        model_name = model_name.replace('huggingface:', '')
        
        # Ensure the model name follows the correct format (organization/model-name)
        if '/' not in model_name:
            # Require explicit organization/model format - no assumptions
            logger.warning(f"Model name '{model_name}' must include organization (e.g., 'organization/model-name')")
            raise ValueError(f"Model name '{model_name}' must include organization (e.g., 'organization/model-name')")
        
        logger.debug(f"Normalized model name: {model_name}")
        return model_name
    
    def list_models(self) -> List[Dict[str, Any]]:
        """List available models from HuggingFace API with enhanced discovery."""
        try:
            # Try to use enhanced HF discovery service first
            try:
                from modules.providers.hf_model_discovery import get_hf_discovery_service
                discovery_service = get_hf_discovery_service()
                
                # Get models with tool calling capability
                hf_models = discovery_service.discover_chat_models(
                    limit=100,
                    allow_commercial=True,
                    require_tools=False
                )
                
                if hf_models:
                    # Convert HFModelInfo to our format
                    models = []
                    for hf_model in hf_models:
                        model_info = {
                            "name": hf_model.model_id,
                            "id": hf_model.model_id,
                            "provider": "huggingface",
                            "capabilities": [cap.value for cap in hf_model.capabilities],
                            "transports": [transport.value for transport in hf_model.transports],
                            "backend": hf_model.backend.value,
                            "license": hf_model.license,
                            "gated": hf_model.gated,
                            "has_chat_template": hf_model.has_chat_template,
                            "safetensors": hf_model.safetensors,
                            "commercial_use": hf_model.commercial_use,
                            "tool_calling_examples": hf_model.tool_calling_examples,
                            "context_window": hf_model.context_window,
                            "quantization": hf_model.quantization,
                            "download_count": hf_model.download_count,
                            "tags": list(hf_model.tags),
                            "pipeline_tag": hf_model.pipeline_tag,
                        }
                        models.append(model_info)
                    
                    logger.info(f"Returning {len(models)} HuggingFace models from enhanced discovery")
                    return models
                    
            except ImportError:
                logger.debug("HF discovery service not available, falling back to standard discovery")
            
            # Fallback to standard discovery
            if _HAS_HF_HUB and self._api:
                return self._list_models_with_hf_api()
            else:
                return self._list_models_with_scraping()
                
        except Exception as e:
            logger.error(f"Error listing HuggingFace models: {e}")
            # Return empty list instead of hardcoded fallbacks
            return []
    
    def _list_models_with_hf_api(self) -> List[Dict[str, Any]]:
        """List models using official HfApi."""
        try:
            models = []
            
            # Fetch text generation models (chat/completion)
            text_models = self._fetch_models_by_task_hf_api("text-generation", limit=50)
            models.extend(text_models)
            
            # Fetch text2text generation models
            text2text_models = self._fetch_models_by_task_hf_api("text2text-generation", limit=30)
            models.extend(text2text_models)
            
            # Fetch embedding models
            embedding_models = self._fetch_models_by_task_hf_api("sentence-similarity", limit=30)
            models.extend(embedding_models)
            
            # Fetch code generation models
            code_models = self._fetch_models_by_task_hf_api("text-generation", search="code", limit=20)
            models.extend(code_models)
            
            # Remove duplicates and sort by popularity
            unique_models = self._deduplicate_models(models)
            sorted_models = self._sort_models_by_popularity(unique_models)
            
            # Standardize all models
            standardized_models = []
            for model in sorted_models:
                try:
                    standardized_models.append(self._standardize_model_info(model))
                except Exception as e:
                    logger.warning(f"Failed to standardize model {model.get('name', 'unknown')}: {e}")
                    continue
            
            logger.info(f"Returning {len(standardized_models)} HuggingFace models from HfApi discovery")
            return standardized_models
            
        except Exception as e:
            logger.error(f"Error listing models with HfApi: {e}")
            return []
    
    def _fetch_models_by_task_hf_api(self, task: str, search: str = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Fetch models by task using HfApi."""
        try:
            # Use HfApi.list_models with proper filtering
            it = self._api.list_models(
                filter=task,
                sort="downloads",
                direction=-1,
                limit=limit,
                full=True,  # include card data
            )
            
            models = []
            for m in it:
                try:
                    # Debug logging for model names
                    logger.info(f"🔍 HUGGINGFACE DEBUG: Raw model ID: '{m.id}'")
                    
                    # Ensure we preserve the full organization/model format for HuggingFace
                    # This is critical for LiteLLM compatibility
                    model_name = m.id
                    if "/" not in model_name:
                        # If somehow we get a model without organization, skip it
                        logger.warning(f"Skipping HuggingFace model without organization: {model_name}")
                        continue
                    
                    model_info = {
                        "name": model_name,  # Always use full organization/model format
                        "display_name": model_name.split("/")[-1] if "/" in model_name else model_name,
                        "description": getattr(m, "description", ""),
                        "downloads": getattr(m, "downloads", 0),
                        "likes": getattr(m, "likes", 0),
                        "capabilities": self._determine_capabilities_from_pipeline_tag(
                            getattr(m, "pipeline_tag", None), 
                            getattr(m, "tags", []) or []
                        ),
                        "input_types": ["text"],
                        "output_types": ["text"] if "text-generation" in task else ["embeddings"] if "sentence-similarity" in task else ["text"],
                        "tags": getattr(m, "tags", []) or [],
                        "author": getattr(m, "author", {}).get("name", "") if hasattr(m, "author") else "",
                        "last_modified": getattr(m, "lastModified", ""),
                        "pipeline_tag": getattr(m, "pipeline_tag", None),
                        "library_name": getattr(m, "library_name", None),
                    }
                    models.append(model_info)
                except Exception as e:
                    logger.warning(f"Failed to process model {getattr(m, 'id', 'unknown')}: {e}")
                    continue
            
            return models
            
        except Exception as e:
            logger.error(f"Failed to fetch {task} models with HfApi: {e}")
            return []
    
    def _list_models_with_scraping(self) -> List[Dict[str, Any]]:
        """Fallback to scraping for model discovery."""
        try:
            models = []
            
            # Fetch text generation models (chat/completion)
            text_models = self._fetch_models_by_task("text-generation", limit=50)
            models.extend(text_models)
            
            # Fetch text2text generation models
            text2text_models = self._fetch_models_by_task("text2text-generation", limit=30)
            models.extend(text2text_models)
            
            # Fetch embedding models
            embedding_models = self._fetch_models_by_task("sentence-similarity", limit=30)
            models.extend(embedding_models)
            
            # Fetch code generation models
            code_models = self._fetch_models_by_task("text-generation", search="code", limit=20)
            models.extend(code_models)
            
            # Remove duplicates and sort by popularity
            unique_models = self._deduplicate_models(models)
            sorted_models = self._sort_models_by_popularity(unique_models)
            
            # Standardize all models
            standardized_models = []
            for model in sorted_models:
                try:
                    standardized_models.append(self._standardize_model_info(model))
                except Exception as e:
                    logger.warning(f"Failed to standardize model {model.get('name', 'unknown')}: {e}")
                    continue
            
            logger.info(f"Returning {len(standardized_models)} HuggingFace models from scraping discovery")
            return standardized_models
            
        except Exception as e:
            logger.error(f"Error listing models with scraping: {e}")
            return []
    
    def _fetch_models_by_task(self, task: str, search: str = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Fetch models by task from HuggingFace API (fallback method)."""
        try:
            url = "https://huggingface.co/api/models"
            params = {
                "sort": "downloads",
                "direction": "-1",
                "limit": limit,
                "filter": task
            }
            
            if search:
                params["search"] = search
            
            response = requests.get(url, params=params, timeout=15)
            response.raise_for_status()
            
            models_data = response.json()
            models = []
            
            for model_data in models_data:
                try:
                    model_info = {
                        "name": model_data.get("modelId", ""),
                        "display_name": model_data.get("modelId", "").split("/")[-1] if "/" in model_data.get("modelId", "") else model_data.get("modelId", ""),
                        "description": model_data.get("description", ""),
                        "downloads": model_data.get("downloads", 0),
                        "likes": model_data.get("likes", 0),
                        "capabilities": self._determine_capabilities(model_data, task),
                        "input_types": ["text"],
                        "output_types": ["text"] if "text-generation" in task else ["embeddings"] if "sentence-similarity" in task else ["text"],
                        "tags": model_data.get("tags", []),
                        "author": model_data.get("author", {}).get("name", ""),
                        "last_modified": model_data.get("lastModified", ""),
                        "pipeline_tag": model_data.get("pipeline_tag", None),
                        "library_name": model_data.get("library_name", None),
                    }
                    models.append(model_info)
                except Exception as e:
                    logger.warning(f"Failed to process model {model_data.get('modelId', 'unknown')}: {e}")
                    continue
            
            return models
            
        except Exception as e:
            logger.error(f"Failed to fetch {task} models: {e}")
            return []
    
    def _determine_capabilities_from_pipeline_tag(self, pipeline_tag: Optional[str], tags: List[str]) -> List[str]:
        """Determine model capabilities based on pipeline_tag and tags."""
        capabilities = []
        
        if pipeline_tag:
            # Use the official task mapping
            if pipeline_tag in HF_TASK_TO_CAPS:
                capabilities.extend(HF_TASK_TO_CAPS[pipeline_tag])
        
        # Add specific capabilities based on tags
        if "chat" in tags or "conversational" in tags:
            capabilities.append("chat")
        if "code" in tags or "programming" in tags:
            capabilities.append("code_generation")
        if "multilingual" in tags:
            capabilities.append("multilingual")
        if "embedding" in tags:
            capabilities.append("embeddings")
        
        return list(set(capabilities))  # Remove duplicates
    
    def _determine_capabilities(self, model_data: Dict[str, Any], task: str) -> List[str]:
        """Determine model capabilities based on task and tags (fallback method)."""
        capabilities = []
        tags = model_data.get("tags", [])
        pipeline_tag = model_data.get("pipeline_tag", None)
        
        # Use pipeline_tag if available
        if pipeline_tag:
            capabilities.extend(self._determine_capabilities_from_pipeline_tag(pipeline_tag, tags))
        else:
            # Fallback to task-based detection
            if "text-generation" in task:
                capabilities.append("text_generation")
            elif "text2text-generation" in task:
                capabilities.append("text_generation")
            elif "sentence-similarity" in task:
                capabilities.append("embeddings")
            
            # Add specific capabilities based on tags
            if "chat" in tags or "conversational" in tags:
                capabilities.append("chat")
            if "code" in tags or "programming" in tags:
                capabilities.append("code_generation")
            if "multilingual" in tags:
                capabilities.append("multilingual")
            if "embedding" in tags:
                capabilities.append("embeddings")
        
        return list(set(capabilities))  # Remove duplicates
    
    def _deduplicate_models(self, models: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Remove duplicate models based on name."""
        seen = set()
        unique_models = []
        
        for model in models:
            model_name = model.get("name", "")
            if model_name and model_name not in seen:
                seen.add(model_name)
                unique_models.append(model)
        
        return unique_models
    
    def _sort_models_by_popularity(self, models: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Sort models by downloads and likes."""
        def sort_key(model):
            downloads = model.get("downloads", 0)
            likes = model.get("likes", 0)
            return (downloads, likes)
        
        return sorted(models, key=sort_key, reverse=True)
    
    def chat(self, messages: List[Dict[str, str]]) -> str:
        """Chat completion using HuggingFace Inference API."""
        try:
            # Convert messages to HuggingFace format
            prompt = self._format_messages_to_prompt(messages)
            
            payload = {
                "inputs": prompt,
                "parameters": {
                    "max_new_tokens": self.custom_config.get("max_tokens", 512),
                    "temperature": self.custom_config.get("temperature", 0.7),
                    "top_p": self.custom_config.get("top_p", 0.9),
                    "do_sample": True,
                    "return_full_text": False
                }
            }
            
            response = requests.post(
                f"{self.endpoint}/models/{self.chat_model}",
                headers=self.headers,
                json=payload,
                timeout=30
            )
            
            if response.status_code == 200:
                result = response.json()
                if isinstance(result, list) and len(result) > 0:
                    return result[0].get("generated_text", "")
                elif isinstance(result, dict):
                    return result.get("generated_text", "")
                else:
                    return str(result)
            else:
                logger.error(f"HuggingFace API error: {response.status_code} - {response.text}")
                return f"Error: {response.status_code} - {response.text}"
                
        except Exception as e:
            logger.error(f"Error in HuggingFace chat completion: {e}")
            return f"Error: {str(e)}"
    
    def embeddings(self, text: str) -> List[float]:
        """Get embeddings using HuggingFace."""
        try:
            logger.info(f"=== HUGGINGFACE EMBEDDING REQUEST ===")
            logger.info(f"Model: {self.embedding_model}")
            logger.info(f"Endpoint: {self.endpoint}")
            logger.info(f"Text length: {len(text)}")
            
            # Validate that we have an embedding model configured
            if not self.embedding_model:
                logger.error("No embedding model configured")
                return []
            
            # Try with task parameters since capability test shows they work
            logger.info("Trying with task parameters")
            task_result = self._try_with_task_parameter(text)
            if task_result:
                return task_result
            
            # If all task-based approaches failed, return empty list
            logger.error("All task-based approaches failed, no fallback available")
            return []
                
        except Exception as e:
            logger.error(f"Error in HuggingFace embeddings: {e}")
            return []
    
    def _try_with_task_parameter(self, text: str) -> Optional[List[float]]:
        """Try embedding generation with explicit task parameter."""
        try:
            # Try feature-extraction first for BGE models, then sentence-similarity
            tasks_to_try = ["feature-extraction", "sentence-similarity"]
            
            for task in tasks_to_try:
                try:
                    payload = {"inputs": text, "task": task}
                    logger.info(f"Trying task: {task}")
                    logger.debug(f"Payload for {task}: {payload}")
                    
                    response = requests.post(
                        f"{self.endpoint}/models/{self.embedding_model}",
                        headers=self.headers,
                        json=payload,
                        timeout=30
                    )
                    
                    logger.debug(f"Response for {task}: status={response.status_code}, content={response.text[:200]}")
                    
                    if response.status_code == 200:
                        result = response.json()
                        logger.debug(f"Parsed response for {task}: {type(result)}, content={result}")
                        embedding = self._extract_embedding_from_response(result)
                        if embedding:
                            logger.info(f"Successfully generated embedding using task: {task}")
                            return embedding
                        else:
                            logger.warning(f"Task {task} returned no valid embedding")
                    
                except Exception as e:
                    logger.debug(f"Task {task} failed: {e}")
                    continue
            
            logger.error("All task-based approaches failed")
            return None
            
        except Exception as e:
            logger.error(f"Error trying task-based approaches: {e}")
            return None
    
    def test_model_capabilities(self) -> Dict[str, Any]:
        """Test the model to understand its capabilities and response format."""
        try:
            logger.info(f"Testing model capabilities for {self.embedding_model}")
            
            # Try a simple test with different approaches
            test_text = "This is a test sentence for embedding generation."
            test_results = {}
            
            # Test 1: sentence-similarity task
            try:
                payload = {"inputs": test_text, "task": "sentence-similarity"}
                response = requests.post(
                    f"{self.endpoint}/models/{self.embedding_model}",
                    headers=self.headers,
                    json=payload,
                    timeout=30
                )
                
                if response.status_code == 200:
                    result = response.json()
                    test_results["sentence-similarity"] = {
                        "status": "success",
                        "response_type": type(result).__name__,
                        "response_length": len(result) if isinstance(result, list) else "N/A",
                        "sample": str(result)[:200] if result else "None"
                    }
                else:
                    test_results["sentence-similarity"] = {
                        "status": "failed",
                        "status_code": response.status_code,
                        "error": response.text[:200]
                    }
            except Exception as e:
                test_results["sentence-similarity"] = {
                    "status": "error",
                    "error": str(e)
                }
            
            # Test 2: feature-extraction task
            try:
                payload = {"inputs": test_text, "task": "feature-extraction"}
                response = requests.post(
                    f"{self.endpoint}/models/{self.embedding_model}",
                    headers=self.headers,
                    json=payload,
                    timeout=30
                )
                
                if response.status_code == 200:
                    result = response.json()
                    test_results["feature-extraction"] = {
                        "status": "success",
                        "response_type": type(result).__name__,
                        "response_length": len(result) if isinstance(result, list) else "N/A",
                        "sample": str(result)[:200] if result else "None"
                    }
                else:
                    test_results["feature-extraction"] = {
                        "status": "failed",
                        "status_code": response.status_code,
                        "error": response.text[:200]
                    }
            except Exception as e:
                test_results["feature-extraction"] = {
                    "status": "error",
                    "error": str(e)
                }
            
            # Test 3: no task parameter
            try:
                payload = {"inputs": text}
                response = requests.post(
                    f"{self.endpoint}/models/{self.embedding_model}",
                    headers=self.headers,
                    json=payload,
                    timeout=30
                )
                
                if response.status_code == 200:
                    result = response.json()
                    test_results["no-task"] = {
                        "status": "success",
                        "response_type": type(result).__name__,
                        "response_length": len(result) if isinstance(result, list) else "N/A",
                        "sample": str(result)[:200] if result else "None"
                    }
                else:
                    test_results["no-task"] = {
                        "status": "failed",
                        "status_code": response.status_code,
                        "error": response.text[:200]
                    }
            except Exception as e:
                test_results["no-task"] = {
                    "status": "error",
                    "error": str(e)
                }
            
            logger.info(f"Model capability test results: {test_results}")
            return test_results
            
        except Exception as e:
            logger.error(f"Error testing model capabilities: {e}")
            return {"error": str(e)}
    
    def get_embedding_dimension(self, model_name: str) -> Optional[int]:
        """Get the embedding dimension for HuggingFace models."""
        try:
            logger.info(f"=== HUGGINGFACE DIMENSION DETECTION DEBUG ===")
            logger.info(f"Requested model: {model_name}")
            logger.info(f"Current embedding model: {self.embedding_model}")
            
            # Use existing test_model_capabilities to get dimension
            logger.info("Testing model capabilities for dimension detection...")
            capabilities = self.test_model_capabilities()
            logger.info(f"Capabilities test result: {capabilities}")
            
            # Try to extract dimension from successful test
            for task_name, result in capabilities.items():
                if result.get("status") == "success":
                    # Parse the sample response to get dimension
                    sample = result.get("sample", "")
                    logger.info(f"Task {task_name} sample: {sample[:200]}...")
                    if "[" in sample and "]" in sample:
                        # Extract the first embedding vector
                        try:
                            import ast
                            parsed = ast.literal_eval(sample)
                            logger.info(f"Parsed sample type: {type(parsed)}")
                            if isinstance(parsed, list) and len(parsed) > 0:
                                if isinstance(parsed[0], list):
                                    dimension = len(parsed[0])
                                    logger.info(f"Detected dimension {dimension} from {task_name} test")
                                    logger.info(f"=== HUGGINGFACE DIMENSION DETECTION SUCCESS ===")
                                    return dimension
                        except Exception as e:
                            logger.warning(f"Failed to parse sample from {task_name}: {e}")
                            continue
            
            # Fallback: try direct embedding generation with the requested model
            logger.info("Capabilities test failed, trying direct embedding generation...")
            test_text = "Test sentence for dimension detection."
            
            # Temporarily switch to the requested model for testing
            original_model = self.embedding_model
            try:
                # Normalize the model name (remove provider prefix if present)
                test_model = model_name.replace('huggingface:', '') if ':' in model_name else model_name
                self.embedding_model = test_model
                logger.info(f"Testing dimension with model: {test_model}")
                
                test_embedding = self.embeddings(test_text)
                logger.info(f"Test embedding result: {len(test_embedding) if test_embedding else 0} dimensions")
                
                if test_embedding and len(test_embedding) > 0:
                    dimension = len(test_embedding)
                    logger.info(f"Detected embedding dimension {dimension} for {model_name}")
                    logger.info(f"=== HUGGINGFACE DIMENSION DETECTION SUCCESS ===")
                    return dimension
                else:
                    logger.warning(f"No embedding generated for {model_name}")
            finally:
                # Restore the original model
                self.embedding_model = original_model
                logger.info(f"Restored original model: {self.embedding_model}")
                
            logger.warning(f"Could not detect dimension for {model_name}")
            logger.info(f"=== HUGGINGFACE DIMENSION DETECTION FAILED ===")
            return None
            
        except Exception as e:
            logger.error(f"Error detecting dimension for {model_name}: {e}")
            return None
    
    def _extract_embedding_from_response(self, result) -> Optional[List[float]]:
        """Extract embedding vector from HuggingFace API response."""
        try:
            logger.debug(f"Extracting embedding from response: {type(result)}")
            logger.debug(f"Response content: {result}")
            
            # Handle different response formats
            if isinstance(result, list):
                logger.debug(f"Response is list with {len(result)} items")
                
                if len(result) > 0:
                    first_item = result[0]
                    logger.debug(f"First item: type={type(first_item)}, content={first_item}")
                    
                    # Check if it's a proper embedding vector
                    if isinstance(first_item, list) and len(first_item) > 1:
                        # This is a proper embedding vector
                        embedding = [float(x) for x in first_item]
                        logger.info(f"Successfully extracted embedding vector: dimension={len(embedding)}")
                        return embedding
                    elif isinstance(first_item, (int, float)):
                        # Single value - this suggests the model is not configured for embeddings
                        logger.error(f"Model returned single value instead of embedding vector: {first_item}")
                        # Try to see if there are other items in the list
                        if len(result) > 1:
                            logger.debug(f"Checking other items in response list: {result[1:5]}")
                        # This might be a different response format - try to extract from the full list
                        if len(result) > 1 and all(isinstance(x, (int, float)) for x in result):
                            logger.info(f"Found {len(result)} numeric values, treating as embedding vector")
                            embedding = [float(x) for x in result]
                            return embedding
                        return None
                    else:
                        logger.error(f"Unexpected first item format: {type(first_item)}")
                        return None
                else:
                    logger.error("Empty response list")
                    return None
                    
            elif isinstance(result, dict):
                logger.debug(f"Response is dict with keys: {list(result.keys())}")
                
                # Check for embedding field
                if "embedding" in result:
                    embedding_data = result["embedding"]
                    if isinstance(embedding_data, list) and len(embedding_data) > 1:
                        embedding = [float(x) for x in embedding_data]
                        logger.info(f"Successfully extracted embedding vector: dimension={len(embedding)}")
                        return embedding
                    else:
                        logger.error(f"Embedding field contains invalid data: {type(embedding_data)}")
                        return None
                else:
                    logger.error(f"No 'embedding' field found in response. Available keys: {list(result.keys())}")
                    return None
                    
            elif isinstance(result, (int, float)):
                # Direct number response - this is wrong for embeddings
                logger.error(f"Model returned single number instead of embedding vector: {result}")
                return None
                
            else:
                logger.error(f"Unexpected response format: {type(result)}")
                return None
                
        except Exception as e:
            logger.error(f"Error extracting embedding from response: {e}")
            return None
    
    def _format_messages_to_prompt(self, messages: List[Dict[str, str]]) -> str:
        """Convert chat messages to a single prompt string."""
        prompt = ""
        
        for message in messages:
            role = message.get("role", "user")
            content = message.get("content", "")
            
            if role == "system":
                prompt += f"<|system|>\n{content}\n<|end|>\n"
            elif role == "user":
                prompt += f"<|user|>\n{content}\n<|end|>\n"
            elif role == "assistant":
                prompt += f"<|assistant|>\n{content}\n<|end|>\n"
        
        # Add the final assistant prompt
        prompt += "<|assistant|>\n"
        
        return prompt 

    def get_provider_info(self) -> Dict[str, Any]:
        """Get information about the HuggingFace provider configuration."""
        return {
            "provider": "huggingface",
            "endpoint": self.endpoint,
            "embedding_model": self.embedding_model,
            "chat_model": self.chat_model,
            "has_api_key": bool(self.api_key),
            "api_key_length": len(self.api_key) if self.api_key else 0,
            "custom_config": self.custom_config
        }
    
    def __str__(self) -> str:
        """String representation of the HuggingFace provider."""
        return f"HuggingFaceProvider(endpoint={self.endpoint}, embedding_model={self.embedding_model})"
    
    def __repr__(self) -> str:
        """Detailed representation of the HuggingFace provider."""
        return f"HuggingFaceProvider(api_key={'***' if self.api_key else 'None'}, endpoint={self.endpoint}, embedding_model={self.embedding_model}, chat_model={self.chat_model})" 

    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific HuggingFace model."""
        try:
            # Use HfApi if available, otherwise fall back to scraping
            if _HAS_HF_HUB and self._api:
                try:
                    info = self._api.model_info(model_name)
                    return {
                        "id": info.id,
                        "private": bool(info.private),
                        "pipeline_tag": getattr(info, "pipeline_tag", None),
                        "downloads": getattr(info, "downloads", None),
                        "tags": getattr(info, "tags", []) or [],
                        "library_name": getattr(info, "library_name", None),
                        "author": getattr(info, "author", {}).get("name", "") if hasattr(info, "author") else "",
                        "description": getattr(info, "description", ""),
                    }
                except HfHubHTTPError as e:
                    logger.error(f"HfApi error getting metadata for {model_name}: {e}")
                    return {}
            else:
                # Fallback to scraping
                url = f"https://huggingface.co/api/models/{model_name}"
                response = requests.get(url, timeout=15)
                response.raise_for_status()
                return response.json()
        except Exception as e:
            logger.error(f"Failed to get metadata for HuggingFace model {model_name}: {e}")
            return {}
    
    def test_connection(self) -> Dict[str, Any]:
        """
        Lightweight and safe: verifies token (if present) and that we can read model metadata.
        Never throws; returns a uniform shape your UI can render.
        """
        detail: Dict[str, Any] = {"provider": "huggingface", "ok": False, "account": None, "model_probe": None}
        try:
            # 1) If token provided, confirm identity
            if self.api_key and _HAS_HF_HUB and self._api:
                try:
                    who = self._api.whoami()
                    detail["account"] = {"name": who.get("name"), "orgs": [o.get("name") for o in who.get("orgs", [])]}
                except Exception as e:
                    logger.debug(f"Could not verify identity: {e}")
            
            # 2) Probe a model: use configured model if set; otherwise pick a tiny public one by capability
            probe_model = self.chat_model or self._pick_probe_model()
            if probe_model:
                info = self.get_model_metadata(probe_model)
                if info:
                    detail["model_probe"] = {
                        "id": info.get("id", probe_model),
                        "private": info.get("private", False),
                        "pipeline_tag": info.get("pipeline_tag"),
                        "downloads": info.get("downloads"),
                    }
            
            detail["ok"] = True
        except Exception as e:
            detail["error"] = f"Unexpected: {e.__class__.__name__}: {e}"
        
        return detail
    
    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """
        Convert to LangChain model for LangGraph compatibility.
        Return a LangChain object usable by LangGraph.
        - chat: ChatHuggingFace(Chat(HuggingFaceEndpoint(...)))
        - embeddings: HuggingFaceEndpointEmbeddings (or InferenceAPI fallback)
        """
        if not _HAS_LANGCHAIN_HF:
            raise ImportError("langchain_huggingface is required for LangChain integration")
        
        # Use standard kwargs interface like other providers
        model = kwargs.get("model", self.chat_model)
        purpose = kwargs.get("purpose", "chat")
        if not model:
            raise ValueError("HuggingFace model is required (none provided).")
        
        # Fetch metadata to determine correct task/capabilities (no guessing).
        info = self.get_model_metadata(model)
        task = info.get("pipeline_tag")
        
        if purpose == "embeddings":
            if not self._supports_embeddings(task):
                raise ValueError(f"Model '{model}' does not advertise an embeddings-capable task (got '{task}').")
            
            # Prefer EndpointEmbeddings for parity with SaaS flows
            try:
                return HuggingFaceEndpointEmbeddings(
                    model=model,
                    huggingfacehub_api_token=self.api_key,
                    timeout=self.custom_config.get("request_timeout", 30),
                    **kwargs,
                )
            except Exception:
                if _HAS_COMMUNITY_EMBED:
                    # Fallback: Inference API wrapper from community (serverless)
                    return HuggingFaceInferenceAPIEmbeddings(
                        api_key=self.api_key,
                        model_name=model,
                        timeout=self.custom_config.get("request_timeout", 30),
                        **kwargs,
                    )
                raise  # bubble up if community embeddings not available
        
        # default: "chat" — delegate through LiteLLM so the unified cost
        # callback fires. Returning ChatHuggingFace(HuggingFaceEndpoint(...))
        # would call the HF Inference API directly, bypassing
        # `litellm.completion` and producing zero cost rows.
        if not self._supports_chat(task):
            raise ValueError(f"Model '{model}' is not a chat/LLM model (pipeline_tag='{task}').")

        from modules.providers.litellm_cost_callback import langchain_chat_via_litellm
        return langchain_chat_via_litellm(
            "huggingface",
            model=model,
            **{k: v for k, v in kwargs.items() if k != "purpose"},
        )
    
    def _pick_probe_model(self) -> Optional[str]:
        """
        Choose a harmless public model for liveness checks.
        We try embeddings first (cheapest), then tiny text-generation.
        """
        for t in ("text-embedding", "feature-extraction", "text-generation"):
            for row in self.list_models():
                if row.get("pipeline_tag") == t or any(t.replace("-", "_") in cap for cap in row.get("capabilities", [])):
                    return row["name"]
        return None
    
    @staticmethod
    def _supports_embeddings(task: Optional[str]) -> bool:
        return task in {"text-embedding", "feature-extraction", "sentence-similarity"}
    
    @staticmethod
    def _supports_chat(task: Optional[str]) -> bool:
        return task in {"text-generation", "text2text-generation", "conversational"} 