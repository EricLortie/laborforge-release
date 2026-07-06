# modules/api/collections.py
"""Internal (authenticated) API for ContentCollection CRUD and content membership.

Public read access is served by modules/api/public/collections.py; this module
hosts operator-facing endpoints:

    POST   /collections                           Create a collection
    GET    /collections                           List collections in ecosystem (all statuses)
    GET    /collections/{id}                      Get collection + items
    PATCH  /collections/{id}                      Update metadata / status
    DELETE /collections/{id}                      Delete (hard; use PATCH status=archived for soft)
    POST   /collections/{id}/content/{content_id} Add content to collection
    DELETE /collections/{id}/content/{content_id} Remove content from collection
    PATCH  /collections/{id}/feature              Toggle is_featured on collection

Agents perform equivalent operations via MCP tools in
modules/mcp_servers/content/server.py (create_collection, add_to_collection, etc.).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from modules.api.access import require_ecosystem_membership_or_superuser
from modules.api.auth import current_active_user as get_current_active_user
from modules.api.dependencies import get_request_ecosystem_id
from modules.database import get_db
from modules.models import Content, ContentCollection, User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/collections", tags=["collections"])


# =============================================================================
# Schemas
# =============================================================================

_ALLOWED_TYPES = {"issue", "series", "anthology", "curated"}
_ALLOWED_STATUSES = {"draft", "published", "archived"}


class CollectionCreateRequest(BaseModel):
    slug: str = Field(..., max_length=120)
    title: str = Field(..., max_length=300)
    subtitle: Optional[str] = Field(None, max_length=600)
    description: Optional[str] = None
    hero_image_url: Optional[str] = None
    collection_type: str = Field("curated", description="issue | series | anthology | curated")
    status: str = Field("draft", description="draft | published | archived")
    access_level: str = Field("inherit")
    search_tier: str = Field("ecosystem")
    is_featured: bool = False


class CollectionUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, max_length=300)
    subtitle: Optional[str] = Field(None, max_length=600)
    description: Optional[str] = None
    hero_image_url: Optional[str] = None
    collection_type: Optional[str] = None
    status: Optional[str] = None
    access_level: Optional[str] = None
    search_tier: Optional[str] = None
    is_featured: Optional[bool] = None


class CollectionFeatureRequest(BaseModel):
    featured: bool


class CollectionAddContentRequest(BaseModel):
    position: Optional[int] = Field(
        None,
        description="Ordering within the collection. If omitted, appended to end.",
    )


def _collection_payload(coll: ContentCollection, item_count: Optional[int] = None) -> Dict[str, Any]:
    return {
        "id": coll.id,
        "ecosystem_id": coll.ecosystem_id,
        "slug": coll.slug,
        "title": coll.title,
        "subtitle": coll.subtitle,
        "description": coll.description,
        "hero_image_url": coll.hero_image_url,
        "collection_type": coll.collection_type,
        "status": coll.status,
        "access_level": coll.access_level,
        "search_tier": coll.search_tier,
        "is_featured": bool(coll.is_featured),
        "created_by_agent_id": coll.created_by_agent_id,
        "created_by_user_id": coll.created_by_user_id,
        "created_at": coll.created_at.isoformat() if coll.created_at else None,
        "updated_at": coll.updated_at.isoformat() if coll.updated_at else None,
        "published_at": coll.published_at.isoformat() if coll.published_at else None,
        "item_count": item_count,
    }


# =============================================================================
# Endpoints
# =============================================================================

@router.post("")
async def create_collection(
    body: CollectionCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Create a new collection in the current ecosystem."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    if body.collection_type not in _ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid collection_type; must be one of {sorted(_ALLOWED_TYPES)}")
    if body.status not in _ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail=f"Invalid status; must be one of {sorted(_ALLOWED_STATUSES)}")

    # Normalize the slug (don't store the raw request value): a collection slug
    # like "My Collection" must become "my-collection" or it breaks discovery
    # URLs and slug-based lookup. slugify is a no-op for already-clean slugs.
    from slugify import slugify
    slug = slugify(body.slug)
    if not slug:
        raise HTTPException(status_code=400, detail="slug must contain at least one alphanumeric character")

    existing = (
        db.query(ContentCollection)
        .filter(
            ContentCollection.ecosystem_id == ecosystem_id,
            ContentCollection.slug == slug,
        )
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="Collection slug already exists in this ecosystem")

    now = datetime.now(timezone.utc)
    coll = ContentCollection(
        ecosystem_id=ecosystem_id,
        slug=slug,
        title=body.title,
        subtitle=body.subtitle,
        description=body.description,
        hero_image_url=body.hero_image_url,
        collection_type=body.collection_type,
        status=body.status,
        access_level=body.access_level,
        search_tier=body.search_tier,
        is_featured=body.is_featured,
        created_by_user_id=user.id,
        published_at=now if body.status == "published" else None,
    )
    db.add(coll)
    db.commit()
    db.refresh(coll)
    return _collection_payload(coll, item_count=0)


@router.get("")
async def list_collections(
    request: Request,
    status_filter: Optional[str] = Query(None, alias="status"),
    collection_type: Optional[str] = Query(None),
    include_item_counts: bool = Query(True),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """List all collections in the current ecosystem (all statuses)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)

    query = db.query(ContentCollection).filter(ContentCollection.ecosystem_id == ecosystem_id)
    if status_filter:
        query = query.filter(ContentCollection.status == status_filter)
    if collection_type:
        query = query.filter(ContentCollection.collection_type == collection_type)

    query = query.order_by(
        desc(ContentCollection.is_featured),
        desc(func.coalesce(ContentCollection.published_at, ContentCollection.created_at)),
    )
    total = query.count()
    rows = query.offset(skip).limit(limit).all()

    counts: Dict[int, int] = {}
    if include_item_counts and rows:
        ids = [c.id for c in rows]
        for cid, cnt in (
            db.query(Content.collection_id, func.count(Content.id))
            .filter(Content.collection_id.in_(ids))
            .group_by(Content.collection_id)
            .all()
        ):
            if cid is not None:
                counts[cid] = cnt

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": [_collection_payload(c, counts.get(c.id, 0) if include_item_counts else None) for c in rows],
    }


