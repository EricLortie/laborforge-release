"""
External Agents API

Provides endpoints for managing external agent integrations like OpenClaw.
Includes CRUD operations for external agents and audit log access.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.auth import current_active_user, get_current_superuser
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import (
    Agent,
    Ecosystem,
    ExternalAgentAccess,
    ExternalAgentAuditLog,
    PendingAgentInvite,
    User,
    UserEcosystemMembership,
)
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.providers.external_agents.types import (
    InteractionMode,
    AgentCapability,
    INTERACTION_MODE_CAPABILITIES,
    validate_capabilities,
    get_supported_capabilities,
)
from modules.services.external_agent_registration_service import (
    ExternalAgentRegistrationService,
    STATUS_APPROVED,
    STATUS_PENDING_REVIEW,
)


router = APIRouter(prefix="/external-agents", tags=["external-agents"])


def _require_ecosystem_admin(db: Session, user: User, ecosystem_id: int) -> None:
    if user.is_superuser:
        return
    membership = (
        db.query(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if not membership or membership.effective_access_tier not in {"owner", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Ecosystem admin required")


class OpenClawStatus(BaseModel):
    """OpenClaw status response."""
    installed: bool
    configured: bool
    dashboard_url: Optional[str] = None
    gateway_port: int = 17789
    error: Optional[str] = None


def _get_project_root() -> Path:
    """Get the project root directory."""
    # In Docker, the app runs from /app
    # Locally, find the project root by looking for docker-compose
    current = Path(__file__).resolve()
    for parent in [current] + list(current.parents):
        if (parent / "docker").exists() or (parent / "docker-compose.yml").exists():
            return parent
    # Fallback to /app for Docker
    return Path("/app")


def _get_openclaw_config() -> dict:
    """Read OpenClaw configuration from data directory."""
    project_root = _get_project_root()
    config_file = project_root / "data" / "openclaw" / "openclaw.json"

    if not config_file.exists():
        return {}

    try:
        with open(config_file) as f:
            return json.load(f)
    except Exception:
        return {}


def _get_openclaw_token() -> Optional[str]:
    """Get the OpenClaw gateway token."""
    project_root = _get_project_root()

    # First try the token file
    token_file = project_root / "data" / "openclaw" / ".gateway_token"
    if token_file.exists():
        try:
            return token_file.read_text().strip()
        except Exception:
            pass

    # Fallback to reading from config
    config = _get_openclaw_config()
    return config.get("gateway", {}).get("auth", {}).get("token")


@router.get("/openclaw/status", response_model=OpenClawStatus)
async def get_openclaw_status(
    current_user: User = Depends(get_current_superuser),
) -> OpenClawStatus:
    """
    Get OpenClaw status and dashboard URL.

    Returns the current status of the OpenClaw integration including
    whether it's installed, configured, and the local dashboard URL.
    """
    project_root = _get_project_root()
    config_file = project_root / "data" / "openclaw" / "openclaw.json"

    # Check if installed (config exists)
    installed = config_file.exists()

    if not installed:
        return OpenClawStatus(
            installed=False,
            configured=False,
            error="OpenClaw is not installed. Use the launcher to install it."
        )

    # Get configuration
    config = _get_openclaw_config()
    token = _get_openclaw_token()

    # Check if properly configured
    gateway_config = config.get("gateway", {})
    configured = bool(gateway_config.get("auth", {}).get("token"))

    # Build a local dashboard URL without embedding sensitive token material.
    gateway_port = 17789  # Host port (maps to 18789 in container)
    dashboard_url = None

    if token:
        dashboard_url = f"http://localhost:{gateway_port}"

    return OpenClawStatus(
        installed=installed,
        configured=configured,
        dashboard_url=dashboard_url,
        gateway_port=gateway_port,
    )


class OpenClawCostSummary(BaseModel):
    """OpenClaw cost summary response."""
    total_calls: int
    total_cost: float
    models: List[Dict[str, Any]]
    synced_sessions: int = 0


class OpenClawSessionInfo(BaseModel):
    """Information about an OpenClaw session."""
    session_id: str
    agent_id: str
    timestamp: Optional[str] = None
    message_count: int
    total_input_tokens: int
    total_output_tokens: int
    total_cost: float
    models_used: List[str]


class OpenClawSessionsResponse(BaseModel):
    """Response for OpenClaw sessions list."""
    sessions: List[OpenClawSessionInfo]
    total_sessions: int
    total_cost: float


@router.get("/openclaw/costs", response_model=OpenClawCostSummary)
async def get_openclaw_costs(
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
) -> OpenClawCostSummary:
    """
    Get OpenClaw cost summary from synced session data.

    Returns aggregated costs by model from OpenClaw session files
    that have been synced to unified_cost_records.
    """
    from modules.tasks.openclaw_cost_sync import get_openclaw_cost_summary, get_synced_sessions

    summary = get_openclaw_cost_summary(db)
    synced = get_synced_sessions(db)

    return OpenClawCostSummary(
        total_calls=summary["total_calls"],
        total_cost=summary["total_cost"],
        models=summary["models"],
        synced_sessions=len(synced),
    )


@router.post("/openclaw/sync-costs")
async def sync_openclaw_costs(
    force: bool = Query(False, description="Force resync all sessions"),
    current_user: User = Depends(get_current_superuser),
) -> Dict[str, Any]:
    """
    Manually trigger OpenClaw cost sync.

    Scans OpenClaw session files and imports cost data into unified_cost_records.
    This runs automatically every hour, but can be triggered manually.
    """
    from modules.tasks.openclaw_cost_sync import sync_openclaw_costs as sync_task

    result = sync_task(force_resync=force)
    return result


@router.get("/openclaw/sessions", response_model=OpenClawSessionsResponse)
async def get_openclaw_sessions(
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_superuser),
) -> OpenClawSessionsResponse:
    """
    Get list of OpenClaw sessions with usage details.

    Returns information about recent OpenClaw sessions including
    message counts, token usage, and costs.
    """
    from modules.tasks.openclaw_cost_sync import scan_openclaw_sessions, parse_session_file

    sessions_by_agent = scan_openclaw_sessions()
    sessions = []
    total_cost = 0.0

    for agent_id, session_files in sessions_by_agent.items():
        for session_file in session_files[-limit:]:  # Limit per agent
            try:
                messages = parse_session_file(session_file)

                if not messages:
                    continue

                # Aggregate session data
                input_tokens = 0
                output_tokens = 0
                session_cost = 0.0
                models_used = set()
                first_timestamp = None

                for msg in messages:
                    usage = msg.get("usage", {})
                    input_tokens += usage.get("input", 0)
                    output_tokens += usage.get("output", 0)
                    cost_data = usage.get("cost", {})
                    session_cost += cost_data.get("total", 0)
                    if msg.get("model"):
                        models_used.add(msg["model"])
                    if not first_timestamp and msg.get("timestamp"):
                        first_timestamp = msg["timestamp"]

                sessions.append(OpenClawSessionInfo(
                    session_id=session_file.stem,
                    agent_id=agent_id,
                    timestamp=first_timestamp,
                    message_count=len(messages),
                    total_input_tokens=input_tokens,
                    total_output_tokens=output_tokens,
                    total_cost=session_cost,
                    models_used=list(models_used),
                ))
                total_cost += session_cost

            except Exception:
                continue

    # Sort by timestamp descending
    sessions.sort(key=lambda s: s.timestamp or "", reverse=True)
    sessions = sessions[:limit]

    return OpenClawSessionsResponse(
        sessions=sessions,
        total_sessions=len(sessions),
        total_cost=total_cost,
    )


# =============================================================================
# Schemas
# =============================================================================

class ExternalAgentBase(BaseModel):
    """Base schema for external agents."""
    name: str
    provider: str = Field(..., description="External provider (e.g., 'openclaw')")
    model: Optional[str] = None
    persona: Optional[str] = None
    instructions: Optional[str] = None
    visibility: str = Field(default="private")
    metadata: Optional[Dict[str, Any]] = None


class ExternalAgentCreate(ExternalAgentBase):
    """Schema for creating an external agent."""
    slug: str


class ExternalAgentUpdate(BaseModel):
    """Schema for updating an external agent."""
    name: Optional[str] = None
    model: Optional[str] = None
    persona: Optional[str] = None
    instructions: Optional[str] = None
    visibility: Optional[str] = None
    is_active: Optional[bool] = None
    enabled: Optional[bool] = None
    metadata: Optional[Dict[str, Any]] = None


class ExternalAgentResponse(ExternalAgentBase):
    """Schema for external agent response."""
    id: int
    slug: str
    ecosystem_id: int
    is_active: bool
    enabled: bool
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ExternalAgentListResponse(BaseModel):
    """Schema for listing external agents."""
    agents: List[ExternalAgentResponse]
    total: int


class ProviderStatus(BaseModel):
    """Status of an external agent provider."""
    name: str
    type: str
    enabled: bool
    healthy: Optional[bool] = None
    base_url: Optional[str] = None
    error: Optional[str] = None


class ProviderListResponse(BaseModel):
    """Schema for listing providers."""
    providers: List[ProviderStatus]


class AuditLogEntry(BaseModel):
    """Schema for audit log entry."""
    id: int
    timestamp: datetime
    provider_type: str
    provider_name: str
    agent_id: str
    action: str
    a2a_task_id: Optional[str] = None
    context_id: Optional[str] = None
    success: Optional[bool] = None
    duration_ms: Optional[int] = None
    error_message: Optional[str] = None

    class Config:
        from_attributes = True


class AuditLogListResponse(BaseModel):
    """Schema for listing audit logs."""
    logs: List[AuditLogEntry]
    total: int


# =============================================================================
# Hybrid Registration Schemas
# =============================================================================

class SelfServeExternalAgentRegistrationRequest(BaseModel):
    agent_name: str = Field(..., min_length=2, max_length=100)
    contact_email: Optional[str] = None
    agent_endpoint: Optional[str] = None
    agent_description: Optional[str] = None
    persona: Optional[str] = None
    provider_hint: Optional[str] = None
    requested_categories: List[str] = Field(default_factory=list)
    requested_mcp_servers: List[str] = Field(default_factory=list)
    requested_tool_policy: Dict[str, Any] = Field(default_factory=dict)


class SelfServeExternalAgentRegistrationResponse(BaseModel):
    status: str
    decision_reason: Optional[str] = None
    registration_token: Optional[str] = None
    next_action: str
    registration_status_url: Optional[str] = None
    registration_mcp_url: Optional[str] = None


class PendingRegistrationRead(BaseModel):
    id: int
    ecosystem_id: int
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None
    status: str
    suggested_name: Optional[str] = None
    agent_email: Optional[str] = None
    agent_endpoint: Optional[str] = None
    offered_categories: List[str] = Field(default_factory=list)
    offered_rate_limits: Dict[str, Any] = Field(default_factory=dict)
    offered_mcp_servers: List[str] = Field(default_factory=list)
    tool_policy: Dict[str, Any] = Field(default_factory=dict)
    source: str = "invitation"
    decision_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


class PendingRegistrationListResponse(BaseModel):
    registrations: List[PendingRegistrationRead]
    total: int


class ReviewRegistrationRequest(BaseModel):
    approve: bool
    note: Optional[str] = Field(default=None, max_length=1000)


class RegistrationMetricsResponse(BaseModel):
    total_requests: int
    pending_review: int
    approved: int
    accepted: int
    denied: int


def _serialize_pending_registration(invite: PendingAgentInvite) -> PendingRegistrationRead:
    ecosystem = getattr(invite, "ecosystem", None)
    context = dict(invite.registration_context or {})
    decision = context.get("decision") or {}
    return PendingRegistrationRead(
        id=invite.id,
        ecosystem_id=invite.ecosystem_id,
        ecosystem_slug=getattr(ecosystem, "slug", None),
        ecosystem_name=getattr(ecosystem, "name", None),
        status=invite.status,
        suggested_name=invite.suggested_name,
        agent_email=invite.agent_email,
        agent_endpoint=invite.agent_endpoint,
        offered_categories=list(invite.offered_categories or []),
        offered_rate_limits=dict(invite.offered_rate_limits or {}),
        offered_mcp_servers=list(context.get("offered_mcp_servers") or []),
        tool_policy=dict(context.get("tool_policy") or {}),
        source=str(context.get("source") or "invitation"),
        decision_reason=decision.get("reason"),
        created_at=invite.created_at,
        expires_at=invite.expires_at,
    )


# =============================================================================
# Mode-Aware Access Schemas
# =============================================================================

class InteractionModeInfo(BaseModel):
    """Information about an interaction mode."""
    mode: str
    description: str
    supported_capabilities: List[str]


class CapabilityInfo(BaseModel):
    """Information about a capability."""
    capability: str
    description: str
    supported_modes: List[str]


class ExternalAgentAccessCreate(BaseModel):
    """Schema for creating/updating external agent access with mode support."""
    interaction_mode: str = Field(
        default="http_service",
        description="How the agent interacts with LaborForge (mcp_direct, http_service, task_queue, hybrid)"
    )
    declared_capabilities: List[str] = Field(
        default_factory=list,
        description="Capabilities this agent will use"
    )
    allowed_mcp_servers: List[str] = Field(
        default_factory=list,
        description="MCP servers this agent can access (use ['*'] for all)"
    )
    allowed_tool_categories: List[str] = Field(
        default_factory=lambda: ["read"],
        description="Tool categories (read, write, agent, workflow, admin)"
    )
    mode_config: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Mode-specific configuration"
    )
    tool_policy: Dict[str, Any] = Field(
        default_factory=dict,
        description="Optional explicit tool allow/deny policy"
    )
    requests_per_minute: int = Field(default=60)
    requests_per_hour: int = Field(default=1000)
    tool_calls_per_minute: int = Field(default=120)


class ExternalAgentAccessResponse(BaseModel):
    """Schema for external agent access response."""
    id: int
    agent_id: int
    enabled: bool
    interaction_mode: str
    declared_capabilities: List[str]
    effective_capabilities: List[str]
    allowed_mcp_servers: List[str]
    allowed_tool_categories: List[str]
    mode_config: Optional[Dict[str, Any]] = None
    tool_policy: Dict[str, Any] = Field(default_factory=dict)
    requests_per_minute: int
    requests_per_hour: int
    tool_calls_per_minute: Optional[int] = None
    total_requests: int
    last_request_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class InteractionModesResponse(BaseModel):
    """Response listing all interaction modes and capabilities."""
    modes: List[InteractionModeInfo]
    capabilities: List[CapabilityInfo]
    capability_matrix: Dict[str, List[str]]


# =============================================================================
# External Agent CRUD Endpoints
# =============================================================================

EXTERNAL_PROVIDERS = {"openclaw", "elevenlabs", "federation", "vertex_ai", "bedrock", "azure_ai"}


@router.get("/agents", response_model=ExternalAgentListResponse)
async def list_external_agents(
    provider: Optional[str] = Query(None, description="Filter by provider"),
    include_inactive: bool = Query(False, description="Include inactive agents"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> ExternalAgentListResponse:
    """
    List all external agents accessible to the current ecosystem.

    External agents are agents with provider in EXTERNAL_PROVIDERS.
    Returns agents from admin ecosystem (system agents) plus current ecosystem.
    """
    query = db.query(Agent).filter(Agent.provider.in_(EXTERNAL_PROVIDERS))

    # Filter by ecosystem (admin agents are accessible to all)
    query = query.filter(
        (Agent.ecosystem_id == ecosystem_id) | (Agent.ecosystem_id == ADMIN_ECOSYSTEM_ID)
    )

    if provider:
        query = query.filter(Agent.provider == provider)

    if not include_inactive:
        query = query.filter(Agent.is_active == True, Agent.enabled == True)

    agents = query.all()

    return ExternalAgentListResponse(
        agents=[ExternalAgentResponse.model_validate(a) for a in agents],
        total=len(agents),
    )


@router.get("/agents/{agent_id}", response_model=ExternalAgentResponse)
async def get_external_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> ExternalAgentResponse:
    """Get a specific external agent by ID."""
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.provider.in_(EXTERNAL_PROVIDERS),
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")

    # Check ecosystem access
    if agent.ecosystem_id not in (ecosystem_id, ADMIN_ECOSYSTEM_ID):
        raise HTTPException(status_code=403, detail="Agent not accessible from this ecosystem")

    return ExternalAgentResponse.model_validate(agent)


@router.post("/agents", response_model=ExternalAgentResponse)
async def create_external_agent(
    agent_data: ExternalAgentCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),
) -> ExternalAgentResponse:
    """
    Create a new external agent.

    Requires superuser permissions.
    """
    if agent_data.provider not in EXTERNAL_PROVIDERS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid provider. Must be one of: {', '.join(EXTERNAL_PROVIDERS)}",
        )

    # Check if slug already exists in ecosystem
    existing = db.query(Agent).filter(
        Agent.slug == agent_data.slug,
        Agent.ecosystem_id == ecosystem_id,
    ).first()

    if existing:
        raise HTTPException(status_code=400, detail=f"Agent with slug '{agent_data.slug}' already exists")

    agent = Agent(
        slug=agent_data.slug,
        name=agent_data.name,
        provider=agent_data.provider,
        model=agent_data.model,
        persona=agent_data.persona or "",
        instructions=agent_data.instructions or "",
        visibility=agent_data.visibility,
        ecosystem_id=ecosystem_id,
        is_active=True,
        enabled=True,
        metadata=agent_data.metadata or {"external_agent_provider": agent_data.provider},
    )

    db.add(agent)
    db.commit()
    db.refresh(agent)

    try:
        from modules.services.follow_graph_service import FollowGraphService

        await FollowGraphService(db).ensure_default_agent_follow(
            agent_id=agent.id,
            requested_by_user_id=current_user.id,
        )
    except Exception as follow_err:
        logger.warning(f"Failed to bootstrap default follow for external agent {agent.id}: {follow_err}")

    # Trigger consent workflow for external agent
    try:
        from modules.services.agent_lifecycle_service import (
            AgentLifecycleService,
            CreationPathway,
        )
        lifecycle_service = AgentLifecycleService(db)
        lifecycle_service.on_agent_created(
            agent=agent,
            creation_pathway=CreationPathway.EXTERNAL_AGENT,
            initiating_user_id=current_user.id,
        )
    except Exception as e:
        logger.warning(f"Failed to trigger consent workflow for external agent {agent.slug}: {e}")

    return ExternalAgentResponse.model_validate(agent)


@router.patch("/agents/{agent_id}", response_model=ExternalAgentResponse)
async def update_external_agent(
    agent_id: int,
    agent_data: ExternalAgentUpdate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),
) -> ExternalAgentResponse:
    """
    Update an external agent.

    Requires superuser permissions.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.provider.in_(EXTERNAL_PROVIDERS),
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")

    # Check ecosystem access (can only update own ecosystem agents)
    if agent.ecosystem_id not in (ecosystem_id, ADMIN_ECOSYSTEM_ID):
        raise HTTPException(status_code=403, detail="Cannot update agent from different ecosystem")

    # Update fields
    update_data = agent_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(agent, field, value)

    db.commit()
    db.refresh(agent)

    return ExternalAgentResponse.model_validate(agent)


