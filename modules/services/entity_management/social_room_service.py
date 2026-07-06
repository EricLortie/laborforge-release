"""SocialRoom entity service.

Canonical write spine for the ``social_rooms`` table. Covers:

  * MCP social tool   -- ``mcp_servers/social/server.py:create_social_room``
  * Agent rooms       -- ``services/agent_rooms_service.py`` (agent-
                         created rooms; chat or forum format)
  * Seeders           -- ``conversations/social_room_seeder.py``

Lookup key is the composite ``(owner_ecosystem_id, scope, slug)``
matching the model's UniqueConstraint. The canonical write method is
``upsert_by_owner_scope_slug`` -- not the bare ``upsert_by_slug`` shape
the simpler entities use, because rooms reuse slugs across ecosystems
and the scope (``"ecosystem"`` vs ``"platform"``) is part of identity.

Follows ``docs/architecture/ENTITY_SERVICE_PATTERN.md``.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from slugify import slugify
from sqlalchemy.orm import Session

from modules.models import SocialRoom
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Caller-supplied / declarative columns.
SR_ROW_FIELDS: tuple = (
    # Identity / topology
    "owner_ecosystem_id",
    "scope",
    "slug",
    "display_name",
    "description",
    "tags",
    # Policy + flags
    "visibility_policy",
    "featured",
    "is_system_room",
    # Backing conversation (chat-format rooms)
    "conversation_id",
    # Forum-shape extensions (Agent Rooms v2)
    "room_format",
    "subject",
    "target_artifact_description",
    "target_artifact_schema",
    "open_questions",
    "termination_policy",
    "active_speaker_cap",
)

# Service-managed / lifecycle columns.
SR_IGNORE_FIELDS: tuple = (
    "id",
    "created_at",
    "updated_at",
    # Set by the close-room flow, not by the caller.
    "terminated_at",
)


# Default visibility policy applied to new ecosystem-scoped rooms when
# the caller doesn't supply one. Platform-scoped rooms (e.g. The Lofts)
# typically pass a different policy explicitly; the service doesn't
# guess at it.
DEFAULT_ECOSYSTEM_VISIBILITY_POLICY: Dict[str, str] = {
    "discover": "ecosystem_members",
    "join": "ecosystem_members",
    "post": "ecosystem_members",
    "reply": "ecosystem_members",
}


class SocialRoomService(BaseEntityService):
    """CRUD coordination for SocialRoom.

    Public surface:
      * upsert_by_owner_scope_slug -- canonical entry point.
      * update                     -- by-id mutator.
      * close                      -- focused helper that flips
                                      ``terminated_at`` (the field is in
                                      IGNORE_FIELDS so the regular
                                      update() can't set it).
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

    # ------------------------------------------------------------------
    # upsert_by_owner_scope_slug -- the canonical write method
    # ------------------------------------------------------------------

    def upsert_by_owner_scope_slug(
        self,
        *,
        slug: str,
        scope: str = "ecosystem",
        owner_ecosystem_id: Optional[int] = None,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create a SocialRoom by ``(owner_ecosystem_id, scope, slug)``.

        ``scope="platform"`` means a platform-wide room (typically The
        Lofts); ``scope="ecosystem"`` is per-tenant. ``owner_ecosystem_id``
        is the tenant ID for ecosystem-scoped rooms; for platform-
        scoped rooms it can be NULL or point at the platform-owning
        ecosystem (Lofts is owned by The Lofts ecosystem with scope=
        platform).

        ``slug`` is required. If omitted by the caller but a
        ``display_name`` is supplied, the slug is derived via slugify.
        """
        try:
            if not slug:
                if display_name:
                    slug = slugify(display_name)
                else:
                    return EntityResult.failure("slug is required")
            if not scope:
                return EntityResult.failure("scope is required")

            # Multi-tenancy guard: tenant callers may only create rooms
            # in their own ecosystem. ``owner_ecosystem_id=None``
            # (platform-scoped room, e.g. The Lofts) is refused for
            # tenants.
            scope_error = self._check_tenant_scope(owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            merged: Dict[str, Any] = {
                "slug": slug,
                "scope": scope,
                "owner_ecosystem_id": owner_ecosystem_id,
            }
            if display_name is not None:
                merged["display_name"] = display_name
            if description is not None:
                merged["description"] = description
            for key, value in (fields or {}).items():
                if key in SR_IGNORE_FIELDS:
                    continue
                if key in SR_ROW_FIELDS:
                    merged[key] = value

            # Composite-key lookup. owner_ecosystem_id may be NULL for
            # platform-scoped rooms with no owning tenant.
            query = self.db.query(SocialRoom).filter(
                SocialRoom.scope == scope,
                SocialRoom.slug == slug,
            )
            if owner_ecosystem_id is None:
                query = query.filter(SocialRoom.owner_ecosystem_id.is_(None))
            else:
                query = query.filter(
                    SocialRoom.owner_ecosystem_id == owner_ecosystem_id,
                )
            existing = query.first()

            if existing:
                changed: List[str] = []
                for key, value in merged.items():
                    if getattr(existing, key, None) != value:
                        setattr(existing, key, value)
                        changed.append(key)
                if not changed:
                    return EntityResult.success_no_change(existing)
                existing.updated_at = datetime.now(timezone.utc)
                self._commit_if_auto()
                self.db.refresh(existing)
                logger.info(
                    "Updated SocialRoom '%s/%s/%s' (id=%s, fields=%s)",
                    scope, owner_ecosystem_id, slug, existing.id, changed,
                )
                return EntityResult.success_updated(
                    entity=existing, changed_fields=changed,
                )

            # Apply sensible defaults that match the model's column
            # defaults; callers can override via the fields blob.
            kwargs: Dict[str, Any] = dict(merged)
            kwargs.setdefault("tags", [])
            kwargs.setdefault("featured", False)
            kwargs.setdefault("is_system_room", False)
            kwargs.setdefault("room_format", "chat")
            kwargs.setdefault("open_questions", [])
            kwargs.setdefault("termination_policy", {})
            kwargs.setdefault("active_speaker_cap", 5)
            kwargs.setdefault(
                "visibility_policy", dict(DEFAULT_ECOSYSTEM_VISIBILITY_POLICY),
            )
            row = SocialRoom(**kwargs)
            self.db.add(row)
            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created SocialRoom '%s/%s/%s' (id=%s)",
                scope, owner_ecosystem_id, slug, row.id,
            )
            return EntityResult.success_created(entity=row)
        except Exception as exc:
            logger.error(
                "Failed to upsert SocialRoom %s/%s/%s: %s",
                scope, owner_ecosystem_id, slug, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # update -- by-id mutator
    # ------------------------------------------------------------------

    def update(
        self,
        *,
        room_id: int,
        updates: Dict[str, Any],
    ) -> EntityResult:
        """Apply field updates to a SocialRoom by id.

        IGNORE_FIELDS suppress writes to lifecycle fields like
        ``terminated_at`` -- callers that want to close the room
        should use ``close()`` instead.
        """
        try:
            row = (
                self.db.query(SocialRoom)
                .filter(SocialRoom.id == room_id)
                .first()
            )
            if not row:
                return EntityResult.failure(f"SocialRoom {room_id} not found")

            # Multi-tenancy guard: tenant callers may only update rooms
            # they own.
            scope_error = self._check_tenant_scope(row.owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            changed: List[str] = []
            for key, value in updates.items():
                if key in SR_IGNORE_FIELDS:
                    continue
                if key not in SR_ROW_FIELDS:
                    continue
                if getattr(row, key, None) != value:
                    setattr(row, key, value)
                    changed.append(key)

            if not changed:
                return EntityResult.success_no_change(row)
            row.updated_at = datetime.now(timezone.utc)
            self._commit_if_auto()
            self.db.refresh(row)
            return EntityResult.success_updated(
                entity=row, changed_fields=changed,
            )
        except Exception as exc:
            logger.error("Failed to update SocialRoom %s: %s", room_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # close -- the lifecycle terminator
    # ------------------------------------------------------------------

    def close(
        self,
        *,
        room_id: int,
        terminated_at: Optional[datetime] = None,
    ) -> EntityResult:
        """Close a room by stamping ``terminated_at``.

        ``terminated_at`` is in IGNORE_FIELDS so the regular update()
        can't touch it. This helper is the single legitimate path.
        Idempotent: closing an already-closed room is a no-change.
        """
        try:
            row = (
                self.db.query(SocialRoom)
                .filter(SocialRoom.id == room_id)
                .first()
            )
            if not row:
                return EntityResult.failure(f"SocialRoom {room_id} not found")

            # Multi-tenancy guard: tenant callers may only close rooms
            # they own.
            scope_error = self._check_tenant_scope(row.owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            if row.terminated_at is not None:
                return EntityResult.success_no_change(row)
            row.terminated_at = terminated_at or datetime.now(timezone.utc)
            row.updated_at = datetime.now(timezone.utc)
            self._commit_if_auto()
            self.db.refresh(row)
            return EntityResult.success_updated(
                entity=row, changed_fields=["terminated_at"],
            )
        except Exception as exc:
            logger.error("Failed to close SocialRoom %s: %s", room_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))


__all__ = [
    "SocialRoomService",
    "SR_ROW_FIELDS",
    "SR_IGNORE_FIELDS",
    "DEFAULT_ECOSYSTEM_VISIBILITY_POLICY",
]
