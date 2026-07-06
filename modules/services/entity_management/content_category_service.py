"""ContentCategory entity service — the taxonomy half of agent publishing.

Closes the parent/child asymmetry left by ``publish_content`` (#758):
agents could author Content into categories but not create the categories
themselves, so an agent curating a content surface still needed a human
to pre-create its taxonomy. First door onto the spine: the
``create_content_category`` MCP tool (content server). The REST creators
(``api/categories.py``) and import/migration writers remain direct-ORM
convergence candidates — ``ContentCategory`` is therefore **not** added
to ``check_direct_orm_writes.WATCHED_ENTITIES`` yet.

``is_system`` is service-managed, mirroring the REST rule: only
categories created in the admin ecosystem are system categories (they
cascade to all tenants), and only cross-tenant-capable callers can write
there in the first place (``_check_tenant_scope``).

Follows ``docs/architecture/ENTITY_SERVICE_PATTERN.md``.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from modules.models import ContentCategory
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Caller-supplied / declarative columns.
CC_ROW_FIELDS: tuple = (
    "slug",
    "name",
    "description",
    "icon",
    "is_public",
    "display_order",
    "engagement_config",
)

# Service-managed columns. ``is_system`` is decided by the admin-ecosystem
# rule, never by the caller.
CC_IGNORE_FIELDS: tuple = (
    "id",
    "ecosystem_id",
    "is_system",
    "created_at",
    "updated_at",
)


class ContentCategoryService(BaseEntityService):
    """Creation spine for ``content_categories``."""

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
        ecosystem_id: int,
        slug: str,
        name: str,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Create a ContentCategory (unique per ``(ecosystem_id, slug)``)."""
        try:
            if not ecosystem_id:
                return EntityResult.failure("ecosystem_id is required")
            # Normalize, don't just lower/strip: a provided slug like "AI & ML"
            # must become "ai-ml", not "ai & ml" — categories appear in discovery
            # URLs and are looked up by slug. slugify is a no-op for clean slugs.
            from slugify import slugify
            slug = slugify(slug or "")
            if not slug:
                return EntityResult.failure("slug is required")
            if not name or not str(name).strip():
                return EntityResult.failure("name is required")

            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            existing = (
                self.db.query(ContentCategory)
                .filter(
                    ContentCategory.ecosystem_id == ecosystem_id,
                    ContentCategory.slug == slug,
                )
                .first()
            )
            if existing is not None:
                return EntityResult.failure(
                    f"Category slug '{slug}' already exists in this ecosystem"
                )

            from modules.constants import ADMIN_ECOSYSTEM_ID

            merged: Dict[str, Any] = {
                "icon": "Article",
                "is_public": True,
                "display_order": 0,
            }
            for key, value in (fields or {}).items():
                if key in CC_IGNORE_FIELDS:
                    continue
                if key in CC_ROW_FIELDS:
                    merged[key] = value
            merged.update(
                ecosystem_id=ecosystem_id,
                slug=slug,
                name=str(name).strip(),
                # Mirrors the REST rule: only admin-ecosystem categories are
                # system categories (which cascade to every tenant).
                is_system=(int(ecosystem_id) == ADMIN_ECOSYSTEM_ID),
            )

            row = ContentCategory(**merged)
            self.db.add(row)
            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created ContentCategory '%s' (id=%s, eco=%s, system=%s)",
                slug, row.id, ecosystem_id, row.is_system,
            )
            return EntityResult.success_created(entity=row)
        except Exception as exc:
            logger.error(
                "Failed to create ContentCategory '%s' in ecosystem %s: %s",
                slug, ecosystem_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))


__all__ = [
    "ContentCategoryService",
    "CC_ROW_FIELDS",
    "CC_IGNORE_FIELDS",
]
