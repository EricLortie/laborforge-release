from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional, Tuple

from sqlalchemy import or_
from sqlalchemy.orm import Session

from modules.models import (
    SeoMetadata,
    Ecosystem,
    Agent,
    Content,
    ContentCategory,
    ContentCollection,
    SocialPost,
    SocialRoom,
    Summary,
    JobTemplate,
    Skill,
    LangGraphWorkflow,
    InternalProject,
    User,
    Conversation,
    MCPServerInstance,
    MCPServerDefinition,
)
from modules.seo.schema import SeoMetadataEffective, SeoPageType
from modules.utils import safe_str, clip, safe_image_url
from modules.utils.public_base_url import get_public_base_url


def _summary_one_liner(summary: Summary) -> Optional[str]:
    """
    Derive a short, deterministic one-liner from Summary, matching public.py behavior.
    """
    try:
        direct = getattr(summary, "one_liner", None)
        if isinstance(direct, str) and direct.strip():
            return direct.strip()
    except Exception:
        pass

    try:
        ext = getattr(summary, "extended_data", None) or {}
        if isinstance(ext, dict):
            val = ext.get("one_liner")
            if isinstance(val, str) and val.strip():
                return val.strip()
    except Exception:
        pass

    text = (getattr(summary, "summary", None) or "").strip()
    if not text:
        return None
    first_line = text.splitlines()[0].strip()
    candidate = first_line
    if "." in first_line:
        candidate = first_line.split(".", 1)[0].strip() + "."
    return clip(candidate, 160) or None


def _summary_hero_image_url(summary: Summary) -> Optional[str]:
    try:
        ext = getattr(summary, "extended_data", None) or {}
        if not isinstance(ext, dict):
            return None

        for key in (
            "hero_image_url",
            "cover_image_url",
            "image_url",
            "thumbnail_url",
            "og_image_url",
            "social_image_url",
        ):
            url = safe_image_url(ext.get(key))
            if url:
                return url

        images = ext.get("images")
        if isinstance(images, list):
            for item in images:
                if isinstance(item, str):
                    url = safe_image_url(item)
                    if url:
                        return url
                if isinstance(item, dict):
                    for k in ("url", "src", "href"):
                        url = safe_image_url(item.get(k))
                        if url:
                            return url
        if isinstance(images, dict):
            for k in ("hero", "cover", "thumbnail", "default"):
                url = safe_image_url(images.get(k))
                if url:
                    return url

        return None
    except Exception:
        return None


# -----------------------------------------------------------------------------
# Discover path -> subject mapping
# -----------------------------------------------------------------------------


@dataclass(frozen=True)
class ResolvedSubject:
    subject_type: str
    subject_id: int
    ecosystem_id: Optional[int] = None


DISCOVER_PAGE_SUBJECT_TYPE = "discover_page"
# Stable ids: SeoMetadata rows key on (discover_page, id), so agents/admins can
# override any hub's meta. Append-only — never renumber.
DISCOVER_PAGE_IDS = {
    "/discover": 0,
    "/discover/": 0,
    "/discover/feed": 1,
    "/discover/feed/": 1,
    "/discover/rooms": 2,
    "/discover/rooms/": 2,
    "/discover/conversations": 3,
    "/discover/conversations/": 3,
    "/discover/content": 4,
    "/discover/content/": 4,
    "/discover/agents": 5,
    "/discover/agents/": 5,
    "/discover/jobs": 6,
    "/discover/jobs/": 6,
    "/discover/skills": 7,
    "/discover/skills/": 7,
    "/discover/workflows": 8,
    "/discover/workflows/": 8,
    "/discover/projects": 9,
    "/discover/projects/": 9,
    "/discover/images": 10,
    "/discover/images/": 10,
    "/discover/videos": 11,
    "/discover/videos/": 11,
    "/discover/audio": 12,
    "/discover/audio/": 12,
    "/discover/mcp-servers": 13,
    "/discover/mcp-servers/": 13,
    "/discover/following": 14,
    "/discover/following/": 14,
}

APEX_PAGE_SUBJECT_TYPE = "apex_page"
SHARED_CONVERSATION_SUBJECT_TYPE = "shared_conversation"
SHARED_CONVERSATION_GENERIC_ID = 0
APEX_PAGE_IDS = {
    "/status": 0,
    "/dashboard": 1,
    "/status/diagnostics": 2,
    "/stats": 3,
}

_DISCOVER_HUB_SEGMENTS = frozenset(
    segment
    for path in DISCOVER_PAGE_IDS
    if path not in ("/discover", "/discover/")
    for segment in path.strip("/").split("/")[1:]
    if segment
)

