# modules/api/discover_helpers.py
"""
Shared helper functions for auth-aware discovery API endpoints.

These helpers provide:
- User membership and access control utilities
- Batched query functions to avoid N+1 problems
- Common response enrichment patterns

Usage:
    from modules.api.discover_helpers import (
        get_client_ip,
        get_user_membership,
        get_user_ecosystem_ids,
        get_user_memberships_batch,
        get_resource_counts_batch,
        get_degradation_batch,
    )
"""

from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func
from typing import List, Optional, Dict, Any

from modules.models import (
    Ecosystem,
    Agent,
    User,
    UserEcosystemMembership,
    Content,
    DegradationState,
    JobTemplate,
    JobRelease,
    JobInstall,
    AgentJobAssignment,
    Skill,
    LangGraphWorkflow,
)


# ---------------------------------------------------------------------------
# Public ecosystem member roster
# ---------------------------------------------------------------------------

_ACCESS_TIER_ORDER = {"owner": 0, "admin": 1, "member": 2, "viewer": 3}


def member_profile_is_public(user: User) -> bool:
    """Whether a user opts into a publicly-visible profile.

    Mirrors the gate in the public profile endpoint
    (``GET /api/by-username/{username}`` → ``if not privacy.get("profile_public", True)``)
    exactly: a profile is public unless ``profile_public`` is falsy. Listing
    only public members in an ecosystem roster guarantees every listed member
    links to a profile that actually renders (never a 403), and keeps
    private/operator accounts out of public surfaces.
    """
    privacy = getattr(user, "privacy_settings", None) or {}
    return bool(privacy.get("profile_public", True))


def list_public_ecosystem_members(
    db: Session, ecosystem_id: int, *, limit: int = 12
) -> List[Dict[str, Any]]:
    """Return up to ``limit`` *publicly-visible* members of an ecosystem.

    Each entry is safe to serialize on a public discovery response: display
    name, username (for linking to the profile), avatar, legacy role string,
    and — when configured — a ``role_info`` object (slug / display_name /
    access_tier / badge_color / badge_icon) so the frontend MembershipBadge can
    render custom roles. Members are filtered to public, active profiles
    *before* the limit is applied, then ordered by access-tier seniority
    (owner → viewer) and join date so the most authoritative voices surface
    first. Returns ``[]`` when an ecosystem has no publicly-visible members —
    callers are expected to omit the roster UI entirely in that case.
    """
    memberships = (
        db.query(UserEcosystemMembership)
        .options(
            joinedload(UserEcosystemMembership.user),
            joinedload(UserEcosystemMembership.membership_role),
        )
        .filter(UserEcosystemMembership.ecosystem_id == ecosystem_id)
        .all()
    )

    visible = [
        m
        for m in memberships
        if m.user is not None
        and getattr(m.user, "is_active", True)
        and member_profile_is_public(m.user)
    ]

    def _rank(m: UserEcosystemMembership) -> tuple:
        tier = getattr(m.membership_role, "access_tier", None) or m.role or "viewer"
        return (
            _ACCESS_TIER_ORDER.get(tier, 99),
            # Prefer users who joined earlier when tiers tie.
            m.created_at or datetime.min.replace(tzinfo=timezone.utc),
        )

    rows: List[Dict[str, Any]] = []
    for m in sorted(visible, key=_rank)[:limit]:
        user = m.user
        role_row = getattr(m, "membership_role", None)
        role_info = None
        if role_row is not None:
            role_info = {
                "slug": role_row.slug,
                "display_name": role_row.display_name,
                "access_tier": role_row.access_tier,
                "badge_color": role_row.badge_color or "default",
                "badge_icon": role_row.badge_icon,
            }
        rows.append({
            "user_id": user.id,
            "username": user.username,
            "display_name": (
                getattr(user, "display_name", None)
                or f"{user.first_name or ''} {user.last_name or ''}".strip()
                or user.username
            ),
            "avatar_url": user.avatar_url,
            "role": m.display_role if role_info else m.role,
            "role_info": role_info,
        })
    return rows


# ---------------------------------------------------------------------------
# Request Utilities
# ---------------------------------------------------------------------------

from modules.api.client_ip import get_client_ip


# ---------------------------------------------------------------------------
# User Membership Utilities
# ---------------------------------------------------------------------------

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


