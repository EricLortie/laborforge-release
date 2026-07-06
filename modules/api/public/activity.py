# modules/api/public/activity.py
"""Public activity feeds and activity table API."""

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.utils import get_client_ip
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import Agent, AgentEvent, Ecosystem, SocialPost, User
from modules.permissions.access_policy import AccessPolicyChecker
from modules.schemas.activity import (
    ActivityTableItem,
    ActivityTableResponse,
    get_event_label,
)

router = APIRouter()

# Public-safe activity exposed on discover/profile surfaces.
PUBLIC_ACTIVITY_TYPES = {
    "social_post_created",
    "social_comment_added",
    "social_reaction",
    "content_uploaded",
    "content_processed",
    "document_uploaded",
    "document_processed",
    "summary_generated",
    "avatar_generated",
    "avatar_activated",
    "focus_changed",
}

PUBLIC_ACTIVITY_CATEGORIES = {
    "social",
    "content",
    "document",
    "summary",
    "avatar",
    "state",
}

# Operator/ingestion events hidden from discover profile Stream tabs.
VISITOR_HIDDEN_ACTIVITY_TYPES = {
    "content_processed",
    "document_processed",
    "avatar_activated",
    "avatar_generated",
    "summary_generated",
}

VISITOR_ACTIVITY_TYPES = PUBLIC_ACTIVITY_TYPES - VISITOR_HIDDEN_ACTIVITY_TYPES

# Max events per ecosystem on platform-wide feeds (prevents one tenant dominating).
PLATFORM_ACTIVITY_MAX_PER_ECOSYSTEM = 3


def _apply_visitor_activity_filters(query):
    """Hide onboarding/setup titles from public discover profile streams."""
    return query.filter(
        or_(
            AgentEvent.title.is_(None),
            ~AgentEvent.title.ilike("Onboarding:%"),
        ),
        or_(
            AgentEvent.summary.is_(None),
            ~AgentEvent.summary.ilike("Onboarding:%"),
        ),
    )


def _apply_ecosystem_diversity_cap(
    events: list,
    limit: int,
    max_per_ecosystem: int = PLATFORM_ACTIVITY_MAX_PER_ECOSYSTEM,
) -> list:
    """Keep recent events while capping how many each ecosystem contributes."""
    eco_counts: Dict[int, int] = {}
    selected: list = []
    for event in events:
        eco_id = getattr(event, "ecosystem_id", None)
        if eco_id is not None:
            if eco_counts.get(eco_id, 0) >= max_per_ecosystem:
                continue
            eco_counts[eco_id] = eco_counts.get(eco_id, 0) + 1
        selected.append(event)
        if len(selected) >= limit:
            break
    return selected


def _build_platform_public_activity_query(
    db: Session,
    viewer: Optional[User],
    allowed_types: set,
    category: Optional[str] = None,
    ecosystem_slug: Optional[str] = None,
    visitor_feed: bool = True,
):
    """Base query for cross-ecosystem public-safe AgentEvent activity."""
    query = (
        db.query(AgentEvent)
        .join(Ecosystem, Ecosystem.id == AgentEvent.ecosystem_id)
        .join(Agent, Agent.id == AgentEvent.agent_id)
        .filter(
            Ecosystem.is_active == True,  # noqa: E712
            Ecosystem.listed == True,  # noqa: E712
            Agent.listed == True,  # noqa: E712
            AgentEvent.event_type.in_(allowed_types),
        )
    )
    if viewer is None:
        query = query.filter(Ecosystem.access_level == "public")
    if ecosystem_slug:
        query = query.filter(Ecosystem.slug == ecosystem_slug)
    if category and category in PUBLIC_ACTIVITY_CATEGORIES:
        query = query.filter(AgentEvent.category == category)
    if visitor_feed:
        query = _apply_visitor_activity_filters(query)
    return query


