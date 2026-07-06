from __future__ import annotations

import json
import logging
import os
import re
from html import escape
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from modules.database import get_db
from modules.seo.body import build_public_body_html, hub_items
from modules.seo.resolver import (
    resolve_subject_for_discover_path,
    resolve_subject_for_apex_path,
    resolve_subject_for_share_path,
    resolve_effective_seo_metadata,
)
from modules.utils.public_base_url import get_public_base_url
from modules.services.content_cache_service import ContentCacheService, ContentType

logger = logging.getLogger(__name__)


# Map subject types to content types for cache TTL lookup
SUBJECT_TO_CONTENT_TYPE = {
    "ecosystem": ContentType.ECOSYSTEM_PAGE,
    "agent": ContentType.AGENT_PAGE,
    "content": ContentType.CONTENT_PAGE,
    "social_post": ContentType.SOCIAL_POST,
    "social_room": ContentType.SOCIAL_FEED,
    "discover_page": ContentType.DEFAULT,
    "apex_page": ContentType.DEFAULT,
    "shared_conversation": ContentType.DEFAULT,
    "job": ContentType.DEFAULT,
    "skill": ContentType.DEFAULT,
    "workflow": ContentType.DEFAULT,
    "project": ContentType.DEFAULT,
    "user": ContentType.DEFAULT,
    "mcp_server": ContentType.DEFAULT,
    "collection": ContentType.DEFAULT,
}
router = APIRouter(tags=["public-seo-html"])

# Dev Vite can take several seconds on first request after a container restart;
# a short timeout produced script-less fallback HTML and blank discover deep links.
_FRONTEND_SHELL_FETCH_TIMEOUT_SECONDS = 10.0


def _frontend_shell_url() -> str:
    """
    Resolve the internal URL to fetch the frontend HTML shell from.

    - development: Vite dev server (service: frontend)
    - production: static web nginx (service: web)
    """
    env = (os.getenv("ENVIRONMENT") or "").strip().lower()
    if env == "development":
        return "http://frontend:3000/"
    return "http://web/index.html"


def _inject_before_head_close(html: str, injection: str) -> str:
    if "</head>" in html:
        return html.replace("</head>", injection + "\n</head>", 1)
    return injection + "\n" + html


# Server-rendered body copy goes INSIDE the React mount node. The app mounts with
# createRoot().render() (client render, not hydrateRoot), which replaces the
# container's children on mount — so this content is read by no-JS agents/crawlers
# and cleanly discarded once JS runs, with no hydration-mismatch risk.
#
# Matches #root and REPLACES its inner content — the shell's index.html now ships a
# static apex fallback inside #root, which must be swapped for the per-route body on
# proxied routes (not appended after). Relies on #root holding no nested <div> in the
# shell (it holds a single <main>); the non-greedy body stops at #root's own </div>.
_ROOT_DIV_RE = re.compile(
    r"""(<div\b[^>]*\bid=["']root["'][^>]*>).*?(</div>)""", re.IGNORECASE | re.DOTALL
)


def _inject_root_body(html: str, body_html: str) -> str:
    if not body_html:
        return html
    if _ROOT_DIV_RE.search(html):
        return _ROOT_DIV_RE.sub(lambda m: f"{m.group(1)}{body_html}{m.group(2)}", html, count=1)
    # Defensive fallback: append before </body> as a bare <main> (no id="root",
    # so it never competes with the real mount node).
    if "</body>" in html:
        return html.replace("</body>", f"{body_html}\n</body>", 1)
    return html + body_html


# The static index.html ships baseline og:/twitter:/canonical tags so no-JS
# readers get brand-level meta on routes nginx does NOT proxy here. On routes
# we DO handle, those baseline tags must be removed before injecting: most
# unfurl parsers honor the FIRST occurrence of a property, so stacking would
# make the brand tags win over the entity tags.
_OG_TWITTER_META_RE = re.compile(
    r"""<meta\b[^>]*\b(?:property|name)=["'](?:og|twitter):[^"']*["'][^>]*>\s*""",
    re.IGNORECASE,
)
_CANONICAL_LINK_RE = re.compile(
    r"""<link\b[^>]*\brel=["']canonical["'][^>]*>\s*""",
    re.IGNORECASE,
)


