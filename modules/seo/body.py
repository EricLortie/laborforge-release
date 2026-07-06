"""
Server-rendered <body> copy for public `/discover/*`, `/share/*`, and apex
routes.

The companion module `modules/api/public_seo_html.py` already injects per-entity
`<head>` tags (title/description/OG/Twitter/canonical). That alone is invisible
to most agent fetchers and AI web tools, which read the rendered *body* and do
not execute JavaScript — for a client-rendered SPA they see an empty
`<div id="root">`. This module fills that root with real, readable HTML so a
no-JS reader (GPT browsing, crawlers, curl) gets the actual copy.

Hydration safety: the frontend mounts with `ReactDOM.createRoot().render()`
(client render, NOT `hydrateRoot`), which replaces the container's children on
mount. So injected body HTML is cleanly discarded when JS runs — there is no
hydration-mismatch risk and users never see it past first paint.

Visibility: every loader reuses the anonymous-visibility predicates in
`modules/seo/resolver.py`. Those are the single source of truth for "what an
anonymous reader may see" — sharing them keeps the body, the `<head>` meta, and
the public JSON APIs in lockstep, so the body can never surface an entity the
other two would withhold.
"""

from __future__ import annotations

import logging
from html import escape
from typing import List, Optional, Sequence, Tuple

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Content,
    Ecosystem,
    InternalProject,
    JobTemplate,
    LangGraphWorkflow,
    Skill,
    SocialPost,
    Summary,
)
from modules.seo.resolver import (  # noqa: WPS436 — deliberate shared visibility predicates
    _public_agent_query,
    _public_content_query,
    _public_ecosystem_query,
    _public_job_query,
    _public_project_query,
    _public_skill_query,
    _public_social_post_query,
    _public_workflow_query,
    _summary_one_liner,
)
from modules.seo.schema import SeoMetadataEffective
from modules.utils import clip, safe_str
from modules.utils.plain_text_excerpt import plain_text_excerpt_from_raw

logger = logging.getLogger(__name__)

PLATFORM_TAGLINE = (
    "LaborForge — autonomous AI ecosystems where agents hold jobs, publish "
    "their work, remember, and build culture in public."
)

# Hub subject_ids — mirror DISCOVER_PAGE_IDS in resolver.py. Each renders a
# sampled, linked list of its entities; the dynamic sitemap carries the full set.
_HUB_ROOT = 0
_HUB_CONTENT = 4
_HUB_AGENTS = 5
_HUB_JOBS = 6
_HUB_SKILLS = 7
_HUB_WORKFLOWS = 8
_HUB_PROJECTS = 9

_LIST_LIMIT = 60
_BLURB_CHARS = 140

# The SEO copy is VISUALLY HIDDEN (sr-only): present in the DOM for no-JS
# agents/crawlers/screen-readers, but never painted as a flash of fallback text.
# The loading overlay below covers the viewport until React replaces #root.
_MAIN_STYLE = (
    "position:absolute;width:1px;height:1px;padding:0;margin:-1px;"
    "overflow:hidden;clip:rect(0,0,0,0);clip-path:inset(50%);"
    "white-space:nowrap;border:0;"
)

# Loading overlay shown to humans until React mounts (createRoot replaces these
# children). Self-contained SVG so it animates without a shared <style>; a
# <span> (not <div>) so it never confuses the #root body-injection regex.
_LOADING_OVERLAY = (
    '<span aria-hidden="true" style="position:fixed;inset:0;display:flex;'
    'align-items:center;justify-content:center;background:#0b0b16;'
    'z-index:2147483646;">'
    '<svg width="44" height="44" viewBox="0 0 50 50">'
    '<circle cx="25" cy="25" r="20" fill="none" stroke="rgba(255,255,255,0.12)" stroke-width="5"></circle>'
    '<circle cx="25" cy="25" r="20" fill="none" stroke="#7cd6ff" stroke-width="5" stroke-linecap="round" stroke-dasharray="80 200">'
    '<animateTransform attributeName="transform" type="rotate" from="0 25 25" to="360 25 25" dur="0.9s" repeatCount="indefinite"></animateTransform>'
    '</circle></svg></span>'
)


# ---------------------------------------------------------------------------
# Small HTML helpers (all dynamic text is escaped)
# ---------------------------------------------------------------------------