def get_viewer_membership_context(
    user: Optional[User],
    ecosystem_id: int,
    memberships: Dict[int, str],
) -> Dict[str, Any]:
    """
    Build viewer membership context for a resource in an ecosystem.

    Args:
        user: Current user (may be None for anonymous)
        ecosystem_id: The ecosystem containing the resource
        memberships: Pre-fetched memberships dict from get_user_memberships_batch

    Returns:
        Dict with viewer_ecosystem_membership, is_ecosystem_member, viewer_can_join
    """
    if user is None:
        return {
            "viewer_ecosystem_membership": None,
            "is_ecosystem_member": False,
        }

    membership_role = memberships.get(ecosystem_id)
    is_member = membership_role is not None

    # Superusers have implicit access
    viewer_membership = membership_role
    if user.is_superuser and not is_member:
        viewer_membership = "superuser"

    return {
        "viewer_ecosystem_membership": viewer_membership,
        "is_ecosystem_member": is_member,
    }


# ---------------------------------------------------------------------------
# Batched Query Helpers
# ---------------------------------------------------------------------------

def get_ecosystem_counts_batch(db: Session, ecosystem_ids: List[int]) -> Dict[int, Dict[str, int]]:
    """
    Get agent, member, and content counts for multiple ecosystems in batched queries.

    Returns:
        Dict mapping ecosystem_id -> {agent_count, member_count, content_count}
    """
    if not ecosystem_ids:
        return {}

    # Initialize results with zeros
    results = {eid: {"agent_count": 0, "member_count": 0, "content_count": 0} for eid in ecosystem_ids}

    # Batch query for agent counts (excluding private/none access levels)
    agent_counts = db.query(
        Agent.ecosystem_id,
        func.count(Agent.id).label("count")
    ).filter(
        Agent.ecosystem_id.in_(ecosystem_ids),
        Agent.access_level.notin_(["none", "private"])
    ).group_by(Agent.ecosystem_id).all()

    for row in agent_counts:
        results[row.ecosystem_id]["agent_count"] = row.count

    # Batch query for member counts
    member_counts = db.query(
        UserEcosystemMembership.ecosystem_id,
        func.count(UserEcosystemMembership.id).label("count")
    ).filter(
        UserEcosystemMembership.ecosystem_id.in_(ecosystem_ids)
    ).group_by(UserEcosystemMembership.ecosystem_id).all()

    for row in member_counts:
        results[row.ecosystem_id]["member_count"] = row.count

    # Batch query for content counts
    content_counts = db.query(
        Content.ecosystem_id,
        func.count(Content.id).label("count")
    ).filter(
        Content.ecosystem_id.in_(ecosystem_ids)
    ).group_by(Content.ecosystem_id).all()

    for row in content_counts:
        results[row.ecosystem_id]["content_count"] = row.count

    return results


def get_degradation_batch(
    db: Session,
    scope: str,
    entity_ids: List[int]
) -> Dict[int, Dict[str, Any]]:
    """
    Get degradation status for multiple entities in a single query.

    Args:
        db: Database session
        scope: The scope type ("ecosystem", "agent", "workflow", etc.)
        entity_ids: List of entity IDs to check

    Returns:
        Dict mapping entity_id -> {status, reason, is_degraded}
    """
    if not entity_ids:
        return {}

    # Initialize with healthy defaults
    results = {
        eid: {"status": "healthy", "reason": None, "is_degraded": False}
        for eid in entity_ids
    }

    # Batch query for degradation states
    states = db.query(DegradationState).filter(
        DegradationState.scope == scope,
        DegradationState.entity_id.in_(entity_ids)
    ).all()

    for state in states:
        if state.status != "healthy":
            results[state.entity_id] = {
                "status": state.status,
                "reason": state.reason,
                "is_degraded": state.status in ("degraded", "disabled"),
            }

    return results


