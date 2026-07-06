"""
Media Discovery API

Public API endpoints for discovering media files (images, videos, audio)
across ecosystems with multi-context support (platform, ecosystem, agent).
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, not_
from typing import Optional, List
import logging

from modules.database import get_db
from modules.models import FileRecord, Ecosystem, Agent, Summary
from modules.schemas.media import (
    MediaDiscoveryResponse,
    MediaItemSchema,
    MediaSummarySchema,
    MediaFilters,
)
from modules.middleware import rate_limit_public_endpoint

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/public/media", tags=["public-media"])

# Media type to MIME type prefix mapping
MEDIA_TYPE_FILTERS = {
    "images": "image/%",
    "videos": "video/%",
    "audio": "audio/%",
}

# Valid sort options
VALID_SORT_OPTIONS = {"recent", "alphabetical", "size"}


def _derived_variant_exclusion_clause(media_type: str):
    """
    Build SQL clause to exclude derivative/duplicate media artifacts.

    We always exclude explicit `*_variant` kinds. For image discovery we also
    exclude common generated variant filename patterns (e.g. __thumb.webp).
    """
    base_clause = ~FileRecord.lf_kind.like('%_variant')

    if media_type != "images":
        return base_clause

    derived_name_patterns = (
        '%__thumb.%',
        '%__small.%',
        '%__medium.%',
        '%__large.%',
        '%__xl.%',
    )

    return base_clause & not_(
        or_(
            *[FileRecord.canonical_key.ilike(pattern) for pattern in derived_name_patterns],
            *[FileRecord.original_filename.ilike(pattern) for pattern in derived_name_patterns],
        )
    )


def _build_summary(summary: Summary) -> MediaSummarySchema:
    """Build a MediaSummarySchema from a Summary model."""
    return MediaSummarySchema(
        title=summary.title,
        description=summary.summary if summary.summary else None,
        tags=summary.tags if summary.tags else [],
        key_points=summary.key_points if summary.key_points else None,
    )


def _build_media_item(db: Session, fr: FileRecord) -> MediaItemSchema:
    """Build a MediaItemSchema from a FileRecord model."""
    # Look up summary for this file
    summary = db.query(Summary).filter(
        Summary.subject_type == "file_record",
        Summary.subject_id == fr.id,
    ).first()

    # Get ecosystem info
    ecosystem = fr.ecosystem

    # Get agent info if applicable
    agent = None
    if fr.agent_id:
        agent = db.query(Agent).filter(Agent.id == fr.agent_id).first()

    # Extract dimensions/duration from processing_metadata
    meta = fr.processing_metadata or {}

    # Build thumbnail URL based on content type
    thumbnail_url = None
    if fr.content_type and fr.content_type.startswith("image/"):
        thumbnail_url = f"/api/images/{fr.canonical_key}?size=thumb"
    elif fr.content_type and fr.content_type.startswith("video/"):
        # Video thumbnails could be generated, for now use a placeholder pattern
        thumbnail_url = f"/api/images/{fr.canonical_key}?size=thumb&type=video"

    return MediaItemSchema(
        id=fr.id,
        filename=fr.original_filename,
        canonical_key=fr.canonical_key,
        content_type=fr.content_type,
        size_bytes=fr.size_bytes,
        created_at=fr.created_at,
        ecosystem_id=fr.ecosystem_id,
        ecosystem_slug=ecosystem.slug if ecosystem else None,
        ecosystem_name=ecosystem.name if ecosystem else None,
        agent_id=fr.agent_id,
        agent_slug=agent.slug if agent else None,
        agent_name=agent.name if agent else None,
        lf_kind=fr.lf_kind,
        dimensions=meta.get("dimensions"),
        duration_seconds=meta.get("duration_seconds"),
        summary=_build_summary(summary) if summary else None,
        thumbnail_url=thumbnail_url,
    )


@router.get("/{media_type}", response_model=MediaDiscoveryResponse)
async def get_public_media(
    request: Request,
    media_type: str,
    ecosystem_slug: Optional[str] = Query(None, description="Filter by ecosystem slug"),
    agent_slug: Optional[str] = Query(None, description="Filter by agent slug"),
    lf_kind: Optional[str] = Query(None, description="Filter by file kind"),
    search: Optional[str] = Query(None, description="Search in filename"),
    sort_by: str = Query("recent", description="Sort order: recent, alphabetical, size"),
    skip: int = Query(0, ge=0, description="Number of items to skip"),
    limit: int = Query(24, ge=1, le=100, description="Number of items to return"),
    db: Session = Depends(get_db),
):
    """
    Public media discovery endpoint.

    Supports three contexts:
    - Platform level: No filters (all public media)
    - Ecosystem level: Filter by ecosystem_slug
    - Agent level: Filter by ecosystem_slug and agent_slug

    Only returns media from public, listed ecosystems.
    """
    # Validate media type
    if media_type not in MEDIA_TYPE_FILTERS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid media type: {media_type}. Valid types: {', '.join(MEDIA_TYPE_FILTERS.keys())}"
        )

    # Validate sort option
    if sort_by not in VALID_SORT_OPTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sort option: {sort_by}. Valid options: {', '.join(VALID_SORT_OPTIONS)}"
        )

    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="media_discovery",
        resource_id=0,
        interaction_type="view",
    )

    # Build base query
    query = db.query(FileRecord).join(
        Ecosystem, FileRecord.ecosystem_id == Ecosystem.id
    ).filter(
        # Only listed ecosystems with public-accessible access levels
        Ecosystem.listed == True,
        Ecosystem.access_level.in_(['public', 'interactive', 'community']),
        # Filter by media type
        FileRecord.content_type.like(MEDIA_TYPE_FILTERS[media_type]),
        # Exclude generated derivative copies (variants/thumbnails)
        _derived_variant_exclusion_clause(media_type),
    )

    # Scope filters
    if ecosystem_slug:
        query = query.filter(Ecosystem.slug == ecosystem_slug)

    if agent_slug:
        # Need to join to Agent table to filter by slug
        agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
        if agent:
            query = query.filter(FileRecord.agent_id == agent.id)
        else:
            # Agent not found, return empty results
            return MediaDiscoveryResponse(total=0, skip=skip, limit=limit, results=[])

    # Additional filters
    if lf_kind:
        query = query.filter(FileRecord.lf_kind == lf_kind)

    if search:
        query = query.filter(FileRecord.original_filename.ilike(f"%{search}%"))

    # Apply sorting
    if sort_by == "recent":
        query = query.order_by(FileRecord.created_at.desc())
    elif sort_by == "alphabetical":
        query = query.order_by(FileRecord.original_filename.asc())
    elif sort_by == "size":
        query = query.order_by(FileRecord.size_bytes.desc())

    # Get total count before pagination
    total = query.count()

    # Apply pagination
    results = query.offset(skip).limit(limit).all()

    # Build response items
    items = [_build_media_item(db, fr) for fr in results]

    return MediaDiscoveryResponse(
        total=total,
        skip=skip,
        limit=limit,
        results=items,
    )


@router.get("/{media_type}/filters", response_model=MediaFilters)
async def get_media_filters(
    request: Request,
    media_type: str,
    ecosystem_slug: Optional[str] = Query(None, description="Filter by ecosystem slug"),
    agent_slug: Optional[str] = Query(None, description="Filter by agent slug"),
    db: Session = Depends(get_db),
):
    """
    Get available filter options for media discovery.

    Returns the unique lf_kind values and ecosystems available
    for the current media type and context.
    """
    # Validate media type
    if media_type not in MEDIA_TYPE_FILTERS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid media type: {media_type}. Valid types: {', '.join(MEDIA_TYPE_FILTERS.keys())}"
        )

    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="media_discovery",
        resource_id=0,
        interaction_type="view",
    )

    # Build base query
    base_filter = db.query(FileRecord).join(
        Ecosystem, FileRecord.ecosystem_id == Ecosystem.id
    ).filter(
        Ecosystem.listed == True,
        Ecosystem.access_level.in_(['public', 'interactive', 'community']),
        FileRecord.content_type.like(MEDIA_TYPE_FILTERS[media_type]),
        # Exclude generated derivative copies (variants/thumbnails)
        _derived_variant_exclusion_clause(media_type),
    )

    # Apply context filters
    if ecosystem_slug:
        base_filter = base_filter.filter(Ecosystem.slug == ecosystem_slug)

    if agent_slug:
        agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
        if agent:
            base_filter = base_filter.filter(FileRecord.agent_id == agent.id)

    # Get unique kinds (excluding variants)
    kinds_query = base_filter.with_entities(FileRecord.lf_kind).distinct()
    kinds = [k[0] for k in kinds_query.all() if k[0] and not k[0].endswith('_variant')]

    # Get ecosystems with counts (only if not already filtered to a specific ecosystem)
    ecosystems = []
    if not ecosystem_slug:
        eco_counts = base_filter.with_entities(
            Ecosystem.id,
            Ecosystem.slug,
            Ecosystem.name,
            func.count(FileRecord.id).label('count')
        ).group_by(
            Ecosystem.id,
            Ecosystem.slug,
            Ecosystem.name
        ).all()

        ecosystems = [
            {
                "id": ec.id,
                "slug": ec.slug,
                "name": ec.name,
                "count": ec.count,
            }
            for ec in eco_counts
        ]

    return MediaFilters(
        kinds=kinds,
        ecosystems=ecosystems,
    )