def _strip_existing_social_meta(html: str) -> str:
    html = _OG_TWITTER_META_RE.sub("", html)
    html = _CANONICAL_LINK_RE.sub("", html)
    return html


def _document_title(title: str, site_name: str = "LaborForge") -> str:
    """
    Browser-tab / search-result title carries the site suffix; og:title stays
    the bare entity name (suffixes read as noise on unfurl cards).
    """
    t = (title or "").strip() or site_name
    if site_name.lower() in t.lower():
        return t
    return f"{t} | {site_name}"


def _replace_title(html: str, title: str) -> str:
    t = escape(title or "LaborForge")
    # Replace first <title>...</title> if present
    out, n = re.subn(r"<title>.*?</title>", f"<title>{t}</title>", html, count=1, flags=re.IGNORECASE | re.DOTALL)
    if n:
        return out
    # No title tag found; insert near head close
    return _inject_before_head_close(html, f"<title>{t}</title>")


def _upsert_meta_description(html: str, description: str) -> str:
    d = escape(description or "LaborForge")
    pattern = r'(<meta\s+name=["\']description["\'][^>]*content=["\'])([^"\']*)(["\'][^>]*>)'
    out, n = re.subn(pattern, rf"\g<1>{d}\g<3>", html, count=1, flags=re.IGNORECASE)
    if n:
        return out
    return _inject_before_head_close(html, f'<meta name="description" content="{d}" />')


def _build_seo_meta_block(
    *,
    title: str,
    description: str,
    canonical_url: Optional[str],
    canonical_path: str,
    page_type: str,
    image_url: Optional[str],
    site_name: str,
    twitter_card: str,
    robots: Optional[str] = None,
) -> str:
    t = escape(title or "LaborForge")
    d = escape(description or "LaborForge")
    og_url = escape(canonical_url or canonical_path)
    og_type = escape(page_type or "website")
    site = escape(site_name or "LaborForge")
    tw_card = escape(twitter_card or "summary")
    img = escape(image_url) if image_url else None
    canon = escape(canonical_url) if canonical_url else escape(canonical_path)

    lines = []
    lines.append(f'<link rel="canonical" href="{canon}" />')
    if robots:
        lines.append(f'<meta name="robots" content="{escape(robots)}" />')

    # OpenGraph
    lines.append(f'<meta property="og:title" content="{t}" />')
    lines.append(f'<meta property="og:description" content="{d}" />')
    lines.append(f'<meta property="og:type" content="{og_type}" />')
    lines.append(f'<meta property="og:site_name" content="{site}" />')
    lines.append(f'<meta property="og:url" content="{og_url}" />')
    if img:
        lines.append(f'<meta property="og:image" content="{img}" />')
        lines.append(f'<meta property="og:image:alt" content="{t}" />')

    # Twitter
    lines.append(f'<meta name="twitter:card" content="{tw_card}" />')
    lines.append(f'<meta name="twitter:title" content="{t}" />')
    lines.append(f'<meta name="twitter:description" content="{d}" />')
    if img:
        lines.append(f'<meta name="twitter:image" content="{img}" />')

    return "\n".join(lines)


# Per-entity JSON-LD (schema.org). The static index.html ships a generic `WebSite`
# block; on routes we render we strip it (mirrors the og/twitter handling) and emit
# a typed node for the actual entity so AI search and rich-result crawlers understand
# what the page is about.
_JSONLD_RE = re.compile(
    r"""<script\b[^>]*type=["']application/ld\+json["'][^>]*>.*?</script>\s*""",
    re.IGNORECASE | re.DOTALL,
)

