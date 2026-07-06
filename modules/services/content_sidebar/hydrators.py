"""Server-side hydrators for cached-tier sidebar widgets.

A hydrator takes a :class:`SidebarContext` and returns the widget's public
``data`` payload, or ``None`` when there is nothing worth showing (the
resolver then drops the widget). Hydrators must be cheap reads — never LLM
inference — per the cost contract in the plan doc.

These functions live in the service layer and must not import from
``modules.api`` (keeps the dependency direction api -> services). Anything
the endpoint already computed (e.g. the viewer's visible access levels) is
passed in via the context.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from modules.models import Content, ContentCollection, Summary

if TYPE_CHECKING:  # avoid a runtime import cycle with resolver
    from modules.services.content_sidebar.resolver import SidebarContext

logger = logging.getLogger(__name__)

# Summary rows in these statuses are not surfaced publicly. Matches the
# filter used by the existing /content/{id}/related endpoint.
_NON_PUBLIC_SUMMARY_STATUSES = ("draft", "archived")


def _published_summary_for_content(db, content_id: int) -> Optional[Summary]:
    """Return the public document Summary for a content id, or None."""
    return (
        db.query(Summary)
        .filter(
            Summary.subject_type == "document",
            Summary.subject_id == content_id,
            Summary.status.notin_(_NON_PUBLIC_SUMMARY_STATUSES),
        )
        .first()
    )


def _content_display_title(db, content: Content) -> str:
    """Best human title for a content row: published summary title, else a
    cleaned filename."""
    summary = _published_summary_for_content(db, content.id)
    if summary and summary.title:
        return summary.title
    filename = content.filename or ""
    # Drop a trailing extension for display (e.g. "report.md" -> "report").
    if "." in filename:
        return filename.rsplit(".", 1)[0]
    return filename or f"Untitled #{content.id}"


def hydrate_key_takeaways(
    ctx: "SidebarContext", config: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Key takeaways from the content's published Summary.

    Surfaces the already-computed ``key_points`` / ``tags`` / ``sentiment`` /
    ``category`` that the summarizer produced at publish time — currently
    unused on the content view. Returns None when there is no published
    summary or it carries neither points nor tags.

    Payload shape::

        {
          "title": str,
          "key_points": [str, ...],
          "tags": [str, ...],
          "sentiment": str,
          "category": str | None,
        }
    """
    summary = _published_summary_for_content(ctx.db, ctx.content.id)
    if summary is None:
        return None

    key_points: List[str] = [str(p) for p in (summary.key_points or []) if str(p).strip()]
    tags: List[str] = [str(t) for t in (summary.tags or []) if str(t).strip()]

    # Nothing scannable to show -> let the resolver drop the widget.
    if not key_points and not tags:
        return None

    return {
        "title": summary.title,
        "key_points": key_points,
        "tags": tags,
        "sentiment": summary.sentiment,
        "category": summary.category,
    }


def _format_sibling(db, item: Content) -> Dict[str, Any]:
    return {
        "id": item.id,
        "slug": item.slug,
        "title": _content_display_title(db, item),
        "position": item.collection_position,
    }


