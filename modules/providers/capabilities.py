# modules/providers/capabilities.py

from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List

class ProviderCapabilities(BaseModel):
    """Provider capabilities for a specific model."""
    provider: str
    model: str
    tool_calling: bool = False
    function_calling: bool = False
    vision: bool = False
    streaming: bool = True
    temperature_min: float = 0.0
    temperature_max: float = 1.0
    max_tokens: Optional[int] = None
    context_window: Optional[int] = None
    required_params: List[str] = Field(default_factory=list)
    optional_params: List[str] = Field(default_factory=list)
    base_url: Optional[str] = None
    custom_config: Dict[str, Any] = Field(default_factory=dict)
    
    # Voice capabilities
    text_to_speech: bool = False
    speech_to_text: bool = False
    voice_cloning: bool = False
    real_time: bool = False
    languages: List[str] = Field(default_factory=list)
    voice_models: List[str] = Field(default_factory=list)
    stt_models: List[str] = Field(default_factory=list)
    
    # Video capabilities
    video_generation: bool = False
    text_to_video: bool = False
    image_to_video: bool = False
    avatar_generation: bool = False
    voice_to_avatar: bool = False
    video_models: List[str] = Field(default_factory=list)
    max_video_length: Optional[int] = None  # seconds
    supported_resolutions: List[str] = Field(default_factory=list)

class CapabilityCatalog(BaseModel):
    """Catalog of provider capabilities."""
    capabilities: List[ProviderCapabilities] = Field(default_factory=list)
    
    def add(self, capability: ProviderCapabilities):
        """Add a capability to the catalog."""
        self.capabilities.append(capability)
    
    def find(self, provider: str, model: str) -> Optional[Dict[str, Any]]:
        """Find capabilities for a provider/model combination."""
        for cap in self.capabilities:
            if cap.provider == provider and cap.model == model:
                return cap.model_dump()
        return None
    
    def merge_overrides(self, overrides: List[Dict[str, Any]]) -> "CapabilityCatalog":
        """Merge capability overrides."""
        catalog = CapabilityCatalog(capabilities=self.capabilities.copy())
        
        for override in overrides:
            provider = override.get("provider")
            model = override.get("model")
            
            if provider and model:
                # Find existing capability
                existing = None
                for i, cap in enumerate(catalog.capabilities):
                    if cap.provider == provider and cap.model == model:
                        existing = i
                        break
                
                if existing is not None:
                    # Update existing capability
                    existing_cap = catalog.capabilities[existing]
                    updated_data = existing_cap.model_dump()
                    updated_data.update(override)
                    catalog.capabilities[existing] = ProviderCapabilities(**updated_data)
                else:
                    # Add new capability
                    catalog.capabilities.append(ProviderCapabilities(**override))
        
        return catalog
    
    def to_dict(self) -> Dict[str, Dict[str, Any]]:
        """Convert catalog to dictionary format."""
        result = {}
        for cap in self.capabilities:
            if cap.provider not in result:
                result[cap.provider] = {}
            result[cap.provider][cap.model] = cap.model_dump()
        return result

class EcosystemProviderCapabilities(BaseModel):
    """Ecosystem-specific provider capabilities."""
    ecosystem_id: int
    provider: str
    model: str
    overrides: Dict[str, Any] = Field(default_factory=dict)
    
    def merge_with_defaults(self, default_capabilities: ProviderCapabilities) -> ProviderCapabilities:
        """Merge ecosystem overrides with default capabilities."""
        base_dict = default_capabilities.model_dump()
        base_dict.update(self.overrides)
        return ProviderCapabilities(**base_dict)

