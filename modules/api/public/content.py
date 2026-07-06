# modules/api/public/content.py
"""Public content listing and item endpoints."""

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import and_, desc, func, or_
from sqlalchemy.orm import Session

from modules.api.dependencies import get_current_user_optional
from modules.api.public.content_excerpt import build_source_excerpt_by_content_id
from modules.api.public.status import _summary_hero_image_url, _summary_one_liner
from modules.api.public.utils import (
    get_client_ip,
    _is_content_visible_on_public_surface,
    _resolve_public_content_visible_levels,
)
from modules.cascading_config import CascadingConfigManager
from modules.database import get_db
from modules.middleware import rate_limit_public_endpoint
from modules.models import (
    Agent,
    Content,
    ContentCategory,
    Ecosystem,
    Summary,
    User,
)
from modules.permissions.access_policy import AccessPolicyChecker
from modules.services.content_sidebar import SidebarContext, resolve_content_sidebar
from modules.services.file_storage_service import FileStorageService

logger = logging.getLogger(__name__)

router = APIRouter()

def _public_chat_author_from_content(
    *,
    content: Content,
    db: Session,
    viewer: Optional[User],
    request: Request,
) -> Optional[Dict[str, Any]]:
    """
    Return a minimal "author agent" payload for content items, if the content is associated to an agent
    and that agent is visible to the current viewer.
    """
    # Prefer explicit authorship if present; fall back to associated agent_id for legacy content.
    agent_id = getattr(content, "created_by_agent_id", None) or getattr(content, "agent_id", None)
    if not agent_id:
        return None

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        return None

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(agent, viewer, ip_address)
    if not perms.view:
        return None

    payload = checker.build_public_agent_payload(agent, viewer, ip_address, perms)
    return {
        "id": payload.get("id"),
        "slug": payload.get("slug"),
        "name": payload.get("name"),
        "display_name": payload.get("display_name"),
        "avatar_url": payload.get("avatar_url"),
        "chat_policy": payload.get("chat_policy"),
        "chat_rate_limits": payload.get("chat_rate_limits"),
        "chat_enabled": payload.get("chat_enabled"),
        "can_chat": payload.get("can_chat"),
        "chat_unavailable_reason": payload.get("chat_unavailable_reason"),
    }


def _is_uncategorized_public_category_param(category: Optional[str]) -> bool:
    """Reserved slugs for content with no ContentCategory (category_id is null)."""
    if not category or not str(category).strip():
        return False
    return str(category).strip() in ("_", "uncategorized")


