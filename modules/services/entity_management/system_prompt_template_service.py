"""SystemPromptTemplate entity service.

Canonical write spine for the ``system_prompt_templates`` table. Used by
the platform's seed/import paths and the cascading-config layer
(``CascadingConfigManager.set_prompt_template``) to land prompt-template
overrides per-ecosystem with the same row shape the REST + MCP doors
produce.

The lookup key is ``(template_key, ecosystem_id)`` rather than the
typical ``slug`` -- prompt templates aren't browsed by slug, they're
resolved by a stable identifier that callers know (e.g.
``"analysis.standard"``). So the canonical-write method is
``upsert_by_key`` rather than ``upsert_by_slug``; everything else
matches the pattern described in
``docs/architecture/ENTITY_SERVICE_PATTERN.md``.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import SystemPromptTemplate
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Caller-supplied / declarative columns. A package YAML, a settings
# PATCH, or an MCP tool argument can push values for any of these and
# the service will write them onto the row. See ENTITY_SERVICE_PATTERN.md.
SPT_ROW_FIELDS: tuple = (
    "template_key",
    "template_type",
    "name",
    "description",
    "content",
    "variables",
    "canonical_id",
    "is_system_template",
)

# Service-managed columns. The service decides their value (primary key,
# tenancy FK, timestamps). Caller blobs can include them; the service
# silently drops them.
SPT_IGNORE_FIELDS: tuple = (
    "id",
    "ecosystem_id",
    "created_at",
    "updated_at",
)


class SystemPromptTemplateService(BaseEntityService):
    """CRUD coordination for SystemPromptTemplate.

    Public surface:
      * ``upsert_by_key``  -- the canonical entry point for declarative
                              writes (seed, package apply, settings UI).
      * ``create``         -- net-new row; mostly used by tests + a
                              fast path inside ``upsert_by_key``.
      * ``update``         -- mutate an existing row by id.
      * ``delete``         -- remove a non-system row; system rows are
                              read-only by default.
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
    # upsert_by_key -- the canonical write method
    # ------------------------------------------------------------------

    def upsert_by_key(
        self,
        *,
        template_key: str,
        name: str,
        content: str,
        ecosystem_id: Optional[int] = None,
        template_type: str = "custom",
        description: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create a SystemPromptTemplate by ``(template_key, ecosystem_id)``.

        ``ecosystem_id=None`` is allowed (and meaningful): it means the
        row is a *system default* template, distinct from any tenant
        ecosystem's override. The UniqueConstraint on
        ``(template_key, ecosystem_id)`` permits one NULL row per
        template_key alongside the per-ecosystem rows.

        ``fields`` is a passthrough blob filtered against ``SPT_ROW_FIELDS``;
        keys in ``SPT_IGNORE_FIELDS`` and unknown keys are silently
        dropped so callers can hand the whole config dict in.
        """
        try:
            if not template_key:
                return EntityResult.failure("template_key is required")
            if not name or not str(name).strip():
                return EntityResult.failure("name is required")
            if content is None:
                # Empty string is allowed (a deliberate empty override);
                # None means "the caller forgot to populate this".
                return EntityResult.failure("content is required")

            # Multi-tenancy guard: tenant callers may only manage
            # templates in their own ecosystem. ``ecosystem_id=None``
            # (a system-default template) is refused for tenants.
            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            merged: Dict[str, Any] = {
                "template_key": template_key,
                "name": name,
                "content": content,
                "template_type": template_type,
            }
            if description is not None:
                merged["description"] = description
            for key, value in (fields or {}).items():
                if key in SPT_IGNORE_FIELDS:
                    continue
                if key in SPT_ROW_FIELDS:
                    merged[key] = value

            # Lookup by composite key. ecosystem_id may be NULL for
            # system-default rows; SQLAlchemy's `==` works for that
            # case under the standard ANSI NULL semantics in Postgres.
            query = self.db.query(SystemPromptTemplate).filter(
                SystemPromptTemplate.template_key == template_key,
            )
            if ecosystem_id is None:
                query = query.filter(SystemPromptTemplate.ecosystem_id.is_(None))
            else:
                query = query.filter(
                    SystemPromptTemplate.ecosystem_id == ecosystem_id,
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
                    "Updated SystemPromptTemplate '%s' (ecosystem=%s, fields=%s)",
                    existing.template_key, existing.ecosystem_id, changed,
                )
                return EntityResult.success_updated(
                    entity=existing, changed_fields=changed,
                )

            row = SystemPromptTemplate(
                ecosystem_id=ecosystem_id,
                **merged,
            )
            self.db.add(row)
            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created SystemPromptTemplate '%s' (ecosystem=%s)",
                row.template_key, row.ecosystem_id,
            )
            return EntityResult.success_created(entity=row)
        except Exception as exc:
            logger.error(
                "Failed to upsert SystemPromptTemplate %s/%s: %s",
                template_key, ecosystem_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # update -- explicit by-id mutator
    # ------------------------------------------------------------------

    def update(
        self,
        *,
        template_id: int,
        updates: Dict[str, Any],
        allow_system: bool = False,
    ) -> EntityResult:
        """Apply field updates to a SystemPromptTemplate by id.

        ``allow_system`` defaults False -- system templates
        (``is_system_template=True``) are read-only by default to
        protect the platform's bootstrap defaults. Seeders pass True
        because they own the flag.
        """
        try:
            row = (
                self.db.query(SystemPromptTemplate)
                .filter(SystemPromptTemplate.id == template_id)
                .first()
            )
            if not row:
                return EntityResult.failure(
                    f"SystemPromptTemplate {template_id} not found"
                )

            # Multi-tenancy guard: tenant callers may only update
            # templates in their own ecosystem.
            scope_error = self._check_tenant_scope(row.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            if row.is_system_template and not allow_system:
                return EntityResult.failure(
                    "System templates cannot be modified; fork to create an "
                    "editable copy or pass allow_system=True"
                )

            changed: List[str] = []
            for key, value in updates.items():
                if key in SPT_IGNORE_FIELDS:
                    continue
                if key not in SPT_ROW_FIELDS:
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
            logger.error(
                "Failed to update SystemPromptTemplate %s: %s",
                template_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # delete -- removes a non-system override row
    # ------------------------------------------------------------------

    def delete(
        self,
        *,
        template_id: int,
        allow_system: bool = False,
    ) -> EntityResult:
        """Delete a SystemPromptTemplate row.

        The intended use is "reset this ecosystem's override and fall
        back to the system default". Pass ``allow_system=True`` to
        delete a system-default row (rare; mainly migrations).
        """
        try:
            row = (
                self.db.query(SystemPromptTemplate)
                .filter(SystemPromptTemplate.id == template_id)
                .first()
            )
            if not row:
                return EntityResult.failure(
                    f"SystemPromptTemplate {template_id} not found"
                )

            # Multi-tenancy guard.
            scope_error = self._check_tenant_scope(row.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            if row.is_system_template and not allow_system:
                return EntityResult.failure(
                    "System templates cannot be deleted"
                )
            self.db.delete(row)
            self._commit_if_auto()
            return EntityResult.success_deleted(entity=row)
        except Exception as exc:
            logger.error(
                "Failed to delete SystemPromptTemplate %s: %s",
                template_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))


__all__ = [
    "SystemPromptTemplateService",
    "SPT_ROW_FIELDS",
    "SPT_IGNORE_FIELDS",
]
