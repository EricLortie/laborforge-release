"""
MCP Tools API endpoints for LaborForge
Handles MCP tool discovery and management.
"""

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Dict, Any, Optional
from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.dependencies import get_db
from modules.api.models import (
    ToolConfigRequest, AgentToolConfigRequest, ToolResponse, 
    EcosystemToolResponse, AgentToolResponse, ToolAnalyticsResponse, 
    ToolsSummaryResponse
)
from modules.api.auth import current_active_user
from modules.models import User

router = APIRouter(prefix="/tools", tags=["tools"])


# MCP Tool Endpoints
@router.get("/registry", response_model=List[ToolResponse])
async def get_mcp_tool_registry(
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem ID"),
    server_id: Optional[int] = Query(None, description="Filter by MCP server ID"),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
):
    """Get all MCP tools with optional filtering."""
    try:
        from modules.mcp.tool_discovery import get_tool_discovery_service

        discovery_service = get_tool_discovery_service()

        resolved_ecosystem_id = ecosystem_id
        if not current_user.is_superuser:
            if x_ecosystem_id is None:
                raise HTTPException(status_code=400, detail="X-Ecosystem-ID header is required")
            if resolved_ecosystem_id is None:
                resolved_ecosystem_id = x_ecosystem_id
            elif resolved_ecosystem_id != x_ecosystem_id:
                raise HTTPException(status_code=403, detail="Not authorized to query tool registry for another ecosystem")

        if resolved_ecosystem_id is not None:
            require_ecosystem_membership_or_superuser(db, current_user, resolved_ecosystem_id)

        if server_id:
            # Get tools for specific MCP server
            tools = discovery_service.get_tools_for_server(server_id)
        else:
            # Get all MCP tools, optionally filtered by ecosystem
            tools = discovery_service.get_all_mcp_tools(ecosystem_id=resolved_ecosystem_id)

        # Normalize fields for API response
        norm: List[Dict[str, Any]] = []
        for t in tools:
            item = {
                "tool_id": t.get("name"),
                "name": t.get("name"),
                "description": t.get("description"),
                "category": "mcp",  # All MCP tools
                "provider": f"mcp_server_{t.get('server_id', 'unknown')}",
                "implemented": True,  # MCP tools are discovered and available
                "system_level_enabled": True,
                "ecosystem_level_enabled": True,
                "agent_level_enabled": True,
                "async_support": True,  # MCP supports async
                "streaming_support": False,  # Not specified in discovery
                "capabilities": [],  # Could be extended later
                "config_schema": None,
                "prompt_template": None,
                "rate_limits": None,
                "validation_schema": None,
            }
            norm.append(item)

        return [ToolResponse(**x) for x in norm]

    except HTTPException:
        raise
    except Exception:
        # Return empty list instead of 500 during early or empty states
        return []


@router.get("/registry/{tool_id}", response_model=ToolResponse)
async def get_mcp_tool_by_id(tool_id: str):
    """Get a specific MCP tool by ID."""
    try:
        from modules.mcp.tool_discovery import get_tool_discovery_service

        discovery_service = get_tool_discovery_service()
        all_tools = discovery_service.get_all_mcp_tools()

        for tool in all_tools:
            if tool['name'] == tool_id:
                mapped = {
                    "tool_id": tool['name'],
                    "name": tool['name'],
                    "description": tool['description'],
                    "category": "mcp",
                    "provider": f"mcp_server_{tool.get('server_id', 'unknown')}",
                    "implemented": True,
                    "system_level_enabled": True,
                    "ecosystem_level_enabled": True,
                    "agent_level_enabled": True,
                    "async_support": True,
                    "streaming_support": False,
                    "capabilities": [],
                    "config_schema": None,
                    "prompt_template": None,
                    "rate_limits": None,
                    "validation_schema": None,
                }
                return ToolResponse(**mapped)

        raise HTTPException(status_code=404, detail=f"MCP tool {tool_id} not found")

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail="Error retrieving MCP tool")


@router.get("/summary", response_model=ToolsSummaryResponse)
async def get_mcp_tools_summary():
    """Get a summary of all MCP tools."""
    try:
        from modules.mcp.tool_discovery import get_tool_discovery_service

        discovery_service = get_tool_discovery_service()
        tools = discovery_service.get_all_mcp_tools()

        total = len(tools)
        categories = ["mcp"]  # All MCP tools
        providers = sorted({f"mcp_server_{t.get('server_id', 'unknown')}" for t in tools})
        capabilities = []  # Could be extended later

        return ToolsSummaryResponse(
            total_tools=total,
            implemented_tools=total,  # All discovered MCP tools are implemented
            system_enabled_tools=total,
            ecosystem_enabled_tools=total,
            agent_enabled_tools=total,
            categories=categories,
            providers=providers,
            capabilities=capabilities,
            tools_by_category={"mcp": total},
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail="Error retrieving MCP tools summary")


# MCP-only system - no additional endpoints needed