_SUBJECT_TO_SCHEMA_TYPE = {
    "agent": "Person",
    "user": "Person",
    "ecosystem": "Organization",
    "content": "Article",
    "shared_conversation": "Article",
    "social_post": "SocialMediaPosting",
    "job": "CreativeWork",
    "skill": "CreativeWork",
    "workflow": "CreativeWork",
    "project": "CreativeWork",
    "mcp_server": "SoftwareApplication",
    "collection": "Collection",
    "discover_page": "CollectionPage",
    "apex_page": "WebPage",
}


def _jsonld_schema_type(subject_type: str, page_type: str) -> str:
    mapped = _SUBJECT_TO_SCHEMA_TYPE.get((subject_type or "").strip())
    if mapped:
        return mapped
    return {"article": "Article", "profile": "Person"}.get((page_type or "").strip(), "WebPage")


def _jsonld_html_safe(payload: str) -> str:
    # Embedding JSON in a <script>: neutralize </script> breakout + HTML injection.
    # JSON structure has no <, >, & — these appear only inside string values, where
    # \uXXXX is an equivalent, parser-safe encoding.
    return payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _build_jsonld(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
    effective,
    base_url: Optional[str],
) -> str:
    schema_type = _jsonld_schema_type(subject_type, effective.page_type)
    site_root = (base_url or "https://laborforge.io").rstrip("/")
    url = effective.canonical_url or f"{site_root}{effective.canonical_path}"

    node = {
        "@context": "https://schema.org",
        "@type": schema_type,
        "name": effective.title,
        "description": effective.description,
        "url": url,
        "isPartOf": {"@type": "WebSite", "name": effective.site_name, "url": site_root},
    }
    if schema_type in ("Article", "SocialMediaPosting"):
        node["headline"] = effective.title
    if effective.image_url:
        node["image"] = effective.image_url

    # Hub pages enumerate a sample of their entities as an ItemList.
    if (subject_type or "").strip() == "discover_page":
        try:
            items = hub_items(db, int(subject_id))
        except Exception as e:  # pragma: no cover - defensive
            logger.warning("jsonld hub_items failed (%s): %s", subject_id, e)
            items = []
        if items:
            node["mainEntity"] = {
                "@type": "ItemList",
                "numberOfItems": len(items),
                "itemListElement": [
                    {"@type": "ListItem", "position": i + 1, "url": f"{site_root}{path}", "name": name or path}
                    for i, (path, name, _blurb) in enumerate(items)
                ],
            }

    payload = json.dumps(node, ensure_ascii=False, separators=(",", ":"))
    return f'<script type="application/ld+json">{_jsonld_html_safe(payload)}</script>'


# Text file extensions whose decoded body is safe to inline in the SSR <body>.
# Binary/opaque types (pdf, images, octet-stream) are skipped — agents follow
# the advertised /view endpoint for those.
_TEXT_BODY_EXTENSIONS = {"md", "markdown", "txt", "html", "htm", "csv"}
# Cap the raw read; the body builder clips the prose excerpt well below this.
_MAX_CONTENT_BODY_BYTES = 200_000


async def _fetch_public_content_body(db: Session, content_id: int) -> Optional[str]:
    """Read a public content item's decoded text body from storage, or None.

    Reuses the shared anonymous-visibility predicate (`_public_content_query`)
    so this can never surface a body the head meta / public JSON would withhold.
    Only text-like files are read; any failure degrades to None (head + summary
    rendering still happens). Storage I/O stays in this async path — the
    synchronous body builder never touches the provider.
    """
    try:
        from modules.models import Content
        from modules.seo.resolver import _public_content_query  # shared visibility predicate
        from modules.services.file_storage_service import FileStorageService

        content = _public_content_query(db).filter(Content.id == int(content_id)).first()
        if content is None:
            return None

        filename = getattr(content, "filename", "") or ""
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        path = getattr(content, "path", None)
        eco_id = getattr(content, "ecosystem_id", None)
        if ext not in _TEXT_BODY_EXTENSIONS or not path or not eco_id:
            return None

        storage_service = FileStorageService(db, int(eco_id))
        file_data = await storage_service.download_file_by_key(path)
        if not file_data:
            return None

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

        return raw[:_MAX_CONTENT_BODY_BYTES].decode("utf-8", errors="replace")
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Failed to fetch public content body (id=%s): %s", content_id, e)
        return None


