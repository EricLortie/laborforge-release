"""
HuggingFace Model Discovery Service

This module provides comprehensive model discovery for HuggingFace models,
including proper filtering, capability detection, and backend routing.

Supported Backends (HFBackend enum):
- INFERENCE_API: HuggingFace's serverless inference (cloud, rate-limited free tier)
- OPENAI_COMPAT: vLLM or TGI with OpenAI-compatible API (local or self-hosted)
- TRANSFORMERS: Direct transformers library (local GPU, requires CUDA setup)

Local GPU Deployment (Future Work):
------------------------------------
The TRANSFORMERS backend supports local GPU inference similar to Ollama.
To enable local HuggingFace model serving:

1. Add vLLM or TGI to docker-compose.yml:
   ```yaml
   vllm:
     image: vllm/vllm-openai:latest
     runtime: nvidia  # Requires nvidia-docker
     environment:
       - HUGGING_FACE_HUB_TOKEN=${HUGGINGFACE_API_KEY}
     volumes:
       - ~/.cache/huggingface:/root/.cache/huggingface
     ports:
       - "8000:8000"
     command: --model mistralai/Mistral-7B-Instruct-v0.2 --dtype auto
   ```

2. Set environment variable:
   ```
   HF_LOCAL_ENDPOINT=http://vllm:8000
   ```

3. The sync_huggingface_local_endpoint task will auto-discover models.

GPU Requirements:
- NVIDIA GPU with CUDA 11.8+
- nvidia-docker runtime
- ~16GB VRAM for 7B models, ~40GB for 13B models

Model Cache:
- Models download to ~/.cache/huggingface/ (~5-20GB per model)
- Use `huggingface-cli download <model_id>` to pre-download
- Set HF_HOME environment variable to customize cache location

See Also:
- hf_tool_adapters.py: Tool calling adapters for different backends
- hf_chat_templates.py: Chat template handling for local models
- tasks/model_sync_tasks.py: Automated model sync tasks
"""

import logging
from typing import Dict, List, Optional, Set, Tuple, Any
from dataclasses import dataclass
from enum import Enum
import json
import re

try:
    from huggingface_hub import list_models, HfApi
    HF_HUB_AVAILABLE = True
except ImportError:
    HF_HUB_AVAILABLE = False
    # Mock classes for when HF Hub is not available
    class HfApi:
        def __init__(self):
            pass

    def list_models(**kwargs):
        return []

from modules.providers.capability_system import Capability, Transport, CapabilityDetector

logger = logging.getLogger(__name__)

class HFBackend(Enum):
    """HuggingFace backend types."""
    OPENAI_COMPAT = "openai_compat"  # vLLM, TGI, etc.
    TRANSFORMERS = "transformers"    # Local transformers
    INFERENCE_API = "inference_api"  # HF serverless inference

@dataclass
class HFModelInfo:
    """Comprehensive HuggingFace model information."""
    model_id: str
    sha: str
    license: str
    tags: Set[str]
    pipeline_tag: str
    gated: bool
    has_chat_template: bool
    backend: HFBackend
    capabilities: Set[Capability]
    transports: Set[Transport]
    context_window: Optional[int] = None
    quantization: Optional[str] = None
    safetensors: bool = False
    commercial_use: bool = False
    tool_calling_examples: bool = False
    download_count: int = 0
    last_modified: Optional[str] = None

