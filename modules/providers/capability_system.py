"""
Typed Capability System with Provider Mappings

This module provides a robust, versioned capability system that maps
provider-specific terms to canonical capabilities, preventing the
"mystery 404" issues caused by capability mismatches.
"""

from enum import Enum
from typing import Dict, Set, Optional, List
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)

class Capability(Enum):
    """Canonical capability types that are provider-agnostic."""
    TEXT = "text_generation"
    EMBEDDINGS = "embeddings"
    VISION = "image_analysis"
    IMAGE_GEN = "image_generation"
    AUDIO_STT = "audio_transcription"
    AUDIO_TTS = "audio_generation"
    VIDEO_GEN = "video_generation"
    AVATAR_VIDEO_GEN = "avatar_video_generation"
    VIDEO_ANALYSIS = "video_analysis"
    REALTIME = "realtime"
    TOOLS = "function_calling"
    REASONING = "reasoning"
    MULTIMODAL = "multimodal"
    CODE_GEN = "code_generation"
    # Multi-model deliberation (OpenRouter Fusion): a panel of models answers
    # in parallel and a judge synthesizes the result. A distinct capability so
    # it never attaches to ordinary text models. See modules/providers/fusion.py
    # and docs/architecture/OPENROUTER_FUSION.md.
    DELIBERATION = "multi_model_deliberation"

class Transport(Enum):
    """Transport mechanisms for model communication."""
    HTTP = "http"
    WEBSOCKET = "websocket"
    WEBRTC = "webrtc"
    GRPC = "grpc"
    OPENAI_COMPAT = "openai_compat"  # For HF vLLM/TGI servers
    TRANSFORMERS = "transformers"    # For local HF models
    INFERENCE_API = "inference_api"  # For HF serverless inference

@dataclass
class CapabilityMapping:
    """Maps provider-specific methods to canonical capabilities and transports."""
    methods: Set[str]
    capabilities: Set[Capability]
    transports: Set[Transport]
    deprecated: bool = False
    deprecation_reason: Optional[str] = None

# Provider-specific capability mappings
# This is the single source of truth for what each provider supports
PROVIDER_CAPABILITY_MAP: Dict[str, Dict[str, CapabilityMapping]] = {
    "vertex_ai": {
        "generateContent": CapabilityMapping(
            methods={"generateContent", "streamGenerateContent"},
            capabilities={Capability.TEXT, Capability.VISION, Capability.TOOLS, Capability.MULTIMODAL},
            transports={Transport.HTTP}
        ),
        "embedContent": CapabilityMapping(
            methods={"embedContent"},
            capabilities={Capability.EMBEDDINGS},
            transports={Transport.HTTP}
        ),
        "realtime": CapabilityMapping(
            methods={"realtime"},
            capabilities={Capability.REALTIME, Capability.TEXT, Capability.VISION},
            transports={Transport.WEBRTC, Transport.WEBSOCKET}
        ),
        "countTokens": CapabilityMapping(
            methods={"countTokens"},
            capabilities=set(),  # Utility method, not a capability
            transports={Transport.HTTP}
        ),
    },
    "huggingface": {
        # OpenAI-compatible backends (vLLM, TGI, etc.)
        "openai_compat": CapabilityMapping(
            methods={"chat.completions", "completions"},
            capabilities={Capability.TEXT, Capability.TOOLS, Capability.CODE_GEN, Capability.MULTIMODAL},
            transports={Transport.OPENAI_COMPAT, Transport.HTTP}
        ),
        # Local transformers backends
        "transformers": CapabilityMapping(
            methods={"generate", "chat_template"},
            capabilities={Capability.TEXT, Capability.CODE_GEN, Capability.MULTIMODAL},
            transports={Transport.TRANSFORMERS}
        ),
        # HF Inference API (serverless)
        "inference_api": CapabilityMapping(
            methods={"text-generation", "text-embedding", "image-to-text", "text-to-image"},
            capabilities={Capability.TEXT, Capability.EMBEDDINGS, Capability.VISION, Capability.IMAGE_GEN},
            transports={Transport.INFERENCE_API, Transport.HTTP}
        ),
        # Legacy mappings for backward compatibility
        "text-generation": CapabilityMapping(
            methods={"text-generation"},
            capabilities={Capability.TEXT, Capability.CODE_GEN},
            transports={Transport.HTTP}
        ),
        "text-embedding": CapabilityMapping(
            methods={"text-embedding"},
            capabilities={Capability.EMBEDDINGS},
            transports={Transport.HTTP}
        ),
        "image-to-text": CapabilityMapping(
            methods={"image-to-text"},
            capabilities={Capability.VISION},
            transports={Transport.HTTP}
        ),
        "text-to-image": CapabilityMapping(
            methods={"text-to-image"},
            capabilities={Capability.IMAGE_GEN},
            transports={Transport.HTTP}
        ),
        "automatic-speech-recognition": CapabilityMapping(
            methods={"automatic-speech-recognition"},
            capabilities={Capability.AUDIO_STT},
            transports={Transport.HTTP}
        ),
        "text-to-speech": CapabilityMapping(
            methods={"text-to-speech"},
            capabilities={Capability.AUDIO_TTS},
            transports={Transport.HTTP}
        ),
    },
    "openai": {
        "chat.completions": CapabilityMapping(
            methods={"chat.completions", "completions"},
            capabilities={Capability.TEXT, Capability.TOOLS, Capability.VISION, Capability.MULTIMODAL},
            transports={Transport.HTTP}
        ),
        "embeddings": CapabilityMapping(
            methods={"embeddings"},
            capabilities={Capability.EMBEDDINGS},
            transports={Transport.HTTP}
        ),
        "audio.transcriptions": CapabilityMapping(
            methods={"audio.transcriptions"},
            capabilities={Capability.AUDIO_STT},
            transports={Transport.HTTP}
        ),
        "audio.speech": CapabilityMapping(
            methods={"audio.speech"},
            capabilities={Capability.AUDIO_TTS},
            transports={Transport.HTTP}
        ),
    },
    "anthropic": {
        "messages": CapabilityMapping(
            methods={"messages"},
            capabilities={Capability.TEXT, Capability.TOOLS, Capability.VISION, Capability.MULTIMODAL},
            transports={Transport.HTTP}
        ),
        "embeddings": CapabilityMapping(
            methods={"embeddings"},
            capabilities={Capability.EMBEDDINGS},
            transports={Transport.HTTP}
        ),
    },
    "ollama": {
        "generate": CapabilityMapping(
            methods={"generate"},
            capabilities={Capability.TEXT, Capability.EMBEDDINGS, Capability.VISION, Capability.CODE_GEN},
            transports={Transport.HTTP}
        ),
        "embed": CapabilityMapping(
            methods={"embed"},
            capabilities={Capability.EMBEDDINGS},
            transports={Transport.HTTP}
        ),
    },
    "gemini": {
        "generateContent": CapabilityMapping(
            methods={"generateContent", "streamGenerateContent"},
            capabilities={Capability.TEXT, Capability.VISION, Capability.TOOLS, Capability.MULTIMODAL},
            transports={Transport.HTTP}
        ),
        "embedContent": CapabilityMapping(
            methods={"embedContent"},
            capabilities={Capability.EMBEDDINGS},
            transports={Transport.HTTP}
        ),
        "realtime": CapabilityMapping(
            methods={"realtime"},
            capabilities={Capability.REALTIME, Capability.TEXT, Capability.VISION},
            transports={Transport.WEBRTC, Transport.WEBSOCKET}
        ),
    },
}