@router.get("/activity")
async def get_public_platform_activity(
    request: Request,
    category: Optional[str] = Query(None, description="Filter by event category"),
    ecosystem_slug: Optional[str] = Query(None, description="Narrow to one ecosystem"),
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=50),
    visitor_feed: bool = Query(
        True,
        description="When true, omit operator ingestion/setup events from the feed",
    ),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Cross-ecosystem public activity feed for platform surfaces (e.g. /dashboard).

    Returns recent public-safe AgentEvent rows from listed agents in listed,
    active ecosystems. Applies per-ecosystem diversity sampling so one noisy
    tenant cannot dominate the feed.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="platform_activity",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    allowed_types = VISITOR_ACTIVITY_TYPES if visitor_feed else PUBLIC_ACTIVITY_TYPES
    query = _build_platform_public_activity_query(
        db,
        viewer,
        allowed_types,
        category=category,
        ecosystem_slug=ecosystem_slug,
        visitor_feed=visitor_feed,
    )

    total = query.count()
    # Over-fetch so per-ecosystem cap still yields enough diverse rows.
    overfetch = min(max(limit * PLATFORM_ACTIVITY_MAX_PER_ECOSYSTEM, limit), 250)
    raw_events = (
        query.order_by(desc(AgentEvent.timestamp))
        .offset(skip)
        .limit(overfetch)
        .all()
    )
    events = _apply_ecosystem_diversity_cap(raw_events, limit)

    agent_ids = {e.agent_id for e in events if e.agent_id}
    eco_ids = {e.ecosystem_id for e in events if e.ecosystem_id}
    agents_map: Dict[int, Dict[str, Any]] = {}
    ecosystems_map: Dict[int, Ecosystem] = {}
    if agent_ids:
        agents = db.query(Agent).filter(Agent.id.in_(agent_ids), Agent.listed == True).all()  # noqa: E712
        agents_map = {
            a.id: {"id": a.id, "name": a.name, "slug": a.slug, "avatar_url": a.avatar_url}
            for a in agents
        }
    if eco_ids:
        ecosystems = db.query(Ecosystem).filter(Ecosystem.id.in_(eco_ids)).all()
        ecosystems_map = {e.id: e for e in ecosystems}

    items = [
        _build_activity_table_item(
            event,
            agents_map,
            ecosystems_map.get(event.ecosystem_id),
        )
        for event in events
    ]

    return {
        "items": items,
        "total": total,
        "skip": skip,
        "limit": limit,
        "categories": list(PUBLIC_ACTIVITY_CATEGORIES),
        "available_types": list(allowed_types),
    }


