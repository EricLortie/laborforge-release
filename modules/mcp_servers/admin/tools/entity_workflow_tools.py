"""Entity-Workflow MCP write tools.

Exposes WorkflowService through the MCP admin server so LLM agents can
create and update LangGraphWorkflow rows the same way the REST API and
the YAML seeder do.

All writes route through ``WorkflowService`` so an MCP-created workflow
is bit-identical to one created via the REST API or YAML seed path.
See: ``docs/architecture/WRITE_SPINE_CONVERGENCE.md`` +
     ``docs/architecture/ENTITY_SERVICE_PATTERN.md``.

Note on reactflow_definition + langgraph_definition: the agent supplies
both shapes; the visual ReactFlow JSON is the source of truth for
the UI, the LangGraph JSON is the compiled execution plan.
Sophisticated agents should compile reactflow -> langgraph themselves;
simpler use cases can pass identical structures and let the runtime
fill in the gaps.
"""

import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers.admin.tools.entity_jobs_tools import _build_caller_context

logger = logging.getLogger(__name__)


class EntityWorkflowToolsMixin:
    """MCP admin write tools for LangGraphWorkflow.

    Tools:
      * ``create_workflow``   -- net-new row + initial version snapshot
      * ``update_workflow``   -- mutate existing row, bump version

    Multi-tenancy: every write builds a ``CallerContext`` from the
    injected ``agent_id`` so the service layer can refuse cross-tenant
    writes from non-system callers.
    """

    # ------------------------------------------------------------------
    # create_workflow
    # ------------------------------------------------------------------

    @mcp_tool()
    async def create_workflow(
        self,
        name: str,
        slug: str,
        reactflow_definition: Dict[str, Any],
        langgraph_definition: Dict[str, Any],
        target_ecosystem_id: Optional[int] = None,
        target_ecosystem_slug: Optional[str] = None,
        description: Optional[str] = None,
        is_active: bool = True,
        is_public: bool = False,
        is_system: bool = False,
        schedule_cron: Optional[str] = None,
        timeout_seconds: int = 3600,
        max_retries: int = 3,
        workflow_category: str = "standard",
        conversation_integration: bool = False,
        participant_config: Optional[Dict[str, Any]] = None,
        can_be_called_as_subworkflow: bool = False,
        input_schema: Optional[Dict[str, Any]] = None,
        output_schema: Optional[Dict[str, Any]] = None,
        tags: Optional[list] = None,
        required_capabilities: Optional[list] = None,
        supported_providers: Optional[list] = None,
        cost_controls: Optional[Dict[str, Any]] = None,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Create a LangGraphWorkflow row + initial version snapshot.

        Pass ``target_ecosystem_id`` or ``target_ecosystem_slug`` to scope
        the workflow to that tenant. Slug must be unique within the
        ecosystem.

        ``reactflow_definition`` is the visual node-graph JSON; ``langgraph
        _definition`` is the compiled execution plan. Both required.
        """
        try:
            if not name or not str(name).strip():
                return {"success": False, "error": "name is required"}
            if not slug or not str(slug).strip():
                return {"success": False, "error": "slug is required"}
            if reactflow_definition is None:
                return {"success": False, "error": "reactflow_definition is required"}
            if langgraph_definition is None:
                return {"success": False, "error": "langgraph_definition is required"}

            from modules.database import SessionLocal
            from modules.models import Ecosystem
            from modules.services.entity_management import WorkflowService

            db = SessionLocal()
            try:
                caller = _build_caller_context(db, agent_id)
                # Resolve ecosystem.
                ecosystem_id_value: Optional[int] = target_ecosystem_id
                if ecosystem_id_value is None and target_ecosystem_slug:
                    eco = (
                        db.query(Ecosystem)
                        .filter(Ecosystem.slug == target_ecosystem_slug)
                        .first()
                    )
                    if not eco:
                        return {
                            "success": False,
                            "error": f"target_ecosystem_slug {target_ecosystem_slug!r} not found",
                        }
                    ecosystem_id_value = eco.id
                if ecosystem_id_value is None and caller and not caller.can_cross_tenants:
                    # Default to caller's home ecosystem for tenants;
                    # system callers must pass explicit target.
                    ecosystem_id_value = caller.ecosystem_id
                if ecosystem_id_value is None:
                    return {
                        "success": False,
                        "error": "target_ecosystem_id or target_ecosystem_slug is required",
                    }
                # Validate the resolved ecosystem exists.
                if (
                    not db.query(Ecosystem)
                    .filter(Ecosystem.id == ecosystem_id_value)
                    .first()
                ):
                    return {
                        "success": False,
                        "error": f"ecosystem {ecosystem_id_value} not found",
                    }

                service = WorkflowService(db=db, caller=caller)
                result = service.create(
                    ecosystem_id=int(ecosystem_id_value),
                    name=name.strip(),
                    slug=slug.strip(),
                    description=description,
                    reactflow_definition=reactflow_definition,
                    langgraph_definition=langgraph_definition,
                    fields={
                        "is_active": is_active,
                        "is_public": is_public,
                        "is_system": is_system,
                        "schedule_cron": schedule_cron,
                        "timeout_seconds": timeout_seconds,
                        "max_retries": max_retries,
                        "workflow_category": workflow_category,
                        "conversation_integration": conversation_integration,
                        "participant_config": participant_config,
                        "can_be_called_as_subworkflow": can_be_called_as_subworkflow,
                        "input_schema": input_schema,
                        "output_schema": output_schema,
                        "tags": tags or [],
                        "required_capabilities": required_capabilities or [],
                        "supported_providers": supported_providers or [],
                        "cost_controls": cost_controls,
                    },
                )
                if not result.success or result.entity is None:
                    return {
                        "success": False,
                        "error": result.error or "WorkflowService.create failed",
                    }
                workflow = result.entity
                return {
                    "success": True,
                    "workflow_id": int(workflow.id),
                    "ecosystem_id": int(workflow.ecosystem_id),
                    "name": workflow.name,
                    "slug": workflow.slug,
                    "version": int(workflow.version),
                    "is_active": bool(workflow.is_active),
                    "is_public": bool(workflow.is_public),
                    "is_system": bool(workflow.is_system),
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("create_workflow failed: %s", exc)
            return {"success": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # update_workflow
    # ------------------------------------------------------------------

    @mcp_tool()
    async def update_workflow(
        self,
        workflow_id: int,
        updates: Dict[str, Any],
        bump_version: bool = True,
        allow_system: bool = False,
        # Injected by the MCP framework -- the calling agent's identity.
        agent_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Apply field updates to a LangGraphWorkflow by id.

        ``updates`` is a dict of field-name -> value pairs. Only keys in
        ``WorkflowService.ROW_FIELDS`` are accepted; unknown / managed
        fields (``version``, ``updated_at``, etc.) are silently dropped.

        ``allow_system`` must be True to update a workflow with
        ``is_system=True`` -- the platform's system workflows are
        protected from incidental mutation. Pass True only when an
        authoring agent intentionally needs to mutate a system row.
        """
        try:
            if not workflow_id:
                return {"success": False, "error": "workflow_id is required"}
            if not isinstance(updates, dict) or not updates:
                return {
                    "success": False,
                    "error": "updates must be a non-empty dict",
                }

            from modules.database import SessionLocal
            from modules.services.entity_management import WorkflowService

            db = SessionLocal()
            try:
                caller = _build_caller_context(db, agent_id)
                result = WorkflowService(db=db, caller=caller).update(
                    workflow_id=int(workflow_id),
                    updates=updates,
                    bump_version=bool(bump_version),
                    allow_system=bool(allow_system),
                )
                if not result.success or result.entity is None:
                    return {
                        "success": False,
                        "error": result.error or "WorkflowService.update failed",
                    }
                workflow = result.entity
                return {
                    "success": True,
                    "workflow_id": int(workflow.id),
                    "version": int(workflow.version),
                    "changed_fields": list(result.changed_fields or []),
                    "updated": bool(result.updated),
                }
            finally:
                db.close()
        except Exception as exc:
            logger.exception("update_workflow failed: %s", exc)
            return {"success": False, "error": str(exc)}