def hydrate_collection_nav(
    ctx: "SidebarContext", config: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Prev/next navigation + reading position within a published collection.

    Returns None when the content is not in a collection, the collection
    isn't published, or it has no public siblings to navigate between.

    Payload shape::

        {
          "collection": {"id", "slug", "title", "collection_type"},
          "position": int,   # 1-based index of this item among public siblings
          "total": int,
          "prev": {"id", "slug", "title", "position"} | None,
          "next": {"id", "slug", "title", "position"} | None,
        }
    """
    collection_id = getattr(ctx.content, "collection_id", None)
    if not collection_id:
        return None

    collection = (
        ctx.db.query(ContentCollection)
        .filter(ContentCollection.id == collection_id)
        .first()
    )
    if collection is None or collection.status != "published":
        return None

    # Public-visible siblings in reading order. Postgres sorts NULLs last for
    # ASC, so items without an explicit position fall to the end; id is the
    # stable tiebreaker.
    siblings: List[Content] = (
        ctx.db.query(Content)
        .filter(
            Content.collection_id == collection_id,
            Content.is_private.is_(False),
            Content.access_level.in_(ctx.visible_access_levels),
        )
        .order_by(Content.collection_position.asc(), Content.id.asc())
        .all()
    )

    # Need at least the current item plus one neighbor to be worth showing.
    if len(siblings) < 2:
        return None

    try:
        idx = next(i for i, s in enumerate(siblings) if s.id == ctx.content.id)
    except StopIteration:
        # Current item filtered out of its own collection (e.g. access) —
        # nothing coherent to render.
        return None

    prev_item = siblings[idx - 1] if idx > 0 else None
    next_item = siblings[idx + 1] if idx < len(siblings) - 1 else None

    return {
        "collection": {
            "id": collection.id,
            "slug": collection.slug,
            "title": collection.title,
            "collection_type": collection.collection_type,
        },
        "position": idx + 1,
        "total": len(siblings),
        "prev": _format_sibling(ctx.db, prev_item) if prev_item else None,
        "next": _format_sibling(ctx.db, next_item) if next_item else None,
    }


def hydrate_agent_panel(
    ctx: "SidebarContext", config: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """Visible roster of agents a visitor can chat with about this content.

    Surfaces the same server-ranked agents as the picker
    (``/content/{id}/agents``) but as a glanceable panel — making the
    multi-agent availability legible instead of buried in a dropdown. The
    ranked list is supplied by ``ctx.agents_provider`` (the endpoint wraps
    the api-layer ``_collect_relevant_agents_for_content`` helper). Returns
    None when no provider is wired or no agents are accessible.

    Optional ``config['max']`` caps the roster; absent = show all ranked.

    Payload shape::

        {"agents": [{"role", "id", "slug", "name", "display_name",
                     "avatar_url", "can_chat", "chat_policy", "ecosystem"}]}
    """
    if ctx.agents_provider is None:
        return None
    ranked = ctx.agents_provider() or []

    agents: List[Dict[str, Any]] = []
    for entry in ranked:
        payload = entry.get("agent") or {}
        if payload.get("id") is None:
            continue
        agents.append(
            {
                "role": entry.get("role"),
                "id": payload.get("id"),
                "slug": payload.get("slug"),
                "name": payload.get("name"),
                "display_name": payload.get("display_name"),
                "avatar_url": payload.get("avatar_url"),
                "can_chat": payload.get("can_chat"),
                "chat_policy": payload.get("chat_policy"),
                "ecosystem": payload.get("ecosystem"),
            }
        )

    max_agents = config.get("max")
    if isinstance(max_agents, int) and max_agents > 0:
        agents = agents[:max_agents]

    if not agents:
        return None
    return {"agents": agents}


def hydrate_related_reads(
    ctx: "SidebarContext", config: Dict[str, Any]
) -> Optional[Dict[str, Any]]:
    """A flat, deduped list of related reads in priority order.

    Reuses the same buckets as ``/content/{id}/related`` (same_category >
    same_agent > recent) via ``ctx.related_provider`` (the endpoint wraps
    the api-layer ``_compute_related_content`` helper), flattens them into a
    single ranked list, dedupes by id, and caps at ``config['count']``.
    Returns None when no provider is wired or nothing relates.

    Payload shape::

        {"scope": str | None,
         "items": [{"id", "slug", "title", "one_liner", "category",
                    "category_name", "icon", "file_type"}]}
    """
    if ctx.related_provider is None:
        return None
    buckets = ctx.related_provider() or {}

    ordered: List[Dict[str, Any]] = []
    seen: set = set()
    for bucket in ("same_category", "same_agent", "recent"):
        for item in buckets.get(bucket) or []:
            item_id = item.get("id")
            if item_id is None or item_id in seen:
                continue
            seen.add(item_id)
            ordered.append(
                {
                    "id": item_id,
                    "slug": item.get("slug"),
                    "title": item.get("title"),
                    "one_liner": item.get("one_liner"),
                    "category": item.get("category"),
                    "category_name": item.get("category_name"),
                    "icon": item.get("icon"),
                    "file_type": item.get("file_type"),
                }
            )

    count = config.get("count")
    if isinstance(count, int) and count > 0:
        ordered = ordered[:count]

    if not ordered:
        return None
    return {"scope": config.get("scope"), "items": ordered}