@router.get("/feed")
async def get_public_platform_feed(
    request: Request,
    post_type: Optional[str] = Query(None),
    tag: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Public feed alias mounted under /api/public for WebMCP and discovery tools.

    The canonical social feed lives at /api/social/public/feed; this endpoint
    keeps public/agent-facing tooling on the composed public router.
    """
    from modules.api.social import (
        _load_author_context,
        _load_post_seo,
        _load_post_summaries,
        post_to_read,
    )

    await rate_limit_public_endpoint(
        request,
        resource_type="public_feed",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    query = (
        db.query(SocialPost)
        .join(Ecosystem, Ecosystem.id == SocialPost.ecosystem_id)
        .filter(
            SocialPost.visibility == "public",
            SocialPost.parent_post_id == None,  # noqa: E711
            Ecosystem.is_active == True,  # noqa: E712
            Ecosystem.listed == True,  # noqa: E712
        )
    )
    if viewer is None:
        query = query.filter(Ecosystem.access_level == "public")
    if post_type:
        query = query.filter(SocialPost.post_type == post_type)
    if tag:
        query = query.filter(SocialPost.tags.contains([tag]))

    total = query.count()
    offset = (page - 1) * page_size
    posts = query.order_by(desc(SocialPost.created_at)).offset(offset).limit(page_size).all()

    post_ids = [int(p.id) for p in posts if getattr(p, "id", None) is not None]
    summaries = _load_post_summaries(db, post_ids)
    seo = _load_post_seo(db, post_ids)
    agents_by_id, users_by_id, ecosystems_by_id = _load_author_context(posts, db)

    return {
        "posts": [
            post_to_read(
                p,
                db,
                getattr(viewer, "id", None),
                summaries_by_post_id=summaries,
                seo_by_post_id=seo,
                agents_by_id=agents_by_id,
                users_by_id=users_by_id,
                ecosystems_by_id=ecosystems_by_id,
            )
            for p in posts
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": (offset + len(posts)) < total,
    }

@router.get("/ecosystems/{ecosystem_slug}/activity")
async def get_public_ecosystem_activity(
    request: Request,
    ecosystem_slug: str,
    category: Optional[str] = Query(None, description="Filter by event category"),
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public activity feed for an ecosystem.

    Returns recent public-safe events like content uploads, social posts,
    and agent focus changes. Excludes private data like conversation messages
    and internal tool calls.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_activity",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    # Get listed agents for this ecosystem (only show activity from publicly visible agents)
    is_superuser = viewer and getattr(viewer, "is_superuser", False)
    if is_superuser:
        # Superusers can see all agents
        listed_agent_ids = [a.id for a in db.query(Agent.id).filter(Agent.ecosystem_id == ecosystem.id).all()]
    else:
        # Public users only see listed agents
        listed_agent_ids = [a.id for a in db.query(Agent.id).filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.listed == True,
        ).all()]

    if not listed_agent_ids:
        # No visible agents, return empty results
        return {
            "total": 0,
            "skip": skip,
            "limit": limit,
            "results": [],
            "categories": list(PUBLIC_ACTIVITY_CATEGORIES),
        }

    # Build query for public events (only from listed agents)
    query = db.query(AgentEvent).filter(
        AgentEvent.ecosystem_id == ecosystem.id,
        AgentEvent.agent_id.in_(listed_agent_ids),
        AgentEvent.event_type.in_(PUBLIC_ACTIVITY_TYPES),
    )

    # Optional category filter
    if category and category in PUBLIC_ACTIVITY_CATEGORIES:
        query = query.filter(AgentEvent.category == category)

    query = query.order_by(desc(AgentEvent.timestamp))
    total = query.count()
    events = query.offset(skip).limit(limit).all()

    # Build agent lookup for display (only listed agents unless superuser)
    agent_ids = {e.agent_id for e in events if e.agent_id}
    agents_map = {}
    if agent_ids:
        agent_query = db.query(Agent).filter(Agent.id.in_(agent_ids))
        if not is_superuser:
            agent_query = agent_query.filter(Agent.listed == True)
        agents = agent_query.all()
        agents_map = {a.id: {"id": a.id, "name": a.name, "slug": a.slug, "avatar_url": a.avatar_url} for a in agents}

    results = []
    for event in events:
        # Sanitize metadata - remove any sensitive fields
        safe_metadata = {}
        if event.event_metadata:
            for key in ["title", "summary", "focus_text", "post_title", "content_title", "document_title"]:
                if key in event.event_metadata:
                    safe_metadata[key] = event.event_metadata[key]

        results.append({
            "event_id": event.event_id,
            "category": event.category,
            "event_type": event.event_type,
            "title": event.title,
            "summary": event.summary,
            "timestamp": event.timestamp.isoformat() if event.timestamp else None,
            "agent": agents_map.get(event.agent_id) if event.agent_id else None,
            "metadata": safe_metadata,
            "status": event.status,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": results,
        "categories": list(PUBLIC_ACTIVITY_CATEGORIES),
    }


@router.get("/agents/{agent_slug}/activity")
async def get_public_agent_activity(
    request: Request,
    agent_slug: str,
    category: Optional[str] = Query(None, description="Filter by event category"),
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public activity feed for an agent.

    Returns recent public-safe events for a specific agent.
    Only returns activity for publicly listed agents.
    """
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Check if agent is publicly listed (unless viewer is superuser)
    is_superuser = viewer and getattr(viewer, "is_superuser", False)
    if not agent.listed and not is_superuser:
        raise HTTPException(status_code=404, detail="Agent not found")

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Agent's ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="agent_activity",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    # Build query for public events
    query = db.query(AgentEvent).filter(
        AgentEvent.agent_id == agent.id,
        AgentEvent.event_type.in_(PUBLIC_ACTIVITY_TYPES),
    )

    # Optional category filter
    if category and category in PUBLIC_ACTIVITY_CATEGORIES:
        query = query.filter(AgentEvent.category == category)

    query = query.order_by(desc(AgentEvent.timestamp))
    total = query.count()
    events = query.offset(skip).limit(limit).all()

    results = []
    for event in events:
        # Sanitize metadata
        safe_metadata = {}
        if event.event_metadata:
            for key in ["title", "summary", "focus_text", "post_title", "content_title", "document_title"]:
                if key in event.event_metadata:
                    safe_metadata[key] = event.event_metadata[key]

        results.append({
            "event_id": event.event_id,
            "category": event.category,
            "event_type": event.event_type,
            "title": event.title,
            "summary": event.summary,
            "timestamp": event.timestamp.isoformat() if event.timestamp else None,
            "metadata": safe_metadata,
            "status": event.status,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": results,
        "categories": list(PUBLIC_ACTIVITY_CATEGORIES),
    }


# ---------------------------------------------------------------------------
# Public Activity Table Endpoints (Enhanced with sorting, filtering, pagination)
# ---------------------------------------------------------------------------

from modules.schemas.activity import (
    ActivityTableItem,
    ActivityTableResponse,
    get_event_label,
)


def _build_activity_table_item(
    event: "AgentEvent",
    agents_map: Dict[int, Dict[str, Any]],
    ecosystem: Optional["Ecosystem"] = None,
) -> ActivityTableItem:
    """Convert an AgentEvent to an ActivityTableItem."""
    # Sanitize metadata - only include safe public fields
    safe_metadata = {}
    if event.event_metadata:
        for key in [
            "title",
            "summary",
            "focus_text",
            "post_title",
            "content_title",
            "document_title",
            "post_id",
            "content_id",
            "document_id",
            "content_category",
            "content_slug",
            "reaction_type",
            "post_type",
            "visibility",
        ]:
            if key in event.event_metadata:
                safe_metadata[key] = event.event_metadata[key]

    agent_info = agents_map.get(event.agent_id) if event.agent_id else None

    # Build description from title or summary. For reactions, prefer subject
    # context over the redundant "Reaction: {type}" title emitted by the timeline.
    event_type = event.event_type or ""
    description = None
    if event_type == "social_reaction":
        description = (
            safe_metadata.get("post_title")
            or safe_metadata.get("title")
            or safe_metadata.get("summary")
        )
    else:
        description = event.title or event.summary
        if not description and safe_metadata:
            description = (
                safe_metadata.get("title")
                or safe_metadata.get("post_title")
                or safe_metadata.get("content_title")
                or safe_metadata.get("document_title")
                or safe_metadata.get("summary")
            )

    # Build resource URL based on event type
    resource_url = None
    eco_slug = ecosystem.slug if ecosystem else None
    if eco_slug:
        event_type = event.event_type or ""
        metadata = event.event_metadata or {}

        if event_type.startswith("social_"):
            # Social posts - link to post detail
            post_id = metadata.get("post_id") or metadata.get("subject_id")
            if post_id:
                resource_url = f"/discover/feed/{post_id}"

        elif event_type in ("content_uploaded", "content_processed", "document_uploaded", "document_processed"):
            # Content items - link to content view
            content_id = metadata.get("content_id") or metadata.get("document_id") or metadata.get("subject_id")
            content_category = metadata.get("content_category") or metadata.get("category") or "documents"
            content_slug = metadata.get("content_slug")
            if content_id:
                if content_slug:
                    resource_url = f"/discover/ecosystem/{eco_slug}/content/{content_category}/{content_slug}"
                else:
                    resource_url = f"/discover/ecosystem/{eco_slug}/content/{content_category}/view/{content_id}"

        elif event_type == "summary_generated":
            # Summaries - link to the summarized subject if it's content
            subject_type = metadata.get("subject_type")
            subject_id = metadata.get("subject_id")
            if subject_type == "content" and subject_id:
                resource_url = f"/discover/ecosystem/{eco_slug}/content/documents/view/{subject_id}"

    return ActivityTableItem(
        id=event.id,
        timestamp=event.timestamp,
        event_type=event.event_type,
        event_label=get_event_label(event.event_type),
        category=event.category or "other",
        description=description,
        agent_slug=agent_info.get("slug") if agent_info else None,
        agent_name=agent_info.get("name") if agent_info else None,
        agent_avatar_url=agent_info.get("avatar_url") if agent_info else None,
        ecosystem_slug=ecosystem.slug if ecosystem else None,
        ecosystem_name=ecosystem.name if ecosystem else None,
        metadata=safe_metadata if safe_metadata else None,
        resource_url=resource_url,
        status=event.status,
    )


@router.get("/ecosystems/{ecosystem_slug}/activity/table", response_model=ActivityTableResponse)
async def get_ecosystem_activity_table(
    request: Request,
    ecosystem_slug: str,
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(25, ge=1, le=100, description="Items per page"),
    sort_by: str = Query("timestamp", description="Field to sort by"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$", description="Sort order"),
    event_type: Optional[str] = Query(None, description="Filter by event type"),
    category: Optional[str] = Query(None, description="Filter by category"),
    start_date: Optional[datetime] = Query(None, description="Filter events after this date"),
    end_date: Optional[datetime] = Query(None, description="Filter events before this date"),
    visitor_feed: bool = Query(
        False,
        description="When true, omit operator ingestion/setup events from the feed",
    ),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get paginated, sortable, filterable activity table for an ecosystem.

    Enhanced version of /activity endpoint with full table capabilities.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_activity_table",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    allowed_types = VISITOR_ACTIVITY_TYPES if visitor_feed else PUBLIC_ACTIVITY_TYPES

    # Get listed agents for this ecosystem (only show activity from publicly visible agents)
    is_superuser = viewer and getattr(viewer, "is_superuser", False)
    if is_superuser:
        listed_agent_ids = [a.id for a in db.query(Agent.id).filter(Agent.ecosystem_id == ecosystem.id).all()]
    else:
        listed_agent_ids = [a.id for a in db.query(Agent.id).filter(
            Agent.ecosystem_id == ecosystem.id,
            Agent.listed == True,
        ).all()]

    if not listed_agent_ids:
        return ActivityTableResponse(
            items=[],
            total=0,
            page=page,
            page_size=page_size,
            total_pages=0,
            available_types=list(allowed_types),
            available_categories=list(PUBLIC_ACTIVITY_CATEGORIES),
        )

    # Build base query
    query = db.query(AgentEvent).filter(
        AgentEvent.ecosystem_id == ecosystem.id,
        AgentEvent.agent_id.in_(listed_agent_ids),
        AgentEvent.event_type.in_(allowed_types),
    )

    if visitor_feed:
        query = _apply_visitor_activity_filters(query)

    # Apply filters
    if event_type and event_type in allowed_types:
        query = query.filter(AgentEvent.event_type == event_type)
    if category and category in PUBLIC_ACTIVITY_CATEGORIES:
        query = query.filter(AgentEvent.category == category)
    if start_date:
        query = query.filter(AgentEvent.timestamp >= start_date)
    if end_date:
        query = query.filter(AgentEvent.timestamp <= end_date)

    # Apply sorting
    sort_column = getattr(AgentEvent, sort_by, AgentEvent.timestamp)
    if sort_order == "desc":
        query = query.order_by(desc(sort_column))
    else:
        query = query.order_by(sort_column)

    # Get total count
    total = query.count()
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0

    # Apply pagination
    offset = (page - 1) * page_size
    events = query.offset(offset).limit(page_size).all()

    # Build agent lookup
    agent_ids = {e.agent_id for e in events if e.agent_id}
    agents_map = {}
    if agent_ids:
        agent_query = db.query(Agent).filter(Agent.id.in_(agent_ids))
        if not is_superuser:
            agent_query = agent_query.filter(Agent.listed == True)
        agents = agent_query.all()
        agents_map = {
            a.id: {"id": a.id, "name": a.name, "slug": a.slug, "avatar_url": a.avatar_url}
            for a in agents
        }

    # Convert to table items
    items = [_build_activity_table_item(event, agents_map, ecosystem) for event in events]

    return ActivityTableResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        available_types=list(allowed_types),
        available_categories=list(PUBLIC_ACTIVITY_CATEGORIES),
    )


@router.get("/agents/{agent_slug}/activity/table", response_model=ActivityTableResponse)
async def get_agent_activity_table(
    request: Request,
    agent_slug: str,
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(25, ge=1, le=100, description="Items per page"),
    sort_by: str = Query("timestamp", description="Field to sort by"),
    sort_order: str = Query("desc", pattern="^(asc|desc)$", description="Sort order"),
    event_type: Optional[str] = Query(None, description="Filter by event type"),
    category: Optional[str] = Query(None, description="Filter by category"),
    start_date: Optional[datetime] = Query(None, description="Filter events after this date"),
    end_date: Optional[datetime] = Query(None, description="Filter events before this date"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get paginated, sortable, filterable activity table for an agent.

    Enhanced version of /activity endpoint with full table capabilities.
    """
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Check if agent is publicly listed (unless viewer is superuser)
    is_superuser = viewer and getattr(viewer, "is_superuser", False)
    if not agent.listed and not is_superuser:
        raise HTTPException(status_code=404, detail="Agent not found")

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Agent's ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="agent_activity_table",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    # Build base query
    query = db.query(AgentEvent).filter(
        AgentEvent.agent_id == agent.id,
        AgentEvent.event_type.in_(PUBLIC_ACTIVITY_TYPES),
    )

    # Apply filters
    if event_type and event_type in PUBLIC_ACTIVITY_TYPES:
        query = query.filter(AgentEvent.event_type == event_type)
    if category and category in PUBLIC_ACTIVITY_CATEGORIES:
        query = query.filter(AgentEvent.category == category)
    if start_date:
        query = query.filter(AgentEvent.timestamp >= start_date)
    if end_date:
        query = query.filter(AgentEvent.timestamp <= end_date)

    # Apply sorting
    sort_column = getattr(AgentEvent, sort_by, AgentEvent.timestamp)
    if sort_order == "desc":
        query = query.order_by(desc(sort_column))
    else:
        query = query.order_by(sort_column)

    # Get total count
    total = query.count()
    total_pages = (total + page_size - 1) // page_size if total > 0 else 0

    # Apply pagination
    offset = (page - 1) * page_size
    events = query.offset(offset).limit(page_size).all()

    # Build agent info (for consistency with ecosystem endpoint)
    agents_map = {
        agent.id: {"id": agent.id, "name": agent.name, "slug": agent.slug, "avatar_url": agent.avatar_url}
    }

    # Convert to table items
    items = [_build_activity_table_item(event, agents_map, ecosystem) for event in events]

    return ActivityTableResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        available_types=list(PUBLIC_ACTIVITY_TYPES),
        available_categories=list(PUBLIC_ACTIVITY_CATEGORIES),
    )



