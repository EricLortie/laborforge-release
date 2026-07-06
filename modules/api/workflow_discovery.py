"""
Workflow Discovery API Endpoints

This module provides discovery, search, and fork capabilities for workflows,
enabling agents to find, share, and reuse workflows across the platform.

Endpoints:
- /discover - Search public workflows
- /discover/featured - Curated workflows
- /discover/popular - Most executed workflows
- /discover/by-capability - Filter by required capabilities
- /{id}/fork - Fork a workflow to your ecosystem
"""

import logging
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func, desc, case

from modules.database import get_db
from modules.models import LangGraphWorkflow, WorkflowExecution, User
from modules.api.auth import current_active_user
from modules.api.agents import get_current_ecosystem_id
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.cache_manager import cache_manager

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/workflows", tags=["workflow-discovery"])


def _cache_key(prefix: str, *parts) -> str:
    """Build cache key for discovery endpoints."""
    return cache_manager.build_key("api", "workflow_discovery", prefix, *[str(p) for p in parts])


# ─── Pydantic Models ────────────────────────────────────────────────────


class WorkflowPreview(BaseModel):
    """Lightweight workflow preview for discovery listings."""
    id: int
    ecosystem_id: int
    ecosystem_name: Optional[str] = None
    name: str
    slug: str
    description: Optional[str] = None
    tags: List[str] = []
    preview_image_url: Optional[str] = None
    complexity_rating: Optional[int] = None
    estimated_cost_per_run: Optional[float] = None
    required_capabilities: List[str] = []
    supported_providers: List[str] = []
    can_be_called_as_subworkflow: bool = False
    is_public: bool = False
    execution_count: int = 0
    success_rate: Optional[float] = None
    fork_count: int = 0
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WorkflowDiscoveryResponse(BaseModel):
    """Response for discovery search results."""
    workflows: List[WorkflowPreview]
    total: int
    page: int
    per_page: int
    has_more: bool


class WorkflowForkRequest(BaseModel):
    """Request to fork a workflow."""
    new_name: Optional[str] = Field(None, description="Override name for forked workflow")
    new_slug: Optional[str] = Field(None, description="Override slug for forked workflow")
    modifications: Optional[Dict[str, Any]] = Field(None, description="Initial modifications to apply")


class WorkflowForkResponse(BaseModel):
    """Response after forking a workflow."""
    id: int
    name: str
    slug: str
    forked_from_id: int
    fork_depth: int
    ecosystem_id: int
    created_at: datetime


class CapabilityStats(BaseModel):
    """Statistics for a workflow capability."""
    capability: str
    workflow_count: int
    description: Optional[str] = None


# ─── Helper Functions ────────────────────────────────────────────────────


def _build_workflow_preview(
    workflow: LangGraphWorkflow,
    ecosystem_name: Optional[str] = None,
    success_rate: Optional[float] = None,
    fork_count: int = 0
) -> WorkflowPreview:
    """Convert workflow model to preview response."""
    return WorkflowPreview(
        id=workflow.id,
        ecosystem_id=workflow.ecosystem_id,
        ecosystem_name=ecosystem_name,
        name=workflow.name,
        slug=workflow.slug,
        description=workflow.description,
        tags=workflow.tags or [],
        preview_image_url=workflow.preview_image_url,
        complexity_rating=workflow.complexity_rating,
        estimated_cost_per_run=float(workflow.estimated_cost_per_run) if workflow.estimated_cost_per_run else None,
        required_capabilities=workflow.required_capabilities or [],
        supported_providers=workflow.supported_providers or [],
        can_be_called_as_subworkflow=workflow.can_be_called_as_subworkflow or False,
        is_public=workflow.is_public or False,
        execution_count=workflow.execution_count or 0,
        success_rate=success_rate,
        fork_count=fork_count,
        created_at=workflow.created_at,
    )


def _get_success_rates(db: Session, workflow_ids: List[int]) -> Dict[int, float]:
    """Get success rates for multiple workflows."""
    if not workflow_ids:
        return {}

    thirty_days_ago = datetime.now(timezone.utc) - timedelta(days=30)

    results = db.query(
        WorkflowExecution.workflow_id,
        func.count(WorkflowExecution.id).label('total'),
        func.sum(case((WorkflowExecution.status == 'completed', 1), else_=0)).label('success')
    ).filter(
        WorkflowExecution.workflow_id.in_(workflow_ids),
        WorkflowExecution.started_at >= thirty_days_ago
    ).group_by(WorkflowExecution.workflow_id).all()

    return {
        r.workflow_id: round(r.success / r.total * 100, 1) if r.total > 0 else None
        for r in results
    }