@router.get("/ecosystems/{ecosystem_slug}/content")
async def get_ecosystem_content(
    request: Request,
    ecosystem_slug: str,
    category: Optional[str] = Query(None, description="Filter by category slug"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None),
    include_unsummarized: bool = Query(
        False,
        description="When true, content is listed even before summarization completes. Default false for cleaner UI.",
    ),
    featured_only: bool = Query(
        False,
        description="When true, return only items with is_featured=true (editorial picks).",
    ),
    collection_slug: Optional[str] = Query(
        None,
        description="Filter to content belonging to a specific collection (issue/series/curated set).",
    ),
    sort_by: Optional[str] = Query(
        None,
        pattern="^(recent|alphabetical|featured)$",
        description="Sort order. `recent` = newest editorial date first; `alphabetical` = by "
        "filename; `featured` = editorial picks first. Omit for the default editorial order "
        "(featured-first, then chronological). Matches /api/discover/content sort semantics.",
    ),
    date_from: Optional[datetime] = Query(
        None,
        description="Only content on/after this date (ISO-8601). Filters on the editorial date: "
        "coalesce(publication_date, uploaded_at) — the same key the 'recent' sort uses.",
    ),
    date_to: Optional[datetime] = Query(
        None,
        description="Only content on/before this date (ISO-8601). Filters on the editorial date: "
        "coalesce(publication_date, uploaded_at).",
    ),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get public content for an ecosystem.

    Supports filtering by category and searching.
    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")
    
    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_content",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=viewer
    )
    
    # Base query for public content - join with ContentCategory to check is_public
    query = db.query(Content).join(
        ContentCategory,
        Content.category_id == ContentCategory.id,
        isouter=True  # Left join to include content without category
    ).filter(
        Content.ecosystem_id == ecosystem.id,
        Content.is_private == False,  # noqa: E712
        Content.access_level.in_(_resolve_public_content_visible_levels(ecosystem, viewer)),
        # Only show content in public categories (or uncategorized content)
        or_(
            ContentCategory.is_public == True,
            Content.category_id == None  # Include uncategorized content
        )
    )
    
    # Filter by category if provided
    if category:
        if _is_uncategorized_public_category_param(category):
            query = query.filter(Content.category_id.is_(None))
        else:
            # Resolve category slug to ID
            cat_obj = db.query(ContentCategory).filter(
                ContentCategory.ecosystem_id == ecosystem.id,
                ContentCategory.slug == category,
                ContentCategory.is_public == True  # Only allow public categories
            ).first()

            if cat_obj:
                query = query.filter(Content.category_id == cat_obj.id)
            else:
                return {
                    "total": 0,
                    "skip": skip,
                    "limit": limit,
                    "results": []
                }

    # Search by filename
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(Content.filename.ilike(search_pattern))

    # Editorial filters
    if featured_only:
        query = query.filter(Content.is_featured == True)  # noqa: E712

    if collection_slug:
        # Import locally to avoid circular imports at module load.
        from modules.models import ContentCollection as _ContentCollection
        coll_obj = (
            db.query(_ContentCollection)
            .filter(
                _ContentCollection.ecosystem_id == ecosystem.id,
                _ContentCollection.slug == collection_slug,
                _ContentCollection.status == "published",
            )
            .first()
        )
        if coll_obj is None:
            return {"total": 0, "skip": skip, "limit": limit, "results": []}
        query = query.filter(Content.collection_id == coll_obj.id)

    # WordPress-like public behavior: optionally hide content until summary exists.
    if not include_unsummarized:
        query = query.join(
            Summary,
            and_(
                Summary.subject_type == "document",
                Summary.subject_id == Content.id,
                # Summary.status values are domain statuses (ongoing/completed/etc), not "published".
                # Public listing should include content once a non-draft summary exists.
                Summary.status.notin_(["draft", "archived"]),
            ),
        )

    # The editorial date — coalesce(publication_date, uploaded_at) — is the
    # chronological key (the same one /api/discover/content uses), so the date-range
    # filter and the "recent" sort agree on a document's age across both surfaces.
    editorial_date = func.coalesce(Content.publication_date, Content.uploaded_at)
    if date_from is not None:
        query = query.filter(editorial_date >= date_from)
    if date_to is not None:
        query = query.filter(editorial_date <= date_to)

    # Sort.
    if sort_by == "alphabetical":
        query = query.order_by(Content.filename.asc())
    elif sort_by == "recent":
        query = query.order_by(desc(editorial_date))
    elif sort_by == "featured":
        query = query.order_by(desc(Content.is_featured), desc(editorial_date))
    else:
        # Default (no sort_by): editorial featured-first, then chronological, so
        # curated picks surface but default chronology otherwise holds. Preserved
        # for back-compat with any caller that does not pass sort_by.
        query = query.order_by(desc(Content.is_featured), desc(editorial_date))
    
    total = query.count()
    content_items = query.offset(skip).limit(limit).all()
    
    # Get summaries for these content items
    content_ids = [item.id for item in content_items]
    summaries = {}
    if content_ids:
        summary_records = db.query(Summary).filter(
            Summary.subject_type == 'document',
            Summary.subject_id.in_(content_ids),
            Summary.status.notin_(["draft", "archived"]),
        ).all()
        summaries = {s.subject_id: s for s in summary_records}

    excerpts = await build_source_excerpt_by_content_id(db, content_items, summaries)

    results = []
    for item in content_items:
        summary = summaries.get(item.id)
        # Determine file type from filename
        ext = item.filename.rsplit('.', 1)[-1].lower() if '.' in item.filename else ''
        mime_type = {
            'md': 'text/markdown',
            'txt': 'text/plain',
            'html': 'text/html',
            'htm': 'text/html',
            'pdf': 'application/pdf',
            'png': 'image/png',
            'jpg': 'image/jpeg',
            'jpeg': 'image/jpeg',
            'gif': 'image/gif',
            'webp': 'image/webp',
            'svg': 'image/svg+xml',
            'json': 'application/json',
            'csv': 'text/csv',
        }.get(ext, 'application/octet-stream')
        
        author_agent = _public_chat_author_from_content(content=item, db=db, viewer=viewer, request=request)
        # Only provide slug for published content (has summary) - WordPress-like behavior.
        # Unsummarized content uses id-based URLs which don't require summary.
        published_slug = item.slug if summary else None

        # Editorial payload: collection summary (if any), byline, publication date, featured flag.
        collection_payload = None
        if item.collection_id and item.collection is not None:
            coll = item.collection
            # Surface collections only once published; otherwise treat as invisible to public.
            if getattr(coll, "status", "draft") == "published":
                collection_payload = {
                    "id": coll.id,
                    "slug": coll.slug,
                    "title": coll.title,
                    "collection_type": coll.collection_type,
                    "position": item.collection_position,
                }

        results.append({
            "id": item.id,
            "filename": item.filename,
            "path": item.path,
            "slug": published_slug,
            "category": item.category_rel.slug if item.category_rel else item.category,
            "category_name": item.category_rel.name if item.category_rel else item.category,
            "icon": item.category_rel.icon if item.category_rel else "Article",
            "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
            "publication_date": item.publication_date.isoformat() if item.publication_date else None,
            "agent_id": item.agent_id,
            "author_agent": author_agent,
            "byline": item.byline,
            "is_featured": bool(item.is_featured),
            "featured_at": item.featured_at.isoformat() if item.featured_at else None,
            "collection": collection_payload,
            "file_type": ext,
            "mime_type": mime_type,
            "hero_image_url": _summary_hero_image_url(summary) if summary else None,
            "summary": {
                "title": summary.title,
                "one_liner": _summary_one_liner(summary),
                "summary": summary.summary,
            } if summary else None,
            "source_excerpt": excerpts.get(item.id),
        })
    
    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "results": results
    }