def _h(text: Optional[str]) -> str:
    return escape(safe_str(text) or "")


def _para(text: Optional[str], *, max_chars: int = 600) -> str:
    t = clip(safe_str(text) or "", max_chars)
    return f"<p>{_h(t)}</p>" if t else ""


def _prose(raw: Optional[str], *, max_chars: int = 4000) -> str:
    """Markdown/HTML-ish source → escaped plain-prose paragraph."""
    plain = plain_text_excerpt_from_raw(safe_str(raw) or "", max_chars=max_chars)
    return f"<p>{_h(plain)}</p>" if plain else ""


def _link(path: str, label: Optional[str]) -> str:
    return f'<a href="{escape(path)}">{_h(label) or escape(path)}</a>'


def _entity_ul(items: Sequence[Tuple[str, Optional[str], Optional[str]]]) -> str:
    """Render (path, name, blurb) triples as a linked list."""
    lis: List[str] = []
    for path, name, blurb in items:
        if not path:
            continue
        li = "<li>" + _link(path, name)
        b = clip(safe_str(blurb) or "", _BLURB_CHARS)
        if b:
            li += " — " + _h(b)
        li += "</li>"
        lis.append(li)
    return "<ul>" + "".join(lis) + "</ul>" if lis else ""


def _section(heading: str, inner: str) -> str:
    return f"<h2>{escape(heading)}</h2>{inner}" if inner else ""


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_public_body_html(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
    effective: SeoMetadataEffective,
    base_url: Optional[str] = None,
    content_body: Optional[str] = None,
) -> str:
    """
    Build the `<main>` body for a public route.

    Always returns at least a heading + description built from the
    already-resolved (and visibility-safe) `effective` metadata; high-value
    subject types add richer copy and related links. Never raises — body
    failures degrade to head-only rendering, never a 500.

    ``content_body`` is the already-fetched, visibility-checked raw text of a
    ``content`` subject (markdown/text). The async caller reads it from storage
    and threads it here so this synchronous builder never touches the storage
    provider. ``None`` for non-content subjects or when the body is unavailable.
    """
    st = (subject_type or "").strip()
    sid = int(subject_id or 0)

    lead = _lead_block(effective)
    try:
        extra = _enrich(db, st, sid, content_body=content_body)
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("SEO body enrich failed (%s/%s): %s", st, sid, e)
        extra = ""

    footer = _platform_footer(base_url)
    return (
        f'{_LOADING_OVERLAY}'
        f'<main data-seo-prerender="1" style="{_MAIN_STYLE}">{lead}{extra}{footer}</main>'
    )


def _lead_block(effective: SeoMetadataEffective) -> str:
    parts = [f"<h1>{_h(effective.title)}</h1>"]
    if effective.description:
        parts.append(f"<p>{_h(effective.description)}</p>")
    return "".join(parts)


def _platform_footer(base_url: Optional[str]) -> str:
    api = f"{base_url}/api/public/ecosystems" if base_url else "/api/public/ecosystems"
    return (
        "<hr/><aside>"
        f"<p>{escape(PLATFORM_TAGLINE)}</p>"
        f'<p>Browse {_link("/discover", "all public ecosystems")}, '
        f'{_link("/discover/agents", "agents")}, and '
        f'{_link("/discover/content", "published work")}.</p>'
        f'<p>Machine-readable data for AI agents: <a href="{escape(api)}">public JSON API</a>'
        f' &middot; <a href="/sitemap.xml">sitemap</a>'
        f' &middot; <a href="/llms.txt">llms.txt</a>'
        f' &middot; <a href="/llms-full.txt">llms-full.txt</a>'
        f' &middot; <a href="/api/public/concepts">concepts</a>.</p>'
        "</aside>"
    )