def _get_fork_counts(db: Session, workflow_ids: List[int]) -> Dict[int, int]:
    """Get fork counts for multiple workflows."""
    if not workflow_ids:
        return {}

    results = db.query(
        LangGraphWorkflow.forked_from_id,
        func.count(LangGraphWorkflow.id).label('count')
    ).filter(
        LangGraphWorkflow.forked_from_id.in_(workflow_ids)
    ).group_by(LangGraphWorkflow.forked_from_id).all()

    return {r.forked_from_id: r.count for r in results}


# ─── Discovery Endpoints ────────────────────────────────────────────────────


@router.get("/discover", response_model=WorkflowDiscoveryResponse)
async def discover_workflows(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    query: Optional[str] = Query(None, description="Search query"),
    tags: Optional[str] = Query(None, description="Comma-separated tags to filter"),
    category: Optional[str] = Query(None, description="Workflow category filter"),
    can_subworkflow: Optional[bool] = Query(None, description="Filter to subworkflow-callable"),
    include_system: bool = Query(True, description="Include system workflows"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
):
    """
    Discover workflows available to the current ecosystem.

    Returns workflows that are:
    - Public workflows from any ecosystem
    - Workflows from the current ecosystem
    - System workflows (from admin ecosystem)
    """
    # Build base query
    base_query = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.is_active == True
    )

    # Visibility filter: public OR same ecosystem OR system
    visibility_filter = or_(
        LangGraphWorkflow.is_public == True,
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
    )
    if include_system:
        visibility_filter = or_(
            visibility_filter,
            and_(
                LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                LangGraphWorkflow.is_system == True
            )
        )
    base_query = base_query.filter(visibility_filter)

    # Text search
    if query:
        search_filter = or_(
            LangGraphWorkflow.name.ilike(f"%{query}%"),
            LangGraphWorkflow.description.ilike(f"%{query}%"),
            LangGraphWorkflow.slug.ilike(f"%{query}%"),
        )
        base_query = base_query.filter(search_filter)

    # Tag filter (JSON array contains)
    if tags:
        tag_list = [t.strip().lower() for t in tags.split(",") if t.strip()]
        for tag in tag_list:
            # PostgreSQL JSONB containment
            base_query = base_query.filter(
                LangGraphWorkflow.tags.contains([tag])
            )

    # Category filter
    if category:
        base_query = base_query.filter(LangGraphWorkflow.workflow_category == category)

    # Subworkflow filter
    if can_subworkflow is not None:
        base_query = base_query.filter(
            LangGraphWorkflow.can_be_called_as_subworkflow == can_subworkflow
        )

    # Get total count
    total = base_query.count()

    # Apply pagination and ordering
    workflows = base_query.order_by(
        desc(LangGraphWorkflow.execution_count),
        desc(LangGraphWorkflow.created_at)
    ).offset((page - 1) * per_page).limit(per_page).all()

    # Get additional stats
    workflow_ids = [w.id for w in workflows]
    success_rates = _get_success_rates(db, workflow_ids)
    fork_counts = _get_fork_counts(db, workflow_ids)

    # Build response
    previews = [
        _build_workflow_preview(
            w,
            success_rate=success_rates.get(w.id),
            fork_count=fork_counts.get(w.id, 0)
        )
        for w in workflows
    ]

    return WorkflowDiscoveryResponse(
        workflows=previews,
        total=total,
        page=page,
        per_page=per_page,
        has_more=(page * per_page) < total
    )


@router.get("/discover/featured", response_model=List[WorkflowPreview])
async def get_featured_workflows(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    limit: int = Query(10, ge=1, le=50),
):
    """
    Get curated/featured workflows.

    Featured workflows are system workflows with high quality ratings.
    """
    workflows = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.is_active == True,
        LangGraphWorkflow.is_public == True,
        or_(
            LangGraphWorkflow.is_system == True,
            LangGraphWorkflow.complexity_rating.isnot(None)
        )
    ).order_by(
        desc(LangGraphWorkflow.complexity_rating),
        desc(LangGraphWorkflow.execution_count)
    ).limit(limit).all()

    workflow_ids = [w.id for w in workflows]
    success_rates = _get_success_rates(db, workflow_ids)
    fork_counts = _get_fork_counts(db, workflow_ids)

    return [
        _build_workflow_preview(
            w,
            success_rate=success_rates.get(w.id),
            fork_count=fork_counts.get(w.id, 0)
        )
        for w in workflows
    ]


