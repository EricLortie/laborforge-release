"""
Strict ModelInfo Contract for Model Discovery

This module defines the canonical ModelInfo DTO that all discovery paths
must return, ensuring consistent model information across providers.
"""

from dataclasses import dataclass, field
from typing import Set, Optional, Dict, Any, List
from enum import Enum
import logging

from .capability_system import Capability, Transport

logger = logging.getLogger(__name__)

@dataclass
class ModelInfo:
    """
    Canonical model information contract.
    
    This is the single source of truth for model metadata that all
    discovery paths must return, ensuring consistent filtering and
    validation across providers.
    """
    # Core identifiers
    provider: str                    # "vertex_ai", "huggingface", etc.
    id: str                         # Provider-native ID (e.g., "models/gemini-2.5-flash")
    display_name: Optional[str] = None
    
    # Model classification
    family: Optional[str] = None    # "gemini-2.5", "llama-3.1", "gpt-4"
    version: Optional[str] = None   # "2.5", "3.1", "4"
    
    # Capabilities and constraints
    capabilities: Set[Capability] = field(default_factory=set)
    transports: Set[Transport] = field(default_factory=set)
    methods: Set[str] = field(default_factory=set)  # Provider-specific methods
    
    # Performance characteristics
    context_window: Optional[int] = None
    max_output_tokens: Optional[int] = None
    max_input_tokens: Optional[int] = None
    
    # Feature support
    supports_tools: bool = False
    supports_streaming: bool = False
    supports_vision: bool = False
    supports_audio: bool = False
    supports_video: bool = False
    
    # Regional availability
    regions: Optional[Set[str]] = None  # {"us-central1", "europe-west4"}
    availability: Optional[str] = None  # "available", "deprecated", "beta", "preview"
    
    # Provider-specific metadata
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    # Validation and filtering
    excluded: bool = False
    exclusion_reason: Optional[str] = None
    
    def __post_init__(self):
        """Validate model info after initialization."""
        if not self.provider:
            raise ValueError("ModelInfo must have a provider")
        if not self.id:
            raise ValueError("ModelInfo must have an id")
        
        # Infer feature support from capabilities
        if not self.supports_vision and Capability.VISION in self.capabilities:
            self.supports_vision = True
        if not self.supports_audio and (Capability.AUDIO_STT in self.capabilities or Capability.AUDIO_TTS in self.capabilities):
            self.supports_audio = True
        if not self.supports_video and (Capability.VIDEO_GEN in self.capabilities or Capability.VIDEO_ANALYSIS in self.capabilities):
            self.supports_video = True
        if not self.supports_tools and Capability.TOOLS in self.capabilities:
            self.supports_tools = True
    
    def supports_capability(self, capability: Capability) -> bool:
        """Check if model supports a specific capability."""
        return capability in self.capabilities
    
    def supports_transport(self, transport: Transport) -> bool:
        """Check if model supports a specific transport."""
        return transport in self.transports
    
    def is_available_in_region(self, region: str) -> bool:
        """Check if model is available in a specific region."""
        if self.regions is None:
            return True  # No region restrictions
        return region in self.regions
    
    def get_capability_display_names(self) -> List[str]:
        """Get human-readable capability names."""
        from .capability_system import get_capability_detector
        detector = get_capability_detector()
        return [detector.get_capability_display_name(cap) for cap in self.capabilities]
    
    def get_transport_display_names(self) -> List[str]:
        """Get human-readable transport names."""
        from .capability_system import get_capability_detector
        detector = get_capability_detector()
        return [detector.get_transport_display_name(transport) for transport in self.transports]
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            "provider": self.provider,
            "id": self.id,
            "display_name": self.display_name,
            "family": self.family,
            "version": self.version,
            "capabilities": [cap.value for cap in self.capabilities],
            "transports": [transport.value for transport in self.transports],
            "methods": list(self.methods),
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "max_input_tokens": self.max_input_tokens,
            "supports_tools": self.supports_tools,
            "supports_streaming": self.supports_streaming,
            "supports_vision": self.supports_vision,
            "supports_audio": self.supports_audio,
            "supports_video": self.supports_video,
            "regions": list(self.regions) if self.regions else None,
            "availability": self.availability,
            "metadata": self.metadata,
            "excluded": self.excluded,
            "exclusion_reason": self.exclusion_reason,
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ModelInfo":
        """Create ModelInfo from dictionary."""
        # Convert string lists back to sets of enums
        capabilities = set()
        if "capabilities" in data and data["capabilities"]:
            for cap_str in data["capabilities"]:
                try:
                    capabilities.add(Capability(cap_str))
                except ValueError:
                    logger.warning("Unknown capability: %s", cap_str)
        
        transports = set()
        if "transports" in data and data["transports"]:
            for transport_str in data["transports"]:
                try:
                    transports.add(Transport(transport_str))
                except ValueError:
                    logger.warning("Unknown transport: %s", transport_str)
        
        regions = set(data["regions"]) if data.get("regions") else None
        
        return cls(
            provider=data["provider"],
            id=data["id"],
            display_name=data.get("display_name"),
            family=data.get("family"),
            version=data.get("version"),
            capabilities=capabilities,
            transports=transports,
            methods=set(data.get("methods", [])),
            context_window=data.get("context_window"),
            max_output_tokens=data.get("max_output_tokens"),
            max_input_tokens=data.get("max_input_tokens"),
            supports_tools=data.get("supports_tools", False),
            supports_streaming=data.get("supports_streaming", False),
            supports_vision=data.get("supports_vision", False),
            supports_audio=data.get("supports_audio", False),
            supports_video=data.get("supports_video", False),
            regions=regions,
            availability=data.get("availability"),
            metadata=data.get("metadata", {}),
            excluded=data.get("excluded", False),
            exclusion_reason=data.get("exclusion_reason"),
        )