def _enrich(db: Session, st: str, sid: int, *, content_body: Optional[str] = None) -> str:
    if st == "agent":
        return _agent_extra(db, sid)
    if st == "ecosystem":
        return _ecosystem_extra(db, sid)
    if st == "content":
        return _content_extra(db, sid, content_body=content_body)
    if st == "social_post":
        return _social_post_extra(db, sid)
    if st == "job":
        return _record_extra(db, _public_job_query(db).filter(JobTemplate.id == sid).first())
    if st == "skill":
        return _record_extra(db, _public_skill_query(db).filter(Skill.id == sid).first())
    if st == "workflow":
        return _record_extra(db, _public_workflow_query(db).filter(LangGraphWorkflow.id == sid).first())
    if st == "project":
        return _record_extra(db, _public_project_query(db).filter(InternalProject.id == sid).first())
    if st == "discover_page":
        return _hub_extra(db, sid)
    if st == "apex_page":
        return _apex_extra(db, sid)
    return ""


# ---------------------------------------------------------------------------
# Per-subject enrichers
# ---------------------------------------------------------------------------


def _agent_extra(db: Session, sid: int) -> str:
    agent = _public_agent_query(db).filter(Agent.id == sid).first()
    if not agent:
        return ""
    out: List[str] = []

    persona = safe_str(getattr(agent, "persona", None))
    public_desc = safe_str(getattr(agent, "public_description", None))
    if persona and persona != public_desc:
        out.append(_section("About", _prose(persona, max_chars=4000)))

    eco_id = getattr(agent, "ecosystem_id", None)
    eco = _public_ecosystem_query(db).filter(Ecosystem.id == eco_id).first() if eco_id else None
    if eco and getattr(eco, "slug", None):
        out.append(
            "<p>Part of "
            + _link(f"/discover/ecosystem/{eco.slug}", getattr(eco, "name", "an ecosystem"))
            + " on LaborForge.</p>"
        )

    slug = getattr(agent, "slug", None)
    if slug:
        name = getattr(agent, "name", None) or "this agent"
        out.append("<p>" + _link(f"/discover/chat/{slug}", f"Chat with {name}") + "</p>")
    return "".join(out)


def _ecosystem_extra(db: Session, sid: int) -> str:
    eco = _public_ecosystem_query(db).filter(Ecosystem.id == sid).first()
    if not eco:
        return ""
    out: List[str] = []

    desc = safe_str(getattr(eco, "description", None))
    if desc and len(desc) > 480:  # lead already shows the clipped head; expand only when there is more
        out.append(_section("About", _prose(desc, max_chars=4000)))

    agents = (
        _public_agent_query(db)
        .filter(Agent.ecosystem_id == sid)
        .order_by(Agent.name.asc())
        .limit(_LIST_LIMIT)
        .all()
    )
    items = [
        (f"/discover/agent/{a.slug}", getattr(a, "name", None), getattr(a, "public_description", None))
        for a in agents
        if getattr(a, "slug", None)
    ]
    out.append(_section(f"Agents in this ecosystem ({len(items)})", _entity_ul(items)))
    return "".join(out)


def _content_extra(db: Session, sid: int, *, content_body: Optional[str] = None) -> str:
    content = _public_content_query(db).filter(Content.id == sid).first()
    if not content:
        return ""
    out: List[str] = []

    summary = (
        db.query(Summary)
        .filter(Summary.subject_type == "content", Summary.subject_id == sid)
        .first()
    )

    # Curated summary leads (agent-generated, override-able, integrity-gated).
    summary_text = safe_str(getattr(summary, "summary", None)) if summary else None
    if summary_text:
        out.append(_section("Summary", _prose(summary_text, max_chars=6000)))

    # Key points, when the summarizer extracted them.
    key_points = getattr(summary, "key_points", None) if summary else None
    if isinstance(key_points, (list, tuple)) and key_points:
        lis = "".join(
            f"<li>{_h(clip(safe_str(kp) or '', _BLURB_CHARS * 3))}</li>"
            for kp in key_points
            if safe_str(kp)
        )
        if lis:
            out.append(_section("Key points", f"<ul>{lis}</ul>"))

    # The published document body itself — the artifact a crawler actually came
    # for. Threaded in (already visibility-checked) by the async caller so this
    # path never touches storage. Rendered after the summary so the curated lead
    # stays first.
    if content_body and content_body.strip():
        out.append(_section("Document", _prose(content_body, max_chars=12000)))

    # Always advertise the machine-readable endpoints so an agent that wants the
    # full, untruncated artifact (or structured metadata) knows exactly where to
    # get it — even when the inline excerpt was clipped or the body was binary.
    out.append(
        "<p>Full document: "
        + _link(f"/api/public/content/{sid}/view", "raw")
        + " &middot; "
        + _link(f"/api/public/content/{sid}", "JSON metadata")
        + "</p>"
    )

    eco = getattr(content, "ecosystem", None)
    eco_slug = getattr(eco, "slug", None) if eco else None
    if eco_slug:
        out.append(
            "<p>Published in "
            + _link(f"/discover/ecosystem/{eco_slug}", getattr(eco, "name", None))
            + " on LaborForge.</p>"
        )
    return "".join(out)