@router.get("/discover/popular", response_model=List[WorkflowPreview])
async def get_popular_workflows(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    days: int = Query(30, ge=1, le=365, description="Period for popularity calculation"),
    limit: int = Query(10, ge=1, le=50),
):
    """
    Get most popular workflows based on recent execution count.
    """
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)

    # Get workflows with execution counts in period
    popular = db.query(
        LangGraphWorkflow,
        func.count(WorkflowExecution.id).label('recent_executions')
    ).outerjoin(
        WorkflowExecution,
        and_(
            WorkflowExecution.workflow_id == LangGraphWorkflow.id,
            WorkflowExecution.started_at >= cutoff_date
        )
    ).filter(
        LangGraphWorkflow.is_active == True,
        LangGraphWorkflow.is_public == True
    ).group_by(LangGraphWorkflow.id).order_by(
        desc('recent_executions')
    ).limit(limit).all()

    workflows = [p[0] for p in popular]
    workflow_ids = [w.id for w in workflows]
    success_rates = _get_success_rates(db, workflow_ids)
    fork_counts = _get_fork_counts(db, workflow_ids)

    return [
        _build_workflow_preview(
            w,
            success_rate=success_rates.get(w.id),
            fork_count=fork_counts.get(w.id, 0)
        )
        for w in workflows
    ]


@router.get("/discover/by-capability", response_model=WorkflowDiscoveryResponse)
async def get_workflows_by_capability(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    capabilities: str = Query(..., description="Comma-separated required capabilities"),
    match_all: bool = Query(True, description="Require all capabilities (AND) vs any (OR)"),
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
):
    """
    Find workflows by required capabilities.

    Capabilities examples: mcp.search, llm.streaming, execution.parallel
    """
    cap_list = [c.strip() for c in capabilities.split(",") if c.strip()]

    if not cap_list:
        raise HTTPException(status_code=400, detail="At least one capability required")

    base_query = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.is_active == True,
        or_(
            LangGraphWorkflow.is_public == True,
            LangGraphWorkflow.ecosystem_id == ecosystem_id,
            LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID
        )
    )

    # Filter by capabilities (JSONB containment)
    if match_all:
        # All capabilities must be present
        for cap in cap_list:
            base_query = base_query.filter(
                LangGraphWorkflow.required_capabilities.contains([cap])
            )
    else:
        # Any capability must be present
        cap_filters = [
            LangGraphWorkflow.required_capabilities.contains([cap])
            for cap in cap_list
        ]
        base_query = base_query.filter(or_(*cap_filters))

    total = base_query.count()
    workflows = base_query.order_by(
        desc(LangGraphWorkflow.execution_count)
    ).offset((page - 1) * per_page).limit(per_page).all()

    workflow_ids = [w.id for w in workflows]
    success_rates = _get_success_rates(db, workflow_ids)
    fork_counts = _get_fork_counts(db, workflow_ids)

    previews = [
        _build_workflow_preview(
            w,
            success_rate=success_rates.get(w.id),
            fork_count=fork_counts.get(w.id, 0)
        )
        for w in workflows
    ]

    return WorkflowDiscoveryResponse(
        workflows=previews,
        total=total,
        page=page,
        per_page=per_page,
        has_more=(page * per_page) < total
    )