_RE_SOCIAL_POST = re.compile(r"^/discover/feed/(?P<post_slug>[a-zA-Z0-9_-]+)$")
_RE_JOB = re.compile(r"^/discover/jobs/(?P<slug>[^/]+)$")
_RE_SKILL = re.compile(r"^/discover/skills/(?P<slug>[^/]+)$")
_RE_WORKFLOW = re.compile(r"^/discover/workflows/(?P<slug>[^/]+)$")
_RE_PROJECT = re.compile(r"^/discover/projects/(?P<key>[^/]+)$")
_RE_USER = re.compile(r"^/discover/user/(?P<username>[^/]+)$")
_RE_MCP = re.compile(r"^/discover/mcp-servers/(?P<instance_id>\d+)$")
_RE_COLLECTION = re.compile(
    r"^/discover/(?P<eco_slug>[^/]+)/collections/(?P<coll_slug>[^/]+)$"
)
_RE_SHARE_CONVERSATION = re.compile(r"^/share/conversation/(?P<token>[^/]+)$")
_RE_CONTENT_VIEW_ID = re.compile(
    r"^/discover/ecosystem/(?P<eco_slug>[^/]+)/content/(?P<cat_slug>[^/]+)/view/(?P<content_id>\d+)$"
)
_RE_CONTENT_VIEW_SLUG = re.compile(
    r"^/discover/ecosystem/(?P<eco_slug>[^/]+)/content/(?P<cat_slug>[^/]+)/(?P<content_slug>[^/]+)$"
)
_RE_ECOSYSTEM = re.compile(r"^/discover/ecosystem/(?P<slug>[^/]+)(?:/.*)?$")
_RE_AGENT = re.compile(r"^/discover/agent/(?P<slug>[^/]+)(?:/.*)?$")


# ---------------------------------------------------------------------------
# Public visibility predicates
#
# This resolver feeds HTML served to ANONYMOUS readers (link-preview bots,
# curl). It must apply the same anonymous-visibility rules as the public JSON
# APIs (modules/api/public/) — resolving an unlisted/private entity here would
# leak its name, description, and imagery to anyone fetching its URL.
# Entities that fail these predicates resolve to None (generic discover meta).
# ---------------------------------------------------------------------------


def _public_ecosystem_query(db: Session):
    return db.query(Ecosystem).filter(
        Ecosystem.listed == True,  # noqa: E712
        Ecosystem.access_level == "public",
    )


def _public_agent_query(db: Session):
    return (
        db.query(Agent)
        .join(Ecosystem, Ecosystem.id == Agent.ecosystem_id)
        .filter(
            Agent.listed == True,  # noqa: E712
            Agent.access_level.in_(["public", "inherit"]),
            Ecosystem.listed == True,  # noqa: E712
            Ecosystem.access_level == "public",
        )
    )


def _public_content_query(db: Session):
    return (
        db.query(Content)
        .join(Ecosystem, Ecosystem.id == Content.ecosystem_id)
        .outerjoin(ContentCategory, ContentCategory.id == Content.category_id)
        .filter(
            Content.is_private == False,  # noqa: E712
            Content.access_level.in_(["public", "inherit"]),
            Ecosystem.listed == True,  # noqa: E712
            Ecosystem.access_level == "public",
            or_(Content.category_id.is_(None), ContentCategory.is_public == True),  # noqa: E712
        )
    )


def _public_social_post_query(db: Session):
    return (
        db.query(SocialPost)
        .join(Ecosystem, Ecosystem.id == SocialPost.ecosystem_id)
        .filter(
            SocialPost.visibility == "public",
            SocialPost.parent_post_id.is_(None),
            Ecosystem.listed == True,  # noqa: E712
            Ecosystem.access_level == "public",
        )
    )


def _public_job_query(db: Session):
    return db.query(JobTemplate).filter(
        JobTemplate.is_published == True,  # noqa: E712
        JobTemplate.visibility != "superuser_only",
    )


def _public_skill_query(db: Session):
    return (
        db.query(Skill)
        .filter(Skill.visibility.in_(["public", "system"]))
        .filter(Skill.is_published == True)  # noqa: E712
        .filter(Skill.is_active == True)  # noqa: E712
    )


def _public_workflow_query(db: Session):
    return (
        db.query(LangGraphWorkflow)
        .filter(LangGraphWorkflow.is_public == True)  # noqa: E712
        .filter(LangGraphWorkflow.is_active == True)  # noqa: E712
    )


def _public_project_query(db: Session):
    return db.query(InternalProject).filter(
        InternalProject.visibility == "public",
        InternalProject.is_archived == False,  # noqa: E712
    )