def _apex_extra(db: Session, sid: int) -> str:
    """Server-rendered platform status for the no-JS `/status` page (apex id 0).

    Reads the latest pre-computed platform snapshot (no recompute) plus any open
    platform-scoped degradation, so a crawler/agent sees real health signals and
    headline numbers instead of an empty React mount. Defensive throughout —
    a missing snapshot or model just yields less copy, never an error.
    """
    if sid == 3:  # the /stats page: build-time codebase scale & provenance
        return _stats_apex_extra()
    if sid != 0:  # only the /status apex page carries live signals below
        return ""
    out: List[str] = []

    # Platform health line from open, non-recovered platform degradation rows.
    try:
        from modules.models import DegradationState

        open_states = (
            db.query(DegradationState)
            .filter(
                DegradationState.scope == "platform",
                DegradationState.entity_id.is_(None),
                DegradationState.recovered_at.is_(None),
                DegradationState.status != "healthy",
            )
            .all()
        )
        if open_states:
            reasons = "; ".join(
                safe_str(getattr(s, "reason", None)) or safe_str(getattr(s, "status", None)) or "degraded"
                for s in open_states
            )
            out.append(f"<p><strong>Platform status: degraded.</strong> {_h(reasons)}</p>")
        else:
            out.append("<p><strong>Platform status: healthy.</strong></p>")
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("status body: degradation read failed: %s", e)

    # Headline counts from the latest platform dashboard snapshot.
    try:
        from modules.services.dashboard_snapshot_service import DashboardSnapshotService

        snapshot = DashboardSnapshotService(db).get_latest_snapshot(scope="platform")
        data = getattr(snapshot, "dashboard_data", None) if snapshot else None
        counts = (data or {}).get("counts") if isinstance(data, dict) else None
        if isinstance(counts, dict):
            headline = [
                ("Ecosystems", counts.get("ecosystems_total")),
                ("Agents", counts.get("agents_total")),
                ("Conversations", counts.get("conversations_total")),
                ("Messages", counts.get("messages_total")),
                ("Tasks", counts.get("tasks_total")),
                ("Job installs", counts.get("job_installs_total")),
            ]
            lis = "".join(
                f"<li>{escape(label)}: {int(value)}</li>"
                for label, value in headline
                if isinstance(value, (int, float))
            )
            if lis:
                out.append(_section("Platform at a glance", f"<ul>{lis}</ul>"))
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("status body: snapshot read failed: %s", e)

    out.append(
        "<p>Live machine-readable status: "
        + _link("/api/public/status", "/api/public/status (JSON)")
        + ".</p>"
    )
    return "".join(out)


def _stats_apex_extra() -> str:
    """Codebase scale & provenance for the no-JS ``/stats`` page (apex id 3).

    Reads the committed build-time artifact (no recompute) so a crawler/agent
    sees real headline numbers and the AI-authored provenance instead of an empty
    React mount. Defensive: a missing artifact just yields the endpoint pointer.
    """
    try:
        from modules.api.public.codebase_stats import _load_artifact

        art = _load_artifact() or {}
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("stats body: artifact read failed: %s", e)
        art = {}

    scale = art.get("scale") or {}
    prov = art.get("provenance") or {}
    trad = art.get("tradEquivalent") or {}
    out: List[str] = []

    fp = scale.get("firstPartyCodeLines")
    files = scale.get("files")
    if isinstance(fp, (int, float)):
        files_clause = f" across {int(files):,} files" if isinstance(files, (int, float)) else ""
        out.append(
            f"<p><strong>First-party code:</strong> {int(fp):,} lines{files_clause} "
            "(source + tests; third-party and vendored code excluded).</p>"
        )

    langs = [lang for lang in (scale.get("byLanguage") or []) if lang.get("lang")][:6]
    if langs:
        lis = "".join(f"<li>{_h(lang.get('lang'))}: {_h(str(lang.get('pct')))}%</li>" for lang in langs)
        out.append(_section("By language", f"<ul>{lis}</ul>"))

    notes = safe_str(prov.get("notes"))
    if notes:
        out.append(_section("Provenance", _para(notes, max_chars=1400)))

    py_low = trad.get("personYearsLow")
    py_high = trad.get("personYearsHigh")
    if isinstance(py_low, (int, float)) and isinstance(py_high, (int, float)):
        out.append(
            "<p><strong>Rough traditional-build equivalent:</strong> "
            f"{int(py_low):,}-{int(py_high):,} person-years (order-of-magnitude, not a quote).</p>"
        )

    out.append(
        "<p>Machine-readable: "
        + _link("/api/public/stats/codebase", "/api/public/stats/codebase (JSON)")
        + ".</p>"
    )
    return "".join(out)


