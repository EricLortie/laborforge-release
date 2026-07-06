"""Deduplicate cross-ecosystem copies in the public content directory.

The same document is often published into many listed ecosystems (weekly
reports, platform digests, etc.). The discover listing used to return one row
per ``Content`` record and the frontend collapsed duplicates after
offset/limit — so page sizes were unpredictable (24 fetched rows might become
8 cards). Pagination and totals are computed on deduped documents instead.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import String, and_, cast, desc, func
from sqlalchemy.orm import Query, Session

from modules.models import Content, ContentCategory, Ecosystem, Summary


def content_dedupe_key_expr():
    """Cross-ecosystem copies share slug+filename; titles differ per ecosystem row."""
    composite = func.concat(
        func.coalesce(Content.slug, ""),
        "|",
        Content.filename,
    )
    return func.coalesce(
        func.nullif(func.nullif(composite, ""), "|"),
        func.concat("id:", cast(Content.id, String)),
    )


def python_content_dedupe_key(
    content: Content,
    *,
    title: Optional[str] = None,
) -> str:
    del title  # titles are ecosystem-local; slug+filename identify the document
    key = f"{content.slug or ''}|{content.filename}"
    if not key or key == "|":
        return f"id:{content.id}"
    return key


def join_published_summary_for_dedupe(query: Query) -> Query:
    """Summary is already joined on discover content queries."""
    return query


def _sort_orders(sort_by: str):
    content_date = func.coalesce(Content.publication_date, Content.uploaded_at)
    if sort_by == "alphabetical":
        return [Content.filename.asc()], [Content.filename.asc()]
    if sort_by == "featured":
        per_group = [desc(Content.is_featured), desc(content_date)]
        global_order = [desc(Content.is_featured), desc(content_date)]
        return per_group, global_order
    per_group = [desc(content_date)]
    global_order = [desc(content_date)]
    return per_group, global_order


def _subquery_global_order(distinct_ids, sort_by: str):
    if sort_by == "alphabetical":
        return [distinct_ids.c.content_filename.asc()]
    if sort_by == "featured":
        return [
            distinct_ids.c.content_is_featured.desc(),
            distinct_ids.c.content_date.desc(),
        ]
    return [distinct_ids.c.content_date.desc()]


def paginate_deduped_discover_content(
    query: Query,
    db: Session,
    *,
    sort_by: str,
    skip: int,
    limit: int,
) -> Tuple[int, List[Tuple[Content, Ecosystem, ContentCategory]], Dict[str, List[Dict[str, Any]]]]:
    """Return deduped total, page rows, and shared-ecosystem map for the page."""
    dedupe_key = content_dedupe_key_expr()
    content_date = func.coalesce(Content.publication_date, Content.uploaded_at)
    per_group_order, global_order = _sort_orders(sort_by)

    dedupe_query = join_published_summary_for_dedupe(query)

    total = int(
        dedupe_query.with_entities(func.count(func.distinct(dedupe_key))).scalar() or 0
    )

    distinct_ids = (
        dedupe_query.with_entities(
            Content.id.label("content_id"),
            content_date.label("content_date"),
            Content.filename.label("content_filename"),
            Content.is_featured.label("content_is_featured"),
            dedupe_key.label("dedupe_key"),
        )
        .order_by(dedupe_key, *per_group_order)
        .distinct(dedupe_key)
    ).subquery()

    page_rows = (
        db.query(distinct_ids.c.content_id, distinct_ids.c.dedupe_key)
        .order_by(*_subquery_global_order(distinct_ids, sort_by))
        .offset(skip)
        .limit(limit)
        .all()
    )

    if not page_rows:
        return total, [], {}

    content_ids = [int(row.content_id) for row in page_rows]
    page_dedupe_keys = [row.dedupe_key for row in page_rows]
    id_order = {cid: idx for idx, cid in enumerate(content_ids)}

    full_rows_raw = dedupe_query.filter(Content.id.in_(content_ids)).all()
    seen_ids: set[int] = set()
    full_rows: List[Tuple[Content, Ecosystem, ContentCategory]] = []
    for row in full_rows_raw:
        cid = row[0].id
        if cid in seen_ids:
            continue
        seen_ids.add(cid)
        full_rows.append(row)
    full_rows.sort(key=lambda row: id_order.get(row[0].id, 10_000))

    shared = fetch_shared_ecosystems_by_dedupe_key(dedupe_query, page_dedupe_keys)
    return total, full_rows, shared


def fetch_shared_ecosystems_by_dedupe_key(
    dedupe_query: Query,
    dedupe_keys: Sequence[str],
) -> Dict[str, List[Dict[str, Any]]]:
    if not dedupe_keys:
        return {}

    dedupe_key = content_dedupe_key_expr()
    rows = (
        dedupe_query.with_entities(dedupe_key, Ecosystem.slug, Ecosystem.name)
        .filter(dedupe_key.in_(list(dedupe_keys)))
        .all()
    )

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    seen: Dict[str, set] = {}
    for key, slug, name in rows:
        if not key:
            continue
        bucket = grouped.setdefault(key, [])
        slug_key = slug or ""
        if slug_key in seen.setdefault(key, set()):
            continue
        seen[key].add(slug_key)
        bucket.append({"slug": slug, "name": name})
    return grouped
