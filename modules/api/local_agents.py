"""
Local Coding Agents API

API endpoints for managing local coding agent integrations (Local Coding Agent,
Claude Code, Cursor, etc.).

This API allows:
- Bootstrapping local agent registrations with configurable permissions
- Managing tokens and access
- Testing platform tool execution
- Health checks for agent connectivity
"""

import logging
from typing import Dict, Any, Optional, List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.models import User
from modules.services.local_agent_registration_service import (
    AgentType,
    CredentialStorage,
    PERMISSION_CATEGORIES,
    AGENT_TYPE_CONFIGS,
    bootstrap_local_agent,
    get_local_agent_status,
)
from modules.services.local_coding_agent_registration_service import (
    bootstrap_local_coding_agent,
    get_local_coding_agent_status,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/local-agents", tags=["local-agents"])


# Request/Response Models

class BootstrapRequest(BaseModel):
    """Request to bootstrap a local agent registration."""
    agent_type: str = Field(
        default="generic",
        description="Agent type: claude-code, cursor, windsurf, vscode, generic"
    )
    categories: Optional[List[str]] = Field(
        default=None,
        description="Permission categories (defaults to recommended for agent type)"
    )
    storage: str = Field(
        default="global_file",
        description="Token storage: environment, project_file, global_file"
    )
    force: bool = Field(
        default=False,
        description="Force regenerate token even if valid one exists"
    )


class BootstrapResponse(BaseModel):
    """Response from bootstrap operation."""
    success: bool
    action: Optional[str] = None
    agent: Optional[Dict[str, Any]] = None
    access: Optional[Dict[str, Any]] = None
    storage: Optional[str] = None
    admin_access: Optional[bool] = None
    message: Optional[str] = None
    error: Optional[str] = None


class StatusResponse(BaseModel):
    """Local agent registration status."""
    registered: bool
    agent_type: str
    agent: Optional[Dict[str, Any]] = None
    access: Optional[Dict[str, Any]] = None
    token: Optional[Dict[str, Any]] = None
    admin_access: Optional[bool] = None
    message: Optional[str] = None


class TestToolRequest(BaseModel):
    """Request to test a platform tool."""
    tool_name: str
    params: Optional[Dict[str, Any]] = None


class TestToolResponse(BaseModel):
    """Response from tool test."""
    success: bool
    tool: str
    result: Optional[Any] = None
    error: Optional[str] = None
    execution_time_ms: Optional[int] = None


# Endpoints

@router.get("/types")
async def list_agent_types():
    """
    List available local agent types and their configurations.

    No authentication required - this is informational.
    """
    types = {}
    for agent_type, config in AGENT_TYPE_CONFIGS.items():
        types[agent_type.value] = {
            "display_name": config.display_name,
            "description": config.description,
            "recommended_categories": config.recommended_categories,
            "default_capabilities": config.default_capabilities,
        }

    return {
        "agent_types": types,
        "permission_categories": PERMISSION_CATEGORIES,
    }


@router.post("/bootstrap", response_model=BootstrapResponse)
async def bootstrap_agent(
    request: BootstrapRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Bootstrap a local coding agent registration.

    Creates an external agent in the admin ecosystem with specified permissions.
    The generated access token is stored according to the storage parameter.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    # Validate agent type
    try:
        agent_type = AgentType(request.agent_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid agent type. Valid: {[t.value for t in AgentType]}",
        ) from exc

    # Validate storage
    try:
        storage = CredentialStorage(request.storage)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid storage type. Valid: {[s.value for s in CredentialStorage]}",
        ) from exc

    # Validate categories
    if request.categories:
        invalid = set(request.categories) - set(PERMISSION_CATEGORIES.keys())
        if invalid:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid categories: {invalid}. Valid: {list(PERMISSION_CATEGORIES.keys())}",
            )

    # The legacy Claude Code bootstrap path now provisions the generic
    # Local Coding Agent profile with full platform smoke-test scope.
    if agent_type == AgentType.CLAUDE_CODE:
        result = bootstrap_local_coding_agent(db, force=request.force)
    else:
        result = bootstrap_local_agent(
            db=db,
            agent_type=agent_type,
            categories=request.categories,
            storage=storage,
            force=request.force,
        )

    if result.get("success"):
        return BootstrapResponse(
            success=True,
            action=result.get("action"),
            agent=result.get("agent"),
            access=result.get("access"),
            storage=result.get("storage"),
            admin_access=result.get("admin_access"),
            message=result.get("note") or result.get("security_note"),
        )
    else:
        return BootstrapResponse(
            success=False,
            error=result.get("error"),
        )