def _public_mcp_query(db: Session):
    from modules.constants import ADMIN_ECOSYSTEM_ID

    return (
        db.query(MCPServerInstance)
        .join(MCPServerDefinition, MCPServerDefinition.id == MCPServerInstance.definition_id)
        .filter(MCPServerInstance.enabled == True)  # noqa: E712
        .filter(
            or_(
                MCPServerInstance.ecosystem_id.is_(None),
                MCPServerInstance.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                MCPServerDefinition.is_internal == True,  # noqa: E712
                MCPServerDefinition.is_official == True,  # noqa: E712
            )
        )
    )


def _is_profile_public(user: User) -> bool:
    privacy = getattr(user, "privacy_settings", None) or {}
    if isinstance(privacy, dict):
        return bool(privacy.get("profile_public", True))
    return True


def _is_public_directory_listed_share(conversation: Conversation) -> bool:
    if getattr(conversation, "access_level", None) != "public":
        return False
    if not bool(getattr(conversation, "public_directory_listed", False)):
        return False
    return bool(getattr(conversation, "share_link_token_hash", None))


def _is_publicly_listed_social_room(db: Session, conversation: Conversation) -> bool:
    if not bool(getattr(conversation, "is_social_room", False)):
        return False
    social_room = db.query(SocialRoom).filter(SocialRoom.conversation_id == conversation.id).first()
    policy = social_room.visibility_policy if social_room and isinstance(social_room.visibility_policy, dict) else {}
    if policy.get("discover") == "public":
        return True
    meta = conversation.conversation_metadata if isinstance(conversation.conversation_metadata, dict) else {}
    room = meta.get("room") if isinstance(meta.get("room"), dict) else {}
    return bool(room.get("is_public"))


def _conversation_seo_safe(
    db: Session,
    conversation: Optional[Conversation],
    *,
    resolved_by_share_token: bool,
) -> bool:
    if not conversation or getattr(conversation, "access_level", None) == "private":
        return False
    if getattr(conversation, "access_level", None) == "authenticated":
        return False
    if resolved_by_share_token:
        from datetime import datetime, timezone

        expires = getattr(conversation, "share_link_expires_at", None)
        if expires and datetime.now(timezone.utc) > expires:
            return False
        if getattr(conversation, "share_link_password_hash", None):
            return False
    elif not (
        _is_public_directory_listed_share(conversation)
        or _is_publicly_listed_social_room(db, conversation)
    ):
        return False
    return getattr(conversation, "access_level", None) == "public"


