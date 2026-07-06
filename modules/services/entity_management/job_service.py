"""Job entity service -- coordinated writes across JobTemplate + JobRelease +
JobInstall + AgentJobAssignment.

See docs/architecture/WRITE_SPINE_CONVERGENCE.md for context.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    AgentJobAssignment,
    Ecosystem,
    JobInstall,
    JobRelease,
    JobTemplate,
    OrgRole,
)
from modules.services.entity_management.base import BaseEntityService
from modules.services.entity_management.types import CallerContext, EntityResult

logger = logging.getLogger(__name__)


class JobService(BaseEntityService):
    """CRUD coordination for the Job entity graph.

    All four doors (Import, Seed, REST API, MCP) should route their job
    writes here. Scope today:

      - create_template_with_initial_release
      - create_release_for_template     (additional versions)
      - install_release_to_ecosystem    (status parameter for blocked)
      - assign_install_to_agent          (per-agent stack)
      - assign_install_to_role           (role-based; inherited by all
                                          agents holding that role)

    Not yet covered (followup): MCP write tools (none exist today),
    release publishing/rollback.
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

    def create_template_with_initial_release(
        self,
        *,
        owner_ecosystem_id: Optional[int],
        slug: str,
        display_name: str,
        description: Optional[str] = None,
        category: Optional[str] = None,
        visibility: Optional[str] = None,
        assignability: Optional[str] = None,
        mcp_requirements: Optional[Dict[str, Any]] = None,
        tool_policy: Optional[Dict[str, Any]] = None,
        workflow_policy: Optional[Dict[str, Any]] = None,
        job_contract: Optional[Dict[str, Any]] = None,
        scheduled_tasks: Optional[List[Dict[str, Any]]] = None,
        version: str = "1.0.0",
        is_published: bool = False,
    ) -> EntityResult:
        """Create JobTemplate + initial JobRelease atomically.

        Returns EntityResult whose entity is the template; the release
        is at result.raw["release"] so callers needing both rows don't
        re-query.
        """
        try:
            # Multi-tenancy guard: tenant callers may only create job
            # templates in their own ecosystem. ``owner_ecosystem_id=None``
            # is a system-template create -- refused for tenants.
            scope_error = self._check_tenant_scope(owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            existing = (
                self.db.query(JobTemplate)
                .filter(
                    JobTemplate.owner_ecosystem_id == owner_ecosystem_id,
                    JobTemplate.slug == slug,
                )
                .first()
            )
            if existing:
                return EntityResult.failure(
                    f"Job slug {slug!r} already exists in ecosystem {owner_ecosystem_id}"
                )

            template = JobTemplate(
                owner_ecosystem_id=owner_ecosystem_id,
                slug=slug,
                display_name=display_name,
                description=description,
                category=category,
                visibility=visibility,
                assignability=assignability,
                mcp_requirements=mcp_requirements or {},
                tool_policy=tool_policy or {},
                workflow_policy=workflow_policy or {},
                is_published=is_published,
            )
            self.db.add(template)
            self.db.flush()

            manifest_json = {
                "template": {
                    "owner_scope": "ecosystem",
                    "slug": template.slug,
                    "display_name": template.display_name,
                    "description": template.description,
                    "category": template.category,
                    "visibility": template.visibility,
                    "assignability": template.assignability,
                },
                "mcp_requirements": template.mcp_requirements or {},
                "tool_policy": template.tool_policy or {},
                "workflow_policy": workflow_policy or {},
                # job_contract has no JobTemplate column -- the release
                # manifest is its only persisted home.
                "job_contract": job_contract or {},
                "scheduled_tasks": scheduled_tasks or [],
                "version": version,
            }
            release = JobRelease(
                template_id=template.id,
                version=version,
                manifest_json=manifest_json,
            )
            self.db.add(release)
            self._commit_if_auto()
            self.db.refresh(template)
            self.db.refresh(release)

            logger.info(
                "Created job template %s (id=%s) + release %s",
                template.slug, template.id, release.version,
            )
            result = EntityResult.success_created(entity=template)
            result.raw = {"release": release, "template": template}
            return result
        except Exception as exc:
            logger.error("Failed to create job template %s: %s", slug, exc)
            self.db.rollback()
            return EntityResult.failure(str(exc))

    def create_release_for_template(
        self,
        *,
        template_id: int,
        version: str,
        manifest_json: Optional[Dict[str, Any]] = None,
        scheduled_tasks: Optional[List[Dict[str, Any]]] = None,
        workflow_policy: Optional[Dict[str, Any]] = None,
        job_contract: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Create an additional JobRelease for an existing template.

        Used by the seed/import path when a new version of a job is being
        pushed against a template that already exists. If a release with
        the same template_id + version already exists, returns
        success_no_change rather than failing -- seed runs are idempotent.

        If ``manifest_json`` is omitted, the service builds one in the
        canonical shape ``yaml_seeder`` uses, sourcing the template's
        current policy fields. This keeps seeded and imported releases
        bit-identical regardless of which door created them.
        """
        try:
            template = (
                self.db.query(JobTemplate).filter(JobTemplate.id == template_id).first()
            )
            if not template:
                return EntityResult.failure(f"JobTemplate {template_id} not found")

            # Multi-tenancy guard: tenant callers may only release new
            # versions of templates they own.
            scope_error = self._check_tenant_scope(template.owner_ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            existing = (
                self.db.query(JobRelease)
                .filter(
                    JobRelease.template_id == template_id,
                    JobRelease.version == version,
                )
                .first()
            )
            if existing:
                return EntityResult.success_no_change(existing)

            if manifest_json is None:
                manifest_json = {
                    "template": {
                        "owner_scope": (
                            "system" if template.owner_ecosystem_id is None else "ecosystem"
                        ),
                        "slug": template.slug,
                        "display_name": template.display_name,
                        "description": template.description,
                        "category": template.category,
                        "visibility": template.visibility,
                        "assignability": template.assignability,
                    },
                    "mcp_requirements": template.mcp_requirements or {},
                    "tool_policy": template.tool_policy or {},
                    "workflow_policy": workflow_policy
                    if workflow_policy is not None
                    else (template.workflow_policy or {}),
                    # No template fallback: job_contract has no JobTemplate
                    # column, so the caller's value is the only source.
                    "job_contract": job_contract or {},
                    "scheduled_tasks": scheduled_tasks or [],
                    "version": version,
                }

            release = JobRelease(
                template_id=template_id,
                version=version,
                manifest_json=manifest_json,
            )
            self.db.add(release)
            self._commit_if_auto()
            self.db.refresh(release)
            return EntityResult.success_created(entity=release)
        except Exception as exc:
            logger.error(
                "Failed to create release %s for template %s: %s",
                version, template_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    def install_release_to_ecosystem(
        self,
        *,
        ecosystem_id: int,
        release_id: int,
        install_config_overrides: Optional[Dict[str, Any]] = None,
        status: str = "installed",
    ) -> EntityResult:
        """Bind a release to an ecosystem via JobInstall. Idempotent.

        ``status`` defaults to the canonical ``"installed"``. The seeder
        passes ``"blocked"`` when an install lands without its required
        MCP surfaces -- the install row is still created so platform
        integrity can see and surface the gap, but it stays out of the
        normal scheduling/effective-policy queries that filter on
        ``status == "installed"``.
        """
        try:
            # Multi-tenancy guard: tenant callers may only install
            # releases into their own ecosystem.
            scope_error = self._check_tenant_scope(ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            release = self.db.query(JobRelease).filter(JobRelease.id == release_id).first()
            if not release:
                return EntityResult.failure(f"JobRelease {release_id} not found")
            ecosystem = (
                self.db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            )
            if not ecosystem:
                return EntityResult.failure(f"Ecosystem {ecosystem_id} not found")

            existing = (
                self.db.query(JobInstall)
                .filter(
                    JobInstall.ecosystem_id == ecosystem_id,
                    JobInstall.release_id == release_id,
                )
                .first()
            )
            if existing:
                if install_config_overrides is not None:
                    existing.install_config_overrides = install_config_overrides
                    self._commit_if_auto()
                    self.db.refresh(existing)
                return EntityResult.success_no_change(existing)

            install = JobInstall(
                ecosystem_id=ecosystem_id,
                release_id=release_id,
                status=status,
                install_config_overrides=install_config_overrides or {},
            )
            self.db.add(install)
            self._commit_if_auto()
            self.db.refresh(install)
            return EntityResult.success_created(entity=install)
        except Exception as exc:
            logger.error(
                "Failed to install release %s to ecosystem %s: %s",
                release_id, ecosystem_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    def assign_install_to_role(
        self,
        *,
        job_install_id: int,
        org_role_id: int,
        stack_order: int = 0,
        is_active: bool = True,
        assignment_overrides: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Bind an OrgRole to a JobInstall via AgentJobAssignment.

        Role-based assignments are inherited by every agent holding
        that role at resolution time. The AgentJobAssignment row uses
        ``org_role_id`` instead of ``agent_id``; both columns coexist
        on the same table so the platform's stack-resolution logic can
        union per-agent + per-role rows in one query.

        Idempotent: re-running with the same (job_install_id,
        org_role_id) returns ``success_no_change``. ``stack_order=0``
        because role assignments are the base layer that per-agent
        assignments override; callers can pass a different value when
        layering multiple role inheritances.
        """
        try:
            install = (
                self.db.query(JobInstall)
                .filter(JobInstall.id == job_install_id)
                .first()
            )
            if not install:
                return EntityResult.failure(
                    f"JobInstall {job_install_id} not found"
                )

            # Multi-tenancy guard: tenant callers may only assign roles
            # within JobInstalls scoped to their own ecosystem.
            scope_error = self._check_tenant_scope(install.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            role = (
                self.db.query(OrgRole)
                .filter(OrgRole.id == org_role_id)
                .first()
            )
            if not role:
                return EntityResult.failure(
                    f"OrgRole {org_role_id} not found"
                )

            existing = (
                self.db.query(AgentJobAssignment)
                .filter(
                    AgentJobAssignment.job_install_id == job_install_id,
                    AgentJobAssignment.org_role_id == org_role_id,
                )
                .first()
            )
            if existing:
                return EntityResult.success_no_change(existing)

            assignment = AgentJobAssignment(
                job_install_id=job_install_id,
                org_role_id=org_role_id,
                stack_order=stack_order,
                is_active=is_active,
                assignment_overrides=assignment_overrides or {},
            )
            self.db.add(assignment)
            self._commit_if_auto()
            self.db.refresh(assignment)
            return EntityResult.success_created(entity=assignment)
        except Exception as exc:
            logger.error(
                "Failed to assign role %s to install %s: %s",
                org_role_id, job_install_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))

    def assign_install_to_agent(
        self,
        *,
        job_install_id: int,
        agent_id: int,
        stack_order: int = 0,
        assignment_overrides: Optional[Dict[str, Any]] = None,
    ) -> EntityResult:
        """Bind an agent to a JobInstall. Idempotent."""
        try:
            install = (
                self.db.query(JobInstall).filter(JobInstall.id == job_install_id).first()
            )
            if not install:
                return EntityResult.failure(f"JobInstall {job_install_id} not found")

            # Multi-tenancy guard: tenant callers may only assign agents
            # within JobInstalls scoped to their own ecosystem.
            scope_error = self._check_tenant_scope(install.ecosystem_id)
            if scope_error:
                return EntityResult.failure(scope_error)

            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return EntityResult.failure(f"Agent {agent_id} not found")
            if agent.ecosystem_id != install.ecosystem_id:
                return EntityResult.failure(
                    f"Agent {agent_id} (ecosystem {agent.ecosystem_id}) cannot be "
                    f"assigned a JobInstall in ecosystem {install.ecosystem_id}"
                )

            existing = (
                self.db.query(AgentJobAssignment)
                .filter(
                    AgentJobAssignment.job_install_id == job_install_id,
                    AgentJobAssignment.agent_id == agent_id,
                )
                .first()
            )
            if existing:
                return EntityResult.success_no_change(existing)

            assignment = AgentJobAssignment(
                job_install_id=job_install_id,
                agent_id=agent_id,
                stack_order=stack_order,
                assignment_overrides=assignment_overrides or {},
            )
            self.db.add(assignment)
            self._commit_if_auto()
            self.db.refresh(assignment)
            return EntityResult.success_created(entity=assignment)
        except Exception as exc:
            logger.error(
                "Failed to assign agent %s to install %s: %s",
                agent_id, job_install_id, exc,
            )
            self.db.rollback()
            return EntityResult.failure(str(exc))


__all__ = ["JobService"]
