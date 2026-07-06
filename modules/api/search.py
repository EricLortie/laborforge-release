"""Global (spotlight) search facade.

A single ``GET /api/search`` endpoint that fans out across several existing
search sources and returns one normalized, pre-grouped result envelope:

* **Keyword entities** — reuses the field declarations and OR-of-ILIKE builder
  from :mod:`modules.api.discover_search`, and the auth-aware query builders
  from :mod:`modules.api.discover` (``build_accessible_ecosystems_query`` /
  ``build_accessible_agents_query``). v1 covers the four entity types that the
  canonical :func:`create_resource_reference` can deep-link: ecosystem, agent,
  content, workflow.
* **Navigation** — "go to module" jumps from
  :mod:`modules.api.search_nav_index`.
* **Semantic** — additive tier (``TieredSearchAggregator``). Stubbed off in v1;
  the envelope already carries the ``degraded`` contract so the frontend behaves
  identically once it is enabled.

Design notes:
* Auth-aware via the *optional* deps (works for anonymous discover and
  authenticated workspace alike). Tenant isolation is enforced per source.
* Each source is wrapped so a failure degrades that group rather than 500-ing
  the whole request.
* Single SQLAlchemy ``Session`` is used synchronously (no cross-thread sharing).
"""
from __future__ import annotations

import logging
import time
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.api.dependencies import get_current_user_optional, get_request_ecosystem_id
from modules.api.discover import (
    build_accessible_agents_query,
    build_accessible_ecosystems_query,
)
from modules.api.discover_search import SEARCH_FIELDS, build_discovery_search
from modules.api.search_nav_index import search_nav
from modules.models import (
    Agent,
    Content,
    Ecosystem,
    InternalProject,
    JobTemplate,
    LangGraphWorkflow,
    Skill,
    User,
    UserEcosystemMembership,
)
from modules.utils.resource_reference import create_resource_reference
from modules.vector_search import VectorSearchService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/search", tags=["search"])

# Weight tier -> base score. Mirrors discover_search's A/B/C tiers.
_TIER_BASE = {"A": 0.9, "B": 0.6, "C": 0.4}

# Display group label per keyword entity type, and the fixed render order.
_GROUP_LABEL = {
    "agent": "Agents",
    "content": "Content",
    "workflow": "Workflows",
    "skill": "Skills",
    "job": "Jobs",
    "project": "Projects",
    "ecosystem": "Ecosystems",
}
_GROUP_ORDER = [
    "Navigation", "Agents", "Content", "Workflows",
    "Skills", "Jobs", "Projects", "Ecosystems", "Semantic",
]

# Tenant-scoped entity types: gated by ecosystem context + a per-type visibility
# split for members vs non-members. (Ecosystem and agent use the auth-aware
# discover builders instead; semantic is a separate tier.)
_TENANT_ENTITIES = ["content", "workflow", "skill", "job", "project"]


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------
class _CamelModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


class SearchItem(_CamelModel):
    type: str
    id: object
    title: str
    snippet: Optional[str] = None
    url: str
    group: str
    source: str  # keyword | nav | semantic
    score: float = 0.0


class SearchGroup(_CamelModel):
    group: str
    items: List[SearchItem]