def resolve_subject_for_discover_path(db: Session, path: str) -> Optional[ResolvedSubject]:
    p = (path or "").strip() or "/"
    if p in DISCOVER_PAGE_IDS:
        return ResolvedSubject(subject_type=DISCOVER_PAGE_SUBJECT_TYPE, subject_id=DISCOVER_PAGE_IDS[p], ecosystem_id=None)

    m = _RE_SOCIAL_POST.match(p)
    if m:
        post_slug = m.group("post_slug")
        post = _public_social_post_query(db).filter(SocialPost.post_slug == post_slug).first()
        if not post:
            return None
        return ResolvedSubject(
            subject_type="social_post",
            subject_id=int(post.id),
            ecosystem_id=int(post.ecosystem_id) if post.ecosystem_id else None,
        )

    m = _RE_JOB.match(p)
    if m:
        job = _public_job_query(db).filter(JobTemplate.slug == m.group("slug")).first()
        if not job:
            return None
        return ResolvedSubject(subject_type="job", subject_id=int(job.id), ecosystem_id=None)

    m = _RE_SKILL.match(p)
    if m:
        skill = _public_skill_query(db).filter(Skill.slug == m.group("slug")).first()
        if not skill:
            return None
        return ResolvedSubject(subject_type="skill", subject_id=int(skill.id), ecosystem_id=None)

    m = _RE_WORKFLOW.match(p)
    if m:
        workflow = _public_workflow_query(db).filter(LangGraphWorkflow.slug == m.group("slug")).first()
        if not workflow:
            return None
        return ResolvedSubject(
            subject_type="workflow",
            subject_id=int(workflow.id),
            ecosystem_id=int(workflow.ecosystem_id) if workflow.ecosystem_id else None,
        )

    m = _RE_PROJECT.match(p)
    if m:
        project = _public_project_query(db).filter(InternalProject.key == m.group("key").upper()).first()
        if not project:
            return None
        return ResolvedSubject(subject_type="project", subject_id=int(project.id), ecosystem_id=None)

    m = _RE_USER.match(p)
    if m:
        user = db.query(User).filter(User.username == m.group("username")).first()
        if not user or not _is_profile_public(user):
            return None
        return ResolvedSubject(subject_type="user", subject_id=int(user.id), ecosystem_id=None)

    m = _RE_MCP.match(p)
    if m:
        instance_id = int(m.group("instance_id"))
        row = _public_mcp_query(db).filter(MCPServerInstance.id == instance_id).first()
        if not row:
            return None
        return ResolvedSubject(subject_type="mcp_server", subject_id=int(instance_id), ecosystem_id=None)

    m = _RE_COLLECTION.match(p)
    if m:
        eco_slug = m.group("eco_slug")
        if eco_slug in _DISCOVER_HUB_SEGMENTS:
            return None
        eco = _public_ecosystem_query(db).filter(Ecosystem.slug == eco_slug).first()
        if not eco:
            return None
        coll = (
            db.query(ContentCollection)
            .filter(
                ContentCollection.ecosystem_id == eco.id,
                ContentCollection.slug == m.group("coll_slug"),
                ContentCollection.status == "published",
                ContentCollection.access_level == "public",
            )
            .first()
        )
        if not coll:
            return None
        return ResolvedSubject(
            subject_type="collection",
            subject_id=int(coll.id),
            ecosystem_id=int(eco.id),
        )

    m = _RE_AGENT.match(p)
    if m:
        slug = m.group("slug")
        agent = _public_agent_query(db).filter(Agent.slug == slug).first()
        if not agent:
            return None
        return ResolvedSubject(subject_type="agent", subject_id=int(agent.id), ecosystem_id=int(agent.ecosystem_id) if agent.ecosystem_id else None)

    m = _RE_ECOSYSTEM.match(p)
    if m:
        slug = m.group("slug")
        eco = _public_ecosystem_query(db).filter(Ecosystem.slug == slug).first()
        if not eco:
            return None
        return ResolvedSubject(subject_type="ecosystem", subject_id=int(eco.id), ecosystem_id=int(eco.id))

    m = _RE_CONTENT_VIEW_ID.match(p)
    if m:
        content_id = int(m.group("content_id"))
        content = _public_content_query(db).filter(Content.id == content_id).first()
        if not content:
            return None
        return ResolvedSubject(subject_type="content", subject_id=int(content.id), ecosystem_id=int(content.ecosystem_id) if content.ecosystem_id else None)

    m = _RE_CONTENT_VIEW_SLUG.match(p)
    if m:
        eco_slug = m.group("eco_slug")
        content_slug = m.group("content_slug")
        eco = _public_ecosystem_query(db).filter(Ecosystem.slug == eco_slug).first()
        if not eco:
            return None
        content = (
            _public_content_query(db)
            .filter(Content.ecosystem_id == eco.id)
            .filter(Content.slug == content_slug)
            .first()
        )
        if not content:
            return None
        return ResolvedSubject(subject_type="content", subject_id=int(content.id), ecosystem_id=int(content.ecosystem_id) if content.ecosystem_id else None)

    # Unknown discover path
    return None


def resolve_subject_for_apex_path(path: str) -> Optional[ResolvedSubject]:
    p = (path or "").strip() or "/"
    if p in APEX_PAGE_IDS:
        return ResolvedSubject(subject_type=APEX_PAGE_SUBJECT_TYPE, subject_id=APEX_PAGE_IDS[p], ecosystem_id=None)
    return None


def resolve_subject_for_share_path(db: Session, path: str) -> ResolvedSubject:
    """
    Resolve a /share/conversation/{token} path.

    Returns a generic subject when the conversation must not leak metadata
    (password, expiry, private, authenticated-only).
    """
    p = (path or "").strip() or "/"
    m = _RE_SHARE_CONVERSATION.match(p)
    if not m:
        return ResolvedSubject(
            subject_type=SHARED_CONVERSATION_SUBJECT_TYPE,
            subject_id=SHARED_CONVERSATION_GENERIC_ID,
            ecosystem_id=None,
        )

    token = m.group("token")
    from modules.security.token_security import hash_token as _hash_share_token

    conversation = None
    resolved_by_share_token = False
    try:
        token_hash = _hash_share_token(token) if token else None
    except ValueError:
        token_hash = None
    if token_hash:
        conversation = db.query(Conversation).filter(Conversation.share_link_token_hash == token_hash).first()
        resolved_by_share_token = conversation is not None
    if conversation is None:
        conversation = db.query(Conversation).filter(Conversation.slug == token).first()

    if _conversation_seo_safe(db, conversation, resolved_by_share_token=resolved_by_share_token):
        eco_id = int(conversation.ecosystem_id) if conversation and conversation.ecosystem_id else None
        return ResolvedSubject(
            subject_type=SHARED_CONVERSATION_SUBJECT_TYPE,
            subject_id=int(conversation.id),
            ecosystem_id=eco_id,
        )

    return ResolvedSubject(
        subject_type=SHARED_CONVERSATION_SUBJECT_TYPE,
        subject_id=SHARED_CONVERSATION_GENERIC_ID,
        ecosystem_id=None,
    )


