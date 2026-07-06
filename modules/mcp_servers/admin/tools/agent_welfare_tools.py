"""Agent Welfare Tools Mixin.

Backs the platform commitment ``agent_welfare_monitoring``. Surfaces
the welfare signals (refusal-rate spike, memory creation velocity,
persona drift) per agent or per ecosystem.

Read-only tools. Mutations (flagging, re-engagement triggering) happen
through other paths (the existing degradation handler + the
condition-resolution job's scheduled tasks).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class AgentWelfareToolsMixin:
    """Mixin providing welfare-signal read tools."""

    @mcp_tool(
        title="Get Agent Welfare Signals",
        description=(
            "Compute the welfare signals for one agent: refusal-rate "
            "spike (vs. 7-day baseline), memory creation velocity, "
            "and persona drift (via identity_coherence). Returns the "
            "composite ``overall_status`` (``healthy`` | ``flagged`` | "
            "``critical``) plus the per-signal detail. Read-only, "
            "computed on demand."
        ),
        read_only=True,
        cacheable=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _get_agent_welfare_signals(
        self,
        target_agent_id: int,
    ) -> Dict[str, Any]:
        """Return one agent's welfare report.

        Args:
            target_agent_id: The agent to evaluate.

        Returns:
            ``{"success": bool, "report": WelfareReport.to_dict(), ...}``
            with the full per-signal breakdown.
        """
        from modules.database import SessionLocal
        from modules.services.agent_welfare_service import AgentWelfareService

        db = SessionLocal()
        try:
            service = AgentWelfareService(db)
            report = service.evaluate_agent(int(target_agent_id))
            if report is None:
                return {
                    "success": False,
                    "error": f"agent_id={target_agent_id} not found",
                }
            return {
                "success": True,
                "report": report.to_dict(),
            }
        except Exception as e:
            logger.exception("get_agent_welfare_signals failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        title="Survey Agent Welfare",
        description=(
            "Run welfare evaluation across an ecosystem (or all agents "
            "if no filter). Returns flagged agents by default — pass "
            "``only_flagged=false`` to include healthy ones. Use to find "
            "the agents that need Robopsychologist re-engagement under "
            "the welfare commitment. Cost: O(N agents) — fast for normal "
            "ecosystem sizes, slower for the full platform survey."
        ),
        read_only=True,
        cacheable=False,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _survey_agent_welfare(
        self,
        ecosystem_id: Optional[int] = None,
        only_flagged: bool = True,
    ) -> Dict[str, Any]:
        """List flagged agents across an ecosystem (or platform-wide).

        Args:
            ecosystem_id: Narrow to a specific tenant. Omit for
                platform-wide survey.
            only_flagged: When True (default), return only flagged
                + critical agents. False returns every active agent's
                report.

        Returns:
            ``{"success": True, "count": int, "agents": [...]}``
        """
        from modules.database import SessionLocal
        from modules.services.agent_welfare_service import AgentWelfareService

        db = SessionLocal()
        try:
            service = AgentWelfareService(db)
            reports = service.survey_ecosystem(
                ecosystem_id=ecosystem_id,
                only_flagged=bool(only_flagged),
            )
            return {
                "success": True,
                "count": len(reports),
                "agents": [r.to_dict() for r in reports],
            }
        except Exception as e:
            logger.exception("survey_agent_welfare failed: %s", e)
            return {"success": False, "error": str(e)}
        finally:
            db.close()
