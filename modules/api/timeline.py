"""
Timeline API Endpoints

Provides REST API for accessing agent timeline data and
WebSocket endpoint for real-time streaming.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Set

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import desc, func

from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user
from modules.api.websocket_auth import authenticate_websocket_user
from modules.database import get_db
from modules.models import AgentEvent, Agent, Ecosystem
from modules.timeline.event_aggregator import EventAggregator, EVENT_CATEGORIES
from modules.timeline.broadcaster import websocket_manager
from modules.utils.resource_reference import (
    enrich_event_with_resource_refs,
    get_event_display_name
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/timeline", tags=["timeline"])


# ============================================================================
# Pydantic Models
# ============================================================================

class TimelineEventResponse(BaseModel):
    """Response model for timeline events."""
    event_id: str
    ecosystem_id: int
    agent_id: Optional[int] = None
    conversation_id: Optional[int] = None  # For connecting events in same conversation
    category: str
    event_type: str
    parent_event_id: Optional[str] = None
    root_event_id: Optional[str] = None
    depth: int = 0
    source_type: Optional[str] = None
    source_id: Optional[int] = None
    title: str
    display_name: str  # Always present (aliased from title/name/description)
    summary: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)
    resource_refs: Optional[Dict[str, Any]] = Field(default_factory=dict)  # Standardized resource references
    url: Optional[str] = None  # Direct URL to this event's primary resource
    agent_snapshot: Optional[Dict[str, Any]] = None
    timestamp: str
    duration_ms: Optional[int] = None
    status: str
    trace_id: Optional[str] = None
    span_id: Optional[str] = None
    created_at: str
    
    class Config:
        from_attributes = True


class TimelineResponse(BaseModel):
    """Response model for timeline queries."""
    events: List[TimelineEventResponse]
    total_count: int
    has_more: bool
    filters_applied: Dict[str, Any]


class EventTypeInfo(BaseModel):
    """Information about an event type."""
    event_type: str
    category: str
    description: str


class EventTypesResponse(BaseModel):
    """Response model for event types listing."""
    categories: Dict[str, List[str]]
    total_types: int


class TimelineNode(BaseModel):
    """ReactFlow node representation of a timeline event."""
    id: str
    type: str = "timelineEvent"
    position: Dict[str, float] = Field(default_factory=lambda: {"x": 0, "y": 0})
    data: Dict[str, Any]


class TimelineEdge(BaseModel):
    """ReactFlow edge representation for event relationships."""
    id: str
    source: str
    target: str
    type: str = "smoothstep"
    animated: bool = False


class TimelineGraphResponse(BaseModel):
    """Response model for ReactFlow graph data."""
    nodes: List[TimelineNode]
    edges: List[TimelineEdge]
    

class AggregateRequest(BaseModel):
    """Request model for manual event aggregation."""
    ecosystem_id: Optional[int] = None
    agent_id: Optional[int] = None
    since_hours: int = 24


class AggregateResponse(BaseModel):
    """Response model for aggregation results."""
    messages: int
    tasks: int
    tool_calls: int
    documents: int = 0
    content: int = 0
    summaries: int = 0
    memories: int = 0
    notifications: int = 0
    avatars: int = 0
    total: int


# ============================================================================
# Cursor-based window models (for incremental "chunk" loading)
# ============================================================================

class TimelineWindowResponse(BaseModel):
    """
    Response model for cursor-based window fetches.

    Designed for incremental loading in the UI (Minecraft-style "chunks"):
    - Load newest chunk initially
    - Load older using before=<oldest_timestamp>
    - Load newer using after=<newest_timestamp>
    """
    events: List[TimelineEventResponse]
    has_older: bool
    has_newer: bool
    oldest_timestamp: Optional[str] = None
    newest_timestamp: Optional[str] = None
    filters_applied: Dict[str, Any]


# ============================================================================
# Helper Functions
# ============================================================================

def event_to_response(event: AgentEvent, db: Session, ecosystem_slug: Optional[str] = None) -> TimelineEventResponse:
    """
    Convert AgentEvent model to response model with resource reference enrichment.
    
    Args:
        event: AgentEvent model instance
        db: Database session for enrichment
        ecosystem_slug: Ecosystem slug (will be fetched if not provided)
    """
    # Get ecosystem slug if not provided
    if not ecosystem_slug and event.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == event.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Get display name (always present, aliased if needed)
    display_name = get_event_display_name(event)
    
    # Enrich with resource references
    resource_refs = enrich_event_with_resource_refs(event, db, ecosystem_slug)
    
    # Build primary resource URL
    primary_url = None
    if resource_refs.get("agent") and ecosystem_slug:
        primary_url = f"/ecosystem/{ecosystem_slug}/{resource_refs['agent']['urlPath']}"
    elif resource_refs.get("conversation") and ecosystem_slug:
        primary_url = f"/ecosystem/{ecosystem_slug}/{resource_refs['conversation']['urlPath']}"
    elif resource_refs.get("task") and ecosystem_slug:
        primary_url = f"/ecosystem/{ecosystem_slug}/{resource_refs['task']['urlPath']}"
    
    # Extract conversation_id from metadata if present
    conversation_id = None
    if event.event_metadata:
        conversation_id = event.event_metadata.get('conversation_id')
    
    return TimelineEventResponse(
        event_id=event.event_id,
        ecosystem_id=event.ecosystem_id,
        agent_id=event.agent_id,
        conversation_id=conversation_id,
        category=event.category,
        event_type=event.event_type,
        parent_event_id=event.parent_event_id,
        root_event_id=event.root_event_id,
        depth=event.depth,
        source_type=event.source_type,
        source_id=event.source_id,
        title=event.title,
        display_name=display_name,
        summary=event.summary,
        metadata=event.event_metadata or {},
        resource_refs=resource_refs,
        url=primary_url,
        agent_snapshot=event.agent_snapshot,
        timestamp=event.timestamp.isoformat() if event.timestamp else "",
        duration_ms=event.duration_ms,
        status=event.status,
        trace_id=event.trace_id,
        span_id=event.span_id,
        created_at=event.created_at.isoformat() if event.created_at else "",
    )


def calculate_node_positions(events: List[AgentEvent]) -> Dict[str, Dict[str, float]]:
    """
    Calculate ReactFlow node positions for timeline visualization.
    
    Uses a vertical timeline layout with branches offset horizontally.
    """
    positions = {}
    y_spacing = 120  # Vertical spacing between nodes
    x_offset = 250   # Horizontal offset for branches
    
    # Group events by depth and timestamp
    events_sorted = sorted(events, key=lambda e: (e.timestamp, e.depth))
    
    y_position = 0
    depth_x_offset = {}  # Track x offset per depth level
    
    for event in events_sorted:
        depth = event.depth
        
        # Initialize depth offset if needed
        if depth not in depth_x_offset:
            depth_x_offset[depth] = depth * x_offset
        
        # Calculate position
        positions[event.event_id] = {
            "x": depth_x_offset[depth],
            "y": y_position
        }
        
        y_position += y_spacing
    
    return positions


def events_to_graph(events: List[AgentEvent], db: Session, ecosystem_slug: Optional[str] = None) -> TimelineGraphResponse:
    """Convert list of events to ReactFlow graph format."""
    positions = calculate_node_positions(events)
    
    nodes = []
    edges = []
    edge_ids = set()
    
    # Get ecosystem slug if not provided
    if not ecosystem_slug and events:
        first_event = events[0]
        if first_event.ecosystem_id:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == first_event.ecosystem_id).first()
            if ecosystem:
                ecosystem_slug = ecosystem.slug
    
    for event in events:
        # Convert to response format to get standardized fields
        event_response = event_to_response(event, db, ecosystem_slug)
        
        # Create node with standardized data
        node = TimelineNode(
            id=event.event_id,
            type="timelineEvent",
            position=positions.get(event.event_id, {"x": 0, "y": 0}),
            data={
                "event_id": event.event_id,
                "category": event.category,
                "event_type": event.event_type,
                "title": event.title,
                "displayName": event_response.display_name,
                "summary": event.summary,
                "timestamp": event.timestamp.isoformat() if event.timestamp else None,
                "duration_ms": event.duration_ms,
                "status": event.status,
                "agent_id": event.agent_id,
                "depth": event.depth,
                "metadata": event.event_metadata,
                "resource_refs": event_response.resource_refs,
                "urls": {
                    "agent": f"/ecosystem/{ecosystem_slug}/{event_response.resource_refs.get('agent', {}).get('urlPath', '')}" if ecosystem_slug and event_response.resource_refs.get('agent') else None,
                    "conversation": f"/ecosystem/{ecosystem_slug}/{event_response.resource_refs.get('conversation', {}).get('urlPath', '')}" if ecosystem_slug and event_response.resource_refs.get('conversation') else None,
                    "task": f"/ecosystem/{ecosystem_slug}/{event_response.resource_refs.get('task', {}).get('urlPath', '')}" if ecosystem_slug and event_response.resource_refs.get('task') else None,
                    "memory": f"/ecosystem/{ecosystem_slug}/{event_response.resource_refs.get('memory', {}).get('urlPath', '')}" if ecosystem_slug and event_response.resource_refs.get('memory') else None,
                    "content": f"/ecosystem/{ecosystem_slug}/{event_response.resource_refs.get('content', {}).get('urlPath', '')}" if ecosystem_slug and event_response.resource_refs.get('content') else None,
                    "event": f"/ecosystem/{ecosystem_slug}/timeline?event={event.event_id}" if ecosystem_slug else None,
                },
                "agent_snapshot": event.agent_snapshot,
            }
        )
        nodes.append(node)
        
        # Create edge to parent
        if event.parent_event_id:
            edge_id = f"{event.parent_event_id}->{event.event_id}"
            if edge_id not in edge_ids:
                edge = TimelineEdge(
                    id=edge_id,
                    source=event.parent_event_id,
                    target=event.event_id,
                    type="smoothstep",
                    animated=event.status == "running"
                )
                edges.append(edge)
                edge_ids.add(edge_id)
    
    return TimelineGraphResponse(nodes=nodes, edges=edges)


# ============================================================================
# REST API Endpoints
# ============================================================================

@router.get("/event-types", response_model=EventTypesResponse)
async def get_event_types():
    """
    Get available event categories and types.
    
    Returns mapping of categories to their event types.
    """
    total = sum(len(types) for types in EVENT_CATEGORIES.values())
    return EventTypesResponse(categories=EVENT_CATEGORIES, total_types=total)


@router.get("/agent/{agent_id}", response_model=TimelineResponse)
async def get_agent_timeline(
    agent_id: int,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    categories: Optional[str] = Query(None, description="Comma-separated list of categories"),
    include_children: bool = True,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Get timeline events for a specific agent.
    
    Args:
        agent_id: Agent ID
        start_time: Start of time range (ISO format)
        end_time: End of time range (ISO format)
        categories: Filter by categories (comma-separated)
        include_children: Include child events (branches)
        limit: Maximum events to return
        
    Returns:
        Timeline events with pagination info
    """
    # Get agent to verify existence and get ecosystem_id
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")
    # Enforce tenant isolation: caller must be a member of the agent's ecosystem
    # (or a superuser). The 404 above already hides non-existent agents.
    require_ecosystem_membership_or_superuser(db, current_user, agent.ecosystem_id)
    
    aggregator = EventAggregator(db)
    
    # Parse categories
    category_list = None
    if categories:
        category_list = [c.strip() for c in categories.split(",")]
    
    events = aggregator.get_timeline(
        ecosystem_id=agent.ecosystem_id,
        agent_id=agent_id,
        start_time=start_time,
        end_time=end_time,
        categories=category_list,
        limit=limit + 1,  # Get one extra to check if there's more
        offset=offset,
        include_children=include_children
    )
    
    has_more = len(events) > limit
    if has_more:
        events = events[:limit]
    
    # Get total count
    total_count_query = db.query(func.count(AgentEvent.id)).filter(
        AgentEvent.agent_id == agent_id
    )
    if start_time:
        total_count_query = total_count_query.filter(AgentEvent.timestamp >= start_time)
    if end_time:
        total_count_query = total_count_query.filter(AgentEvent.timestamp <= end_time)
    if category_list:
        total_count_query = total_count_query.filter(AgentEvent.category.in_(category_list))
    
    total_count = total_count_query.scalar()
    
    # Get ecosystem slug for URL building
    ecosystem_slug = None
    if agent.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    return TimelineResponse(
        events=[event_to_response(e, db, ecosystem_slug) for e in events],
        total_count=total_count,
        has_more=has_more,
        filters_applied={
            "agent_id": agent_id,
            "start_time": start_time.isoformat() if start_time else None,
            "end_time": end_time.isoformat() if end_time else None,
            "categories": category_list,
            "include_children": include_children,
        }
    )


