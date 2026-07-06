"""
Pydantic schemas for Skills API.

Provides request/response models for skill management including
discovery, execution, and CRUD operations.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field, ConfigDict


# =============================================================================
# SKILL RESPONSE SCHEMAS
# =============================================================================

class SkillResponse(BaseModel):
    """Full skill details."""
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    prompt_template: str
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Optional[Dict[str, Any]] = None
    output_format: Optional[str] = None
    required_tools: List[str] = Field(default_factory=list)
    required_capabilities: List[str] = Field(default_factory=list)
    ecosystem_id: Optional[int] = None
    visibility: str = "ecosystem"
    is_system: bool = False
    source_skill_id: Optional[int] = None
    version: str = "1.0.0"
    author: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    icon: Optional[str] = None
    is_active: bool = True
    # Publishing & Discovery
    is_published: bool = False
    published_at: Optional[datetime] = None
    listed: bool = True
    indexable: bool = False
    featured: bool = False
    verified: bool = False
    # Fork Policy
    fork_policy: str = "with_attribution"
    attribution_required: bool = True
    # Usage tracking
    execution_count: int = 0
    fork_count: int = 0
    last_executed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SkillSummaryResponse(BaseModel):
    """Compact skill summary for lists."""
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    visibility: str
    is_system: bool
    version: str
    icon: Optional[str] = None
    featured: bool = False
    verified: bool = False
    execution_count: int = 0
    fork_count: int = 0
    tags: List[str] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class SkillCatalogResponse(BaseModel):
    """Response for skill catalog listing."""
    skills: List[SkillSummaryResponse]
    total: int
    skip: int = 0
    limit: int = 50


class SkillCategoriesResponse(BaseModel):
    """Response for skill categories listing."""
    categories: List[str]
    count: int


# =============================================================================
# SKILL MANAGEMENT SCHEMAS
# =============================================================================

class SkillCreate(BaseModel):
    """Request body for creating a skill."""
    slug: Optional[str] = Field(None, description="URL-safe identifier (auto-generated if not provided)")
    name: str = Field(..., description="Display name for the skill")
    description: Optional[str] = Field(None, description="Description of what the skill does")
    category: Optional[str] = Field(None, description="Category (e.g., coding, research, content)")
    prompt_template: str = Field(..., description="The prompt template with {{variable}} placeholders")
    input_schema: Dict[str, Any] = Field(default_factory=dict, description="JSON Schema for input parameters")
    output_schema: Optional[Dict[str, Any]] = Field(None, description="JSON Schema for expected output structure")
    output_format: Optional[str] = Field(None, description="Optional guidance for response format")
    required_tools: List[str] = Field(default_factory=list, description="MCP tools this skill needs")
    required_capabilities: List[str] = Field(default_factory=list, description="Capability taxonomy references")
    visibility: str = Field("ecosystem", description="Visibility: ecosystem, system, public")
    tags: List[str] = Field(default_factory=list, description="Tags for categorization")
    icon: Optional[str] = Field(None, description="Emoji or icon name")


class SkillUpdate(BaseModel):
    """Request body for updating a skill."""
    name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    prompt_template: Optional[str] = None
    input_schema: Optional[Dict[str, Any]] = None
    output_schema: Optional[Dict[str, Any]] = None
    output_format: Optional[str] = None
    required_tools: Optional[List[str]] = None
    required_capabilities: Optional[List[str]] = None
    visibility: Optional[str] = None
    tags: Optional[List[str]] = None
    icon: Optional[str] = None
    is_active: Optional[bool] = None
    # Publishing & Discovery
    is_published: Optional[bool] = None
    listed: Optional[bool] = None
    indexable: Optional[bool] = None
    featured: Optional[bool] = None
    # Fork Policy
    fork_policy: Optional[str] = None
    attribution_required: Optional[bool] = None


class SkillForkRequest(BaseModel):
    """Request body for forking a skill."""
    new_slug: Optional[str] = Field(None, description="Custom slug for forked skill")
    new_name: Optional[str] = Field(None, description="Custom name for forked skill")


# =============================================================================
# SKILL EXECUTION SCHEMAS
# =============================================================================

class SkillExecuteRequest(BaseModel):
    """Request body for executing a skill."""
    parameters: Dict[str, Any] = Field(default_factory=dict, description="Input parameters for the skill")
    agent_id: Optional[int] = Field(None, description="Agent to execute the skill (optional)")
    conversation_id: Optional[int] = Field(None, description="Conversation context (optional)")


class SkillExecuteResponse(BaseModel):
    """Response for skill execution."""
    execution_id: int
    status: str
    output: Optional[str] = None
    resolved_prompt: str
    duration_ms: Optional[float] = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_cost_usd: float = 0.0
    error_message: Optional[str] = None


class SkillExecutionResponse(BaseModel):
    """Full skill execution record."""
    id: int
    skill_id: int
    skill_version: Optional[str] = None
    ecosystem_id: Optional[int] = None
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None
    user_id: Optional[int] = None
    input_parameters: Dict[str, Any] = Field(default_factory=dict)
    resolved_prompt: Optional[str] = None
    status: str
    output: Optional[str] = None
    error_message: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    duration_ms: Optional[float] = None
    input_tokens: int = 0
    output_tokens: int = 0
    total_cost_usd: float = 0.0
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SkillExecutionListResponse(BaseModel):
    """Response for listing skill executions."""
    executions: List[SkillExecutionResponse]
    total: int
    skip: int = 0
    limit: int = 50


# =============================================================================
# SKILL PUBLISHING SCHEMAS
# =============================================================================

class SkillPublishRequest(BaseModel):
    """Request body for publishing a skill as system-wide."""
    confirm: bool = Field(..., description="Confirm publishing to all ecosystems")


class SkillPublishResponse(BaseModel):
    """Response for skill publishing."""
    success: bool
    skill_id: int
    visibility: str
    message: str
