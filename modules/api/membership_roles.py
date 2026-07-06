"""
Ecosystem membership role CRUD.

Complements the existing org-role router (``modules/api/org_structure.py``)
but operates on the parallel namespace of *membership* roles — the labels
humans and human-participant accounts carry inside an ecosystem
(``participant``, ``intern``, ``author`` …) — not the coordination-layer
roles used by the agential routing graph.

Surface:

- ``GET    /api/org/membership-roles``                    → list system + ecosystem
- ``GET    /api/org/membership-roles/{slug}``             → single (cascaded)
- ``POST   /api/org/membership-roles``                    → create ecosystem role
- ``PUT    /api/org/membership-roles/{slug}``             → update (system → superuser)
- ``DELETE /api/org/membership-roles/{slug}``             → delete (system → superuser)

Auth:

- Read: ``require_ecosystem_membership_or_superuser``
- Write (ecosystem rows): ``require_ecosystem_admin_or_superuser``
- Write (system rows, ``is_system=True``): superuser **only** — an extra
  ``current_user.is_superuser`` check on top of admin_or_superuser.

Every mutation emits a ``SecurityAudit`` event so ops can reconstruct
role changes from the audit log.  Audit emission is wrapped in a
try/except to avoid breaking the underlying operation on an audit-log
failure, matching the convention in ``modules/api/admin.py``.
"""

from __future__ import annotations

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from modules.api.access import (
    require_ecosystem_admin_or_superuser,
    require_ecosystem_membership_or_superuser,
)
from modules.api.auth import current_active_user
from modules.api.dependencies import get_current_ecosystem_id
from modules.database import get_db
from modules.models import User
from modules.schemas.membership_roles import (
    MembershipRoleCreate,
    MembershipRoleResponse,
    MembershipRoleUpdate,
)
from modules.services.membership_role_service import (
    MembershipRoleService,
    RoleInUseError,
    RoleNotFoundError,
    RoleSlugConflictError,
    SystemRoleMutationError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/org/membership-roles", tags=["membership-roles"])


def _to_response(
    service: MembershipRoleService, role
) -> MembershipRoleResponse:
    """Serialize a role row plus derived member_count."""
    payload = role.to_dict()
    payload["created_at"] = getattr(role, "created_at", None)
    payload["updated_at"] = getattr(role, "updated_at", None)
    payload["member_count"] = service.count_members(role)
    return MembershipRoleResponse.model_validate(payload)


def _audit(
    event_type: str,
    *,
    user: User,
    ecosystem_id: int,
    slug: str,
    details: dict | None = None,
    outcome: str = "success",
) -> None:
    """Best-effort audit emission; never fails the parent request."""
    try:
        from modules.security.audit_service import SecurityAudit

        # SecurityAudit.log is async but we run inside a sync endpoint;
        # the service has a log_sync variant for exactly this case.
        SecurityAudit.log_sync(
            event_type=event_type,
            user_id=user.id if user else None,
            username=getattr(user, "email", None) if user else None,
            ecosystem_id=ecosystem_id,
            resource_type="ecosystem_membership_role",
            resource_id=slug,
            details=details or {},
            outcome=outcome,
        )
    except Exception as audit_err:  # pragma: no cover - defensive
        logger.warning(
            "Failed to write audit log for membership-role mutation (%s %s): %s",
            event_type,
            slug,
            audit_err,
        )


# ---------------------------------------------------------------------------
# Read


@router.get("/", response_model=List[MembershipRoleResponse])
def list_membership_roles(
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """List the membership roles available inside this ecosystem.

    Returns system-wide roles plus any ecosystem-scoped overrides and
    custom roles, sorted by ``sort_order`` ascending.
    """
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = MembershipRoleService(db, ecosystem_id)
    return [_to_response(service, r) for r in service.list_available()]


@router.get("/{slug}", response_model=MembershipRoleResponse)
def get_membership_role(
    slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Fetch a single role by slug.  Cascades ecosystem → system."""
    require_ecosystem_membership_or_superuser(db, user, ecosystem_id)
    service = MembershipRoleService(db, ecosystem_id)
    role = service.get_by_slug(slug)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Membership role '{slug}' not found",
        )
    return _to_response(service, role)


# ---------------------------------------------------------------------------
# Write


@router.post(
    "/",
    response_model=MembershipRoleResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_membership_role(
    payload: MembershipRoleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Create a new ecosystem-scoped role.  System rows are seeded from YAML."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    service = MembershipRoleService(db, ecosystem_id)
    try:
        role = service.create_ecosystem_role(
            slug=payload.slug,
            display_name=payload.display_name,
            access_tier=payload.access_tier.value,
            description=payload.description,
            badge_color=payload.badge_color,
            badge_icon=payload.badge_icon,
            sort_order=payload.sort_order,
            role_config=payload.role_config,
        )
    except RoleSlugConflictError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(e),
        )

    _audit(
        "authz.permission.granted",
        user=user,
        ecosystem_id=ecosystem_id,
        slug=role.slug,
        details={
            "action": "create_membership_role",
            "access_tier": role.access_tier,
            "display_name": role.display_name,
        },
    )
    return _to_response(service, role)


@router.put("/{slug}", response_model=MembershipRoleResponse)
def update_membership_role(
    slug: str,
    payload: MembershipRoleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Update an existing role.

    If the only row matching ``slug`` in this ecosystem's scope is a
    system row (``ecosystem_id IS NULL``), the caller must be a
    superuser.  Otherwise ecosystem admin is sufficient.
    """
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    service = MembershipRoleService(db, ecosystem_id)

    updates = payload.model_dump(exclude_unset=True)
    # Convert enum to its string value for the ORM.
    if "access_tier" in updates and updates["access_tier"] is not None:
        updates["access_tier"] = (
            updates["access_tier"].value
            if hasattr(updates["access_tier"], "value")
            else str(updates["access_tier"])
        )

    try:
        role = service.update_role(
            slug,
            allow_system=bool(user.is_superuser),
            **updates,
        )
    except RoleNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except SystemRoleMutationError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        )

    _audit(
        "authz.permission.granted",
        user=user,
        ecosystem_id=ecosystem_id,
        slug=role.slug,
        details={
            "action": "update_membership_role",
            "fields_changed": sorted(updates.keys()),
            "is_system_row": role.is_system,
        },
    )
    return _to_response(service, role)


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
def delete_membership_role(
    slug: str,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
):
    """Delete an ecosystem role.  Refuses when memberships still reference it."""
    require_ecosystem_admin_or_superuser(db, user, ecosystem_id)
    service = MembershipRoleService(db, ecosystem_id)
    try:
        service.delete_role(slug, allow_system=bool(user.is_superuser))
    except RoleNotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(e),
        )
    except SystemRoleMutationError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(e),
        )
    except RoleInUseError as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": str(e),
                "member_count": e.member_count,
            },
        )

    _audit(
        "authz.permission.revoked",
        user=user,
        ecosystem_id=ecosystem_id,
        slug=slug,
        details={"action": "delete_membership_role"},
    )
    return None