@router.get("/agent/{agent_id}/graph", response_model=TimelineGraphResponse)
async def get_agent_timeline_graph(
    agent_id: int,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    categories: Optional[str] = None,
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Get timeline as ReactFlow graph format for visualization.

    Returns nodes and edges ready for ReactFlow rendering.
    """
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} not found")
    # Enforce tenant isolation: caller must be a member of the agent's ecosystem.
    require_ecosystem_membership_or_superuser(db, current_user, agent.ecosystem_id)
    
    aggregator = EventAggregator(db)
    
    category_list = None
    if categories:
        category_list = [c.strip() for c in categories.split(",")]
    
    events = aggregator.get_timeline(
        ecosystem_id=agent.ecosystem_id,
        agent_id=agent_id,
        start_time=start_time,
        end_time=end_time,
        categories=category_list,
        limit=limit,
        include_children=True
    )
    
    # Get ecosystem slug for URL building
    ecosystem_slug = None
    if agent.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    return events_to_graph(events, db, ecosystem_slug)


@router.get("/ecosystem/{ecosystem_id}", response_model=TimelineResponse)
async def get_ecosystem_timeline(
    ecosystem_id: int,
    agent_ids: Optional[str] = Query(None, description="Comma-separated list of agent IDs"),
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    categories: Optional[str] = None,
    include_children: bool = True,
    limit: int = Query(500, ge=1, le=1000),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Get timeline events for an ecosystem (all agents).
    
    Args:
        ecosystem_id: Ecosystem ID
        agent_ids: Filter to specific agents (comma-separated)
        start_time: Start of time range
        end_time: End of time range
        categories: Filter by categories (comma-separated)
        include_children: Include child events
        limit: Maximum events to return
        
    Returns:
        Timeline events from all agents in ecosystem
    """
    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail=f"Ecosystem {ecosystem_id} not found")
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    
    # Build query
    query = db.query(AgentEvent).filter(AgentEvent.ecosystem_id == ecosystem_id)
    
    # Filter by agents
    if agent_ids:
        agent_id_list = [int(a.strip()) for a in agent_ids.split(",")]
        query = query.filter(AgentEvent.agent_id.in_(agent_id_list))
    
    # Filter by time
    if start_time:
        query = query.filter(AgentEvent.timestamp >= start_time)
    if end_time:
        query = query.filter(AgentEvent.timestamp <= end_time)
    
    # Filter by category
    category_list = None
    if categories:
        category_list = [c.strip() for c in categories.split(",")]
        query = query.filter(AgentEvent.category.in_(category_list))
    
    # Filter by depth
    if not include_children:
        query = query.filter(AgentEvent.depth == 0)
    
    # Get events with pagination
    events = query.order_by(desc(AgentEvent.timestamp)).offset(offset).limit(limit + 1).all()
    
    has_more = len(events) > limit
    if has_more:
        events = events[:limit]
    
    # Get total count
    total_query = db.query(func.count(AgentEvent.id)).filter(
        AgentEvent.ecosystem_id == ecosystem_id
    )
    if start_time:
        total_query = total_query.filter(AgentEvent.timestamp >= start_time)
    if end_time:
        total_query = total_query.filter(AgentEvent.timestamp <= end_time)
    if category_list:
        total_query = total_query.filter(AgentEvent.category.in_(category_list))
    
    total_count = total_query.scalar()
    
    # Get ecosystem slug for URL building
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    return TimelineResponse(
        events=[event_to_response(e, db, ecosystem_slug) for e in events],
        total_count=total_count,
        has_more=has_more,
        filters_applied={
            "ecosystem_id": ecosystem_id,
            "agent_ids": agent_ids,
            "start_time": start_time.isoformat() if start_time else None,
            "end_time": end_time.isoformat() if end_time else None,
            "categories": category_list,
            "include_children": include_children,
        }
    )


