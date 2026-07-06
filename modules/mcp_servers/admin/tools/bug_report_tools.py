"""
Bug Report Tools Mixin

Provides MCP tools for bug report triage, management, and tracking.
Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import mcp_tool

logger = logging.getLogger(__name__)


class BugReportToolsMixin:
    """
    Mixin providing bug report management tools.

    Tools:
        - triage_bug_report: Update a bug report with triage results
        - list_bug_reports: List bug reports with filters
        - get_bug_report: Get detailed bug report information
        - update_bug_report_status: Update bug report status
        - get_bug_report_statistics: Get bug report statistics
    """

    # ========================================================================
    # BUG REPORT TOOLS
    # ========================================================================

    @mcp_tool()
    async def triage_bug_report(
        self,
        bug_report_id: int,
        category: str,
        severity: str,
        summary: str,
        action_items: List[str],
        affected_component: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Update a bug report with triage results.

        Use this after analyzing a bug report to record the structured triage data.

        Args:
            bug_report_id: The bug report database ID
            category: Issue category (ui, api, performance, security, data)
            severity: Issue severity (critical, high, medium, low)
            summary: Agent's summary of the issue
            action_items: List of suggested action items
            affected_component: Component affected by the issue

        Returns:
            Success status and updated reference code
        """
        try:
            from modules.database import SessionLocal
            from modules.services.bug_report_service import BugReportService

            # Validate inputs
            valid_categories = ["ui", "api", "performance", "security", "data"]
            valid_severities = ["critical", "high", "medium", "low"]

            if category not in valid_categories:
                return {
                    "success": False,
                    "message": f"Invalid category. Must be one of: {valid_categories}",
                }
            if severity not in valid_severities:
                return {
                    "success": False,
                    "message": f"Invalid severity. Must be one of: {valid_severities}",
                }

            db = SessionLocal()
            try:
                # Get the agent ID for tracking
                agent_id = None
                if hasattr(self, "_agent_id"):
                    agent_id = self._agent_id

                service = BugReportService(db)
                report = service.update_with_triage(
                    bug_report_id=bug_report_id,
                    category=category,
                    severity=severity,
                    affected_component=affected_component,
                    agent_summary=summary,
                    agent_action_items=action_items,
                    processed_by_agent_id=agent_id,
                )

                if not report:
                    return {
                        "success": False,
                        "message": f"Bug report {bug_report_id} not found",
                    }

                logger.info(f"Triaged bug report {report.reference_code}: {category}/{severity}")

                from modules.services.bug_report_post_triage import run_bug_report_post_triage_effects

                run_bug_report_post_triage_effects(db, report)

                return {
                    "success": True,
                    "reference_code": report.reference_code,
                    "category": category,
                    "severity": severity,
                    "status": report.status,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error triaging bug report: {e}")
            return {
                "success": False,
                "message": str(e),
            }

    @mcp_tool()
    async def list_bug_reports(
        self,
        status: Optional[str] = None,
        severity: Optional[str] = None,
        category: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """
        List bug reports with optional filters.

        Args:
            status: Filter by status (new, triaged, in_progress, resolved, closed)
            severity: Filter by severity (critical, high, medium, low)
            category: Filter by category (ui, api, performance, security, data)
            limit: Maximum reports to return (default 20, max 100)

        Returns:
            List of bug reports matching filters
        """
        try:
            from modules.database import SessionLocal
            from modules.services.bug_report_service import BugReportService

            limit = min(limit, 100)

            db = SessionLocal()
            try:
                service = BugReportService(db)
                reports = service.list_reports(
                    status=status,
                    severity=severity,
                    category=category,
                    limit=limit,
                )

                return {
                    "success": True,
                    "total": len(reports),
                    "reports": [
                        {
                            "id": r.id,
                            "reference_code": r.reference_code,
                            "status": r.status,
                            "category": r.category,
                            "severity": r.severity,
                            "priority": r.priority,
                            "what_happened": r.what_happened[:200] if r.what_happened else None,
                            "agent_summary": r.agent_summary,
                            "created_at": r.created_at.isoformat() if r.created_at else None,
                            "processed_at": r.processed_at.isoformat() if r.processed_at else None,
                        }
                        for r in reports
                    ],
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing bug reports: {e}")
            return {
                "success": False,
                "message": str(e),
                "reports": [],
            }

    @mcp_tool()
    async def get_bug_report(
        self,
        reference_code: Optional[str] = None,
        bug_report_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get detailed information about a bug report.

        Args:
            reference_code: Bug report reference code (e.g., BR-4F2X)
            bug_report_id: Bug report database ID

        Returns:
            Full bug report details including auto-captured context
        """
        if not reference_code and not bug_report_id:
            return {
                "success": False,
                "message": "Must provide either reference_code or bug_report_id",
            }

        try:
            from modules.database import SessionLocal
            from modules.services.bug_report_service import BugReportService

            db = SessionLocal()
            try:
                service = BugReportService(db)

                if reference_code:
                    report = service.get_by_reference(reference_code)
                else:
                    report = service.get_by_id(bug_report_id)

                if not report:
                    return {
                        "success": False,
                        "message": "Bug report not found",
                    }

                return {
                    "success": True,
                    "report": report.to_dict(),
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting bug report: {e}")
            return {
                "success": False,
                "message": str(e),
            }

    @mcp_tool()
    async def update_bug_report_status(
        self,
        bug_report_id: int,
        status: str,
        resolution_notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Update the status of a bug report.

        Args:
            bug_report_id: Bug report database ID
            status: New status (new, triaged, in_progress, resolved, closed)
            resolution_notes: Notes about the resolution

        Returns:
            Updated bug report status
        """
        valid_statuses = ["new", "triaged", "in_progress", "resolved", "closed"]
        if status not in valid_statuses:
            return {
                "success": False,
                "message": f"Invalid status. Must be one of: {valid_statuses}",
            }

        try:
            from modules.database import SessionLocal
            from modules.services.bug_report_service import BugReportService

            db = SessionLocal()
            try:
                service = BugReportService(db)
                report = service.update_status(
                    bug_report_id=bug_report_id,
                    status=status,
                    resolution_notes=resolution_notes,
                )

                if not report:
                    return {
                        "success": False,
                        "message": f"Bug report {bug_report_id} not found",
                    }

                logger.info(f"Updated bug report {report.reference_code} status to {status}")

                return {
                    "success": True,
                    "reference_code": report.reference_code,
                    "status": report.status,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error updating bug report status: {e}")
            return {
                "success": False,
                "message": str(e),
            }

    @mcp_tool()
    async def find_similar_bug_reports(
        self,
        query: str,
        ecosystem_id: Optional[int] = None,
        affected_component: Optional[str] = None,
        since_days: int = 90,
        limit: int = 5,
        exclude_bug_report_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for existing bug reports similar to a free-text query.

        Use this BEFORE proposing triage or a ticket for a new bug. If a
        high-scoring match exists, prefer linking to it (ask the user
        "is this the same issue?") over creating/triaging a duplicate.

        Args:
            query: Free-text description — usually the user's own words.
            ecosystem_id: Scope to one ecosystem. Omit for cross-ecosystem
                admin searches.
            affected_component: Optional narrow filter.
            since_days: Only consider reports from the last N days (default 90).
            limit: Max results (default 5, max 20).
            exclude_bug_report_id: Usually the current draft report to avoid
                self-match.

        Returns:
            {success, query, count, hits: [{bug_report_id, reference_code,
             what_happened_snippet, agent_summary, status, severity,
             affected_component, created_at, score}]} ordered by score desc.
        """
        try:
            from modules.database import SessionLocal
            from modules.services.bug_report_service import BugReportService

            limit = max(1, min(limit, 20))

            db = SessionLocal()
            try:
                service = BugReportService(db, ecosystem_id=ecosystem_id)
                hits = service.find_similar(
                    query=query,
                    ecosystem_id=ecosystem_id,
                    affected_component=affected_component,
                    since_days=since_days,
                    limit=limit,
                    exclude_bug_report_id=exclude_bug_report_id,
                )

                return {
                    "success": True,
                    "query": query,
                    "count": len(hits),
                    "hits": [h.to_dict() for h in hits],
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error searching similar bug reports: {e}")
            return {"success": False, "message": str(e), "hits": []}

    @mcp_tool()
    async def get_bug_report_statistics(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get bug report statistics.

        Args:
            ecosystem_id: Optional ecosystem filter

        Returns:
            Statistics including counts by status, severity, and category
        """
        try:
            from modules.database import SessionLocal
            from modules.services.bug_report_service import BugReportService

            db = SessionLocal()
            try:
                service = BugReportService(db)
                stats = service.get_statistics(ecosystem_id=ecosystem_id)

                return {
                    "success": True,
                    **stats,
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error getting bug report statistics: {e}")
            return {
                "success": False,
                "message": str(e),
            }
