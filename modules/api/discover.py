# modules/api/discover.py
"""
Auth-Aware Discovery API endpoints.

These endpoints return content based on the user's actual permissions:
- Anonymous users: see only public content
- Authenticated users: see public + content from ecosystems they're members of
- Superusers: see all content

This provides a unified discovery experience that respects access policies
while enabling authenticated users to find all content they have access to.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session
from sqlalchemy import or_, and_, func, desc, false as sql_false
from typing import List, Optional, Dict, Any
from datetime import datetime
from pydantic import BaseModel

from modules.cascading_config import CascadingConfigManager
from modules.database import get_db
from modules.api.discover_search import build_discovery_search
from modules.participation import build_viewer_participation_state
from modules.models import (
    Ecosystem,
    Agent,
    User,
    Content,
    ContentCategory,
    UserEcosystemMembership,
    Conversation,
    LangGraphWorkflow,
    JobTemplate,
    JobRelease,
    JobInstall,
    AgentJobAssignment,
    Skill,
    Summary,
    SocialPost,
    InternalProject,
    InternalIssue,
    InternalIssueLabel,
    DegradationState,
)
from modules.middleware import rate_limit_public_endpoint
from modules.permissions.access_policy import (
    AccessPolicyChecker,
)
from modules.api.dependencies import get_current_user_optional
from modules.api.discover_helpers import (
    get_ecosystem_counts_batch,
    get_job_counts_batch,
    get_skill_counts_batch,
    get_workflow_counts_batch,
    get_ecosystem_info_batch,
    get_viewer_membership_context,
    list_public_ecosystem_members,
)
from modules.api.public.content_excerpt import build_source_excerpt_by_content_id


router = APIRouter(prefix="/api/discover", tags=["discover"])


# ---------------------------------------------------------------------------
# Response schemas with membership indicators
# ---------------------------------------------------------------------------

class DiscoverEcosystemResponse(BaseModel):
    """Ecosystem response with viewer membership context."""
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    logo_url: Optional[str] = None
    cover_photo_url: Optional[str] = None
    access_level: str
    listed: bool
    featured: bool
    categories: Optional[List[str]] = None
    tags: Optional[List[str]] = None
    view_count: int = 0
    created_at: Optional[datetime] = None

    # Viewer-specific membership context
    viewer_membership: Optional[str] = None  # "owner", "admin", "member", "viewer", None
    is_member: bool = False
    viewer_can_join: bool = False
    participation_policy: Dict[str, Any] = {}
    participation_state: Dict[str, Any] = {}

    # Computed counts
    agent_count: int = 0
    member_count: int = 0
    content_count: int = 0

    # Health status
    health_status: str = "healthy"
    health_reason: Optional[str] = None
    health_detail: Optional[Dict[str, Any]] = None
    is_degraded: bool = False
    health_sources: Optional[List[str]] = None
    can_interact: bool = False
    interaction_reason: Optional[str] = None

    class Config:
        from_attributes = True


class DiscoverAgentResponse(BaseModel):
    """Agent response with viewer's ecosystem membership context."""
    id: int
    slug: str
    name: str
    tagline: Optional[str] = None
    avatar_url: Optional[str] = None
    # Wide hero/banner image for the profile page. Nullable — UI renders
    # the existing avatar-only header when missing. Schema match for
    # ``Agent.hero_url`` (mirrors ``Ecosystem.cover_photo_url``).
    hero_url: Optional[str] = None
    access_level: str
    listed: bool
    ecosystem_id: int
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None

    # Viewer context (based on ecosystem membership)
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False

    class Config:
        from_attributes = True


class DiscoverContentResponse(BaseModel):
    """Content response for discovery."""
    id: int
    slug: str
    title: str
    content_type: str
    access_level: str
    created_at: Optional[datetime] = None
    agent_id: Optional[int] = None
    agent_slug: Optional[str] = None

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

from modules.api.client_ip import get_client_ip


# Content table has no mime_type / file_type / file_size columns. Derive from
# the filename extension so JSON responses stay backwards-compatible with the
# frontend (which expects these fields).
_FILENAME_MIME_MAP = {
    "md": "text/markdown",
    "txt": "text/plain",
    "html": "text/html",
    "htm": "text/html",
    "pdf": "application/pdf",
    "json": "application/json",
    "csv": "text/csv",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "mp4": "video/mp4",
    "webm": "video/webm",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
}


def _file_type_from_filename(filename: Optional[str]) -> Optional[str]:
    """Return the lowercase extension (without dot) or None."""
    if not filename or "." not in filename:
        return None
    return filename.rsplit(".", 1)[-1].lower()


def _mime_from_filename(filename: Optional[str]) -> str:
    """Best-effort MIME type from a filename. Falls back to octet-stream."""
    ext = _file_type_from_filename(filename)
    return _FILENAME_MIME_MAP.get(ext or "", "application/octet-stream")


def _viewable_ecosystem_ids_subquery(db: Session):
    """Return ecosystems that should remain discoverable while degraded."""
    return db.query(DegradationState.entity_id).filter(
        DegradationState.scope == "ecosystem",
        DegradationState.status.in_(["degraded", "disabled"]),
        DegradationState.entity_id.isnot(None),
    ).subquery()


def _viewable_agent_ids_subquery(db: Session):
    """Return agents that should remain discoverable while degraded."""
    return db.query(DegradationState.entity_id).filter(
        DegradationState.scope == "agent",
        DegradationState.status.in_(["degraded", "disabled"]),
        DegradationState.entity_id.isnot(None),
    ).subquery()


def get_user_membership(db: Session, user_id: int, ecosystem_id: int) -> Optional[str]:
    """
    Get user's membership role in an ecosystem.

    Returns:
        Role string ("owner", "admin", "member", "viewer") or None if not a member.
    """
    membership = db.query(UserEcosystemMembership).filter(
        UserEcosystemMembership.user_id == user_id,
        UserEcosystemMembership.ecosystem_id == ecosystem_id,
    ).first()
    return membership.role if membership else None


def get_user_ecosystem_ids(db: Session, user_id: int) -> List[int]:
    """Get list of ecosystem IDs user is a member of."""
    memberships = db.query(UserEcosystemMembership.ecosystem_id).filter(
        UserEcosystemMembership.user_id == user_id,
    ).all()
    return [m.ecosystem_id for m in memberships]


# ---------------------------------------------------------------------------
# Batched query helpers (for N+1 optimization)
# ---------------------------------------------------------------------------

def get_user_memberships_batch(db: Session, user_id: int, ecosystem_ids: List[int]) -> Dict[int, str]:
    """
    Get user's membership roles for multiple ecosystems in a single query.

    Returns:
        Dict mapping ecosystem_id -> role (only for ecosystems user is a member of)
    """
    if not ecosystem_ids:
        return {}

    memberships = db.query(
        UserEcosystemMembership.ecosystem_id,
        UserEcosystemMembership.role
    ).filter(
        UserEcosystemMembership.user_id == user_id,
        UserEcosystemMembership.ecosystem_id.in_(ecosystem_ids),
    ).all()

    return {m.ecosystem_id: m.role for m in memberships}



def get_ecosystem_degradation_batch(db: Session, ecosystem_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """
    Get merged platform + ecosystem degradation for multiple ecosystems.

    Returns:
        Dict mapping ecosystem_id -> {status, reason, is_degraded, sources}
    """
    from modules.api.public.status import get_discovery_ecosystem_health_batch

    return get_discovery_ecosystem_health_batch(db, ecosystem_ids)


def build_accessible_ecosystems_query(db: Session, user: Optional[User]):
    """
    Build a query for ecosystems the user can access.

    - Anonymous: public ecosystems only (listed=True, access_level=public)
    - Authenticated: public + ecosystems where user is a member
    - Superuser: all active ecosystems
    """
    # Base query - active ecosystems plus degraded ecosystems that remain viewable.
    base_query = db.query(Ecosystem).filter(
        or_(
            Ecosystem.is_active == True,
            Ecosystem.id.in_(_viewable_ecosystem_ids_subquery(db)),
        )
    )

    if user is None:
        # Anonymous: only public, listed ecosystems
        return base_query.filter(
            Ecosystem.listed == True,
            Ecosystem.access_level == "public"
        )

    if user.is_superuser:
        # Superuser: see all active ecosystems (listed or not)
        return base_query

    # Authenticated user: public listed OR member
    user_ecosystem_ids = get_user_ecosystem_ids(db, user.id)

    if not user_ecosystem_ids:
        # No memberships - same as anonymous but can see 'authenticated' level
        return base_query.filter(
            Ecosystem.listed == True,
            Ecosystem.access_level.in_(["public", "authenticated"])
        )

    # Can see: public listed, authenticated listed, OR member of
    return base_query.filter(
        or_(
            # Public/authenticated listed ecosystems
            (Ecosystem.listed == True) & (Ecosystem.access_level.in_(["public", "authenticated"])),
            # Ecosystems user is a member of (regardless of listed status)
            Ecosystem.id.in_(user_ecosystem_ids)
        )
    )


def enrich_ecosystem_with_membership(
    eco: Ecosystem,
    user: Optional[User],
    db: Session,
) -> Dict[str, Any]:
    """
    Enrich ecosystem data with viewer's membership context.

    NOTE: This function makes multiple queries per ecosystem. For batch operations,
    use enrich_ecosystems_batch() instead to avoid N+1 query problems.
    """
    participation_policy, _, _ = CascadingConfigManager(db).get_participation_config(eco.id)
    result = {
        "id": eco.id,
        "slug": eco.slug,
        "name": eco.name,
        "description": eco.description,
        "logo_url": eco.logo_url,
        "cover_photo_url": eco.cover_photo_url,
        "access_level": eco.access_level,
        "listed": eco.listed,
        "featured": eco.featured,
        "categories": eco.categories or [],
        "tags": eco.tags or [],
        "view_count": eco.view_count or 0,
        "created_at": eco.created_at.isoformat() if eco.created_at else None,
        "is_platform": eco.is_platform,
        "verified": bool(eco.verified),
        "indexable": bool(eco.indexable),
        "interaction_policy": eco.interaction_policy,
        "rate_limits": eco.rate_limits,
        "fork_policy": eco.fork_policy,

        # Default viewer context
        "viewer_membership": None,
        "is_member": False,
        "viewer_can_join": False,
        "participation_policy": participation_policy,
        "participation_state": {},
    }

    # Add viewer membership context
    if user:
        membership_role = get_user_membership(db, user.id, eco.id)
        result["viewer_membership"] = membership_role
        result["is_member"] = membership_role is not None

        # Superusers can see everything as if they're admins
        if user.is_superuser and not result["is_member"]:
            result["viewer_membership"] = "superuser"

    result["participation_state"] = build_viewer_participation_state(
        participation_policy,
        is_authenticated=user is not None,
        is_member=result["is_member"],
    )
    result["viewer_can_join"] = bool(result["participation_state"].get("can_join_directly"))

    # Add counts
    result["agent_count"] = db.query(func.count(Agent.id)).filter(
        Agent.ecosystem_id == eco.id,
        Agent.access_level != "none",
        Agent.access_level != "private"
    ).scalar() or 0

    result["member_count"] = db.query(func.count(UserEcosystemMembership.id)).filter(
        UserEcosystemMembership.ecosystem_id == eco.id
    ).scalar() or 0

    result["content_count"] = db.query(func.count(Content.id)).filter(
        Content.ecosystem_id == eco.id
    ).scalar() or 0

    # Health status
    from modules.api.public import _get_ecosystem_degradation_status
    health_status = _get_ecosystem_degradation_status(db, eco.id)
    result["health_status"] = health_status["status"]
    result["health_reason"] = health_status["reason"]
    result["health_detail"] = health_status.get("health_detail")
    result["is_degraded"] = health_status["is_degraded"]
    result["health_sources"] = health_status.get("sources") or []

    result["workflow_count"] = (
        db.query(func.count(LangGraphWorkflow.id))
        .filter(
            LangGraphWorkflow.ecosystem_id == eco.id,
            LangGraphWorkflow.is_active == True,  # noqa: E712
        )
        .scalar()
        or 0
    )
    result["conversation_count"] = (
        db.query(func.count(Conversation.id))
        .filter(Conversation.ecosystem_id == eco.id)
        .scalar()
        or 0
    )

    return result


def enrich_ecosystems_batch(
    ecosystems: List[Ecosystem],
    user: Optional[User],
    db: Session,
) -> List[Dict[str, Any]]:
    """
    Enrich multiple ecosystems with membership context using batched queries.

    This is the optimized version that avoids N+1 query problems by fetching
    all counts, memberships, and degradation states in bulk.
    """
    if not ecosystems:
        return []

    ecosystem_ids = [eco.id for eco in ecosystems]

    # Batch fetch all data in 3-4 queries total (instead of 5 per ecosystem)
    memberships = {}
    if user and not user.is_superuser:
        memberships = get_user_memberships_batch(db, user.id, ecosystem_ids)

    counts = get_ecosystem_counts_batch(db, ecosystem_ids)
    degradation = get_ecosystem_degradation_batch(db, ecosystem_ids)

    workflow_map: Dict[int, int] = {eid: 0 for eid in ecosystem_ids}
    conv_map: Dict[int, int] = {eid: 0 for eid in ecosystem_ids}
    if ecosystem_ids:
        wf_rows = (
            db.query(LangGraphWorkflow.ecosystem_id, func.count(LangGraphWorkflow.id))
            .filter(
                LangGraphWorkflow.ecosystem_id.in_(ecosystem_ids),
                LangGraphWorkflow.is_active == True,  # noqa: E712
            )
            .group_by(LangGraphWorkflow.ecosystem_id)
            .all()
        )
        for eco_id, cnt in wf_rows:
            workflow_map[int(eco_id)] = int(cnt or 0)
        conv_rows = (
            db.query(Conversation.ecosystem_id, func.count(Conversation.id))
            .filter(Conversation.ecosystem_id.in_(ecosystem_ids))
            .group_by(Conversation.ecosystem_id)
            .all()
        )
        for eco_id, cnt in conv_rows:
            conv_map[int(eco_id)] = int(cnt or 0)

    config_manager = CascadingConfigManager(db)

    # Build results
    results = []
    for eco in ecosystems:
        membership_role = memberships.get(eco.id) if memberships else None
        is_member = membership_role is not None

        # Superusers have implicit access
        viewer_membership = membership_role
        if user and user.is_superuser and not is_member:
            viewer_membership = "superuser"

        eco_counts = counts.get(eco.id, {"agent_count": 0, "member_count": 0, "content_count": 0})
        eco_health = degradation.get(
            eco.id,
            {
                "status": "healthy",
                "reason": None,
                "is_degraded": False,
                "sources": [],
                "health_detail": None,
            },
        )
        participation_policy, _, _ = config_manager.get_participation_config(eco.id)
        participation_state = build_viewer_participation_state(
            participation_policy,
            is_authenticated=user is not None,
            is_member=is_member,
        )

        result = {
            "id": eco.id,
            "slug": eco.slug,
            "name": eco.name,
            "description": eco.description,
            "logo_url": eco.logo_url,
            "cover_photo_url": eco.cover_photo_url,
            "access_level": eco.access_level,
            "listed": eco.listed,
            "featured": eco.featured,
            "categories": eco.categories or [],
            "tags": eco.tags or [],
            "view_count": eco.view_count or 0,
            "created_at": eco.created_at.isoformat() if eco.created_at else None,
            "is_platform": eco.is_platform,
            "verified": bool(eco.verified),
            "indexable": bool(eco.indexable),
            "interaction_policy": eco.interaction_policy,
            "rate_limits": eco.rate_limits,
            "fork_policy": eco.fork_policy,

            # Viewer context
            "viewer_membership": viewer_membership,
            "is_member": is_member,
            "viewer_can_join": bool(participation_state.get("can_join_directly")),
            "participation_policy": participation_policy,
            "participation_state": participation_state,

            # Counts
            "agent_count": eco_counts["agent_count"],
            "member_count": eco_counts["member_count"],
            "content_count": eco_counts["content_count"],
            "workflow_count": workflow_map.get(eco.id, 0),
            "conversation_count": conv_map.get(eco.id, 0),

            # Health
            "health_status": eco_health["status"],
            "health_reason": eco_health["reason"],
            "health_detail": eco_health.get("health_detail"),
            "is_degraded": eco_health["is_degraded"],
            "health_sources": eco_health.get("sources") or [],
        }
        results.append(result)

    return results


def build_accessible_agents_query(db: Session, user: Optional[User], ecosystem_id: Optional[int] = None):
    """
    Build a query for agents the user can access.

    - Anonymous: public, listed agents from public ecosystems
    - Authenticated: public agents + agents from member ecosystems
    - Superuser: all agents
    """
    # Base query - enabled agents plus degraded agents that remain viewable.
    base_query = db.query(Agent).filter(
        or_(
            Agent.enabled == True,
            Agent.id.in_(_viewable_agent_ids_subquery(db)),
        )
    )

    if ecosystem_id:
        base_query = base_query.filter(Agent.ecosystem_id == ecosystem_id)

    if user is None:
        # Anonymous: only public, listed agents from public ecosystems
        public_ecosystem_ids = db.query(Ecosystem.id).filter(
            or_(
                Ecosystem.is_active == True,
                Ecosystem.id.in_(_viewable_ecosystem_ids_subquery(db)),
            ),
            Ecosystem.listed == True,
            Ecosystem.access_level == "public"
        ).subquery()

        return base_query.filter(
            Agent.listed == True,
            Agent.access_level.in_(["public", "inherit"]),
            Agent.ecosystem_id.in_(public_ecosystem_ids)
        )

    if user.is_superuser:
        # Superuser: all enabled agents
        return base_query

    # Authenticated user
    user_ecosystem_ids = get_user_ecosystem_ids(db, user.id)

    # Public ecosystems
    public_ecosystem_ids = db.query(Ecosystem.id).filter(
        or_(
            Ecosystem.is_active == True,
            Ecosystem.id.in_(_viewable_ecosystem_ids_subquery(db)),
        ),
        Ecosystem.listed == True,
        Ecosystem.access_level.in_(["public", "authenticated"])
    ).subquery()

    if not user_ecosystem_ids:
        # No memberships - just public agents
        return base_query.filter(
            Agent.listed == True,
            Agent.access_level.in_(["public", "authenticated", "inherit"]),
            Agent.ecosystem_id.in_(public_ecosystem_ids)
        )

    # Can see: public listed OR from member ecosystems
    return base_query.filter(
        or_(
            # Public/authenticated listed agents from public ecosystems
            (Agent.listed == True) &
            (Agent.access_level.in_(["public", "authenticated", "inherit"])) &
            (Agent.ecosystem_id.in_(public_ecosystem_ids)),
            # Agents from member ecosystems (including unlisted)
            Agent.ecosystem_id.in_(user_ecosystem_ids)
        )
    )


def enrich_agent_with_membership(
    agent: Agent,
    user: Optional[User],
    db: Session,
) -> Dict[str, Any]:
    """
    Enrich agent data with viewer's ecosystem membership context.

    Agent identity + ecosystem fields go through
    `AgentSnapshot.build_for_api().to_public_api()` so the response shape
    stays in lockstep with `DiscoverAgentResponse` and the rest of the
    snapshot-based renderers.

    Viewer-specific fields (`viewer_ecosystem_membership`, `is_ecosystem_member`)
    are added here rather than in the snapshot — they're caller-context, not
    state-of-the-agent.

    NOTE: This function makes queries per agent. For batch operations,
    use enrich_agents_batch() instead to avoid N+1 query problems.
    """
    from modules.snapshots import AgentSnapshot

    snap = AgentSnapshot.build_for_api(db, agent)
    result = snap.to_public_api()

    # Default viewer context
    result["viewer_ecosystem_membership"] = None
    result["is_ecosystem_member"] = False

    # Add viewer's ecosystem membership context
    if user and agent.ecosystem_id:
        membership_role = get_user_membership(db, user.id, agent.ecosystem_id)
        result["viewer_ecosystem_membership"] = membership_role
        result["is_ecosystem_member"] = membership_role is not None

        if user.is_superuser and not result["is_ecosystem_member"]:
            result["viewer_ecosystem_membership"] = "superuser"

    return result


def enrich_agents_batch(
    agents: List[Agent],
    user: Optional[User],
    db: Session,
) -> List[Dict[str, Any]]:
    """
    Enrich multiple agents with ecosystem membership context using batched queries.

    Optimized for the discover-list path (up to 100 agents per page). Uses
    `AgentSnapshot.build_for_api()` per agent — which skips ALL resolvers
    (model/tools/capabilities/memory/voice/policy) and only does an
    ecosystem lookup. The batch `db.query(Ecosystem).filter(...).all()`
    below warms SQLAlchemy's session cache so each per-agent snapshot's
    ecosystem lookup hits the cache instead of issuing another query.

    Net cost vs. the legacy hand-rolled version: 2 batch queries + N
    cached-object lookups. Same N+1 protection.
    """
    if not agents:
        return []

    from modules.snapshots import AgentSnapshot

    # Get unique ecosystem IDs
    ecosystem_ids = list(set(a.ecosystem_id for a in agents if a.ecosystem_id))

    # Batch fetch ecosystems — warms the session cache so each per-agent
    # `db.get(Ecosystem, id)` inside the snapshot returns the cached
    # object without issuing another query.
    if ecosystem_ids:
        db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).all()

    # Batch fetch memberships
    memberships = {}
    if user and not user.is_superuser and ecosystem_ids:
        memberships = get_user_memberships_batch(db, user.id, ecosystem_ids)

    # Build results
    results = []
    for agent in agents:
        snap = AgentSnapshot.build_for_api(db, agent)
        result = snap.to_public_api()

        membership_role = memberships.get(agent.ecosystem_id) if memberships else None
        is_member = membership_role is not None

        viewer_membership = membership_role
        if user and user.is_superuser and not is_member:
            viewer_membership = "superuser"

        result["viewer_ecosystem_membership"] = viewer_membership
        result["is_ecosystem_member"] = is_member

        results.append(result)

    return results