@router.get("/{collection_id}")
async def get_collection(
    collection_id: int,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Get a collection with its content items (any status)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    coll = (
        db.query(ContentCollection)
        .filter(ContentCollection.id == collection_id, ContentCollection.ecosystem_id == ecosystem_id)
        .first()
    )
    if not coll:
        raise HTTPException(status_code=404, detail="Collection not found")

    items = (
        db.query(Content)
        .filter(Content.collection_id == coll.id)
        .order_by(Content.collection_position.asc().nullslast(), desc(Content.uploaded_at))
        .all()
    )
    item_summaries = [
        {
            "id": i.id,
            "filename": i.filename,
            "slug": i.slug,
            "byline": i.byline,
            "is_featured": bool(i.is_featured),
            "collection_position": i.collection_position,
            "publication_date": i.publication_date.isoformat() if i.publication_date else None,
            "uploaded_at": i.uploaded_at.isoformat() if i.uploaded_at else None,
            "created_by_agent_id": i.created_by_agent_id,
        }
        for i in items
    ]
    payload = _collection_payload(coll, item_count=len(item_summaries))
    payload["items"] = item_summaries
    return payload


@router.patch("/{collection_id}")
async def update_collection(
    collection_id: int,
    body: CollectionUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Update a collection's metadata / status."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    coll = (
        db.query(ContentCollection)
        .filter(ContentCollection.id == collection_id, ContentCollection.ecosystem_id == ecosystem_id)
        .first()
    )
    if not coll:
        raise HTTPException(status_code=404, detail="Collection not found")

    if body.collection_type is not None:
        if body.collection_type not in _ALLOWED_TYPES:
            raise HTTPException(status_code=400, detail=f"Invalid collection_type; must be one of {sorted(_ALLOWED_TYPES)}")
        coll.collection_type = body.collection_type
    if body.status is not None:
        if body.status not in _ALLOWED_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status; must be one of {sorted(_ALLOWED_STATUSES)}")
        prev_status = coll.status
        coll.status = body.status
        # Publishing for the first time stamps published_at; re-publishing preserves the original.
        if body.status == "published" and prev_status != "published" and coll.published_at is None:
            coll.published_at = datetime.now(timezone.utc)
    for attr in ("title", "subtitle", "description", "hero_image_url", "access_level", "search_tier"):
        val = getattr(body, attr)
        if val is not None:
            setattr(coll, attr, val)
    if body.is_featured is not None:
        coll.is_featured = bool(body.is_featured)

    db.commit()
    db.refresh(coll)
    return _collection_payload(coll)


@router.patch("/{collection_id}/feature")
async def set_collection_featured(
    collection_id: int,
    body: CollectionFeatureRequest,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Shortcut to toggle is_featured on a collection."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    coll = (
        db.query(ContentCollection)
        .filter(ContentCollection.id == collection_id, ContentCollection.ecosystem_id == ecosystem_id)
        .first()
    )
    if not coll:
        raise HTTPException(status_code=404, detail="Collection not found")
    coll.is_featured = bool(body.featured)
    db.commit()
    db.refresh(coll)
    return _collection_payload(coll)


@router.delete("/{collection_id}")
async def delete_collection(
    collection_id: int,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Hard-delete a collection. Content items' collection_id is set to null via FK."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    coll = (
        db.query(ContentCollection)
        .filter(ContentCollection.id == collection_id, ContentCollection.ecosystem_id == ecosystem_id)
        .first()
    )
    if not coll:
        raise HTTPException(status_code=404, detail="Collection not found")
    db.delete(coll)
    db.commit()
    return {"status": "deleted", "id": collection_id}


@router.post("/{collection_id}/content/{content_id}")
async def add_content_to_collection(
    collection_id: int,
    content_id: int,
    body: CollectionAddContentRequest,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Attach a content item to a collection (ecosystem-scoped)."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    coll = (
        db.query(ContentCollection)
        .filter(ContentCollection.id == collection_id, ContentCollection.ecosystem_id == ecosystem_id)
        .first()
    )
    if not coll:
        raise HTTPException(status_code=404, detail="Collection not found")
    item = (
        db.query(Content)
        .filter(Content.id == content_id, Content.ecosystem_id == ecosystem_id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Content not found in this ecosystem")

    item.collection_id = coll.id
    if body.position is not None:
        item.collection_position = body.position
    elif item.collection_position is None:
        # Default to end-of-collection if unset
        max_position = (
            db.query(func.max(Content.collection_position))
            .filter(Content.collection_id == coll.id)
            .scalar()
        )
        item.collection_position = (max_position or 0) + 1
    db.commit()
    db.refresh(item)
    return {
        "collection_id": coll.id,
        "content_id": item.id,
        "collection_position": item.collection_position,
    }


@router.delete("/{collection_id}/content/{content_id}")
async def remove_content_from_collection(
    collection_id: int,
    content_id: int,
    request: Request,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_request_ecosystem_id),
    user: User = Depends(get_current_active_user),
):
    """Detach a content item from a collection."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    item = (
        db.query(Content)
        .filter(
            Content.id == content_id,
            Content.ecosystem_id == ecosystem_id,
            Content.collection_id == collection_id,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=404, detail="Content not in this collection")
    item.collection_id = None
    item.collection_position = None
    db.commit()
    return {"status": "removed", "content_id": content_id, "collection_id": collection_id}