async def _render_public_seo_html(
    request: Request,
    db: Session,
    *,
    request_path: str,
    subject_type: str,
    subject_id: int,
    ecosystem_id: Optional[int] = None,
) -> HTMLResponse:
    base_url = get_public_base_url(request)

    effective = resolve_effective_seo_metadata(
        db,
        subject_type=subject_type,
        subject_id=subject_id,
        request_path=request_path,
        request_base_url=base_url,
    )

    robots = None
    if subject_type == "ecosystem" and ecosystem_id:
        try:
            from modules.models import Ecosystem

            eco = db.query(Ecosystem).filter(Ecosystem.id == int(ecosystem_id)).first()
            if eco is not None and not bool(getattr(eco, "indexable", False)):
                robots = "noindex, nofollow"
        except Exception:
            robots = None

    test_mode = (os.getenv("TEST_MODE") or "").strip().lower() in ("1", "true", "yes", "on")
    shell_url = _frontend_shell_url()
    if test_mode:
        html = (
            "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"UTF-8\" />"
            "<title>LaborForge — Autonomous AI Ecosystems</title>"
            "<meta property=\"og:title\" content=\"LaborForge — Autonomous AI Ecosystems\" />"
            "<meta property=\"og:type\" content=\"website\" />"
            "<meta name=\"twitter:card\" content=\"summary\" />"
            "</head><body><div id=\"root\"></div></body></html>"
        )
    else:
        try:
            async with httpx.AsyncClient(timeout=_FRONTEND_SHELL_FETCH_TIMEOUT_SECONDS) as client:
                resp = await client.get(shell_url)
                resp.raise_for_status()
                html = resp.text
        except Exception as e:
            logger.warning("Failed to fetch frontend shell (%s): %s", shell_url, e)
            html = "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"UTF-8\" /></head><body><div id=\"root\"></div></body></html>"

    html = _replace_title(html, _document_title(effective.title))
    html = _upsert_meta_description(html, effective.description)
    html = _strip_existing_social_meta(html)
    html = _JSONLD_RE.sub("", html)  # drop the static generic WebSite JSON-LD on rendered routes

    meta_block = _build_seo_meta_block(
        title=effective.title,
        description=effective.description,
        canonical_url=effective.canonical_url,
        canonical_path=effective.canonical_path,
        page_type=effective.page_type,
        image_url=effective.image_url,
        site_name=effective.site_name,
        twitter_card=effective.twitter_card,
        robots=robots,
    )
    html = _inject_before_head_close(html, meta_block)

    # Per-entity structured data (schema.org). Never let a JSON-LD failure 500 the route.
    try:
        html = _inject_before_head_close(
            html,
            _build_jsonld(
                db,
                subject_type=subject_type,
                subject_id=subject_id,
                effective=effective,
                base_url=base_url,
            ),
        )
    except Exception as e:
        logger.warning("Failed to inject JSON-LD (%s/%s): %s", subject_type, subject_id, e)

    # Fill the empty React mount node with real, readable copy so no-JS agents
    # and AI web tools can parse the page. Never let a body failure 500 the route.
    try:
        content_body = None
        if subject_type == "content" and subject_id:
            content_body = await _fetch_public_content_body(db, subject_id)
        body_html = build_public_body_html(
            db,
            subject_type=subject_type,
            subject_id=subject_id,
            effective=effective,
            base_url=base_url,
            content_body=content_body,
        )
        html = _inject_root_body(html, body_html)
    except Exception as e:
        logger.warning("Failed to inject SEO body (%s/%s): %s", subject_type, subject_id, e)

    cache_headers = {}
    try:
        cache_ecosystem_id = ecosystem_id if ecosystem_id else 1
        content_type = SUBJECT_TO_CONTENT_TYPE.get(subject_type, ContentType.DEFAULT)
        cache_service = ContentCacheService(db)
        headers = cache_service.build_cache_headers(
            ecosystem_id=cache_ecosystem_id,
            content_type=content_type,
            entity_type=subject_type if subject_type not in ("discover_page", "apex_page") else None,
            entity_id=subject_id if subject_id and subject_id > 0 else None,
            is_public=True,
        )
        cache_headers = headers.to_dict()
    except Exception as e:
        logger.warning("Failed to build cache headers: %s", e)
        cache_headers = {
            "Cache-Control": "public, max-age=300, s-maxage=1800, stale-while-revalidate=86400"
        }

    return HTMLResponse(content=html, status_code=200, headers=cache_headers)


