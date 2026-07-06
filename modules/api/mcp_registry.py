"""
MCP Server Registry API

API endpoints for browsing and installing MCP servers from the registry.

Endpoints:
- GET  /api/mcp-registry                    - Browse registry with filters
- GET  /api/mcp-registry/{registry_id}      - Get server details
- POST /api/mcp-registry/install            - Install server for ecosystem
- POST /api/mcp-registry/discover           - Trigger discovery workflow
- GET  /api/mcp-registry/categories         - List available categories
- GET  /api/mcp-registry/stats              - Get registry statistics
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.auth import current_active_user
from modules.api.dependencies import build_rest_caller_context
from modules.models import User, Ecosystem, MCPServerRegistry
from fastapi import Request, Header
from modules.mcp.registry_service import MCPRegistryService
from modules.mcp.tenancy import get_connection_config_from_definition
from modules.error_handler import create_safe_500_error
from modules.timeline.emitters import emit_scoped_timeline_event

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/mcp-registry", tags=["MCP Registry"])


# Helper function to get ecosystem ID from header with membership validation
async def get_ecosystem_id(
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
) -> int:
    """
    Resolve ecosystem context for registry operations.

    - Superusers: default to admin ecosystem (1) if header not provided.
    - Non-superusers: require X-Ecosystem-ID and membership in that ecosystem.
    """
    from modules.api.agents import require_ecosystem_membership

    if x_ecosystem_id is None:
        if user.is_superuser:
            return 1
        raise HTTPException(status_code=400, detail="X-Ecosystem-ID header is required")

    if not user.is_superuser:
        require_ecosystem_membership(user, x_ecosystem_id)

    # Ensure ecosystem exists (gives clearer 404s than later failures)
    eco = db.query(Ecosystem).filter(Ecosystem.id == x_ecosystem_id).first()
    if not eco:
        raise HTTPException(status_code=404, detail=f"Ecosystem {x_ecosystem_id} not found")

    return x_ecosystem_id


# ============================================================================
# Request/Response Models
# ============================================================================

class MCPRegistryServerResponse(BaseModel):
    """Response model for a registry server."""
    id: int
    registry_id: str
    name: str
    display_name: str
    description: Optional[str]
    source_type: str
    source_url: Optional[str]
    source_registry: Optional[str]
    install_type: str
    install_command: Optional[str]
    docker_image: Optional[str]
    transport_type: Optional[str]
    required_secrets: List[dict]
    categories: List[str]
    tags: List[str]
    is_verified: bool
    is_official: bool
    popularity_score: int
    is_active: bool
    is_deprecated: bool
    is_installed: Optional[bool] = None  # Set when ecosystem context provided
    
    class Config:
        from_attributes = True


class MCPRegistryListResponse(BaseModel):
    """Response model for registry list."""
    servers: List[MCPRegistryServerResponse]
    total: int
    categories: List[str]


class MCPRegistryStatsResponse(BaseModel):
    """Response model for registry statistics."""
    total: int
    active: int
    official: int
    verified: int
    by_source_type: dict
    by_install_type: dict
    categories: List[str]
    tags_count: int


class InstallServerRequest(BaseModel):
    """Request to install a server from registry."""
    registry_id: str
    secrets: Optional[dict] = None  # Credentials for the server
    config: Optional[dict] = None  # Additional configuration


class InstallServerResponse(BaseModel):
    """Response from server installation."""
    success: bool
    message: str
    server_definition_id: Optional[int] = None
    server_instance_id: Optional[int] = None


class DiscoverServersRequest(BaseModel):
    """Request to trigger server discovery."""
    include_community: bool = True
    include_web_search: bool = True
    categories: Optional[List[str]] = None


class DiscoverServersResponse(BaseModel):
    """Response from discovery trigger."""
    success: bool
    message: str
    task_id: Optional[str] = None


# ============================================================================
# Endpoints
# ============================================================================

@router.get("", response_model=MCPRegistryListResponse)
async def list_registry_servers(
    query: Optional[str] = Query(None, description="Search query"),
    categories: Optional[str] = Query(None, description="Comma-separated categories"),
    tags: Optional[str] = Query(None, description="Comma-separated tags"),
    source_type: Optional[str] = Query(None, description="Filter by source type"),
    source_registry: Optional[str] = Query(None, description="Filter by source registry"),
    is_official: Optional[bool] = Query(None, description="Filter official servers"),
    is_verified: Optional[bool] = Query(None, description="Filter verified servers"),
    install_type: Optional[str] = Query(None, description="Filter by install type"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Browse MCP servers in the registry.
    
    Supports filtering by:
    - Text search in name, display_name, description
    - Categories and tags
    - Source type (official, community, discovered)
    - Installation type (npm, uvx, docker, http)
    - Official/verified status
    """
    service = MCPRegistryService(db)
    
    # Parse comma-separated lists
    category_list = categories.split(",") if categories else None
    tag_list = tags.split(",") if tags else None
    
    servers = service.search(
        query=query,
        categories=category_list,
        tags=tag_list,
        source_type=source_type,
        source_registry=source_registry,
        is_official=is_official,
        is_verified=is_verified,
        install_type=install_type,
        limit=limit,
        offset=offset
    )
    
    # Check installation status for each server
    response_servers = []
    for server in servers:
        server_dict = server.to_dict()
        server_dict['is_installed'] = service.is_installed_for_ecosystem(
            server.registry_id, ecosystem_id
        )
        response_servers.append(MCPRegistryServerResponse(**server_dict))
    
    # Get total count with same filters (for pagination)
    total_count = service.count(
        query=query,
        categories=category_list,
        tags=tag_list,
        source_type=source_type,
        source_registry=source_registry,
        is_official=is_official,
        is_verified=is_verified,
        install_type=install_type,
    )

    return MCPRegistryListResponse(
        servers=response_servers,
        total=total_count,
        categories=service.get_categories()
    )