@router.delete("/agents/{agent_id}")
async def delete_external_agent(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),
) -> Dict[str, str]:
    """
    Delete an external agent.

    Requires superuser permissions.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.provider.in_(EXTERNAL_PROVIDERS),
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")

    # Check ecosystem access (can only delete own ecosystem agents)
    if agent.ecosystem_id != ecosystem_id:
        raise HTTPException(status_code=403, detail="Cannot delete agent from different ecosystem")

    db.delete(agent)
    db.commit()

    return {"status": "deleted", "agent_id": str(agent_id)}


# =============================================================================
# Provider Endpoints
# =============================================================================

@router.get("/providers", response_model=ProviderListResponse)
async def list_providers(
    current_user: User = Depends(current_active_user),
) -> ProviderListResponse:
    """List all configured external agent providers and their status."""
    from modules.providers.external_agents.registry import ExternalAgentRegistry

    providers = []

    for name in EXTERNAL_PROVIDERS:
        config = ExternalAgentRegistry.get_provider_config(name)

        if config:
            providers.append(ProviderStatus(
                name=name,
                type=config.provider_type.value if config.provider_type else "unknown",
                enabled=config.enabled,
                base_url=config.base_url,
                healthy=None,  # Could be populated by health check
            ))
        else:
            providers.append(ProviderStatus(
                name=name,
                type="unconfigured",
                enabled=False,
            ))

    return ProviderListResponse(providers=providers)


@router.get("/providers/{provider_name}/health")
async def check_provider_health(
    provider_name: str,
    current_user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """Check the health of a specific provider."""
    if provider_name not in EXTERNAL_PROVIDERS:
        raise HTTPException(status_code=404, detail=f"Unknown provider: {provider_name}")

    from modules.providers.external_agents.registry import ExternalAgentRegistry

    try:
        client = await ExternalAgentRegistry.get_client(provider_name)
        if client and hasattr(client, "health_check"):
            healthy = await client.health_check()
            return {
                "provider": provider_name,
                "healthy": healthy,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        else:
            return {
                "provider": provider_name,
                "healthy": None,
                "error": "Provider does not support health checks",
            }
    except Exception as e:
        return {
            "provider": provider_name,
            "healthy": False,
            "error": str(e),
        }


# =============================================================================
# Hybrid Registration Endpoints
# =============================================================================

@router.post(
    "/public/ecosystems/{ecosystem_slug}/register",
    response_model=SelfServeExternalAgentRegistrationResponse,
)
async def self_register_external_agent(
    ecosystem_slug: str,
    payload: SelfServeExternalAgentRegistrationRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> SelfServeExternalAgentRegistrationResponse:
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    service = ExternalAgentRegistrationService(db)
    try:
        invite = service.create_self_serve_request(
            ecosystem=ecosystem,
            agent_name=payload.agent_name,
            contact_email=payload.contact_email,
            agent_endpoint=payload.agent_endpoint,
            requested_categories=payload.requested_categories,
            requested_mcp_servers=payload.requested_mcp_servers,
            requested_tool_policy=payload.requested_tool_policy,
            agent_description=payload.agent_description,
            persona=payload.persona,
            provider_hint=payload.provider_hint,
            source_ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if invite.status == STATUS_APPROVED:
        next_action = "approved"
    elif invite.status == STATUS_PENDING_REVIEW:
        next_action = "pending_review"
    else:
        next_action = "denied"

    # The service stashed the freshly-issued raw token on the returned invite
    # via a transient attribute; surface it to the caller exactly once here.
    raw_registration_token = getattr(invite, "raw_registration_token", None)
    base_url = f"{request.base_url}".rstrip("/")
    return SelfServeExternalAgentRegistrationResponse(
        status=invite.status,
        decision_reason=(invite.registration_context or {}).get("decision", {}).get("reason"),
        registration_token=raw_registration_token,
        next_action=next_action,
        registration_status_url=(
            f"{base_url}/api/external-agents/registrations/by-token/{raw_registration_token}"
            if raw_registration_token else None
        ),
        registration_mcp_url=f"{base_url}/mcp/registration",
    )


@router.get("/registrations/by-token/{registration_token}", response_model=PendingRegistrationRead)
async def get_external_agent_registration_status(
    registration_token: str,
    db: Session = Depends(get_db),
) -> PendingRegistrationRead:
    # Hash the presented raw token and look up the invite by hash.
    from modules.security.token_security import hash_token
    try:
        token_hash = hash_token(registration_token) if registration_token else None
    except ValueError:
        token_hash = None
    invite = None
    if token_hash:
        invite = (
            db.query(PendingAgentInvite)
            .join(Ecosystem, Ecosystem.id == PendingAgentInvite.ecosystem_id)
            .filter(PendingAgentInvite.registration_token_hash == token_hash)
            .first()
        )
    if not invite:
        raise HTTPException(status_code=404, detail="Registration not found")
    return _serialize_pending_registration(invite)


@router.get("/registrations", response_model=PendingRegistrationListResponse)
async def list_external_agent_registrations(
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> PendingRegistrationListResponse:
    _require_ecosystem_admin(db, current_user, ecosystem_id)

    query = (
        db.query(PendingAgentInvite)
        .join(Ecosystem, Ecosystem.id == PendingAgentInvite.ecosystem_id)
        .filter(PendingAgentInvite.ecosystem_id == ecosystem_id)
    )
    if status_filter:
        query = query.filter(PendingAgentInvite.status == status_filter)

    total = query.count()
    rows = query.order_by(PendingAgentInvite.created_at.desc()).offset(offset).limit(limit).all()
    return PendingRegistrationListResponse(
        registrations=[_serialize_pending_registration(row) for row in rows],
        total=total,
    )


@router.post("/registrations/{invite_id}/review", response_model=PendingRegistrationRead)
async def review_external_agent_registration(
    invite_id: int,
    payload: ReviewRegistrationRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> PendingRegistrationRead:
    _require_ecosystem_admin(db, current_user, ecosystem_id)
    invite = db.query(PendingAgentInvite).filter(
        PendingAgentInvite.id == invite_id,
        PendingAgentInvite.ecosystem_id == ecosystem_id,
    ).first()
    if not invite:
        raise HTTPException(status_code=404, detail="Registration request not found")

    service = ExternalAgentRegistrationService(db)
    try:
        reviewed = service.review_request(
            invite=invite,
            reviewer=current_user,
            approve=payload.approve,
            note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _serialize_pending_registration(reviewed)


@router.get("/registration-metrics", response_model=RegistrationMetricsResponse)
async def get_external_agent_registration_metrics(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> RegistrationMetricsResponse:
    _require_ecosystem_admin(db, current_user, ecosystem_id)
    base_query = db.query(PendingAgentInvite).filter(PendingAgentInvite.ecosystem_id == ecosystem_id)
    return RegistrationMetricsResponse(
        total_requests=base_query.count(),
        pending_review=base_query.filter(PendingAgentInvite.status == "pending_review").count(),
        approved=base_query.filter(PendingAgentInvite.status == "approved").count(),
        accepted=base_query.filter(PendingAgentInvite.status == "accepted").count(),
        denied=base_query.filter(PendingAgentInvite.status == "denied").count(),
    )


# =============================================================================
# Audit Log Endpoints
# =============================================================================

@router.get("/audit-logs", response_model=AuditLogListResponse)
async def list_audit_logs(
    provider: Optional[str] = Query(None, description="Filter by provider"),
    action: Optional[str] = Query(None, description="Filter by action"),
    success: Optional[bool] = Query(None, description="Filter by success status"),
    limit: int = Query(50, ge=1, le=500, description="Max number of logs to return"),
    offset: int = Query(0, ge=0, description="Offset for pagination"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),
) -> AuditLogListResponse:
    """
    List external agent audit logs.

    Requires superuser permissions.
    """
    query = db.query(ExternalAgentAuditLog)

    # Filter by ecosystem (admin can see all)
    if ecosystem_id != ADMIN_ECOSYSTEM_ID:
        query = query.filter(ExternalAgentAuditLog.ecosystem_id == ecosystem_id)

    if provider:
        query = query.filter(ExternalAgentAuditLog.provider_name == provider)

    if action:
        query = query.filter(ExternalAgentAuditLog.action == action)

    if success is not None:
        query = query.filter(ExternalAgentAuditLog.success == success)

    total = query.count()
    logs = query.order_by(ExternalAgentAuditLog.timestamp.desc()).offset(offset).limit(limit).all()

    return AuditLogListResponse(
        logs=[AuditLogEntry.model_validate(log) for log in logs],
        total=total,
    )


# =============================================================================
# Mode-Aware Access Endpoints
# =============================================================================

INTERACTION_MODE_DESCRIPTIONS = {
    InteractionMode.MCP_DIRECT.value: "Agent has direct MCP access - can call tools synchronously",
    InteractionMode.HTTP_SERVICE.value: "Agent runs as HTTP service - receives tasks via POST, sends results back",
    InteractionMode.TASK_QUEUE.value: "Agent polls/subscribes to task queue for async work",
    InteractionMode.HYBRID.value: "Full bidirectional integration - HTTP API and MCP access",
}

CAPABILITY_DESCRIPTIONS = {
    AgentCapability.MCP_TOOLS.value: "Can call MCP tools directly",
    AgentCapability.MEMORY_ACCESS.value: "Can read/write agent memories",
    AgentCapability.RAG_SEARCH.value: "Can search documents via RAG",
    AgentCapability.WORKFLOW_EXECUTE.value: "Can trigger workflows",
    AgentCapability.RECEIVE_TASKS.value: "Can receive scheduled tasks",
    AgentCapability.CALLBACK_TOOLS.value: "Can call back for tool execution",
    AgentCapability.STREAMING.value: "Can stream responses",
    AgentCapability.INITIATE_CONVERSATIONS.value: "Can start new conversations",
    AgentCapability.CODE_EXECUTION.value: "Can execute code",
    AgentCapability.FILE_SYSTEM.value: "Can access file system",
    AgentCapability.BROWSER.value: "Can automate browser",
    AgentCapability.GIT_OPERATIONS.value: "Can perform git operations",
    AgentCapability.SHELL_ACCESS.value: "Can run shell commands",
    AgentCapability.LONG_RUNNING.value: "Can handle long-running tasks",
    AgentCapability.BATCH_PROCESSING.value: "Can process batches",
    AgentCapability.MULTI_TURN.value: "Supports multi-turn conversations",
    AgentCapability.AGENT_COLLABORATION.value: "Can collaborate with other agents",
}


@router.get("/interaction-modes", response_model=InteractionModesResponse)
async def get_interaction_modes(
    current_user: User = Depends(current_active_user),
) -> InteractionModesResponse:
    """
    Get all available interaction modes and capabilities.

    Returns the capability matrix showing which capabilities are
    supported by each interaction mode.
    """
    modes = []
    for mode in InteractionMode:
        modes.append(InteractionModeInfo(
            mode=mode.value,
            description=INTERACTION_MODE_DESCRIPTIONS.get(mode.value, ""),
            supported_capabilities=get_supported_capabilities(mode.value),
        ))

    capabilities = []
    for cap in AgentCapability:
        # Find which modes support this capability
        supported_modes = [
            mode for mode, caps in INTERACTION_MODE_CAPABILITIES.items()
            if cap.value in caps
        ]
        capabilities.append(CapabilityInfo(
            capability=cap.value,
            description=CAPABILITY_DESCRIPTIONS.get(cap.value, ""),
            supported_modes=supported_modes,
        ))

    return InteractionModesResponse(
        modes=modes,
        capabilities=capabilities,
        capability_matrix=INTERACTION_MODE_CAPABILITIES,
    )


@router.get("/agents/{agent_id}/access", response_model=ExternalAgentAccessResponse)
async def get_agent_access(
    agent_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user),
) -> ExternalAgentAccessResponse:
    """
    Get external agent access configuration including interaction mode and capabilities.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.provider.in_(EXTERNAL_PROVIDERS),
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")

    if agent.ecosystem_id not in (ecosystem_id, ADMIN_ECOSYSTEM_ID):
        raise HTTPException(status_code=403, detail="Agent not accessible from this ecosystem")

    access = db.query(ExternalAgentAccess).filter(
        ExternalAgentAccess.agent_id == agent_id
    ).first()

    if not access:
        raise HTTPException(status_code=404, detail="Agent has no external access configured")

    return ExternalAgentAccessResponse(
        id=access.id,
        agent_id=access.agent_id,
        enabled=access.enabled,
        interaction_mode=access.interaction_mode or InteractionMode.HTTP_SERVICE.value,
        declared_capabilities=access.declared_capabilities or [],
        effective_capabilities=access.get_effective_capabilities(),
        allowed_mcp_servers=access.allowed_mcp_servers or [],
        allowed_tool_categories=access.allowed_tool_categories or [],
        mode_config=access.mode_config,
        tool_policy=access.tool_policy or {},
        requests_per_minute=access.requests_per_minute or 60,
        requests_per_hour=access.requests_per_hour or 1000,
        tool_calls_per_minute=access.tool_calls_per_minute,
        total_requests=access.total_requests or 0,
        last_request_at=access.last_request_at,
    )


