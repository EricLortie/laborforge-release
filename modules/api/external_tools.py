"""
External Tools API

API endpoints for external agents to execute LaborForge tools.
External agents authenticate with a token and can call tools they have permission for.

Endpoints:
- POST /api/external/tools/execute - Execute a tool
- GET /api/external/tools/available - List available tools
- GET /api/external/tools/health - Health check
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import ExternalAgentAccess
from modules.providers.external_agents.tool_gateway import ExternalToolGateway

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/external", tags=["external-tools"])


def _client_ip(request: Request) -> str:
    """First X-Forwarded-For hop (the real client behind the LB), else peer.

    Mirrors ``modules.api.public.utils.get_client_ip`` — kept local to avoid
    importing that module's dependency graph at app-startup import time.
    """
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# =============================================================================
# Request/Response Models
# =============================================================================

class ToolExecuteRequest(BaseModel):
    """Request to execute a tool."""
    tool: str = Field(..., description="Name of the tool to execute")
    params: Dict[str, Any] = Field(default_factory=dict, description="Tool parameters")
    context: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional context (conversation_id, reason)"
    )


class ToolExecuteResponse(BaseModel):
    """Response from tool execution.

    ``payment_gates`` surfaces any pay-gate events the dispatcher
    attached to this call. In v1's placeholder mode the field is
    populated for audit / observability even though the call always
    proceeded; in Phase 2 (real payments) external agents read this
    to learn what was charged or what they need to acknowledge via
    POST /api/payment-gates/{request_id}/acknowledge.

    Each entry mirrors the SSE ``payment_gate`` event payload
    described in modules/services/payment_gate_service.py.
    """
    success: bool
    tool: str
    result: Optional[Any] = None
    error: Optional[Dict[str, str]] = None
    execution_time_ms: int
    request_id: Optional[str] = None
    payment_gates: Optional[List[Dict[str, Any]]] = None


class AvailableToolsResponse(BaseModel):
    """Response listing available tools.

    Includes a ``categorized_exclusions`` list explaining why specific
    tools that exist in the registry were excluded from this agent's
    catalog. Consumers (smoke tests, admin UIs, agent-side client
    libraries) should use this to distinguish:

      - "tool doesn't exist anywhere"  (registry drift, hard fail)
      - "tool exists but is out of this agent's scope"  (soft skip with
        a clear reason)

    Each exclusion has keys: ``tool_name``, ``server_name``, ``reason``
    (one of: ``interaction_mode_unsupported``, ``missing_capability``,
    ``no_allowed_servers``, ``server_not_allowed``, ``category_not_allowed``,
    ``policy_denied``), and ``detail`` (human-readable).
    """
    agent_id: int
    agent_slug: str
    tools: List[Dict[str, Any]]
    rate_limits: Dict[str, int]
    categorized_exclusions: List[Dict[str, Any]] = []


class HealthResponse(BaseModel):
    """Health check response."""
    status: str
    agent_id: Optional[int] = None
    agent_name: Optional[str] = None


# =============================================================================
# Authentication Dependency
# =============================================================================

async def get_external_agent_access(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
) -> ExternalAgentAccess:
    """
    Authenticate external agent from Bearer token.

    Raises HTTPException if authentication fails.
    """
    if not authorization:
        raise HTTPException(
            status_code=401,
            detail="Authorization header required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Extract token from "Bearer <token>"
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Invalid authorization header format. Use: Bearer <token>",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = parts[1]

    # Authenticate
    gateway = ExternalToolGateway(db)
    success, access, error = gateway.authenticate(token)

    if not success:
        raise HTTPException(
            status_code=401,
            detail=error or "Authentication failed",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Enforce the per-credential source-IP allowlist (defense-in-depth).
    # No-op for rows without allowed_ip_ranges (dev profile, legacy rows).
    ip_ok, ip_error = gateway.check_ip_allowlist(access, _client_ip(request))
    if not ip_ok:
        raise HTTPException(
            status_code=403,
            detail=ip_error or "Source IP not permitted for this credential",
        )

    # Check rate limit
    allowed, rate_error = gateway.check_rate_limit(access)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=rate_error or "Rate limit exceeded",
            headers={"Retry-After": "60"},
        )

    # Record the request
    gateway.record_request(access)

    return access


# =============================================================================
# Endpoints
# =============================================================================

@router.post("/tools/execute", response_model=ToolExecuteResponse)
async def execute_tool(
    request: ToolExecuteRequest,
    http_request: Request,
    access: ExternalAgentAccess = Depends(get_external_agent_access),
    db: Session = Depends(get_db),
):
    """
    Execute a tool on behalf of an external agent.

    Uses the same MCP infrastructure as internal agents. The tool must:
    1. Be discoverable by the agent (via MCP tool discovery)
    2. Be in a category the agent has permission for

    All executions are logged for auditing.
    """
    gateway = ExternalToolGateway(db)

    # Execute tool - permission check is done inside with full tool context
    result = await gateway.execute_tool(
        access=access,
        tool_name=request.tool,
        params=request.params,
        context=request.context,
    )

    # Add request ID if available
    request_id = http_request.headers.get("X-Request-ID")
    if request_id:
        result["request_id"] = request_id

    return result


@router.get("/tools/available", response_model=AvailableToolsResponse)
async def list_available_tools(
    access: ExternalAgentAccess = Depends(get_external_agent_access),
    db: Session = Depends(get_db),
):
    """
    List tools available to this external agent.

    Returns tools based on the agent's category permissions.
    """
    gateway = ExternalToolGateway(db)
    tools, exclusions = gateway.get_available_tools_and_exclusions(access)

    return AvailableToolsResponse(
        agent_id=access.agent_id,
        agent_slug=access.agent.slug if access.agent else "unknown",
        tools=tools,
        rate_limits={
            "requests_per_minute": access.requests_per_minute,
            "requests_per_hour": access.requests_per_hour,
        },
        categorized_exclusions=exclusions,
    )


@router.get("/tools/health", response_model=HealthResponse)
async def health_check(
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db),
):
    """
    Health check endpoint for external agents.

    If a valid token is provided, returns agent info.
    Otherwise returns basic health status.
    """
    if not authorization:
        return HealthResponse(status="ok")

    # Try to authenticate
    try:
        parts = authorization.split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1]
            gateway = ExternalToolGateway(db)
            success, access, _ = gateway.authenticate(token)

            if success and access:
                return HealthResponse(
                    status="authenticated",
                    agent_id=access.agent_id,
                    agent_name=access.agent.name if access.agent else None,
                )
    except Exception:
        pass

    return HealthResponse(status="ok")


@router.get("/tools/categories")
async def list_tool_categories():
    """
    List tool categories and their descriptions.

    Categories are dynamically inferred from tool names and MCP server types.
    Use GET /tools/available to see which specific tools you have access to.

    This endpoint does not require authentication.
    """
    return {
        "categories": {
            "read": "Search, retrieval, and listing operations",
            "write": "Create, update, and delete operations",
            "agent": "Agent communication and collaboration",
            "workflow": "Workflow management and execution",
            "admin": "System administration and diagnostics",
        },
        "inference_rules": {
            "read": "Tools starting with get_, list_, search_, find_, recall_, retrieve_",
            "write": "Tools starting with create_, add_, update_, delete_, save_, store_",
            "agent": "Tools from collaboration/social/communication servers",
            "workflow": "Tools from workflow servers or containing 'workflow'",
            "admin": "Tools from admin servers (except read-only ones)",
        },
        "note": "Tool categories are inferred from tool/server names. Use GET /tools/available to see your permitted tools with their categories.",
    }