class CapabilityManager:
    """Manages provider capabilities across ecosystems."""
    
    def __init__(self):
        self.ecosystem_capabilities: Dict[int, List[EcosystemProviderCapabilities]] = {}
    
    def set_ecosystem_capabilities(self, ecosystem_id: int, capabilities: List[Dict[str, Any]]):
        """Set capabilities for an ecosystem."""
        eco_caps = []
        for cap in capabilities:
            eco_caps.append(EcosystemProviderCapabilities(**cap))
        self.ecosystem_capabilities[ecosystem_id] = eco_caps
    
    def get_ecosystem_capabilities(self, ecosystem_id: int, provider: str, model: str) -> Optional[ProviderCapabilities]:
        """Get capabilities for a specific ecosystem/provider/model combination."""
        # Get default capabilities
        default_caps = DEFAULT_CATALOG.find(provider, model)
        if not default_caps:
            return None
        
        # Get ecosystem overrides
        eco_caps = self.ecosystem_capabilities.get(ecosystem_id, [])
        for eco_cap in eco_caps:
            if eco_cap.provider == provider and eco_cap.model == model:
                return eco_cap.merge_with_defaults(ProviderCapabilities(**default_caps))
        
        return ProviderCapabilities(**default_caps)

# Default capability catalog
DEFAULT_CATALOG = CapabilityCatalog(capabilities=[
    ProviderCapabilities(
        provider="openai",
        model="gpt-4",
        tool_calling=True,
        function_calling=True,
        vision=True,
        streaming=True,
        temperature_min=0.0,
        temperature_max=2.0,
        max_tokens=8192,
        context_window=8192,
        base_url="https://api.openai.com/v1"
    ),
    ProviderCapabilities(
        provider="openai",
        model="gpt-3.5-turbo",
        tool_calling=True,
        function_calling=True,
        vision=False,
        streaming=True,
        temperature_min=0.0,
        temperature_max=2.0,
        max_tokens=4096,
        context_window=4096,
        base_url="https://api.openai.com/v1"
    ),
    ProviderCapabilities(
        provider="gemini",
        model="gemini-2.0-flash",
        tool_calling=True,
        function_calling=False,
        vision=True,
        streaming=True,
        temperature_min=0.0,
        temperature_max=1.0,
        max_tokens=8192,
        context_window=8192,
        base_url="https://generativelanguage.googleapis.com"
    ),
    ProviderCapabilities(
        provider="gemini",
        model="gemini-1.5-pro",
        tool_calling=True,
        function_calling=False,
        vision=True,
        streaming=True,
        temperature_min=0.0,
        temperature_max=1.0,
        max_tokens=32768,
        context_window=32768,
        base_url="https://generativelanguage.googleapis.com"
    ),
    ProviderCapabilities(
        provider="gemini",
        model="models/gemini-1.5-flash-8b-latest",
        tool_calling=True,
        function_calling=False,
        vision=True,
        streaming=True,
        temperature_min=0.0,
        temperature_max=1.0,
        max_tokens=8192,
        context_window=8192,
        base_url="https://generativelanguage.googleapis.com"
    ),
    ProviderCapabilities(
        provider="anthropic",
        model="claude-3-opus",
        tool_calling=True,
        function_calling=True,
        vision=True,
        streaming=True,
        temperature_min=0.0,
        temperature_max=1.0,
        max_tokens=4096,
        context_window=200000,
        base_url="https://api.anthropic.com"
    ),
    ProviderCapabilities(
        provider="anthropic",
        model="claude-3-sonnet",
        tool_calling=True,
        function_calling=True,
        vision=True,
        streaming=True,
        temperature_min=0.0,
        temperature_max=1.0,
        max_tokens=4096,
        context_window=200000,
        base_url="https://api.anthropic.com"
    )
])

# Global capability manager instance
_capability_manager = CapabilityManager()

def get_ecosystem_capabilities(ecosystem_id: int, provider: str, model: str) -> Optional[Dict[str, Any]]:
    """Get capabilities for specific ecosystem/provider/model."""
    caps = _capability_manager.get_ecosystem_capabilities(ecosystem_id, provider, model)
    return caps.model_dump() if caps else {}

def set_ecosystem_capabilities(ecosystem_id: int, capabilities: List[Dict[str, Any]]):
    """Set capabilities for an ecosystem."""
    _capability_manager.set_ecosystem_capabilities(ecosystem_id, capabilities) 