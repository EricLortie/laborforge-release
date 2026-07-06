"""
Membership role service.

Single source of truth for membership-role CRUD consumed by the REST API,
MCP tools, and anywhere else the platform needs to list/resolve roles.  The
underlying model is :class:`EcosystemMembershipRole`; seeding lives in
``modules/seed_membership_roles.py`` and the runtime cascade in
``modules/participation.resolve_membership_role``.

Design:

- Ecosystem-scoped operations (list/get/create/update/delete) all key on
  ``(ecosystem_id, slug)``.  The listing merges system rows
  (``ecosystem_id IS NULL``) with the target ecosystem's custom rows,
  matching the cascade semantics used at chat/auth time.
- Write operations on ``is_system=True`` rows are rejected at the service
  layer with a dedicated error the API turns into ``403``.  System-role
  edits are a superuser-only operation; the API layer short-circuits
  those before reaching the service.
- ``delete_role`` refuses to drop a role that still has active
  memberships attached; callers get a ``RoleInUseError`` with the count.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.models import EcosystemMembershipRole, UserEcosystemMembership
from modules.participation import resolve_membership_role

logger = logging.getLogger(__name__)


class RoleNotFoundError(Exception):
    """Raised when a slug does not resolve to an existing role."""


class RoleSlugConflictError(Exception):
    """Raised when a slug already exists in the target scope."""


class SystemRoleMutationError(Exception):
    """Raised when a caller tries to mutate a system role via the ecosystem API."""


class RoleInUseError(Exception):
    """Raised when delete is attempted on a role with active memberships."""

    def __init__(self, member_count: int):
        super().__init__(
            f"Role is still referenced by {member_count} active membership(s)"
        )
        self.member_count = member_count


class MembershipRoleService:
    """CRUD and lookup for ``EcosystemMembershipRole`` rows."""

    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # ------------------------------------------------------------------
    # Read

    def list_available(
        self, *, include_inactive: bool = False
    ) -> List[EcosystemMembershipRole]:
        """Return system roles + this ecosystem's custom roles, merged.

        Ecosystem-specific rows with the same slug as a system row shadow
        the system row (the runtime resolver already behaves this way).
        """
        q = self.db.query(EcosystemMembershipRole).filter(
            (EcosystemMembershipRole.ecosystem_id == self.ecosystem_id)
            | (EcosystemMembershipRole.ecosystem_id.is_(None))
        )
        if not include_inactive:
            q = q.filter(EcosystemMembershipRole.is_active.is_(True))

        rows = q.all()

        # Cascade shadowing: ecosystem rows override system rows by slug.
        by_slug: Dict[str, EcosystemMembershipRole] = {}
        for row in rows:
            existing = by_slug.get(row.slug)
            if existing is None or existing.ecosystem_id is None:
                # No prior entry OR prior was system-level → prefer this row
                # if it's ecosystem-scoped, or keep the system row until an
                # ecosystem row arrives.
                if row.ecosystem_id is not None or existing is None:
                    by_slug[row.slug] = row
        return sorted(
            by_slug.values(), key=lambda r: (r.sort_order, r.slug)
        )

    def get_by_slug(self, slug: str) -> Optional[EcosystemMembershipRole]:
        """Cascading lookup — ecosystem-scoped first, falls back to system."""
        return resolve_membership_role(self.db, self.ecosystem_id, slug)

    def get_ecosystem_row(self, slug: str) -> Optional[EcosystemMembershipRole]:
        """Strict ecosystem-only lookup (no cascade)."""
        return (
            self.db.query(EcosystemMembershipRole)
            .filter(
                EcosystemMembershipRole.ecosystem_id == self.ecosystem_id,
                EcosystemMembershipRole.slug == slug,
            )
            .first()
        )

    def get_system_row(self, slug: str) -> Optional[EcosystemMembershipRole]:
        """Strict system-only lookup (no cascade)."""
        return (
            self.db.query(EcosystemMembershipRole)
            .filter(
                EcosystemMembershipRole.ecosystem_id.is_(None),
                EcosystemMembershipRole.slug == slug,
            )
            .first()
        )

    def count_members(self, role: EcosystemMembershipRole) -> int:
        """Number of active memberships currently using this role."""
        return (
            self.db.query(func.count(UserEcosystemMembership.id))
            .filter(
                UserEcosystemMembership.membership_role_id == role.id,
                UserEcosystemMembership.ecosystem_id == self.ecosystem_id,
            )
            .scalar()
            or 0
        )

    # ------------------------------------------------------------------
    # Write

    def create_ecosystem_role(
        self,
        *,
        slug: str,
        display_name: str,
        access_tier: str,
        description: Optional[str] = None,
        badge_color: str = "default",
        badge_icon: Optional[str] = None,
        sort_order: int = 100,
        role_config: Optional[Dict[str, Any]] = None,
    ) -> EcosystemMembershipRole:
        """Create an ecosystem-scoped role.  Collision on slug raises."""
        if self.get_ecosystem_row(slug) is not None:
            raise RoleSlugConflictError(
                f"Role '{slug}' already exists in ecosystem {self.ecosystem_id}"
            )

        role = EcosystemMembershipRole(
            slug=slug,
            display_name=display_name,
            description=description,
            access_tier=access_tier,
            ecosystem_id=self.ecosystem_id,
            badge_color=badge_color,
            badge_icon=badge_icon,
            role_config=role_config or {},
            is_system=False,
            is_active=True,
            sort_order=sort_order,
        )
        self.db.add(role)
        self.db.commit()
        self.db.refresh(role)
        logger.info(
            "Created ecosystem membership role: ecosystem=%s slug=%s tier=%s",
            self.ecosystem_id,
            slug,
            access_tier,
        )
        return role

    def update_role(
        self,
        slug: str,
        *,
        allow_system: bool = False,
        **updates: Any,
    ) -> EcosystemMembershipRole:
        """Update fields on an ecosystem role by slug.

        If a matching ecosystem-scoped row exists we update it; otherwise
        we fall back to the system row.  Editing a system row is gated by
        ``allow_system=True`` which the API layer sets only when the caller
        is a superuser.
        """
        row = self.get_ecosystem_row(slug)
        if row is None:
            row = self.get_system_row(slug)
            if row is None:
                raise RoleNotFoundError(f"Role '{slug}' not found")
            if not allow_system:
                raise SystemRoleMutationError(
                    f"Role '{slug}' is a system role; superuser required"
                )

        allowed_fields = {
            "display_name",
            "description",
            "access_tier",
            "badge_color",
            "badge_icon",
            "sort_order",
            "role_config",
            "is_active",
        }
        for key, value in updates.items():
            if value is None or key not in allowed_fields:
                continue
            setattr(row, key, value)

        self.db.commit()
        self.db.refresh(row)
        logger.info(
            "Updated membership role: id=%s slug=%s fields=%s",
            row.id,
            slug,
            sorted(k for k in updates if updates.get(k) is not None),
        )
        return row

    def delete_role(self, slug: str, *, allow_system: bool = False) -> None:
        """Delete an ecosystem role by slug.

        Refuses when active memberships still reference the role, and
        refuses to touch system rows unless ``allow_system`` is true.
        """
        row = self.get_ecosystem_row(slug)
        if row is None:
            row = self.get_system_row(slug)
            if row is None:
                raise RoleNotFoundError(f"Role '{slug}' not found")
            if not allow_system:
                raise SystemRoleMutationError(
                    f"Role '{slug}' is a system role; superuser required"
                )

        member_count = self.count_members(row)
        if member_count > 0:
            raise RoleInUseError(member_count)

        self.db.delete(row)
        self.db.commit()
        logger.info(
            "Deleted membership role: ecosystem=%s slug=%s",
            self.ecosystem_id,
            slug,
        )