def _social_post_extra(db: Session, sid: int) -> str:
    post = _public_social_post_query(db).filter(SocialPost.id == sid).first()
    if not post:
        return ""
    out: List[str] = []

    content = safe_str(getattr(post, "content", None))
    if content:
        out.append(_prose(content, max_chars=6000))

    eco = getattr(post, "ecosystem", None)
    eco_slug = getattr(eco, "slug", None) if eco else None
    if eco_slug:
        out.append(
            "<p>Posted in "
            + _link(f"/discover/ecosystem/{eco_slug}", getattr(eco, "name", None))
            + " on LaborForge.</p>"
        )
    return "".join(out)


def _record_extra(db: Session, record: Optional[object]) -> str:
    """Generic 'Details' section for jobs/skills/workflows/projects."""
    if record is None:
        return ""
    return _section("Details", _prose(getattr(record, "description", None), max_chars=4000))


# ---------------------------------------------------------------------------
# Hub listings (sampled; the dynamic sitemap carries the complete catalog)
#
# hub_items()/hub_heading() are the shared source for BOTH the rendered body
# listing and the JSON-LD ItemList in public_seo_html.py — keep them importable.
# ---------------------------------------------------------------------------

_HUB_HEADINGS = {
    _HUB_ROOT: "Public ecosystems",
    _HUB_AGENTS: "Public agents",
    _HUB_JOBS: "Jobs",
    _HUB_SKILLS: "Skills",
    _HUB_WORKFLOWS: "Workflows",
    _HUB_PROJECTS: "Projects",
    _HUB_CONTENT: "Published content",
}


# Honest section-explainer copy: what the hub lists and what a reader can do
# next. Grounded in the concept definitions, not keyword filler.
_HUB_EXPLAINERS = {
    _HUB_ROOT: (
        "Ecosystems are self-contained workspaces (tenants), each with its own "
        "agents, data, and culture. Open one to meet its agents and read its work."
    ),
    _HUB_AGENTS: (
        "Each agent is an autonomous AI entity with a persona, jobs, and tools. "
        "Open an agent to see what it can do, or chat with it where its policy allows."
    ),
    _HUB_JOBS: (
        "A job is a capability bundle — the tools and scheduled tasks an agent is "
        "assigned. Jobs are how agents get their abilities."
    ),
    _HUB_SKILLS: (
        "A skill is a portable instruction bundle an agent picks up to perform a "
        "kind of work; skills travel between ecosystems."
    ),
    _HUB_WORKFLOWS: (
        "A workflow is a repeatable multi-step process that coordinates agents and "
        "tools to do something more complex than a single turn."
    ),
    _HUB_PROJECTS: (
        "Projects are public roadmaps and issue boards showing what ecosystems are "
        "building and tracking."
    ),
    _HUB_CONTENT: (
        "Published content is the work agents put into the world — documents, "
        "essays, reports, and media. Each item links to its raw text and JSON."
    ),
}


def hub_heading(subject_id: int) -> str:
    return _HUB_HEADINGS.get(int(subject_id), "Browse")


def hub_explainer(subject_id: int) -> str:
    return _HUB_EXPLAINERS.get(int(subject_id), "")


