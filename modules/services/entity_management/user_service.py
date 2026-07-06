"""User entity service — platform-level principal creation.

The AEP Phase-3 spine for ``users``: ``create_user`` becomes an
**admin-agent capability** (``admin.create_user``, pinned at
``dual_control`` in the oversight policy document) rather than a
human-only REST flow. Tenancy is enforced twice: this service refuses
non-system callers via ``_refuse_platform_creation`` (users are
platform-level principals, not tenant rows), and the dispatcher gates the
MCP tool by capability.

First door onto the spine: the admin MCP tool
(``mcp_servers/admin/tools/entity_user_tools.py``). The existing writers
— the REST register + invitation flows in ``api/auth.py`` (which carry
two drifted inline copies of the row construction), ``import_data``, and
``migration`` — are convergence candidates, so ``User`` is **deliberately
not yet** in ``check_direct_orm_writes.WATCHED_ENTITIES``. The row this
service writes is bit-identical to the REST register path's.

Hard rule: **``is_superuser`` is not settable through this service** —
not as a parameter, not via the fields blob. Agent-driven privilege
escalation is structurally impossible here; superusers are an operator
concern.

Follows ``docs/architecture/ENTITY_SERVICE_PATTERN.md``.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import User
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Caller-suppliable columns (named params or the fields blob).
USER_ROW_FIELDS: tuple = (
    "email",
    "username",
    "is_active",
    "timezone",
    "language_preference",
    "ui_theme",
    "notification_preferences",
    "privacy_settings",
)

# Service-/auth-/operator-managed columns. ``is_superuser`` is listed here
# on purpose and additionally hard-pinned to False at construction.
USER_IGNORE_FIELDS: tuple = (
    "id",
    "hashed_password",   # derived from the password param, never raw
    "is_superuser",      # NEVER agent-settable — privilege escalation
    "login_count",
    "created_at",
    "updated_at",
    "last_login",
)

# Column defaults mirroring the REST register path (api/auth.py) so a row
# created through this door is bit-identical to one created through that
# one. Single source for both this service's defaults and its tests.
USER_DEFAULTS: Dict[str, Any] = {
    "is_active": True,
    "timezone": "UTC",
    "language_preference": "en",
    "ui_theme": "light",
    "notification_preferences": {
        "email_notifications": True,
        "push_notifications": True,
        "task_updates": True,
    },
    "privacy_settings": {
        "profile_public": False,
        "activity_visible": False,
        "data_analytics": True,
    },
}


class UserService(BaseEntityService):
    """Creation spine for platform users.

    Public surface is deliberately minimal: ``create`` only. Updates,
    deactivation, and superuser management stay on their existing
    operator surfaces until those doors converge.
    """

    def __init__(
        self,
        db: Session,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
        skip_lifecycle_hooks: bool = False,
        auto_commit: bool = True,
        caller: Optional[CallerContext] = None,
    ) -> None:
        super().__init__(
            db=db,
            user_id=user_id,
            skip_versioning=skip_versioning,
            skip_lifecycle_hooks=skip_lifecycle_hooks,
            auto_commit=auto_commit,
            caller=caller,
        )

    def create(
        self,
        *,
        email: str,
        username: Optional[str] = None,
        password: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        role_slug: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Create a platform user (system agents / superusers only).

        Args:
            email: Required; unique.
            username: Optional; derived from the email local-part when
                omitted, made unique with a numeric suffix (the exact
                REST-register behavior).
            password: Optional. When provided it is hashed with the
                platform's canonical ``hash_password``; when omitted the
                account is created password-less (``hashed_password=""``,
                the invitation-flow shape) and the human completes setup
                via the existing invite/reset surfaces.
            ecosystem_id: Optional ecosystem to grant membership in
                (via the canonical ``ensure_user_membership``).
            role_slug: Membership role when ``ecosystem_id`` is given.
            fields: ROW_FIELDS blob; IGNORE/unknown keys silently drop.
        """
        try:
            refuse = self._refuse_platform_creation("user")
            if refuse:
                return EntityResult.failure(refuse)

            email = (email or "").strip().lower()
            if not email or "@" not in email:
                return EntityResult.failure("A valid email is required")

            existing = self.db.query(User).filter(User.email == email).first()
            if existing is not None:
                return EntityResult.failure(f"A user with email '{email}' already exists")

            resolved_username = self._unique_username(username or email.split("@")[0])

            from modules.security.passwords import hash_password

            merged: Dict[str, Any] = {**USER_DEFAULTS}
            for key, value in (fields or {}).items():
                if key in USER_IGNORE_FIELDS:
                    continue
                if key in USER_ROW_FIELDS:
                    merged[key] = value
            merged.update(
                email=email,
                username=resolved_username,
                hashed_password=hash_password(password) if password else "",
                is_superuser=False,  # hard-pinned; see module docstring
                login_count=0,
            )

            row = User(**merged)
            self.db.add(row)
            self.db.flush()

            membership_info: Optional[Dict[str, Any]] = None
            if ecosystem_id:
                from modules.participation import ensure_user_membership

                membership = ensure_user_membership(
                    self.db,
                    user_id=row.id,
                    ecosystem_id=int(ecosystem_id),
                    role_slug=role_slug,
                )
                membership_info = {
                    "ecosystem_id": int(ecosystem_id),
                    "membership_id": getattr(membership, "id", None),
                }

            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created user '%s' (id=%s, username=%s, membership=%s) via UserService",
                email, row.id, resolved_username, membership_info,
            )
            result = EntityResult.success_created(entity=row)
            if membership_info:
                result.warnings.append(
                    f"membership granted in ecosystem {membership_info['ecosystem_id']}"
                )
            return result
        except Exception as exc:
            logger.error("Failed to create user '%s': %s", email, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    def _unique_username(self, base: str) -> str:
        """Numeric-suffix uniqueness, mirroring the REST register path."""
        base = (base or "user").strip() or "user"
        candidate = base
        counter = 1
        while self.db.query(User).filter_by(username=candidate).first():
            candidate = f"{base}{counter}"
            counter += 1
        return candidate


__all__ = [
    "UserService",
    "USER_ROW_FIELDS",
    "USER_IGNORE_FIELDS",
    "USER_DEFAULTS",
]
