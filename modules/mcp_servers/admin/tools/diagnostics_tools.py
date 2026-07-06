"""
Diagnostics and Platform Stats Tools Mixin

Provides MCP tools for platform diagnostics, statistics, log analysis,
and system health monitoring.
Extracted from AdminServer for maintainability.
"""

import logging
from typing import Any, Dict, Optional, List
from datetime import datetime, timezone, timedelta

from modules.mcp_servers._framework import mcp_tool
from modules.utils import parse_time_range

logger = logging.getLogger(__name__)


class DiagnosticsToolsMixin:
    """
    Mixin providing platform diagnostics and statistics tools.

    Tools:
        - get_platform_stats: Comprehensive platform statistics
        - get_log_analysis: Log analysis with error patterns
        - get_triage_snapshot: Quick system triage
        - get_comprehensive_system_report: Full health report
        - get_stack_diagnostic: Stack diagnostic snapshot
        - get_stack_diagnostic_summary: Rolling diagnostic summary
        - get_stack_diagnostic_history: Diagnostic history
        - run_stack_diagnostic: Run diagnostic now
        - export_platform_diagnostics: Export diagnostics
        - get_deployment_info: Deployment information
        - get_platform_urls: Canonical external URLs (agent self-discovery)
    """

    # ========================================================================
    # PLATFORM STATISTICS
    # ========================================================================

    @mcp_tool()
    async def get_platform_stats(self) -> Dict[str, Any]:
        """
        Get comprehensive statistics about the LaborForge platform.

        Composes data from existing services (PlatformDataService, RagDataService, etc.)
        instead of reimplementing queries. Provides complete platform overview including:
        - Platform overview (ecosystems, users, agents, conversations, messages)
        - RAG/Content system (documents, collections, chunks)
        - Tool system (tool registry, MCP tools, tool calls)
        - Storage system (providers, usage)
        - Workflow system (workflows, executions)
        - Email system (providers, usage)
        - MCP system (servers, instances, tool calls)
        - Additional components (workflows, tests, sessions, memories, etc.)
        - Platform resources (CPU, memory, disk, network)
        - Database health
        - Log analytics (error rates, performance metrics)

        Returns:
            Comprehensive platform statistics
        """
        try:
            from modules.database import SessionLocal
            from modules.services.platform_data_service import PlatformDataService
            from modules.services.rag_data_service import RagDataService
            from modules.services.tool_data_service import ToolDataService
            from modules.services.storage_data_service import StorageDataService
            from modules.services.workflow_data_service import WorkflowDataService
            from modules.services.email_data_service import EmailDataService
            from modules.platform_monitoring import get_platform_monitor
            from modules.models import (
                MCPServerDefinition, MCPServerInstance, MCPToolCallLog, MCPDiscoveredTool,
                LangGraphWorkflow, WorkflowExecution, WorkflowNodeExecution, WorkflowVersion,
                TestExecution, UserSession, AgentMemory, ConversationAnalytics,
                AgentQuota, Content, ContentCategory,
                ConversationParticipant, LogEntry, VideoGenerationCost
            )

            db = SessionLocal()
            try:
                # Core platform stats (reuse PlatformDataService)
                platform_service = PlatformDataService(db)
                platform_stats = platform_service.get_all_stats(
                    time_range="30d",
                    include_ecosystem_breakdown=False,
                    include_tasks=True,
                    include_models=True
                )

                # RAG/Content stats (reuse RagDataService)
                rag_service = RagDataService(db, allow_unfiltered=True)
                rag_stats = rag_service.get_all_stats()

                # Tool stats (reuse ToolDataService)
                tool_service = ToolDataService(db)
                tool_stats = tool_service.get_all_stats()

                # Storage stats (reuse StorageDataService)
                storage_service = StorageDataService(db)
                storage_stats = storage_service.get_all_stats()

                # Workflow stats (reuse WorkflowDataService)
                workflow_service = WorkflowDataService(db)
                workflow_stats = workflow_service.get_all_stats()

                # Email stats (reuse EmailDataService)
                email_service = EmailDataService(db)
                email_stats = email_service.get_all_stats()

                # MCP system counts
                mcp_stats = {
                    "server_definitions": db.query(MCPServerDefinition).count(),
                    "server_instances": db.query(MCPServerInstance).count(),
                    "discovered_tools": db.query(MCPDiscoveredTool).count(),
                    "tool_calls": db.query(MCPToolCallLog).count(),
                    "successful_tool_calls": db.query(MCPToolCallLog).filter(
                        MCPToolCallLog.success == True
                    ).count(),
                    "failed_tool_calls": db.query(MCPToolCallLog).filter(
                        MCPToolCallLog.success == False
                    ).count()
                }

                # Additional component counts
                additional_counts = {
                    "workflows": db.query(LangGraphWorkflow).count(),
                    "workflow_executions": db.query(WorkflowExecution).count(),
                    "workflow_node_executions": db.query(WorkflowNodeExecution).count(),
                    "workflow_versions": db.query(WorkflowVersion).count(),
                    "test_executions": db.query(TestExecution).count(),
                    "user_sessions": db.query(UserSession).count(),
                    "agent_memories": db.query(AgentMemory).count(),
                    "conversation_analytics": db.query(ConversationAnalytics).count(),
                    "video_generation_costs": db.query(VideoGenerationCost).count(),
                    "agent_quotas": db.query(AgentQuota).count(),
                    "content_items": db.query(Content).count(),
                    "content_categories": db.query(ContentCategory).count(),
                    "conversation_participants": db.query(ConversationParticipant).count()
                }

                # System monitoring (reuse SystemMonitor)
                system_monitor = get_platform_monitor()
                system_metrics = system_monitor.get_comprehensive_metrics()

                # Log analytics
                cutoff_24h = datetime.now(timezone.utc) - timedelta(hours=24)
                cutoff_7d = datetime.now(timezone.utc) - timedelta(days=7)
                cutoff_30d = datetime.now(timezone.utc) - timedelta(days=30)

                log_analytics = {
                    "error_rate_24h": self._calculate_error_rate(db, cutoff_24h),
                    "error_rate_7d": self._calculate_error_rate(db, cutoff_7d),
                    "error_rate_30d": self._calculate_error_rate(db, cutoff_30d),
                    "errors_by_category": self._get_errors_by_category(db, cutoff_24h),
                    "errors_by_severity": self._get_errors_by_severity(db, cutoff_24h),
                    "performance_metrics": self._get_performance_from_logs(db, cutoff_24h),
                    "log_volume_24h": db.query(LogEntry).filter(
                        LogEntry.timestamp >= cutoff_24h
                    ).count(),
                    "log_volume_7d": db.query(LogEntry).filter(
                        LogEntry.timestamp >= cutoff_7d
                    ).count(),
                    "log_volume_30d": db.query(LogEntry).filter(
                        LogEntry.timestamp >= cutoff_30d
                    ).count()
                }

                return {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "platform": platform_stats,
                    "rag_system": rag_stats,
                    "tool_system": tool_stats,
                    "storage_system": storage_stats,
                    "workflow_system": workflow_stats,
                    "email_system": email_stats,
                    "mcp_system": mcp_stats,
                    "additional_components": additional_counts,
                    "system_resources": system_metrics.get("system", {}),
                    "database_health": system_metrics.get("database", {}),
                    "log_analytics": log_analytics
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get system stats: {e}", exc_info=True)
            return {
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }

    # ========================================================================
    # LOG ANALYSIS
    # ========================================================================

    @mcp_tool()
    async def get_log_analysis(
        self,
        time_range: str = "24h",
        ecosystem_id: Optional[int] = None,
        min_severity: str = "error",
        include_performance: bool = True,
        include_patterns: bool = True,
        include_traces: bool = False,
        include_global: bool = False
    ) -> Dict[str, Any]:
        """
        Get comprehensive log analysis for AI agents.

        Provides structured, hierarchical analysis of system logs including:
        - Executive summary with health score
        - Detailed error analysis by category, severity, component, ecosystem
        - Performance analysis with percentiles
        - Pattern detection (recurring errors, cascades, temporal patterns)
        - Component health (agents, tools, providers, ecosystems)
        - Actionable insights with priorities
        - Recent critical issues
        - Time-based trends

        Definition of ``error_rate`` (and the 5% threshold copy):
            ``error_rate`` is the share of *all* LogEntry rows in the time
            window whose ``level >= 40`` (ERROR or CRITICAL), expressed as a
            percentage:

                error_rate = error_log_count / total_log_count * 100

            The denominator is the unfiltered LogEntry count for the same
            window and tenant scope — independent of the ``min_severity``
            parameter, which only controls which rows feed the per-category /
            per-component breakdowns. ``min_severity`` does NOT shrink the
            rate denominator.

            The "above 5% threshold" check (``requires_immediate_attention``
            and the matching ``key_findings`` line) fires when this percentage
            exceeds 5.0, i.e. more than 1 in 20 of the recorded log lines was
            an error. It is *not* errors-per-request or errors-per-hour —
            request/hour normalisations are tracked elsewhere (e.g. the
            comprehensive system report's ``errors_per_hour``).

            The same denominator definition applies to ``error_rate`` fields
            in ``error_analysis.by_ecosystem``, ``component_health.agents``,
            ``component_health.tools.failure_rate``, and
            ``component_health.providers``.

        Args:
            time_range: Time range string ("1h", "6h", "24h", "7d", "30d")
            ecosystem_id: Optional ecosystem ID (None = all ecosystems)
            min_severity: Minimum severity level ("warning", "error", "critical")
            include_performance: Include performance analysis
            include_patterns: Include pattern detection
            include_traces: Include trace-based cascade detection (expensive)
            include_global: Include 'global' scope logs (startup, migrations, DNS, database).
                           Default False for multi-tenant isolation. Set True for system-wide
                           monitoring to see infrastructure issues.

        Returns:
            Comprehensive log analysis dictionary
        """
        try:
            from modules.database import SessionLocal
            from modules.models import LogEntry

            db = SessionLocal()
            try:
                # Parse time range and calculate cutoff
                time_delta = parse_time_range(time_range, default_days=1)
                cutoff = datetime.now(timezone.utc) - time_delta
                min_level = self._get_min_level_for_severity(min_severity)

                # Severity-filtered query — drives the per-category breakdowns
                # below. Defaults to ERROR+, so do NOT use this row count as
                # the denominator for error_rate (it would always read 100%).
                base_query = self._build_base_query(db, cutoff, ecosystem_id, min_level, include_global)

                # Unfiltered (any-level) query in the same window — the honest
                # denominator for "what share of activity was an error".
                total_query = self._build_base_query(db, cutoff, ecosystem_id, 0, include_global)
                total_logs = total_query.count()

                # Error and critical counts are always against ERROR+ (level >= 40)
                # / CRITICAL (level >= 50), independent of min_severity.
                error_count = total_query.filter(LogEntry.level >= 40).count()
                critical_count = total_query.filter(LogEntry.level >= 50).count()
                error_rate = (error_count / total_logs * 100) if total_logs > 0 else 0.0

                # Calculate health score (0-100)
                health_score = max(0, min(100, 100 - (error_rate * 10) - (critical_count * 5)))
                system_health = "healthy" if health_score >= 80 else ("degraded" if health_score >= 50 else "critical")

                # Executive Summary
                summary = {
                    "time_range": time_range,
                    "analysis_timestamp": datetime.now(timezone.utc).isoformat(),
                    "total_logs": total_logs,
                    "error_rate": round(error_rate, 2),
                    "critical_issues": critical_count,
                    "system_health": system_health,
                    "health_score": round(health_score, 1),
                    "key_findings": [],
                    "requires_immediate_attention": critical_count > 0 or error_rate > 5.0
                }

                # Error Analysis — pass both queries: base for filtered breakdowns,
                # total for honest rate denominators.
                error_analysis = self._analyze_errors(
                    db, base_query, cutoff, time_range, include_patterns, include_traces,
                    total_query=total_query,
                )

                # Performance Analysis (if requested)
                performance_analysis = {}
                if include_performance:
                    performance_analysis = self._analyze_performance(db, base_query, cutoff)

                # Pattern Detection
                pattern_detection = error_analysis.pop("pattern_detection", {}) if include_patterns else {}

                # Component Health — same: total_query is the rate denominator.
                component_health = self._analyze_component_health(
                    db, base_query, cutoff, total_query=total_query,
                )

                # Actionable Insights
                actionable_insights = self._generate_actionable_insights(
                    error_analysis, performance_analysis, error_rate, critical_count
                )

                # Recent Critical Issues
                recent_critical = self._get_recent_critical_issues(db, base_query, limit=10)

                # Time-Based Trends
                time_trends = self._analyze_time_trends(db, base_query, cutoff, time_range)

                # Generate key findings for summary
                if critical_count > 0:
                    summary["key_findings"].append(f"{critical_count} critical error(s) detected")
                if error_rate > 5.0:
                    summary["key_findings"].append(f"Error rate is {error_rate:.1f}% (above 5% threshold)")
                if error_analysis.get("overview", {}).get("trend") == "increasing":
                    trend_pct = error_analysis["overview"].get("trend_percentage", 0)
                    summary["key_findings"].append(f"Error rate increased {trend_pct:.1f}% compared to previous period")

                return {
                    "summary": summary,
                    "error_analysis": error_analysis,
                    "performance_analysis": performance_analysis,
                    "pattern_detection": pattern_detection,
                    "component_health": component_health,
                    "actionable_insights": actionable_insights,
                    "recent_critical_issues": recent_critical,
                    "time_based_trends": time_trends
                }

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to get log analysis: {e}", exc_info=True)
            return {
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            }

    # ========================================================================
    # TRIAGE SNAPSHOT
    # ========================================================================

    @mcp_tool()
    async def get_triage_snapshot(
        self,
        ecosystem_id: Optional[int] = None,
        hours_back: int = 24,
        include_stats: bool = True,
        include_errors: bool = True,
        include_activity: bool = True,
        include_health: bool = True,
        include_integrity: bool = True,
        error_limit: int = 50,
        activity_limit: int = 20,
    ) -> Dict[str, Any]:
        """
        Get a comprehensive triage snapshot of the system.

        This tool provides a unified view of system state for quick diagnosis,
        including recent errors, activity, health status, and statistics.

        Args:
            ecosystem_id: Optional filter to single ecosystem (None = platform-wide)
            hours_back: How far back to look for recent activity (default: 24)
            include_stats: Include entity counts and statistics
            include_errors: Include recent errors from logs
            include_activity: Include recent conversations, content, workflows
            include_health: Include Celery, MCP, vector provider health
            include_integrity: Include latest integrity check results
            error_limit: Maximum errors to include (default: 50)
            activity_limit: Maximum items per activity category (default: 20)

        Returns:
            Comprehensive triage snapshot with:
            - metadata: generation timestamp, scope, parameters
            - summary: error count, health issues, critical flags
            - sections: stats, errors, activity, health, integrity
        """
        try:
            from modules.database import SessionLocal
            from modules.services.triage_service import TriageService

            db = SessionLocal()
            try:
                service = TriageService(db, ecosystem_id=ecosystem_id)
                snapshot = service.generate_snapshot(
                    include_stats=include_stats,
                    include_errors=include_errors,
                    include_activity=include_activity,
                    include_health=include_health,
                    include_integrity=include_integrity,
                    error_limit=error_limit,
                    activity_limit=activity_limit,
                    hours_back=hours_back,
                )

                logger.info(
                    f"Generated triage snapshot: scope={snapshot['metadata'].get('scope')}, "
                    f"errors={snapshot['summary'].get('error_count', 0)}, "
                    f"health_issues={len(snapshot['summary'].get('health_issues', []))}"
                )

                return snapshot

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to generate triage snapshot: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "metadata": {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "error": str(e),
                },
            }

    # ========================================================================
    # COMPREHENSIVE SYSTEM REPORT
    # ========================================================================

    @mcp_tool()
    async def get_comprehensive_system_report(
        self,
        ecosystem_id: Optional[int] = None,
        hours_back: int = 24,
        integrity_mode: str = "light",
        sections: Optional[List[str]] = None,
        compact: bool = False,
    ) -> Dict[str, Any]:
        """
        Generate a comprehensive system health and operations report.

        This is the unified diagnostic tool that combines:
        - Infrastructure health (database, Redis, Celery, ChromaDB)
        - Entity counts and seeded data verification
        - Activity analysis and throughput metrics
        - Error analysis with trends and patterns
        - Task processing health and stuck detection
        - Workflow execution status and performance
        - MCP tool success rates and failure analysis
        - System integrity checks (30+ automated checks)
        - System capacity metrics (CPU, memory, disk)

        Args:
            ecosystem_id: Filter to specific ecosystem (None = platform-wide)
            hours_back: Hours of history to analyze (default: 24)
            integrity_mode: "light" (fast, DB-only) or "deep" (includes external checks)
            sections: List of sections to include. Options:
                - "summary" - Executive summary with health score
                - "infrastructure" - Database, Redis, Celery, ChromaDB health
                - "entities" - Entity counts (ecosystems, agents, users, etc.)
                - "activity" - Activity metrics and throughput
                - "errors" - Error analysis and trends
                - "tasks" - Task processing health
                - "workflows" - Workflow execution status
                - "mcp" - MCP tool performance
                - "content" - Content/RAG system status
                - "integrity" - System integrity check results
                - "logs" - Detailed log analysis
                - "capacity" - System capacity metrics
                If None, includes all sections.
            compact: If True, reduces detail level for faster response

        Returns:
            Comprehensive report with:
            - metadata: generation info, scope, timestamps
            - overall_status: "healthy", "degraded", or "critical"
            - health_score: 0-100 numeric health score
            - health_indicators: List of component health status
            - summary: Executive summary with key metrics
            - sections: Detailed analysis by category
            - critical_issues: List of critical problems
            - warnings: List of warnings
            - recommendations: Actionable recommendations
        """
        try:
            from modules.database import SessionLocal
            from modules.services.comprehensive_system_report import (
                ComprehensiveSystemReportService,
                ReportSection,
            )

            db = SessionLocal()
            try:
                service = ComprehensiveSystemReportService(db, ecosystem_id)

                # Parse section strings to enum values
                report_sections = None
                if sections:
                    section_map = {s.value: s for s in ReportSection}
                    report_sections = [
                        section_map[s] for s in sections if s in section_map
                    ]

                # Generate report
                report = service.generate_report(
                    sections=report_sections,
                    hours_back=hours_back,
                    include_log_details=not compact,
                    include_activity_details=not compact,
                    integrity_mode=integrity_mode,
                )

                logger.info(
                    f"Generated comprehensive report: status={report.overall_status}, "
                    f"score={report.health_score}, issues={len(report.critical_issues)}"
                )

                return report.to_dict()

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to generate comprehensive report: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e),
                "overall_status": "unknown",
                "health_score": 0,
                "metadata": {
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "error": str(e),
                },
            }

    # ========================================================================
    # STACK DIAGNOSTICS
    # ========================================================================

    @mcp_tool()
    async def get_stack_diagnostic(self) -> Dict[str, Any]:
        """
        Get the latest stack diagnostic snapshot.

        Returns detailed diagnostic data including:
        - Current counts (agents, conversations, tasks, etc.)
        - Activity in observation window (new messages, tool calls, etc.)
        - Health indicators (MCP status, stuck tasks, etc.)
        - Detected issues with severity levels
        - Summary with overall status

        This is the primary tool for remote debugging. Check this first
        when investigating stack issues.

        Returns:
            Latest diagnostic snapshot with all collected data
        """
        try:
            from modules.diagnostics.stack_diagnostics import get_latest_diagnostic

            result = get_latest_diagnostic()
            if result:
                return {
                    "success": True,
                    "diagnostic": result,
                    "tip": "Check 'summary.status' for overall health, 'issues' for problems"
                }
            else:
                return {
                    "success": False,
                    "error": "No diagnostic available yet",
                    "tip": "Run 'run_stack_diagnostic' to collect one now"
                }
        except Exception as e:
            logger.error(f"Failed to get stack diagnostic: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_stack_diagnostic_summary(self) -> Dict[str, Any]:
        """
        Get the rolling summary of recent stack diagnostics.

        Provides aggregated view over the last ~6 hours:
        - Overall health trend
        - Total activity (messages, tool calls)
        - Tool success rate
        - Recent critical/high severity issues

        Use this for quick health assessment without full detail.

        Returns:
            Rolling summary of diagnostic data
        """
        try:
            from modules.diagnostics.stack_diagnostics import get_diagnostic_summary

            result = get_diagnostic_summary()
            if result:
                return {
                    "success": True,
                    "summary": result,
                    "tip": "Check 'overall_health' and 'recent_critical_issues'"
                }
            else:
                return {
                    "success": False,
                    "error": "No diagnostic summary available yet",
                    "tip": "Summaries are generated after multiple diagnostic runs"
                }
        except Exception as e:
            logger.error(f"Failed to get diagnostic summary: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_stack_diagnostic_history(
        self,
        count: int = 10
    ) -> Dict[str, Any]:
        """
        Get recent diagnostic snapshot history.

        Shows timeline of stack health over recent snapshots:
        - Timestamp and status for each snapshot
        - Activity level trends
        - Issue counts over time

        Useful for identifying when issues started or patterns.

        Args:
            count: Number of recent snapshots to retrieve (default 10, max 48)

        Returns:
            List of recent diagnostic summaries
        """
        try:
            from modules.diagnostics.stack_diagnostics import get_diagnostic_history

            count = min(count, 48)  # Cap at 48 (12 hours at 15-min intervals)
            result = get_diagnostic_history(count)

            return {
                "success": True,
                "count": len(result),
                "history": result,
                "tip": "Look for status changes to identify when issues began"
            }
        except Exception as e:
            logger.error(f"Failed to get diagnostic history: {e}")
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def run_stack_diagnostic(
        self,
        window_minutes: int = 15
    ) -> Dict[str, Any]:
        """
        Run a stack diagnostic collection now.

        Immediately collects diagnostic data instead of waiting for
        the scheduled run. Use this when you need fresh data.

        Args:
            window_minutes: Observation window in minutes (default 15)

        Returns:
            Result of diagnostic collection with summary
        """
        try:
            from modules.diagnostics.stack_diagnostics import run_diagnostic

            window_minutes = max(5, min(window_minutes, 60))  # Clamp to 5-60 mins
            result = run_diagnostic(window_minutes)

            return {
                "success": result.get("status") == "success",
                "result": result,
                "tip": "Use get_stack_diagnostic to see full details"
            }
        except Exception as e:
            logger.error(f"Failed to run stack diagnostic: {e}")
            return {"success": False, "error": str(e)}

    # ========================================================================
    # EXPORT AND DEPLOYMENT INFO
    # ========================================================================

    @mcp_tool()
    async def export_platform_diagnostics(
        self,
        export_type: str = "summary",
        format: str = "markdown",
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Export platform diagnostics in a format optimized for AI assistant analysis.

        Args:
            export_type: Type of export (summary, integrity, config, mcp_catalog, agents)
            format: Export format (markdown or json)

        Returns:
            Dictionary with export content and metadata
        """
        try:
            valid_types = ["summary", "integrity", "config", "mcp_catalog", "agents"]
            if export_type not in valid_types:
                return {
                    "error": f"Invalid export_type: {export_type}",
                    "valid_types": valid_types,
                    "success": False
                }

            # Get data based on export type
            if export_type == "summary":
                data = await self.get_platform_stats()
            elif export_type == "integrity":
                data = await self.get_latest_integrity_report("platform")
            else:
                data = {"export_type": export_type, "ecosystem_id": ecosystem_id}

            if format == "markdown":
                md_content = self._generate_markdown_from_stats(data, export_type)
                return {
                    "success": True,
                    "export_type": export_type,
                    "format": format,
                    "content": md_content,
                    "content_length": len(md_content),
                    "message": f"Exported {export_type} diagnostics in markdown format."
                }
            else:
                return {
                    "success": True,
                    "export_type": export_type,
                    "format": format,
                    "data": data
                }

        except Exception as e:
            logger.error(f"Failed to export diagnostics: {str(e)}", exc_info=True)
            return {"error": str(e), "success": False}

    @mcp_tool()
    async def get_platform_urls(self, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """Return the platform's canonical external URLs for the current install.

        This is what lets an agent answer "what URL would a human type
        into a browser to view this platform?" — without hard-coding
        ``laborforge.localhost`` (dev) or any production hostname. The
        return shape is environment-agnostic; an agent in any
        deployment (dev workstation, staging cluster, customer
        install) gets the same keys with environment-appropriate
        values.

        Resolution order:
          1. ``BASE_URL`` env var (operator-set; canonical)
          2. ``APP_URL`` / ``FRONTEND_URL`` (fallback aliases)
          3. ``LABORFORGE_BASE_URL`` (legacy)
          4. ``None`` if none of the above are set

        Values:
          - ``platform_url``: top-level URL (e.g. ``http://laborforge.localhost``
            in dev, ``https://app.example.com`` in prod). The
            home / marketing / public discovery surface.
          - ``api_url``: the same origin's ``/api`` mount, ready to
            paste into an HTTP client. Use this for direct REST calls
            from the agent's side.
          - ``ecosystem_url``: when ``ecosystem_id`` is supplied,
            the authenticated workspace URL for that ecosystem
            (``{platform_url}/ecosystem/{slug}``). When the caller is
            already running inside an ecosystem context the framework
            passes ``ecosystem_id`` automatically.
          - ``environment``: ``"development"`` / ``"production"`` /
            etc. — useful for agents that adapt behaviour per env
            (e.g. "skip the cookie banner in dev").
          - ``configured``: ``True`` when at least one of the env
            vars was set; ``False`` when the platform has no canonical
            URL configured and the agent should ask the operator.

        Returns:
            ``{"success": True, "platform_url": str|None,
              "api_url": str|None, "ecosystem_url": str|None,
              "environment": str, "configured": bool}``
        """
        import os
        from modules.utils.public_base_url import get_public_base_url_from_env

        try:
            platform_url = get_public_base_url_from_env()
            environment = os.getenv("ENVIRONMENT", "development")
            configured = platform_url is not None

            api_url: Optional[str] = None
            ecosystem_url: Optional[str] = None

            if platform_url:
                api_url = f"{platform_url}/api"

                # Compute the per-ecosystem workspace URL. The MCP
                # framework injects ``ecosystem_id`` from the caller's
                # context; if absent the agent is asking about the
                # platform generally rather than its own workspace.
                if ecosystem_id is not None:
                    try:
                        from modules.database import SessionLocal
                        from modules.models import Ecosystem

                        db = SessionLocal()
                        try:
                            eco = db.query(Ecosystem).filter(
                                Ecosystem.id == int(ecosystem_id)
                            ).first()
                            if eco is not None and eco.slug:
                                ecosystem_url = (
                                    f"{platform_url}/ecosystem/{eco.slug}"
                                )
                        finally:
                            db.close()
                    except Exception as e:
                        # Lookup failures are non-fatal — surface the
                        # platform URL even if we can't resolve the
                        # ecosystem-specific path.
                        logger.warning(
                            "get_platform_urls: ecosystem lookup failed: %s", e
                        )

            return {
                "success": True,
                "platform_url": platform_url,
                "api_url": api_url,
                "ecosystem_url": ecosystem_url,
                "environment": environment,
                "configured": configured,
                "hint": (
                    None
                    if configured
                    else (
                        "BASE_URL is not set on this deployment. "
                        "Operator should set it in docker/.env (dev) "
                        "or the production environment config. "
                        "Without it, agents cannot discover the "
                        "canonical external URL of this platform."
                    )
                ),
            }
        except Exception as e:
            logger.error(f"get_platform_urls failed: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

    @mcp_tool()
    async def get_deployment_info(self) -> Dict[str, Any]:
        """
        Get deployment information (environment, version, cloud provider).

        Returns:
            Deployment details including type, environment, version, and cloud provider
        """
        import os

        try:
            deployment = {
                "type": "Docker Compose",
                "environment": os.getenv("ENVIRONMENT", "development"),
                "version": os.getenv("APP_VERSION", "0.1.0"),
                "cloud_provider": os.getenv("CLOUD_PROVIDER", "local"),
                "region": os.getenv("CLOUD_REGION", "N/A"),
                "hostname": os.getenv("HOSTNAME", "localhost"),
                "mcp_servers": [
                    "admin",
                    "content",
                    "collaboration",
                    "communication",
                    "media",
                    "memory",
                    "workflow",
                    "vector",
                    "search",
                    "analytics",
                    "human_interaction"
                ]
            }

            return {"success": True, "deployment": deployment}

        except Exception as e:
            logger.error(f"get_deployment_info failed: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

    # ========================================================================
    # HELPER METHODS
    # ========================================================================

    def _calculate_error_rate(self, db, cutoff: datetime) -> float:
        """Calculate error rate from LogEntry table."""
        from modules.models import LogEntry
        recent_logs = db.query(LogEntry).filter(LogEntry.timestamp >= cutoff)
        error_count = recent_logs.filter(LogEntry.level >= 40).count()
        total_count = recent_logs.count()
        return (error_count / total_count * 100) if total_count > 0 else 0.0

    def _get_errors_by_category(self, db, cutoff: datetime) -> Dict[str, int]:
        """Get error breakdown by category."""
        from modules.models import LogEntry
        from sqlalchemy import func
        results = db.query(
            LogEntry.error_type,
            func.count(LogEntry.id).label('count')
        ).filter(
            LogEntry.timestamp >= cutoff,
            LogEntry.level >= 40,
            LogEntry.error_type.isnot(None)
        ).group_by(LogEntry.error_type).all()
        return {error_type: count for error_type, count in results}

    def _get_errors_by_severity(self, db, cutoff: datetime) -> Dict[str, int]:
        """Get error breakdown by severity."""
        from modules.models import LogEntry
        from sqlalchemy import func
        results = db.query(
            LogEntry.severity,
            func.count(LogEntry.id).label('count')
        ).filter(
            LogEntry.timestamp >= cutoff,
            LogEntry.level >= 40,
            LogEntry.severity.isnot(None)
        ).group_by(LogEntry.severity).all()
        return {severity: count for severity, count in results}

    def _get_performance_from_logs(self, db, cutoff: datetime) -> Dict[str, Any]:
        """Extract performance metrics from LogEntry table."""
        from modules.models import LogEntry
        performance_logs = db.query(LogEntry).filter(
            LogEntry.timestamp >= cutoff,
            LogEntry.category == 'performance',
            LogEntry.duration_ms.isnot(None)
        ).all()

        if not performance_logs:
            return {"avg_response_time": 0.0, "total_requests": 0, "min_response_time": 0.0, "max_response_time": 0.0}

        durations = [log.duration_ms for log in performance_logs if log.duration_ms is not None]
        if not durations:
            return {"avg_response_time": 0.0, "total_requests": 0, "min_response_time": 0.0, "max_response_time": 0.0}

        avg_response_time = sum(durations) / len(durations)

        return {
            "avg_response_time": round(avg_response_time, 2),
            "total_requests": len(performance_logs),
            "min_response_time": round(min(durations), 2),
            "max_response_time": round(max(durations), 2)
        }

    def _get_min_level_for_severity(self, min_severity: str) -> int:
        """Map severity string to log level integer."""
        severity_map = {
            "warning": 30,
            "error": 40,
            "critical": 50
        }
        return severity_map.get(min_severity.lower(), 40)

    def _build_base_query(self, db, cutoff: datetime, ecosystem_id: Optional[int], min_level: int, include_global: bool = False):
        """Build base query with multi-tenant isolation."""
        from modules.models import LogEntry
        from sqlalchemy import or_, and_

        base_scopes = ['ecosystem', 'request', 'multi_ecosystem']
        if include_global:
            base_scopes.append('global')

        if ecosystem_id is not None:
            query = db.query(LogEntry).filter(
                or_(
                    and_(
                        LogEntry.ecosystem_id == ecosystem_id,
                        LogEntry.log_scope.in_(base_scopes)
                    ),
                    and_(
                        LogEntry.ecosystem_id.is_(None),
                        LogEntry.log_scope.in_(['multi_ecosystem'] + (['global'] if include_global else []))
                    )
                ),
                LogEntry.timestamp >= cutoff,
                LogEntry.level >= min_level
            )
        else:
            query = db.query(LogEntry).filter(
                LogEntry.log_scope.in_(base_scopes),
                LogEntry.timestamp >= cutoff,
                LogEntry.level >= min_level
            )

        return query

    def _get_ecosystem_names(self, db, ecosystem_ids: List[int]) -> Dict[int, str]:
        """Batch fetch ecosystem names for given IDs."""
        from modules.models import Ecosystem

        if not ecosystem_ids:
            return {}

        ecosystems = db.query(Ecosystem).filter(Ecosystem.id.in_(ecosystem_ids)).all()
        return {eco.id: eco.name for eco in ecosystems}

    def _get_agent_names(self, db, agent_ids: List[int]) -> Dict[int, str]:
        """Batch fetch agent names for given IDs."""
        from modules.models import Agent

        if not agent_ids:
            return {}

        agents = db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
        return {agent.id: agent.name for agent in agents}

    def _analyze_errors(
        self,
        db,
        base_query,
        cutoff: datetime,
        time_range: str,
        include_patterns: bool = True,
        include_traces: bool = False,
        total_query=None,
    ) -> Dict[str, Any]:
        """Analyze errors by category, severity, component, and ecosystem.

        ``base_query`` is severity-filtered (min_level applied) and drives the
        per-category breakdowns. ``total_query`` is the same scope/time window
        with no severity filter — used as the denominator for rate metrics so
        ``error_rate`` reflects (errors / all logs), not (errors / errors).
        """
        from modules.models import LogEntry
        from sqlalchemy import func, case

        error_query = base_query.filter(LogEntry.level >= 40)
        # Fall back to base_query if caller didn't pass total_query — keeps the
        # method usable on its own, but the rate then degrades to the legacy
        # filtered/filtered form.
        rate_query = total_query if total_query is not None else base_query

        # Overview
        total_errors = error_query.count()
        critical = error_query.filter(LogEntry.level >= 50).count()
        errors = error_query.filter(LogEntry.level == 40).count()
        # Warnings live below ERROR; only the unfiltered total_query can see them.
        warnings = rate_query.filter(LogEntry.level == 30).count()

        # Calculate trend — compare the share of errors in the current window
        # against the previous window of the same length, using the unfiltered
        # query as the denominator on both sides.
        prev_cutoff = cutoff - (datetime.now(timezone.utc) - cutoff)
        prev_error_query = rate_query.filter(
            LogEntry.timestamp >= prev_cutoff,
            LogEntry.timestamp < cutoff,
            LogEntry.level >= 40
        )
        prev_error_count = prev_error_query.count()
        prev_total = rate_query.filter(
            LogEntry.timestamp >= prev_cutoff,
            LogEntry.timestamp < cutoff
        ).count()
        prev_error_rate = (prev_error_count / prev_total * 100) if prev_total > 0 else 0.0

        current_total = rate_query.count()
        current_error_rate = (total_errors / current_total * 100) if current_total > 0 else 0.0
        trend = "increasing" if current_error_rate > prev_error_rate else ("decreasing" if current_error_rate < prev_error_rate else "stable")
        trend_percentage = abs((current_error_rate - prev_error_rate) / prev_error_rate * 100) if prev_error_rate > 0 else 0.0

        # By category
        category_results = error_query.filter(LogEntry.error_type.isnot(None)).with_entities(
            LogEntry.error_type,
            func.count(LogEntry.id).label('count'),
            func.min(LogEntry.timestamp).label('first_seen'),
            func.max(LogEntry.timestamp).label('last_seen')
        ).group_by(LogEntry.error_type).order_by(func.count(LogEntry.id).desc()).limit(10).all()

        by_category = []
        for error_type, count, first_seen, last_seen in category_results:
            severity_breakdown = error_query.filter(LogEntry.error_type == error_type).with_entities(
                func.sum(case((LogEntry.level >= 50, 1), else_=0)).label('critical'),
                func.sum(case((LogEntry.level == 40, 1), else_=0)).label('error'),
                func.sum(case((LogEntry.level == 30, 1), else_=0)).label('warning')
            ).first()

            common_msg = error_query.filter(LogEntry.error_type == error_type).with_entities(
                LogEntry.message,
                func.count(LogEntry.id).label('msg_count')
            ).group_by(LogEntry.message).order_by(func.count(LogEntry.id).desc()).first()

            by_category.append({
                "category": error_type,
                "count": count,
                "percentage": round((count / total_errors * 100) if total_errors > 0 else 0, 1),
                "severity_breakdown": {
                    "critical": severity_breakdown.critical or 0,
                    "error": severity_breakdown.error or 0,
                    "warning": severity_breakdown.warning or 0
                },
                "trend": "stable",
                "most_common_message": common_msg[0] if common_msg else None,
                "first_seen": first_seen.isoformat() if first_seen else None,
                "last_seen": last_seen.isoformat() if last_seen else None
            })

        # By severity
        severity_results = error_query.filter(LogEntry.severity.isnot(None)).with_entities(
            LogEntry.severity,
            func.count(LogEntry.id).label('count')
        ).group_by(LogEntry.severity).all()

        by_severity = {}
        for severity, count in severity_results:
            categories = error_query.filter(LogEntry.severity == severity).with_entities(
                LogEntry.error_type
            ).distinct().limit(5).all()

            examples = error_query.filter(LogEntry.severity == severity).order_by(
                LogEntry.timestamp.desc()
            ).limit(3).all()

            by_severity[severity] = {
                "count": count,
                "categories": [cat[0] for cat in categories if cat[0]],
                "requires_immediate_action": severity in ["critical", "high"],
                "examples": [{
                    "timestamp": ex.timestamp.isoformat(),
                    "message": ex.message[:200],
                    "category": ex.error_type,
                    "ecosystem_id": ex.ecosystem_id,
                    "trace_id": ex.trace_id,
                    "operation": ex.operation_name
                } for ex in examples]
            }

        # By component
        component_results = error_query.filter(LogEntry.operation_name.isnot(None)).with_entities(
            LogEntry.operation_name,
            func.count(LogEntry.id).label('count')
        ).group_by(LogEntry.operation_name).order_by(func.count(LogEntry.id).desc()).limit(10).all()

        by_component = []
        for operation, count in component_results:
            error_types_query = error_query.filter(LogEntry.operation_name == operation).with_entities(
                LogEntry.error_type
            ).distinct().all()
            error_types = [et[0] for et in error_types_query if et[0]]

            affected_agents = error_query.filter(LogEntry.operation_name == operation).with_entities(
                LogEntry.agent_id
            ).distinct().limit(10).all()
            affected_conversations = error_query.filter(LogEntry.operation_name == operation).with_entities(
                LogEntry.conversation_id
            ).distinct().count()

            most_common = error_query.filter(LogEntry.operation_name == operation).with_entities(
                LogEntry.error_type,
                func.count(LogEntry.id).label('count')
            ).group_by(LogEntry.error_type).order_by(func.count(LogEntry.id).desc()).first()

            by_component.append({
                "component": operation,
                "count": count,
                "percentage": round((count / total_errors * 100) if total_errors > 0 else 0, 1),
                "error_types": error_types,
                "most_common_error": most_common[0] if most_common else None,
                "affected_agents": [a[0] for a in affected_agents if a[0]],
                "affected_conversations": affected_conversations
            })

        # By ecosystem
        ecosystem_results = error_query.filter(LogEntry.ecosystem_id.isnot(None)).with_entities(
            LogEntry.ecosystem_id,
            func.count(LogEntry.id).label('count')
        ).group_by(LogEntry.ecosystem_id).order_by(func.count(LogEntry.id).desc()).limit(10).all()

        ecosystem_ids = [e[0] for e in ecosystem_results]
        ecosystem_names = self._get_ecosystem_names(db, ecosystem_ids)

        by_ecosystem = []
        for eco_id, count in ecosystem_results:
            # Denominator must be all logs for the ecosystem in window, not
            # just errors — otherwise the rate is always 100%.
            eco_total = rate_query.filter(LogEntry.ecosystem_id == eco_id).count()
            eco_error_rate = (count / eco_total * 100) if eco_total > 0 else 0.0
            eco_critical = error_query.filter(
                LogEntry.ecosystem_id == eco_id,
                LogEntry.level >= 50
            ).count()

            top_cats = error_query.filter(LogEntry.ecosystem_id == eco_id).with_entities(
                LogEntry.error_type
            ).group_by(LogEntry.error_type).order_by(func.count(LogEntry.id).desc()).limit(3).all()

            by_ecosystem.append({
                "ecosystem_id": eco_id,
                "ecosystem_name": ecosystem_names.get(eco_id, "Unknown"),
                "error_count": count,
                "error_rate": round(eco_error_rate, 2),
                "critical_errors": eco_critical,
                "top_categories": [cat[0] for cat in top_cats if cat[0]]
            })

        # Pattern detection
        pattern_detection = {}
        if include_patterns:
            pattern_detection = self._detect_patterns(db, base_query, cutoff, include_traces)

        result = {
            "overview": {
                "total_errors": total_errors,
                "critical": critical,
                "errors": errors,
                "warnings": warnings,
                "error_rate_24h": round(current_error_rate, 2),
                "error_rate_7d": round(prev_error_rate, 2) if time_range == "24h" else None,
                "trend": trend,
                "trend_percentage": round(trend_percentage, 1)
            },
            "by_category": by_category,
            "by_severity": by_severity,
            "by_component": by_component,
            "by_ecosystem": by_ecosystem
        }

        if include_patterns:
            result["recurring_errors"] = pattern_detection.get("recurring_errors", [])
            result["error_cascades"] = pattern_detection.get("error_cascades", [])
            result["pattern_detection"] = pattern_detection

        return result

    def _analyze_performance(self, db, base_query, _cutoff: datetime) -> Dict[str, Any]:
        """Analyze performance metrics from logs."""
        from modules.models import LogEntry
        from sqlalchemy import func

        perf_query = base_query.filter(
            LogEntry.duration_ms.isnot(None),
            LogEntry.duration_ms > 0
        )

        perf_logs = perf_query.all()
        if not perf_logs:
            return {
                "overview": {
                    "avg_response_time_ms": 0.0,
                    "p50_response_time_ms": 0.0,
                    "p95_response_time_ms": 0.0,
                    "p99_response_time_ms": 0.0,
                    "max_response_time_ms": 0.0,
                    "slow_operations_count": 0,
                    "timeout_count": 0
                }
            }

        durations = [log.duration_ms for log in perf_logs if log.duration_ms is not None]
        durations.sort()

        avg = sum(durations) / len(durations)
        p50_idx = int(len(durations) * 0.5)
        p95_idx = int(len(durations) * 0.95)
        p99_idx = int(len(durations) * 0.99)

        slow_threshold = durations[p95_idx] if p95_idx < len(durations) else durations[-1]
        slow_count = len([d for d in durations if d > slow_threshold])

        timeout_threshold = 30000
        timeout_count = len([d for d in durations if d > timeout_threshold])

        # By operation
        operation_results = perf_query.filter(LogEntry.operation_name.isnot(None)).with_entities(
            LogEntry.operation_name,
            func.count(LogEntry.id).label('count'),
            func.avg(LogEntry.duration_ms).label('avg_duration'),
            func.max(LogEntry.duration_ms).label('max_duration')
        ).group_by(LogEntry.operation_name).order_by(func.avg(LogEntry.duration_ms).desc()).limit(10).all()

        by_operation = []
        for operation, count, avg_dur, max_dur in operation_results:
            op_durations = [log.duration_ms for log in perf_query.filter(
                LogEntry.operation_name == operation
            ).all() if log.duration_ms is not None]
            op_durations.sort()

            p95_idx_op = int(len(op_durations) * 0.95)
            p99_idx_op = int(len(op_durations) * 0.99)

            by_operation.append({
                "operation": operation,
                "count": count,
                "avg_duration_ms": round(avg_dur or 0, 2),
                "p95_duration_ms": round(op_durations[p95_idx_op] if p95_idx_op < len(op_durations) else 0, 2),
                "p99_duration_ms": round(op_durations[p99_idx_op] if p99_idx_op < len(op_durations) else 0, 2),
                "max_duration_ms": round(max_dur or 0, 2),
                "slow_count": len([d for d in op_durations if d > slow_threshold]),
                "trend": "stable"
            })

        # Slowest operations
        slowest = perf_query.order_by(LogEntry.duration_ms.desc()).limit(10).all()
        slowest_operations = [{
            "operation": log.operation_name,
            "duration_ms": round(log.duration_ms, 2),
            "timestamp": log.timestamp.isoformat(),
            "trace_id": log.trace_id,
            "context": {
                "ecosystem_id": log.ecosystem_id,
                "agent_id": log.agent_id,
                "conversation_id": log.conversation_id
            }
        } for log in slowest]

        return {
            "overview": {
                "avg_response_time_ms": round(avg, 2),
                "p50_response_time_ms": round(durations[p50_idx] if p50_idx < len(durations) else 0, 2),
                "p95_response_time_ms": round(durations[p95_idx] if p95_idx < len(durations) else 0, 2),
                "p99_response_time_ms": round(durations[p99_idx] if p99_idx < len(durations) else 0, 2),
                "max_response_time_ms": round(max(durations), 2),
                "slow_operations_count": slow_count,
                "timeout_count": timeout_count
            },
            "by_operation": by_operation,
            "slowest_operations": slowest_operations
        }

    def _detect_patterns(self, db, base_query, _cutoff: datetime, include_traces: bool) -> Dict[str, Any]:
        """Detect recurring errors and patterns."""
        from modules.models import LogEntry
        from sqlalchemy import func

        error_query = base_query.filter(LogEntry.level >= 40)

        # Recurring errors
        recurring = error_query.filter(LogEntry.message.isnot(None)).with_entities(
            LogEntry.message,
            func.count(LogEntry.id).label('count'),
            func.min(LogEntry.timestamp).label('first_seen'),
            func.max(LogEntry.timestamp).label('last_seen'),
            func.max(LogEntry.error_type).label('category'),
            func.max(LogEntry.severity).label('severity')
        ).group_by(LogEntry.message).having(func.count(LogEntry.id) > 1).order_by(
            func.count(LogEntry.id).desc()
        ).limit(10).all()

        recurring_errors = []
        for msg, count, first_seen, last_seen, category, severity in recurring:
            time_span = (last_seen - first_seen).total_seconds() / 60
            frequency = f"every {int(time_span / count)} minutes" if count > 1 and time_span > 0 else "multiple times"

            recurring_errors.append({
                "message_pattern": msg[:100],
                "count": count,
                "first_seen": first_seen.isoformat() if first_seen else None,
                "last_seen": last_seen.isoformat() if last_seen else None,
                "frequency": frequency,
                "category": category,
                "severity": severity,
                "likely_cause": None,
                "suggested_action": None
            })

        # Error cascades (if traces enabled)
        cascades = []
        if include_traces:
            trace_results = error_query.filter(LogEntry.trace_id.isnot(None)).with_entities(
                LogEntry.trace_id,
                func.count(LogEntry.id).label('error_count'),
                func.min(LogEntry.timestamp).label('start_time'),
                func.max(LogEntry.timestamp).label('end_time')
            ).group_by(LogEntry.trace_id).having(func.count(LogEntry.id) > 1).order_by(
                func.count(LogEntry.id).desc()
            ).limit(10).all()

            for trace_id, error_count, start_time, end_time in trace_results:
                duration_minutes = (end_time - start_time).total_seconds() / 60
                root_error = error_query.filter(
                    LogEntry.trace_id == trace_id
                ).order_by(LogEntry.timestamp.asc()).first()

                operations = error_query.filter(LogEntry.trace_id == trace_id).with_entities(
                    LogEntry.operation_name
                ).distinct().all()

                cascades.append({
                    "root_error": root_error.message[:200] if root_error else "Unknown",
                    "cascade_count": error_count,
                    "affected_operations": [op[0] for op in operations if op[0]],
                    "duration_minutes": round(duration_minutes, 2),
                    "trace_id": trace_id,
                    "impact": "high" if error_count > 5 else "medium"
                })

        return {
            "recurring_errors": recurring_errors,
            "error_cascades": cascades
        }

    def _analyze_component_health(self, db, base_query, _cutoff: datetime, total_query=None) -> Dict[str, Any]:
        """Analyze health of components (agents, tools, providers, ecosystems).

        ``base_query`` is severity-filtered; ``total_query`` is the unfiltered
        same-scope query used as the rate denominator for per-component rates.
        """
        from modules.models import LogEntry, Agent
        from sqlalchemy import func

        error_query = base_query.filter(LogEntry.level >= 40)
        rate_query = total_query if total_query is not None else base_query

        # Agents
        agent_results = error_query.filter(LogEntry.agent_id.isnot(None)).with_entities(
            LogEntry.agent_id,
            func.count(LogEntry.id).label('error_count')
        ).group_by(LogEntry.agent_id).order_by(func.count(LogEntry.id).desc()).limit(10).all()

        agent_ids = [a[0] for a in agent_results]
        agent_names = self._get_agent_names(db, agent_ids)

        agents_with_errors = len(agent_ids)
        total_agents = db.query(Agent).count()

        error_rate_by_agent = []
        for agent_id, error_count in agent_results:
            agent_total = rate_query.filter(LogEntry.agent_id == agent_id).count()
            agent_error_rate = (error_count / agent_total * 100) if agent_total > 0 else 0.0
            affected_conversations = error_query.filter(LogEntry.agent_id == agent_id).with_entities(
                LogEntry.conversation_id
            ).distinct().count()

            top_errors = error_query.filter(LogEntry.agent_id == agent_id).with_entities(
                LogEntry.error_type
            ).group_by(LogEntry.error_type).order_by(func.count(LogEntry.id).desc()).limit(3).all()

            error_rate_by_agent.append({
                "agent_id": agent_id,
                "agent_name": agent_names.get(agent_id, "Unknown"),
                "error_count": error_count,
                "error_rate": round(agent_error_rate, 2),
                "top_errors": [e[0] for e in top_errors if e[0]],
                "conversations_affected": affected_conversations
            })

        # Tools
        tool_results = error_query.filter(LogEntry.tool_name.isnot(None)).with_entities(
            LogEntry.tool_name,
            func.count(LogEntry.id).label('failed_calls')
        ).group_by(LogEntry.tool_name).order_by(func.count(LogEntry.id).desc()).limit(10).all()

        total_tool_calls = rate_query.filter(LogEntry.tool_name.isnot(None)).count()

        tools_by_failure_rate = []
        for tool_name, failed_calls in tool_results:
            tool_total = rate_query.filter(LogEntry.tool_name == tool_name).count()
            failure_rate = (failed_calls / tool_total * 100) if tool_total > 0 else 0.0

            avg_duration = rate_query.filter(LogEntry.tool_name == tool_name).with_entities(
                func.avg(LogEntry.duration_ms)
            ).scalar()

            error_types = error_query.filter(LogEntry.tool_name == tool_name).with_entities(
                LogEntry.error_type
            ).distinct().all()

            tools_by_failure_rate.append({
                "tool_name": tool_name,
                "total_calls": tool_total,
                "failed_calls": failed_calls,
                "failure_rate": round(failure_rate, 2),
                "error_types": [et[0] for et in error_types if et[0]],
                "avg_duration_ms": round(avg_duration or 0, 2)
            })

        # Providers
        provider_results = error_query.filter(LogEntry.provider.isnot(None)).with_entities(
            LogEntry.provider,
            func.count(LogEntry.id).label('errors'),
            func.avg(LogEntry.duration_ms).label('avg_response_time')
        ).group_by(LogEntry.provider).all()

        llm_providers = []
        for provider, errors, avg_response in provider_results:
            provider_total = rate_query.filter(LogEntry.provider == provider).count()
            error_rate = (errors / provider_total * 100) if provider_total > 0 else 0.0

            rate_limit_errors = error_query.filter(
                LogEntry.provider == provider,
                LogEntry.error_type == "rate_limit_error"
            ).count()

            timeout_errors = error_query.filter(
                LogEntry.provider == provider,
                LogEntry.error_type == "timeout_error"
            ).count()

            llm_providers.append({
                "provider": provider,
                "total_calls": provider_total,
                "errors": errors,
                "error_rate": round(error_rate, 2),
                "avg_response_time_ms": round(avg_response or 0, 2),
                "rate_limit_errors": rate_limit_errors,
                "timeout_errors": timeout_errors
            })

        return {
            "agents": {
                "total_agents": total_agents,
                "agents_with_errors": agents_with_errors,
                "error_rate_by_agent": error_rate_by_agent
            },
            "tools": {
                "total_tool_calls": total_tool_calls,
                "failed_tool_calls": sum([t[1] for t in tool_results]),
                "failure_rate": round((sum([t[1] for t in tool_results]) / total_tool_calls * 100) if total_tool_calls > 0 else 0, 2),
                "tools_by_failure_rate": tools_by_failure_rate
            },
            "providers": {
                "llm_providers": llm_providers
            }
        }

    def _generate_actionable_insights(
        self, error_analysis: Dict, performance_analysis: Dict,
        error_rate: float, critical_count: int
    ) -> Dict[str, Any]:
        """Generate prioritized actionable insights."""
        immediate_actions = []
        short_term_recommendations = []

        # Critical errors
        if critical_count > 0:
            immediate_actions.append({
                "priority": "critical",
                "action": f"Investigate {critical_count} critical error(s)",
                "reason": f"{critical_count} critical errors detected requiring immediate attention",
                "affected_components": [],
                "suggested_steps": [
                    "Review recent critical issues section",
                    "Check error cascades for root causes",
                    "Review affected components"
                ],
                "related_errors": []
            })

        # High error rate
        if error_rate > 5.0:
            immediate_actions.append({
                "priority": "high",
                "action": "Investigate elevated error rate",
                "reason": f"Error rate is {error_rate:.1f}% (above 5% threshold)",
                "affected_components": [],
                "suggested_steps": [
                    "Review error analysis by category",
                    "Check for recurring errors",
                    "Review component health"
                ],
                "related_errors": []
            })

        # Recurring errors
        recurring = error_analysis.get("recurring_errors", []) if isinstance(error_analysis, dict) else []
        if recurring:
            top_recurring = recurring[0] if recurring else None
            if top_recurring and top_recurring.get("count", 0) > 5:
                short_term_recommendations.append({
                    "priority": "high",
                    "recommendation": f"Address recurring error: {top_recurring.get('message_pattern', 'Unknown')[:50]}",
                    "reason": f"Error occurred {top_recurring.get('count')} times",
                    "impact": "Affects system stability",
                    "suggested_steps": [
                        "Review error pattern",
                        "Check root cause",
                        "Implement fix or workaround"
                    ]
                })

        # Performance issues
        if performance_analysis and isinstance(performance_analysis, dict):
            perf_overview = performance_analysis.get("overview", {})
            if perf_overview.get("avg_response_time_ms", 0) > 1000:
                short_term_recommendations.append({
                    "priority": "medium",
                    "recommendation": "Investigate performance degradation",
                    "reason": f"Average response time is {perf_overview.get('avg_response_time_ms'):.0f}ms",
                    "impact": "User experience degradation",
                    "suggested_steps": [
                        "Review slowest operations",
                        "Check for bottlenecks",
                        "Optimize slow queries/operations"
                    ]
                })

        return {
            "immediate_actions": immediate_actions,
            "short_term_recommendations": short_term_recommendations,
            "monitoring_suggestions": [],
            "trends_to_watch": []
        }

    def _get_recent_critical_issues(self, _db, base_query, limit: int = 10) -> List[Dict]:
        """Get recent critical issues."""
        from modules.models import LogEntry

        critical = base_query.filter(LogEntry.level >= 50).order_by(
            LogEntry.timestamp.desc()
        ).limit(limit).all()

        issues = []
        for log in critical:
            related = []
            if log.trace_id:
                related_logs = base_query.filter(
                    LogEntry.trace_id == log.trace_id,
                    LogEntry.id != log.id
                ).order_by(LogEntry.timestamp.asc()).limit(5).all()

                related = [{
                    "timestamp": rl.timestamp.isoformat(),
                    "message": rl.message[:200],
                    "trace_id": rl.trace_id,
                    "span_id": rl.span_id
                } for rl in related_logs]

            issues.append({
                "timestamp": log.timestamp.isoformat(),
                "severity": log.severity or "critical",
                "category": log.error_type,
                "message": log.message[:200],
                "ecosystem_id": log.ecosystem_id,
                "trace_id": log.trace_id,
                "operation": log.operation_name,
                "impact": {
                    "affected_operations": 1 + len(related),
                    "affected_conversations": 0,
                    "affected_users": 0,
                    "duration_minutes": 0
                },
                "related_errors": related,
                "resolution_status": "unresolved",
                "requires_investigation": True
            })

        return issues

    def _analyze_time_trends(self, _db, base_query, _cutoff: datetime, time_range: str) -> Dict[str, Any]:
        """Analyze time-based trends."""
        from modules.models import LogEntry
        from sqlalchemy import func, extract, case
        from sqlalchemy.sql import func as sql_func

        # Determine granularity
        if time_range in ["1h", "6h", "24h"]:
            granularity = "hour"
        else:
            granularity = "day"

        if granularity == "hour":
            trend_query = base_query.with_entities(
                extract('hour', LogEntry.timestamp).label('hour'),
                func.count(LogEntry.id).label('total'),
                func.sum(case((LogEntry.level >= 40, 1), else_=0)).label('errors')
            ).group_by(extract('hour', LogEntry.timestamp)).order_by(extract('hour', LogEntry.timestamp)).all()

            time_periods = []
            for hour, total, errors in trend_query:
                error_rate = (errors / total * 100) if total > 0 else 0.0
                time_periods.append({
                    "period": f"{int(hour):02d}:00-{int(hour)+1:02d}:00",
                    "error_rate": round(error_rate, 2),
                    "log_count": total
                })
        else:
            trend_query = base_query.with_entities(
                sql_func.date(LogEntry.timestamp).label('date'),
                func.count(LogEntry.id).label('total'),
                func.sum(case((LogEntry.level >= 40, 1), else_=0)).label('errors')
            ).group_by(sql_func.date(LogEntry.timestamp)).order_by(sql_func.date(LogEntry.timestamp)).all()

            time_periods = []
            for date, total, errors in trend_query:
                error_rate = (errors / total * 100) if total > 0 else 0.0
                time_periods.append({
                    "period": date.strftime("%Y-%m-%d") if hasattr(date, 'strftime') else str(date),
                    "error_rate": round(error_rate, 2),
                    "log_count": total
                })

        peak_period = max(time_periods, key=lambda x: x["error_rate"]) if time_periods else None
        lowest_period = min(time_periods, key=lambda x: x["error_rate"]) if time_periods else None

        return {
            "granularity": granularity,
            "time_periods": time_periods,
            "trends": {
                "peak_error_period": peak_period["period"] if peak_period and isinstance(peak_period, dict) else None,
                "lowest_period": lowest_period["period"] if lowest_period and isinstance(lowest_period, dict) else None
            }
        }

    def _generate_markdown_from_stats(self, data: dict, export_type: str) -> str:
        """Generate markdown content from structured data."""
        lines = [
            f"# LaborForge {export_type.title()} Export",
            "",
            f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
            "",
            "---",
            "",
        ]

        if export_type == "summary":
            if "platform" in data:
                lines.append("## Platform Statistics")
                lines.append("")
                platform = data.get("platform", {})
                if isinstance(platform, dict):
                    for key, value in platform.items():
                        if isinstance(value, (str, int, float, bool)):
                            lines.append(f"- **{key}:** {value}")
                lines.append("")

            if "mcp_system" in data:
                lines.append("## MCP System")
                lines.append("")
                mcp = data.get("mcp_system", {})
                for key, value in mcp.items():
                    lines.append(f"- **{key}:** {value}")
                lines.append("")

        elif export_type == "integrity":
            if "summary" in data:
                summary = data.get("summary", {})
                counts = summary.get("counts", {})
                lines.append("## Integrity Summary")
                lines.append("")
                lines.append(f"- **Status:** {data.get('status', 'unknown').upper()}")
                lines.append(f"- **Pass:** {counts.get('pass', 0)}")
                lines.append(f"- **Warn:** {counts.get('warn', 0)}")
                lines.append(f"- **Fail:** {counts.get('fail', 0)}")
                lines.append("")

        lines.extend([
            "---",
            "",
            "*This export was generated by LaborForge Admin MCP Server.*",
        ])

        return "\n".join(lines)
