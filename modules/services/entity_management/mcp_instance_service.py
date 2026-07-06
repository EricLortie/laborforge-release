"""MCPServerInstance entity service.

Canonical write spine for the ``mcp_server_instances`` table. Covers the
many doors that create MCP server instances today:

  * REST API   -- ``api/mcp_servers.py``, ``api/mcp_registry.py``
  * MCP tools  -- ``mcp_servers/mcp_management/server.py``
  * Seeders    -- ``seed_mcp_instances.py``, ``seed_complete_database.py``
  * Subsystems -- federation, instance_manager, game_deployment

The model has two valid uniqueness shapes:

  * ``instance_name`` -- globally unique (DB-enforced)
  * ``(definition_id, ecosystem_id, region)`` -- composite unique
    (DB-enforced; ``ecosystem_id`` may be NULL for platform-wide rows)

This service exposes ``upsert_by_instance_name`` as the canonical
single-row write method. Callers that only know the composite key (the
seeders) can use ``find_or_create_for_definition`` which derives an
instance_name if one isn't supplied.

Follows ``docs/architecture/ENTITY_SERVICE_PATTERN.md``: ROW_FIELDS,
IGNORE_FIELDS, EntityResult returns, skip_versioning + skip_lifecycle_hooks.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import MCPServerDefinition, MCPServerInstance
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Caller-supplied / declarative columns. Either a config blob, a REST
# request body, or a seeder's YAML stanza can push values for any of
# these. See ENTITY_SERVICE_PATTERN.md.
MCP_ROW_FIELDS: tuple = (
    # Identity + topology
    "definition_id",
    "instance_name",
    "container_name",
    "region",
    # Connection
    "connection_config",
    "secrets",
    # Resource shape (set at config time)
    "cpu_limit",
    "memory_limit_mb",
    "base_action_point_cost",
    "daily_call_quota",
    # Lifecycle
    "status",
    "is_active",
)

# Service-managed columns. These are runtime/observability fields the
# health-check + OAuth + telemetry loops own. Caller blobs can include
# them; the service silently drops them so a config refresh can't
# clobber the runtime state.
MCP_IGNORE_FIELDS: tuple = (
    "id",
    "ecosystem_id",
    "created_at",
    "updated_at",
    # Health + tool discovery state
    "last_health_check",
    "last_error",
    "last_tool_sync",
    # OAuth runtime state
    "oauth_status",
    "oauth_user_id",
    "oauth_connected_at",
    "oauth_error",
    "last_token_refresh",
    # Telemetry / quota counters
    "avg_execution_time_ms",
    "avg_cost_per_call",
    "total_calls_today",
    "last_quota_reset",
)


class MCPInstanceService(BaseEntityService):
    """CRUD coordination for MCPServerInstance.

    Public surface:
      * ``upsert_by_instance_name``  -- the canonical entry point. Used by
                                        REST + MCP doors; instance_name is
                                        the most ergonomic global identifier.
      * ``find_or_create_for_definition`` -- the seeder shape. Looks up
                                             by (definition_id, ecosystem_id, region);
                                             auto-generates instance_name if needed.
      * ``update``                   -- mutate by id.
      * ``set_status``               -- focused helper for the
                                        very-common "flip status" pattern
                                        (health-check resolvers, seed-time
                                        pending->healthy transitions).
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
    # upsert_by_instance_name -- the canonical write method
    # ------------------------------------------------------------------

    def upsert_by_instance_name(
        self,
        *,
        instance_name: str,
        definition_id: int,
        ecosystem_id: Optional[int] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create an MCPServerInstance by ``instance_name``.

        The canonical entry point for declarative writes. Callers
        supply the human-readable instance_name (REST + MCP usually
        have it; the seeder generates it from a pattern).

        ``ecosystem_id=None`` is allowed -- the model permits NULL for
        platform-wide rows. The composite unique constraint
        ``(definition_id, ecosystem_id, region)`` is also enforced at
        the DB layer.

        The ``fields`` blob is a passthrough filtered against
        ``MCP_ROW_FIELDS`` and ``MCP_IGNORE_FIELDS``. Unknown keys are
        silently dropped.
        """
        try:
            if not instance_name:
                return EntityResult.failure("instance_name is required")
            if not definition_id:
                return EntityResult.failure("definition_id is required")

            # Multi-tenancy guard: tenant callers may only upsert
            # instances in their own ecosystem. ``ecosystem_id=None``
            # (platform-wide instance) is refused for tenants.
            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            definition = (
                self.db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == definition_id)
                .first()
            )
            if not definition:
                return EntityResult.failure(
                    f"MCPServerDefinition {definition_id} not found"
                )

            merged: Dict[str, Any] = {
                "definition_id": definition_id,
                "instance_name": instance_name,
            }
            for key, value in (fields or {}).items():
                if key in MCP_IGNORE_FIELDS:
                    continue
                if key in MCP_ROW_FIELDS:
                    merged[key] = value

            existing = (
                self.db.query(MCPServerInstance)
                .filter(MCPServerInstance.instance_name == instance_name)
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
                existing.updated_at = datetime.now(timezone.utc)
                self._commit_if_auto()
                self.db.refresh(existing)
                logger.info(
                    "Updated MCPServerInstance '%s' (id=%s, fields=%s)",
                    existing.instance_name, existing.id, changed,
                )
                return EntityResult.success_updated(
                    entity=existing, changed_fields=changed,
                )

            kwargs: Dict[str, Any] = {
                "ecosystem_id": ecosystem_id,
                **merged,
            }
            kwargs.setdefault("status", "pending")
            kwargs.setdefault("is_active", True)
            kwargs.setdefault("connection_config", {})
            kwargs.setdefault("secrets", {})
            row = MCPServerInstance(**kwargs)
            self.db.add(row)
            self._commit_if_auto()
            self.db.refresh(row)
            logger.info(
                "Created MCPServerInstance '%s' (definition=%s, ecosystem=%s)",
                row.instance_name, definition_id, ecosystem_id,
            )
            return EntityResult.success_created(entity=row)
        except Exception as exc:
            logger.error(
                "Failed to upsert MCPServerInstance %s: %s", instance_name, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # find_or_create_for_definition -- the seeder shape
    # ------------------------------------------------------------------

    def find_or_create_for_definition(
        self,
        *,
        definition_id: int,
        ecosystem_id: Optional[int] = None,
        region: Optional[str] = None,
        instance_name: Optional[str] = None,
        instance_name_pattern: str = "mcp-{definition_name}-eco-{ecosystem_id}",
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create by ``(definition_id, ecosystem_id, region)``.

        Used by the seeder which thinks in terms of definitions, not
        instance names. ``instance_name`` is auto-generated from
        ``instance_name_pattern`` when not supplied; the pattern can
        reference ``{definition_name}``, ``{ecosystem_id}``, and
        ``{region}``.

        ``ecosystem_id=None`` lands as a platform-wide row; the
        underlying DB constraint accepts it because the unique
        index has IS NOT DISTINCT FROM semantics on NULLs.
        """
        try:
            # Multi-tenancy guard: tenant callers may only
            # find-or-create instances in their own ecosystem.
            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            definition = (
                self.db.query(MCPServerDefinition)
                .filter(MCPServerDefinition.id == definition_id)
                .first()
            )
            if not definition:
                return EntityResult.failure(
                    f"MCPServerDefinition {definition_id} not found"
                )

            query = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.definition_id == definition_id,
            )
            if ecosystem_id is None:
                query = query.filter(MCPServerInstance.ecosystem_id.is_(None))
            else:
                query = query.filter(
                    MCPServerInstance.ecosystem_id == ecosystem_id,
                )
            if region is None:
                query = query.filter(MCPServerInstance.region.is_(None))
            else:
                query = query.filter(MCPServerInstance.region == region)
            existing = query.first()

            if existing:
                # Re-run sets these declarative fields if the caller
                # supplied them; runtime state stays untouched.
                changed: List[str] = []
                for key, value in (fields or {}).items():
                    if key in MCP_IGNORE_FIELDS:
                        continue
                    if key in MCP_ROW_FIELDS and getattr(existing, key, None) != value:
                        setattr(existing, key, value)
                        changed.append(key)
                if not changed:
                    return EntityResult.success_no_change(existing)
                existing.updated_at = datetime.now(timezone.utc)
                self._commit_if_auto()
                self.db.refresh(existing)
                return EntityResult.success_updated(
                    entity=existing, changed_fields=changed,
                )

            resolved_name = instance_name or instance_name_pattern.format(
                definition_name=getattr(definition, "name", "")
                or getattr(definition, "slug", "")
                or f"def{definition_id}",
                ecosystem_id="platform" if ecosystem_id is None else ecosystem_id,
                region=region or "default",
            )
            return self.upsert_by_instance_name(
                instance_name=resolved_name,
                definition_id=definition_id,
                ecosystem_id=ecosystem_id,
                fields={"region": region, **(fields or {})},
            )
        except Exception as exc:
            logger.error(
                "Failed find_or_create_for_definition(def=%s, eco=%s): %s",
                definition_id, ecosystem_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # update -- by-id mutator
    # ------------------------------------------------------------------

    def update(
        self,
        *,
        instance_id: int,
        updates: Dict[str, Any],
    ) -> EntityResult:
        """Apply field updates to an MCPServerInstance by id.

        IGNORE_FIELDS suppress runtime-state writes from caller blobs;
        callers that need to set runtime state (health-check loop,
        OAuth callback, telemetry) should use the focused helpers
        (``set_status``, ``record_health_check``) instead of update().
        """
        try:
            row = (
                self.db.query(MCPServerInstance)
                .filter(MCPServerInstance.id == instance_id)
                .first()
            )
            if not row:
                return EntityResult.failure(
                    f"MCPServerInstance {instance_id} not found"
                )

            # Multi-tenancy guard: tenant callers may only update
            # instances in their own ecosystem.
            scope_error = self._check_tenant_scope(row.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            changed: List[str] = []
            for key, value in updates.items():
                if key in MCP_IGNORE_FIELDS:
                    continue
                if key not in MCP_ROW_FIELDS:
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
            logger.error("Failed to update MCPServerInstance %s: %s", instance_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # set_status -- focused helper for the very common "flip status"
    # ------------------------------------------------------------------

    def set_status(
        self,
        *,
        instance_id: int,
        status: str,
        last_error: Optional[str] = None,
    ) -> EntityResult:
        """Update only the status column (and optionally ``last_error``).

        ``status`` is in ROW_FIELDS so update() can also set it; this
        helper exists because the health-check loop + seed-time tool-
        discovery transitions are the dominant write pattern, and
        wrapping them in a focused name makes the intent obvious at
        the call site.
        """
        try:
            row = (
                self.db.query(MCPServerInstance)
                .filter(MCPServerInstance.id == instance_id)
                .first()
            )
            if not row:
                return EntityResult.failure(
                    f"MCPServerInstance {instance_id} not found"
                )

            # Multi-tenancy guard: tenant callers may only flip status
            # on instances in their own ecosystem. The health-check
            # loop runs internally with ``caller=None`` and stays
            # unguarded as a trusted internal path.
            scope_error = self._check_tenant_scope(row.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            changed: List[str] = []
            if row.status != status:
                row.status = status
                changed.append("status")
            if last_error is not None and row.last_error != last_error:
                row.last_error = last_error
                changed.append("last_error")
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
                "Failed to set_status on MCPServerInstance %s: %s",
                instance_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))


__all__ = [
    "MCPInstanceService",
    "MCP_ROW_FIELDS",
    "MCP_IGNORE_FIELDS",
]