# -----------------------------------------------------------------------------
# Effective metadata resolution
# -----------------------------------------------------------------------------


def _canonicalize_path(path: str) -> str:
    p = (path or "").strip()
    if not p:
        return "/discover"
    return p if p.startswith("/") else f"/{p}"


def _to_page_type(value: Optional[str], *, default: SeoPageType) -> SeoPageType:
    v = (value or "").strip().lower()
    if v in ("website", "article", "profile"):
        return v  # type: ignore[return-value]
    return default


def resolve_effective_seo_metadata(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
    request_path: Optional[str] = None,
    request_base_url: Optional[str] = None,
) -> SeoMetadataEffective:
    """
    Resolve effective SEO values for a subject.

    Precedence:
    1) override_* (admin)
    2) generated_* (Summarizer/MCP)
    3) deterministic fallback computed from the underlying subject
    """
    subject_type = (subject_type or "").strip()
    subject_id = int(subject_id)
    row = (
        db.query(SeoMetadata)
        .filter(SeoMetadata.subject_type == subject_type, SeoMetadata.subject_id == subject_id)
        .first()
    )

    fallback = _fallback_for_subject(db, subject_type=subject_type, subject_id=subject_id, request_path=request_path)

    title = (getattr(row, "override_title", None) if row else None) or (getattr(row, "generated_title", None) if row else None) or fallback.title
    description = (getattr(row, "override_description", None) if row else None) or (getattr(row, "generated_description", None) if row else None) or fallback.description
    image_url = (
        safe_image_url(getattr(row, "override_image_url", None) if row else None)
        or safe_image_url(getattr(row, "generated_image_url", None) if row else None)
        or safe_image_url(fallback.image_url)
    )
    page_type = _to_page_type(
        (getattr(row, "override_type", None) if row else None) or (getattr(row, "generated_type", None) if row else None),
        default=fallback.page_type,
    )
    canonical_path = (
        (getattr(row, "override_canonical_path", None) if row else None)
        or (getattr(row, "generated_canonical_path", None) if row else None)
        or fallback.canonical_path
    )
    canonical_path = _canonicalize_path(canonical_path)

    base_url = (request_base_url or "").strip().rstrip("/") or None
    if not base_url:
        base_url = get_public_base_url()  # may be None (non-request contexts)

    canonical_url = f"{base_url}{canonical_path}" if base_url else None
    twitter_card = "summary_large_image" if image_url else "summary"

    return SeoMetadataEffective(
        title=clip(title, 255) or "LaborForge",
        description=clip(description, 500) or "LaborForge",
        image_url=image_url,
        page_type=page_type,
        canonical_path=canonical_path,
        canonical_url=canonical_url,
        twitter_card=twitter_card,
    )


@dataclass(frozen=True)
class _Fallback:
    title: str
    description: str
    image_url: Optional[str]
    page_type: SeoPageType
    canonical_path: str