@router.get("/status/{agent_type}", response_model=StatusResponse)
async def get_agent_status(
    agent_type: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get registration status for a specific agent type.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    # Validate agent type
    try:
        agent_type_enum = AgentType(agent_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid agent type. Valid: {[t.value for t in AgentType]}",
        ) from exc

    # The legacy Claude Code status path reports on the generic Local Coding Agent.
    if agent_type_enum == AgentType.CLAUDE_CODE:
        status = get_local_coding_agent_status(db)
    else:
        status = get_local_agent_status(db, agent_type=agent_type_enum)

    return StatusResponse(
        registered=status.get("registered", False),
        agent_type=status.get("agent_type", agent_type),
        agent=status.get("agent"),
        access=status.get("access"),
        token=status.get("token"),
        admin_access=status.get("admin_access"),
        message=status.get("message"),
    )


@router.post("/test-tool", response_model=TestToolResponse)
async def test_tool_execution(
    request: TestToolRequest,
    agent_type: str = Query(default="claude-code"),
    current_user: User = Depends(current_active_user),
):
    """
    Test executing a platform tool using the local agent's access token.

    This verifies that the agent's token is valid and can execute tools.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    from modules.providers.external_agents.platform_client import (
        LocalCodingAgentPlatformClient,
    )
    from modules.services.local_agent_registration_service import get_local_agent_token

    # Validate agent type
    try:
        agent_type_enum = AgentType(agent_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid agent type. Valid: {[t.value for t in AgentType]}",
        ) from exc

    # Get token for this agent type
    token = get_local_agent_token(agent_type=agent_type_enum)

    if not token:
        raise HTTPException(
            status_code=400,
            detail=f"No access token found for {agent_type}. Run bootstrap first.",
        )

    # Execute tool
    client = LocalCodingAgentPlatformClient(access_token=token)

    try:
        result = await client.execute_tool(
            tool_name=request.tool_name,
            params=request.params or {},
        )

        return TestToolResponse(
            success=result.success,
            tool=result.tool,
            result=result.result,
            error=result.error,
            execution_time_ms=result.execution_time_ms,
        )
    finally:
        await client.close()


@router.get("/available-tools")
async def list_available_tools(
    agent_type: str = Query(default="claude-code"),
    current_user: User = Depends(current_active_user),
):
    """
    List platform tools available to a local agent.

    Returns tools based on the agent's permission categories.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    from modules.providers.external_agents.platform_client import (
        LocalCodingAgentPlatformClient,
    )
    from modules.services.local_agent_registration_service import get_local_agent_token

    # Validate agent type
    try:
        agent_type_enum = AgentType(agent_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid agent type. Valid: {[t.value for t in AgentType]}",
        ) from exc

    # Get token for this agent type
    token = get_local_agent_token(agent_type=agent_type_enum)

    if not token:
        raise HTTPException(
            status_code=400,
            detail=f"No access token found for {agent_type}. Run bootstrap first.",
        )

    client = LocalCodingAgentPlatformClient(access_token=token)

    try:
        tools = await client.list_available_tools()
        return {
            "agent_type": agent_type,
            "tool_count": len(tools),
            "tools": tools,
        }
    finally:
        await client.close()


@router.get("/health")
async def health_check(
    agent_type: str = Query(default="claude-code"),
):
    """
    Health check for local agent integration.

    Checks:
    1. Token availability
    2. Platform API connectivity
    3. (For Claude Code) Container connectivity

    No authentication required - useful for automated checks.
    """
    from modules.services.local_agent_registration_service import get_local_agent_token

    # Validate agent type
    try:
        agent_type_enum = AgentType(agent_type)
    except ValueError:
        return {
            "status": "error",
            "error": f"Invalid agent type. Valid: {[t.value for t in AgentType]}",
        }

    result = {
        "status": "ok",
        "agent_type": agent_type,
        "token_available": False,
        "platform_api": {"healthy": False},
    }

    # Check token
    token = get_local_agent_token(agent_type=agent_type_enum)
    result["token_available"] = token is not None

    if not token:
        result["status"] = "no_token"
        return result

    # Check platform API
    try:
        from modules.providers.external_agents.platform_client import (
            LocalCodingAgentPlatformClient,
        )

        client = LocalCodingAgentPlatformClient(access_token=token)
        try:
            health = await client.health_check()
            result["platform_api"] = {
                "healthy": health.status in ("ok", "healthy"),
                "status": health.status,
            }
        finally:
            await client.close()
    except Exception as e:
        result["platform_api"]["error"] = str(e)

    # For Claude Code, also check container
    if agent_type_enum == AgentType.CLAUDE_CODE:
        result["claude_code_container"] = {"healthy": False}
        try:
            from modules.providers.external_agents.runtimes.claude_code.client import (
                get_claude_code_client,
            )

            cc_client = get_claude_code_client()
            is_healthy = await cc_client.health_check()
            version = await cc_client.get_version() if is_healthy else None
            result["claude_code_container"] = {
                "healthy": is_healthy,
                "version": version,
            }
        except Exception as e:
            result["claude_code_container"]["error"] = str(e)

    # Overall status
    if result["platform_api"].get("healthy"):
        if agent_type_enum == AgentType.CLAUDE_CODE:
            if result["claude_code_container"].get("healthy"):
                result["status"] = "healthy"
            else:
                result["status"] = "partial"  # API works, container doesn't
        else:
            result["status"] = "healthy"
    else:
        result["status"] = "unhealthy"

    return result


# Legacy endpoint for backward compatibility
@router.get("/claude-code/status", response_model=StatusResponse)
async def get_claude_code_status_legacy(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get Claude Code registration status (legacy endpoint).

    Use /api/local-agents/status/claude-code instead.
    """
    return await get_agent_status("claude-code", db, current_user)


@router.post("/claude-code/bootstrap", response_model=BootstrapResponse)
async def bootstrap_claude_code_legacy(
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Bootstrap Claude Code (legacy endpoint).

    Use /api/local-agents/bootstrap with agent_type=claude-code instead.
    """
    request = BootstrapRequest(agent_type="claude-code", force=force)
    return await bootstrap_agent(request, db, current_user)