def _build_discover_agent_payload(
    db: Session,
    agent: Agent,
    current_user: Optional[User],
    ip_address: Optional[str],
) -> Dict[str, Any]:
    """Build a discovery-safe, viewer-specific agent payload."""
    checker = AccessPolicyChecker(db)
    perms = checker.can_access(agent, current_user, ip_address)
    payload = checker.build_public_agent_payload(agent, current_user, ip_address, perms)

    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
    payload["ecosystem_id"] = agent.ecosystem_id
    payload["ecosystem_slug"] = ecosystem.slug if ecosystem else None
    payload["ecosystem_name"] = ecosystem.name if ecosystem else None
    return payload


def attach_viewer_context_to_discover_agent_payloads(
    db: Session,
    current_user: Optional[User],
    payloads: List[Dict[str, Any]],
) -> None:
    """
    Set viewer_ecosystem_membership and is_ecosystem_member on each agent payload (batched).

    Matches discover_agent_detail semantics: superusers are always is_ecosystem_member with
    role from membership or 'superuser'.
    """
    if not payloads:
        return
    for p in payloads:
        p["viewer_ecosystem_membership"] = None
        p["is_ecosystem_member"] = False
    if not current_user:
        return
    ecosystem_ids = [eid for eid in {p.get("ecosystem_id") for p in payloads} if eid is not None]
    if not ecosystem_ids:
        return
    memberships = get_user_memberships_batch(db, current_user.id, ecosystem_ids)
    for p in payloads:
        eid = p.get("ecosystem_id")
        if not eid:
            continue
        role = memberships.get(eid)
        if current_user.is_superuser:
            p["is_ecosystem_member"] = True
            p["viewer_ecosystem_membership"] = role or "superuser"
        else:
            p["is_ecosystem_member"] = role is not None
            p["viewer_ecosystem_membership"] = role


# ---------------------------------------------------------------------------
# ECOSYSTEM DISCOVERY ENDPOINTS
# ---------------------------------------------------------------------------