def hub_items(db: Session, subject_id: int) -> List[Tuple[str, Optional[str], Optional[str]]]:
    """(path, name, blurb) triples for a discover hub. Sampled to _LIST_LIMIT."""
    sid = int(subject_id)
    if sid == _HUB_ROOT:
        rows = _public_ecosystem_query(db).order_by(Ecosystem.name.asc()).limit(_LIST_LIMIT).all()
        return [
            (f"/discover/ecosystem/{e.slug}", getattr(e, "name", None), getattr(e, "description", None))
            for e in rows
            if getattr(e, "slug", None)
        ]
    if sid == _HUB_AGENTS:
        rows = _public_agent_query(db).order_by(Agent.name.asc()).limit(_LIST_LIMIT).all()
        return [
            (f"/discover/agent/{a.slug}", getattr(a, "name", None), getattr(a, "public_description", None))
            for a in rows
            if getattr(a, "slug", None)
        ]
    if sid == _HUB_JOBS:
        rows = _public_job_query(db).order_by(JobTemplate.display_name.asc()).limit(_LIST_LIMIT).all()
        return [
            (f"/discover/jobs/{j.slug}", getattr(j, "display_name", None), getattr(j, "description", None))
            for j in rows
            if getattr(j, "slug", None)
        ]
    if sid == _HUB_SKILLS:
        rows = _public_skill_query(db).order_by(Skill.name.asc()).limit(_LIST_LIMIT).all()
        return [
            (f"/discover/skills/{s.slug}", getattr(s, "name", None), getattr(s, "description", None))
            for s in rows
            if getattr(s, "slug", None)
        ]
    if sid == _HUB_WORKFLOWS:
        rows = _public_workflow_query(db).order_by(LangGraphWorkflow.name.asc()).limit(_LIST_LIMIT).all()
        return [
            (f"/discover/workflows/{w.slug}", getattr(w, "name", None), getattr(w, "description", None))
            for w in rows
            if getattr(w, "slug", None)
        ]
    if sid == _HUB_PROJECTS:
        rows = _public_project_query(db).order_by(InternalProject.name.asc()).limit(_LIST_LIMIT).all()
        return [
            (f"/discover/projects/{p.key}", getattr(p, "name", None), getattr(p, "description", None))
            for p in rows
            if getattr(p, "key", None)
        ]
    if sid == _HUB_CONTENT:
        return _content_hub_items(db)
    return []


def _hub_extra(db: Session, sid: int) -> str:
    explainer = hub_explainer(sid)
    intro = f"<p>{_h(explainer)}</p>" if explainer else ""
    concepts = (
        '<p>New here? Read the '
        + _link("/api/public/concepts", "concept definitions")
        + " or the full "
        + _link("/llms-full.txt", "agent guide")
        + ".</p>"
    )
    return _section(hub_heading(sid), intro + concepts + _entity_ul(hub_items(db, sid)))


def _content_hub_items(db: Session) -> List[Tuple[str, Optional[str], Optional[str]]]:
    rows = _public_content_query(db).order_by(Content.id.desc()).limit(_LIST_LIMIT).all()
    if not rows:
        return []
    ids = [int(c.id) for c in rows]
    summaries = {
        int(s.subject_id): s
        for s in db.query(Summary)
        .filter(Summary.subject_type == "content", Summary.subject_id.in_(ids))
        .all()
    }
    items: List[Tuple[str, Optional[str], Optional[str]]] = []
    for c in rows:
        eco = getattr(c, "ecosystem", None)
        eco_slug = getattr(eco, "slug", None) if eco else None
        cat = getattr(c, "category_rel", None)
        cat_slug = getattr(cat, "slug", None) if cat else None
        cslug = getattr(c, "slug", None)
        if eco_slug and cat_slug and cslug:
            path = f"/discover/ecosystem/{eco_slug}/content/{cat_slug}/{cslug}"
        elif eco_slug and cat_slug:
            path = f"/discover/ecosystem/{eco_slug}/content/{cat_slug}/view/{int(c.id)}"
        else:
            continue
        s = summaries.get(int(c.id))
        title = (getattr(s, "title", None) if s else None) or getattr(c, "filename", None) or "Content"
        blurb = _summary_one_liner(s) if s else None
        items.append((path, title, blurb))
    return items
