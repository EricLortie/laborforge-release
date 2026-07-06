"""
External Workflow Registry API

Provides endpoints for discovering, previewing, importing, and syncing
workflows from external registries like LangGraph Hub.
"""
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from modules.api.dependencies import (
    get_db,
    get_current_ecosystem_id,
    current_active_user,
)
from modules.models import User, WorkflowSource, LangGraphWorkflow
from modules.services.external_workflow_service import ExternalWorkflowService

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/workflows/external",
    tags=["workflow-registries"],
)


# ============================================================================
# Pydantic Schemas
# ============================================================================

class RegistryInfo(BaseModel):
    """Information about a workflow registry."""
    slug: str
    name: str
    description: Optional[str] = None
    adapter_type: str
    is_system: bool = False


class WorkflowMetadata(BaseModel):
    """Lightweight workflow metadata from registry."""
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    author: Optional[str] = None
    version: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    registry_slug: str
    source_url: Optional[str] = None
    required_capabilities: List[str] = Field(default_factory=list)
    complexity_rating: Optional[int] = None


class RegistrySearchResponse(BaseModel):
    """Search results from a registry."""
    workflows: List[WorkflowMetadata]
    total_count: int
    offset: int = 0
    limit: int = 20
    query: str = ""
    category: Optional[str] = None
    registry_slug: str


class WorkflowPreview(BaseModel):
    """Full workflow content for preview."""
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    reactflow_definition: Dict[str, Any]
    langgraph_definition: Dict[str, Any]
    input_schema: Dict[str, Any] = Field(default_factory=dict)
    output_schema: Dict[str, Any] = Field(default_factory=dict)
    required_capabilities: List[str] = Field(default_factory=list)
    required_node_types: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    author: Optional[str] = None
    version: Optional[str] = None
    license: Optional[str] = None
    source_url: Optional[str] = None
    checksum: Optional[str] = None


class ImportWorkflowRequest(BaseModel):
    """Request to import a workflow from a registry."""
    registry_slug: str
    workflow_slug: str
    new_name: Optional[str] = None
    new_slug: Optional[str] = None
    sync_policy: str = Field(default="manual", description="Sync policy: manual, daily, weekly, on_access")


class ImportWorkflowResponse(BaseModel):
    """Result of importing a workflow."""
    success: bool
    workflow_id: Optional[int] = None
    workflow_slug: Optional[str] = None
    error: Optional[str] = None
    registry_slug: str
    source_slug: str
    source_version: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    missing_node_types: List[str] = Field(default_factory=list)


class SyncWorkflowResponse(BaseModel):
    """Result of syncing a workflow with its source."""
    success: bool
    workflow_id: int
    error: Optional[str] = None
    was_updated: bool = False
    previous_version: Optional[str] = None
    new_version: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)


class RegistryHealthResponse(BaseModel):
    """Health status of a registry."""
    registry_slug: str
    status: str
    latency_ms: Optional[float] = None
    error: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)


class ImportedWorkflowInfo(BaseModel):
    """Information about an imported workflow."""
    workflow_id: int
    workflow_slug: str
    workflow_name: str
    registry_slug: str
    source_slug: str
    source_version: Optional[str] = None
    sync_policy: str
    last_synced_at: Optional[str] = None
    last_sync_status: Optional[str] = None


# ============================================================================
# API Endpoints
# ============================================================================

