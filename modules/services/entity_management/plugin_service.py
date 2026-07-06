"""TenantPlugin entity service.

Canonical write spine for the ``tenant_plugins`` table — tenant-authored runnable
code ("mods"). All four doors (Import / Seed / REST API / MCP) route TenantPlugin
writes here so a plugin authored as a package is bit-identical to one created via
the API or MCP. Lookup key is ``(ecosystem_id, slug)``.

Phase 1 scope: ingestion + audit persistence only. ``ingest_package`` maps a
``PluginPackageReader`` + the analyzer's per-package verdict into a versioned row
with the right ``approval_state``. Execution (Phase 2) is a separate service.
Follows docs/architecture/ENTITY_SERVICE_PATTERN.md; mirrors OperatingModeService.
See docs/plans/TENANT_PLUGIN_SYSTEM.md.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import TenantPlugin
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Caller-supplied / declarative columns. A package manifest, a REST PATCH, or an
# MCP tool argument can push values for any of these. See ENTITY_SERVICE_PATTERN.md.
#
# NOTE: ``risk_score`` and ``approval_state`` are set by the trusted ingestion
# path (package apply / seed) from the analyzer verdict. The REST door must NOT
# forward tenant-controlled ``approval_state`` — a tenant may not self-approve.
PLUGIN_ROW_FIELDS: tuple = (
    "slug",
    "name",
    "description",
    "runtime",
    "target_ecosystem",
    "is_platform_agent",
    "entry_points",
    "requested_capabilities",
    "egress_allowlist",
    "limits",
    "source_files",
    "source_checksum",
    "risk_score",
    "approval_state",
    "is_active",
    "version",
    "visibility",
    "is_published",
    "listed",
    "tags",
    "canonical_id",
)

# Service-managed columns. Caller blobs can include them; the service silently
# drops them so a buggy/malicious caller cannot set the PK, the tenancy FK,
# timestamps, or the runtime/degradation bookkeeping.
PLUGIN_IGNORE_FIELDS: tuple = (
    "id",
    "ecosystem_id",
    "created_at",
    "updated_at",
    "published_at",
    "created_by_user_id",
    "last_executed_at",
    "execution_count",
    "disabled_by",
    "disabled_reason",
)

# JSONB columns — flagged modified explicitly so in-place mutations persist.
_PLUGIN_JSON_FIELDS = (
    "entry_points",
    "requested_capabilities",
    "egress_allowlist",
    "limits",
    "source_files",
    "tags",
)

# Analyzer per-package verdict -> plugin approval_state.
_VERDICT_TO_STATE = {
    "pass": "approved",
    "escalate": "pending",
    "reject": "rejected",
}


class PluginService(BaseEntityService):
    """CRUD coordination for TenantPlugin.

    Public surface:
      * ``upsert_by_slug`` -- canonical declarative write (seed / package apply /
                              REST / MCP authoring).
      * ``ingest_package`` -- Phase-1 convenience: reader + analyzer verdict -> row.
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
        ecosystem_id: Optional[int],
        slug: str,
        name: str,
        description: Optional[str] = None,
        runtime: str = "python3.11",
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create a TenantPlugin by ``(ecosystem_id, slug)``.

        ``ecosystem_id=None`` is a platform-scoped plugin (refused for tenant
        callers by the tenant guard). ``fields`` is a passthrough blob filtered
        against ``PLUGIN_ROW_FIELDS``; ignored/unknown keys are dropped so callers
        can hand the whole manifest+verdict dict in.
        """
        try:
            if not slug or not str(slug).strip():
                return EntityResult.failure("slug is required")
            if not name or not str(name).strip():
                return EntityResult.failure("name is required")

            # Multi-tenancy guard: tenant callers may only manage plugins in their
            # own ecosystem; ecosystem_id=None (platform-scoped) is refused.
            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            merged: Dict[str, Any] = {
                "slug": slug,
                "name": name,
                "runtime": runtime,
            }
            if description is not None:
                merged["description"] = description
            for key, value in (fields or {}).items():
                if key in PLUGIN_IGNORE_FIELDS:
                    continue
                if key in PLUGIN_ROW_FIELDS:
                    merged[key] = value

            existing = (
                self.db.query(TenantPlugin)
                .filter(
                    TenantPlugin.slug == slug,
                    (
                        TenantPlugin.ecosystem_id.is_(None)
                        if ecosystem_id is None
                        else TenantPlugin.ecosystem_id == ecosystem_id
                    ),
                )
                .first()
            )

            if existing:
                changed: List[str] = []
                for key, value in merged.items():
                    if getattr(existing, key, None) != value:
                        setattr(existing, key, value)
                        changed.append(key)
                if not changed:
                    return EntityResult.success_no_change(existing)
                self._flag_json(existing, changed)
                existing.updated_at = datetime.now(timezone.utc)
                self._commit_if_auto()
                self.db.refresh(existing)
                logger.info(
                    "Updated TenantPlugin '%s' (ecosystem=%s, fields=%s)",
                    existing.slug, existing.ecosystem_id, changed,
                )
                return EntityResult.success_updated(entity=existing, changed_fields=changed)

            row = TenantPlugin(
                ecosystem_id=ecosystem_id,
                created_by_user_id=self.user_id,
                **merged,
            )
            self.db.add(row)
            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created TenantPlugin '%s' (ecosystem=%s, state=%s, risk=%s)",
                row.slug, row.ecosystem_id, row.approval_state, row.risk_score,
            )
            return EntityResult.success_created(entity=row)
        except Exception as exc:
            logger.error("Failed to upsert TenantPlugin %s/%s: %s", ecosystem_id, slug, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # ingest_package -- Phase-1 convenience: reader + verdict -> row
    # ------------------------------------------------------------------

    def ingest_package(
        self,
        reader: Any,
        *,
        ecosystem_id: Optional[int],
        verdict: str,
        risk_score: int,
    ) -> EntityResult:
        """Persist a plugin package from its reader + the analyzer's verdict.

        Maps the ``PluginPackageManifest`` to row fields, records the SHA-256 of
        the source files (drift detection), and translates the analyzer verdict
        (``pass``/``escalate``/``reject``) into an ``approval_state``
        (``approved``/``pending``/``rejected``). This is the Phase-1 deliverable:
        seed/upload -> risk-scored -> approved-or-pending -> versioned.
        """
        try:
            m = reader.manifest
        except Exception as exc:
            return EntityResult.failure(f"unreadable plugin manifest: {exc}")

        checksum = self._checksum(reader.read_source())
        approval_state = _VERDICT_TO_STATE.get(str(verdict), "pending")
        fields: Dict[str, Any] = {
            "runtime": m.runtime,
            "target_ecosystem": m.target_ecosystem,
            "is_platform_agent": bool(m.is_platform_agent),
            "entry_points": [ep.model_dump() for ep in m.entry_points],
            "requested_capabilities": list(m.requested_capabilities),
            "egress_allowlist": list(m.egress_allowlist),
            "limits": m.limits.model_dump(),
            "source_files": list(m.source_files),
            "source_checksum": checksum,
            "risk_score": int(risk_score),
            "approval_state": approval_state,
            "version": m.version,
            "tags": list(m.tags),
            "canonical_id": f"plugin/{m.package_id}:{m.plugin_slug}",
        }
        return self.upsert_by_slug(
            ecosystem_id=ecosystem_id,
            slug=m.plugin_slug,
            name=m.display_name,
            description=m.description,
            runtime=m.runtime,
            fields=fields,
        )

    # ------------------------------------------------------------------
    # update / delete
    # ------------------------------------------------------------------

    def update(self, *, plugin_id: int, updates: Dict[str, Any]) -> EntityResult:
        """Apply field updates to a TenantPlugin by id (ROW_FIELDS only)."""
        try:
            row = self.db.query(TenantPlugin).filter(TenantPlugin.id == plugin_id).first()
            if not row:
                return EntityResult.failure(f"TenantPlugin {plugin_id} not found")

            scope_error = self._check_tenant_scope(row.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            changed: List[str] = []
            for key, value in updates.items():
                if key in PLUGIN_IGNORE_FIELDS:
                    continue
                if key not in PLUGIN_ROW_FIELDS:
                    continue
                if getattr(row, key, None) != value:
                    setattr(row, key, value)
                    changed.append(key)

            if not changed:
                return EntityResult.success_no_change(row)
            self._flag_json(row, changed)
            row.updated_at = datetime.now(timezone.utc)
            self._commit_if_auto()
            self.db.refresh(row)
            return EntityResult.success_updated(entity=row, changed_fields=changed)
        except Exception as exc:
            logger.error("Failed to update TenantPlugin %s: %s", plugin_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    def delete(self, *, plugin_id: int) -> EntityResult:
        """Delete a TenantPlugin row by id."""
        try:
            row = self.db.query(TenantPlugin).filter(TenantPlugin.id == plugin_id).first()
            if not row:
                return EntityResult.failure(f"TenantPlugin {plugin_id} not found")

            scope_error = self._check_tenant_scope(row.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            self.db.delete(row)
            self._commit_if_auto()
            return EntityResult.success_deleted(entity=row)
        except Exception as exc:
            logger.error("Failed to delete TenantPlugin %s: %s", plugin_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _flag_json(row: TenantPlugin, changed: List[str]) -> None:
        """Mark mutated JSONB columns dirty so SQLAlchemy persists them."""
        from sqlalchemy.orm.attributes import flag_modified

        for key in changed:
            if key in _PLUGIN_JSON_FIELDS:
                flag_modified(row, key)

    @staticmethod
    def _checksum(sources: Dict[str, str]) -> str:
        """Stable SHA-256 over all plugin source files (order-independent)."""
        h = hashlib.sha256()
        for rel in sorted(sources):
            h.update(rel.encode("utf-8"))
            h.update(b"\0")
            h.update(sources[rel].encode("utf-8"))
            h.update(b"\0")
        return h.hexdigest()


__all__ = [
    "PluginService",
    "PLUGIN_ROW_FIELDS",
    "PLUGIN_IGNORE_FIELDS",
]