@router.get("/ecosystem/{ecosystem_id}/window", response_model=TimelineWindowResponse)
async def get_ecosystem_timeline_window(
    ecosystem_id: int,
    agent_ids: Optional[str] = Query(None, description="Comma-separated list of agent IDs"),
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    categories: Optional[str] = None,
    include_children: bool = True,
    limit: int = Query(200, ge=1, le=500),
    before: Optional[datetime] = Query(None, description="Fetch events strictly older than this timestamp (UTC)"),
    after: Optional[datetime] = Query(None, description="Fetch events strictly newer than this timestamp (UTC)"),
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Cursor-based window fetch for timeline events.

    This endpoint is optimized for incremental loading as users pan the canvas:
    - Initial load (no before/after): returns newest events
    - Load older: set before=<oldest_loaded_timestamp>
    - Load newer: set after=<newest_loaded_timestamp>

    Returns cursors and availability flags without requiring expensive total counts.
    """
    # Verify ecosystem exists
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail=f"Ecosystem {ecosystem_id} not found")
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)

    # Parse filters
    agent_id_list: Optional[List[int]] = None
    if agent_ids:
        agent_id_list = [int(a.strip()) for a in agent_ids.split(",") if a.strip()]

    category_list: Optional[List[str]] = None
    if categories:
        category_list = [c.strip() for c in categories.split(",") if c.strip()]

    # Build base query
    query = db.query(AgentEvent).filter(AgentEvent.ecosystem_id == ecosystem_id)

    if agent_id_list:
        query = query.filter(AgentEvent.agent_id.in_(agent_id_list))

    if start_time:
        query = query.filter(AgentEvent.timestamp >= start_time)
    if end_time:
        query = query.filter(AgentEvent.timestamp <= end_time)

    if category_list:
        query = query.filter(AgentEvent.category.in_(category_list))

    if not include_children:
        query = query.filter(AgentEvent.depth == 0)

    # Apply cursor bounds
    if before and after:
        raise HTTPException(status_code=400, detail="Provide only one of 'before' or 'after', not both.")

    if before:
        query = query.filter(AgentEvent.timestamp < before)
    if after:
        query = query.filter(AgentEvent.timestamp > after)

    # Order newest-first (consistent with existing endpoint)
    rows = query.order_by(desc(AgentEvent.timestamp)).limit(limit + 1).all()
    has_more_in_direction = len(rows) > limit
    if has_more_in_direction:
        rows = rows[:limit]

    # Determine cursors from returned rows
    oldest_ts = None
    newest_ts = None
    if rows:
        # rows are newest-first
        newest_ts = rows[0].timestamp.isoformat() if rows[0].timestamp else None
        oldest_ts = rows[-1].timestamp.isoformat() if rows[-1].timestamp else None

    # Determine has_older / has_newer relative to the current window.
    # If we're paging older (before), we know "has_older" based on extra row.
    # If we're paging newer (after), we know "has_newer" based on extra row.
    # For initial load, compute both sides with cheap existence probes.
    has_older = False
    has_newer = False

    if before:
        has_older = has_more_in_direction
        # has_newer means there exists something newer than the newest returned row (or newer than before cursor window)
        if newest_ts:
            newer_exists = db.query(AgentEvent.id).filter(
                AgentEvent.ecosystem_id == ecosystem_id,
                AgentEvent.timestamp > datetime.fromisoformat(newest_ts)
            )
            if agent_id_list:
                newer_exists = newer_exists.filter(AgentEvent.agent_id.in_(agent_id_list))
            if category_list:
                newer_exists = newer_exists.filter(AgentEvent.category.in_(category_list))
            if not include_children:
                newer_exists = newer_exists.filter(AgentEvent.depth == 0)
            if start_time:
                newer_exists = newer_exists.filter(AgentEvent.timestamp >= start_time)
            if end_time:
                newer_exists = newer_exists.filter(AgentEvent.timestamp <= end_time)
            has_newer = newer_exists.limit(1).first() is not None
    elif after:
        has_newer = has_more_in_direction
        if oldest_ts:
            older_exists = db.query(AgentEvent.id).filter(
                AgentEvent.ecosystem_id == ecosystem_id,
                AgentEvent.timestamp < datetime.fromisoformat(oldest_ts)
            )
            if agent_id_list:
                older_exists = older_exists.filter(AgentEvent.agent_id.in_(agent_id_list))
            if category_list:
                older_exists = older_exists.filter(AgentEvent.category.in_(category_list))
            if not include_children:
                older_exists = older_exists.filter(AgentEvent.depth == 0)
            if start_time:
                older_exists = older_exists.filter(AgentEvent.timestamp >= start_time)
            if end_time:
                older_exists = older_exists.filter(AgentEvent.timestamp <= end_time)
            has_older = older_exists.limit(1).first() is not None
    else:
        # Initial load: compute both sides with cheap probes, and set has_older based on whether there are older than the oldest returned
        has_older = has_more_in_direction
        if newest_ts:
            # Newer than newest returned shouldn't exist because we returned newest-first, but can if start_time/end_time constrain.
            newer_exists = db.query(AgentEvent.id).filter(
                AgentEvent.ecosystem_id == ecosystem_id,
                AgentEvent.timestamp > datetime.fromisoformat(newest_ts)
            )
            if agent_id_list:
                newer_exists = newer_exists.filter(AgentEvent.agent_id.in_(agent_id_list))
            if category_list:
                newer_exists = newer_exists.filter(AgentEvent.category.in_(category_list))
            if not include_children:
                newer_exists = newer_exists.filter(AgentEvent.depth == 0)
            if start_time:
                newer_exists = newer_exists.filter(AgentEvent.timestamp >= start_time)
            if end_time:
                newer_exists = newer_exists.filter(AgentEvent.timestamp <= end_time)
            has_newer = newer_exists.limit(1).first() is not None

    return TimelineWindowResponse(
        events=[event_to_response(e, db, ecosystem.slug) for e in rows],
        has_older=has_older,
        has_newer=has_newer,
        oldest_timestamp=oldest_ts,
        newest_timestamp=newest_ts,
        filters_applied={
            "ecosystem_id": ecosystem_id,
            "agent_ids": agent_id_list,
            "start_time": start_time.isoformat() if start_time else None,
            "end_time": end_time.isoformat() if end_time else None,
            "categories": category_list,
            "include_children": include_children,
            "before": before.isoformat() if before else None,
            "after": after.isoformat() if after else None,
            "limit": limit,
        },
    )


@router.get("/ecosystem/{ecosystem_id}/graph", response_model=TimelineGraphResponse)
async def get_ecosystem_timeline_graph(
    ecosystem_id: int,
    agent_ids: Optional[str] = None,
    start_time: Optional[datetime] = None,
    end_time: Optional[datetime] = None,
    categories: Optional[str] = None,
    limit: int = Query(100, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Get ecosystem timeline as ReactFlow graph format.
    
    In ecosystem view, each agent's thread branches from an ecosystem root node.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail=f"Ecosystem {ecosystem_id} not found")
    require_ecosystem_membership_or_superuser(db, current_user, ecosystem_id)
    
    # Build query (same as above)
    query = db.query(AgentEvent).filter(AgentEvent.ecosystem_id == ecosystem_id)
    
    if agent_ids:
        agent_id_list = [int(a.strip()) for a in agent_ids.split(",")]
        query = query.filter(AgentEvent.agent_id.in_(agent_id_list))
    
    if start_time:
        query = query.filter(AgentEvent.timestamp >= start_time)
    if end_time:
        query = query.filter(AgentEvent.timestamp <= end_time)
    
    if categories:
        category_list = [c.strip() for c in categories.split(",")]
        query = query.filter(AgentEvent.category.in_(category_list))
    
    events = query.order_by(desc(AgentEvent.timestamp)).limit(limit).all()
    
    # Get ecosystem slug for URL building
    ecosystem_slug = ecosystem.slug if ecosystem else None
    
    return events_to_graph(events, db, ecosystem_slug)


@router.get("/event/{event_id}", response_model=TimelineEventResponse)
async def get_event(
    event_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Get a specific timeline event by ID.
    
    Returns full event details including metadata and snapshot.
    Enriches metadata with related object names and slugs for navigation.
    """
    event = db.query(AgentEvent).filter(AgentEvent.event_id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found")
    # Enforce tenant isolation: caller must be a member of the event's ecosystem.
    require_ecosystem_membership_or_superuser(db, current_user, event.ecosystem_id)
    
    # Enrich metadata with related object information
    enriched_metadata = dict(event.event_metadata or {})
    
    # Add agent information if agent_id exists
    if event.agent_id:
        from modules.models import Agent
        agent = db.query(Agent).filter(Agent.id == event.agent_id).first()
        if agent:
            enriched_metadata['agent_name'] = agent.name
            enriched_metadata['agent_slug'] = agent.slug
    
    # Add conversation information if available in metadata
    if enriched_metadata.get('conversation_id'):
        from modules.models import Conversation
        conversation = db.query(Conversation).filter(Conversation.id == enriched_metadata['conversation_id']).first()
        if conversation:
            enriched_metadata['conversation_title'] = conversation.title
    
    # Add task information if available
    # Check both source_id (for direct task events) and metadata.task_id (for task references)
    task = None
    if event.source_type == 'task' and event.source_id:
        from modules.models import Task
        task = db.query(Task).filter(Task.id == event.source_id).first()
    elif enriched_metadata.get('task_id'):
        from modules.models import Task
        # task_id is a string identifier, need to find by task_id column
        task = db.query(Task).filter(Task.task_id == enriched_metadata['task_id']).first()
    
    if task:
        enriched_metadata['task_description'] = task.description
        # Truncate long descriptions for display
        if task.description and len(task.description) > 80:
            enriched_metadata['task_description_preview'] = task.description[:80] + "..."
        else:
            enriched_metadata['task_description_preview'] = task.description
        # Also ensure we have the numeric ID if we found task by task_id
        if not event.source_id and task.id:
            enriched_metadata['task_numeric_id'] = task.id
    
    # Add memory information if available
    if enriched_metadata.get('memory_id'):
        from modules.models import AgentMemory
        memory = db.query(AgentMemory).filter(AgentMemory.memory_id == enriched_metadata['memory_id']).first()
        if memory:
            # Truncate long memory content for display
            if memory.content and len(memory.content) > 80:
                enriched_metadata['memory_content_preview'] = memory.content[:80] + "..."
            else:
                enriched_metadata['memory_content_preview'] = memory.content
    
    # Add content/document information if available
    if event.source_type in ['content', 'document'] and event.source_id:
        from modules.models import Content
        content = db.query(Content).filter(Content.id == event.source_id).first()
        if content:
            enriched_metadata['content_filename'] = content.filename
            enriched_metadata['content_title'] = content.title
    
    # Get ecosystem slug for URL building
    ecosystem_slug = None
    if event.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == event.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Create enriched event response with resource references
    response = event_to_response(event, db, ecosystem_slug)
    # Merge enriched metadata into response metadata
    response.metadata = {**(response.metadata or {}), **enriched_metadata}
    
    return response


@router.get("/event/{event_id}/tree", response_model=TimelineGraphResponse)
async def get_event_tree(
    event_id: str,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Get all events in a thread (root and all descendants).
    
    Returns ReactFlow graph showing the complete event tree.
    """
    event = db.query(AgentEvent).filter(AgentEvent.event_id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail=f"Event {event_id} not found")
    # Enforce tenant isolation: caller must be a member of the event's ecosystem.
    require_ecosystem_membership_or_superuser(db, current_user, event.ecosystem_id)
    
    # Get root event ID
    root_id = event.root_event_id or event.event_id
    
    # Get all events in tree
    events = db.query(AgentEvent).filter(
        AgentEvent.root_event_id == root_id
    ).order_by(AgentEvent.timestamp).all()
    
    # Get ecosystem slug for URL building
    ecosystem_slug = None
    if event.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == event.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    return events_to_graph(events, db, ecosystem_slug)


@router.post("/aggregate", response_model=AggregateResponse)
async def aggregate_events(
    request: AggregateRequest,
    db: Session = Depends(get_db),
    current_user = Depends(current_active_user),
):
    """
    Manually trigger event aggregation.

    Aggregates events from source tables (messages, tasks, tool_calls)
    into the AgentEvent table.

    Authorization mirrors the timeline read endpoints — this is a
    resource-consuming, cross-tenant-capable mutation, so it must not be
    reachable unauthenticated:
    - ``ecosystem_id`` provided → caller must be a member of that ecosystem
      (or a superuser).
    - ``agent_id`` provided without ``ecosystem_id`` → membership is scoped to
      the agent's owning ecosystem.
    - neither provided (aggregation spans every ecosystem) → superuser only,
      since membership can't be scoped.

    Note: This is primarily for development/testing. In production, events
    are automatically aggregated by the scheduled task every 5 minutes.
    """
    # Authorize before doing any aggregation work.
    if request.ecosystem_id is not None:
        require_ecosystem_membership_or_superuser(db, current_user, request.ecosystem_id)
    elif request.agent_id is not None:
        # Single-agent aggregation without an explicit ecosystem: derive the
        # agent's ecosystem and gate membership on it.
        agent = db.query(Agent).filter(Agent.id == request.agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail=f"Agent {request.agent_id} not found")
        require_ecosystem_membership_or_superuser(db, current_user, agent.ecosystem_id)
    elif not current_user.is_superuser:
        # No ecosystem_id and no agent_id → cross-tenant aggregation over every
        # ecosystem. Membership can't scope this, so require a superuser.
        raise HTTPException(
            status_code=403,
            detail="Cross-tenant aggregation (no ecosystem_id) requires superuser",
        )

    since = datetime.now(timezone.utc) - timedelta(hours=request.since_hours)
    
    aggregator = EventAggregator(db)
    results = aggregator.aggregate_recent_events(
        ecosystem_id=request.ecosystem_id,
        agent_id=request.agent_id,
        since=since,
        limit=500
    )
    
    return AggregateResponse(**results)


# ============================================================================
# WebSocket Endpoint
# ============================================================================

@router.websocket("/stream/{ecosystem_id}")
async def timeline_stream(
    websocket: WebSocket,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    agent_ids: Optional[str] = None,
    categories: Optional[str] = Query(
        None,
        description="Comma-separated category filter (same semantics as REST window)",
    ),
):
    """
    WebSocket endpoint for real-time timeline streaming.

    Clients receive events as they happen in real-time.

    Authentication: same as other platform WebSockets (JWT in cookies or ?token=).

    Query params:
        agent_id: Filter to specific agent (optional)
        agent_ids: Comma-separated agent ids (optional)
        categories: Comma-separated categories (optional)
    """
    from modules.database import SessionLocal

    verify_db = SessionLocal()
    try:
        ecosystem = verify_db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        if not ecosystem:
            await websocket.close(code=4004, reason="Ecosystem not found")
            return

        user = authenticate_websocket_user(verify_db, websocket)
        if not user:
            await websocket.close(code=1008, reason="Authentication required")
            return

        try:
            require_ecosystem_membership_or_superuser(verify_db, user, ecosystem_id)
        except HTTPException:
            await websocket.close(code=1008, reason="Not a member of this ecosystem")
            return
    finally:
        verify_db.close()

    # Generate connection ID
    import uuid
    connection_id = str(uuid.uuid4())

    try:
        parsed_agent_ids = None
        if agent_ids:
            try:
                parsed_agent_ids = {int(a.strip()) for a in agent_ids.split(",") if a.strip()}
            except Exception:
                parsed_agent_ids = None

        parsed_categories: Optional[Set[str]] = None
        if categories:
            parsed_categories = {c.strip() for c in categories.split(",") if c.strip()}

        await websocket_manager.connect(
            websocket,
            connection_id,
            ecosystem_id,
            agent_id=agent_id,
            agent_ids=parsed_agent_ids,
            categories=parsed_categories,
        )
        
        # Keep connection alive and handle messages
        while True:
            try:
                message = await websocket.receive_json()
                await websocket_manager.handle_message(connection_id, message)
            except WebSocketDisconnect:
                break
            except Exception as e:
                logger.error(f"WebSocket error: {e}")
                break
    finally:
        await websocket_manager.disconnect(connection_id)

