"""
API Models for LaborForge
Contains Pydantic models for API request/response validation.
"""

from pydantic import BaseModel, Field
from typing import Dict, Any, List, Optional


class ToolConfigRequest(BaseModel):
    is_enabled: bool = Field(..., description="Whether the tool is enabled")
    config_data: Dict[str, Any] = Field(default={}, description="Tool-specific configuration")
    api_keys: Dict[str, str] = Field(default={}, description="API keys for the tool")
    usage_limits: Dict[str, Any] = Field(default={}, description="Usage limits for the tool")
    when_to_use_prompt: Optional[str] = Field(None, description="When to use this tool")
    how_to_use_prompt: Optional[str] = Field(None, description="How to use this tool")
    system_prompt_addition: Optional[str] = Field(None, description="Additional system prompt text")


class AgentToolConfigRequest(BaseModel):
    is_enabled: bool = Field(..., description="Whether the tool is enabled")
    when_to_use_prompt: Optional[str] = Field(None, description="When to use this tool")
    how_to_use_prompt: Optional[str] = Field(None, description="How to use this tool")
    system_prompt_addition: Optional[str] = Field(None, description="Additional system prompt text")


class ToolResponse(BaseModel):
    tool_id: str
    name: str
    description: Optional[str]
    category: str
    provider: Optional[str]
    implemented: bool
    system_level_enabled: bool
    ecosystem_level_enabled: bool
    agent_level_enabled: bool
    async_support: bool
    streaming_support: bool
    capabilities: List[str]
    config_schema: Optional[Dict[str, Any]]
    prompt_template: Optional[str]
    rate_limits: Optional[Dict[str, Any]]
    validation_schema: Optional[Dict[str, Any]]


class EcosystemToolResponse(BaseModel):
    tool_id: str
    name: str
    description: Optional[str]
    category: str
    provider: Optional[str]
    is_enabled: bool
    config_data: Dict[str, Any]
    api_keys: Dict[str, str]
    usage_limits: Dict[str, Any]
    capabilities: List[str]


class AgentToolResponse(BaseModel):
    tool_id: str
    name: str
    description: Optional[str]
    category: str
    provider: Optional[str]
    is_enabled: bool
    when_to_use_prompt: Optional[str]
    how_to_use_prompt: Optional[str]
    system_prompt_addition: Optional[str]
    capabilities: List[str]


class ToolAnalyticsResponse(BaseModel):
    tool_id: str
    ecosystem_id: Optional[int]
    agent_id: Optional[int]
    usage_count: int
    success_count: int
    error_count: int
    success_rate: float
    avg_response_time_ms: Optional[int]
    last_used_at: Optional[str]


class ToolsSummaryResponse(BaseModel):
    total_tools: int
    implemented_tools: int
    system_enabled_tools: int
    ecosystem_enabled_tools: int
    agent_enabled_tools: int
    categories: List[str]
    providers: List[str]
    capabilities: List[str]
    tools_by_category: Dict[str, int] 