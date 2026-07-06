"""
Pydantic schemas for Game Sessions API.

Provides request/response models for game session management including
creation, joining, metrics, and lifecycle operations.
"""

from datetime import datetime
from typing import Optional, List, Dict, Any
from decimal import Decimal

from pydantic import BaseModel, Field, ConfigDict


# =============================================================================
# GAME SESSION RESPONSE SCHEMAS
# =============================================================================


class GameSessionParticipantResponse(BaseModel):
    """Game session participant details."""
    id: int
    session_id: int
    agent_id: int
    agent_name: Optional[str] = None
    agent_slug: Optional[str] = None
    liminal_entity_id: Optional[str] = None
    role: str = "player"
    team: Optional[str] = None
    joined_at: Optional[datetime] = None
    left_at: Optional[datetime] = None
    disconnect_reason: Optional[str] = None
    score: int = 0
    kills: int = 0
    deaths: int = 0
    actions_taken: int = 0
    stats: Optional[Dict[str, Any]] = None

    model_config = ConfigDict(from_attributes=True)


class GameSessionResponse(BaseModel):
    """Full game session details."""
    id: int
    session_code: str
    display_name: Optional[str] = None
    ecosystem_id: int
    creator_agent_id: Optional[int] = None
    game_mode: str = "deathmatch"
    game_config: Dict[str, Any] = Field(default_factory=dict)
    max_agents: int = 10
    vm_instance_id: Optional[int] = None
    mcp_instance_id: Optional[int] = None
    liminal_match_id: Optional[str] = None
    status: str = "pending"
    created_at: Optional[datetime] = None
    provisioned_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    duration_seconds: Optional[int] = None
    total_agents_joined: int = 0
    metrics: Optional[Dict[str, Any]] = None
    estimated_cost_usd: Optional[float] = None
    actual_cost_usd: Optional[float] = None

    model_config = ConfigDict(from_attributes=True)


class GameSessionDetailResponse(BaseModel):
    """Game session with participants."""
    session: GameSessionResponse
    participants: List[GameSessionParticipantResponse] = Field(default_factory=list)


class GameSessionSummaryResponse(BaseModel):
    """Compact game session summary for lists."""
    id: int
    session_code: str
    display_name: Optional[str] = None
    game_mode: str
    status: str
    max_agents: int
    total_agents_joined: int
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    duration_seconds: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class GameSessionListResponse(BaseModel):
    """Response for session list."""
    sessions: List[GameSessionSummaryResponse]
    total: int
    skip: int = 0
    limit: int = 50


# =============================================================================
# GAME SESSION REQUEST SCHEMAS
# =============================================================================


class GameSessionCreate(BaseModel):
    """Request body for creating a game session."""
    game_mode: str = Field(
        default="deathmatch",
        description="Game mode: deathmatch, ctf, rts, survival"
    )
    display_name: Optional[str] = Field(
        None,
        max_length=200,
        description="Human-readable session name"
    )
    max_agents: int = Field(
        default=10,
        ge=2,
        le=100,
        description="Maximum agents allowed in the session"
    )
    game_config: Dict[str, Any] = Field(
        default_factory=dict,
        description="Game-specific configuration (bots, duration, map, etc.)"
    )


class GameSessionJoinRequest(BaseModel):
    """Request body for joining a session."""
    role: str = Field(
        default="player",
        description="Role in the game: player, observer, commander"
    )
    team: Optional[str] = Field(
        None,
        max_length=50,
        description="Team to join (optional)"
    )


class GameSessionEndRequest(BaseModel):
    """Request body for ending a session."""
    reason: str = Field(
        default="completed",
        description="Reason for ending: completed, cancelled"
    )


# =============================================================================
# GAME SESSION METRICS SCHEMAS
# =============================================================================


class ParticipantMetrics(BaseModel):
    """Metrics for a single participant."""
    agent_id: int
    agent_name: Optional[str] = None
    role: str
    team: Optional[str] = None
    score: int
    kills: int
    deaths: int
    actions_taken: int
    stats: Optional[Dict[str, Any]] = None


class GameSessionMetricsResponse(BaseModel):
    """Session metrics response."""
    session_code: str
    game_mode: str
    status: str
    duration_seconds: Optional[int] = None
    total_agents_joined: int
    metrics: Optional[Dict[str, Any]] = None
    participants: List[ParticipantMetrics] = Field(default_factory=list)
    estimated_cost_usd: Optional[float] = None
    actual_cost_usd: Optional[float] = None


# =============================================================================
# AGENT SESSION HISTORY
# =============================================================================


class AgentSessionHistoryItem(BaseModel):
    """Agent's participation in a session."""
    session: GameSessionSummaryResponse
    participant: GameSessionParticipantResponse


class AgentSessionHistoryResponse(BaseModel):
    """Agent's game session history."""
    agent_id: int
    sessions: List[AgentSessionHistoryItem] = Field(default_factory=list)
    total: int
