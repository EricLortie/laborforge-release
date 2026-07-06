"""
Tool Capability API Routes

Provides endpoints for managing and querying the capability-based tool resolution system.
Capabilities enable agents to declare what they need (e.g., "content.summarize")
rather than specific tool names, making agent configs portable across tenants.
"""

import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import get_current_user, get_current_superuser
from modules.models import User, MCPDiscoveredTool, MCPServerInstance, ToolProfile
from modules.mcp.capability_inference import (
    CAPABILITY_TAXONOMY,
    INFERENCE_PATTERNS,
    CapabilityInferrer,
    capability_matches,
    infer_tool_capabilities,
)
from modules.mcp.tenancy import select_effective_runtime_instances
from modules.tools.tool_cache import ToolCache

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tool-capabilities", tags=["Tool Capabilities"])


# =============================================================================
# Schemas
# =============================================================================


class CapabilityInfo(BaseModel):
    """Information about a capability."""

    capability: str = Field(..., description="Capability identifier (e.g., 'content.summarize')")
    description: str = Field(..., description="Human-readable description")
    category: str = Field(..., description="Category prefix (e.g., 'content')")


class CapabilityTaxonomyResponse(BaseModel):
    """Response containing the capability taxonomy."""

    capabilities: List[CapabilityInfo]
    categories: List[str] = Field(..., description="Unique category prefixes")
    total_count: int


class ToolWithCapabilities(BaseModel):
    """Tool information including capabilities."""

    tool_name: str
    description: Optional[str]
    server_id: int
    server_name: Optional[str]
    capabilities: List[str]
    ecosystem_id: Optional[int]


class ToolsByCapabilityResponse(BaseModel):
    """Response containing tools that provide a capability."""

    capability: str
    matching_tools: List[ToolWithCapabilities]
    total_count: int


class UpdateToolCapabilitiesRequest(BaseModel):
    """Request to update a tool's capabilities."""

    capabilities: List[str] = Field(..., description="New capability tags for the tool")


class InferCapabilitiesRequest(BaseModel):
    """Request to infer capabilities for a tool."""

    tool_name: str
    description: str = ""


class InferCapabilitiesResponse(BaseModel):
    """Response with inferred capabilities."""

    tool_name: str
    inferred_capabilities: List[str]


# =============================================================================
# Endpoints
# =============================================================================


@router.get("/taxonomy", response_model=CapabilityTaxonomyResponse)
async def get_capability_taxonomy(
    category: Optional[str] = Query(None, description="Filter by category prefix"),
    current_user: User = Depends(get_current_user),
):
    """
    Get the full capability taxonomy.

    Returns all standard capabilities organized by category.
    """
    capabilities = []
    categories = set()

    for cap, desc in CAPABILITY_TAXONOMY.items():
        cat = cap.split(".")[0] if "." in cap else cap

        if category and not cap.startswith(category):
            continue

        capabilities.append(
            CapabilityInfo(
                capability=cap,
                description=desc,
                category=cat,
            )
        )
        categories.add(cat)

    return CapabilityTaxonomyResponse(
        capabilities=sorted(capabilities, key=lambda x: x.capability),
        categories=sorted(categories),
        total_count=len(capabilities),
    )