@router.get("/ecosystems")
async def discover_ecosystems(
    request: Request,
    skip: int = Query(0, ge=0, description="Number of results to skip"),
    limit: int = Query(20, ge=1, le=100, description="Number of results to return"),
    category: Optional[str] = Query(None, description="Filter by category"),
    tags: Optional[List[str]] = Query(None, description="Filter by tags"),
    search: Optional[str] = Query(None, description="Search query"),
    sort_by: str = Query("recent", pattern="^(recent|popular|alphabetical|featured)$"),
    member_only: bool = Query(False, description="Show only ecosystems user is a member of"),
    featured_only: bool = Query(False, description="Show only featured ecosystems"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover ecosystems based on user's access permissions.

    - Anonymous: public ecosystems only
    - Authenticated: public + ecosystems user is a member of
    - Superuser: all active ecosystems

    Returns ecosystems with membership indicators showing the viewer's
    relationship to each ecosystem.
    """
    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem_browse",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=current_user
    )

    # Build query based on user permissions
    query = build_accessible_ecosystems_query(db, current_user)

    # Filter to only member ecosystems if requested.
    # `member_only=True` means "ecosystems where I have a UserEcosystemMembership
    # row" — a deliberately stricter cut than "ecosystems I can access". A
    # superuser implicitly has access to everything, but only carries
    # membership in the handful they actually joined; the My-Ecosystems tab
    # is meant to surface that handful, not the whole catalog. The previous
    # branch short-circuited superusers (returning every accessible ecosystem)
    # which made the audit observe identical results between Recent and My
    # Ecosystems when signed in as superadmin — FRONTEND_AUDIT_2026_06_04.md
    # finding #3.
    if member_only:
        if current_user is None:
            # Anonymous users have no memberships - return empty
            query = query.filter(sql_false())  # Return empty result set
        else:
            user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
            if user_ecosystem_ids:
                query = query.filter(Ecosystem.id.in_(user_ecosystem_ids))
            else:
                # User has no memberships - return empty
                query = query.filter(sql_false())

    # Filter to only featured ecosystems if requested
    if featured_only:
        query = query.filter(Ecosystem.featured == True)

    # Filter by category
    if category:
        query = query.filter(Ecosystem.categories.contains([category]))

    # Filter by tags
    if tags:
        query = query.filter(Ecosystem.tags.overlap(tags))

    # Search
    if search:
        _search = build_discovery_search("ecosystem", search)
        if _search is not None:
            query = query.filter(_search)

    # Sorting
    if sort_by == "recent":
        query = query.order_by(desc(Ecosystem.created_at))
    elif sort_by == "popular":
        query = query.order_by(desc(Ecosystem.view_count))
    elif sort_by == "alphabetical":
        query = query.order_by(Ecosystem.name.asc())
    elif sort_by == "featured":
        query = query.order_by(desc(Ecosystem.featured), desc(Ecosystem.view_count))

    # Get total count
    total = query.count()

    # Paginate
    ecosystems = query.offset(skip).limit(limit).all()

    # Enrich with membership context using batched queries (avoids N+1)
    results = enrich_ecosystems_batch(ecosystems, current_user, db)
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    for ecosystem, result in zip(ecosystems, results):
        perms = checker.can_access(ecosystem, current_user, ip_address)
        interaction_result = checker.can_interact(ecosystem, current_user, "chat", ip_address)
        result["can_interact"] = interaction_result.allowed
        result["interaction_reason"] = None if interaction_result.allowed else interaction_result.reason
        result["can_fork"] = perms.fork
        result["can_rate"] = perms.rate
        result["rate_limited"] = perms.rate_limited

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "authenticated": current_user is not None,
        "results": results
    }


@router.get("/ecosystems/{ecosystem_slug}")
async def discover_ecosystem_detail(
    request: Request,
    ecosystem_slug: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a specific ecosystem.

    Access is granted if:
    - Ecosystem is public and listed
    - User is a member of the ecosystem
    - User is a superuser
    """
    # Find ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=current_user
    )

    # Check access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(ecosystem, current_user, ip_address)

    # If standard access check fails, check membership
    can_access = perms.view
    if not can_access and current_user:
        membership = get_user_membership(db, current_user.id, ecosystem.id)
        can_access = membership is not None or current_user.is_superuser

    if not can_access:
        raise HTTPException(status_code=403, detail="Access denied")

    # Increment view count
    ecosystem.view_count = (ecosystem.view_count or 0) + 1
    db.commit()

    # Build response with full details
    result = enrich_ecosystem_with_membership(ecosystem, current_user, db)

    # Add additional detail fields
    result["interaction_policy"] = ecosystem.interaction_policy
    result["fork_policy"] = ecosystem.fork_policy
    result["rate_limits"] = ecosystem.rate_limits
    # `theme` is stored under ecosystem.settings, not as a dedicated column.
    result["theme"] = (ecosystem.settings or {}).get("theme") if isinstance(ecosystem.settings, dict) else None
    result["settings"] = ecosystem.settings
    result["primary_agent_id"] = ecosystem.primary_agent_id

    # Permissions for this viewer
    interaction_result = checker.can_interact(ecosystem, current_user, "chat", ip_address)
    result["can_interact"] = interaction_result.allowed
    result["interaction_reason"] = None if interaction_result.allowed else interaction_result.reason
    result["can_fork"] = perms.fork
    result["can_rate"] = perms.rate
    result["can_edit"] = perms.edit

    # Top-N members, with rich role info for MembershipBadge rendering.
    # Ordered by access_tier seniority (owner → viewer) then join date so
    # the most authoritative voices surface first.  Individual user privacy
    # is respected at the per-profile level; this list shows ecosystem
    # membership which is a property of the ecosystem, not the user.
    result["members"] = list_public_ecosystem_members(db, ecosystem.id, limit=12)

    return result


@router.get("/ecosystems/{ecosystem_slug}/agents")
async def discover_ecosystem_agents(
    request: Request,
    ecosystem_slug: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get agents in an ecosystem based on user's access permissions.

    If the user is a member of the ecosystem, they can see all agents
    (including unlisted ones). Otherwise, only public listed agents are shown.
    """
    # Find ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=current_user
    )

    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, current_user, ip_address)

    # Determine if user has member-level access
    is_member = False
    if current_user:
        membership = get_user_membership(db, current_user.id, ecosystem.id)
        is_member = membership is not None or current_user.is_superuser

    can_access_ecosystem = eco_perms.view or is_member
    if not can_access_ecosystem:
        raise HTTPException(status_code=403, detail="Access denied")

    # Build query
    query = db.query(Agent).filter(
        Agent.ecosystem_id == ecosystem.id,
        Agent.enabled == True
    )

    # If not a member, only show public listed agents
    if not is_member:
        query = query.filter(
            Agent.listed == True
        )

    # Search
    if search:
        _search = build_discovery_search("agent", search)
        if _search is not None:
            query = query.filter(_search)

    # Sort by name
    query = query.order_by(Agent.name.asc())

    # Count and paginate
    agents = query.all()
    results = [
        _build_discover_agent_payload(db, agent, current_user, ip_address)
        for agent in agents
        if checker.can_access(agent, current_user, ip_address).view
    ]
    total = len(results)
    results = results[skip:skip + limit]

    attach_viewer_context_to_discover_agent_payloads(db, current_user, results)

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "ecosystem_slug": ecosystem_slug,
        "viewer_is_member": is_member,
        "results": results
    }


@router.get("/ecosystems/{ecosystem_slug}/content")
async def discover_ecosystem_content(
    request: Request,
    ecosystem_slug: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    category: Optional[str] = Query(None, description="Filter by category slug"),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get content in an ecosystem based on user's access permissions.

    Members see all content including members-only content.
    Non-members see only public content.
    """
    # Find ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=current_user
    )

    # Check ecosystem access
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    eco_perms = checker.can_access(ecosystem, current_user, ip_address)

    # Determine if user has member-level access
    is_member = False
    if current_user:
        membership = get_user_membership(db, current_user.id, ecosystem.id)
        is_member = membership is not None or current_user.is_superuser

    can_access_ecosystem = eco_perms.view or is_member
    if not can_access_ecosystem:
        raise HTTPException(status_code=403, detail="Access denied")

    # Build query. Only return rows with a PUBLISHED Summary so every visible
    # card is clickable — the detail endpoint requires one (see public/content.py).
    published_summary_exists = (
        db.query(Summary.id)
        .filter(
            Summary.subject_type.in_(("document", "content")),
            Summary.subject_id == Content.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .exists()
    )
    query = (
        db.query(Content, ContentCategory)
        .outerjoin(ContentCategory, Content.category_id == ContentCategory.id)
        .filter(Content.ecosystem_id == ecosystem.id)
        .filter(published_summary_exists)
    )

    # Resolve inherited access through the ecosystem access policy.
    inherited_public_levels = ["public"]
    if current_user is not None:
        inherited_public_levels.append("authenticated")

    if not is_member:
        visible_levels = ["public"]
        if ecosystem.access_level in inherited_public_levels:
            visible_levels.append("inherit")
        if current_user is not None and ecosystem.access_level == "authenticated":
            visible_levels.append("authenticated")
        query = query.filter(Content.access_level.in_(visible_levels))
    else:
        # Members can see public/member content plus inherited ecosystem-scoped content.
        query = query.filter(Content.access_level.in_(["inherit", "public", "members", "authenticated"]))

    # Filter by category slug
    if category:
        query = query.filter(ContentCategory.slug == category)

    # Search
    if search:
        _search = build_discovery_search("content", search)
        if _search is not None:
            query = query.filter(_search)

    # Sort by created date
    query = query.order_by(desc(Content.uploaded_at))

    # Count and paginate
    total = query.count()
    rows = query.offset(skip).limit(limit).all()

    # Batch fetch summaries
    content_ids = [item.id for (item, _cat) in rows]
    summaries: Dict[int, Summary] = {}
    if content_ids:
        summary_records = db.query(Summary).filter(
            Summary.subject_type.in_(("document", "content")),
            Summary.subject_id.in_(content_ids),
            Summary.status.notin_(["draft", "archived"]),
        ).all()
        # Public discovery surface: only attach summaries whose stamped
        # visibility is public. The content row itself is independently
        # gated by Content.access_level / AccessPolicyChecker upstream;
        # this is a separate gate on the attached summary metadata so a
        # public listing of content doesn't leak an ecosystem-private
        # summary alongside the public row.
        from modules.security.visibility_classifier import (
            summary_visible_in_context,
        )
        summaries = {
            s.subject_id: s
            for s in summary_records
            if summary_visible_in_context(s, context_visibility="public")
        }

    # Batch fetch author users
    author_user_ids = list({
        getattr(item, "created_by_user_id", None)
        for (item, _cat) in rows
        if getattr(item, "created_by_user_id", None)
    })
    author_users = {}
    if author_user_ids:
        users = db.query(User).filter(User.id.in_(author_user_ids)).all()
        author_users = {
            u.id: {
                "id": u.id,
                "display_name": getattr(u, "display_name", None) or u.email.split("@")[0],
                "avatar_url": getattr(u, "avatar_url", None),
            }
            for u in users
        }

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)

    # Build results
    results = []
    for (item, cat) in rows:
        summary = summaries.get(item.id)
        # Align with public content: explicit author first, then legacy/seed agent_id association.
        author_agent_id = getattr(item, "created_by_agent_id", None) or getattr(item, "agent_id", None)
        author_user_id = getattr(item, "created_by_user_id", None)
        author_agent = None
        if author_agent_id:
            raw_author_agent = db.query(Agent).filter(Agent.id == author_agent_id).first()
            if raw_author_agent:
                author_perms = checker.can_access(raw_author_agent, current_user, ip_address)
                if author_perms.view:
                    author_payload = checker.build_public_agent_payload(
                        raw_author_agent, current_user, ip_address, author_perms
                    )
                    author_agent = {
                        "id": author_payload.get("id"),
                        "slug": author_payload.get("slug"),
                        "name": author_payload.get("name"),
                        "display_name": author_payload.get("display_name"),
                        "avatar_url": author_payload.get("avatar_url"),
                        "chat_enabled": author_payload.get("chat_enabled"),
                        "can_chat": author_payload.get("can_chat"),
                        "chat_policy": author_payload.get("chat_policy"),
                        "chat_unavailable_reason": author_payload.get("chat_unavailable_reason"),
                    }
        author_user = author_users.get(author_user_id) if author_user_id else None

        results.append({
            "id": item.id,
            "slug": item.slug,
            "filename": item.filename,
            "mime_type": _mime_from_filename(item.filename),
            "access_level": item.access_level,
            "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
            # Content table has no `created_at`; use uploaded_at as the
            # canonical timestamp so client code using either field works.
            "created_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
            "category": cat.name if cat else item.category,
            "category_slug": cat.slug if cat else item.category,
            "ecosystem_id": ecosystem.id,
            "ecosystem_slug": ecosystem.slug,
            "ecosystem_name": ecosystem.name,
            "title": summary.title if summary else None,
            "summary": {
                "title": summary.title,
                # one_liner / hero_image_url are not Summary columns; surface
                # from extended_data JSON if a generator stored them there.
                "one_liner": (summary.extended_data or {}).get("one_liner") if summary else None,
                "summary": summary.summary,
            } if summary else None,
            "hero_image_url": (summary.extended_data or {}).get("hero_image_url") if summary else None,
            "author_agent": author_agent,
            "author_user": author_user,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "ecosystem_slug": ecosystem_slug,
        "viewer_is_member": is_member,
        "results": results
    }


# ---------------------------------------------------------------------------
# AGENT DISCOVERY ENDPOINTS
# ---------------------------------------------------------------------------

@router.get("/agents")
async def discover_agents(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    ecosystem_slug: Optional[str] = Query(None, description="Filter by ecosystem"),
    search: Optional[str] = Query(None, description="Search query"),
    sort_by: str = Query("name", pattern="^(name|recent|popular|featured|alphabetical)$"),
    member_only: bool = Query(False, description="Show only agents from member ecosystems"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover agents based on user's access permissions.

    - Anonymous: public agents from public ecosystems
    - Authenticated: public agents + agents from member ecosystems
    - Superuser: all enabled agents

    Returns agents with ecosystem membership indicators.
    """
    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="agent_browse",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=current_user
    )

    # Handle ecosystem filter
    ecosystem_id = None
    if ecosystem_slug:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if ecosystem:
            ecosystem_id = ecosystem.id

    # Build query based on user permissions
    query = build_accessible_agents_query(db, current_user, ecosystem_id)
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)

    # Filter to only agents from member ecosystems if requested.
    # Same semantics as the ecosystems endpoint: member_only = "ecosystems I
    # explicitly joined", not "ecosystems I can access". Don't short-circuit
    # superusers — see ecosystems endpoint above + FRONTEND_AUDIT_2026_06_04.md
    # finding #3.
    if member_only:
        if current_user is None:
            # Anonymous users have no memberships - return empty
            query = query.filter(sql_false())  # Return empty result set
        else:
            user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
            if user_ecosystem_ids:
                query = query.filter(Agent.ecosystem_id.in_(user_ecosystem_ids))
            else:
                # User has no memberships - return empty
                query = query.filter(sql_false())

    # Search
    if search:
        _search = build_discovery_search("agent", search)
        if _search is not None:
            query = query.filter(_search)

    # Sorting
    if sort_by in ("name", "alphabetical"):
        query = query.order_by(Agent.name.asc())
    elif sort_by == "recent":
        query = query.order_by(desc(Agent.created_at))
    elif sort_by == "featured":
        query = query.order_by(desc(Agent.featured), desc(Agent.view_count), Agent.name.asc())
    elif sort_by == "popular":
        query = query.order_by(desc(Agent.view_count))
    else:
        query = query.order_by(desc(Agent.view_count))

    # Count and paginate
    agents = query.all()
    results = [
        _build_discover_agent_payload(db, agent, current_user, ip_address)
        for agent in agents
        if checker.can_access(agent, current_user, ip_address).view
    ]
    total = len(results)
    results = results[skip:skip + limit]

    attach_viewer_context_to_discover_agent_payloads(db, current_user, results)

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "authenticated": current_user is not None,
        "results": results
    }


@router.get("/agents/{agent_slug}/modalities")
async def discover_agent_modalities(
    request: Request,
    agent_slug: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Public, viewer-gated modalities for an agent — drives the conversation
    launchpad on the logged-out discover chat (and authenticated non-members).

    Members/superusers get the full set; everyone else gets the agent's public
    modality policy (cost/side-effecting modes flagged ``requires_auth`` so the
    UI shows them locked, not hidden). See
    ``modules/agents/public_modality_policy.py``.
    """
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    await rate_limit_public_endpoint(
        request,
        resource_type="agent",
        resource_id=agent.id,
        interaction_type="view",
        user=current_user,
    )

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(agent, current_user, ip_address)
    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    is_member = False
    if current_user:
        membership = get_user_membership(db, current_user.id, agent.ecosystem_id)
        is_member = membership is not None or bool(current_user.is_superuser)

    from modules.agents.public_modality_policy import (
        gate_modalities_for_public,
        mark_unrestricted,
        resolve_public_modality_keys,
    )
    from modules.agents.start_experience import get_agent_start_experience
    from modules.models import Ecosystem
    from modules.services.agent_modality_service import resolve_agent_modalities

    modalities = resolve_agent_modalities(db, agent, ecosystem_id=agent.ecosystem_id)
    if is_member:
        modalities = mark_unrestricted(modalities)
    else:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
        allowed = resolve_public_modality_keys(agent, ecosystem)
        modalities = gate_modalities_for_public(modalities, allowed)

    return {
        "agent_id": agent.id,
        "start_experience": get_agent_start_experience(db, agent),
        "modalities": modalities,
        "viewer": "member" if is_member else "public",
    }


@router.get("/agents/{agent_slug}")
async def discover_agent_detail(
    request: Request,
    agent_slug: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a specific agent.

    Access is granted if:
    - Agent is public and listed
    - User is a member of the agent's ecosystem
    - User is a superuser
    """
    # Find agent
    agent = db.query(Agent).filter(Agent.slug == agent_slug).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Rate limiting
    await rate_limit_public_endpoint(
        request,
        resource_type="agent",
        resource_id=agent.id,
        interaction_type="view",
        user=current_user
    )

    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)
    perms = checker.can_access(agent, current_user, ip_address)
    if not perms.view:
        raise HTTPException(status_code=403, detail="Access denied")

    is_member = False
    if current_user:
        membership = get_user_membership(db, current_user.id, agent.ecosystem_id)
        is_member = membership is not None
        if current_user.is_superuser and not is_member:
            is_member = True

    # Increment view count
    agent.view_count = (agent.view_count or 0) + 1
    db.commit()

    # Build response
    result = _build_discover_agent_payload(db, agent, current_user, ip_address)
    result["viewer_ecosystem_membership"] = None
    result["is_ecosystem_member"] = False
    if current_user:
        membership = get_user_membership(db, current_user.id, agent.ecosystem_id)
        result["viewer_ecosystem_membership"] = membership or ("superuser" if current_user.is_superuser else None)
        result["is_ecosystem_member"] = membership is not None or current_user.is_superuser

    # Add additional detail fields
    result["persona"] = agent.persona
    result["enabled"] = agent.enabled
    result["provider"] = agent.provider
    result["model"] = agent.model
    result["view_count"] = agent.view_count or 0
    result["created_at"] = agent.created_at.isoformat() if agent.created_at else None
    result["updated_at"] = agent.updated_at.isoformat() if agent.updated_at else None

    # Capabilities (if member or superuser)
    if is_member or (current_user and current_user.is_superuser):
        result["capabilities"] = agent.capabilities
        result["tools"] = agent.tools

    return result


# ---------------------------------------------------------------------------
# JOB DISCOVERY ENDPOINTS
# ---------------------------------------------------------------------------

class DiscoverJobResponse(BaseModel):
    """Job response with viewer's ecosystem membership context."""
    id: int
    slug: str
    display_name: str
    description: Optional[str] = None
    category: Optional[str] = None
    # Optional generated image for cards/detail pages. Nullable — the
    # frontend falls back to the existing category-emoji renderer when
    # missing. Mirrors the avatar_url pattern on agents.
    icon_url: Optional[str] = None
    visibility: str
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None

    # Counts
    install_count: int = 0
    agent_count: int = 0
    ecosystem_count: int = 0
    tool_count: int = 0
    scheduled_task_count: int = 0
    enabled_task_count: int = 0

    # Viewer context
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False

    # Summary
    summary: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True


class DiscoverJobDetailResponse(DiscoverJobResponse):
    """Extended job response for detail view."""
    tool_policy: Optional[Dict[str, Any]] = None
    capabilities_required: Optional[List[str]] = None
    author: Optional[str] = None
    version: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    # Latest release info
    latest_release_version: Optional[str] = None
    latest_release_date: Optional[str] = None

    # Scheduled tasks (from manifest)
    scheduled_tasks: Optional[List[Dict[str, Any]]] = None


@router.get("/jobs")
async def discover_jobs(
    request: Request,
    search: Optional[str] = Query(None, description="Search by name or description"),
    category: Optional[str] = Query(None, description="Filter by category"),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical|featured)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    member_only: bool = Query(False, description="Show only jobs from member ecosystems"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover job templates based on user's access permissions.

    - Anonymous: public job templates only
    - Authenticated: public + ecosystem-scoped jobs from member ecosystems
    - Superuser: all published jobs

    Returns jobs with ecosystem membership indicators.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="jobs_catalog",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=current_user,
    )

    # Base query - exclude superuser_only jobs
    query = (
        db.query(JobTemplate)
        .filter(JobTemplate.visibility != "superuser_only")
        .filter(JobTemplate.is_published == True)  # noqa: E712
    )

    # Filter by member ecosystems if requested
    if member_only:
        if current_user is None:
            query = query.filter(sql_false())  # Return empty result set
        elif not current_user.is_superuser:
            user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
            if user_ecosystem_ids:
                # Show ecosystem-scoped jobs from member ecosystems
                query = query.filter(
                    JobTemplate.visibility == "ecosystem",
                    JobTemplate.owner_ecosystem_id.in_(user_ecosystem_ids)
                )
            else:
                query = query.filter(sql_false())

    # For authenticated non-superusers, also show ecosystem-scoped jobs they have access to
    if current_user and not current_user.is_superuser and not member_only:
        user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
        if user_ecosystem_ids:
            # Public OR ecosystem-scoped from member ecosystems
            query = query.filter(
                or_(
                    JobTemplate.visibility == "public",
                    (JobTemplate.visibility == "ecosystem") &
                    (JobTemplate.owner_ecosystem_id.in_(user_ecosystem_ids))
                )
            )
        else:
            query = query.filter(JobTemplate.visibility == "public")
    elif current_user is None:
        # Anonymous users only see public jobs
        query = query.filter(JobTemplate.visibility == "public")

    # Search filter
    if search:
        _search = build_discovery_search("job", search)
        if _search is not None:
            query = query.filter(_search)

    # Category filter
    if category:
        query = query.filter(JobTemplate.category == category)

    # Get total count before pagination
    total = query.count()

    # Sorting
    if sort_by == "alphabetical":
        query = query.order_by(JobTemplate.display_name.asc())
    elif sort_by == "recent":
        query = query.order_by(JobTemplate.created_at.desc())
    else:  # popular - by install count
        install_count_subq = (
            db.query(
                JobRelease.template_id,
                func.count(JobInstall.id).label("install_count"),
            )
            .join(JobInstall, JobInstall.release_id == JobRelease.id)
            .group_by(JobRelease.template_id)
            .subquery()
        )
        query = (
            query.outerjoin(install_count_subq, JobTemplate.id == install_count_subq.c.template_id)
            .order_by(func.coalesce(install_count_subq.c.install_count, 0).desc(), JobTemplate.display_name.asc())
        )

    # Apply pagination
    templates = query.offset(skip).limit(limit).all()

    # Batch fetch data to avoid N+1
    template_ids = [t.id for t in templates]
    ecosystem_ids = list(set(t.owner_ecosystem_id for t in templates if t.owner_ecosystem_id))

    # Batch fetch counts
    counts = get_job_counts_batch(db, template_ids)

    # Batch fetch ecosystem info
    ecosystem_info = get_ecosystem_info_batch(db, ecosystem_ids) if ecosystem_ids else {}

    # Batch fetch memberships
    memberships = {}
    if current_user and not current_user.is_superuser and ecosystem_ids:
        memberships = get_user_memberships_batch(db, current_user.id, ecosystem_ids)

    # Batch fetch summaries
    summaries_by_id: Dict[int, Summary] = {}
    if template_ids:
        summary_records = (
            db.query(Summary)
            .filter(
                Summary.subject_type == "job_template",
                Summary.subject_id.in_(template_ids),
                Summary.status.notin_(["draft", "archived"]),
            )
            .all()
        )
        # Public discovery surface: drop any summary whose stamped
        # visibility isn't public-safe. JobTemplate.visibility is already
        # filtered upstream; this is the parallel gate on attached summary
        # text so an ecosystem-only summary doesn't leak via a public
        # template's listing card.
        from modules.security.visibility_classifier import (
            summary_visible_in_context,
        )
        summaries_by_id = {
            s.subject_id: s
            for s in summary_records
            if summary_visible_in_context(s, context_visibility="public")
        }

    # Build response
    results = []
    for template in templates:
        template_counts = counts.get(template.id, {"install_count": 0, "agent_count": 0, "ecosystem_count": 0})
        eco_info = ecosystem_info.get(template.owner_ecosystem_id, {}) if template.owner_ecosystem_id else {}

        # Viewer membership context
        membership_ctx = get_viewer_membership_context(
            current_user,
            template.owner_ecosystem_id or 0,
            memberships
        ) if template.owner_ecosystem_id else {"viewer_ecosystem_membership": None, "is_ecosystem_member": False}

        # Count tools from tool_policy
        tool_policy = template.tool_policy or {}
        tool_count = len(tool_policy.get("always_include") or [])

        # Get scheduled task counts from latest release
        scheduled_task_count = 0
        enabled_task_count = 0
        try:
            latest_release = (
                db.query(JobRelease.manifest_json)
                .filter(JobRelease.template_id == template.id)
                .order_by(JobRelease.created_at.desc())
                .first()
            )
            if latest_release and latest_release[0]:
                scheduled_tasks = latest_release[0].get("scheduled_tasks", [])
                scheduled_task_count = len(scheduled_tasks)
                enabled_task_count = sum(1 for t in scheduled_tasks if isinstance(t, dict) and t.get("enabled"))
        except Exception as e:
            logger.warning(f"Failed to parse scheduled_tasks for job template {template.id}: {e}")

        # Get summary if available
        summary = summaries_by_id.get(template.id)
        summary_data = None
        if summary:
            summary_data = {
                "title": summary.title,
                "summary": summary.summary,
                "key_points": summary.key_points,
                "tags": summary.tags,
                "use_cases": (summary.extended_data or {}).get("use_cases", []),
            }

        results.append({
            "id": template.id,
            "slug": template.slug,
            "display_name": template.display_name,
            "description": template.description,
            "category": template.category,
            "icon_url": getattr(template, "icon_url", None),
            "visibility": template.visibility,
            "ecosystem_id": template.owner_ecosystem_id,
            "ecosystem_slug": eco_info.get("slug"),
            "ecosystem_name": eco_info.get("name"),
            "install_count": template_counts["install_count"],
            "agent_count": template_counts["agent_count"],
            "ecosystem_count": template_counts["ecosystem_count"],
            "tool_count": tool_count,
            "scheduled_task_count": scheduled_task_count,
            "enabled_task_count": enabled_task_count,
            "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
            "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
            "summary": summary_data,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "authenticated": current_user is not None,
        "results": results,
    }


@router.get("/jobs/{job_slug}")
async def discover_job_detail(
    request: Request,
    job_slug: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a specific job template.

    Access is granted if:
    - Job is public
    - User is a member of the job's ecosystem (for ecosystem-scoped jobs)
    - User is a superuser
    """
    # Find the job template
    template = db.query(JobTemplate).filter(
        JobTemplate.slug == job_slug,
        JobTemplate.is_published == True,  # noqa: E712
        JobTemplate.visibility != "superuser_only",
    ).first()

    if not template:
        raise HTTPException(status_code=404, detail="Job not found")

    # Check access
    can_access = template.visibility == "public"
    is_member = False

    if current_user:
        if current_user.is_superuser:
            can_access = True
        elif template.owner_ecosystem_id:
            membership = get_user_membership(db, current_user.id, template.owner_ecosystem_id)
            is_member = membership is not None
            if is_member:
                can_access = True

    if not can_access:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="job_detail",
        resource_id=template.id,
        interaction_type="view",
        user=current_user,
    )

    # Get counts
    counts = get_job_counts_batch(db, [template.id]).get(template.id, {})

    # Get ecosystem info
    eco_info = {}
    if template.owner_ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == template.owner_ecosystem_id).first()
        if ecosystem:
            eco_info = {"slug": ecosystem.slug, "name": ecosystem.name}

    # Get latest release
    latest_release = (
        db.query(JobRelease)
        .filter(JobRelease.template_id == template.id)
        .order_by(JobRelease.version.desc())
        .first()
    )

    # Get scheduled tasks from manifest
    scheduled_tasks = []
    if latest_release and latest_release.manifest_json:
        scheduled_tasks = latest_release.manifest_json.get("scheduled_tasks", [])

    # Get summary
    summary = (
        db.query(Summary)
        .filter(
            Summary.subject_type == "job_template",
            Summary.subject_id == template.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .first()
    )
    summary_data = None
    if summary:
        summary_data = {
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "tags": summary.tags,
        }

    # Count tools
    tool_policy = template.tool_policy or {}
    tool_count = len(tool_policy.get("always_include") or [])

    # Membership context
    membership_ctx = {"viewer_ecosystem_membership": None, "is_ecosystem_member": False}
    if current_user and template.owner_ecosystem_id:
        memberships = get_user_memberships_batch(db, current_user.id, [template.owner_ecosystem_id])
        membership_ctx = get_viewer_membership_context(current_user, template.owner_ecosystem_id, memberships)

    return {
        "id": template.id,
        "slug": template.slug,
        "display_name": template.display_name,
        "description": template.description,
        "category": template.category,
        "icon_url": getattr(template, "icon_url", None),
        "visibility": template.visibility,
        "ecosystem_id": template.owner_ecosystem_id,
        "ecosystem_slug": eco_info.get("slug"),
        "ecosystem_name": eco_info.get("name"),
        "install_count": counts.get("install_count", 0),
        "agent_count": counts.get("agent_count", 0),
        "ecosystem_count": counts.get("ecosystem_count", 0),
        "tool_count": tool_count,
        "scheduled_task_count": len(scheduled_tasks),
        "enabled_task_count": sum(1 for t in scheduled_tasks if isinstance(t, dict) and t.get("enabled")),
        "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
        "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
        "tool_policy": template.tool_policy,
        "capabilities_required": template.capabilities_required,
        "author": template.author,
        "version": latest_release.version if latest_release else None,
        "created_at": template.created_at.isoformat() if template.created_at else None,
        "updated_at": template.updated_at.isoformat() if template.updated_at else None,
        "latest_release_version": latest_release.version if latest_release else None,
        "latest_release_date": latest_release.created_at.isoformat() if latest_release and latest_release.created_at else None,
        "scheduled_tasks": scheduled_tasks,
        "summary": summary_data,
    }


@router.get("/ecosystems/{ecosystem_slug}/jobs")
async def discover_ecosystem_jobs(
    request: Request,
    ecosystem_slug: str,
    search: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get jobs available in an ecosystem.

    Members see ecosystem-scoped jobs, everyone sees public jobs.
    """
    # Find ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=current_user,
    )

    # Check if user is a member
    is_member = False
    if current_user:
        membership = get_user_membership(db, current_user.id, ecosystem.id)
        is_member = membership is not None or current_user.is_superuser

    # Build query - ecosystem-scoped jobs for this ecosystem OR public jobs
    query = db.query(JobTemplate).filter(
        JobTemplate.is_published == True,  # noqa: E712
        JobTemplate.visibility != "superuser_only",
    )

    if is_member:
        # Members see ecosystem jobs + public jobs
        query = query.filter(
            or_(
                (JobTemplate.visibility == "ecosystem") & (JobTemplate.owner_ecosystem_id == ecosystem.id),
                JobTemplate.visibility == "public"
            )
        )
    else:
        # Non-members only see public jobs
        query = query.filter(JobTemplate.visibility == "public")

    # Search
    if search:
        _search = build_discovery_search("job", search)
        if _search is not None:
            query = query.filter(_search)

    # Sort by name
    query = query.order_by(JobTemplate.display_name.asc())

    # Count and paginate
    total = query.count()
    templates = query.offset(skip).limit(limit).all()

    # Batch fetch counts
    template_ids = [t.id for t in templates]
    counts = get_job_counts_batch(db, template_ids)

    # Build results
    results = []
    for template in templates:
        template_counts = counts.get(template.id, {"install_count": 0, "agent_count": 0, "ecosystem_count": 0})
        results.append({
            "id": template.id,
            "slug": template.slug,
            "display_name": template.display_name,
            "description": template.description,
            "category": template.category,
            "visibility": template.visibility,
            "install_count": template_counts["install_count"],
            "agent_count": template_counts["agent_count"],
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "ecosystem_slug": ecosystem_slug,
        "viewer_is_member": is_member,
        "results": results,
    }


# ---------------------------------------------------------------------------
# SKILL DISCOVERY ENDPOINTS
# ---------------------------------------------------------------------------

class DiscoverSkillResponse(BaseModel):
    """Skill response with viewer's ecosystem membership context."""
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    category: Optional[str] = None
    visibility: str
    is_system: bool = False
    verified: bool = False
    featured: bool = False
    icon: Optional[str] = None   # Legacy single-glyph / MUI icon name
    # Optional generated image (distinct from ``icon``). Nullable —
    # frontend falls back to the existing emoji/icon renderer when
    # missing. Mirrors the avatar_url pattern on agents.
    icon_url: Optional[str] = None
    tags: Optional[List[str]] = None
    author: Optional[str] = None
    version: Optional[str] = None
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None

    # Counts
    execution_count: int = 0
    fork_count: int = 0
    param_count: int = 0
    required_param_count: int = 0

    # Tools
    required_tools: Optional[List[str]] = None

    # Viewer context
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False

    # Summary
    summary: Optional[Dict[str, Any]] = None

    class Config:
        from_attributes = True


class DiscoverSkillDetailResponse(DiscoverSkillResponse):
    """Extended skill response for detail view."""
    prompt_template: Optional[str] = None
    input_schema: Optional[Dict[str, Any]] = None
    output_format: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    # Source info (for forked/imported skills)
    source_skill_id: Optional[int] = None
    source_registry: Optional[str] = None


@router.get("/skills")
async def discover_skills(
    request: Request,
    search: Optional[str] = Query(None, description="Search by name or description"),
    category: Optional[str] = Query(None, description="Filter by category"),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical|featured)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    member_only: bool = Query(False, description="Show only skills from member ecosystems"),
    featured_only: bool = Query(False, description="Show only featured skills"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover skills based on user's access permissions.

    - Anonymous: public/system skills only
    - Authenticated: public/system + ecosystem-scoped skills from member ecosystems
    - Superuser: all published skills

    Returns skills with ecosystem membership indicators.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="skills_catalog",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=current_user,
    )

    # Base query - published, active, listed skills
    query = (
        db.query(Skill)
        .filter(Skill.is_published == True)  # noqa: E712
        .filter(Skill.is_active == True)  # noqa: E712
        .filter(Skill.listed == True)  # noqa: E712
    )

    # Filter by visibility based on user access
    if current_user is None:
        # Anonymous: only public/system skills
        query = query.filter(Skill.visibility.in_(["public", "system"]))
    elif current_user.is_superuser:
        # Superuser: see all (including ecosystem-scoped)
        pass
    else:
        # Authenticated: public/system + ecosystem-scoped from member ecosystems
        user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
        if user_ecosystem_ids:
            query = query.filter(
                or_(
                    Skill.visibility.in_(["public", "system"]),
                    (Skill.visibility == "ecosystem") & (Skill.ecosystem_id.in_(user_ecosystem_ids))
                )
            )
        else:
            query = query.filter(Skill.visibility.in_(["public", "system"]))

    # Filter by member ecosystems if requested
    if member_only:
        if current_user is None:
            query = query.filter(sql_false())  # Return empty result set
        elif not current_user.is_superuser:
            user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
            if user_ecosystem_ids:
                query = query.filter(
                    Skill.visibility == "ecosystem",
                    Skill.ecosystem_id.in_(user_ecosystem_ids)
                )
            else:
                query = query.filter(sql_false())

    # Filter by featured
    if featured_only:
        query = query.filter(Skill.featured == True)  # noqa: E712

    # Search filter
    if search:
        _search = build_discovery_search("skill", search)
        if _search is not None:
            query = query.filter(_search)

    # Category filter
    if category:
        query = query.filter(Skill.category == category)

    # Get total count
    total = query.count()

    # Sorting
    if sort_by == "alphabetical":
        query = query.order_by(Skill.name.asc())
    elif sort_by == "recent":
        query = query.order_by(Skill.created_at.desc())
    elif sort_by == "featured":
        query = query.order_by(Skill.featured.desc(), Skill.execution_count.desc(), Skill.name.asc())
    else:  # popular
        query = query.order_by(Skill.execution_count.desc(), Skill.name.asc())

    # Paginate
    skills = query.offset(skip).limit(limit).all()

    # Batch fetch data
    skill_ids = [s.id for s in skills]
    ecosystem_ids = list(set(s.ecosystem_id for s in skills if s.ecosystem_id))

    # Batch fetch ecosystem info
    ecosystem_info = get_ecosystem_info_batch(db, ecosystem_ids) if ecosystem_ids else {}

    # Batch fetch memberships
    memberships = {}
    if current_user and not current_user.is_superuser and ecosystem_ids:
        memberships = get_user_memberships_batch(db, current_user.id, ecosystem_ids)

    # Batch fetch summaries
    summaries_by_id: Dict[int, Summary] = {}
    if skill_ids:
        summary_records = (
            db.query(Summary)
            .filter(
                Summary.subject_type == "skill",
                Summary.subject_id.in_(skill_ids),
                Summary.status.notin_(["draft", "archived"]),
            )
            .all()
        )
        # Public discovery: drop summaries whose stamped visibility isn't
        # public-safe. See modules/security/visibility_classifier.
        from modules.security.visibility_classifier import (
            summary_visible_in_context,
        )
        summaries_by_id = {
            s.subject_id: s
            for s in summary_records
            if summary_visible_in_context(s, context_visibility="public")
        }

    # Get unique categories for filter UI
    categories = (
        db.query(Skill.category)
        .filter(Skill.visibility.in_(["public", "system"]))
        .filter(Skill.is_published == True)  # noqa: E712
        .filter(Skill.is_active == True)  # noqa: E712
        .filter(Skill.category.isnot(None))
        .distinct()
        .all()
    )
    category_list = sorted([c[0] for c in categories if c[0]])

    # Build response
    results = []
    for skill in skills:
        eco_info = ecosystem_info.get(skill.ecosystem_id, {}) if skill.ecosystem_id else {}

        # Viewer membership context
        membership_ctx = get_viewer_membership_context(
            current_user,
            skill.ecosystem_id or 0,
            memberships
        ) if skill.ecosystem_id else {"viewer_ecosystem_membership": None, "is_ecosystem_member": False}

        # Count parameters
        input_schema = skill.input_schema or {}
        param_count = len(input_schema.get("properties", {}))
        required_param_count = len(input_schema.get("required", []))

        # Get summary
        summary = summaries_by_id.get(skill.id)
        summary_data = None
        if summary:
            summary_data = {
                "title": summary.title,
                "summary": summary.summary,
                "key_points": summary.key_points,
                "tags": summary.tags,
                "use_cases": (summary.extended_data or {}).get("use_cases", []),
            }

        results.append({
            "id": skill.id,
            "slug": skill.slug,
            "name": skill.name,
            "description": skill.description,
            "category": skill.category,
            "visibility": skill.visibility,
            "is_system": skill.is_system,
            "verified": skill.verified,
            "featured": skill.featured,
            "icon": skill.icon,
            "icon_url": getattr(skill, "icon_url", None),
            "tags": skill.tags or [],
            "author": skill.author,
            "version": skill.version,
            "ecosystem_id": skill.ecosystem_id,
            "ecosystem_slug": eco_info.get("slug"),
            "ecosystem_name": eco_info.get("name"),
            "execution_count": skill.execution_count or 0,
            "fork_count": skill.fork_count or 0,
            "param_count": param_count,
            "required_param_count": required_param_count,
            "required_tools": skill.required_tools or [],
            "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
            "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
            "summary": summary_data,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "authenticated": current_user is not None,
        "categories": category_list,
        "results": results,
    }


@router.get("/skills/{skill_slug}")
async def discover_skill_detail(
    request: Request,
    skill_slug: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a specific skill.

    Access is granted if:
    - Skill is public or system
    - User is a member of the skill's ecosystem (for ecosystem-scoped skills)
    - User is a superuser
    """
    # Find the skill
    skill = (
        db.query(Skill)
        .filter(Skill.slug == skill_slug)
        .filter(Skill.is_published == True)  # noqa: E712
        .filter(Skill.is_active == True)  # noqa: E712
        .first()
    )

    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")

    # Check access
    can_access = skill.visibility in ["public", "system"]
    is_member = False

    if current_user:
        if current_user.is_superuser:
            can_access = True
        elif skill.ecosystem_id:
            membership = get_user_membership(db, current_user.id, skill.ecosystem_id)
            is_member = membership is not None
            if is_member:
                can_access = True

    if not can_access:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="skill_detail",
        resource_id=skill.id,
        interaction_type="view",
        user=current_user,
    )

    # Get ecosystem info
    eco_info = {}
    if skill.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == skill.ecosystem_id).first()
        if ecosystem:
            eco_info = {"slug": ecosystem.slug, "name": ecosystem.name}

    # Get summary
    summary = (
        db.query(Summary)
        .filter(
            Summary.subject_type == "skill",
            Summary.subject_id == skill.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .first()
    )
    summary_data = None
    if summary:
        summary_data = {
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "tags": summary.tags,
            "use_cases": (summary.extended_data or {}).get("use_cases", []),
        }

    # Membership context
    membership_ctx = {"viewer_ecosystem_membership": None, "is_ecosystem_member": False}
    if current_user and skill.ecosystem_id:
        memberships = get_user_memberships_batch(db, current_user.id, [skill.ecosystem_id])
        membership_ctx = get_viewer_membership_context(current_user, skill.ecosystem_id, memberships)

    # Count parameters
    input_schema = skill.input_schema or {}
    param_count = len(input_schema.get("properties", {}))
    required_param_count = len(input_schema.get("required", []))

    return {
        "id": skill.id,
        "slug": skill.slug,
        "name": skill.name,
        "description": skill.description,
        "category": skill.category,
        "visibility": skill.visibility,
        "is_system": skill.is_system,
        "verified": skill.verified,
        "featured": skill.featured,
        "icon": skill.icon,
        "tags": skill.tags or [],
        "author": skill.author,
        "version": skill.version,
        "ecosystem_id": skill.ecosystem_id,
        "ecosystem_slug": eco_info.get("slug"),
        "ecosystem_name": eco_info.get("name"),
        "execution_count": skill.execution_count or 0,
        "fork_count": skill.fork_count or 0,
        "param_count": param_count,
        "required_param_count": required_param_count,
        "required_tools": skill.required_tools or [],
        "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
        "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
        "prompt_template": skill.prompt_template,
        "input_schema": skill.input_schema,
        "output_format": skill.output_format,
        "created_at": skill.created_at.isoformat() if skill.created_at else None,
        "updated_at": skill.updated_at.isoformat() if skill.updated_at else None,
        "source_skill_id": skill.source_skill_id,
        "source_registry": skill.source_registry,
        "summary": summary_data,
    }


@router.get("/ecosystems/{ecosystem_slug}/skills")
async def discover_ecosystem_skills(
    request: Request,
    ecosystem_slug: str,
    search: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get skills available in an ecosystem.

    Members see ecosystem-scoped skills, everyone sees public/system skills.
    """
    # Find ecosystem
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        raise HTTPException(status_code=404, detail="Ecosystem not found")

    await rate_limit_public_endpoint(
        request,
        resource_type="ecosystem",
        resource_id=ecosystem.id,
        interaction_type="view",
        user=current_user,
    )

    # Check if user is a member
    is_member = False
    if current_user:
        membership = get_user_membership(db, current_user.id, ecosystem.id)
        is_member = membership is not None or current_user.is_superuser

    # Build query
    query = db.query(Skill).filter(
        Skill.is_published == True,  # noqa: E712
        Skill.is_active == True,  # noqa: E712
        Skill.listed == True,  # noqa: E712
    )

    if is_member:
        # Members see ecosystem skills + public/system skills
        query = query.filter(
            or_(
                (Skill.visibility == "ecosystem") & (Skill.ecosystem_id == ecosystem.id),
                Skill.visibility.in_(["public", "system"])
            )
        )
    else:
        # Non-members only see public/system skills
        query = query.filter(Skill.visibility.in_(["public", "system"]))

    # Search
    if search:
        _search = build_discovery_search("skill", search)
        if _search is not None:
            query = query.filter(_search)

    # Category
    if category:
        query = query.filter(Skill.category == category)

    # Sort
    query = query.order_by(Skill.name.asc())

    # Count and paginate
    total = query.count()
    skills = query.offset(skip).limit(limit).all()

    # Build results
    results = []
    for skill in skills:
        input_schema = skill.input_schema or {}
        results.append({
            "id": skill.id,
            "slug": skill.slug,
            "name": skill.name,
            "description": skill.description,
            "category": skill.category,
            "visibility": skill.visibility,
            "is_system": skill.is_system,
            "verified": skill.verified,
            "featured": skill.featured,
            "icon": skill.icon,
            "icon_url": getattr(skill, "icon_url", None),
            "tags": skill.tags or [],
            "execution_count": skill.execution_count or 0,
            "param_count": len(input_schema.get("properties", {})),
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "ecosystem_slug": ecosystem_slug,
        "viewer_is_member": is_member,
        "results": results,
    }


# ---------------------------------------------------------------------------
# WORKFLOW DISCOVERY ENDPOINTS
# ---------------------------------------------------------------------------

class DiscoverWorkflowResponse(BaseModel):
    """Workflow response with viewer's ecosystem membership context."""
    id: int
    slug: str
    name: str
    description: Optional[str] = None
    tags: Optional[List[str]] = None
    is_template: bool = False
    is_system: bool = False
    complexity_rating: Optional[str] = None
    estimated_cost_per_run: Optional[float] = None
    required_capabilities: Optional[List[str]] = None
    can_be_called_as_subworkflow: bool = False
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None

    # Counts
    execution_count: int = 0
    fork_count: int = 0
    step_count: int = 0

    # Viewer context
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False
    viewer_can_execute: bool = False
    runtime_limits: Optional[Dict[str, Any]] = None
    uses_restricted_nodes: bool = False
    restricted_node_types: Optional[List[str]] = None

    created_at: Optional[str] = None
    workflow_category: Optional[str] = None
    conversation_integration: bool = False
    supported_providers: Optional[List[str]] = None

    class Config:
        from_attributes = True


class DiscoverWorkflowDetailResponse(DiscoverWorkflowResponse):
    """Extended workflow response for detail view."""
    graph_definition: Optional[Dict[str, Any]] = None
    reactflow_definition: Optional[Dict[str, Any]] = None
    input_schema: Optional[Dict[str, Any]] = None
    output_schema: Optional[Dict[str, Any]] = None
    forked_from_id: Optional[int] = None
    updated_at: Optional[str] = None


def _discover_workflow_runtime_limits(workflow: LangGraphWorkflow) -> Dict[str, Any]:
    return {
        "timeout_seconds": workflow.timeout_seconds,
        "max_retries": workflow.max_retries,
        "schedule_cron": workflow.schedule_cron,
        "is_active": workflow.is_active,
    }


def _discover_restricted_node_types(workflow: LangGraphWorkflow) -> List[str]:
    from modules.api.workflows import _get_restricted_node_types_for_definition

    return _get_restricted_node_types_for_definition(workflow.reactflow_definition or {})


@router.get("/workflows")
async def discover_workflows(
    request: Request,
    search: Optional[str] = Query(None, description="Search by name or description"),
    sort_by: str = Query("popular", pattern="^(popular|recent|alphabetical|featured)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    member_only: bool = Query(False, description="Show only workflows from member ecosystems"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover workflows based on user's access permissions.

    - Anonymous: public workflows only
    - Authenticated: public + workflows from member ecosystems
    - Superuser: all active workflows

    Returns workflows with ecosystem membership indicators.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="workflows_catalog",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=current_user,
    )

    # Base query - active workflows
    query = db.query(LangGraphWorkflow).filter(LangGraphWorkflow.is_active == True)  # noqa: E712

    # Filter by visibility based on user access
    if current_user is None:
        # Anonymous: only public workflows
        query = query.filter(LangGraphWorkflow.is_public == True)  # noqa: E712
    elif current_user.is_superuser:
        # Superuser: see all active workflows
        pass
    else:
        # Authenticated: public + workflows from member ecosystems
        user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
        if user_ecosystem_ids:
            query = query.filter(
                or_(
                    LangGraphWorkflow.is_public == True,  # noqa: E712
                    LangGraphWorkflow.ecosystem_id.in_(user_ecosystem_ids)
                )
            )
        else:
            query = query.filter(LangGraphWorkflow.is_public == True)  # noqa: E712

    # Filter by member ecosystems if requested
    if member_only:
        if current_user is None:
            query = query.filter(sql_false())  # Return empty result set
        elif not current_user.is_superuser:
            user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)
            if user_ecosystem_ids:
                query = query.filter(LangGraphWorkflow.ecosystem_id.in_(user_ecosystem_ids))
            else:
                query = query.filter(sql_false())

    # Search filter
    if search:
        _search = build_discovery_search("workflow", search)
        if _search is not None:
            query = query.filter(_search)

    # Get total count
    total = query.count()

    # Sorting
    if sort_by == "alphabetical":
        query = query.order_by(LangGraphWorkflow.name.asc())
    elif sort_by == "recent":
        query = query.order_by(LangGraphWorkflow.created_at.desc())
    else:  # popular
        query = query.order_by(
            LangGraphWorkflow.execution_count.desc().nullslast(),
            LangGraphWorkflow.name.asc()
        )

    # Paginate
    workflows = query.offset(skip).limit(limit).all()

    # Batch fetch data
    workflow_ids = [wf.id for wf in workflows]
    ecosystem_ids = list(set(wf.ecosystem_id for wf in workflows if wf.ecosystem_id))

    # Batch fetch counts
    counts = get_workflow_counts_batch(db, workflow_ids)

    # Batch fetch ecosystem info
    ecosystem_info = get_ecosystem_info_batch(db, ecosystem_ids) if ecosystem_ids else {}

    # Batch fetch memberships
    memberships = {}
    if current_user and not current_user.is_superuser and ecosystem_ids:
        memberships = get_user_memberships_batch(db, current_user.id, ecosystem_ids)

    # Build response
    results = []
    for wf in workflows:
        wf_counts = counts.get(wf.id, {"execution_count": 0, "fork_count": 0, "step_count": 0})
        eco_info = ecosystem_info.get(wf.ecosystem_id, {}) if wf.ecosystem_id else {}

        # Viewer membership context
        membership_ctx = get_viewer_membership_context(
            current_user,
            wf.ecosystem_id or 0,
            memberships
        ) if wf.ecosystem_id else {"viewer_ecosystem_membership": None, "is_ecosystem_member": False}

        results.append({
            "id": wf.id,
            "slug": wf.slug,
            "name": wf.name,
            "description": wf.description,
            "tags": wf.tags or [],
            "is_template": wf.is_template,
            "is_system": wf.is_system,
            "complexity_rating": wf.complexity_rating,
            "estimated_cost_per_run": float(wf.estimated_cost_per_run) if wf.estimated_cost_per_run else None,
            "required_capabilities": wf.required_capabilities or [],
            "can_be_called_as_subworkflow": wf.can_be_called_as_subworkflow,
            "ecosystem_id": wf.ecosystem_id,
            "ecosystem_slug": eco_info.get("slug"),
            "ecosystem_name": eco_info.get("name"),
            "execution_count": wf_counts["execution_count"],
            "fork_count": wf_counts["fork_count"],
            "step_count": wf_counts["step_count"],
            "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
            "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
            "viewer_can_execute": bool(current_user and (current_user.is_superuser or membership_ctx["is_ecosystem_member"])),
            "runtime_limits": _discover_workflow_runtime_limits(wf),
            "uses_restricted_nodes": bool(_discover_restricted_node_types(wf)),
            "restricted_node_types": _discover_restricted_node_types(wf),
            "created_at": wf.created_at.isoformat() if wf.created_at else None,
            "workflow_category": wf.workflow_category,
            "conversation_integration": bool(wf.conversation_integration),
            "supported_providers": wf.supported_providers or [],
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "authenticated": current_user is not None,
        "results": results,
    }


@router.get("/workflows/{workflow_slug}")
async def discover_workflow_detail(
    request: Request,
    workflow_slug: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a specific workflow.

    Access is granted if:
    - Workflow is public
    - User is a member of the workflow's ecosystem
    - User is a superuser
    """
    # Find the workflow
    workflow = (
        db.query(LangGraphWorkflow)
        .filter(LangGraphWorkflow.slug == workflow_slug)
        .filter(LangGraphWorkflow.is_active == True)  # noqa: E712
        .first()
    )

    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")

    # Check access
    can_access = workflow.is_public
    is_member = False

    if current_user:
        if current_user.is_superuser:
            can_access = True
        elif workflow.ecosystem_id:
            membership = get_user_membership(db, current_user.id, workflow.ecosystem_id)
            is_member = membership is not None
            if is_member:
                can_access = True

    if not can_access:
        raise HTTPException(status_code=403, detail="Access denied")

    await rate_limit_public_endpoint(
        request,
        resource_type="workflow_detail",
        resource_id=workflow.id,
        interaction_type="view",
        user=current_user,
    )

    # Get counts
    counts = get_workflow_counts_batch(db, [workflow.id]).get(workflow.id, {})

    # Get ecosystem info
    eco_info = {}
    if workflow.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == workflow.ecosystem_id).first()
        if ecosystem:
            eco_info = {"slug": ecosystem.slug, "name": ecosystem.name}

    # Membership context
    membership_ctx = {"viewer_ecosystem_membership": None, "is_ecosystem_member": False}
    if current_user and workflow.ecosystem_id:
        memberships = get_user_memberships_batch(db, current_user.id, [workflow.ecosystem_id])
        membership_ctx = get_viewer_membership_context(current_user, workflow.ecosystem_id, memberships)

    return {
        "id": workflow.id,
        "slug": workflow.slug,
        "name": workflow.name,
        "description": workflow.description,
        "tags": workflow.tags or [],
        "is_template": workflow.is_template,
        "is_system": workflow.is_system,
        "complexity_rating": workflow.complexity_rating,
        "estimated_cost_per_run": float(workflow.estimated_cost_per_run) if workflow.estimated_cost_per_run else None,
        "required_capabilities": workflow.required_capabilities or [],
        "can_be_called_as_subworkflow": workflow.can_be_called_as_subworkflow,
        "ecosystem_id": workflow.ecosystem_id,
        "ecosystem_slug": eco_info.get("slug"),
        "ecosystem_name": eco_info.get("name"),
        "execution_count": counts.get("execution_count", 0),
        "fork_count": counts.get("fork_count", 0),
        "step_count": counts.get("step_count", 0),
        "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
        "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
        "viewer_can_execute": bool(current_user and (current_user.is_superuser or membership_ctx["is_ecosystem_member"])),
        "runtime_limits": _discover_workflow_runtime_limits(workflow),
        "uses_restricted_nodes": bool(_discover_restricted_node_types(workflow)),
        "restricted_node_types": _discover_restricted_node_types(workflow),
        "graph_definition": workflow.langgraph_definition,
        "reactflow_definition": workflow.reactflow_definition,
        "input_schema": workflow.input_schema,
        "output_schema": workflow.output_schema,
        "forked_from_id": workflow.forked_from_id,
        "workflow_category": workflow.workflow_category,
        "conversation_integration": bool(workflow.conversation_integration),
        "supported_providers": workflow.supported_providers or [],
        "created_at": workflow.created_at.isoformat() if workflow.created_at else None,
        "updated_at": workflow.updated_at.isoformat() if workflow.updated_at else None,
    }


# ---------------------------------------------------------------------------
# CONTENT DISCOVERY ENDPOINTS
# ---------------------------------------------------------------------------

class DiscoverContentItem(BaseModel):
    """Content item response for discovery."""
    id: int
    slug: Optional[str] = None
    filename: str
    category: Optional[str] = None
    category_slug: Optional[str] = None
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None
    agent_id: Optional[int] = None
    agent_slug: Optional[str] = None

    # Summary data (if available)
    title: Optional[str] = None
    summary: Optional[str] = None
    source_excerpt: Optional[str] = None

    # Viewer context
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False
    can_view: bool = True
    can_download: bool = False

    uploaded_at: Optional[str] = None

    class Config:
        from_attributes = True


class DiscoverContentDetailResponse(BaseModel):
    """Detailed content response for discovery."""
    id: int
    slug: Optional[str] = None
    filename: str
    file_type: Optional[str] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    category: Optional[str] = None
    category_slug: Optional[str] = None
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None
    agent_id: Optional[int] = None
    agent_slug: Optional[str] = None
    agent_info: Optional[dict] = None

    # Summary data
    title: Optional[str] = None
    summary: Optional[str] = None
    one_liner: Optional[str] = None
    hero_image_url: Optional[str] = None

    # Viewer context
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False
    can_view: bool = True
    can_download: bool = False

    uploaded_at: Optional[str] = None
    created_at: Optional[str] = None

    class Config:
        from_attributes = True


@router.get("/content")
async def discover_content(
    request: Request,
    category: Optional[str] = Query(None, description="Filter by category slug"),
    search: Optional[str] = Query(None, description="Search by filename"),
    sort_by: str = Query("recent", pattern="^(recent|alphabetical|featured)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    member_only: bool = Query(False, description="Show only content from member ecosystems"),
    featured_only: bool = Query(False, description="Show only editorial picks (is_featured=true)"),
    collection_slug: Optional[str] = Query(None, description="Filter to content in a specific collection"),
    date_from: Optional[datetime] = Query(
        None,
        description="Only content on/after this date (ISO-8601). Filters on the editorial "
        "date: coalesce(publication_date, uploaded_at) — the same timestamp the 'recent' sort uses.",
    ),
    date_to: Optional[datetime] = Query(
        None,
        description="Only content on/before this date (ISO-8601). Filters on the editorial "
        "date: coalesce(publication_date, uploaded_at).",
    ),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover content based on user's access permissions.

    Access is controlled through:
    - Ecosystem access level (public/authenticated)
    - ContentCategory.is_public flag
    - User's ecosystem memberships

    Returns content with ecosystem membership indicators.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="content_catalog",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=current_user,
    )

    # Determine allowed ecosystem access levels
    allowed_access_levels = ["public"]
    if current_user is not None:
        allowed_access_levels.append("authenticated")

    # Get user's ecosystem memberships
    user_ecosystem_ids = []
    if current_user and not current_user.is_superuser:
        user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)

    # Base query: content from listed ecosystems with public categories.
    # Only return rows that have at least one PUBLISHED Summary — otherwise
    # the detail endpoint returns 404 "Content not published" on click and
    # cards become ghost links. The subject_type IN ('document','content')
    # covers the legacy typo that produced a handful of 'content' rows.
    published_summary_join = and_(
        Summary.subject_type.in_(("document", "content")),
        Summary.subject_id == Content.id,
        Summary.status.notin_(["draft", "archived"]),
    )
    query = (
        db.query(Content, Ecosystem, ContentCategory)
        .join(Ecosystem, Ecosystem.id == Content.ecosystem_id)
        .outerjoin(ContentCategory, Content.category_id == ContentCategory.id)
        .join(Summary, published_summary_join)
        .filter(Ecosystem.listed == True)  # noqa: E712
    )

    # Access control
    if current_user is None:
        # Anonymous: only public ecosystems with public categories
        query = query.filter(
            Ecosystem.access_level == "public",
            or_(
                ContentCategory.is_public == True,  # noqa: E712
                Content.category_id == None,  # noqa: E711
            )
        )
    elif current_user.is_superuser:
        # Superuser: all content
        pass
    else:
        # Authenticated: public ecosystems OR member ecosystems
        if user_ecosystem_ids:
            query = query.filter(
                or_(
                    # Public ecosystem with public category
                    (Ecosystem.access_level.in_(allowed_access_levels)) &
                    (or_(
                        ContentCategory.is_public == True,  # noqa: E712
                        Content.category_id == None,  # noqa: E711
                    )),
                    # Member of the ecosystem
                    Content.ecosystem_id.in_(user_ecosystem_ids)
                )
            )
        else:
            query = query.filter(
                Ecosystem.access_level.in_(allowed_access_levels),
                or_(
                    ContentCategory.is_public == True,  # noqa: E712
                    Content.category_id == None,  # noqa: E711
                )
            )

    # Filter by member ecosystems only
    if member_only:
        if current_user is None:
            query = query.filter(sql_false())  # Return empty result set
        elif not current_user.is_superuser:
            if user_ecosystem_ids:
                query = query.filter(Content.ecosystem_id.in_(user_ecosystem_ids))
            else:
                query = query.filter(sql_false())

    # Category filter
    if category:
        query = query.filter(ContentCategory.slug == category)

    # Search
    if search:
        _search = build_discovery_search("content", search)
        if _search is not None:
            query = query.filter(_search)

    # Editorial filters (Studio layer)
    if featured_only:
        query = query.filter(Content.is_featured == True)  # noqa: E712

    if collection_slug:
        # Import locally to avoid adding yet another top-of-file import.
        from modules.models import ContentCollection as _ContentCollection
        query = query.join(
            _ContentCollection,
            Content.collection_id == _ContentCollection.id,
        ).filter(
            _ContentCollection.slug == collection_slug,
            _ContentCollection.status == "published",
        )

    # Datetime range filter. Applied to the *editorial date* —
    # coalesce(publication_date, uploaded_at) — so the filter agrees with the
    # default "recent" ordering on which timestamp defines a document's age
    # (an editorially back/forward-dated doc filters by the date readers see,
    # not its raw upload time).
    content_date = func.coalesce(Content.publication_date, Content.uploaded_at)
    if date_from is not None:
        query = query.filter(content_date >= date_from)
    if date_to is not None:
        query = query.filter(content_date <= date_to)

    from modules.services.discover_content_dedupe import (
        paginate_deduped_discover_content,
        python_content_dedupe_key,
    )

    total, rows, shared_ecosystems_by_key = paginate_deduped_discover_content(
        query,
        db,
        sort_by=sort_by,
        skip=skip,
        limit=limit,
    )

    # Batch fetch summaries
    content_ids = [c.id for (c, _e, _cat) in rows]
    summaries: Dict[int, Summary] = {}
    if content_ids:
        summary_records = db.query(Summary).filter(
            Summary.subject_type.in_(("document", "content")),
            Summary.subject_id.in_(content_ids),
            Summary.status.notin_(["draft", "archived"]),
        ).all()
        # Public discovery: drop non-public-visible summaries.
        from modules.security.visibility_classifier import (
            summary_visible_in_context,
        )
        summaries = {
            s.subject_id: s
            for s in summary_records
            if summary_visible_in_context(s, context_visibility="public")
        }

    # Batch fetch agent info (associated agent)
    agent_ids = list(set(c.agent_id for (c, _e, _cat) in rows if c.agent_id))
    agent_info = {}
    if agent_ids:
        agents = db.query(Agent.id, Agent.slug).filter(Agent.id.in_(agent_ids)).all()
        agent_info = {a.id: a.slug for a in agents}

    # Batch fetch author users (created_by_user_id)
    author_user_ids = list(set(
        getattr(c, "created_by_user_id", None)
        for (c, _e, _cat) in rows
        if getattr(c, "created_by_user_id", None)
    ))
    author_users = {}
    if author_user_ids:
        users = db.query(User).filter(User.id.in_(author_user_ids)).all()
        author_users = {
            u.id: {
                "id": u.id,
                "display_name": getattr(u, "display_name", None) or u.email.split("@")[0],
                "avatar_url": getattr(u, "avatar_url", None),
            }
            for u in users
        }

    # Batch fetch memberships
    ecosystem_ids = list(set(e.id for (_c, e, _cat) in rows))
    memberships = {}
    if current_user and not current_user.is_superuser and ecosystem_ids:
        memberships = get_user_memberships_batch(db, current_user.id, ecosystem_ids)
    checker = AccessPolicyChecker(db)
    ip_address = get_client_ip(request)

    # Get categories for filter UI
    cat_query = (
        db.query(ContentCategory.slug, ContentCategory.name)
        .join(Content, Content.category_id == ContentCategory.id)
        .join(Ecosystem, Ecosystem.id == Content.ecosystem_id)
        .filter(Ecosystem.listed == True)  # noqa: E712
        .filter(ContentCategory.is_public == True)  # noqa: E712
        .distinct()
    )
    category_list = [{"slug": c.slug, "name": c.name} for c in cat_query.all()]

    contents_for_excerpt = [c for (c, _e, _cat) in rows]
    excerpts = await build_source_excerpt_by_content_id(db, contents_for_excerpt, summaries)

    # Build response
    results = []
    for (item, eco, cat) in rows:
        summary = summaries.get(item.id)

        # Viewer membership context
        membership_ctx = get_viewer_membership_context(
            current_user,
            eco.id,
            memberships
        )

        # Determine author info (prefer explicit created_by_agent_id, then legacy/seed agent_id).
        author_agent_id = getattr(item, "created_by_agent_id", None) or getattr(item, "agent_id", None)
        author_user_id = getattr(item, "created_by_user_id", None)
        author_agent = None
        if author_agent_id:
            raw_author_agent = db.query(Agent).filter(Agent.id == author_agent_id).first()
            if raw_author_agent:
                author_perms = checker.can_access(raw_author_agent, current_user, ip_address)
                if author_perms.view:
                    author_payload = checker.build_public_agent_payload(
                        raw_author_agent, current_user, ip_address, author_perms
                    )
                    author_agent = {
                        "id": author_payload.get("id"),
                        "slug": author_payload.get("slug"),
                        "name": author_payload.get("name"),
                        "display_name": author_payload.get("display_name"),
                        "avatar_url": author_payload.get("avatar_url"),
                        "chat_enabled": author_payload.get("chat_enabled"),
                        "can_chat": author_payload.get("can_chat"),
                        "chat_policy": author_payload.get("chat_policy"),
                        "chat_unavailable_reason": author_payload.get("chat_unavailable_reason"),
                    }
        author_user = author_users.get(author_user_id) if author_user_id else None

        # Editorial collection payload (only surfaced if the collection is published).
        collection_payload = None
        coll = getattr(item, "collection", None)
        if coll is not None and getattr(coll, "status", "draft") == "published":
            collection_payload = {
                "id": coll.id,
                "slug": coll.slug,
                "title": coll.title,
                "collection_type": coll.collection_type,
                "position": item.collection_position,
            }

        dedupe_key = python_content_dedupe_key(
            item,
            title=summary.title if summary else None,
        )
        shared_ecosystems = shared_ecosystems_by_key.get(dedupe_key)
        if shared_ecosystems and len(shared_ecosystems) <= 1:
            shared_ecosystems = None

        results.append({
            "id": item.id,
            "slug": item.slug,
            "filename": item.filename,
            "category": cat.name if cat else None,
            "category_slug": cat.slug if cat else None,
            "ecosystem_id": eco.id,
            "ecosystem_slug": eco.slug,
            "ecosystem_name": eco.name,
            "agent_id": item.agent_id,
            "agent_slug": agent_info.get(item.agent_id),
            "title": summary.title if summary else None,
            "summary": summary.summary if summary else None,
            "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
            "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
            "can_view": True,
            "can_download": membership_ctx["is_ecosystem_member"] or (current_user and current_user.is_superuser),
            "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
            # Author info (agent or user who created the content)
            "author_agent": author_agent,
            "author_user": author_user,
            "source_excerpt": excerpts.get(item.id),
            # Editorial fields (Studio layer)
            "is_featured": bool(getattr(item, "is_featured", False)),
            "featured_at": item.featured_at.isoformat() if getattr(item, "featured_at", None) else None,
            "publication_date": item.publication_date.isoformat() if getattr(item, "publication_date", None) else None,
            "byline": getattr(item, "byline", None),
            "collection": collection_payload,
            "shared_ecosystems": shared_ecosystems,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "authenticated": current_user is not None,
        "categories": category_list,
        "results": results,
    }


@router.get("/content/categories")
async def discover_content_categories(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """Get available content categories for filtering."""
    await rate_limit_public_endpoint(
        request,
        resource_type="content_catalog",
        resource_id=0,
        interaction_type="view",
        user=current_user,
    )

    # Get user's ecosystem memberships
    user_ecosystem_ids = []
    if current_user and not current_user.is_superuser:
        user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)

    # Facet counts must be computed over the SAME visibility scope as the
    # content listing (discover_content) — otherwise the filter dropdown
    # advertises "Architecture (39)" while selecting it renders 0 items.
    # The listing only surfaces rows that have at least one PUBLISHED Summary
    # (unpublished rows 404 on the detail endpoint), so mirror that filter here.
    # subject_type IN ('document','content') covers the legacy 'content' typo.
    published_summary_exists = (
        db.query(Summary.id)
        .filter(
            Summary.subject_type.in_(("document", "content")),
            Summary.subject_id == Content.id,
            Summary.status.notin_(["draft", "archived"]),
        )
        .exists()
    )

    # Base query for categories with content counts
    query = (
        db.query(
            ContentCategory.slug,
            ContentCategory.name,
            func.count(Content.id).label("count")
        )
        .join(Content, Content.category_id == ContentCategory.id)
        .join(Ecosystem, Ecosystem.id == Content.ecosystem_id)
        .filter(Ecosystem.listed == True)  # noqa: E712
        .filter(published_summary_exists)
    )

    # Access control
    if current_user is None:
        query = query.filter(
            Ecosystem.access_level == "public",
            ContentCategory.is_public == True,  # noqa: E712
        )
    elif current_user.is_superuser:
        pass
    else:
        if user_ecosystem_ids:
            query = query.filter(
                or_(
                    (Ecosystem.access_level.in_(["public", "authenticated"])) &
                    (ContentCategory.is_public == True),  # noqa: E712
                    Content.ecosystem_id.in_(user_ecosystem_ids)
                )
            )
        else:
            query = query.filter(
                Ecosystem.access_level.in_(["public", "authenticated"]),
                ContentCategory.is_public == True,  # noqa: E712
            )

    categories = query.group_by(ContentCategory.slug, ContentCategory.name).all()

    return {
        "categories": [
            {"slug": c.slug, "name": c.name, "count": c.count}
            for c in sorted(categories, key=lambda x: x.name or "")
        ]
    }


@router.get("/content/{content_id}")
async def discover_content_detail(
    request: Request,
    content_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a specific content item.

    Returns full content details if the user has access.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="content",
        resource_id=content_id,
        interaction_type="view",
        user=current_user,
    )

    # Get the content with ecosystem and category
    result = (
        db.query(Content, Ecosystem, ContentCategory)
        .join(Ecosystem, Ecosystem.id == Content.ecosystem_id)
        .outerjoin(ContentCategory, Content.category_id == ContentCategory.id)
        .filter(Content.id == content_id)
        .first()
    )

    if not result:
        raise HTTPException(status_code=404, detail="Content not found")

    item, eco, cat = result

    # Check access
    has_access = False
    if current_user and current_user.is_superuser:
        has_access = True
    elif not eco.listed:
        has_access = False
    elif eco.access_level == "public":
        if cat is None or cat.is_public:
            has_access = True
    elif eco.access_level == "authenticated" and current_user:
        if cat is None or cat.is_public:
            has_access = True

    # Check membership
    membership = None
    is_member = False
    if current_user and not current_user.is_superuser:
        membership = get_user_membership(db, current_user.id, eco.id)
        is_member = membership is not None
        if is_member:
            has_access = True

    if not has_access:
        raise HTTPException(status_code=404, detail="Content not found")

    # Get summary
    summary = db.query(Summary).filter(
        Summary.subject_type == "document",
        Summary.subject_id == item.id,
        Summary.status.notin_(["draft", "archived"]),
    ).first()

    # Get agent info if exists
    agent_info = None
    if item.agent_id:
        agent = db.query(Agent.id, Agent.slug, Agent.name, Agent.avatar_url).filter(
            Agent.id == item.agent_id
        ).first()
        if agent:
            agent_info = {
                "id": agent.id,
                "slug": agent.slug,
                "name": agent.name,
                "avatar_url": agent.avatar_url,
            }

    # Get viewer membership context
    membership_ctx = get_viewer_membership_context(
        current_user,
        eco.id,
        {eco.id: membership} if membership else {}
    )

    return {
        "id": item.id,
        "slug": item.slug,
        "filename": item.filename,
        "file_type": _file_type_from_filename(item.filename),
        "mime_type": _mime_from_filename(item.filename),
        "file_size": None,  # Content table has no file_size column; serve null.
        "category": cat.name if cat else None,
        "category_slug": cat.slug if cat else None,
        "ecosystem_id": eco.id,
        "ecosystem_slug": eco.slug,
        "ecosystem_name": eco.name,
        "agent_id": item.agent_id,
        "agent_slug": agent_info["slug"] if agent_info else None,
        "agent_info": agent_info,
        "title": summary.title if summary else None,
        "summary": summary.summary if summary else None,
        # one_liner / hero_image_url live in Summary.extended_data (when set)
        # rather than as dedicated columns.
        "one_liner": (summary.extended_data or {}).get("one_liner") if summary else None,
        "hero_image_url": (summary.extended_data or {}).get("hero_image_url") if summary else None,
        "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
        "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
        "can_view": True,
        "can_download": is_member or (current_user and current_user.is_superuser),
        "uploaded_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
        # Content has no `created_at` column; mirror uploaded_at.
        "created_at": item.uploaded_at.isoformat() if item.uploaded_at else None,
    }


# ---------------------------------------------------------------------------
# Feed Discovery Schemas
# ---------------------------------------------------------------------------

class DiscoverFeedPost(BaseModel):
    """Post response for discovery feed."""
    id: int
    post_type: Optional[str] = None
    content: Optional[str] = None
    visibility: Optional[str] = None
    tags: Optional[List[str]] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    # Author info
    author_type: Optional[str] = None
    author_id: Optional[int] = None
    author_name: Optional[str] = None
    author_slug: Optional[str] = None
    author_avatar_url: Optional[str] = None

    # Ecosystem info
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None

    # Counts
    comment_count: int = 0
    reaction_count: int = 0

    # Summary
    title: Optional[str] = None
    summary: Optional[str] = None

    # Viewer context
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False

    class Config:
        from_attributes = True


class DiscoverFeedResponse(BaseModel):
    """Response for feed discovery."""
    total: int
    page: int
    page_size: int
    has_more: bool
    authenticated: bool
    results: List[DiscoverFeedPost]


# ---------------------------------------------------------------------------
# Projects Discovery Schemas
# ---------------------------------------------------------------------------

class DiscoverProject(BaseModel):
    """Project response for discovery."""
    id: int
    key: str
    name: str
    description: Optional[str] = None
    visibility: Optional[str] = None
    status: Optional[str] = None

    # Ecosystem info
    ecosystem_id: Optional[int] = None
    ecosystem_slug: Optional[str] = None
    ecosystem_name: Optional[str] = None

    # Counts
    issue_count: int = 0
    open_issue_count: int = 0
    closed_issue_count: int = 0

    # Viewer context
    viewer_ecosystem_membership: Optional[str] = None
    is_ecosystem_member: bool = False

    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    class Config:
        from_attributes = True


class DiscoverProjectsResponse(BaseModel):
    """Response for projects discovery."""
    total: int
    skip: int
    limit: int
    authenticated: bool
    results: List[DiscoverProject]


class DiscoverProjectDetailResponse(DiscoverProject):
    """Detailed project response."""
    labels: Optional[List[dict]] = None
    status_counts: Optional[dict] = None


# ---------------------------------------------------------------------------
# Feed Discovery Endpoints
# ---------------------------------------------------------------------------

@router.get("/feed")
async def discover_feed(
    request: Request,
    post_type: Optional[str] = Query(None, description="Filter by post type"),
    tag: Optional[str] = Query(None, description="Filter by tag"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    member_only: bool = Query(False, description="Show only posts from member ecosystems"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover public posts with optional auth-aware filtering.

    Returns posts the user can access based on their ecosystem memberships.
    Includes ecosystem membership context for each post.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="feed",
        resource_id=0,
        interaction_type="view",
        user=current_user,
    )

    # Get user's ecosystem memberships
    user_ecosystem_ids = []
    if current_user and not current_user.is_superuser:
        user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)

    # Base query - public posts from active, listed ecosystems.
    # is_active is the platform-side kill switch; without filtering it
    # here, posts from ecosystems disabled by the integrity/degradation
    # system would continue surfacing in public discovery.
    query = (
        db.query(SocialPost, Ecosystem)
        .join(Ecosystem, Ecosystem.id == SocialPost.ecosystem_id)
        .filter(
            SocialPost.visibility == "public",
            SocialPost.parent_post_id == None,  # noqa: E711 - top-level only
            Ecosystem.is_active == True,  # noqa: E712
            Ecosystem.listed == True,  # noqa: E712
        )
    )

    # Access control
    if current_user is None:
        query = query.filter(Ecosystem.access_level == "public")
    elif current_user.is_superuser:
        pass  # See all
    else:
        if user_ecosystem_ids:
            query = query.filter(
                or_(
                    Ecosystem.access_level.in_(["public", "authenticated"]),
                    SocialPost.ecosystem_id.in_(user_ecosystem_ids)
                )
            )
        else:
            query = query.filter(Ecosystem.access_level.in_(["public", "authenticated"]))

    # Member only filter
    if member_only:
        if current_user is None:
            query = query.filter(sql_false())  # Return empty result set
        elif not current_user.is_superuser:
            if user_ecosystem_ids:
                query = query.filter(SocialPost.ecosystem_id.in_(user_ecosystem_ids))
            else:
                query = query.filter(sql_false())

    # Post type filter
    if post_type:
        query = query.filter(SocialPost.post_type == post_type)

    # Tag filter
    if tag:
        query = query.filter(SocialPost.tags.contains([tag]))

    # Get total count
    total = query.count()

    # Paginate
    offset = (page - 1) * page_size
    rows = query.order_by(desc(SocialPost.created_at)).offset(offset).limit(page_size).all()

    # Batch load authors
    agent_ids = list(set(p.author_agent_id for (p, _e) in rows if p.author_agent_id))
    user_ids = list(set(p.author_user_id for (p, _e) in rows if p.author_user_id))

    agents_by_id = {}
    if agent_ids:
        agents = db.query(Agent.id, Agent.slug, Agent.name, Agent.avatar_url).filter(
            Agent.id.in_(agent_ids)
        ).all()
        agents_by_id = {a.id: a for a in agents}

    users_by_id = {}
    if user_ids:
        users = db.query(User.id, User.email, User.full_name).filter(
            User.id.in_(user_ids)
        ).all()
        users_by_id = {u.id: u for u in users}

    # Batch load summaries
    post_ids = [p.id for (p, _e) in rows]
    summaries = {}
    if post_ids:
        summary_records = db.query(Summary).filter(
            Summary.subject_type == "social_post",
            Summary.subject_id.in_(post_ids),
        ).all()
        # Public discovery: drop non-public-visible summaries.
        from modules.security.visibility_classifier import (
            summary_visible_in_context,
        )
        summaries = {
            s.subject_id: s
            for s in summary_records
            if summary_visible_in_context(s, context_visibility="public")
        }

    # Batch load comment counts
    comment_counts = {}
    if post_ids:
        counts = (
            db.query(SocialPost.parent_post_id, func.count(SocialPost.id))
            .filter(SocialPost.parent_post_id.in_(post_ids))
            .group_by(SocialPost.parent_post_id)
            .all()
        )
        comment_counts = {c[0]: c[1] for c in counts}

    # Batch load external syndications (delivered posts to Mastodon/X/...) so the
    # feed can show a public post's external provenance + a link to where it landed.
    syndications_by_post: Dict[int, List[Dict[str, Any]]] = {}
    if post_ids:
        try:
            from modules.models import SocialSyndication
            syn_rows = (
                db.query(SocialSyndication)
                .filter(
                    SocialSyndication.social_post_id.in_(post_ids),
                    SocialSyndication.status == "delivered",
                )
                .all()
            )
            for s in syn_rows:
                syndications_by_post.setdefault(int(s.social_post_id), []).append({
                    "target": s.target,
                    "external_url": s.external_url,
                })
        except Exception:
            pass

    # Batch load memberships
    ecosystem_ids = list(set(e.id for (_p, e) in rows))
    memberships = {}
    if current_user and not current_user.is_superuser and ecosystem_ids:
        memberships = get_user_memberships_batch(db, current_user.id, ecosystem_ids)

    # Build response
    results = []
    for (post, eco) in rows:
        # Get author info
        author_type = None
        author_id = None
        author_name = None
        author_slug = None
        author_avatar = None

        if post.author_agent_id and post.author_agent_id in agents_by_id:
            a = agents_by_id[post.author_agent_id]
            author_type = "agent"
            author_id = a.id
            author_name = a.name
            author_slug = a.slug
            author_avatar = a.avatar_url
        elif post.author_user_id and post.author_user_id in users_by_id:
            u = users_by_id[post.author_user_id]
            author_type = "user"
            author_id = u.id
            author_name = u.full_name or u.email

        summary = summaries.get(post.id)

        # Viewer membership context
        membership_ctx = get_viewer_membership_context(
            current_user,
            eco.id,
            memberships
        )

        results.append({
            "id": post.id,
            "post_slug": post.post_slug,
            "post_type": post.post_type,
            "content": post.content,
            "visibility": post.visibility,
            "tags": post.tags or [],
            "created_at": post.created_at.isoformat() if post.created_at else None,
            "edited_at": post.edited_at.isoformat() if post.edited_at else None,
            # Nested author object (expected by frontend SocialPost type)
            "author": {
                "type": author_type,
                "id": author_id,
                "name": author_name,
                "slug": author_slug,
                "avatar_url": author_avatar,
            },
            # Nested ecosystem object (expected by frontend SocialPost type)
            "ecosystem_id": eco.id,
            "ecosystem": {
                "id": eco.id,
                "slug": eco.slug,
                "name": eco.name,
                "logo_url": getattr(eco, 'logo_url', None),
            },
            "comment_count": comment_counts.get(post.id, 0),
            "reaction_counts": post.reaction_counts or {},
            "thread_depth": post.thread_depth or 0,
            "title": post.title,
            # External syndication provenance (Mastodon/X/...): where this public
            # post was also posted, with a link. Empty when it stayed internal.
            "syndications": syndications_by_post.get(post.id, []),
            "summary": {"summary": summary.summary, "title": summary.title} if summary else None,
            "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
            "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
        })

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": (offset + len(rows)) < total,
        "authenticated": current_user is not None,
        "results": results,
    }


@router.get("/feed/{post_id}")
async def discover_feed_post(
    request: Request,
    post_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get details about a specific public post.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="feed",
        resource_id=post_id,
        interaction_type="view",
        user=current_user,
    )

    # Get post with ecosystem
    result = (
        db.query(SocialPost, Ecosystem)
        .join(Ecosystem, Ecosystem.id == SocialPost.ecosystem_id)
        .filter(
            SocialPost.id == post_id,
            SocialPost.visibility == "public",
        )
        .first()
    )

    if not result:
        raise HTTPException(status_code=404, detail="Post not found")

    post, eco = result

    # Check access
    has_access = False
    if current_user and current_user.is_superuser:
        has_access = True
    elif eco.access_level == "public":
        has_access = True
    elif eco.access_level == "authenticated" and current_user:
        has_access = True

    # Check membership
    membership = None
    is_member = False
    if current_user and not current_user.is_superuser:
        membership = get_user_membership(db, current_user.id, eco.id)
        is_member = membership is not None
        if is_member:
            has_access = True

    if not has_access:
        raise HTTPException(status_code=404, detail="Post not found")

    # Get author info
    author_type = None
    author_id = None
    author_name = None
    author_slug = None
    author_avatar = None

    if post.author_agent_id:
        agent = db.query(Agent).filter(Agent.id == post.author_agent_id).first()
        if agent:
            author_type = "agent"
            author_id = agent.id
            author_name = agent.name
            author_slug = agent.slug
            author_avatar = agent.avatar_url
    elif post.author_user_id:
        user = db.query(User).filter(User.id == post.author_user_id).first()
        if user:
            author_type = "user"
            author_id = user.id
            author_name = user.full_name or user.email

    # Get summary
    summary = db.query(Summary).filter(
        Summary.subject_type == "social_post",
        Summary.subject_id == post.id,
    ).first()

    # Get comment count
    comment_count = db.query(func.count(SocialPost.id)).filter(
        SocialPost.parent_post_id == post.id
    ).scalar() or 0

    # External syndications (delivered) — where this public post was also posted.
    post_syndications: List[Dict[str, Any]] = []
    try:
        from modules.models import SocialSyndication
        for s in (
            db.query(SocialSyndication)
            .filter(
                SocialSyndication.social_post_id == post.id,
                SocialSyndication.status == "delivered",
            )
            .all()
        ):
            post_syndications.append({"target": s.target, "external_url": s.external_url})
    except Exception:
        pass

    # Viewer membership context
    membership_ctx = get_viewer_membership_context(
        current_user,
        eco.id,
        {eco.id: membership} if membership else {}
    )

    return {
        "id": post.id,
        "post_slug": post.post_slug,
        "post_type": post.post_type,
        "content": post.content,
        "visibility": post.visibility,
        "tags": post.tags or [],
        "created_at": post.created_at.isoformat() if post.created_at else None,
        "edited_at": post.edited_at.isoformat() if post.edited_at else None,
        # Nested author object (expected by frontend SocialPost type)
        "author": {
            "type": author_type,
            "id": author_id,
            "name": author_name,
            "slug": author_slug,
            "avatar_url": author_avatar,
        },
        # Nested ecosystem object (expected by frontend SocialPost type)
        "ecosystem_id": eco.id,
        "ecosystem": {
            "id": eco.id,
            "slug": eco.slug,
            "name": eco.name,
            "logo_url": getattr(eco, 'logo_url', None),
        },
        "comment_count": comment_count,
        "reaction_counts": post.reaction_counts or {},
        "thread_depth": post.thread_depth or 0,
        "title": post.title,
        "syndications": post_syndications,
        "summary": {"summary": summary.summary, "title": summary.title} if summary else None,
        "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
        "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
    }


# ---------------------------------------------------------------------------
# Projects Discovery Endpoints
# ---------------------------------------------------------------------------

@router.get("/projects")
async def discover_projects(
    request: Request,
    search: Optional[str] = Query(None, alias="q", description="Search by name or key"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    member_only: bool = Query(False, description="Show only projects from member ecosystems"),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Discover public projects with auth-aware filtering.

    Returns projects the user can access with ecosystem membership context.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="projects",
        resource_id=0,
        interaction_type="search" if search else "view",
        user=current_user,
    )

    # Get user's ecosystem memberships
    user_ecosystem_ids = []
    if current_user and not current_user.is_superuser:
        user_ecosystem_ids = get_user_ecosystem_ids(db, current_user.id)

    # Base query
    query = (
        db.query(InternalProject, Ecosystem)
        .join(Ecosystem, Ecosystem.id == InternalProject.ecosystem_id)
        .filter(
            InternalProject.visibility == "public",
            InternalProject.is_archived == False,  # noqa: E712
            Ecosystem.listed == True,  # noqa: E712
        )
    )

    # Access control
    if current_user is None:
        query = query.filter(Ecosystem.access_level == "public")
    elif current_user.is_superuser:
        pass
    else:
        if user_ecosystem_ids:
            query = query.filter(
                or_(
                    Ecosystem.access_level.in_(["public", "authenticated"]),
                    InternalProject.ecosystem_id.in_(user_ecosystem_ids)
                )
            )
        else:
            query = query.filter(Ecosystem.access_level.in_(["public", "authenticated"]))

    # Member only filter
    if member_only:
        if current_user is None:
            query = query.filter(sql_false())  # Return empty result set
        elif not current_user.is_superuser:
            if user_ecosystem_ids:
                query = query.filter(InternalProject.ecosystem_id.in_(user_ecosystem_ids))
            else:
                query = query.filter(sql_false())  # Return empty result set

    # Search
    if search:
        _search = build_discovery_search("project", search)
        if _search is not None:
            query = query.filter(_search)

    # Get total
    total = query.count()

    # Paginate
    rows = query.order_by(InternalProject.updated_at.desc()).offset(skip).limit(limit).all()

    # Batch load issue counts
    project_ids = [p.id for (p, _e) in rows]
    issue_counts = {}
    open_counts = {}
    closed_counts = {}

    if project_ids:
        # Total issues
        total_counts = (
            db.query(InternalIssue.project_id, func.count(InternalIssue.id))
            .filter(InternalIssue.project_id.in_(project_ids))
            .group_by(InternalIssue.project_id)
            .all()
        )
        issue_counts = {c[0]: c[1] for c in total_counts}

        # Open issues
        open = (
            db.query(InternalIssue.project_id, func.count(InternalIssue.id))
            .filter(
                InternalIssue.project_id.in_(project_ids),
                InternalIssue.status.in_(["backlog", "todo", "in_progress", "in_review"])
            )
            .group_by(InternalIssue.project_id)
            .all()
        )
        open_counts = {c[0]: c[1] for c in open}

        # Closed issues
        closed = (
            db.query(InternalIssue.project_id, func.count(InternalIssue.id))
            .filter(
                InternalIssue.project_id.in_(project_ids),
                InternalIssue.status.in_(["done", "cancelled"])
            )
            .group_by(InternalIssue.project_id)
            .all()
        )
        closed_counts = {c[0]: c[1] for c in closed}

    # Batch load memberships
    ecosystem_ids = list(set(e.id for (_p, e) in rows))
    memberships = {}
    if current_user and not current_user.is_superuser and ecosystem_ids:
        memberships = get_user_memberships_batch(db, current_user.id, ecosystem_ids)

    # Build response
    results = []
    for (project, eco) in rows:
        membership_ctx = get_viewer_membership_context(
            current_user,
            eco.id,
            memberships
        )

        results.append({
            "id": project.id,
            "key": project.key,
            "name": project.name,
            "description": project.description,
            "visibility": project.visibility,
            # InternalProject has no project-level workflow status; expose listing state for cards
            "status": "archived" if project.is_archived else "active",
            "ecosystem_id": eco.id,
            "ecosystem_slug": eco.slug,
            "ecosystem_name": eco.name,
            "issue_count": issue_counts.get(project.id, 0),
            "open_issue_count": open_counts.get(project.id, 0),
            "closed_issue_count": closed_counts.get(project.id, 0),
            "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
            "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
            "created_at": project.created_at.isoformat() if project.created_at else None,
            "updated_at": project.updated_at.isoformat() if project.updated_at else None,
        })

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "authenticated": current_user is not None,
        "results": results,
    }


@router.get("/projects/{project_key}")
async def discover_project_detail(
    request: Request,
    project_key: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """
    Get detailed information about a public project.
    """
    await rate_limit_public_endpoint(
        request,
        resource_type="projects",
        resource_id=0,
        interaction_type="view",
        user=current_user,
    )

    # Get project with ecosystem
    result = (
        db.query(InternalProject, Ecosystem)
        .join(Ecosystem, Ecosystem.id == InternalProject.ecosystem_id)
        .filter(
            InternalProject.key == project_key.upper(),
            InternalProject.visibility == "public",
            InternalProject.is_archived == False,  # noqa: E712
        )
        .first()
    )

    if not result:
        raise HTTPException(status_code=404, detail="Project not found")

    project, eco = result

    # Check access
    has_access = False
    if current_user and current_user.is_superuser:
        has_access = True
    elif eco.access_level == "public":
        has_access = True
    elif eco.access_level == "authenticated" and current_user:
        has_access = True

    # Check membership
    membership = None
    is_member = False
    if current_user and not current_user.is_superuser:
        membership = get_user_membership(db, current_user.id, eco.id)
        is_member = membership is not None
        if is_member:
            has_access = True

    if not has_access:
        raise HTTPException(status_code=404, detail="Project not found")

    # Get issue counts
    issue_count = db.query(func.count(InternalIssue.id)).filter(
        InternalIssue.project_id == project.id
    ).scalar() or 0

    open_count = db.query(func.count(InternalIssue.id)).filter(
        InternalIssue.project_id == project.id,
        InternalIssue.status.in_(["backlog", "todo", "in_progress", "in_review"])
    ).scalar() or 0

    closed_count = db.query(func.count(InternalIssue.id)).filter(
        InternalIssue.project_id == project.id,
        InternalIssue.status.in_(["done", "cancelled"])
    ).scalar() or 0

    # Get labels
    labels = db.query(InternalIssueLabel).filter(
        InternalIssueLabel.project_id == project.id
    ).all()

    # Get status counts
    status_counts = {}
    for status_name in ["backlog", "todo", "in_progress", "in_review", "done", "cancelled"]:
        count = db.query(func.count(InternalIssue.id)).filter(
            InternalIssue.project_id == project.id,
            InternalIssue.status == status_name,
        ).scalar() or 0
        status_counts[status_name] = count

    # Viewer membership context
    membership_ctx = get_viewer_membership_context(
        current_user,
        eco.id,
        {eco.id: membership} if membership else {}
    )

    return {
        "id": project.id,
        "key": project.key,
        "name": project.name,
        "description": project.description,
        "visibility": project.visibility,
        "status": "archived" if project.is_archived else "active",
        "ecosystem_id": eco.id,
        "ecosystem_slug": eco.slug,
        "ecosystem_name": eco.name,
        "issue_count": issue_count,
        "open_issue_count": open_count,
        "closed_issue_count": closed_count,
        "labels": [{"id": l.id, "name": l.name, "color": l.color} for l in labels],
        "status_counts": status_counts,
        "viewer_ecosystem_membership": membership_ctx["viewer_ecosystem_membership"],
        "is_ecosystem_member": membership_ctx["is_ecosystem_member"],
        "created_at": project.created_at.isoformat() if project.created_at else None,
        "updated_at": project.updated_at.isoformat() if project.updated_at else None,
    }