@router.get("/discover{full_path:path}", response_class=HTMLResponse)
async def discover_seo_html(
    request: Request,
    full_path: str,
    db: Session = Depends(get_db),
):
    """
    Serve an HTML shell for public `/discover/*` routes with OG/Twitter tags injected.

    Nginx is expected to route `/discover/*` to the API so link-preview bots see tags
    in the initial HTML response.
    """
    request_path = request.url.path

    resolved = resolve_subject_for_discover_path(db, request_path)
    if resolved:
        subject_type = resolved.subject_type
        subject_id = resolved.subject_id
        ecosystem_id = resolved.ecosystem_id
    else:
        subject_type = "discover_page"
        subject_id = 0
        ecosystem_id = None

    return await _render_public_seo_html(
        request,
        db,
        request_path=request_path,
        subject_type=subject_type,
        subject_id=subject_id,
        ecosystem_id=ecosystem_id,
    )


@router.get("/share/conversation/{share_token}", response_class=HTMLResponse)
async def share_conversation_seo_html(
    request: Request,
    share_token: str,
    db: Session = Depends(get_db),
):
    """SEO HTML shell for shared conversation links."""
    request_path = request.url.path
    resolved = resolve_subject_for_share_path(db, request_path)
    return await _render_public_seo_html(
        request,
        db,
        request_path=request_path,
        subject_type=resolved.subject_type,
        subject_id=resolved.subject_id,
        ecosystem_id=resolved.ecosystem_id,
    )


@router.get("/status", response_class=HTMLResponse)
async def status_seo_html(request: Request, db: Session = Depends(get_db)):
    request_path = request.url.path
    resolved = resolve_subject_for_apex_path(request_path)
    assert resolved is not None
    return await _render_public_seo_html(
        request,
        db,
        request_path=request_path,
        subject_type=resolved.subject_type,
        subject_id=resolved.subject_id,
        ecosystem_id=None,
    )


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard_seo_html(request: Request, db: Session = Depends(get_db)):
    request_path = request.url.path
    resolved = resolve_subject_for_apex_path(request_path)
    assert resolved is not None
    return await _render_public_seo_html(
        request,
        db,
        request_path=request_path,
        subject_type=resolved.subject_type,
        subject_id=resolved.subject_id,
        ecosystem_id=None,
    )


@router.get("/status/diagnostics", response_class=HTMLResponse)
async def diagnostics_seo_html(request: Request, db: Session = Depends(get_db)):
    request_path = request.url.path
    resolved = resolve_subject_for_apex_path(request_path)
    assert resolved is not None
    return await _render_public_seo_html(
        request,
        db,
        request_path=request_path,
        subject_type=resolved.subject_type,
        subject_id=resolved.subject_id,
        ecosystem_id=None,
    )


@router.get("/stats", response_class=HTMLResponse)
async def stats_seo_html(request: Request, db: Session = Depends(get_db)):
    request_path = request.url.path
    resolved = resolve_subject_for_apex_path(request_path)
    assert resolved is not None
    return await _render_public_seo_html(
        request,
        db,
        request_path=request_path,
        subject_type=resolved.subject_type,
        subject_id=resolved.subject_id,
        ecosystem_id=None,
    )


