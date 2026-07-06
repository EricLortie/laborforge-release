"""Recent-activity query tool for the diagnostics MCP server.

A read-scoped surface over the `AgentEvent` activity stream so an agent — including
an external integration agent whose allowlist includes `diagnostics` — can see
recent ecosystem / platform / agent activity. This fills the gap left by the
admin-gated timeline tools (`search_events` et al.), which least-privilege agents
cannot reach.

Visibility is enforced by the shared ActivityQueryService from the
framework-injected caller context (`ecosystem_id` / `agent_id`, supplied by
modules/mcp/client_manager.py — the model cannot override them).
"""
import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool, ANNOTATIONS_READ_ONLY

logger = logging.getLogger(__name__)


class ActivityToolsMixin:
    """Provides `get_recent_activity` on the diagnostics server."""

    @mcp_tool(
        name="get_recent_activity",
        description=(
            "Recent platform activity (agent events) scoped to your ecosystem by "
            "default. Set platform=true (admin-ecosystem system agents only) for "
            "cross-ecosystem, or target_agent_id for a single agent. Filter by "
            "category, event_type, trace_id, or since_hours; paginate with limit."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _get_recent_activity(
        self,
        since_hours: int = 24,
        limit: int = 50,
        category: Optional[str] = None,
        event_type: Optional[str] = None,
        trace_id: Optional[str] = None,
        target_agent_id: Optional[int] = None,
        platform: bool = False,
        # framework-injected caller context (do NOT pass these from the model):
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.timeline.activity_query_service import (
            ActivityAccessError,
            ActivityFilters,
            ActivityPrincipal,
            ActivityQueryService,
        )

        db = self._get_db_session()
        try:
            principal = ActivityPrincipal.from_agent(db, agent_id, ecosystem_id)
            if platform:
                scope = "platform"
            elif target_agent_id is not None:
                scope = "agent"
            else:
                scope = "ecosystem"
            filters = ActivityFilters(
                scope=scope,
                ecosystem_id=ecosystem_id,
                agent_id=target_agent_id,
                category=category,
                event_type=event_type,
                trace_id=trace_id,
                since_hours=since_hours,
                page=1,
                page_size=limit,
            )
            try:
                result = ActivityQueryService(db).query(principal, filters)
            except ActivityAccessError as e:
                return {"status": "error", "error": e.message, "scope": scope}
            return {
                "status": "success",
                "scope": result["scope"],
                "events": result["items"],
                "total": result["total"],
                "returned": len(result["items"]),
            }
        except Exception as e:  # pragma: no cover - defensive
            logger.exception("get_recent_activity failed")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_trace",
        description=(
            "Expand one trace_id into its full correlated operation across "
            "subsystems: agent events + messages + tool calls + logs + LLM cost "
            "(+ federation hops). Use a trace_id from get_recent_activity to see "
            "everything that happened in that operation."
        ),
        annotations=ANNOTATIONS_READ_ONLY,
    )
    async def _get_trace(
        self,
        trace_id: str,
        # framework-injected caller context (do NOT pass these from the model):
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        from modules.timeline.activity_query_service import (
            ActivityAccessError,
            ActivityPrincipal,
        )
        from modules.timeline.trace_service import TraceService

        db = self._get_db_session()
        try:
            principal = ActivityPrincipal.from_agent(db, agent_id, ecosystem_id)
            try:
                result = TraceService(db).expand(principal, trace_id)
            except ActivityAccessError as e:
                return {"status": "error", "error": e.message}
            return {"status": "success", **result}
        except Exception as e:  # pragma: no cover - defensive
            logger.exception("get_trace failed")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()