@router.get("/registries", response_model=List[RegistryInfo])
async def list_registries(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    List available workflow registries.

    Returns all configured external workflow registries that can be searched
    and imported from.
    """
    service = ExternalWorkflowService(db, ecosystem_id, user.id)
    registries = service.list_registries()
    return [RegistryInfo(**r) for r in registries]


@router.get("/registries/{registry_slug}/search", response_model=RegistrySearchResponse)
async def search_registry(
    registry_slug: str,
    query: str = Query("", description="Search query"),
    category: Optional[str] = Query(None, description="Category filter"),
    tags: Optional[str] = Query(None, description="Comma-separated tag filters"),
    capabilities: Optional[str] = Query(None, description="Comma-separated capability filters"),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Search for workflows in an external registry.

    Searches the specified registry for workflows matching the query
    and filters. Results include metadata but not full workflow definitions.
    """
    service = ExternalWorkflowService(db, ecosystem_id, user.id)

    # Parse comma-separated filters
    tag_list = [t.strip() for t in tags.split(",")] if tags else None
    cap_list = [c.strip() for c in capabilities.split(",")] if capabilities else None

    try:
        result = await service.search_registry(
            registry_slug=registry_slug,
            query=query,
            category=category,
            tags=tag_list,
            capabilities=cap_list,
            limit=limit,
            offset=offset,
        )

        return RegistrySearchResponse(
            workflows=[
                WorkflowMetadata(
                    slug=w.slug,
                    name=w.name,
                    description=w.description,
                    category=w.category,
                    author=w.author,
                    version=w.version,
                    tags=w.tags,
                    registry_slug=w.registry_slug,
                    source_url=w.source_url,
                    required_capabilities=w.required_capabilities,
                    complexity_rating=w.complexity_rating,
                )
                for w in result.workflows
            ],
            total_count=result.total_count,
            offset=result.offset,
            limit=result.limit,
            query=result.query,
            category=result.category,
            registry_slug=result.registry_slug,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        await service.close()


@router.get("/registries/{registry_slug}/categories", response_model=List[str])
async def list_registry_categories(
    registry_slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    List available categories in a registry.

    Returns the workflow categories supported by the specified registry.
    """
    service = ExternalWorkflowService(db, ecosystem_id, user.id)

    try:
        return await service.list_categories(registry_slug)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        await service.close()


@router.get("/registries/{registry_slug}/health", response_model=RegistryHealthResponse)
async def check_registry_health(
    registry_slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Check the health of a registry connection.

    Tests connectivity to the external registry and returns status information.
    """
    service = ExternalWorkflowService(db, ecosystem_id, user.id)

    try:
        result = await service.check_registry_health(registry_slug)
        return RegistryHealthResponse(
            registry_slug=result.registry_slug,
            status=result.status.value if hasattr(result.status, "value") else str(result.status),
            latency_ms=result.latency_ms,
            error=result.error,
            details=result.details or {},
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        await service.close()


@router.get("/registries/{registry_slug}/workflows/{workflow_slug}", response_model=WorkflowPreview)
async def preview_workflow(
    registry_slug: str,
    workflow_slug: str,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Preview a workflow from a registry before importing.

    Returns the full workflow content including definitions and schemas,
    allowing review before importing.
    """
    service = ExternalWorkflowService(db, ecosystem_id, user.id)

    try:
        content = await service.preview_workflow(registry_slug, workflow_slug)
        if not content:
            raise HTTPException(
                status_code=404,
                detail=f"Workflow '{workflow_slug}' not found in registry '{registry_slug}'"
            )

        return WorkflowPreview(
            slug=content.slug,
            name=content.name,
            description=content.description,
            category=content.category,
            reactflow_definition=content.reactflow_definition,
            langgraph_definition=content.langgraph_definition,
            input_schema=content.input_schema,
            output_schema=content.output_schema,
            required_capabilities=content.required_capabilities,
            required_node_types=content.required_node_types,
            tags=content.tags,
            author=content.author,
            version=content.version,
            license=content.license,
            source_url=content.source_url,
            checksum=content.checksum,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        await service.close()


@router.post("/import", response_model=ImportWorkflowResponse)
async def import_workflow(
    request: ImportWorkflowRequest,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Import a workflow from an external registry.

    Fetches the workflow from the specified registry and creates a local copy.
    The imported workflow can be customized and will track its source for syncing.
    """
    service = ExternalWorkflowService(db, ecosystem_id, user.id)

    try:
        result = await service.import_workflow(
            registry_slug=request.registry_slug,
            workflow_slug=request.workflow_slug,
            new_name=request.new_name,
            new_slug=request.new_slug,
            sync_policy=request.sync_policy,
        )

        return ImportWorkflowResponse(
            success=result.success,
            workflow_id=result.workflow_id,
            workflow_slug=result.workflow_slug,
            error=result.error,
            registry_slug=result.registry_slug,
            source_slug=result.source_slug,
            source_version=result.source_version,
            warnings=result.warnings,
            missing_node_types=result.missing_node_types,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await service.close()


@router.post("/{workflow_id}/sync", response_model=SyncWorkflowResponse)
async def sync_workflow(
    workflow_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    Sync an imported workflow with its source registry.

    Checks if the source workflow has been updated and applies any changes
    to the local copy.
    """
    service = ExternalWorkflowService(db, ecosystem_id, user.id)

    try:
        result = await service.sync_workflow(workflow_id)

        return SyncWorkflowResponse(
            success=result.success,
            workflow_id=result.workflow_id,
            error=result.error,
            was_updated=result.was_updated,
            previous_version=result.previous_version,
            new_version=result.new_version,
            changed_fields=result.changed_fields,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        await service.close()


@router.get("/imported", response_model=List[ImportedWorkflowInfo])
async def list_imported_workflows(
    registry_slug: Optional[str] = Query(None, description="Filter by registry"),
    sync_policy: Optional[str] = Query(None, description="Filter by sync policy"),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """
    List workflows imported from external registries.

    Returns all workflows in the current ecosystem that were imported
    from external registries, with their source and sync information.
    """
    query = (
        db.query(WorkflowSource, LangGraphWorkflow)
        .join(LangGraphWorkflow, WorkflowSource.workflow_id == LangGraphWorkflow.id)
        .filter(LangGraphWorkflow.ecosystem_id == ecosystem_id)
    )

    if registry_slug:
        query = query.filter(WorkflowSource.registry_slug == registry_slug)
    if sync_policy:
        query = query.filter(WorkflowSource.sync_policy == sync_policy)

    results = query.all()

    return [
        ImportedWorkflowInfo(
            workflow_id=source.workflow_id,
            workflow_slug=workflow.slug,
            workflow_name=workflow.name,
            registry_slug=source.registry_slug,
            source_slug=source.source_slug,
            source_version=source.source_version,
            sync_policy=source.sync_policy,
            last_synced_at=source.last_synced_at.isoformat() if source.last_synced_at else None,
            last_sync_status=source.last_sync_status,
        )
        for source, workflow in results
    ]
