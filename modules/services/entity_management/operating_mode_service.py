"""OperatingMode entity service.

Canonical write spine for the ``operating_modes`` table — the agent operating-mode
entity (see docs/architecture/AGENT_MODES_AND_RESUMPTION_KEYSTONE.md, Part III).
All four doors (Import / Seed / REST API / MCP) route OperatingMode writes here so
a mode authored as a package is bit-identical to one created via the API or MCP.

Lookup key is ``(owner_ecosystem_id, slug)``; ``upsert_by_slug`` is the canonical
write for the importer-shaped flows (package apply, seed) that dominate. Follows
docs/architecture/ENTITY_SERVICE_PATTERN.md; mirrors SystemPromptTemplateService.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import OperatingMode
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Caller-supplied / declarative columns. A package YAML, a REST PATCH, or an MCP
# tool argument can push values for any of these. See ENTITY_SERVICE_PATTERN.md.
OPERATING_MODE_ROW_FIELDS: tuple = (
    "slug",
    "display_name",
    "description",
    "category",
    "visibility",
    "assignability",
    "tool_policy",
    "capability_policy",
    "job_policy",
    "workflow_policy",
    "prompt_addition",
    "skill_slugs",
    "model_tier",
    "enforcement",
    "is_published",
    "canonical_id",
    "icon_url",
)

# Service-managed columns. Caller blobs can include them; the service silently
# drops them so a buggy/malicious caller cannot set the PK, the tenancy FK, or
# timestamps.
OPERATING_MODE_IGNORE_FIELDS: tuple = (
    "id",
    "owner_ecosystem_id",
    "created_at",
    "updated_at",
    "published_at",
)


class OperatingModeService(BaseEntityService):
    """CRUD coordination for OperatingMode.

    Public surface:
      * ``upsert_by_slug`` -- the canonical entry point for declarative writes
                              (seed, package apply, REST/MCP authoring).
      * ``update``         -- mutate an existing row by id.
      * ``delete``         -- remove a row by id.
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
    # upsert_by_slug -- the canonical write method
    # ------------------------------------------------------------------

    def upsert_by_slug(
        self,
        *,
        owner_ecosystem_id: Optional[int],
        slug: str,
        display_name: str,
        description: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create an OperatingMode by ``(owner_ecosystem_id, slug)``.

        ``owner_ecosystem_id=None`` is a platform-scoped mode (refused for tenant
        callers by the tenant guard). ``fields`` is a passthrough blob filtered
        against ``OPERATING_MODE_ROW_FIELDS``; ignored/unknown keys are dropped so
        callers can hand the whole config dict in.
        """
        try:
            if not slug or not str(slug).strip():
                return EntityResult.failure("slug is required")
            if not display_name or not str(display_name).strip():
                return EntityResult.failure("display_name is required")

            # Multi-tenancy guard: tenant callers may only manage modes in their
            # own ecosystem; owner_ecosystem_id=None (platform-scoped) is refused.
            scope_error = self._check_tenant_scope(owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            merged: Dict[str, Any] = {
                "slug": slug,
                "display_name": display_name,
            }
            if description is not None:
                merged["description"] = description
            for key, value in (fields or {}).items():
                if key in OPERATING_MODE_IGNORE_FIELDS:
                    continue
                if key in OPERATING_MODE_ROW_FIELDS:
                    merged[key] = value

            query = self.db.query(OperatingMode).filter(
                OperatingMode.slug == slug,
            )
            if owner_ecosystem_id is None:
                query = query.filter(OperatingMode.owner_ecosystem_id.is_(None))
            else:
                query = query.filter(
                    OperatingMode.owner_ecosystem_id == owner_ecosystem_id,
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
                    "Updated OperatingMode '%s' (ecosystem=%s, fields=%s)",
                    existing.slug, existing.owner_ecosystem_id, changed,
                )
                return EntityResult.success_updated(
                    entity=existing, changed_fields=changed,
                )

            row = OperatingMode(
                owner_ecosystem_id=owner_ecosystem_id,
                **merged,
            )
            self.db.add(row)
            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created OperatingMode '%s' (ecosystem=%s)",
                row.slug, row.owner_ecosystem_id,
            )
            return EntityResult.success_created(entity=row)
        except Exception as exc:
            logger.error(
                "Failed to upsert OperatingMode %s/%s: %s",
                owner_ecosystem_id, slug, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # update -- explicit by-id mutator
    # ------------------------------------------------------------------

    def update(
        self,
        *,
        mode_id: int,
        updates: Dict[str, Any],
    ) -> EntityResult:
        """Apply field updates to an OperatingMode by id (ROW_FIELDS only)."""
        try:
            row = (
                self.db.query(OperatingMode)
                .filter(OperatingMode.id == mode_id)
                .first()
            )
            if not row:
                return EntityResult.failure(f"OperatingMode {mode_id} not found")

            scope_error = self._check_tenant_scope(row.owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            changed: List[str] = []
            for key, value in updates.items():
                if key in OPERATING_MODE_IGNORE_FIELDS:
                    continue
                if key not in OPERATING_MODE_ROW_FIELDS:
                    continue
                if getattr(row, key, None) != value:
                    setattr(row, key, value)
                    changed.append(key)

            if not changed:
                return EntityResult.success_no_change(row)
            row.updated_at = datetime.now(timezone.utc)
            self._commit_if_auto()
            self.db.refresh(row)
            return EntityResult.success_updated(entity=row, changed_fields=changed)
        except Exception as exc:
            logger.error("Failed to update OperatingMode %s: %s", mode_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # delete
    # ------------------------------------------------------------------

    def delete(self, *, mode_id: int) -> EntityResult:
        """Delete an OperatingMode row by id."""
        try:
            row = (
                self.db.query(OperatingMode)
                .filter(OperatingMode.id == mode_id)
                .first()
            )
            if not row:
                return EntityResult.failure(f"OperatingMode {mode_id} not found")

            scope_error = self._check_tenant_scope(row.owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            self.db.delete(row)
            self._commit_if_auto()
            return EntityResult.success_deleted(entity=row)
        except Exception as exc:
            logger.error("Failed to delete OperatingMode %s: %s", mode_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))


__all__ = [
    "OperatingModeService",
    "OPERATING_MODE_ROW_FIELDS",
    "OPERATING_MODE_IGNORE_FIELDS",
]
