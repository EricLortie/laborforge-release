"""Entity-Job MCP write tools.

Exposes JobService through the MCP admin server so LLM agents can
create and install Job entity-graph rows (JobTemplate + JobRelease +
JobInstall + AgentJobAssignment) the same way the REST API and the
YAML seeder do. Closes the last MCP-side gap in the convergence work.

NOTE: This is distinct from ``job_tools.py`` -- that file handles the
scheduled-job runtime (``Task`` rows, Celery Beat triggers, failed-task
recovery). This file handles the *Job entity graph* (the JobTemplate
the user authors, the JobRelease pinned at publish time, the JobInstall
binding a release to an ecosystem, the AgentJobAssignment binding an
install to an agent or role).

All writes route through ``JobService`` so an MCP-created job is
bit-identical to one created via the REST API or YAML seed path.
See: ``docs/architecture/WRITE_SPINE_CONVERGENCE.md`` +
     ``docs/architecture/ENTITY_SERVICE_PATTERN.md``.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


def _build_caller_context(db, agent_id: Optional[int]):
    """Delegate to the canonical tenant-guard helper."""
    from modules.services.entity_management import build_caller_context
    return build_caller_context(db, agent_id)


class EntityJobsToolsMixin:
    """MCP admin write tools for the Job entity graph.

    Tools:
      * ``create_job_template``    -- template + initial release in one call
      * ``install_job_release``    -- bind a release to an ecosystem
      * ``assign_job_to_agent``    -- bind an install to a specific agent
      * ``assign_job_to_role``     -- bind an install to an OrgRole
                                       (inherited by all agents holding it)

    Multi-tenancy: every write builds a ``CallerContext`` from the
    injected ``agent_id`` so the service layer can refuse cross-tenant
    writes from non-system callers. Tenants omitting
    ``target_ecosystem_*`` get their own ecosystem as the target.
    """

    # ------------------------------------------------------------------
    # create_job_template -- net-new JobTemplate + initial JobRelease
    # ------------------------------------------------------------------

    @mcp_tool()
    async def create_job_template(
        self,
        slug: str,
        display_name: str,
        target_ecosystem_id: Optional[int] = None,
        target_ecosystem_slug: Optional[str] = None,
        description: Optional[str] = None,
        category: Optional[str] = None,
        visibility: Optional[str] = None,
        assignability: Optional[str] = None,
        mcp_requirements: Optional[Dict[str, Any]] = None,
        tool_policy: Optional[Dict[str, Any]] = None,
        workflow_policy: Optional[Dict[str, Any]] = None,
        scheduled_tasks: Optional[List[Dict[str, Any]]] = None,
        version: str = "1.0.0",
        is_published: bool = False,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a JobTemplate + its initial JobRelease atomically.

        Pass ``target_ecosystem_id`` or ``target_ecosystem_slug`` to scope
        the template to that tenant. Omit both to create a system-level
        (platform-wide) template -- those have ``owner_ecosystem_id=NULL``.

        Returns the template + release ids on success. Idempotent at the
        REST/MCP layer because slug uniqueness is enforced by the service.
        """
        try:
            if not slug or not slug.strip():
                return {"success": False, "error": "slug is required"}
            if not display_name or not display_name.strip():
                return {"success": False, "error": "display_name is required"}

            from modules.database import SessionLocal
            from modules.models import Ecosystem
            from modules.services.entity_management import JobService

            db = SessionLocal()
            try:
                caller = _build_caller_context(db, agent_id)
                owner_ecosystem_id: Optional[int] = None
                if target_ecosystem_id is not None:
                    ecosystem = (
                        db.query(Ecosystem)
                        .filter(Ecosystem.id == target_ecosystem_id)
                        .first()
                    )
                    if not ecosystem:
                        return {
                            "success": False,
                            "error": f"target_ecosystem_id {target_ecosystem_id} not found",
                        }
                    owner_ecosystem_id = ecosystem.id
                elif target_ecosystem_slug:
                    ecosystem = (
                        db.query(Ecosystem)
                        .filter(Ecosystem.slug == target_ecosystem_slug)
                        .first()
                    )
                    if not ecosystem:
                        return {
                            "success": False,
                            "error": f"target_ecosystem_slug {target_ecosystem_slug!r} not found",
                        }
                    owner_ecosystem_id = ecosystem.id
                elif caller and not caller.can_cross_tenants and caller.ecosystem_id:
                    # Default to caller's home ecosystem for tenant
                    # callers; system callers must pass explicit target.
                    owner_ecosystem_id = caller.ecosystem_id

                service = JobService(db, caller=caller)
                result = service.create_template_with_initial_release(
                    owner_ecosystem_id=owner_ecosystem_id,
                    slug=slug.strip(),
                    display_name=display_name.strip(),
                    description=description,
                    category=category,
                    visibility=visibility,
                    assignability=assignability,
                    mcp_requirements=mcp_requirements or {},
                    tool_policy=tool_policy or {},
                    workflow_policy=workflow_policy or {},
                    scheduled_tasks=scheduled_tasks or [],
                    version=version,
                    is_published=is_published,
                )
                if not result.success or result.entity is None:
                    return {
                        "success": False,
                        "error": result.error or "JobService.create_template_with_initial_release failed",
                    }

                template = result.entity
                release = (result.raw or {}).get("release")
                return {
                    "success": True,
                    "template_id": int(template.id),
                    "template_slug": template.slug,
                    "release_id": int(release.id) if release is not None else None,
                    "release_version": release.version if release is not None else None,
                    "owner_ecosystem_id": template.owner_ecosystem_id,
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("create_job_template failed: %s", exc)
            return {"success": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # install_job_release -- bind a release to an ecosystem
    # ------------------------------------------------------------------

    @mcp_tool()
    async def install_job_release(
        self,
        release_id: int,
        ecosystem_id: Optional[int] = None,
        ecosystem_slug: Optional[str] = None,
        install_config_overrides: Optional[Dict[str, Any]] = None,
        status: str = "installed",
        # Injected by the MCP framework -- the calling agent's identity.
        # ``ecosystem_id`` above is the install TARGET, not the caller's
        # home -- the caller's home comes from agent_id lookup.
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Install a JobRelease into an ecosystem.

        Idempotent: if the (ecosystem, release) pair already has an install
        row, the existing row is returned (with overrides patched if
        supplied). Default ``status="installed"`` matches the canonical
        value used by 30+ platform queries.
        """
        try:
            if not release_id:
                return {"success": False, "error": "release_id is required"}

            from modules.database import SessionLocal
            from modules.models import Ecosystem
            from modules.services.entity_management import JobService

            db = SessionLocal()
            try:
                caller = _build_caller_context(db, agent_id)
                resolved_eco_id: Optional[int] = ecosystem_id
                if resolved_eco_id is None and ecosystem_slug:
                    eco = (
                        db.query(Ecosystem)
                        .filter(Ecosystem.slug == ecosystem_slug)
                        .first()
                    )
                    if not eco:
                        return {
                            "success": False,
                            "error": f"ecosystem_slug {ecosystem_slug!r} not found",
                        }
                    resolved_eco_id = eco.id
                if resolved_eco_id is None and caller and not caller.can_cross_tenants:
                    # Default to caller's home ecosystem for tenants.
                    resolved_eco_id = caller.ecosystem_id
                if resolved_eco_id is None:
                    return {
                        "success": False,
                        "error": "ecosystem_id or ecosystem_slug required",
                    }

                result = JobService(db, caller=caller).install_release_to_ecosystem(
                    ecosystem_id=int(resolved_eco_id),
                    release_id=int(release_id),
                    install_config_overrides=install_config_overrides or {},
                    status=status,
                )
                if not result.success or result.entity is None:
                    return {
                        "success": False,
                        "error": result.error or "JobService.install_release_to_ecosystem failed",
                    }
                install = result.entity
                return {
                    "success": True,
                    "install_id": int(install.id),
                    "ecosystem_id": int(install.ecosystem_id),
                    "release_id": int(install.release_id),
                    "status": install.status,
                    "created": bool(result.created),
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("install_job_release failed: %s", exc)
            return {"success": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # assign_job_to_agent -- per-agent assignment
    # ------------------------------------------------------------------

    @mcp_tool()
    async def assign_job_to_agent(
        self,
        job_install_id: int,
        agent_id: int,
        stack_order: int = 0,
        assignment_overrides: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        # The ``agent_id`` above is the *target* agent being assigned;
        # the caller's identity comes from this second parameter.
        caller_agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Bind a JobInstall to a specific agent.

        Service-enforced: the agent must be in the same ecosystem as the
        install. Idempotent on ``(job_install_id, agent_id)``.
        """
        try:
            if not job_install_id or not agent_id:
                return {
                    "success": False,
                    "error": "job_install_id and agent_id are required",
                }

            from modules.database import SessionLocal
            from modules.services.entity_management import JobService

            db = SessionLocal()
            try:
                caller = _build_caller_context(db, caller_agent_id)
                result = JobService(db, caller=caller).assign_install_to_agent(
                    job_install_id=int(job_install_id),
                    agent_id=int(agent_id),
                    stack_order=int(stack_order),
                    assignment_overrides=assignment_overrides or {},
                )
                if not result.success or result.entity is None:
                    return {"success": False, "error": result.error}
                assignment = result.entity
                return {
                    "success": True,
                    "assignment_id": int(assignment.id),
                    "job_install_id": int(assignment.job_install_id),
                    "agent_id": int(assignment.agent_id),
                    "stack_order": assignment.stack_order,
                    "created": bool(result.created),
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("assign_job_to_agent failed: %s", exc)
            return {"success": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # assign_job_to_role -- role-based assignment
    # ------------------------------------------------------------------

    @mcp_tool()
    async def assign_job_to_role(
        self,
        job_install_id: int,
        org_role_id: int,
        stack_order: int = 0,
        is_active: bool = True,
        assignment_overrides: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Bind a JobInstall to an OrgRole.

        Inherited by every agent holding that role at resolution time
        -- the platform's stack-resolution unions per-agent + per-role
        rows in one query. Idempotent on ``(job_install_id, org_role_id)``.
        """
        try:
            if not job_install_id or not org_role_id:
                return {
                    "success": False,
                    "error": "job_install_id and org_role_id are required",
                }

            from modules.database import SessionLocal
            from modules.services.entity_management import JobService

            db = SessionLocal()
            try:
                caller = _build_caller_context(db, agent_id)
                result = JobService(db, caller=caller).assign_install_to_role(
                    job_install_id=int(job_install_id),
                    org_role_id=int(org_role_id),
                    stack_order=int(stack_order),
                    is_active=bool(is_active),
                    assignment_overrides=assignment_overrides or {},
                )
                if not result.success or result.entity is None:
                    return {"success": False, "error": result.error}
                assignment = result.entity
                return {
                    "success": True,
                    "assignment_id": int(assignment.id),
                    "job_install_id": int(assignment.job_install_id),
                    "org_role_id": int(assignment.org_role_id),
                    "stack_order": assignment.stack_order,
                    "is_active": bool(assignment.is_active),
                    "created": bool(result.created),
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("assign_job_to_role failed: %s", exc)
            return {"success": False, "error": str(exc)}
