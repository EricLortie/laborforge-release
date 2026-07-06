"""
Reports MCP Server - Core Implementation

Generate, retrieve, and configure daily/weekly/monthly ecosystem reports.
Reports are stored as Content documents for RAG discoverability.
"""

import logging
from typing import Dict, Any, Optional
from datetime import date

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.context import resolve_ecosystem_id
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class ReportsServer(BaseMCPServer):
    """
    Reports MCP Server implementation.

    Provides tools for generating, retrieving, and configuring
    daily/weekly/monthly ecosystem activity reports.
    """

    SERVER_NAME = "reports-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Generate and manage ecosystem activity reports"

    def _resolve_ecosystem_id(self, ecosystem_id: Optional[int], db) -> Optional[int]:
        """Resolve explicit or request-scoped ecosystem context."""
        context_ecosystem_id = self.context.get("ecosystem_id")
        return resolve_ecosystem_id(ecosystem_id or context_ecosystem_id, db=db)

    @mcp_tool(
        name="generate_daily_report",
        title="Generate Activity Report",
        description=(
            "Generate a daily/weekly/monthly activity report for the ecosystem. "
            "Reports include metrics on conversations, agents, social activity, "
            "content, workflows, costs, and more. Reports are stored as Content "
            "documents and can be found via RAG search."
        ),
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
    )
    async def _generate_daily_report(
        self,
        report_type: str = "daily",
        target_date: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generate a report for the ecosystem.

        Args:
            report_type: Type of report - "daily", "weekly", or "monthly"
            target_date: Date to generate report for (YYYY-MM-DD format).
                        For daily: generates for that day.
                        For weekly: generates for week containing that date.
                        For monthly: generates for month containing that date.
                        Defaults to yesterday for daily reports.
            ecosystem_id: Ecosystem ID (auto-resolved from context if not provided)
            agent_id: Agent ID of the requesting agent (for tracking)

        Returns:
            Dict with report_id, content_id, and metrics summary
        """
        from modules.services.report_generation_service import ReportGenerationService

        db = self._get_db_session()
        try:
            # Resolve ecosystem
            resolved_ecosystem_id = self._resolve_ecosystem_id(ecosystem_id, db)
            if not resolved_ecosystem_id:
                return {"status": "error", "error": "No ecosystem ID available"}

            # Parse target date
            parsed_date = None
            if target_date:
                try:
                    parsed_date = date.fromisoformat(target_date)
                except ValueError:
                    return {"status": "error", "error": f"Invalid date format: {target_date}"}

            # Generate report
            service = ReportGenerationService(
                db=db,
                ecosystem_id=resolved_ecosystem_id,
                agent_id=agent_id,
            )

            result = await service.generate_report(
                report_type=report_type,
                target_date=parsed_date,
                trigger="agent" if agent_id else "manual",
            )

            return result

        except Exception as e:
            logger.exception(f"Error generating report: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_report",
        title="Get Report",
        description=(
            "Get a specific report by ID, slug, or type+date. "
            "Can optionally include the full markdown content."
        ),
        read_only=True,
        cacheable=True,
    )
    async def _get_report(
        self,
        report_id: Optional[int] = None,
        report_slug: Optional[str] = None,
        report_type: Optional[str] = None,
        target_date: Optional[str] = None,
        include_content: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get a specific report.

        Args:
            report_id: Direct report ID
            report_slug: Report slug (e.g., "daily-report-2026-02-18")
            report_type: Report type ("daily", "weekly", "monthly")
            target_date: Date for report_type lookup (YYYY-MM-DD format)
            include_content: Include full markdown content in response
            ecosystem_id: Ecosystem ID (auto-resolved from context)

        Returns:
            Report details with optional content
        """
        from modules.services.report_generation_service import ReportGenerationService

        db = self._get_db_session()
        try:
            resolved_ecosystem_id = self._resolve_ecosystem_id(ecosystem_id, db)
            if not resolved_ecosystem_id:
                return {"status": "error", "error": "No ecosystem ID available"}

            # Parse target date
            parsed_date = None
            if target_date:
                try:
                    parsed_date = date.fromisoformat(target_date)
                except ValueError:
                    return {"status": "error", "error": f"Invalid date format: {target_date}"}

            service = ReportGenerationService(db=db, ecosystem_id=resolved_ecosystem_id)

            result = await service.get_report(
                report_id=report_id,
                report_slug=report_slug,
                report_type=report_type,
                target_date=parsed_date,
                include_content=include_content,
            )

            return result

        except Exception as e:
            logger.exception(f"Error getting report: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="list_reports",
        title="List Reports",
        description="List generated reports for the ecosystem with pagination.",
        read_only=True,
        cacheable=True,
    )
    async def _list_reports(
        self,
        report_type: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List reports for the ecosystem.

        Args:
            report_type: Filter by type ("daily", "weekly", "monthly")
            limit: Maximum reports to return (default 20)
            offset: Pagination offset
            ecosystem_id: Ecosystem ID (auto-resolved from context)

        Returns:
            List of report summaries with pagination info
        """
        from modules.services.report_generation_service import ReportGenerationService

        db = self._get_db_session()
        try:
            resolved_ecosystem_id = self._resolve_ecosystem_id(ecosystem_id, db)
            if not resolved_ecosystem_id:
                return {"status": "error", "error": "No ecosystem ID available"}

            service = ReportGenerationService(db=db, ecosystem_id=resolved_ecosystem_id)

            result = await service.list_reports(
                report_type=report_type,
                limit=limit,
                offset=offset,
            )

            return result

        except Exception as e:
            logger.exception(f"Error listing reports: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_report_config",
        title="Get Report Configuration",
        description=(
            "Get the current report configuration for the ecosystem, "
            "showing enabled sections, schedule, and storage settings."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_report_config(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get the merged report configuration for the ecosystem.

        Args:
            ecosystem_id: Ecosystem ID (auto-resolved from context)

        Returns:
            Current report configuration with cascaded settings
        """
        from modules.services.report_generation_service import ReportGenerationService

        db = self._get_db_session()
        try:
            resolved_ecosystem_id = self._resolve_ecosystem_id(ecosystem_id, db)
            if not resolved_ecosystem_id:
                return {"status": "error", "error": "No ecosystem ID available"}

            service = ReportGenerationService(db=db, ecosystem_id=resolved_ecosystem_id)
            config = service._get_report_config()

            return {
                "status": "success",
                "ecosystem_id": resolved_ecosystem_id,
                "config": config,
            }

        except Exception as e:
            logger.exception(f"Error getting report config: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="configure_reports",
        title="Configure Reports",
        description=(
            "Update report configuration for the ecosystem. "
            "Changes are saved to ecosystem settings and affect future reports."
        ),
        estimated_duration=DurationEstimate.FAST,
    )
    async def _configure_reports(
        self,
        enabled: Optional[bool] = None,
        sections: Optional[Dict[str, Any]] = None,
        schedule: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update report configuration for the ecosystem.

        Args:
            enabled: Enable or disable report generation
            sections: Section configuration (e.g., {"social": {"enabled": false}})
            schedule: Schedule configuration (e.g., {"daily": {"time": "08:00"}})
            ecosystem_id: Ecosystem ID (auto-resolved from context)

        Returns:
            Updated configuration
        """
        from modules.models import Ecosystem

        db = self._get_db_session()
        try:
            resolved_ecosystem_id = self._resolve_ecosystem_id(ecosystem_id, db)
            if not resolved_ecosystem_id:
                return {"status": "error", "error": "No ecosystem ID available"}

            # Get current ecosystem
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.id == resolved_ecosystem_id
            ).first()

            if not ecosystem:
                return {"status": "error", "error": "Ecosystem not found"}

            # Get current settings
            settings = ecosystem.settings or {}
            reports_config = settings.get("reports", {})

            # Apply updates
            if enabled is not None:
                reports_config["enabled"] = enabled
            if sections:
                reports_config["sections"] = {
                    **reports_config.get("sections", {}),
                    **sections,
                }
            if schedule:
                reports_config["schedule"] = {
                    **reports_config.get("schedule", {}),
                    **schedule,
                }

            # Save to ecosystem settings
            settings["reports"] = reports_config
            ecosystem.settings = settings
            db.commit()

            logger.info(f"Updated report config for ecosystem {resolved_ecosystem_id}")

            return {
                "status": "success",
                "ecosystem_id": resolved_ecosystem_id,
                "config": reports_config,
            }

        except Exception as e:
            logger.exception(f"Error configuring reports: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()
