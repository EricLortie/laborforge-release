from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List

class ToolCapabilities(BaseModel):
    """Tool capabilities for dynamic discovery and routing."""
    freshness_enabled: bool = False
    parallel_safe: bool = False
    requires_api_key: bool = True
    supports_streaming: bool = False
    max_input_length: Optional[int] = None
    rate_limit_per_minute: Optional[int] = None

class ToolImplementation(BaseModel):
    """Tool implementation details for dynamic execution."""
    module_path: str = Field(..., description="Python module path (e.g., 'tools.tavily_search')")
    function_name: str = Field(..., description="Function name within the module (e.g., 'search_web')")
    class_name: Optional[str] = Field(None, description="Class name if tool is a class method")
    method_name: Optional[str] = Field(None, description="Method name if tool is a class method")

class ToolConfig(BaseModel):
    """Tool configuration schema."""
    tool_id: str = Field(..., description="Unique identifier for the tool")
    name: str = Field(..., description="Human-readable name")
    description: str = Field(..., description="Tool description")
    category: str = Field(..., description="Tool category (e.g., 'search', 'browser', 'knowledge')")
    version: str = Field("1.0.0", description="Tool version")
    
    # Implementation details
    implementation: ToolImplementation = Field(..., description="Tool implementation details")
    
    # Capabilities
    capabilities: ToolCapabilities = Field(default_factory=ToolCapabilities)
    
    # Configuration
    is_enabled: bool = True
    usage_limits: Optional[Dict[str, Any]] = None
    ecosystem_specific_config: Dict[str, Any] = Field(default_factory=dict)
    
    # Metadata
    tags: List[str] = Field(default_factory=list)
    documentation_url: Optional[str] = None
    examples: List[Dict[str, Any]] = Field(default_factory=list)

class EcosystemToolConfig(BaseModel):
    """Ecosystem-specific tool configuration."""
    tool_id: str
    ecosystem_id: int
    is_enabled: bool = True
    api_key: Optional[str] = None
    custom_endpoint: Optional[str] = None
    custom_config: Dict[str, Any] = Field(default_factory=dict)
    usage_limits: Optional[Dict[str, Any]] = None
    rate_limiting: Optional[Dict[str, Any]] = None 