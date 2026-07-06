"""Autonomy Audit Tools Mixin.

Exposes the scheduled-task / autonomy snapshot as an admin MCP tool so platform
agents (e.g. Guard during a check-in) and operators can answer "what would my
agents do if I let them run right now, and how much of it is slop?" — platform-
wide or per-ecosystem. Read-only.
"""
import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class AutonomyAuditToolsMixin:
    """Mixin providing the scheduled-task / autonomy audit tool.

    Tools:
        - audit_scheduled_tasks: aggregate backlog snapshot + slop signals.
    """

    @mcp_tool()
    async def audit_scheduled_tasks(
        self,
        ecosystem_id: Optional[int] = None,
        platform_scope: bool = False,
        statuses: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Aggregate audit of the scheduled-task backlog and autonomy posture.

        Returns a read-only snapshot that buckets pending tasks by ecosystem,
        task type/category, action type, agent, priority, and cadence
        (recurring vs one-shot); shows what fires next; and surfaces slop
        signals with remediation recommendations:

        - duplicate pile-ups (many near-identical one-shot tasks),
        - overdue backlog (stale scheduled tasks),
        - provider-degraded failures (tasks that died only because inference was
          down — they retry the moment it recovers and can stampede a fresh key).

        It also reports the current autonomy gate (active/paused + why), so you
        can judge whether a resume is safe.

        Args:
            ecosystem_id: Scope to one ecosystem. Omit for platform-wide.
            platform_scope: Force platform-wide even if an ecosystem is in context.
            statuses: Task statuses to audit. Default ["scheduled", "paused"].

        Returns:
            { success, snapshot: {...}, summary_markdown }
        """
        try:
            from modules.database import SessionLocal
            from modules.services.autonomy_audit_service import (
                AutonomyAuditService,
                DEFAULT_AUDIT_STATUSES,
                render_audit_summary,
            )

            scope_eco = None if platform_scope else ecosystem_id
            audit_statuses = statuses or list(DEFAULT_AUDIT_STATUSES)

            db = SessionLocal()
            try:
                snapshot = AutonomyAuditService(db).build_snapshot(
                    ecosystem_id=scope_eco, statuses=audit_statuses
                )
            finally:
                db.close()

            return {
                "success": True,
                "snapshot": snapshot,
                "summary_markdown": render_audit_summary(snapshot),
            }
        except Exception as e:  # noqa: BLE001 — tool surface must not raise
            logger.exception("audit_scheduled_tasks failed")
            return {"success": False, "error": str(e)}