class SearchEnvelope(_CamelModel):
    query: str
    groups: List[SearchGroup] = Field(default_factory=list)
    total: int = 0
    degraded: bool = False  # semantic tier down — NOT "no results"
    degradation_reason: Optional[str] = None
    took_ms: float = 0.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _membership(db: Session, user: Optional[User], ecosystem_id: Optional[int]):
    """Return ``(is_member, role)`` for the viewer in the context ecosystem.

    Superusers are treated as admin members of every ecosystem. Anonymous users
    and non-members get ``(False, None)`` — the fail-closed default that
    restricts tenant-scoped entity results to public visibility.
    """
    if user is not None and getattr(user, "is_superuser", False):
        return True, "admin"
    if user is None or ecosystem_id is None:
        return False, None
    m = (
        db.query(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.user_id == user.id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if m:
        return True, getattr(m, "role", None)
    return False, None


def _score_row(term_lower: str, row, entity: str) -> float:
    """Score a row using the same fields/weights discover_search declares."""
    best = 0.0
    for col, tier in SEARCH_FIELDS.get(entity, []):
        value = getattr(row, col.key, None)
        if not value or not isinstance(value, str):
            continue
        vl = value.lower()
        base = _TIER_BASE.get(tier, 0.4)
        if vl == term_lower:
            score = base + 0.1
        elif vl.startswith(term_lower):
            score = base + 0.05
        elif term_lower in vl:
            score = base
        else:
            continue
        best = max(best, min(score, 1.0))
    return round(best, 4)


def _title_for(entity: str, row) -> str:
    if entity == "content":
        return row.filename or f"Content #{row.id}"
    if entity == "job":
        return getattr(row, "display_name", None) or getattr(row, "slug", None) or f"Job #{row.id}"
    if entity == "project":
        return getattr(row, "name", None) or getattr(row, "key", None) or f"Project #{row.id}"
    return getattr(row, "name", None) or f"{entity.title()} #{row.id}"


def _snippet_for(entity: str, row) -> Optional[str]:
    text = None
    if entity == "agent":
        text = getattr(row, "public_description", None)
    elif entity in ("ecosystem", "workflow", "skill", "job", "project"):
        text = getattr(row, "description", None)
    if text and len(text) > 160:
        return text[:160].rstrip() + "…"
    return text


def _url_for(entity: str, row, db: Session, context_slug: Optional[str]) -> Optional[str]:
    """Full navigable path.

    Ecosystems link by their own slug. Discovery-catalog types (skill/job/project)
    resolve to absolute global ``/discover/...`` paths via the canonical linker and
    are returned verbatim. The remaining tenant types (agent/content/workflow) link
    under the context ecosystem slug.
    """
    if entity == "ecosystem":
        return f"/ecosystem/{row.slug}" if row.slug else None
    ref = create_resource_reference(entity, row.id, db, ecosystem_slug=context_slug or "")
    if ref is None:
        return None
    url_path = ref.url_path or ""
    if url_path.startswith("/"):
        # Absolute/global path (e.g. /discover/...) — not ecosystem-scoped.
        return url_path
    if not context_slug:
        return None
    return f"/ecosystem/{context_slug}/{url_path}" if url_path else f"/ecosystem/{context_slug}"


def _tenant_base_query(db: Session, entity: str, ecosystem_id: int, is_member: bool, user: Optional[User]):
    """Ecosystem-scoped, visibility-gated base query for a tenant entity.

    Members (and superusers) see the ecosystem's full set; non-members see only the
    public subset. Returns ``None`` to skip the entity entirely (fail-closed) when a
    type has no public-visibility column and the viewer is not a member.
    """
    viewer_id = user.id if user else None
    if entity == "content":
        q = db.query(Content).filter(Content.ecosystem_id == ecosystem_id)
        if not is_member:
            q = q.filter(Content.access_level.in_(["public", "authenticated"]))
        return q
    if entity == "workflow":
        if not is_member:
            return None  # no public-visibility column -> hidden from non-members
        return db.query(LangGraphWorkflow).filter(LangGraphWorkflow.ecosystem_id == ecosystem_id)
    if entity == "skill":
        # Skills are a platform catalog: public/system skills are visible in every
        # ecosystem; a member additionally sees the context ecosystem's own skills.
        q = db.query(Skill).filter(
            Skill.is_active.is_(True),
            Skill.is_published.is_(True),
            Skill.listed.is_(True),
        )
        global_catalog = Skill.visibility.in_(["public", "system"])
        if is_member:
            own = and_(Skill.ecosystem_id == ecosystem_id, Skill.visibility == "ecosystem")
            q = q.filter(or_(global_catalog, own))
        else:
            q = q.filter(global_catalog)
        return q
    if entity == "job":
        # Jobs are a platform catalog too (most have no owner ecosystem). system/public
        # jobs are globally available; members also see the context ecosystem's own
        # ecosystem-scoped jobs. Restricted visibilities (e.g. platform_only) are
        # excluded by the allowlist (fail-closed).
        q = db.query(JobTemplate).filter(JobTemplate.is_published.is_(True))
        global_catalog = JobTemplate.visibility.in_(["system", "public"])
        if is_member:
            own = and_(
                JobTemplate.owner_ecosystem_id == ecosystem_id,
                JobTemplate.visibility.in_(["ecosystem_only", "ecosystem"]),
            )
            q = q.filter(or_(global_catalog, own))
        else:
            q = q.filter(global_catalog)
        return q
    if entity == "project":
        q = db.query(InternalProject).filter(
            InternalProject.ecosystem_id == ecosystem_id,
            InternalProject.is_archived.is_(False),
        )
        if is_member:
            # Members see public/ecosystem projects plus their own private ones.
            q = q.filter(or_(
                InternalProject.visibility.in_(["public", "ecosystem"]),
                InternalProject.created_by_user_id == viewer_id,
            ))
        else:
            q = q.filter(InternalProject.visibility == "public")
        return q
    return None


def _rows_to_items(entity: str, rows, term_lower: str, db: Session, context_slug: Optional[str]):
    items = []
    for row in rows:
        url = _url_for(entity, row, db, context_slug)
        if not url:
            continue
        items.append(SearchItem(
            type=entity,
            id=row.id,
            title=_title_for(entity, row),
            snippet=_snippet_for(entity, row),
            url=url,
            group=_GROUP_LABEL[entity],
            source="keyword",
            score=_score_row(term_lower, row, entity),
        ))
    items.sort(key=lambda it: it.score, reverse=True)
    return items


def _search_keyword(
    db: Session,
    *,
    ecosystem_id: Optional[int],
    context_slug: Optional[str],
    user: Optional[User],
    is_member: bool,
    term: str,
    limit: int,
    requested: Optional[set],
) -> List[SearchGroup]:
    term_lower = term.lower()
    groups: List[SearchGroup] = []

    def want(entity: str) -> bool:
        return requested is None or entity in requested

    # Ecosystems — auth-aware builder handles anon/member/superuser visibility.
    if want("ecosystem"):
        try:
            q = build_accessible_ecosystems_query(db, user)
            flt = build_discovery_search("ecosystem", term)
            if flt is not None:
                q = q.filter(flt)
            rows = q.limit(limit * 4).all()
            items = _rows_to_items("ecosystem", rows, term_lower, db, context_slug)
            if items:
                groups.append(SearchGroup(group="Ecosystems", items=items[:limit]))
        except Exception:
            logger.exception("search: ecosystem keyword source failed")

    # Agents — auth-aware builder, scoped to the context ecosystem when present.
    if want("agent"):
        try:
            q = build_accessible_agents_query(db, user, ecosystem_id)
            flt = build_discovery_search("agent", term)
            if flt is not None:
                q = q.filter(flt)
            rows = q.limit(limit * 4).all()
            items = _rows_to_items("agent", rows, term_lower, db, context_slug)
            if items:
                groups.append(SearchGroup(group="Agents", items=items[:limit]))
        except Exception:
            logger.exception("search: agent keyword source failed")

    # Tenant-scoped types: require an ecosystem context; members see the full set,
    # non-members only the public subset (fail-closed when a type has no public flag).
    for entity in _TENANT_ENTITIES:
        if not want(entity) or ecosystem_id is None:
            continue
        try:
            q = _tenant_base_query(db, entity, ecosystem_id, is_member, user)
            if q is None:
                continue
            flt = build_discovery_search(entity, term)
            if flt is not None:
                q = q.filter(flt)
            rows = q.limit(limit * 4).all()
            items = _rows_to_items(entity, rows, term_lower, db, context_slug)
            if items:
                groups.append(SearchGroup(group=_GROUP_LABEL[entity], items=items[:limit]))
        except Exception:
            logger.exception("search: %s keyword source failed", entity)

    return groups


def _search_semantic(
    db: Session,
    ecosystem_id: Optional[int],
    context_slug: Optional[str],
    term: str,
    limit: int,
    requested: Optional[set],
):
    """Agent-less ecosystem semantic search over document/content chunks.

    ``VectorSearchService(db, ecosystem_id).search()`` with no agent principal IS
    the ecosystem-tier semantic search — it embeds the query, resolves the
    ecosystem's collections, and reports ``degraded`` when embeddings are down.

    Returns ``(content_items, degraded, reason)``. Only chunks that map back to a
    ``Content`` row (via ``Content.vector_document_id``) are surfaced, as linkable
    Content results; unmappable chunks (e.g. conversation-sourced) are skipped in
    this pass. Contributes solely to the Content group, so it is skipped when a
    ``types`` restriction excludes content.
    """
    if ecosystem_id is None or context_slug is None:
        return [], False, None
    if requested is not None and "content" not in requested:
        return [], False, None

    try:
        resp = VectorSearchService(db, ecosystem_id).search(term, top_k=limit * 2)
    except Exception:
        logger.exception("search: semantic tier failed")
        return [], True, "semantic search error"

    doc_ids = {r.document_id for r in resp.results if r.document_id}
    content_by_doc = {}
    if doc_ids:
        for c in db.query(Content).filter(Content.vector_document_id.in_(doc_ids)).all():
            content_by_doc[c.vector_document_id] = c

    items: List[SearchItem] = []
    seen: set = set()
    for r in resp.results:
        content = content_by_doc.get(r.document_id)
        if content is None or content.id in seen:
            continue
        seen.add(content.id)
        snippet = (r.content or "").strip()
        if len(snippet) > 160:
            snippet = snippet[:160].rstrip() + "…"
        url = _url_for("content", content, db, context_slug)
        if not url:
            continue
        items.append(SearchItem(
            type="content",
            id=content.id,
            title=content.filename or f"Content #{content.id}",
            snippet=snippet or None,
            url=url,
            group="Content",
            source="semantic",
            score=round(float(r.similarity_score or 0.0), 4),
        ))

    reason = "; ".join(resp.errors) if resp.errors else None
    return items, bool(resp.degraded), reason


def _merge_semantic_into_content(groups: List[SearchGroup], sem_items: List[SearchItem], limit: int) -> None:
    """Fuse semantic content hits into the keyword Content group.

    Dedups by content id (a keyword hit for the same content wins, keeping its
    title-match score); semantic-only hits fill the remainder. The combined group
    is re-sorted by score and capped at ``limit``. This gives semantic recall —
    finding content by meaning the keyword pass missed — without duplicating rows.
    """
    if not sem_items:
        return
    content_group = next((g for g in groups if g.group == "Content"), None)
    if content_group is None:
        content_group = SearchGroup(group="Content", items=[])
        groups.append(content_group)
    existing_ids = {it.id for it in content_group.items}
    for it in sem_items:
        if it.id in existing_ids:
            continue
        existing_ids.add(it.id)
        content_group.items.append(it)
    content_group.items.sort(key=lambda it: it.score, reverse=True)
    content_group.items[:] = content_group.items[:limit]


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------
@router.get("", response_model=SearchEnvelope)
async def global_search(
    q: str = Query(..., min_length=1, max_length=256, description="Search query"),
    types: Optional[List[str]] = Query(None, description="Restrict to these result groups"),
    limit: int = Query(8, ge=1, le=25, description="Max results per group"),
    scope: str = Query("workspace", pattern="^(workspace|discover)$"),
    db: Session = Depends(get_db),
    ecosystem_id: Optional[int] = Depends(get_request_ecosystem_id),
    current_user: Optional[User] = Depends(get_current_user_optional),
) -> SearchEnvelope:
    """Spotlight search across content/entities and navigation."""
    started = time.perf_counter()
    term = q.strip()
    if not term:
        return SearchEnvelope(query=q, groups=[], total=0)

    requested = {t.strip().lower() for t in types if t.strip()} if types else None

    # Resolve the context ecosystem slug once (avoids N+1 slug lookups).
    context_slug: Optional[str] = None
    if ecosystem_id is not None:
        eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
        context_slug = eco.slug if eco else None

    is_member, role = _membership(db, current_user, ecosystem_id)
    is_superuser = bool(current_user and getattr(current_user, "is_superuser", False))
    is_admin = is_superuser or role == "admin"

    groups: List[SearchGroup] = []

    # (b) Navigation — pure in-memory; filtered if a `types` restriction excludes it.
    if requested is None or "nav" in requested:
        nav = search_nav(
            term, slug=context_slug, is_admin=is_admin,
            is_superuser=is_superuser, scope=scope, limit=limit,
        )
        if nav:
            groups.append(SearchGroup(group="Navigation", items=[SearchItem(**n) for n in nav]))

    # (a) Keyword entities.
    groups.extend(_search_keyword(
        db, ecosystem_id=ecosystem_id, context_slug=context_slug, user=current_user,
        is_member=is_member, term=term, limit=limit, requested=requested,
    ))

    # (c) Semantic tier (additive) — fused into the Content group, degrades safely.
    sem_items, degraded, degradation_reason = _search_semantic(
        db, ecosystem_id, context_slug, term, limit, requested,
    )
    _merge_semantic_into_content(groups, sem_items, limit)

    # Fixed group order for stable rendering.
    groups.sort(key=lambda g: _GROUP_ORDER.index(g.group) if g.group in _GROUP_ORDER else 99)
    total = sum(len(g.items) for g in groups)

    return SearchEnvelope(
        query=term,
        groups=groups,
        total=total,
        degraded=degraded,
        degradation_reason=degradation_reason,
        took_ms=round((time.perf_counter() - started) * 1000, 2),
    )
