# modules/providers/capability_detector.py

import logging
from typing import Dict, List, Any
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)

class ContextSource(Enum):
    """Source of context capability information."""
    API = "api"
    SDK = "sdk" 
    STATIC = "static"
    SERVER = "server"
    PROBE = "probe"
    FALLBACK = "fallback"

@dataclass
class ContextCaps:
    """Model context capabilities with source tracking."""
    max_context: int
    max_output: int
    source: ContextSource
    confidence: float = 1.0
    
    @property
    def is_high_context(self) -> bool:
        """Check if model has high context capacity (>100k tokens)."""
        return self.max_context >= 100_000
    
    @property
    def is_medium_context(self) -> bool:
        """Check if model has medium context capacity (10k-100k tokens)."""
        return 10_000 <= self.max_context < 100_000
    
    @property
    def is_low_context(self) -> bool:
        """Check if model has low context capacity (<10k tokens)."""
        return self.max_context < 10_000
    
    def supports_feature(self, feature: str) -> bool:
        """Check if model supports a specific feature based on context."""
        feature_requirements = {
            'file_upload': 50_000,      # Need 50k+ context for file uploads
            'long_document': 100_000,   # Need 100k+ for long documents
            'code_analysis': 32_000,    # Need 32k+ for code analysis
            'research': 64_000,         # Need 64k+ for research tasks
            'streaming': 0,             # No context requirement
            'embeddings': 0,            # No context requirement
            'vision': 0,                # No context requirement
            'function_calling': 0,      # No context requirement
        }
        
        required_context = feature_requirements.get(feature, 0)
        return self.max_context >= required_context

