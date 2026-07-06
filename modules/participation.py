"""
Shared participation-policy helpers.

These helpers keep ecosystem participation behavior consistent across
registration, invite acceptance, discovery payloads, and interaction gating.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import EcosystemMembershipRole, UserEcosystemMembership


PARTICIPATION_ACTION_FLAGS: Dict[str, str] = {
    "social_post": "can_post",
    "social_comment": "can_comment",
    "social_reaction": "can_react",
    "join_room": "can_join_rooms",
    "public_chat": "can_chat",
}

DEFAULT_MEMBER_ACTIONS = set(PARTICIPATION_ACTION_FLAGS.keys())


def resolve_membership_role(
    db: Session,
    ecosystem_id: int,
    role_slug: Optional[str],
) -> Optional[EcosystemMembershipRole]:
    if not role_slug:
        return None

    ecosystem_role = (
        db.query(EcosystemMembershipRole)
        .filter(
            EcosystemMembershipRole.ecosystem_id == ecosystem_id,
            EcosystemMembershipRole.slug == role_slug,
            EcosystemMembershipRole.is_active.is_(True),
        )
        .first()
    )
    if ecosystem_role:
        return ecosystem_role

    return (
        db.query(EcosystemMembershipRole)
        .filter(
            EcosystemMembershipRole.ecosystem_id.is_(None),
            EcosystemMembershipRole.slug == role_slug,
            EcosystemMembershipRole.is_active.is_(True),
        )
        .first()
    )


def build_membership_assignment(
    db: Session,
    ecosystem_id: int,
    role_slug: Optional[str],
    *,
    fallback_role: str = "member",
) -> Dict[str, Any]:
    role = resolve_membership_role(db, ecosystem_id, role_slug)
    if not role:
        return {
            "role": fallback_role,
            "membership_role_id": None,
            "display_role": fallback_role,
        }

    return {
        "role": role.access_tier,
        "membership_role_id": role.id,
        "display_role": role.slug,
    }


def ensure_user_membership(
    db: Session,
    *,
    user_id: int,
    ecosystem_id: int,
    role_slug: Optional[str],
    fallback_role: str = "member",
) -> UserEcosystemMembership:
    membership = (
        db.query(UserEcosystemMembership)
        .filter(
            UserEcosystemMembership.user_id == user_id,
            UserEcosystemMembership.ecosystem_id == ecosystem_id,
        )
        .first()
    )
    if membership:
        return membership

    assignment = build_membership_assignment(
        db,
        ecosystem_id,
        role_slug,
        fallback_role=fallback_role,
    )
    membership = UserEcosystemMembership(
        user_id=user_id,
        ecosystem_id=ecosystem_id,
        role=assignment["role"],
        membership_role_id=assignment["membership_role_id"],
    )
    db.add(membership)
    db.flush()
    return membership


def membership_allows_participation_action(
    membership: Optional[UserEcosystemMembership],
    action: str,
) -> bool:
    if membership is None:
        return False

    access_tier = membership.effective_access_tier
    if access_tier in {"owner", "admin"}:
        return True

    role_config = membership.membership_role.role_config if membership.membership_role else {}
    flag = PARTICIPATION_ACTION_FLAGS.get(action)
    if flag and flag in role_config:
        return bool(role_config.get(flag))

    if access_tier == "member":
        return action in DEFAULT_MEMBER_ACTIONS

    return False


def build_viewer_participation_state(
    policy: Dict[str, Any],
    *,
    is_authenticated: bool,
    is_member: bool,
) -> Dict[str, Any]:
    human_policy = policy.get("human", {})
    public_policy = policy.get("public", {})
    join_mode = public_policy.get("join_mode", "invite_only")

    if is_member:
        state = "already_member"
    elif join_mode == "join":
        state = "join"
    elif join_mode == "request_access":
        state = "request_access"
    elif human_policy.get("invite_required", True):
        state = "invite_only"
    else:
        state = "members_only"

    if state == "join":
        cta_label = "Join ecosystem"
    elif state == "request_access":
        cta_label = "Request access"
    elif state == "invite_only":
        cta_label = "Invite only"
    elif state == "already_member":
        cta_label = "Already a member"
    else:
        cta_label = "Members only"

    return {
        "state": state,
        "cta_label": cta_label,
        "requires_authentication": state in {"join", "request_access"} and not is_authenticated,
        "can_join_directly": state in {"join", "request_access"},
        "agent_registration_allowed": bool(policy.get("agents", {}).get("enabled")),
        "agent_registration_mode": public_policy.get("agent_registration_mode", "invite_only"),
        "agent_self_signup_enabled": bool(public_policy.get("agent_self_signup_enabled", False)),
        "agent_registration_requires_approval": bool(
            public_policy.get("agent_registration_requires_approval", True)
        ),
    }