@router.get("/tools", response_model=ToolsByCapabilityResponse)
async def get_tools_by_capability(
    capability: str = Query(..., description="Capability to search for"),
    ecosystem_id: Optional[int] = Query(None, description="Filter by ecosystem"),
    include_wildcards: bool = Query(True, description="Include wildcard matches"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get all tools that provide a specific capability.

    Supports wildcard matching (e.g., "content.*" matches all content capabilities).
    """
    # Check cache first
    cached = ToolCache.get_tools_by_capability(capability, ecosystem_id)
    if cached is not None:
        return ToolsByCapabilityResponse(
            capability=capability,
            matching_tools=[ToolWithCapabilities(**t) for t in cached],
            total_count=len(cached),
        )

    instance_query = db.query(MCPServerInstance).filter(MCPServerInstance.enabled == True)
    if ecosystem_id is not None:
        instance_query = instance_query.filter(
            (MCPServerInstance.ecosystem_id == ecosystem_id)
            | (MCPServerInstance.ecosystem_id.is_(None))
        )

    instances = select_effective_runtime_instances(
        instance_query.all(),
        ecosystem_id=ecosystem_id,
    )
    instance_ids = [instance.id for instance in instances]
    if not instance_ids:
        return ToolsByCapabilityResponse(
            capability=capability,
            matching_tools=[],
            total_count=0,
        )

    tools = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.server_instance_id.in_(instance_ids)
    ).all()

    matching_tools = []
    for tool in tools:
        tool_caps = tool.capabilities or []

        # Check if any tool capability matches the requested capability
        matches = False
        if include_wildcards:
            for tool_cap in tool_caps:
                if capability_matches(capability, tool_cap):
                    matches = True
                    break
        else:
            matches = capability in tool_caps

        if matches:
            server = tool.server_instance
            matching_tools.append(
                ToolWithCapabilities(
                    tool_name=tool.tool_name,
                    description=tool.description,
                    server_id=tool.server_instance_id,
                    server_name=server.instance_name if server else None,
                    capabilities=tool_caps,
                    ecosystem_id=server.ecosystem_id if server else None,
                )
            )

    # Cache the results
    ToolCache.set_tools_by_capability(
        capability,
        [t.model_dump() for t in matching_tools],
        ecosystem_id,
    )

    return ToolsByCapabilityResponse(
        capability=capability,
        matching_tools=matching_tools,
        total_count=len(matching_tools),
    )


@router.get("/tools/{tool_name}", response_model=ToolWithCapabilities)
async def get_tool_capabilities(
    tool_name: str,
    server_id: Optional[int] = Query(None, description="Specific server instance"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Get capabilities for a specific tool.
    """
    query = db.query(MCPDiscoveredTool).filter(MCPDiscoveredTool.tool_name == tool_name)

    if server_id is not None:
        query = query.filter(MCPDiscoveredTool.server_instance_id == server_id)

    tool = query.first()
    if not tool:
        raise HTTPException(status_code=404, detail=f"Tool '{tool_name}' not found")

    server = tool.server_instance

    return ToolWithCapabilities(
        tool_name=tool.tool_name,
        description=tool.description,
        server_id=tool.server_instance_id,
        server_name=server.instance_name if server else None,
        capabilities=tool.capabilities or [],
        ecosystem_id=server.ecosystem_id if server else None,
    )


@router.put("/tools/{tool_name}")
async def update_tool_capabilities(
    tool_name: str,
    request: UpdateToolCapabilitiesRequest,
    server_id: Optional[int] = Query(None, description="Specific server instance"),
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Update capabilities for a tool (superuser only).

    This updates the MCPDiscoveredTool.capabilities directly.
    For persistent overrides, use ToolProfile.capabilities instead.
    """
    query = db.query(MCPDiscoveredTool).filter(MCPDiscoveredTool.tool_name == tool_name)

    if server_id is not None:
        query = query.filter(MCPDiscoveredTool.server_instance_id == server_id)

    tools = query.all()
    if not tools:
        raise HTTPException(status_code=404, detail=f"Tool '{tool_name}' not found")

    # Validate capabilities against taxonomy (warn but don't reject)
    unknown_caps = [c for c in request.capabilities if c not in CAPABILITY_TAXONOMY]
    if unknown_caps:
        logger.warning(f"Unknown capabilities assigned to {tool_name}: {unknown_caps}")

    updated_count = 0
    for tool in tools:
        tool.capabilities = request.capabilities
        updated_count += 1

    db.commit()

    # Invalidate capability cache
    ToolCache.invalidate_capability_index()

    return {
        "message": f"Updated capabilities for {updated_count} tool instance(s)",
        "tool_name": tool_name,
        "capabilities": request.capabilities,
        "unknown_capabilities": unknown_caps,
    }


@router.post("/infer", response_model=InferCapabilitiesResponse)
async def infer_capabilities(
    request: InferCapabilitiesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Infer capabilities for a tool based on its name and description.

    Useful for previewing what capabilities would be assigned during discovery.
    """
    inferrer = CapabilityInferrer(db=db)
    capabilities = inferrer.infer(
        tool_name=request.tool_name,
        description=request.description,
    )

    return InferCapabilitiesResponse(
        tool_name=request.tool_name,
        inferred_capabilities=capabilities,
    )


@router.get("/patterns")
async def get_inference_patterns(
    capability: Optional[str] = Query(None, description="Filter by capability"),
    current_user: User = Depends(get_current_superuser),
):
    """
    Get the inference patterns used for capability detection (superuser only).

    Returns the keyword patterns that map tool names/descriptions to capabilities.
    """
    if capability:
        if capability not in INFERENCE_PATTERNS:
            raise HTTPException(
                status_code=404, detail=f"No patterns for capability '{capability}'"
            )
        return {
            "capability": capability,
            "patterns": INFERENCE_PATTERNS[capability],
        }

    return {
        "patterns": INFERENCE_PATTERNS,
        "total_capabilities": len(INFERENCE_PATTERNS),
    }


@router.post("/refresh")
async def refresh_tool_capabilities(
    ecosystem_id: Optional[int] = Query(None, description="Limit to ecosystem"),
    current_user: User = Depends(get_current_superuser),
    db: Session = Depends(get_db),
):
    """
    Re-infer capabilities for all discovered tools (superuser only).

    This is useful after updating the inference patterns or adding new tools.
    """
    instance_query = db.query(MCPServerInstance)
    if ecosystem_id is not None:
        instance_query = instance_query.filter(
            (MCPServerInstance.ecosystem_id == ecosystem_id)
            | (MCPServerInstance.ecosystem_id.is_(None))
        )

    instances = select_effective_runtime_instances(
        instance_query.all(),
        ecosystem_id=ecosystem_id,
    )
    instance_ids = [instance.id for instance in instances]
    tools = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.server_instance_id.in_(instance_ids)
    ).all() if instance_ids else []
    inferrer = CapabilityInferrer(db=db)

    updated_count = 0
    for tool in tools:
        server_def = None
        if tool.server_instance and tool.server_instance.definition_id:
            from modules.models import MCPServerDefinition

            server_def = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == tool.server_instance.definition_id)
                .first()
            )

        new_caps = inferrer.infer(
            tool_name=tool.tool_name,
            description=tool.description or "",
            server_definition=server_def,
        )

        if new_caps != (tool.capabilities or []):
            tool.capabilities = new_caps
            updated_count += 1

    db.commit()

    # Invalidate all capability caches
    ToolCache.invalidate_capability_index()
    ToolCache.clear_all()

    return {
        "message": f"Refreshed capabilities for {updated_count} tool(s)",
        "total_tools": len(tools),
        "updated_tools": updated_count,
    }