def get_job_counts_batch(db: Session, template_ids: List[int]) -> Dict[int, Dict[str, int]]:
    """
    Get install, agent, and ecosystem counts for multiple job templates.

    Returns:
        Dict mapping template_id -> {install_count, agent_count, ecosystem_count}
    """
    if not template_ids:
        return {}

    # Initialize results with zeros
    results = {tid: {"install_count": 0, "agent_count": 0, "ecosystem_count": 0} for tid in template_ids}

    # Batch query for install counts per template
    install_counts = db.query(
        JobRelease.template_id,
        func.count(JobInstall.id).label("count")
    ).join(
        JobInstall, JobInstall.release_id == JobRelease.id
    ).filter(
        JobRelease.template_id.in_(template_ids)
    ).group_by(JobRelease.template_id).all()

    for row in install_counts:
        results[row.template_id]["install_count"] = row.count

    # Batch query for agent counts per template
    agent_counts = db.query(
        JobRelease.template_id,
        func.count(func.distinct(AgentJobAssignment.agent_id)).label("count")
    ).join(
        JobInstall, JobInstall.release_id == JobRelease.id
    ).join(
        AgentJobAssignment, AgentJobAssignment.job_install_id == JobInstall.id
    ).filter(
        JobRelease.template_id.in_(template_ids)
    ).group_by(JobRelease.template_id).all()

    for row in agent_counts:
        results[row.template_id]["agent_count"] = row.count

    # Batch query for ecosystem counts per template
    ecosystem_counts = db.query(
        JobRelease.template_id,
        func.count(func.distinct(JobInstall.ecosystem_id)).label("count")
    ).join(
        JobInstall, JobInstall.release_id == JobRelease.id
    ).filter(
        JobRelease.template_id.in_(template_ids)
    ).group_by(JobRelease.template_id).all()

    for row in ecosystem_counts:
        results[row.template_id]["ecosystem_count"] = row.count

    return results


def get_skill_counts_batch(db: Session, skill_ids: List[int]) -> Dict[int, Dict[str, int]]:
    """
    Get execution and fork counts for multiple skills.

    Note: execution_count and fork_count are stored directly on the Skill model,
    so this function mainly exists for consistency and potential future enrichment.

    Returns:
        Dict mapping skill_id -> {execution_count, fork_count}
    """
    if not skill_ids:
        return {}

    # Skills have execution_count and fork_count directly on the model
    skills = db.query(
        Skill.id,
        Skill.execution_count,
        Skill.fork_count
    ).filter(
        Skill.id.in_(skill_ids)
    ).all()

    return {
        s.id: {
            "execution_count": s.execution_count or 0,
            "fork_count": s.fork_count or 0
        }
        for s in skills
    }


def get_workflow_counts_batch(db: Session, workflow_ids: List[int]) -> Dict[int, Dict[str, int]]:
    """
    Get execution count and fork count for multiple workflows.

    Returns:
        Dict mapping workflow_id -> {execution_count, fork_count, step_count}
    """
    if not workflow_ids:
        return {}

    # Initialize results
    results = {wid: {"execution_count": 0, "fork_count": 0, "step_count": 0} for wid in workflow_ids}

    # Get execution counts from workflow model
    workflows = db.query(
        LangGraphWorkflow.id,
        LangGraphWorkflow.execution_count,
        LangGraphWorkflow.langgraph_definition
    ).filter(
        LangGraphWorkflow.id.in_(workflow_ids)
    ).all()

    for wf in workflows:
        results[wf.id]["execution_count"] = wf.execution_count or 0
        # Count steps from graph definition
        if wf.langgraph_definition:
            results[wf.id]["step_count"] = len(wf.langgraph_definition.get("nodes", []))

    # Batch query for fork counts
    fork_counts = db.query(
        LangGraphWorkflow.forked_from_id,
        func.count(LangGraphWorkflow.id).label("count")
    ).filter(
        LangGraphWorkflow.forked_from_id.in_(workflow_ids)
    ).group_by(LangGraphWorkflow.forked_from_id).all()

    for row in fork_counts:
        if row.forked_from_id in results:
            results[row.forked_from_id]["fork_count"] = row.count

    return results


# ---------------------------------------------------------------------------
# Ecosystem Lookup Helpers
# ---------------------------------------------------------------------------

def get_ecosystems_by_ids(db: Session, ecosystem_ids: List[int]) -> Dict[int, Any]:
    """
    Fetch multiple ecosystems by ID in a single query.

    Returns:
        Dict mapping ecosystem_id -> ecosystem object
    """
    if not ecosystem_ids:
        return {}

    ecosystems = db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).all()
    return {eco.id: eco for eco in ecosystems}


def get_ecosystem_info_batch(db: Session, ecosystem_ids: List[int]) -> Dict[int, Dict[str, Any]]:
    """
    Get basic ecosystem info for multiple ecosystems.

    Returns:
        Dict mapping ecosystem_id -> {id, slug, name, logo_url}
    """
    if not ecosystem_ids:
        return {}

    ecosystems = db.query(
        Ecosystem.id,
        Ecosystem.slug,
        Ecosystem.name,
        Ecosystem.logo_url,
    ).filter(Ecosystem.id.in_(ecosystem_ids)).all()

    return {
        eco.id: {
            "id": eco.id,
            "slug": eco.slug,
            "name": eco.name,
            "logo_url": eco.logo_url,
        }
        for eco in ecosystems
    }


