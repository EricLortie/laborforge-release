"""Workflow entity service -- coordinated writes for LangGraphWorkflow.

All four doors (Import, Seed, REST API, MCP) should route their
workflow writes here so a row created via one door is bit-identical to
a row created via another. See docs/architecture/WRITE_SPINE_CONVERGENCE.md.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from slugify import slugify
from sqlalchemy import and_
from sqlalchemy.orm import Session

from modules.models import LangGraphWorkflow
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


# Fields ignored when detecting "did anything actually change" so we
# don't bump version on metadata-only refreshes.
IGNORE_FIELDS = {
    "updated_at",
    "last_executed_at",
    "execution_count",
    "version",
    "circuit_breaker_last_failure",
    "circuit_breaker_failure_count",
    "circuit_breaker_state",
}

# Fields the seeder pushes into the row. Keeping the canonical list
# here lets create/update share validation and lets seed/import callers
# pass a single dict without specifying every kwarg by hand.
ROW_FIELDS = [
    "name",
    "slug",
    "description",
    "reactflow_definition",
    "langgraph_definition",
    "is_active",
    "is_public",
    "is_system",
    "is_template",
    "template_category",
    "template_description",
    "schedule_cron",
    "timeout_seconds",
    "max_retries",
    "workflow_category",
    "conversation_integration",
    "participant_config",
    "can_be_called_as_subworkflow",
    "input_schema",
    "output_schema",
    "cost_controls",
    "tags",
    "preview_image_url",
    "complexity_rating",
    "estimated_cost_per_run",
    "required_capabilities",
    "supported_providers",
    "auto_rollback_enabled",
    "auto_rollback_threshold",
    "auto_rollback_window_minutes",
    "circuit_breaker_enabled",
    "circuit_breaker_max_failures",
    "circuit_breaker_reset_seconds",
    "requires_approval",
    "approval_policy",
    "canonical_id",
]


class WorkflowService(BaseEntityService):
    """CRUD coordination for the LangGraphWorkflow entity.

    Scope today:

      - create               -- new workflow row + initial version
      - update               -- mutate row, bump version, snapshot
      - upsert_by_slug       -- seeder convenience (find-or-create)

    Not yet covered (followup): fork, publish-template, deletion. These
    are higher-level workflows on top of the basic CRUD spine and can
    move into the service in later PRs.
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
    # create
    # ------------------------------------------------------------------

    def create(
        self,
        *,
        ecosystem_id: int,
        name: str,
        slug: Optional[str] = None,
        reactflow_definition: Dict[str, Any],
        langgraph_definition: Dict[str, Any],
        description: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Create a workflow row.

        ``fields`` is an optional override blob for any of the columns
        listed in ROW_FIELDS. The seeder uses it to pass through the
        full YAML config without naming every column individually.
        """
        try:
            if not name or not name.strip():
                return EntityResult.failure("name is required")
            if reactflow_definition is None:
                return EntityResult.failure("reactflow_definition is required")
            if langgraph_definition is None:
                return EntityResult.failure("langgraph_definition is required")

            # Multi-tenancy guard: tenant callers may only create
            # workflows in their own ecosystem.
            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            # Normalize explicit slugs too (not just .strip()) so an API/MCP
            # caller can't persist a mixed-case/spaced slug that then breaks
            # slug-based lookup. Seed/package slugs are already clean, so this is
            # a no-op for them.
            effective_slug = slugify(slug) if (slug or "").strip() else slugify(name)
            if not effective_slug:
                return EntityResult.failure(
                    "Could not derive a slug from name; pass slug= explicitly"
                )

            existing = (
                self.db.query(LangGraphWorkflow)
                .filter(
                    and_(
                        LangGraphWorkflow.ecosystem_id == ecosystem_id,
                        LangGraphWorkflow.slug == effective_slug,
                    )
                )
                .first()
            )
            if existing:
                return EntityResult.failure(
                    f"Workflow slug {effective_slug!r} already exists "
                    f"in ecosystem {ecosystem_id}"
                )

            kwargs: Dict[str, Any] = {
                "ecosystem_id": ecosystem_id,
                "name": name,
                "slug": effective_slug,
                "description": description,
                "reactflow_definition": reactflow_definition,
                "langgraph_definition": langgraph_definition,
                "created_by_user_id": self.user_id,
            }
            for key, value in (fields or {}).items():
                if key in ROW_FIELDS and key not in kwargs:
                    kwargs[key] = value

            workflow = LangGraphWorkflow(**kwargs)
            self.db.add(workflow)
            self._commit_if_auto()
            self.db.refresh(workflow)

            self._snapshot_version(
                workflow,
                change_summary=f"Initial version of {workflow.name}",
            )
            self._run_post_create_hooks(workflow)
            return EntityResult.success_created(entity=workflow)
        except Exception as exc:
            logger.error("Failed to create workflow %s: %s", name, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # update
    # ------------------------------------------------------------------

    def update(
        self,
        *,
        workflow_id: int,
        updates: Dict[str, Any],
        bump_version: bool = True,
        allow_system: bool = False,
    ) -> EntityResult:
        """Apply field updates to a workflow.

        ``allow_system`` defaults False -- the REST API enforces a 403
        on is_system workflows, so the service mirrors that. Seeders
        pass True because they own the system flag.

        ``bump_version`` increments the integer ``version`` column;
        seeders pass the value through their own version field directly
        and don't want a +1.
        """
        try:
            workflow = (
                self.db.query(LangGraphWorkflow)
                .filter(LangGraphWorkflow.id == workflow_id)
                .first()
            )
            if not workflow:
                return EntityResult.failure(f"Workflow {workflow_id} not found")

            # Multi-tenancy guard: tenant callers may only update
            # workflows in their own ecosystem.
            scope_error = self._check_tenant_scope(workflow.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            if workflow.is_system and not allow_system:
                return EntityResult.failure(
                    "System workflows cannot be modified; fork to create an editable copy"
                )

            changed: List[str] = []
            for key, value in updates.items():
                if key not in ROW_FIELDS:
                    continue
                if key in IGNORE_FIELDS:
                    continue
                current = getattr(workflow, key, None)
                if current != value:
                    setattr(workflow, key, value)
                    changed.append(key)

            if not changed:
                return EntityResult.success_no_change(workflow)

            if bump_version:
                workflow.version = (workflow.version or 0) + 1
            workflow.updated_at = datetime.now(timezone.utc)

            self._commit_if_auto()
            self.db.refresh(workflow)

            self._snapshot_version(
                workflow,
                change_summary=f"Workflow updated to v{workflow.version}",
                fields_changed=changed,
            )
            self._run_post_update_hooks(workflow, changed)
            return EntityResult.success_updated(entity=workflow, changed_fields=changed)
        except Exception as exc:
            logger.error("Failed to update workflow %s: %s", workflow_id, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    # ------------------------------------------------------------------
    # upsert_by_slug -- seeder convenience
    # ------------------------------------------------------------------

    def upsert_by_slug(
        self,
        *,
        ecosystem_id: int,
        slug: str,
        name: str,
        reactflow_definition: Dict[str, Any],
        langgraph_definition: Dict[str, Any],
        description: Optional[str] = None,
        fields: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Find-or-create a workflow by (ecosystem_id, slug).

        Seeders are idempotent: re-running a seed should not multiply
        rows or thrash versions. If the row exists, fields are updated
        in place with ``bump_version=False`` because the YAML carries
        its own ``version`` field. If absent, the row is created.
        """
        # Multi-tenancy guard at the upsert entry point catches tenant
        # callers before they hit either the create or update branch.
        scope_error = self._check_tenant_scope(ecosystem_id)
        if scope_error:
            return EntityResult.failure(scope_error)

        existing = (
            self.db.query(LangGraphWorkflow)
            .filter(
                and_(
                    LangGraphWorkflow.ecosystem_id == ecosystem_id,
                    LangGraphWorkflow.slug == slug,
                )
            )
            .first()
        )
        merged_updates: Dict[str, Any] = {
            "name": name,
            "description": description,
            "reactflow_definition": reactflow_definition,
            "langgraph_definition": langgraph_definition,
        }
        for key, value in (fields or {}).items():
            if key in ROW_FIELDS:
                merged_updates[key] = value

        if existing:
            return self.update(
                workflow_id=existing.id,
                updates=merged_updates,
                bump_version=False,
                allow_system=True,
            )

        return self.create(
            ecosystem_id=ecosystem_id,
            name=name,
            slug=slug,
            reactflow_definition=reactflow_definition,
            langgraph_definition=langgraph_definition,
            description=description,
            fields=fields,
        )

    # ------------------------------------------------------------------
    # Hooks
    # ------------------------------------------------------------------

    def _snapshot_version(
        self,
        workflow: LangGraphWorkflow,
        *,
        change_summary: str,
        fields_changed: Optional[List[str]] = None,
    ) -> None:
        """Create a VersionService snapshot. Best-effort; warn on failure."""
        if self.skip_versioning:
            return
        try:
            from modules.services.version_service import VersionService
            from modules.services.entity_management.base import run_async_safe

            version_service = VersionService(db=self.db, user_id=self.user_id)
            run_async_safe(
                version_service.create_version(
                    entity_type="workflow",
                    entity_id=workflow.id,
                    change_summary=change_summary,
                    workspace="development",
                    auto_activate=True,
                )
            )
        except Exception as exc:
            logger.warning(
                "Failed to snapshot workflow %s version: %s", workflow.id, exc
            )

    def _run_post_create_hooks(self, workflow: LangGraphWorkflow) -> None:
        """Fire post-create side effects expected by REST + MCP callers.

        Gated by ``skip_lifecycle_hooks`` so seeders bypass them -- the
        seeder/package already brings its own summary + subscription
        semantics through its own flow.
        """
        if self.skip_lifecycle_hooks:
            return
        try:
            from modules.services.summary_trigger_service import (
                trigger_summary_if_needed,
            )

            trigger_summary_if_needed(
                db=self.db,
                subject_type="workflow",
                subject_id=workflow.id,
                ecosystem_id=workflow.ecosystem_id,
                user_id=self.user_id,
                event="create",
            )
        except Exception as exc:
            logger.warning(
                "trigger_summary_if_needed failed for workflow %s: %s",
                workflow.id, exc,
            )

    def _run_post_update_hooks(
        self, workflow: LangGraphWorkflow, changed: List[str]
    ) -> None:
        if self.skip_lifecycle_hooks:
            return
        try:
            from modules.services.summary_trigger_service import (
                trigger_summary_if_needed,
            )

            trigger_summary_if_needed(
                db=self.db,
                subject_type="workflow",
                subject_id=workflow.id,
                ecosystem_id=workflow.ecosystem_id,
                user_id=self.user_id,
                event="update",
            )
        except Exception as exc:
            logger.warning(
                "trigger_summary_if_needed failed for workflow %s: %s",
                workflow.id, exc,
            )


__all__ = ["WorkflowService", "ROW_FIELDS"]