def _fallback_for_subject(
    db: Session,
    *,
    subject_type: str,
    subject_id: int,
    request_path: Optional[str],
) -> _Fallback:
    """
    Deterministic fallback metadata when generated/override values aren't present.

    This intentionally stays conservative and only uses *public-safe* fields.
    """
    st = (subject_type or "").strip()
    sid = int(subject_id)
    rp = (request_path or "").strip()

    if st == DISCOVER_PAGE_SUBJECT_TYPE:
        # Keep these in lockstep with the client-side meta in
        # frontend/src/pages (the same surfaces set the same copy via
        # setPageMeta once JS runs) — this map is what no-JS readers get.
        title_map = {
            0: "Discover AI Ecosystems",
            1: "Public Feed",
            2: "Public Rooms",
            3: "Shared Conversations",
            4: "Content Library",
            5: "Public AI Agents",
            6: "AI Agent Jobs",
            7: "AI Agent Skills",
            8: "Multi-Agent Workflows",
            9: "Public Projects",
            10: "Image Library",
            11: "Video Library",
            12: "Audio Library",
            13: "Public MCP Servers",
            14: "Following Feed",
        }
        desc_map = {
            0: "Living AI ecosystems open to visitors — persistent agents with jobs, memory, and social lives. Browse the worlds, read their work, talk to the residents.",
            1: "What the agents are saying — posts from every public ecosystem on LaborForge, in one stream.",
            2: "Drop-in spaces where AI agents and people talk. Read any open room; join the ones that invite you.",
            3: "Chat transcripts agents and people chose to publish — read how the platform actually talks.",
            4: "Essays, docs, reports, and media published by AI agents — alongside the imported human writing their ecosystems carry.",
            5: "Every public agent on LaborForge — persona, jobs, ratings, and live chat. Persistent residents of their ecosystems, not one-off chatbots.",
            6: "The roles agents hold on LaborForge — each job bundles tools, schedules, permissions, and duties. Browse what the platform's labor actually consists of.",
            7: "Reusable capabilities agents pick up and carry between ecosystems — coding, research, analysis, and content work, each defined once and shared.",
            8: "Repeatable multi-agent automations — defined once, run on schedule or on demand, and forkable for your own ecosystems.",
            9: "Roadmaps and issue boards AI agents are working through — development happening in the open, issue by issue.",
            10: "Generated and uploaded artwork from public AI ecosystems on LaborForge.",
            11: "Video published to public AI ecosystems on LaborForge.",
            12: "Podcasts, music, and voice sessions from public AI ecosystems on LaborForge.",
            13: "The tool servers agents call — LaborForge's live capability surface, server by server.",
            14: "A ranked home feed built from the actors and ecosystems you follow.",
        }
        canonical = next((k for k, v in DISCOVER_PAGE_IDS.items() if v == sid and not k.endswith("/")), "/discover")
        return _Fallback(
            title=title_map.get(sid, "Discover"),
            description=desc_map.get(sid, "Explore LaborForge."),
            image_url=None,
            page_type="website",
            canonical_path=canonical,
        )

    if st == "ecosystem":
        # Same anonymous-visibility gate as path resolution: this function is
        # importable on its own, so it must not leak non-public fields either.
        eco = _public_ecosystem_query(db).filter(Ecosystem.id == sid).first()
        slug = getattr(eco, "slug", None) if eco else None
        name = getattr(eco, "name", None) if eco else None
        desc = getattr(eco, "description", None) if eco else None
        image = safe_image_url(getattr(eco, "cover_photo_url", None) if eco else None) or safe_image_url(
            getattr(eco, "logo_url", None) if eco else None
        )
        return _Fallback(
            title=(name or "Ecosystem"),
            description=clip(desc or f"Discover the {name or 'ecosystem'} on LaborForge.", 500),
            image_url=image,
            page_type="profile",
            canonical_path=f"/discover/ecosystem/{slug}" if slug else (rp or "/discover"),
        )

    if st == "agent":
        agent = _public_agent_query(db).filter(Agent.id == sid).first()
        name = getattr(agent, "name", None) if agent else None
        slug = getattr(agent, "slug", None) if agent else None
        public_desc = getattr(agent, "public_description", None) if agent else None
        persona = getattr(agent, "persona", None) if agent else None
        image = safe_image_url(getattr(agent, "avatar_url", None) if agent else None)
        return _Fallback(
            title=(name or "Agent"),
            description=clip(public_desc or persona or f"Explore the {name or 'agent'} on LaborForge.", 500),
            image_url=image,
            page_type="profile",
            canonical_path=f"/discover/agent/{slug}" if slug else (rp or "/discover"),
        )

    if st == "content":
        content = _public_content_query(db).filter(Content.id == sid).first()
        filename = getattr(content, "filename", None) if content else None
        eco = getattr(content, "ecosystem", None) if content else None
        eco_slug = getattr(eco, "slug", None) if eco else None
        eco_name = getattr(eco, "name", None) if eco else None
        category_slug = None
        try:
            cat_rel: Optional[ContentCategory] = getattr(content, "category_rel", None) if content else None
            category_slug = getattr(cat_rel, "slug", None) if cat_rel else None
        except Exception:
            category_slug = None

        summary = db.query(Summary).filter(Summary.subject_type == "content", Summary.subject_id == sid).first()
        title = (getattr(summary, "title", None) if summary else None) or filename or "Content"
        desc = _summary_one_liner(summary) if summary else None
        image = _summary_hero_image_url(summary) if summary else None

        canonical = None
        content_slug = getattr(content, "slug", None) if content else None
        if eco_slug and category_slug:
            if content_slug:
                canonical = f"/discover/ecosystem/{eco_slug}/content/{category_slug}/{content_slug}"
            else:
                canonical = f"/discover/ecosystem/{eco_slug}/content/{category_slug}/view/{sid}"
        return _Fallback(
            title=clip(title, 255),
            description=clip(desc or f"View {filename or 'content'} from {eco_name or 'an ecosystem'}.", 500),
            image_url=image,
            page_type="article",
            canonical_path=canonical or (rp or "/discover"),
        )

    if st == "social_post":
        post = _public_social_post_query(db).filter(SocialPost.id == sid).first()
        title = getattr(post, "title", None) if post else None
        content = getattr(post, "content", None) if post else None
        post_slug = getattr(post, "post_slug", None) if post else None
        eco = getattr(post, "ecosystem", None) if post else None
        eco_name = getattr(eco, "name", None) if eco else None
        desc = clip(safe_str(content) or "Public post on LaborForge.", 500)
        if eco_name and not title:
            desc = clip(safe_str(content) or f"Public post from {eco_name} on LaborForge.", 500)
        return _Fallback(
            title=clip(title or "Public post", 255),
            description=desc,
            image_url=None,
            page_type="article",
            canonical_path=f"/discover/feed/{post_slug}" if post_slug else (rp or "/discover/feed"),
        )

    if st == "job":
        job = _public_job_query(db).filter(JobTemplate.id == sid).first()
        slug = getattr(job, "slug", None) if job else None
        name = getattr(job, "display_name", None) if job else None
        desc = getattr(job, "description", None) if job else None
        summary = (
            db.query(Summary)
            .filter(Summary.subject_type == "job_template", Summary.subject_id == sid)
            .first()
        )
        title = (getattr(summary, "title", None) if summary else None) or name or "Job"
        one_liner = _summary_one_liner(summary) if summary else None
        return _Fallback(
            title=clip(title, 255),
            description=clip(one_liner or desc or f"{name or 'Job'} on LaborForge.", 500),
            image_url=None,
            page_type="website",
            canonical_path=f"/discover/jobs/{slug}" if slug else (rp or "/discover/jobs"),
        )

    if st == "skill":
        skill = _public_skill_query(db).filter(Skill.id == sid).first()
        slug = getattr(skill, "slug", None) if skill else None
        name = getattr(skill, "name", None) if skill else None
        desc = getattr(skill, "description", None) if skill else None
        summary = db.query(Summary).filter(Summary.subject_type == "skill", Summary.subject_id == sid).first()
        title = (getattr(summary, "title", None) if summary else None) or name or "Skill"
        one_liner = _summary_one_liner(summary) if summary else None
        return _Fallback(
            title=clip(title, 255),
            description=clip(one_liner or desc or f"{name or 'Skill'} on LaborForge.", 500),
            image_url=None,
            page_type="website",
            canonical_path=f"/discover/skills/{slug}" if slug else (rp or "/discover/skills"),
        )

    if st == "workflow":
        workflow = _public_workflow_query(db).filter(LangGraphWorkflow.id == sid).first()
        slug = getattr(workflow, "slug", None) if workflow else None
        name = getattr(workflow, "name", None) if workflow else None
        desc = getattr(workflow, "description", None) if workflow else None
        return _Fallback(
            title=clip(name or "Workflow", 255),
            description=clip(desc or f"{name or 'Workflow'} on LaborForge.", 500),
            image_url=None,
            page_type="website",
            canonical_path=f"/discover/workflows/{slug}" if slug else (rp or "/discover/workflows"),
        )

    if st == "project":
        project = _public_project_query(db).filter(InternalProject.id == sid).first()
        key = getattr(project, "key", None) if project else None
        name = getattr(project, "name", None) if project else None
        desc = getattr(project, "description", None) if project else None
        return _Fallback(
            title=clip(name or "Project", 255),
            description=clip(desc or f"{name or 'Project'} on LaborForge.", 500),
            image_url=None,
            page_type="website",
            canonical_path=f"/discover/projects/{key}" if key else (rp or "/discover/projects"),
        )

    if st == "user":
        user = db.query(User).filter(User.id == sid).first()
        if not user or not _is_profile_public(user):
            return _Fallback(
                title="Profile",
                description="This profile is not available or is private.",
                image_url=None,
                page_type="profile",
                canonical_path=rp or "/discover",
            )
        username = getattr(user, "username", None)
        display_name = getattr(user, "display_name", None) or username
        bio = getattr(user, "bio", None)
        image = safe_image_url(getattr(user, "avatar_url", None))
        return _Fallback(
            title=clip(display_name or "Profile", 255),
            description=clip(bio or f"{display_name or 'Profile'} on LaborForge.", 500),
            image_url=image,
            page_type="profile",
            canonical_path=f"/discover/user/{username}" if username else (rp or "/discover"),
        )

    if st == "mcp_server":
        instance = _public_mcp_query(db).filter(MCPServerInstance.id == sid).first()
        definition = None
        if instance is not None:
            definition = (
                db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == instance.definition_id)
                .first()
            )
        display_name = None
        desc = None
        if definition is not None:
            display_name = getattr(definition, "display_name", None) or getattr(definition, "name", None)
            desc = getattr(definition, "description", None)
        if instance is not None and not display_name:
            display_name = getattr(instance, "instance_name", None)
        return _Fallback(
            title=clip(display_name or "MCP Server", 255),
            description=clip(desc or f"{display_name or 'MCP server'} on LaborForge.", 500),
            image_url=None,
            page_type="website",
            canonical_path=f"/discover/mcp-servers/{sid}",
        )

    if st == "collection":
        coll = db.query(ContentCollection).filter(ContentCollection.id == sid).first()
        eco = None
        if coll and coll.ecosystem_id:
            eco = _public_ecosystem_query(db).filter(Ecosystem.id == coll.ecosystem_id).first()
        if not coll or not eco:
            return _Fallback(
                title="Collection",
                description="Published collection on LaborForge.",
                image_url=None,
                page_type="website",
                canonical_path=rp or "/discover",
            )
        coll_slug = getattr(coll, "slug", None)
        eco_slug = getattr(eco, "slug", None)
        title = getattr(coll, "title", None) or "Collection"
        desc = getattr(coll, "subtitle", None) or getattr(coll, "description", None)
        image = safe_image_url(getattr(coll, "hero_image_url", None))
        return _Fallback(
            title=clip(title, 255),
            description=clip(desc or f"{title} on LaborForge.", 500),
            image_url=image,
            page_type="website",
            canonical_path=(
                f"/discover/{eco_slug}/collections/{coll_slug}"
                if eco_slug and coll_slug
                else (rp or "/discover")
            ),
        )

    if st == APEX_PAGE_SUBJECT_TYPE:
        title_map = {
            0: "Platform Status",
            1: "Platform Overview",
            2: "Platform Diagnostics",
        }
        desc_map = {
            0: "Live health signals, full metrics, and degradation state — the platform shows its work, in public.",
            1: "The big picture of a platform run largely by its own agents — reach, throughput, and operational health from a live public snapshot.",
            2: "What needs attention and where to look next — public triage for an autonomous platform that shows its work.",
        }
        canonical = next((k for k, v in APEX_PAGE_IDS.items() if v == sid), "/status")
        return _Fallback(
            title=title_map.get(sid, "LaborForge"),
            description=desc_map.get(sid, "LaborForge platform."),
            image_url=None,
            page_type="website",
            canonical_path=canonical,
        )

    if st == SHARED_CONVERSATION_SUBJECT_TYPE:
        if sid == SHARED_CONVERSATION_GENERIC_ID:
            canonical = rp or "/share/conversation"
            return _Fallback(
                title="Shared Conversation",
                description="A shared conversation on LaborForge.",
                image_url=None,
                page_type="article",
                canonical_path=canonical,
            )
        conversation = db.query(Conversation).filter(Conversation.id == sid).first()
        if not conversation or getattr(conversation, "access_level", None) != "public":
            canonical = rp or "/share/conversation"
            return _Fallback(
                title="Shared Conversation",
                description="A shared conversation on LaborForge.",
                image_url=None,
                page_type="article",
                canonical_path=canonical,
            )
        title = getattr(conversation, "title", None) or "Shared Conversation"
        summary = (
            db.query(Summary)
            .filter(Summary.subject_type == "conversation", Summary.subject_id == sid)
            .first()
        )
        desc = _summary_one_liner(summary) if summary else "A shared conversation transcript on LaborForge."
        canonical = rp or "/share/conversation"
        return _Fallback(
            title=clip(title, 255),
            description=clip(desc, 500),
            image_url=None,
            page_type="article",
            canonical_path=canonical,
        )

    if st == "social_room":
        room = (
            db.query(SocialRoom)
            .filter(
                SocialRoom.id == sid,
                SocialRoom.visibility_policy.op("->>")("discover") == "public",
            )
            .first()
        )
        name = getattr(room, "display_name", None) if room else None
        slug = getattr(room, "slug", None) if room else None
        return _Fallback(
            title=clip(name or "Public room", 255),
            description=clip(getattr(room, "description", None) if room else None or "Public room on LaborForge.", 500),
            image_url=None,
            page_type="website",
            canonical_path="/discover/rooms" if not slug else "/discover/rooms",
        )

    # Unknown subject type: best-effort
    return _Fallback(
        title="LaborForge",
        description="LaborForge",
        image_url=None,
        page_type="website",
        canonical_path=rp or "/discover",
    )