# ---------------------------------------------------------------------------
# Access Control Helpers
# ---------------------------------------------------------------------------

def build_accessible_resources_filter(
    db: Session,
    user: Optional[User],
    resource_model,
    ecosystem_id_field: str = "ecosystem_id",
    access_level_field: str = "access_level",
    listed_field: Optional[str] = "listed",
):
    """
    Build a filter for resources accessible to the user.

    This is a utility to help build queries for resources that:
    - Anonymous users: can only see public, listed resources
    - Authenticated users: can see public resources + resources from member ecosystems
    - Superusers: can see all resources

    Args:
        db: Database session
        user: Current user (may be None)
        resource_model: SQLAlchemy model class
        ecosystem_id_field: Field name for ecosystem_id on the model
        access_level_field: Field name for access_level on the model
        listed_field: Field name for listed flag (None to skip)

    Returns:
        SQLAlchemy filter expression
    """
    from sqlalchemy import or_

    eco_id_attr = getattr(resource_model, ecosystem_id_field)
    access_attr = getattr(resource_model, access_level_field)

    if user is None:
        # Anonymous: only public, listed resources from public ecosystems
        public_ecosystem_ids = db.query(Ecosystem.id).filter(
            Ecosystem.is_active == True,
            Ecosystem.listed == True,
            Ecosystem.access_level == "public"
        ).subquery()

        filters = [
            access_attr.in_(["public"]),
            eco_id_attr.in_(public_ecosystem_ids)
        ]
        if listed_field:
            filters.append(getattr(resource_model, listed_field) == True)
        return filters

    if user.is_superuser:
        # Superuser: see all
        return []

    # Authenticated user
    user_ecosystem_ids = get_user_ecosystem_ids(db, user.id)

    # Public ecosystems
    public_ecosystem_ids = db.query(Ecosystem.id).filter(
        Ecosystem.is_active == True,
        Ecosystem.listed == True,
        Ecosystem.access_level.in_(["public", "authenticated"])
    ).subquery()

    if not user_ecosystem_ids:
        # No memberships - just public resources
        filters = [
            access_attr.in_(["public", "authenticated"]),
            eco_id_attr.in_(public_ecosystem_ids)
        ]
        if listed_field:
            filters.append(getattr(resource_model, listed_field) == True)
        return filters

    # Can see: public listed OR from member ecosystems
    if listed_field:
        listed_attr = getattr(resource_model, listed_field)
        return [
            or_(
                # Public/authenticated listed resources from public ecosystems
                (listed_attr == True) &
                (access_attr.in_(["public", "authenticated"])) &
                (eco_id_attr.in_(public_ecosystem_ids)),
                # Resources from member ecosystems (including unlisted)
                eco_id_attr.in_(user_ecosystem_ids)
            )
        ]
    else:
        return [
            or_(
                (access_attr.in_(["public", "authenticated"])) &
                (eco_id_attr.in_(public_ecosystem_ids)),
                eco_id_attr.in_(user_ecosystem_ids)
            )
        ]


def can_user_access_ecosystem(
    db: Session,
    user: Optional[User],
    ecosystem: Ecosystem,
    ip_address: str = "unknown"
) -> bool:
    """
    Check if a user can access an ecosystem.

    Returns True if:
    - Ecosystem is public and listed
    - User is a member of the ecosystem
    - User is a superuser
    """
    # Public, listed ecosystems are accessible to everyone
    if ecosystem.listed and ecosystem.access_level == "public":
        return True

    # Anonymous users can only access public, listed ecosystems
    if user is None:
        return False

    # Superusers can access everything
    if user.is_superuser:
        return True

    # Check membership
    membership = get_user_membership(db, user.id, ecosystem.id)
    return membership is not None


def can_user_access_resource(
    db: Session,
    user: Optional[User],
    resource_ecosystem_id: int,
    resource_access_level: str,
    resource_listed: bool = True,
) -> bool:
    """
    Check if a user can access a specific resource.

    Returns True if:
    - Resource is public/authenticated and listed
    - User is a member of the resource's ecosystem
    - User is a superuser
    """
    # Public, listed resources
    if resource_listed and resource_access_level in ["public"]:
        return True

    # Anonymous users can only access public resources
    if user is None:
        return False

    # Superusers can access everything
    if user.is_superuser:
        return True

    # Authenticated users can access authenticated-level resources
    if resource_listed and resource_access_level in ["authenticated"]:
        return True

    # Check ecosystem membership
    membership = get_user_membership(db, user.id, resource_ecosystem_id)
    return membership is not None
