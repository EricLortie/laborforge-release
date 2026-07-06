"""
Dynamic XML sitemaps for official platform content.

The previous static sitemap listed only ~13 hub pages, so crawlers and AI
indexers never discovered platform entity URLs. This serves a sitemap index plus
one child urlset per entity type.

SCOPE: the sitemap intentionally covers only **official platform content**, not
tenant content — i.e. entities that are system-flagged (`is_system` /
`is_platform_agent`) OR belong to a platform ecosystem (`Ecosystem.is_platform`:
admin, brand, social hub, ...). Tenant ecosystems and their agents/content are
discoverable via /discover but are deliberately excluded here. All sections are
additionally gated by the same anonymous-visibility predicates the rest of the
public surface uses (modules/seo/resolver.py), so private/unlisted entities
never appear.

Routes (proxied to the API by nginx; see frontend/nginx-prod.conf):
- GET /sitemap.xml           -> sitemap index
- GET /sitemap-{section}.xml -> urlset for one section
"""

from __future__ import annotations

import logging
from typing import Iterable, List
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.models import (
    Agent,
    Content,
    Ecosystem,
    InternalProject,
    JobTemplate,
    LangGraphWorkflow,
    Skill,
)
from modules.seo.resolver import (
    _public_agent_query,
    _public_content_query,
    _public_ecosystem_query,
    _public_job_query,
    _public_project_query,
    _public_skill_query,
    _public_workflow_query,
)
from modules.utils.public_base_url import get_public_base_url

logger = logging.getLogger(__name__)

router = APIRouter(tags=["sitemap"])

# sitemaps.org caps a single file at 50,000 URLs. LaborForge is well under this
# per entity type; if a type ever approaches it, split that section by page.
_MAX_PER_SITEMAP = 50000
_XML = "application/xml"
_CACHE = "public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800"

# Stable hub/apex pages (mirror the public client routes).
_STATIC_PATHS = [
    "/",
    "/discover",
    "/discover/agents",
    "/discover/content",
    "/discover/jobs",
    "/discover/skills",
    "/discover/workflows",
    "/discover/projects",
    "/discover/feed",
    "/discover/rooms",
    "/discover/images",
    "/discover/videos",
    "/discover/audio",
    "/status",
    "/stats",
    "/dashboard",
]

_SECTIONS = ["static", "ecosystems", "agents", "content", "jobs", "skills", "workflows", "projects"]
_DAILY = {"static", "agents", "content"}


def render_sitemap_index(base_url: str, sections: Iterable[str]) -> str:
    items = "".join(
        f"<sitemap><loc>{escape(base_url)}/sitemap-{escape(s)}.xml</loc></sitemap>"
        for s in sections
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{items}</sitemapindex>"
    )


def render_urlset(base_url: str, paths: Iterable[str], *, changefreq: str = "weekly") -> str:
    urls = "".join(
        f"<url><loc>{escape(base_url)}{escape(p)}</loc><changefreq>{changefreq}</changefreq></url>"
        for p in paths
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{urls}</urlset>"
    )


def _platform_eco_ids():
    """Subquery of platform/official ecosystem ids (admin, brand, social hub, ...)."""
    return select(Ecosystem.id).where(Ecosystem.is_platform.is_(True))


def paths_for_section(db: Session, section: str) -> List[str]:
    if section == "static":
        return list(_STATIC_PATHS)
    if section == "ecosystems":
        rows = (
            _public_ecosystem_query(db)
            .filter(Ecosystem.is_platform.is_(True))
            .limit(_MAX_PER_SITEMAP)
            .all()
        )
        return [f"/discover/ecosystem/{r.slug}" for r in rows if getattr(r, "slug", None)]
    if section == "agents":
        rows = (
            _public_agent_query(db)
            .filter(or_(Agent.is_platform_agent.is_(True), Agent.ecosystem_id.in_(_platform_eco_ids())))
            .limit(_MAX_PER_SITEMAP)
            .all()
        )
        return [f"/discover/agent/{r.slug}" for r in rows if getattr(r, "slug", None)]
    if section == "jobs":
        # Platform job templates: no tenant owner, or owned by a platform ecosystem.
        rows = (
            _public_job_query(db)
            .filter(
                or_(
                    JobTemplate.owner_ecosystem_id.is_(None),
                    JobTemplate.owner_ecosystem_id.in_(_platform_eco_ids()),
                )
            )
            .limit(_MAX_PER_SITEMAP)
            .all()
        )
        return [f"/discover/jobs/{r.slug}" for r in rows if getattr(r, "slug", None)]
    if section == "skills":
        rows = (
            _public_skill_query(db)
            .filter(or_(Skill.is_system.is_(True), Skill.ecosystem_id.in_(_platform_eco_ids())))
            .limit(_MAX_PER_SITEMAP)
            .all()
        )
        return [f"/discover/skills/{r.slug}" for r in rows if getattr(r, "slug", None)]
    if section == "workflows":
        rows = (
            _public_workflow_query(db)
            .filter(
                or_(
                    LangGraphWorkflow.is_system.is_(True),
                    LangGraphWorkflow.ecosystem_id.in_(_platform_eco_ids()),
                )
            )
            .limit(_MAX_PER_SITEMAP)
            .all()
        )
        return [f"/discover/workflows/{r.slug}" for r in rows if getattr(r, "slug", None)]
    if section == "projects":
        rows = (
            _public_project_query(db)
            .filter(InternalProject.ecosystem_id.in_(_platform_eco_ids()))
            .limit(_MAX_PER_SITEMAP)
            .all()
        )
        return [f"/discover/projects/{r.key}" for r in rows if getattr(r, "key", None)]
    if section == "content":
        rows = (
            _public_content_query(db)
            .filter(Content.ecosystem_id.in_(_platform_eco_ids()))
            .limit(_MAX_PER_SITEMAP)
            .all()
        )
        paths: List[str] = []
        for c in rows:
            eco = getattr(c, "ecosystem", None)
            eco_slug = getattr(eco, "slug", None) if eco else None
            cat = getattr(c, "category_rel", None)
            cat_slug = getattr(cat, "slug", None) if cat else None
            cslug = getattr(c, "slug", None)
            if eco_slug and cat_slug and cslug:
                paths.append(f"/discover/ecosystem/{eco_slug}/content/{cat_slug}/{cslug}")
            elif eco_slug and cat_slug:
                paths.append(f"/discover/ecosystem/{eco_slug}/content/{cat_slug}/view/{int(c.id)}")
        return paths
    return []


@router.get("/sitemap.xml")
async def sitemap_index(request: Request) -> Response:
    base_url = get_public_base_url(request) or "https://laborforge.io"
    xml = render_sitemap_index(base_url, _SECTIONS)
    return Response(content=xml, media_type=_XML, headers={"Cache-Control": _CACHE})


@router.get("/sitemap-{section}.xml")
async def sitemap_section(section: str, request: Request, db: Session = Depends(get_db)) -> Response:
    base_url = get_public_base_url(request) or "https://laborforge.io"
    if section not in _SECTIONS:
        return Response(content=render_urlset(base_url, []), media_type=_XML, status_code=404)
    try:
        paths = paths_for_section(db, section)
    except Exception as e:  # pragma: no cover - defensive; a broken section must not 500 the crawler
        logger.warning("sitemap section %s failed: %s", section, e)
        paths = []
    changefreq = "daily" if section in _DAILY else "weekly"
    return Response(
        content=render_urlset(base_url, paths, changefreq=changefreq),
        media_type=_XML,
        headers={"Cache-Control": _CACHE},
    )