@router.get("/discover/capabilities", response_model=List[CapabilityStats])
async def list_available_capabilities(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    List all capabilities used by workflows with counts.

    Useful for building capability filter UIs.
    """
    # Get all capabilities from active public workflows
    workflows = db.query(LangGraphWorkflow.required_capabilities).filter(
        LangGraphWorkflow.is_active == True,
        or_(
            LangGraphWorkflow.is_public == True,
            LangGraphWorkflow.ecosystem_id == ecosystem_id,
            LangGraphWorkflow.ecosystem_id == ADMIN_ECOSYSTEM_ID
        ),
        LangGraphWorkflow.required_capabilities.isnot(None)
    ).all()

    # Aggregate capabilities
    cap_counts: Dict[str, int] = {}
    for (caps,) in workflows:
        if isinstance(caps, list):
            for cap in caps:
                cap_counts[cap] = cap_counts.get(cap, 0) + 1

    # Sort by count descending
    sorted_caps = sorted(cap_counts.items(), key=lambda x: x[1], reverse=True)

    return [
        CapabilityStats(
            capability=cap,
            workflow_count=count,
            description=_get_capability_description(cap)
        )
        for cap, count in sorted_caps
    ]


def _get_capability_description(capability: str) -> Optional[str]:
    """Get human-readable description for a capability."""
    descriptions = {
        "mcp.search": "Requires MCP search tool",
        "mcp.memory": "Requires MCP memory tools",
        "llm.streaming": "Uses LLM streaming responses",
        "llm.function_calling": "Uses LLM function calling",
        "execution.parallel": "Supports parallel execution",
        "workflow.subworkflow": "Can call subworkflows",
        "memory.recall": "Uses memory recall",
        "memory.save": "Saves to memory",
        "rag.search": "Uses RAG search",
        "agent.call": "Calls other agents",
    }
    return descriptions.get(capability)


# ─── Fork Endpoint ────────────────────────────────────────────────────


@router.post("/{workflow_id}/fork", response_model=WorkflowForkResponse)
async def fork_workflow(
    workflow_id: int,
    request: WorkflowForkRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Fork a workflow to your ecosystem.

    Creates a copy of the source workflow with:
    - New ecosystem ownership
    - Fork lineage tracking (forked_from_id, fork_depth)
    - Optional name/slug overrides
    - Optional initial modifications
    """
    # Get source workflow
    source = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow_id,
        LangGraphWorkflow.is_active == True
    ).first()

    if not source:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # Check if source is forkable (public or same ecosystem or system)
    can_fork = (
        source.is_public or
        source.ecosystem_id == ecosystem_id or
        (source.ecosystem_id == ADMIN_ECOSYSTEM_ID and source.is_system)
    )

    if not can_fork:
        raise HTTPException(
            status_code=403,
            detail="Cannot fork this workflow - it is not public or accessible"
        )

    # Determine new name and slug
    new_name = request.new_name or f"{source.name} (Fork)"
    base_slug = request.new_slug or f"{source.slug}-fork"

    # Ensure unique slug in target ecosystem
    slug = base_slug
    counter = 1
    while db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.slug == slug
    ).first():
        slug = f"{base_slug}-{counter}"
        counter += 1

    # Calculate fork depth
    fork_depth = (source.fork_depth or 0) + 1

    # Create fork
    forked = LangGraphWorkflow(
        ecosystem_id=ecosystem_id,
        name=new_name,
        slug=slug,
        description=source.description,
        reactflow_definition=source.reactflow_definition.copy() if source.reactflow_definition else {},
        langgraph_definition=source.langgraph_definition.copy() if source.langgraph_definition else {},
        input_schema=source.input_schema.copy() if source.input_schema else {},
        output_schema=source.output_schema.copy() if source.output_schema else {},
        workflow_category=source.workflow_category,
        is_active=True,
        is_public=False,  # Forks start as private
        is_system=False,  # Forks are never system workflows
        forked_from_id=source.id,
        fork_depth=fork_depth,
        tags=source.tags.copy() if source.tags else [],
        required_capabilities=source.required_capabilities.copy() if source.required_capabilities else [],
        supported_providers=source.supported_providers.copy() if source.supported_providers else [],
        can_be_called_as_subworkflow=source.can_be_called_as_subworkflow,
        timeout_seconds=source.timeout_seconds,
        max_retries=source.max_retries,
        created_by_user_id=current_user.id,
    )

    # Apply modifications if provided
    if request.modifications:
        if "name" in request.modifications:
            forked.name = request.modifications["name"]
        if "description" in request.modifications:
            forked.description = request.modifications["description"]
        if "tags" in request.modifications:
            forked.tags = request.modifications["tags"]

    db.add(forked)
    db.commit()
    db.refresh(forked)

    logger.info(
        f"Workflow forked: {source.slug} -> {forked.slug} by user {current_user.id}",
        extra={
            "source_workflow_id": source.id,
            "forked_workflow_id": forked.id,
            "fork_depth": fork_depth,
            "ecosystem_id": ecosystem_id,
        }
    )

    return WorkflowForkResponse(
        id=forked.id,
        name=forked.name,
        slug=forked.slug,
        forked_from_id=source.id,
        fork_depth=fork_depth,
        ecosystem_id=forked.ecosystem_id,
        created_at=forked.created_at,
    )


