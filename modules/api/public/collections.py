# modules/api/public/collections.py
"""Public content-collection listing and detail endpoints.

Collections are editorial groupings of Content items — issues, series,
anthologies, curated sets. Populated by Studio-layer agents (e.g., Chronicler
in the `public` ecosystem) and surfaced here under the public discovery
conventions (access_level / search_tier aware, rate-limited, optional viewer).

Mounted under /api/public via modules.api.public.router; the routes below
are ``/ecosystems/{slug}/collections`` and ``/ecosystems/{slug}/collections/{slug}``.
"""

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, desc, func, or_
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.content import _public_chat_author_from_content
from modules.api.public.status import _summary_hero_image_url, _summary_one_liner
from modules.api.public.utils import (
    get_client_ip,
    _resolve_public_content_visible_levels,
)
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import (
    Agent,
    Content,
    ContentCategory,
    ContentCollection,
    Ecosystem,
    Summary,
    User,
)
from modules.permissions.access_policy import AccessPolicyChecker

logger = logging.getLogger(__name__)

router = APIRouter()


def _collection_summary_payload(coll: ContentCollection, item_count: int) -> Dict[str, Any]:
    return {
        "id": coll.id,
        "slug": coll.slug,
        "title": coll.title,
        "subtitle": coll.subtitle,
        "description": coll.description,
        "hero_image_url": coll.hero_image_url,
        "collection_type": coll.collection_type,
        "status": coll.status,
        "is_featured": bool(coll.is_featured),
        "published_at": coll.published_at.isoformat() if coll.published_at else None,
        "created_at": coll.created_at.isoformat() if coll.created_at else None,
        "updated_at": coll.updated_at.isoformat() if coll.updated_at else None,
        "item_count": item_count,
    }


@router.get("/ecosystems/{ecosystem_slug}/collections")
async def list_ecosystem_collections(
    request: Request,
    ecosystem_slug: str,
    collection_type: Optional[str] = Query(
        None, description="Filter by collection_type (issue, series, anthology, curated)"
    ),
    featured_only: bool = Query(False, description="Return only is_featured=true collections"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    List published content collections for an ecosystem.

    Rate limited: 100/hour (anonymous), 500/hour (authenticated).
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
        resource_type="ecosystem_collections",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    visible_levels = _resolve_public_content_visible_levels(ecosystem, viewer)

    query = db.query(ContentCollection).filter(
        ContentCollection.ecosystem_id == ecosystem.id,
        ContentCollection.status == "published",
        ContentCollection.access_level.in_(visible_levels),
    )
    if collection_type:
        query = query.filter(ContentCollection.collection_type == collection_type)
    if featured_only:
        query = query.filter(ContentCollection.is_featured == True)  # noqa: E712

    query = query.order_by(
        desc(ContentCollection.is_featured),
        desc(func.coalesce(ContentCollection.published_at, ContentCollection.created_at)),
    )

    total = query.count()
    collections = query.offset(skip).limit(limit).all()

    # Compute item counts for each collection in a single query (visible items only).
    collection_ids = [c.id for c in collections]
    counts_by_collection: Dict[int, int] = {cid: 0 for cid in collection_ids}
    if collection_ids:
        rows = (
            db.query(Content.collection_id, func.count(Content.id))
            .filter(
                Content.collection_id.in_(collection_ids),
                Content.is_private == False,  # noqa: E712
                Content.access_level.in_(visible_levels),
            )
            .group_by(Content.collection_id)
            .all()
        )
        for cid, cnt in rows:
            if cid is not None:
                counts_by_collection[cid] = cnt

    results = [
        _collection_summary_payload(c, counts_by_collection.get(c.id, 0))
        for c in collections
    ]
    return {"total": total, "skip": skip, "limit": limit, "results": results}


@router.get("/ecosystems/{ecosystem_slug}/collections/{collection_slug}")
async def get_ecosystem_collection_detail(
    request: Request,
    ecosystem_slug: str,
    collection_slug: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get a published content collection by slug, with its contained items in
    collection-position order (falling back to publication_date / uploaded_at).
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
        resource_type="ecosystem_collection_detail",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer,
    )

    visible_levels = _resolve_public_content_visible_levels(ecosystem, viewer)

    coll = (
        db.query(ContentCollection)
        .filter(
            ContentCollection.ecosystem_id == ecosystem.id,
            ContentCollection.slug == collection_slug,
            ContentCollection.status == "published",
            ContentCollection.access_level.in_(visible_levels),
        )
        .first()
    )
    if not coll:
        raise HTTPException(status_code=404, detail="Collection not found")

    # Collect items in deterministic order: explicit collection_position first,
    # then publication_date (desc) / uploaded_at (desc).
    item_query = (
        db.query(Content)
        .filter(
            Content.collection_id == coll.id,
            Content.is_private == False,  # noqa: E712
            Content.access_level.in_(visible_levels),
        )
        .order_by(
            Content.collection_position.asc().nullslast(),
            desc(func.coalesce(Content.publication_date, Content.uploaded_at)),
        )
    )
    total_items = item_query.count()
    items = item_query.offset(skip).limit(limit).all()

    content_ids = [i.id for i in items]
    summaries: Dict[int, Summary] = {}
    if content_ids:
        summary_records = (
            db.query(Summary)
            .filter(
                Summary.subject_type == "document",
                Summary.subject_id.in_(content_ids),
                Summary.status.notin_(["draft", "archived"]),
            )
            .all()
        )
        summaries = {s.subject_id: s for s in summary_records}

    item_payloads: List[Dict[str, Any]] = []
    for item in items:
        summary = summaries.get(item.id)
        author_agent = _public_chat_author_from_content(
            content=item, db=db, viewer=viewer, request=request
        )
        ext = item.filename.rsplit(".", 1)[-1].lower() if "." in item.filename else ""
        item_payloads.append(
            {
                "id": item.id,
                "filename": item.filename,
                "slug": item.slug if summary else None,
                "category": item.category_rel.slug if item.category_rel else item.category,
                "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
                "publication_date": item.publication_date.isoformat() if item.publication_date else None,
                "byline": item.byline,
                "is_featured": bool(item.is_featured),
                "collection_position": item.collection_position,
                "author_agent": author_agent,
                "hero_image_url": _summary_hero_image_url(summary) if summary else None,
                "summary": {
                    "title": summary.title,
                    "one_liner": _summary_one_liner(summary),
                    "summary": summary.summary,
                }
                if summary
                else None,
                "file_type": ext,
            }
        )

    # Include creator if visible (agent-level visibility check).
    creator_agent_payload: Optional[Dict[str, Any]] = None
    if coll.created_by_agent_id:
        creator_agent = db.query(Agent).filter(Agent.id == coll.created_by_agent_id).first()
        if creator_agent:
            perms = checker.can_access(creator_agent, viewer, ip_address)
            if perms.view:
                payload = checker.build_public_agent_payload(
                    creator_agent, viewer, ip_address, perms
                )
                creator_agent_payload = {
                    "id": payload.get("id"),
                    "slug": payload.get("slug"),
                    "name": payload.get("name"),
                    "display_name": payload.get("display_name"),
                    "avatar_url": payload.get("avatar_url"),
                }

    return {
        **_collection_summary_payload(coll, total_items),
        "creator_agent": creator_agent_payload,
        "items": {
            "total": total_items,
            "skip": skip,
            "limit": limit,
            "results": item_payloads,
        },
    }
