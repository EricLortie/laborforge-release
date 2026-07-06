"""
Local Coding Agent API.

API endpoints for managing the generic Local Coding Agent external integration.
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

router = APIRouter(prefix="/api/local-coding-agent", tags=["local-coding-agent"])


@router.post("/bootstrap", response_model=BootstrapResponse)
async def bootstrap_local_coding_agent(
    request: BootstrapRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Bootstrap the Local Coding Agent as an external agent."""
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser permissions required")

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
    return BootstrapResponse(success=False, error=result.get("error", "Unknown error"))


@router.get("/status", response_model=StatusResponse)
async def get_local_coding_agent_status_api(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Get Local Coding Agent registration status."""
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser permissions required")

    from modules.services.local_coding_agent_registration_service import (
        get_local_coding_agent_status,
    )

    status = get_local_coding_agent_status(db)
    return StatusResponse(
        registered=status.get("registered", False),
        agent=status.get("agent"),
        access=status.get("access"),
        token=status.get("token"),
        config_path=status.get("config_path"),
        message=status.get("message"),
    )


@router.post("/regenerate-token", response_model=BootstrapResponse)
async def regenerate_local_coding_agent_token(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Regenerate the Local Coding Agent access token."""
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser permissions required")

    from modules.services.local_coding_agent_registration_service import (
        bootstrap_local_coding_agent as do_bootstrap,
    )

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
    return BootstrapResponse(success=False, error=result.get("error", "Unknown error"))


@router.post("/test-tool", response_model=TestToolResponse)
async def test_platform_tool(
    request: TestToolRequest,
    current_user: User = Depends(current_active_user),
):
    """Test executing a platform tool using the Local Coding Agent access token."""
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser permissions required")

    from modules.providers.external_agents.platform_client import (
        get_platform_client,
    )

    client = get_platform_client()
    if not client.access_token:
        raise HTTPException(status_code=400, detail="No access token available. Run bootstrap first.")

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
async def list_available_tools(current_user: User = Depends(current_active_user)):
    """List platform tools available to the Local Coding Agent."""
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Superuser permissions required")

    from modules.providers.external_agents.platform_client import (
        get_platform_client,
    )

    client = get_platform_client()
    if not client.access_token:
        raise HTTPException(status_code=400, detail="No access token available. Run bootstrap first.")

    tools = await client.list_available_tools()
    return {"tool_count": len(tools), "tools": tools}


@router.get("/health")
async def health_check():
    """Health check for the Local Coding Agent integration."""
    from modules.providers.external_agents.runtimes.claude_code.client import (
        get_claude_code_client,
    )
    from modules.providers.external_agents.platform_client import (
        get_platform_client,
    )

    result = {
        "status": "ok",
        "claude_code_container": {"healthy": False},
        "platform_api": {"healthy": False},
    }

    try:
        cc_client = get_claude_code_client()
        is_healthy = await cc_client.health_check()
        version = await cc_client.get_version() if is_healthy else None
        result["claude_code_container"] = {"healthy": is_healthy, "version": version}
    except Exception as e:  # pylint: disable=broad-exception-caught
        result["claude_code_container"]["error"] = str(e)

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

    if result["claude_code_container"].get("healthy") and result["platform_api"].get("healthy"):
        result["status"] = "healthy"
    elif result["claude_code_container"].get("healthy") or result["platform_api"].get("healthy"):
        result["status"] = "partial"
    else:
        result["status"] = "unhealthy"

    return result