@router.get("/{workflow_id}/forks", response_model=List[WorkflowPreview])
async def get_workflow_forks(
    workflow_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    limit: int = Query(20, ge=1, le=100),
):
    """
    Get all forks of a workflow.
    """
    # Verify source workflow exists and is accessible
    source = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow_id
    ).first()

    if not source:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # Get forks
    forks = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.forked_from_id == workflow_id,
        or_(
            LangGraphWorkflow.is_public == True,
            LangGraphWorkflow.ecosystem_id == ecosystem_id
        )
    ).order_by(desc(LangGraphWorkflow.created_at)).limit(limit).all()

    return [_build_workflow_preview(f) for f in forks]


@router.get("/{workflow_id}/lineage")
async def get_workflow_lineage(
    workflow_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """
    Get the fork lineage of a workflow (ancestors and descendants).
    """
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow_id
    ).first()

    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # Get ancestors (traverse forked_from_id)
    ancestors = []
    current = workflow
    while current.forked_from_id:
        parent = db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == current.forked_from_id
        ).first()
        if parent:
            ancestors.append({
                "id": parent.id,
                "name": parent.name,
                "slug": parent.slug,
                "ecosystem_id": parent.ecosystem_id,
                "fork_depth": parent.fork_depth or 0,
            })
            current = parent
        else:
            break

    # Get direct descendants (forks of this workflow)
    descendants = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.forked_from_id == workflow_id
    ).all()

    return {
        "workflow_id": workflow.id,
        "name": workflow.name,
        "slug": workflow.slug,
        "fork_depth": workflow.fork_depth or 0,
        "forked_from_id": workflow.forked_from_id,
        "ancestors": ancestors,
        "direct_forks": [
            {
                "id": d.id,
                "name": d.name,
                "slug": d.slug,
                "ecosystem_id": d.ecosystem_id,
                "fork_depth": d.fork_depth or 0,
            }
            for d in descendants
        ],
        "total_fork_count": len(descendants),
    }


# ─── Analytics Endpoints ────────────────────────────────────────────────────


class WorkflowStats(BaseModel):
    """Execution statistics for a workflow."""
    workflow_id: int
    workflow_name: str
    workflow_slug: str
    total_executions: int = 0
    successful_executions: int = 0
    failed_executions: int = 0
    success_rate: Optional[float] = None
    total_cost_usd: float = 0.0
    avg_duration_ms: Optional[float] = None
    avg_cost_per_run: Optional[float] = None
    last_execution_at: Optional[datetime] = None


class EcosystemWorkflowAnalytics(BaseModel):
    """Aggregate workflow analytics for an ecosystem."""
    ecosystem_id: int
    period_days: int
    total_workflows: int
    active_workflows: int
    total_executions: int
    successful_executions: int
    failed_executions: int
    total_cost_usd: float
    top_workflows: List[WorkflowStats]


@router.get("/{workflow_id}/stats", response_model=WorkflowStats)
async def get_workflow_stats(
    workflow_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    days: int = Query(30, ge=1, le=365, description="Period for stats"),
):
    """
    Get execution statistics for a specific workflow.
    """
    workflow = db.query(LangGraphWorkflow).filter(
        LangGraphWorkflow.id == workflow_id
    ).first()

    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # Check access
    can_view = (
        workflow.is_public or
        workflow.ecosystem_id == ecosystem_id or
        workflow.ecosystem_id == ADMIN_ECOSYSTEM_ID
    )
    if not can_view:
        raise HTTPException(status_code=403, detail="Not authorized to view this workflow")

    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)

    # Get execution stats
    stats = db.query(
        func.count(WorkflowExecution.id).label('total'),
        func.sum(case((WorkflowExecution.status == 'completed', 1), else_=0)).label('success'),
        func.sum(case((WorkflowExecution.status == 'failed', 1), else_=0)).label('failed'),
        func.coalesce(func.sum(WorkflowExecution.total_cost_usd), 0).label('total_cost'),
        func.avg(WorkflowExecution.duration_ms).label('avg_duration'),
        func.max(WorkflowExecution.started_at).label('last_execution')
    ).filter(
        WorkflowExecution.workflow_id == workflow_id,
        WorkflowExecution.started_at >= cutoff_date
    ).first()

    total = stats.total or 0
    success = stats.success or 0
    total_cost = float(stats.total_cost or 0)

    return WorkflowStats(
        workflow_id=workflow.id,
        workflow_name=workflow.name,
        workflow_slug=workflow.slug,
        total_executions=total,
        successful_executions=success,
        failed_executions=stats.failed or 0,
        success_rate=round(success / total * 100, 1) if total > 0 else None,
        total_cost_usd=round(total_cost, 4),
        avg_duration_ms=round(stats.avg_duration, 2) if stats.avg_duration else None,
        avg_cost_per_run=round(total_cost / total, 4) if total > 0 else None,
        last_execution_at=stats.last_execution,
    )