@dataclass
class ModelFilter:
    """Filter criteria for model discovery."""
    capabilities: Optional[Set[Capability]] = None
    transports: Optional[Set[Transport]] = None
    providers: Optional[Set[str]] = None
    regions: Optional[Set[str]] = None
    families: Optional[Set[str]] = None
    include_deprecated: bool = False
    include_beta: bool = True
    include_preview: bool = True
    
    def matches(self, model: ModelInfo) -> bool:
        """Check if a model matches the filter criteria."""
        # Capability filter
        if self.capabilities:
            if not model.capabilities.intersection(self.capabilities):
                return False
        
        # Transport filter
        if self.transports:
            if not model.transports.intersection(self.transports):
                return False
        
        # Provider filter
        if self.providers:
            if model.provider not in self.providers:
                return False
        
        # Region filter
        if self.regions:
            if not model.is_available_in_region(next(iter(self.regions))):
                return False
        
        # Family filter
        if self.families and model.family:
            if model.family not in self.families:
                return False
        
        # Availability filter
        if not self.include_deprecated and model.availability == "deprecated":
            return False
        if not self.include_beta and model.availability == "beta":
            return False
        if not self.include_preview and model.availability == "preview":
            return False
        
        return True

class ModelInfoBuilder:
    """Builder for creating ModelInfo objects with validation."""
    
    def __init__(self, provider: str, model_id: str):
        self.provider = provider
        self.model_id = model_id
        self._data = {
            "provider": provider,
            "id": model_id,
            "capabilities": set(),
            "transports": set(),
            "methods": set(),
            "metadata": {},
        }
    
    def with_display_name(self, name: str) -> "ModelInfoBuilder":
        self._data["display_name"] = name
        return self
    
    def with_family(self, family: str) -> "ModelInfoBuilder":
        self._data["family"] = family
        return self
    
    def with_version(self, version: str) -> "ModelInfoBuilder":
        self._data["version"] = version
        return self
    
    def with_capabilities(self, capabilities: Set[Capability]) -> "ModelInfoBuilder":
        self._data["capabilities"].update(capabilities)
        return self
    
    def with_transports(self, transports: Set[Transport]) -> "ModelInfoBuilder":
        self._data["transports"].update(transports)
        return self
    
    def with_methods(self, methods: Set[str]) -> "ModelInfoBuilder":
        self._data["methods"].update(methods)
        return self
    
    def with_context_window(self, size: int) -> "ModelInfoBuilder":
        self._data["context_window"] = size
        return self
    
    def with_max_output_tokens(self, tokens: int) -> "ModelInfoBuilder":
        self._data["max_output_tokens"] = tokens
        return self
    
    def with_regions(self, regions: Set[str]) -> "ModelInfoBuilder":
        self._data["regions"] = regions
        return self
    
    def with_availability(self, availability: str) -> "ModelInfoBuilder":
        self._data["availability"] = availability
        return self
    
    def with_metadata(self, key: str, value: Any) -> "ModelInfoBuilder":
        self._data["metadata"][key] = value
        return self
    
    def build(self) -> ModelInfo:
        """Build the ModelInfo object."""
        return ModelInfo(**self._data)