class CapabilityDetector:
    """Dynamic capability detection for any provider/model combination."""
    
    # Standard capability mappings
    CAPABILITY_ALIASES = {
        "text_generation": ["text-generation", "chat", "completion", "generateContent", "text_generation"],
        "embeddings": ["embedding", "embeddings", "sentence-similarity", "countTokens"],
        "vision": ["vision", "image-analysis", "image-understanding", "multimodal"],
        "function_calling": ["function-calling", "function_calling", "tools", "functions"],
        "streaming": ["streaming", "stream"],
        "image_generation": ["image-generation", "text-to-image", "dall-e"],
        "audio_transcription": ["speech-to-text", "stt", "audio-transcription", "whisper"],
        "audio_generation": ["text-to-speech", "tts", "audio-generation"]
    }
    
    @staticmethod
    def detect_capabilities(provider: str, model_name: str, model_metadata: Dict[str, Any]) -> List[str]:
        """Dynamically detect model capabilities from metadata."""
        capabilities = []
        
        # Extract from explicit capability flags
        if model_metadata.get("supports_streaming"):
            capabilities.append("streaming")
        if model_metadata.get("supports_function_calling"):
            capabilities.append("function_calling")
        if model_metadata.get("supports_vision"):
            capabilities.append("vision")
        if model_metadata.get("supports_embeddings"):
            capabilities.append("embeddings")
        if model_metadata.get("supports_tool_calling"):
            capabilities.append("function_calling")
            
        # Infer from model name/type
        model_lower = model_name.lower()
        if any(indicator in model_lower for indicator in ["embedding", "embeddings", "sentence"]):
            capabilities.append("embeddings")
        if any(indicator in model_lower for indicator in ["vision", "image", "multimodal"]):
            capabilities.append("vision")
        if any(indicator in model_lower for indicator in ["dall", "image-gen", "text-to-image"]):
            capabilities.append("image_generation")
        if any(indicator in model_lower for indicator in ["whisper", "speech", "audio"]):
            capabilities.append("audio_transcription")
        if any(indicator in model_lower for indicator in ["tts", "text-to-speech"]):
            capabilities.append("audio_generation")
            
        # Provider-specific detection
        if provider.lower() == "openai":
            if "gpt" in model_lower:
                capabilities.append("text_generation")
            if "text-embedding" in model_lower:
                capabilities.append("embeddings")
            if "dall-e" in model_lower:
                capabilities.append("image_generation")
            if "whisper" in model_lower:
                capabilities.append("audio_transcription")
                
        elif provider.lower() == "ollama":
            # Ollama models typically support text generation
            capabilities.append("text_generation")
            
        elif provider.lower() == "huggingface":
            # HuggingFace models vary by task
            if any(task in model_lower for task in ["text-generation", "text2text"]):
                capabilities.append("text_generation")
            if "sentence-similarity" in model_lower or "embedding" in model_lower:
                capabilities.append("embeddings")
                
        # Always add text_generation as base capability if not present
        if "text_generation" not in capabilities and not any("embedding" in cap for cap in capabilities):
            capabilities.append("text_generation")
            
        return list(set(capabilities))  # Remove duplicates
    
    @staticmethod
    def standardize_capability_name(capability: str) -> str:
        """Standardize capability names across providers."""
        for standard_name, aliases in CapabilityDetector.CAPABILITY_ALIASES.items():
            if capability in aliases:
                return standard_name
        return capability
    
    @staticmethod
    def get_input_output_types(capabilities: List[str]) -> tuple[List[str], List[str]]:
        """Determine input and output types based on capabilities."""
        input_types = ["text"]  # Base input type
        output_types = []
        
        for capability in capabilities:
            if capability == "embeddings":
                output_types.append("embeddings")
            elif capability == "image_generation":
                input_types.append("text")
                output_types.append("image")
            elif capability == "vision":
                input_types.append("image")
                output_types.append("text")
            elif capability == "audio_transcription":
                input_types.append("audio")
                output_types.append("text")
            elif capability == "audio_generation":
                input_types.append("text")
                output_types.append("audio")
            else:
                output_types.append("text")
        
        # Ensure we have at least one output type
        if not output_types:
            output_types = ["text"]
            
        return list(set(input_types)), list(set(output_types))
    
    @staticmethod
    def detect_context_caps(provider: str, model_name: str, model_metadata: Dict[str, Any]) -> ContextCaps:
        """Detect context capabilities using existing provider patterns."""
        # Use existing provider-specific detection logic
        if provider.lower() == "openai":
            return CapabilityDetector._detect_openai_context(model_name, model_metadata)
        elif provider.lower() == "anthropic":
            return CapabilityDetector._detect_anthropic_context(model_name, model_metadata)
        elif provider.lower() == "gemini":
            return CapabilityDetector._detect_gemini_context(model_name, model_metadata)
        elif provider.lower() == "ollama":
            return CapabilityDetector._detect_ollama_context(model_name, model_metadata)
        
        # Fallback to static mapping
        return CapabilityDetector._static_context_fallback(provider, model_name)
    
    @staticmethod
    def _detect_openai_context(model_name: str, model_metadata: Dict[str, Any]) -> ContextCaps:
        """OpenAI context detection using existing patterns."""
        # Static mapping for OpenAI models (based on official model cards)
        openai_static = {
            "gpt-4o": ContextCaps(128_000, 4_096, ContextSource.STATIC),
            "gpt-4o-mini": ContextCaps(128_000, 4_096, ContextSource.STATIC),
            "gpt-4-turbo": ContextCaps(128_000, 4_096, ContextSource.STATIC),
            "gpt-4": ContextCaps(8_192, 2_048, ContextSource.STATIC),
            "gpt-3.5-turbo": ContextCaps(16_385, 2_048, ContextSource.STATIC),
        }
        
        # Try to get from model metadata first
        if "context_length" in model_metadata:
            return ContextCaps(
                max_context=model_metadata["context_length"],
                max_output=model_metadata.get("max_output", 4096),
                source=ContextSource.API,
                confidence=0.9
            )
        
        # Fallback to static mapping
        return openai_static.get(model_name, ContextCaps(16_384, 1_024, ContextSource.FALLBACK))
    
    @staticmethod
    def _detect_anthropic_context(model_name: str, model_metadata: Dict[str, Any]) -> ContextCaps:
        """Anthropic context detection using existing patterns."""
        # Static mapping for Anthropic models
        anthropic_static = {
            "claude-3-5-sonnet-20240620": ContextCaps(200_000, 4_096, ContextSource.STATIC),
            "claude-3-5-haiku-20241022": ContextCaps(200_000, 4_096, ContextSource.STATIC),
            "claude-3-opus-20240229": ContextCaps(200_000, 4_096, ContextSource.STATIC),
            "claude-3-sonnet-20240229": ContextCaps(200_000, 4_096, ContextSource.STATIC),
            "claude-3-haiku-20240307": ContextCaps(200_000, 4_096, ContextSource.STATIC),
        }
        
        # Try to get from model metadata first
        if "context_length" in model_metadata:
            return ContextCaps(
                max_context=model_metadata["context_length"],
                max_output=model_metadata.get("max_output", 4096),
                source=ContextSource.API,
                confidence=0.9
            )
        
        # Fallback to static mapping
        return anthropic_static.get(model_name, ContextCaps(200_000, 4_096, ContextSource.STATIC))
    
    @staticmethod
    def _detect_gemini_context(model_name: str, model_metadata: Dict[str, Any]) -> ContextCaps:
        """Gemini context detection using existing patterns."""
        # Static mapping for Gemini models
        gemini_static = {
            "gemini-1.5-pro": ContextCaps(1_000_000, 8_192, ContextSource.STATIC),
            "gemini-1.5-flash": ContextCaps(1_000_000, 8_192, ContextSource.STATIC),
            "gemini-2.0-flash": ContextCaps(1_000_000, 8_192, ContextSource.STATIC),
            "gemini-pro": ContextCaps(32_768, 2_048, ContextSource.STATIC),
        }
        
        # Try to get from model metadata first
        if "context_length" in model_metadata:
            return ContextCaps(
                max_context=model_metadata["context_length"],
                max_output=model_metadata.get("max_output", 8192),
                source=ContextSource.API,
                confidence=0.9
            )
        
        # Fallback to static mapping
        return gemini_static.get(model_name, ContextCaps(1_000_000, 8_192, ContextSource.STATIC))
    
    @staticmethod
    def _detect_ollama_context(model_name: str, model_metadata: Dict[str, Any]) -> ContextCaps:
        """Ollama context detection using existing patterns."""
        # Try to get from model metadata first
        if "context_length" in model_metadata:
            return ContextCaps(
                max_context=model_metadata["context_length"],
                max_output=min(4096, model_metadata["context_length"] // 8),
                source=ContextSource.SERVER,
                confidence=0.8
            )
        
        # Default Ollama context (many community models use 2048/4096/8192/32768)
        return ContextCaps(8_192, 1_024, ContextSource.STATIC)
    
    @staticmethod
    def _static_context_fallback(provider: str, model_name: str) -> ContextCaps:
        """Fallback to conservative context limits."""
        # Conservative fallbacks based on provider
        fallbacks = {
            "openai": ContextCaps(16_384, 1_024, ContextSource.FALLBACK),
            "anthropic": ContextCaps(200_000, 4_096, ContextSource.FALLBACK),
            "gemini": ContextCaps(1_000_000, 8_192, ContextSource.FALLBACK),
            "ollama": ContextCaps(8_192, 1_024, ContextSource.FALLBACK),
        }
        
        return fallbacks.get(provider.lower(), ContextCaps(16_384, 1_024, ContextSource.FALLBACK))
    
    @staticmethod
    def get_feature_restrictions(context_caps: ContextCaps) -> Dict[str, bool]:
        """Get feature restrictions based on context capabilities."""
        return {
            'file_upload': context_caps.supports_feature('file_upload'),
            'long_document': context_caps.supports_feature('long_document'),
            'code_analysis': context_caps.supports_feature('code_analysis'),
            'research': context_caps.supports_feature('research'),
            'streaming': context_caps.supports_feature('streaming'),
            'embeddings': context_caps.supports_feature('embeddings'),
            'vision': context_caps.supports_feature('vision'),
            'function_calling': context_caps.supports_feature('function_calling'),
        }
    
    @staticmethod
    def get_restriction_warnings(context_caps: ContextCaps) -> Dict[str, str]:
        """Get warning messages for restricted capabilities."""
        warnings = {}
        restrictions = CapabilityDetector.get_feature_restrictions(context_caps)
        
        warning_messages = {
            'file_upload': f"File uploads disabled: Model context limit ({context_caps.max_context:,} tokens) is below required 50,000 tokens",
            'long_document': f"Long document analysis disabled: Model context limit ({context_caps.max_context:,} tokens) is below required 100,000 tokens",
            'code_analysis': f"Code analysis disabled: Model context limit ({context_caps.max_context:,} tokens) is below required 32,000 tokens",
            'research': f"Research tasks disabled: Model context limit ({context_caps.max_context:,} tokens) is below required 64,000 tokens",
        }
        
        for feature, supported in restrictions.items():
            if not supported and feature in warning_messages:
                warnings[feature] = warning_messages[feature]
        
        return warnings 