@router.get("/analytics/ecosystem", response_model=EcosystemWorkflowAnalytics)
async def get_ecosystem_workflow_analytics(
    db: Session = Depends(get_db),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    days: int = Query(30, ge=1, le=365, description="Period for analytics"),
    top_n: int = Query(10, ge=1, le=50, description="Number of top workflows to include"),
):
    """
    Get aggregate workflow analytics for the ecosystem.

    Returns:
    - Total and active workflow counts
    - Execution statistics (total, success, failure)
    - Cost breakdown
    - Top workflows by execution count
    """
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)

    # Get workflow counts
    total_workflows = db.query(func.count(LangGraphWorkflow.id)).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id
    ).scalar() or 0

    active_workflows = db.query(func.count(LangGraphWorkflow.id)).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.is_active == True
    ).scalar() or 0

    # Get aggregate execution stats
    agg_stats = db.query(
        func.count(WorkflowExecution.id).label('total'),
        func.sum(case((WorkflowExecution.status == 'completed', 1), else_=0)).label('success'),
        func.sum(case((WorkflowExecution.status == 'failed', 1), else_=0)).label('failed'),
        func.coalesce(func.sum(WorkflowExecution.total_cost_usd), 0).label('total_cost'),
    ).filter(
        WorkflowExecution.ecosystem_id == ecosystem_id,
        WorkflowExecution.started_at >= cutoff_date
    ).first()

    # Get top workflows by execution count
    top_workflows_query = db.query(
        LangGraphWorkflow,
        func.count(WorkflowExecution.id).label('exec_count'),
        func.sum(case((WorkflowExecution.status == 'completed', 1), else_=0)).label('success_count'),
        func.coalesce(func.sum(WorkflowExecution.total_cost_usd), 0).label('workflow_cost'),
        func.avg(WorkflowExecution.duration_ms).label('avg_duration'),
        func.max(WorkflowExecution.started_at).label('last_exec'),
    ).outerjoin(
        WorkflowExecution,
        and_(
            WorkflowExecution.workflow_id == LangGraphWorkflow.id,
            WorkflowExecution.started_at >= cutoff_date
        )
    ).filter(
        LangGraphWorkflow.ecosystem_id == ecosystem_id,
        LangGraphWorkflow.is_active == True
    ).group_by(LangGraphWorkflow.id).order_by(
        desc('exec_count')
    ).limit(top_n).all()

    top_workflows = []
    for row in top_workflows_query:
        workflow = row[0]
        exec_count = row.exec_count or 0
        success_count = row.success_count or 0
        workflow_cost = float(row.workflow_cost or 0)

        top_workflows.append(WorkflowStats(
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            workflow_slug=workflow.slug,
            total_executions=exec_count,
            successful_executions=success_count,
            failed_executions=exec_count - success_count,
            success_rate=round(success_count / exec_count * 100, 1) if exec_count > 0 else None,
            total_cost_usd=round(workflow_cost, 4),
            avg_duration_ms=round(row.avg_duration, 2) if row.avg_duration else None,
            avg_cost_per_run=round(workflow_cost / exec_count, 4) if exec_count > 0 else None,
            last_execution_at=row.last_exec,
        ))

    return EcosystemWorkflowAnalytics(
        ecosystem_id=ecosystem_id,
        period_days=days,
        total_workflows=total_workflows,
        active_workflows=active_workflows,
        total_executions=agg_stats.total or 0,
        successful_executions=agg_stats.success or 0,
        failed_executions=agg_stats.failed or 0,
        total_cost_usd=round(float(agg_stats.total_cost or 0), 4),
        top_workflows=top_workflows,
    )