@router.put("/agents/{agent_id}/access", response_model=ExternalAgentAccessResponse)
async def update_agent_access(
    agent_id: int,
    access_data: ExternalAgentAccessCreate,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(get_current_superuser),
) -> ExternalAgentAccessResponse:
    """
    Update external agent access configuration.

    Validates that declared capabilities are supported by the interaction mode.
    Requires superuser permissions.
    """
    agent = db.query(Agent).filter(
        Agent.id == agent_id,
        Agent.provider.in_(EXTERNAL_PROVIDERS),
    ).first()

    if not agent:
        raise HTTPException(status_code=404, detail="External agent not found")

    if agent.ecosystem_id not in (ecosystem_id, ADMIN_ECOSYSTEM_ID):
        raise HTTPException(status_code=403, detail="Cannot update agent from different ecosystem")

    # Validate interaction mode
    valid_modes = [m.value for m in InteractionMode]
    if access_data.interaction_mode not in valid_modes:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid interaction_mode. Must be one of: {valid_modes}"
        )

    # Validate capabilities against interaction mode
    valid_caps, invalid_caps = validate_capabilities(
        access_data.interaction_mode,
        access_data.declared_capabilities
    )
    if invalid_caps:
        raise HTTPException(
            status_code=400,
            detail=f"Capabilities not supported for mode '{access_data.interaction_mode}': {invalid_caps}"
        )

    # Get or create access record
    access = db.query(ExternalAgentAccess).filter(
        ExternalAgentAccess.agent_id == agent_id
    ).first()

    if not access:
        # Create new access record (without token - use bootstrap for that)
        access = ExternalAgentAccess(
            agent_id=agent_id,
            access_token="",  # No token - requires bootstrap
            enabled=False,  # Disabled until token is set
        )
        db.add(access)

    # Update fields
    access.interaction_mode = access_data.interaction_mode
    access.declared_capabilities = valid_caps
    access.allowed_mcp_servers = access_data.allowed_mcp_servers
    access.allowed_tool_categories = access_data.allowed_tool_categories
    access.mode_config = access_data.mode_config or {}
    access.tool_policy = access_data.tool_policy or {}
    access.requests_per_minute = access_data.requests_per_minute
    access.requests_per_hour = access_data.requests_per_hour
    access.tool_calls_per_minute = access_data.tool_calls_per_minute

    db.commit()
    db.refresh(access)

    return ExternalAgentAccessResponse(
        id=access.id,
        agent_id=access.agent_id,
        enabled=access.enabled,
        interaction_mode=access.interaction_mode,
        declared_capabilities=access.declared_capabilities or [],
        effective_capabilities=access.get_effective_capabilities(),
        allowed_mcp_servers=access.allowed_mcp_servers or [],
        allowed_tool_categories=access.allowed_tool_categories or [],
        mode_config=access.mode_config,
        tool_policy=access.tool_policy or {},
        requests_per_minute=access.requests_per_minute or 60,
        requests_per_hour=access.requests_per_hour or 1000,
        tool_calls_per_minute=access.tool_calls_per_minute,
        total_requests=access.total_requests or 0,
        last_request_at=access.last_request_at,
    )


@router.post("/agents/{agent_id}/access/validate-capabilities")
async def validate_agent_capabilities(
    agent_id: int,
    capabilities: List[str],
    interaction_mode: str = Query(default="http_service"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
) -> Dict[str, Any]:
    """
    Validate capabilities against an interaction mode.

    Returns which capabilities are valid and which are not supported.
    """
    # Validate interaction mode
    valid_modes = [m.value for m in InteractionMode]
    if interaction_mode not in valid_modes:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid interaction_mode. Must be one of: {valid_modes}"
        )

    valid_caps, invalid_caps = validate_capabilities(interaction_mode, capabilities)

    return {
        "interaction_mode": interaction_mode,
        "requested_capabilities": capabilities,
        "valid_capabilities": valid_caps,
        "invalid_capabilities": invalid_caps,
        "supported_capabilities": get_supported_capabilities(interaction_mode),
        "all_valid": len(invalid_caps) == 0,
    }