class CapabilityDetector:
    """Detects and maps provider capabilities to canonical types."""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
    
    def get_provider_capabilities(self, provider: str) -> Dict[str, CapabilityMapping]:
        """Get capability mappings for a specific provider."""
        return PROVIDER_CAPABILITY_MAP.get(provider.lower(), {})
    
    def map_provider_methods_to_capabilities(self, provider: str, methods: List[str]) -> Set[Capability]:
        """Map provider-specific methods to canonical capabilities."""
        provider_map = self.get_provider_capabilities(provider)
        capabilities = set()
        
        for method in methods:
            if method in provider_map:
                mapping = provider_map[method]
                if not mapping.deprecated:
                    capabilities.update(mapping.capabilities)
                else:
                    self.logger.warning(
                        "Using deprecated method '%s' for provider '%s': %s",
                        method, provider, mapping.deprecation_reason or "No reason provided"
                    )
        
        return capabilities
    
    def get_supported_transports(self, provider: str, methods: List[str]) -> Set[Transport]:
        """Get supported transports for provider methods."""
        provider_map = self.get_provider_capabilities(provider)
        transports = set()
        
        for method in methods:
            if method in provider_map:
                mapping = provider_map[method]
                if not mapping.deprecated:
                    transports.update(mapping.transports)
        
        return transports
    
    def validate_capability_support(self, provider: str, method: str, capability: Capability) -> bool:
        """Validate that a provider method supports a specific capability."""
        provider_map = self.get_provider_capabilities(provider)
        
        if method not in provider_map:
            return False
        
        mapping = provider_map[method]
        if mapping.deprecated:
            self.logger.warning(
                "Validating capability on deprecated method '%s' for provider '%s'",
                method, provider
            )
        
        return capability in mapping.capabilities
    
    def get_capability_display_name(self, capability: Capability) -> str:
        """Get human-readable display name for a capability."""
        display_names = {
            Capability.TEXT: "Text Generation",
            Capability.EMBEDDINGS: "Embeddings",
            Capability.VISION: "Image Analysis",
            Capability.IMAGE_GEN: "Image Generation",
            Capability.AUDIO_STT: "Speech to Text",
            Capability.AUDIO_TTS: "Text to Speech",
            Capability.VIDEO_GEN: "Video Generation",
            Capability.VIDEO_ANALYSIS: "Video Analysis",
            Capability.REALTIME: "Realtime",
            Capability.TOOLS: "Function Calling",
            Capability.REASONING: "Reasoning",
            Capability.MULTIMODAL: "Multimodal",
            Capability.CODE_GEN: "Code Generation",
            Capability.DELIBERATION: "Multi-Model Deliberation",
        }
        return display_names.get(capability, capability.value.replace("_", " ").title())
    
    def get_transport_display_name(self, transport: Transport) -> str:
        """Get human-readable display name for a transport."""
        display_names = {
            Transport.HTTP: "HTTP/REST",
            Transport.WEBSOCKET: "WebSocket",
            Transport.WEBRTC: "WebRTC",
            Transport.GRPC: "gRPC",
            Transport.OPENAI_COMPAT: "OpenAI Compatible",
            Transport.TRANSFORMERS: "Transformers Local",
            Transport.INFERENCE_API: "HF Inference API",
        }
        return display_names.get(transport, transport.value.upper())

# Global capability detector instance
capability_detector = CapabilityDetector()

def get_capability_detector() -> CapabilityDetector:
    """Get the global capability detector instance."""
    return capability_detector