@router.get("/agents/{agent_slug}/content")
async def get_agent_content(
    request: Request,
    agent_slug: str,
    category: Optional[str] = Query(None, description="Filter by category slug"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None),
    include_unsummarized: bool = Query(
        False,
        description="When false (default), only content with a published summary is returned.",
    ),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get public content associated with an agent (Content.agent_id).

    This mirrors the ecosystem content listing behavior but scopes to a single agent.
    Rate limited: 100/hour (anonymous), 500/hour (authenticated)
    """
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    agent_perms = checker.can_access(agent, viewer, ip_address)
    if not agent_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Apply rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="agent_content",
        resource_id=agent.id,
        interaction_type="view",
        user=viewer,
    )

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Base query for public content - join with ContentCategory to check is_public
    query = (
        db.query(Content)
        .join(
            ContentCategory,
            Content.category_id == ContentCategory.id,
            isouter=True,  # Left join to include content without category
        )
        .filter(
            Content.ecosystem_id == ecosystem.id,
            Content.agent_id == agent.id,
            Content.is_private == False,  # noqa: E712
            Content.access_level.in_(_resolve_public_content_visible_levels(ecosystem, viewer)),
            # Only show content in public categories (or uncategorized content)
            or_(ContentCategory.is_public == True, Content.category_id == None),  # noqa: E712
        )
    )

    # Filter by category if provided (category slugs are ecosystem-scoped)
    if category:
        if _is_uncategorized_public_category_param(category):
            query = query.filter(Content.category_id.is_(None))
        else:
            cat_obj = (
                db.query(ContentCategory)
                .filter(
                    ContentCategory.ecosystem_id == ecosystem.id,
                    ContentCategory.slug == category,
                    ContentCategory.is_public == True,  # noqa: E712
                )
                .first()
            )
            if cat_obj:
                query = query.filter(Content.category_id == cat_obj.id)
            else:
                return {"total": 0, "skip": skip, "limit": limit, "results": []}

    # Search by filename
    if search:
        search_pattern = f"%{search}%"
        query = query.filter(Content.filename.ilike(search_pattern))

    # WordPress-like public behavior: optionally hide content until summary exists.
    if not include_unsummarized:
        query = query.join(
            Summary,
            and_(
                Summary.subject_type == "document",
                Summary.subject_id == Content.id,
                Summary.status.notin_(["draft", "archived"]),
            ),
        )

    query = query.order_by(desc(Content.uploaded_at))

    total = int(query.count())
    content_items = query.offset(skip).limit(limit).all()

    content_ids = [item.id for item in content_items]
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
        summaries = {int(s.subject_id): s for s in summary_records if s and s.subject_id is not None}

    excerpts = await build_source_excerpt_by_content_id(db, content_items, summaries)

    results: List[Dict[str, Any]] = []
    for item in content_items:
        summary = summaries.get(int(item.id))
        ext = item.filename.rsplit(".", 1)[-1].lower() if "." in item.filename else ""
        mime_type = {
            "md": "text/markdown",
            "txt": "text/plain",
            "html": "text/html",
            "htm": "text/html",
            "pdf": "application/pdf",
            "png": "image/png",
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "gif": "image/gif",
            "webp": "image/webp",
            "svg": "image/svg+xml",
            "json": "application/json",
            "csv": "text/csv",
        }.get(ext, "application/octet-stream")

        author_agent = _public_chat_author_from_content(content=item, db=db, viewer=viewer, request=request)
        # Only provide slug for published content (has summary) - WordPress-like behavior.
        # Unsummarized content uses id-based URLs which don't require summary.
        published_slug = item.slug if summary else None

        results.append(
            {
                "id": item.id,
                "filename": item.filename,
                "path": item.path,
                "slug": published_slug,
                "category": item.category_rel.slug if item.category_rel else item.category,
                "category_name": item.category_rel.name if item.category_rel else item.category,
                "icon": item.category_rel.icon if item.category_rel else "Article",
                "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
                "ecosystem_slug": ecosystem.slug,
                "ecosystem_name": ecosystem.name,
                "agent_id": item.agent_id,
                "file_type": ext,
                "mime_type": mime_type,
                "hero_image_url": _summary_hero_image_url(summary) if summary else None,
                "viewable": mime_type.startswith(("text/", "image/", "application/pdf", "application/json")),
                "author_agent": author_agent,
                "summary": (
                    {
                        "title": summary.title,
                        "one_liner": _summary_one_liner(summary),
                        "summary": summary.summary,
                    }
                    if summary
                    else None
                ),
                "source_excerpt": excerpts.get(item.id),
            }
        )

    return {"total": total, "skip": skip, "limit": limit, "results": results}


@router.get("/content/categories")
async def get_public_content_categories(
    request: Request,
    search: Optional[str] = Query(None, description="Filter categories by name/slug"),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Global public content category catalog (not ecosystem-scoped).

    Only includes:
    - Ecosystems that are listed
    - Ecosystems that are public (anonymous) or authenticated (if viewer present)
    - Categories marked is_public=True
    - Categories with at least one eligible content item
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="content_categories",
        resource_id=0,
        interaction_type="view",
        user=viewer,
    )

    # Global browse is intentionally conservative:
    # - anonymous viewers only see truly public ecosystems
    # - authenticated viewers can see public + authenticated ecosystems
    allowed_access_levels = ["public"]
    if viewer is not None:
        allowed_access_levels.append("authenticated")

    # Aggregate categories by slug/name/icon across all eligible ecosystems.
    # NOTE: Category ids are ecosystem-scoped; we return the logical slug/name/icon instead.
    q = (
        db.query(
            ContentCategory.slug.label("slug"),
            ContentCategory.name.label("name"),
            ContentCategory.description.label("description"),
            ContentCategory.icon.label("icon"),
            func.count(Content.id).label("content_count"),
        )
        .join(Ecosystem, Ecosystem.id == ContentCategory.ecosystem_id)
        .join(Content, Content.category_id == ContentCategory.id)
        .filter(Ecosystem.listed == True)  # noqa: E712
        .filter(Ecosystem.access_level.in_(allowed_access_levels))
        .filter(ContentCategory.is_public == True)  # noqa: E712
        .group_by(ContentCategory.slug, ContentCategory.name, ContentCategory.description, ContentCategory.icon)
        .having(func.count(Content.id) > 0)
        .order_by(desc(func.count(Content.id)), ContentCategory.name.asc())
    )

    if search:
        sp = f"%{search}%"
        q = q.filter(or_(ContentCategory.name.ilike(sp), ContentCategory.slug.ilike(sp)))

    rows = q.limit(200).all()
    # Apply system-level view style defaults (admin ecosystem settings.content_views.by_category)
    try:
        cfg_mgr = CascadingConfigManager(db)
        sys_views, _, _ = cfg_mgr.get_content_views_config(1)
        by_category = sys_views.get("by_category") if isinstance(sys_views, dict) else None
        by_category = by_category if isinstance(by_category, dict) else {}
    except Exception:
        by_category = {}

    return [
        {
            "slug": r.slug,
            "name": r.name,
            "description": r.description,
            "icon": r.icon,
            "icon_name": r.icon,  # alias for frontend patterns
            "default_view_style": (by_category.get(r.slug) or {}).get("style") if getattr(r, "slug", None) else None,
            "content_count": int(r.content_count or 0),
        }
        for r in rows
    ]


@router.get("/content")
async def get_public_content(
    request: Request,
    category: Optional[str] = Query(None, description="Filter by category slug"),
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    search: Optional[str] = Query(None, description="Search by filename"),
    include_unsummarized: bool = Query(
        False,
        description="When true, content is listed even before summarization completes. Default false for cleaner UI.",
    ),
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    Global public content directory (not ecosystem-scoped).

    Mirrors the ecosystem-scoped content endpoint, but across all eligible ecosystems.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="content_browse",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=viewer,
    )

    allowed_access_levels = ["public"]
    if viewer is not None:
        allowed_access_levels.append("authenticated")

    # Base query: content from listed ecosystems that are eligible for this viewer context.
    # Join category (for is_public) + ecosystem (for display + filtering).
    query = (
        db.query(Content, Ecosystem)
        .join(Ecosystem, Ecosystem.id == Content.ecosystem_id)
        .join(ContentCategory, Content.category_id == ContentCategory.id, isouter=True)
        .filter(Ecosystem.listed == True)  # noqa: E712
        .filter(Ecosystem.access_level.in_(allowed_access_levels))
        .filter(Content.is_private == False)  # noqa: E712
        .filter(
            or_(
                ContentCategory.is_public == True,  # noqa: E712
                Content.category_id == None,  # noqa: E711
            )
        )
    )

    # Filter by category if provided (category slug is ecosystem-scoped; match by slug).
    if category:
        if _is_uncategorized_public_category_param(category):
            query = query.filter(Content.category_id.is_(None))
        else:
            query = query.filter(ContentCategory.slug == category)

    if search:
        sp = f"%{search}%"
        query = query.filter(Content.filename.ilike(sp))

    visible_levels = ["public"]
    if "public" in allowed_access_levels:
        visible_levels.append("inherit")
    if viewer is not None and "authenticated" in allowed_access_levels:
        visible_levels.extend(["inherit", "authenticated"])
    query = query.filter(Content.access_level.in_(sorted(set(visible_levels))))

    if not include_unsummarized:
        query = query.join(
            Summary,
            and_(
                Summary.subject_type == "document",
                Summary.subject_id == Content.id,
                Summary.status.notin_(["draft", "archived"]),
            ),
        )

    query = query.order_by(desc(Content.uploaded_at))

    total = query.count()
    rows = query.offset(skip).limit(limit).all()

    content_ids = [c.id for (c, _e) in rows]
    summaries: Dict[int, Summary] = {}
    if content_ids:
        summary_records = db.query(Summary).filter(
            Summary.subject_type == "document",
            Summary.subject_id.in_(content_ids),
            Summary.status.notin_(["draft", "archived"]),
        ).all()
        summaries = {s.subject_id: s for s in summary_records}

    contents_only = [c for (c, _e) in rows]
    excerpts = await build_source_excerpt_by_content_id(db, contents_only, summaries)

    results: List[Dict[str, Any]] = []
    for (item, eco) in rows:
        summary = summaries.get(item.id)
        ext = item.filename.rsplit(".", 1)[-1].lower() if "." in item.filename else ""
        mime_type = {
            "md": "text/markdown",
            "txt": "text/plain",
            "html": "text/html",
            "htm": "text/html",
            "pdf": "application/pdf",
            "png": "image/png",
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "gif": "image/gif",
            "webp": "image/webp",
            "svg": "image/svg+xml",
            "json": "application/json",
            "csv": "text/csv",
        }.get(ext, "application/octet-stream")

        cat_rel = getattr(item, "category_rel", None)
        author_agent = _public_chat_author_from_content(content=item, db=db, viewer=viewer, request=request)
        # Only provide slug for published content (has summary) - WordPress-like behavior.
        # Unsummarized content uses id-based URLs which don't require summary.
        published_slug = item.slug if summary else None
        results.append(
            {
                "id": item.id,
                "filename": item.filename,
                "path": item.path,
                "slug": published_slug,
                "category": cat_rel.slug if cat_rel else item.category,
                "category_name": cat_rel.name if cat_rel else item.category,
                "icon": cat_rel.icon if cat_rel else "Article",
                "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
                "ecosystem_slug": eco.slug,
                "ecosystem_name": eco.name,
                "agent_id": item.agent_id,
                "author_agent": author_agent,
                "file_type": ext,
                "mime_type": mime_type,
                "hero_image_url": _summary_hero_image_url(summary) if summary else None,
                "summary": {
                    "title": summary.title,
                    "one_liner": _summary_one_liner(summary),
                    "summary": summary.summary,
                }
                if summary
                else None,
                "source_excerpt": excerpts.get(item.id),
            }
        )

    return {"total": total, "skip": skip, "limit": limit, "results": results}


@router.get("/ecosystems/{ecosystem_slug}/content/{content_slug}")
async def get_public_content_item_by_slug(
    request: Request,
    ecosystem_slug: str,
    content_slug: str,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
):
    """
    WordPress-like permalink resolver for content by slug (ecosystem-scoped).

    This is intentionally separate from `/api/public/content/{id}` which remains stable and cache-friendly.
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    content = db.query(Content).filter(
        Content.ecosystem_id == ecosystem.id,
        Content.slug == content_slug,
    ).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    # Check if category is public
    if content.category_id:
        category = db.query(ContentCategory).filter(ContentCategory.id == content.category_id).first()
        if category and not category.is_public:
            raise HTTPException(status_code=403, detail="Content not accessible")
        content.category_rel = category

    if not _is_content_visible_on_public_surface(content, ecosystem, viewer):
        raise HTTPException(status_code=403, detail="Content not accessible")

    # Only expose publicly if summary exists + published (WordPress-like "published content").
    # Accepts both subject_type='document' (canonical) and 'content' (legacy rows written
    # before the subject_type convention settled) so neither variant 404s at the gate.
    summary = db.query(Summary).filter(
        Summary.subject_type.in_(("document", "content")),
        Summary.subject_id == content.id,
        Summary.status.notin_(["draft", "archived"]),
    ).first()
    if not summary:
        raise HTTPException(status_code=404, detail="Content not published")

    ext = content.filename.rsplit(".", 1)[-1].lower() if "." in content.filename else ""
    mime_type = {
        "md": "text/markdown",
        "txt": "text/plain",
        "html": "text/html",
        "htm": "text/html",
        "pdf": "application/pdf",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "webp": "image/webp",
        "svg": "image/svg+xml",
        "json": "application/json",
        "csv": "text/csv",
    }.get(ext, "application/octet-stream")

    author_agent = _public_chat_author_from_content(content=content, db=db, viewer=viewer, request=request)

    content_views = None
    try:
        cfg_mgr = CascadingConfigManager(db)
        content_views, _source, _inherited = cfg_mgr.get_content_views_config(ecosystem.id)
    except Exception:
        content_views = None

    return {
        "id": content.id,
        "filename": content.filename,
        "path": content.path,
        "slug": content.slug,
        "category": content.category_rel.slug if content.category_rel else content.category,
        "category_name": content.category_rel.name if content.category_rel else content.category,
        "icon": content.category_rel.icon if content.category_rel else "Article",
        "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
        "ecosystem_slug": ecosystem.slug,
        "ecosystem_name": ecosystem.name,
        "file_type": ext,
        "mime_type": mime_type,
        "hero_image_url": _summary_hero_image_url(summary),
        "viewable": mime_type.startswith(("text/", "image/", "application/pdf", "application/json")),
        "author_agent": author_agent,
        "content_views": content_views,
        "summary": {
            "title": summary.title,
            "one_liner": _summary_one_liner(summary),
            "summary": summary.summary,
        },
    }


@router.get("/content/{content_id}")
async def get_public_content_item(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get a single public content item with full details.
    """
    content = db.query(Content).filter(Content.id == content_id).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")
    
    # Get ecosystem for permission check
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Content not found")
    
    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Check if category is public
    if content.category_id:
        category = db.query(ContentCategory).filter(
            ContentCategory.id == content.category_id
        ).first()
        if category and not category.is_public:
            raise HTTPException(status_code=403, detail="Content not accessible")
        content.category_rel = category

    if not _is_content_visible_on_public_surface(content, ecosystem, viewer):
        raise HTTPException(status_code=403, detail="Content not accessible")
        content.category_rel = category

    if not _is_content_visible_on_public_surface(content, ecosystem, viewer):
        raise HTTPException(status_code=403, detail="Content not accessible")
    
    # Get summary if exists. Accepts legacy 'content' subject_type alongside 'document'.
    summary = db.query(Summary).filter(
        Summary.subject_type.in_(("document", "content")),
        Summary.subject_id == content.id,
        Summary.status.notin_(["draft", "archived"]),
    ).first()
    
    # Determine file type
    ext = content.filename.rsplit('.', 1)[-1].lower() if '.' in content.filename else ''
    mime_type = {
        'md': 'text/markdown',
        'txt': 'text/plain',
        'html': 'text/html',
        'htm': 'text/html',
        'pdf': 'application/pdf',
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'gif': 'image/gif',
        'webp': 'image/webp',
        'svg': 'image/svg+xml',
        'json': 'application/json',
        'csv': 'text/csv',
    }.get(ext, 'application/octet-stream')
    
    author_agent = _public_chat_author_from_content(content=content, db=db, viewer=viewer, request=request)

    content_views = None
    try:
        cfg_mgr = CascadingConfigManager(db)
        content_views, _source, _inherited = cfg_mgr.get_content_views_config(ecosystem.id)
    except Exception:
        content_views = None

    return {
        "id": content.id,
        "filename": content.filename,
        "path": content.path,
        "category": content.category_rel.slug if content.category_rel else content.category,
        "category_name": content.category_rel.name if content.category_rel else content.category,
        "icon": content.category_rel.icon if content.category_rel else "Article",
        "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
        "ecosystem_slug": ecosystem.slug,
        "ecosystem_name": ecosystem.name,
        "file_type": ext,
        "mime_type": mime_type,
        "viewable": mime_type.startswith(('text/', 'image/', 'application/pdf', 'application/json')),
        "author_agent": author_agent,
        "content_views": content_views,
        "hero_image_url": _summary_hero_image_url(summary) if summary else None,
        "summary": {
            "title": summary.title,
            "one_liner": _summary_one_liner(summary),
            "summary": summary.summary,
        } if summary else None
    }


# ============================================================
# Public agent surfacing for a content piece
# ============================================================
#
# `GET /api/public/content/{content_id}/agents` returns an ordered list of
# agents relevant to one content piece, each as the canonical
# `build_public_agent_payload` shape that the rest of the public chat
# surface already consumes (PublicAgentPage, PublicChatPage,
# PublicContentChatSidebar).
#
# Historically the content sidebar stitched this together from FOUR
# separate queries on the frontend (ecosystem-lite, admin agent by
# hardcoded slug, primary agent by slug, author agent by slug) and ran an
# auto-select waterfall to pick a default. That stops here. The server is
# the single source of truth for "who can a visitor chat with about this
# article."
#
# Today it surfaces three roles: `author > primary > admin`. Same
# heuristic as the old frontend code, just centralized — when we add
# co-authors, topic experts, or per-ecosystem ranking, the consumer
# doesn't need to change.

# Roles surfaced by the endpoint, ordered most-to-least relevant.
_CONTENT_AGENT_ROLES_ORDER = ("author", "primary", "admin")

# Slug of the platform fallback agent. Matches what the legacy frontend
# code hardcoded; documented here so it's discoverable.
_PLATFORM_ADMIN_AGENT_SLUG = "admin"


def _collect_relevant_agents_for_content(
    *,
    content: Content,
    ecosystem: Ecosystem,
    db: Session,
    checker: AccessPolicyChecker,
    viewer: Optional[User],
    ip_address: Optional[str],
) -> List[Dict[str, Any]]:
    """Build the ordered, dedup'd `{role, agent}` list for a content piece.

    Pulled out so unit tests can drive this directly without going through
    the FastAPI dependency chain. The handler is a thin wrapper.

    Behavior:
    - **Author** comes from `content.created_by_agent_id` (canonical) with
      a legacy fallback to `content.agent_id`. Skipped if the viewer
      cannot access the agent (per `AccessPolicyChecker.can_access`).
    - **Primary** comes from `ecosystem.primary_agent_id` if set and
      viewable. We deliberately don't fall back to "pick a likely
      primary" here — `_pick_fallback_primary_agent` exists in
      `discovery.py` for the ecosystem-card use case, but for chat
      surfacing we want explicit, configured intent.
    - **Admin** is the agent with slug=`admin` anywhere in the platform,
      provided it's accessible. This is the public "Platform assistant"
      fallback — same agent the old frontend code reached for at
      `/api/public/agents/admin`.
    - Each agent's payload is built via
      `checker.build_public_agent_payload`, which is the canonical shape
      already consumed by PublicChatPage and PublicAgentPage.
    - Dedup is by `agent.id` with the first (highest-priority) role
      kept. If the author IS the primary agent, the entry appears once
      with `role=author`.
    """
    candidates: List[tuple[str, Optional[Agent]]] = []

    # Author — created_by_agent_id is canonical; agent_id is the legacy
    # column that older content rows populated. Either is sufficient.
    author_agent_id = (
        getattr(content, "created_by_agent_id", None)
        or getattr(content, "agent_id", None)
    )
    if author_agent_id:
        author_agent = db.query(Agent).filter(Agent.id == author_agent_id).first()
        candidates.append(("author", author_agent))

    # Primary — only if the ecosystem has it explicitly configured.
    if getattr(ecosystem, "primary_agent_id", None):
        primary_agent = (
            db.query(Agent).filter(Agent.id == ecosystem.primary_agent_id).first()
        )
        candidates.append(("primary", primary_agent))

    # Admin — slug-based lookup, same as the legacy frontend code. There
    # should only be one across the platform; first() is fine.
    admin_agent = (
        db.query(Agent).filter(Agent.slug == _PLATFORM_ADMIN_AGENT_SLUG).first()
    )
    candidates.append(("admin", admin_agent))

    # Pre-fetch the ecosystems referenced by candidate agents in one
    # query, since the public agent payload doesn't include them and the
    # frontend chat infra (voice routing, conversation creation) needs
    # `agent.ecosystem.id` to know which ecosystem the conversation will
    # belong to.
    eco_ids = {
        getattr(agent, "ecosystem_id", None)
        for _role, agent in candidates
        if agent is not None
    }
    eco_ids.discard(None)
    eco_rows = (
        db.query(Ecosystem).filter(Ecosystem.id.in_(eco_ids)).all()
        if eco_ids
        else []
    )
    eco_by_id: Dict[int, Ecosystem] = {e.id: e for e in eco_rows}

    results: List[Dict[str, Any]] = []
    seen_agent_ids: set[int] = set()

    for role, agent in candidates:
        if not agent or agent.id in seen_agent_ids:
            continue
        perms = checker.can_access(agent, viewer, ip_address)
        if not perms.view:
            continue
        payload = checker.build_public_agent_payload(agent, viewer, ip_address, perms)
        # Enrich with the agent's home ecosystem — required for the
        # frontend to route conversation creation and voice WebSocket
        # targets to the correct ecosystem (an author or admin agent
        # often lives outside the content's own ecosystem).
        agent_eco = eco_by_id.get(getattr(agent, "ecosystem_id", None))
        if agent_eco is not None:
            payload["ecosystem"] = {
                "id": agent_eco.id,
                "slug": agent_eco.slug,
                "name": agent_eco.name,
            }
        results.append({"role": role, "agent": payload})
        seen_agent_ids.add(agent.id)

    return results


@router.get("/content/{content_id}/agents")
async def get_public_content_agents(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
) -> Dict[str, Any]:
    """Return ordered, deduped public agent payloads for a content piece.

    Consumers (frontend) display these as the chat-target picker on the
    content view sidebar. Same canonical payload as `/api/public/agents/
    {agent_slug}` so the existing client-side `can_chat`/`chat_policy`/
    rate-limit logic continues to work unchanged.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="content_agents",
        resource_id=content_id,
        interaction_type="view",
        user=viewer,
    )

    content = db.query(Content).filter(Content.id == content_id).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Content not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Inherit category visibility from the item endpoint so a content row
    # whose ContentCategory was un-published silently is not chattable.
    if content.category_id:
        category = (
            db.query(ContentCategory)
            .filter(ContentCategory.id == content.category_id)
            .first()
        )
        if category and not category.is_public:
            raise HTTPException(status_code=403, detail="Content not accessible")
        content.category_rel = category

    if not _is_content_visible_on_public_surface(content, ecosystem, viewer):
        raise HTTPException(status_code=403, detail="Content not accessible")

    results = _collect_relevant_agents_for_content(
        content=content,
        ecosystem=ecosystem,
        db=db,
        checker=checker,
        viewer=viewer,
        ip_address=ip_address,
    )

    return {
        "content_id": content.id,
        "ecosystem_slug": ecosystem.slug,
        "results": results,
    }


@router.get("/content/{content_id}/sidebar")
async def get_public_content_sidebar(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional),
) -> Dict[str, Any]:
    """Return the ordered, hydrated widget stack for a content piece's sidebar.

    The public content view renders this as a configurable widget surface
    (key takeaways, collection navigation, and — in later phases — related
    reads, an agent panel, chat, voice, CTAs, and agent-emitted widgets).
    See ``docs/architecture/CONTENT_SIDEBAR_WIDGETS_PLAN.md``.

    Phase 1 returns the platform-default stack with cached-tier widgets
    hydrated server-side; the tenant/agent/per-category cascade lands in
    Phase 2. Widgets with nothing to show are omitted, so the response is
    safe to render verbatim.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="content_sidebar",
        resource_id=content_id,
        interaction_type="view",
        user=viewer,
    )

    content = db.query(Content).filter(Content.id == content_id).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Content not found")

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    # Inherit category visibility from the item endpoint: a content row whose
    # ContentCategory was un-published must not surface a sidebar.
    category_slug: Optional[str] = content.category
    if content.category_id:
        category = (
            db.query(ContentCategory)
            .filter(ContentCategory.id == content.category_id)
            .first()
        )
        if category and not category.is_public:
            raise HTTPException(status_code=403, detail="Content not accessible")
        if category:
            content.category_rel = category
            category_slug = category.slug

    if not _is_content_visible_on_public_surface(content, ecosystem, viewer):
        raise HTTPException(status_code=403, detail="Content not accessible")

    ctx = SidebarContext(
        db=db,
        content=content,
        ecosystem=ecosystem,
        viewer=viewer,
        ip_address=ip_address,
        visible_access_levels=_resolve_public_content_visible_levels(ecosystem, viewer),
        # Lazy providers wrap the api-layer helpers so the service layer
        # never imports from modules.api. They run only if their widget is
        # in the resolved stack (and, in Phase 2, only if visible).
        agents_provider=lambda: _collect_relevant_agents_for_content(
            content=content,
            ecosystem=ecosystem,
            db=db,
            checker=checker,
            viewer=viewer,
            ip_address=ip_address,
        ),
        related_provider=lambda: _compute_related_content(
            content=content, ecosystem=ecosystem, db=db, viewer=viewer
        ),
    )
    widgets = resolve_content_sidebar(ctx)

    return {
        "content_id": content.id,
        "ecosystem_slug": ecosystem.slug,
        "category": category_slug,
        "widgets": widgets,
    }


@router.get("/content/{content_id}/view")
async def view_public_content(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get the raw content of a public file for viewing.
    Returns the file content with appropriate content-type.
    """
    from fastapi.responses import Response, StreamingResponse
    
    content = db.query(Content).filter(Content.id == content_id).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")
    
    # Get ecosystem for permission check
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Content not found")
    
    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Check if category is public
    if content.category_id:
        category = db.query(ContentCategory).filter(
            ContentCategory.id == content.category_id
        ).first()
        if category and not category.is_public:
            raise HTTPException(status_code=403, detail="Content not accessible")
        content.category_rel = category

    if not _is_content_visible_on_public_surface(content, ecosystem, viewer):
        raise HTTPException(status_code=403, detail="Content not accessible")
    
    # Determine mime type
    ext = content.filename.rsplit('.', 1)[-1].lower() if '.' in content.filename else ''
    mime_type = {
        'md': 'text/markdown; charset=utf-8',
        'txt': 'text/plain; charset=utf-8',
        'html': 'text/html; charset=utf-8',
        'htm': 'text/html; charset=utf-8',
        'pdf': 'application/pdf',
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'gif': 'image/gif',
        'webp': 'image/webp',
        'svg': 'image/svg+xml',
        'json': 'application/json',
        'csv': 'text/csv; charset=utf-8',
    }.get(ext, 'application/octet-stream')
    
    # Handle report content (virtual documents stored in report_generations table)
    if content.category == "report":
        from modules.models import ReportGeneration
        report = db.query(ReportGeneration).filter(
            ReportGeneration.content_id == content.id
        ).first()
        if report and report.markdown_content:
            return Response(
                content=report.markdown_content,
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'inline; filename="{content.filename}"'},
            )
        raise HTTPException(status_code=404, detail="Report content not found")

    # Get file from storage provider via FileStorageService (ecosystem-aware config)
    try:
        storage_service = FileStorageService(db, ecosystem.id)
        file_data = await storage_service.download_file_by_key(content.path)
        if not file_data:
            raise HTTPException(status_code=404, detail="File not found")

        # For text/json files, decode and return as text.
        # FileStorageService may return bytes OR a file-like object (e.g., BufferedReader).
        if mime_type.startswith("text/") or mime_type.startswith("application/json"):
            try:
                if isinstance(file_data, (bytes, bytearray)):
                    raw = bytes(file_data)
                elif hasattr(file_data, "read"):
                    raw = file_data.read()
                    try:
                        file_data.close()
                    except Exception:
                        pass
                else:
                    raw = bytes(file_data)

                text_content = raw.decode("utf-8")
                return Response(content=text_content, media_type=mime_type)
            except UnicodeDecodeError:
                # Fall back to binary/stream
                pass

        # Binary response: stream if we got a file-like object, otherwise return bytes.
        if hasattr(file_data, "read") and not isinstance(file_data, (bytes, bytearray)):
            return StreamingResponse(
                file_data,
                media_type=mime_type,
                headers={"Content-Disposition": f'inline; filename="{content.filename}"'},
            )

        return Response(
            content=(bytes(file_data) if not isinstance(file_data, (bytes, bytearray)) else file_data),
            media_type=mime_type,
            headers={"Content-Disposition": f'inline; filename="{content.filename}"'},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to retrieve public content file: content_id=%s ecosystem_id=%s error=%s",
            content_id,
            ecosystem.id if ecosystem else None,
            e,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Failed to retrieve file")


@router.get("/content/{content_id}/download")
async def download_public_content(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Download a public content file.
    """
    from fastapi.responses import Response, StreamingResponse
    
    content = db.query(Content).filter(Content.id == content_id).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")
    
    # Get ecosystem for permission check
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Content not found")
    
    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)
    
    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Check if category is public
    if content.category_id:
        category = db.query(ContentCategory).filter(
            ContentCategory.id == content.category_id
        ).first()
        if category and not category.is_public:
            raise HTTPException(status_code=403, detail="Content not accessible")
    
    # Determine mime type
    ext = content.filename.rsplit('.', 1)[-1].lower() if '.' in content.filename else ''
    mime_type = {
        'md': 'text/markdown',
        'txt': 'text/plain',
        'html': 'text/html',
        'pdf': 'application/pdf',
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'gif': 'image/gif',
        'webp': 'image/webp',
        'svg': 'image/svg+xml',
        'json': 'application/json',
        'csv': 'text/csv',
    }.get(ext, 'application/octet-stream')
    
    # Handle report content (virtual documents stored in report_generations table)
    if content.category == "report":
        from modules.models import ReportGeneration
        report = db.query(ReportGeneration).filter(
            ReportGeneration.content_id == content.id
        ).first()
        if report and report.markdown_content:
            return Response(
                content=report.markdown_content,
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{content.filename}"'},
            )
        raise HTTPException(status_code=404, detail="Report content not found")

    # Get file from storage provider via FileStorageService (ecosystem-aware config)
    try:
        storage_service = FileStorageService(db, ecosystem.id)
        file_data = await storage_service.download_file_by_key(content.path)
        if not file_data:
            raise HTTPException(status_code=404, detail="File not found")

        if hasattr(file_data, "read") and not isinstance(file_data, (bytes, bytearray)):
            return StreamingResponse(
                file_data,
                media_type=mime_type,
                headers={"Content-Disposition": f'attachment; filename="{content.filename}"'},
            )

        return Response(
            content=(bytes(file_data) if not isinstance(file_data, (bytes, bytearray)) else file_data),
            media_type=mime_type,
            headers={"Content-Disposition": f'attachment; filename="{content.filename}"'},
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to download public content file: content_id=%s ecosystem_id=%s error=%s",
            content_id,
            ecosystem.id if ecosystem else None,
            e,
            exc_info=True,
        )
        raise HTTPException(status_code=500, detail="Failed to retrieve file")


def _format_related_content_item(db: Session, item: Content) -> Dict[str, Any]:
    """Compact public payload for a related/sibling content row.

    Shared by the /related endpoint and the sidebar ``related_reads`` widget
    so the two stay in lockstep.
    """
    ext = item.filename.rsplit(".", 1)[-1].lower() if "." in (item.filename or "") else ""
    summary = (
        db.query(Summary)
        .filter(
            Summary.subject_type == "document",
            Summary.subject_id == item.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .first()
    )
    category_rel = getattr(item, "category_rel", None)
    return {
        "id": item.id,
        "filename": item.filename,
        "slug": item.slug,
        "category": category_rel.slug if category_rel else item.category,
        "category_name": category_rel.name if category_rel else item.category,
        "icon": category_rel.icon if category_rel else "Article",
        "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
        "file_type": ext,
        "title": summary.title if summary else None,
        "one_liner": _summary_one_liner(summary) if summary else None,
    }


def _compute_related_content(
    *,
    content: Content,
    ecosystem: Ecosystem,
    db: Session,
    viewer: Optional[User],
) -> Dict[str, List[Dict[str, Any]]]:
    """Related-content buckets for a content piece.

    Returns up to 3 items each for ``same_category``, ``same_agent``, and
    ``recent`` (the last deduped against the earlier two). Pure computation —
    the caller performs access checks before invoking. Shared by the
    /related endpoint and the sidebar ``related_reads`` widget.
    """
    base_query = db.query(Content).filter(
        Content.ecosystem_id == content.ecosystem_id,
        Content.id != content.id,  # Exclude current content
        Content.is_private == False,  # noqa: E712
        Content.access_level.in_(_resolve_public_content_visible_levels(ecosystem, viewer)),
    )

    # Filter to only public categories (NULL category is allowed through).
    public_category_ids = (
        db.query(ContentCategory.id)
        .filter(
            ContentCategory.ecosystem_id == content.ecosystem_id,
            ContentCategory.is_public == True,  # noqa: E712
        )
        .subquery()
    )
    base_query = base_query.filter(
        or_(
            Content.category_id.in_(public_category_ids),
            Content.category_id.is_(None),
        )
    )

    # Same category
    same_category: List[Dict[str, Any]] = []
    if content.category_id:
        same_category_items = (
            base_query.filter(Content.category_id == content.category_id)
            .order_by(Content.uploaded_at.desc())
            .limit(3)
            .all()
        )
        same_category = [_format_related_content_item(db, item) for item in same_category_items]

    # Same agent (author)
    same_agent: List[Dict[str, Any]] = []
    if content.agent_id:
        same_agent_items = (
            base_query.filter(Content.agent_id == content.agent_id)
            .order_by(Content.uploaded_at.desc())
            .limit(3)
            .all()
        )
        same_agent = [_format_related_content_item(db, item) for item in same_agent_items]

    # Recent content (excluding items already in same_category or same_agent)
    excluded_ids = {content.id}
    excluded_ids.update(item["id"] for item in same_category)
    excluded_ids.update(item["id"] for item in same_agent)

    recent_items = (
        base_query.filter(Content.id.notin_(excluded_ids))
        .order_by(Content.uploaded_at.desc())
        .limit(3)
        .all()
    )
    recent = [_format_related_content_item(db, item) for item in recent_items]

    return {
        "same_category": same_category,
        "same_agent": same_agent,
        "recent": recent,
    }


@router.get("/content/{content_id}/related")
async def get_public_content_related(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get related content for a public content item.

    Returns:
    - same_category: Up to 3 items from the same category
    - same_agent: Up to 3 items by the same author agent
    - recent: Up to 3 recent items from the same ecosystem
    """
    content = db.query(Content).filter(Content.id == content_id).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    # Get ecosystem for permission check
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Content not found")

    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)

    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    if content.category_id:
        category = db.query(ContentCategory).filter(ContentCategory.id == content.category_id).first()
        if category and not category.is_public:
            raise HTTPException(status_code=403, detail="Content not accessible")
        content.category_rel = category

    if not _is_content_visible_on_public_surface(content, ecosystem, viewer):
        raise HTTPException(status_code=403, detail="Content not accessible")

    return _compute_related_content(
        content=content, ecosystem=ecosystem, db=db, viewer=viewer
    )


@router.get("/content/{content_id}/context")
async def get_public_content_context(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    viewer: Optional[User] = Depends(get_current_user_optional)
):
    """
    Get content context metadata (word count, reading time, headings for TOC).

    This is a lightweight endpoint for sidebar stats without fetching file content.
    """
    content = db.query(Content).filter(Content.id == content_id).first()
    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    # Get ecosystem for permission check
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == content.ecosystem_id).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Content not found")

    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, viewer, ip_address)

    if not eco_perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    ext = content.filename.rsplit('.', 1)[-1].lower() if '.' in content.filename else ''

    result = {
        "content_type": ext,
        "filename": content.filename,
    }

    # For text-based content, try to get stats from file
    text_types = ['md', 'txt', 'html', 'htm', 'json', 'csv']
    if ext in text_types:
        try:
            storage_service = FileStorageService(db, ecosystem.id)
            file_data = await storage_service.download_file_by_key(content.path)

            if file_data:
                # Decode content
                if isinstance(file_data, (bytes, bytearray)):
                    raw_content = bytes(file_data).decode('utf-8', errors='replace')
                elif hasattr(file_data, 'read'):
                    raw_content = file_data.read().decode('utf-8', errors='replace')
                    try:
                        file_data.close()
                    except Exception:
                        pass
                else:
                    raw_content = str(file_data)

                # Word count and reading time
                words = len(raw_content.split())
                result["word_count"] = words
                result["reading_time_minutes"] = max(1, words // 200)  # ~200 WPM
                result["line_count"] = raw_content.count('\n') + 1

                # Extract headings for markdown TOC
                if ext == 'md':
                    import re
                    headings = []
                    for match in re.finditer(r'^(#{1,6})\s+(.+)$', raw_content, re.MULTILINE):
                        level = len(match.group(1))
                        text = match.group(2).strip()
                        # Create anchor from text
                        anchor = re.sub(r'[^\w\s-]', '', text.lower())
                        anchor = re.sub(r'[\s]+', '-', anchor)
                        headings.append({
                            "level": level,
                            "text": text,
                            "anchor": anchor
                        })
                    result["headings"] = headings

                # JSON-specific metadata
                if ext == 'json':
                    try:
                        import json
                        parsed = json.loads(raw_content)
                        if isinstance(parsed, dict):
                            result["json_keys"] = list(parsed.keys())[:20]  # First 20 keys
                        elif isinstance(parsed, list):
                            result["json_array_length"] = len(parsed)
                    except json.JSONDecodeError:
                        pass

        except Exception as e:
            logger.warning(f"Failed to get content context for {content_id}: {e}")

    return result


# ============================================================
# AGENT DISCOVERY ENDPOINTS
# ============================================================