class HFModelDiscoveryService:
    """Service for discovering and analyzing HuggingFace models."""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.capability_detector = CapabilityDetector()
        self.hf_api = HfApi() if HF_HUB_AVAILABLE else None
        
        # Tool calling capable model families
        self.tool_calling_models = {
            "meetkai/functionary",
            "Qwen/Qwen2.5",
            "meta-llama/Llama-3.1-Instruct",
            "microsoft/Phi-3",
            "mistralai/Mistral-7B-Instruct",
            "google/gemma-2",
        }
        
        # Models with known good tool calling examples
        self.tool_examples_models = {
            "meetkai/functionary-7b-v2",
            "Qwen/Qwen2.5-7B-Instruct",
            "meta-llama/Llama-3.1-8B-Instruct",
        }
    
    def discover_chat_models(
        self, 
        limit: int = 50, 
        allow_commercial: bool = True,
        require_tools: bool = False,
        backend_preference: Optional[HFBackend] = None
    ) -> List[HFModelInfo]:
        """Discover chat models with proper filtering and capability detection."""
        if not HF_HUB_AVAILABLE:
            self.logger.warning("HuggingFace Hub not available, returning empty list")
            return []

        try:
            # Get models from Hub using keyword arguments (ModelFilter deprecated in v0.21+)
            # Filters: pipeline_tag for task, library not directly filterable via list_models
            # Note: direction parameter deprecated in v1.5+ (always descending)
            models = list_models(
                pipeline_tag="text-generation",
                sort="downloads",
                limit=limit * 2  # Get more to filter down
            )
            
            results = []
            for model in models:
                try:
                    model_info = self._analyze_model(model, allow_commercial, require_tools, backend_preference)
                    if model_info:
                        results.append(model_info)
                        if len(results) >= limit:
                            break
                except Exception as e:
                    self.logger.debug(f"Error analyzing model {model.modelId}: {e}")
                    continue
            
            self.logger.info(f"Discovered {len(results)} HF chat models")
            return results
            
        except Exception as e:
            self.logger.error(f"Error discovering HF models: {e}")
            return []
    
    def _analyze_model(
        self, 
        model, 
        allow_commercial: bool,
        require_tools: bool,
        backend_preference: Optional[HFBackend]
    ) -> Optional[HFModelInfo]:
        """Analyze a single model and determine its capabilities."""
        try:
            # Basic model info
            model_id = model.modelId
            sha = model.sha
            card_data = model.cardData or {}
            tags = set(model.tags or [])
            pipeline_tag = model.pipeline_tag or "text-generation"
            
            # License and gating
            license_str = card_data.get("license", "")
            gated = bool(card_data.get("gated", False))
            commercial_use = self._is_commercial_license(license_str)
            
            # Check commercial use policy
            if not allow_commercial and not commercial_use:
                return None
            
            # Check for safetensors
            safetensors = "safetensors" in tags
            
            # Check for chat template
            has_chat_template = self._has_chat_template(model)
            
            # Determine backend
            backend = self._determine_backend(model_id, tags, backend_preference)
            
            # Determine capabilities
            capabilities = self._determine_capabilities(model_id, tags, backend, has_chat_template)
            
            # Check tool calling capability
            tool_calling_examples = self._has_tool_calling_examples(model_id, card_data)
            
            # Filter by tool requirements
            if require_tools and Capability.TOOLS not in capabilities:
                return None
            
            # Determine transports
            transports = self._determine_transports(backend)
            
            # Get additional metadata
            context_window = self._extract_context_window(card_data, tags)
            quantization = self._extract_quantization(tags)
            download_count = getattr(model, 'downloads', 0)
            last_modified = getattr(model, 'lastModified', None)
            
            return HFModelInfo(
                model_id=model_id,
                sha=sha,
                license=license_str,
                tags=tags,
                pipeline_tag=pipeline_tag,
                gated=gated,
                has_chat_template=has_chat_template,
                backend=backend,
                capabilities=capabilities,
                transports=transports,
                context_window=context_window,
                quantization=quantization,
                safetensors=safetensors,
                commercial_use=commercial_use,
                tool_calling_examples=tool_calling_examples,
                download_count=download_count,
                last_modified=last_modified
            )
            
        except Exception as e:
            self.logger.debug(f"Error analyzing model {model.modelId}: {e}")
            return None
    
    def _is_commercial_license(self, license_str: str) -> bool:
        """Check if license allows commercial use."""
        if not license_str:
            return False
        
        license_lower = license_str.lower()
        commercial_licenses = {
            "apache-2.0", "mit", "bsd-3-clause", "bsd-2-clause",
            "mpl-2.0", "lgpl-2.1", "lgpl-3.0", "epl-2.0"
        }
        
        non_commercial = {
            "cc-by-nc-4.0", "cc-by-nc-3.0", "cc-by-nc-2.0",
            "non-commercial", "research-only"
        }
        
        # Check for non-commercial first
        for nc in non_commercial:
            if nc in license_lower:
                return False
        
        # Check for commercial licenses
        for commercial in commercial_licenses:
            if commercial in license_lower:
                return True
        
        return False
    
    def _has_chat_template(self, model) -> bool:
        """Check if model has a chat template."""
        try:
            config = model.config or {}
            return "chat_template" in config
        except:
            return False
    
    def _determine_backend(
        self, 
        model_id: str, 
        tags: Set[str], 
        preference: Optional[HFBackend]
    ) -> HFBackend:
        """Determine the best backend for a model."""
        # Check for specific backend indicators
        if "vllm" in tags or "tgi" in tags or "text-generation-inference" in tags:
            return HFBackend.OPENAI_COMPAT
        
        # Check for inference endpoint compatibility
        if "inference" in tags or "serverless" in tags:
            return HFBackend.INFERENCE_API
        
        # Default to transformers for local models
        if preference:
            return preference
        
        return HFBackend.TRANSFORMERS
    
    def _determine_capabilities(
        self, 
        model_id: str, 
        tags: Set[str], 
        backend: HFBackend,
        has_chat_template: bool
    ) -> Set[Capability]:
        """Determine model capabilities based on model info and backend."""
        capabilities = {Capability.TEXT}
        
        # Add code generation if indicated
        if "code" in tags or "codegen" in tags:
            capabilities.add(Capability.CODE_GEN)
        
        # Add multimodal if indicated
        if "vision" in tags or "multimodal" in tags:
            capabilities.add(Capability.MULTIMODAL)
        
        # Add tool calling based on backend and model family
        if backend == HFBackend.OPENAI_COMPAT:
            capabilities.add(Capability.TOOLS)
        elif backend == HFBackend.TRANSFORMERS and self._is_tool_calling_model(model_id):
            capabilities.add(Capability.TOOLS)
        
        return capabilities
    
    def _is_tool_calling_model(self, model_id: str) -> bool:
        """Check if model is known for tool calling."""
        for family in self.tool_calling_models:
            if model_id.startswith(family):
                return True
        return False
    
    def _has_tool_calling_examples(self, model_id: str, card_data: Dict) -> bool:
        """Check if model has tool calling examples in its card."""
        # Check if it's in our known examples
        if model_id in self.tool_examples_models:
            return True
        
        # Check card data for tool calling mentions
        card_text = json.dumps(card_data).lower()
        tool_indicators = [
            "function calling", "tool calling", "tool use",
            "json schema", "function schema", "tool schema"
        ]
        
        return any(indicator in card_text for indicator in tool_indicators)
    
    def _determine_transports(self, backend: HFBackend) -> Set[Transport]:
        """Determine supported transports for backend."""
        transport_map = {
            HFBackend.OPENAI_COMPAT: {Transport.OPENAI_COMPAT, Transport.HTTP},
            HFBackend.TRANSFORMERS: {Transport.TRANSFORMERS},
            HFBackend.INFERENCE_API: {Transport.INFERENCE_API, Transport.HTTP},
        }
        return transport_map.get(backend, {Transport.HTTP})
    
    def _extract_context_window(self, card_data: Dict, tags: Set[str]) -> Optional[int]:
        """Extract context window size from model info."""
        # Check card data
        if "context_length" in card_data:
            return int(card_data["context_length"])
        
        # Check tags for common context sizes
        context_patterns = {
            "context-4k": 4096,
            "context-8k": 8192,
            "context-16k": 16384,
            "context-32k": 32768,
            "context-128k": 131072,
        }
        
        for pattern, size in context_patterns.items():
            if pattern in tags:
                return size
        
        return None
    
    def _extract_quantization(self, tags: Set[str]) -> Optional[str]:
        """Extract quantization type from tags."""
        quantization_tags = {
            "awq", "gptq", "gguf", "bitsandbytes", "int8", "int4", "fp16", "bf16"
        }
        
        for tag in tags:
            if tag in quantization_tags:
                return tag
        
        return None
    
    def get_model_metadata(self, model_id: str) -> Optional[HFModelInfo]:
        """Get detailed metadata for a specific model."""
        if not HF_HUB_AVAILABLE:
            return None
        
        try:
            # Get model info from Hub
            model = self.hf_api.model_info(model_id)
            return self._analyze_model(model, allow_commercial=True, require_tools=False, backend_preference=None)
        except Exception as e:
            self.logger.error(f"Error getting metadata for {model_id}: {e}")
            return None
    
    def validate_model_selection(
        self, 
        model_id: str, 
        capability: Capability,
        backend: Optional[HFBackend] = None
    ) -> Tuple[bool, Optional[str]]:
        """Validate that a model supports the required capability."""
        model_info = self.get_model_metadata(model_id)
        if not model_info:
            return False, f"Model {model_id} not found or inaccessible"
        
        if capability not in model_info.capabilities:
            return False, f"Model {model_id} does not support {capability.value}"
        
        if backend and model_info.backend != backend:
            return False, f"Model {model_id} uses {model_info.backend.value} backend, expected {backend.value}"
        
        return True, None

# Global discovery service instance
hf_discovery_service = HFModelDiscoveryService()

def get_hf_discovery_service() -> HFModelDiscoveryService:
    """Get the global HF discovery service instance."""
    return hf_discovery_service