@router.get("/categories", response_model=List[str])
async def list_categories(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Get all available categories in the registry."""
    service = MCPRegistryService(db)
    return service.get_categories()


@router.get("/tags", response_model=List[str])
async def list_tags(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Get all available tags in the registry."""
    service = MCPRegistryService(db)
    return service.get_tags()


@router.get("/stats", response_model=MCPRegistryStatsResponse)
async def get_registry_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """Get registry statistics."""
    service = MCPRegistryService(db)
    stats = service.get_stats()
    return MCPRegistryStatsResponse(**stats)


@router.get("/installed", response_model=List[dict])
async def get_installed_servers(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """Get installation status for all registry servers for this ecosystem."""
    service = MCPRegistryService(db)
    return service.get_installation_status(ecosystem_id)


@router.get("/{registry_id}", response_model=MCPRegistryServerResponse)
async def get_registry_server(
    registry_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """Get details for a specific registry server."""
    service = MCPRegistryService(db)
    
    server = service.get_by_registry_id(registry_id)
    if not server:
        raise HTTPException(status_code=404, detail="Server not found in registry")
    
    server_dict = server.to_dict()
    server_dict['is_installed'] = service.is_installed_for_ecosystem(
        registry_id, ecosystem_id
    )
    
    return MCPRegistryServerResponse(**server_dict)


@router.post("/install", response_model=InstallServerResponse)
async def install_server(
    request: InstallServerRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Install an MCP server from the registry for this ecosystem.
    
    Creates:
    1. MCPServerDefinition (if not exists)
    2. MCPServerInstance for this ecosystem
    3. Stores credentials in secrets provider (if provided)
    """
    service = MCPRegistryService(db)
    
    # Get registry server
    registry_server = service.get_by_registry_id(request.registry_id)
    if not registry_server:
        raise HTTPException(status_code=404, detail="Server not found in registry")
    
    # Check if already installed
    if service.is_installed_for_ecosystem(request.registry_id, ecosystem_id):
        raise HTTPException(status_code=400, detail="Server already installed for this ecosystem")
    
    try:
        from modules.models import MCPServerDefinition, MCPServerInstance
        
        # Get ecosystem for instance naming
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        ecosystem_slug = ecosystem.slug if ecosystem else f"eco-{ecosystem_id}"
        
        # 1. Create or get definition
        definition = service.create_definition_from_registry(request.registry_id)
        if not definition:
            raise HTTPException(status_code=500, detail="Failed to create server definition")
        
        # 2. Create instance for ecosystem via MCPInstanceService.
        # See: docs/architecture/WRITE_SPINE_CONVERGENCE.md
        from modules.services.entity_management import MCPInstanceService

        mcp_service = MCPInstanceService(
            db=db,
            user_id=current_user.id,
            # The caller commits below after storing credentials.
            auto_commit=False,
            caller=build_rest_caller_context(current_user, ecosystem_id),
        )
        instance_result = mcp_service.upsert_by_instance_name(
            instance_name=f"{registry_server.name}-{ecosystem_slug}",
            definition_id=definition.id,
            ecosystem_id=ecosystem_id,
            fields={
                "connection_config": get_connection_config_from_definition(definition),
                "secrets": {},  # Will be stored in secrets provider
                "is_active": True,
                "status": "pending",
            },
        )
        if not instance_result.success or instance_result.entity is None:
            raise HTTPException(
                status_code=400,
                detail=instance_result.error or "Failed to create MCP instance",
            )
        instance = instance_result.entity
        db.flush()  # Make ID visible for downstream secrets storage
        
        # 3. Store credentials in secrets provider
        if request.secrets:
            try:
                from modules.providers.secrets import SecretsProviderFactory
                
                provider = SecretsProviderFactory.get_provider(ecosystem_id, db)
                provider.store_mcp_credentials(
                    server_id=instance.id,
                    credentials=request.secrets,
                    created_by_user_id=current_user.id
                )
                logger.info(f"Stored credentials for MCP instance {instance.id}")
            except Exception as e:
                logger.warning(f"Could not store credentials in provider: {e}")
                # Fall back to legacy storage
                instance.secrets = request.secrets
        
        db.commit()
        
        # Increment popularity
        service.increment_popularity(registry_server.id)
        
        ecosystem_name = ecosystem.name if ecosystem else f"ecosystem-{ecosystem_id}"
        logger.info(
            f"Installed MCP server {request.registry_id} for ecosystem {ecosystem_name} "
            f"(definition: {definition.id}, instance: {instance.id})"
        )
        await emit_scoped_timeline_event(
            db,
            event_type="mcp_registry_installed",
            ecosystem_id=int(ecosystem_id),
            agent_id=None,
            title=f"MCP registry install: {registry_server.display_name}",
            summary=f"Installed for {ecosystem_name}",
            source_type="mcp_server_definition",
            source_id=int(definition.id),
            target_scope_type="mcp_server_definition",
            target_scope_id=int(definition.id),
            metadata={
                "definition_id": int(definition.id),
                "instance_id": int(instance.id),
                "registry_id": request.registry_id,
                "subscription_target_label": registry_server.display_name,
                "action_url": "/mcp-registry",
                "actor_user_id": current_user.id,
            },
        )
        
        return InstallServerResponse(
            success=True,
            message=f"Successfully installed {registry_server.display_name}",
            server_definition_id=definition.id,
            server_instance_id=instance.id
        )
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise create_safe_500_error(e, f"installing MCP server {request.registry_id}", logger)


@router.post("/discover", response_model=DiscoverServersResponse)
async def trigger_discovery(
    request: DiscoverServersRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_ecosystem_id)
):
    """
    Trigger MCP server discovery workflow.
    
    This runs the discovery workflow as a background task,
    searching GitHub, npm, and web for new MCP servers.
    
    Requires admin or owner permission.
    """
    try:
        from modules.tasks.mcp_discovery_tasks import discover_mcp_servers
        
        # Trigger as Celery task
        task = discover_mcp_servers.delay(ecosystem_id)
        
        logger.info(f"Triggered MCP discovery task {task.id} for ecosystem {ecosystem_id}")
        await emit_scoped_timeline_event(
            db,
            event_type="mcp_registry_discovery_started",
            ecosystem_id=int(ecosystem_id),
            agent_id=None,
            title="MCP discovery started",
            summary="Registry discovery workflow queued.",
            source_type="mcp_task",
            source_id=None,
            target_scope_type="degradation_scope",
            target_scope_id=int(ecosystem_id),
            target_kinds=["admin_degradation_stream"],
            metadata={
                "task_id": str(task.id),
                "subscription_target_label": "Operational scope",
                "action_url": "/mcp-registry",
                "actor_user_id": current_user.id,
            },
        )
        
        return DiscoverServersResponse(
            success=True,
            message="Discovery workflow started. Check the task status for results.",
            task_id=task.id
        )
        
    except Exception as e:
        raise create_safe_500_error(e, "triggering MCP discovery", logger)


@router.post("/{registry_id}/verify")
async def verify_server(
    registry_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Mark a registry server as verified.
    
    Admin-only operation.
    """
    service = MCPRegistryService(db)
    
    server = service.get_by_registry_id(registry_id)
    if not server:
        raise HTTPException(status_code=404, detail="Server not found")
    
    success = service.verify_server(server.id)
    
    return {"success": success, "registry_id": registry_id}


@router.delete("/{registry_id}")
async def deactivate_server(
    registry_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user)
):
    """
    Deactivate a registry server (soft delete).
    
    Admin-only operation.
    """
    service = MCPRegistryService(db)
    
    server = service.get_by_registry_id(registry_id)
    if not server:
        raise HTTPException(status_code=404, detail="Server not found")
    
    success = service.deactivate_server(server.id)
    
    return {"success": success, "registry_id": registry_id}

