"""
Legacy Local Coding Agent API.

These endpoints preserve the historical `/api/claude-code/*` surface, but they
now bootstrap and inspect the generic "Local Coding Agent" profile used by
trusted local coding runtimes.
"""

import logging
from typing import Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api._local_agent_models import (
    BootstrapRequest,
    BootstrapResponse,
    StatusResponse,
    TestToolRequest,
    TestToolResponse,
)
from modules.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/claude-code", tags=["claude-code"])


@router.post("/bootstrap", response_model=BootstrapResponse)
async def bootstrap_claude_code(
    request: BootstrapRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Bootstrap the Local Coding Agent as an external agent.

    Creates the Local Coding Agent in the admin ecosystem and generates
    an access token for platform API access.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    from modules.services.local_coding_agent_registration_service import (
        bootstrap_local_coding_agent as do_bootstrap,
    )

    result = do_bootstrap(db, force=request.force)

    if result.get("success"):
        agent_info = result.get("agent", {})
        access_info = result.get("access", {})
        return BootstrapResponse(
            success=True,
            message=result.get("message", "Local Coding Agent registered successfully"),
            agent_id=agent_info.get("id"),
            agent_slug=agent_info.get("slug"),
            token_created=access_info.get("token_created"),
        )
    else:
        return BootstrapResponse(
            success=False,
            error=result.get("error", "Unknown error"),
        )


@router.get("/status", response_model=StatusResponse)
async def get_claude_code_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Get Local Coding Agent registration status.

    Returns information about the Local Coding Agent, access token,
    and configuration.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    from modules.services.local_coding_agent_registration_service import (
        get_local_coding_agent_status as get_status,
    )

    status = get_status(db)

    return StatusResponse(
        registered=status.get("registered", False),
        agent=status.get("agent"),
        access=status.get("access"),
        token=status.get("token"),
        config_path=status.get("config_path"),
        message=status.get("message"),
    )


@router.post("/regenerate-token", response_model=BootstrapResponse)
async def regenerate_token(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """
    Regenerate Local Coding Agent access token.

    Creates a new access token and updates the config file.
    The old token is immediately invalidated.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    from modules.services.local_coding_agent_registration_service import (
        bootstrap_local_coding_agent as do_bootstrap,
    )

    # Force regenerate
    result = do_bootstrap(db, force=True)

    if result.get("success"):
        agent_info = result.get("agent", {})
        return BootstrapResponse(
            success=True,
            message="Access token regenerated successfully",
            agent_id=agent_info.get("id"),
            agent_slug=agent_info.get("slug"),
            token_created=True,
        )
    else:
        return BootstrapResponse(
            success=False,
            error=result.get("error", "Unknown error"),
        )


@router.post("/test-tool", response_model=TestToolResponse)
async def test_platform_tool(
    request: TestToolRequest,
    current_user: User = Depends(current_active_user),
):
    """
    Test executing a platform tool using the Local Coding Agent access token.

    This verifies that the access token is valid and can execute tools.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    from modules.providers.external_agents.runtimes.claude_code.platform_client import (
        get_platform_client,
    )

    client = get_platform_client()

    if not client.access_token:
        raise HTTPException(
            status_code=400,
            detail="No access token available. Run bootstrap first.",
        )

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


@router.get("/available-tools")
async def list_available_tools(
    current_user: User = Depends(current_active_user),
):
    """
    List platform tools available to the Local Coding Agent.

    Returns the tools that the Local Coding Agent can execute using its access token.

    Requires superuser permissions.
    """
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail="Superuser permissions required",
        )

    from modules.providers.external_agents.runtimes.claude_code.platform_client import (
        get_platform_client,
    )

    client = get_platform_client()

    if not client.access_token:
        raise HTTPException(
            status_code=400,
            detail="No access token available. Run bootstrap first.",
        )

    tools = await client.list_available_tools()

    return {
        "tool_count": len(tools),
        "tools": tools,
    }


@router.get("/health")
async def health_check():
    """
    Health check for the Local Coding Agent integration.

    Returns the health status of the Claude Code container and
    platform API access.
    """
    from modules.providers.external_agents.runtimes.claude_code.client import (
        get_claude_code_client,
    )
    from modules.providers.external_agents.runtimes.claude_code.platform_client import (
        get_platform_client,
    )

    result = {
        "status": "ok",
        "claude_code_container": {"healthy": False},
        "platform_api": {"healthy": False},
    }

    # Check Claude Code container
    try:
        cc_client = get_claude_code_client()
        is_healthy = await cc_client.health_check()
        version = await cc_client.get_version() if is_healthy else None
        result["claude_code_container"] = {
            "healthy": is_healthy,
            "version": version,
        }
    except Exception as e:  # pylint: disable=broad-exception-caught
        result["claude_code_container"]["error"] = str(e)

    # Check platform API access
    try:
        platform_client = get_platform_client()
        if platform_client.access_token:
            health = await platform_client.health_check()
            result["platform_api"] = {
                "healthy": health.status in ("ok", "healthy"),
                "status": health.status,
                "token_available": True,
            }
        else:
            result["platform_api"]["token_available"] = False
    except Exception as e:  # pylint: disable=broad-exception-caught
        result["platform_api"]["error"] = str(e)

    # Overall status
    if (
        result["claude_code_container"].get("healthy")
        and result["platform_api"].get("healthy")
    ):
        result["status"] = "healthy"
    elif (
        result["claude_code_container"].get("healthy")
        or result["platform_api"].get("healthy")
    ):
        result["status"] = "partial"
    else:
        result["status"] = "unhealthy"

    return result
