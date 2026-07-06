"""
Base Entity Report Renderer

Provides common functionality for entity-specific activity reports.
This base class is designed to be extended for different entity types:
- Ecosystem/Platform reports (timeline_activity_section.py)
- Agent reports (agent_activity_section.py)
- Future: ChatRoom reports, Social Post reports, etc.

Design Principles:
- DRY: Uses centralized data services (report_data_services.py)
- Extensible: Easy to add new entity types by subclassing
- Consistent: Same patterns for markdown generation and metrics extraction

Data services used:
- ToolDataService (modules/services/tool_data_service.py)
- ConversationDataService, CostDataService, MemoryDataService, etc.
  (modules/services/report_data_services.py)
"""

import logging
from abc import abstractmethod
from datetime import datetime
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from modules.services.report_sections.base import (
    SectionRenderer,
    SectionMetadata,
    SectionResult,
)

logger = logging.getLogger(__name__)


class EntityReportBase(SectionRenderer):
    """
    Base class for entity-specific activity reports.

    Provides:
    - Safe stat execution with transaction isolation
    - Common stat-gathering methods with entity filtering
    - Consistent markdown generation patterns
    - Extensible section definitions

    Subclasses should:
    1. Define `metadata` (SectionMetadata)
    2. Override `get_entity_filter()` to apply entity-specific filtering
    3. Override `get_sections()` to define which stats to gather
    4. Override `_render_markdown()` for custom markdown output
    """

    # Subclasses set this to identify the entity type
    entity_type: str = "generic"

    def _safe_get_stats(
        self,
        method_name: str,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        is_platform: bool,
        default: Dict[str, Any],
        entity_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Safely execute a stats method with error isolation and rollback."""
        try:
            with db.begin_nested():
                method = getattr(self, method_name)
                result = method(
                    db, ecosystem_id, period_start, period_end,
                    is_platform, entity_id
                )
                return result if result else default
        except Exception as e:
            logger.debug(f"Error in {method_name}: {e}")
            return default

    @abstractmethod
    def get_sections(self) -> List[tuple]:
        """
        Return list of (key, method_name, default_value) tuples.

        Each tuple defines a stat section to gather:
        - key: The key in the data["modules"] dict
        - method_name: Name of the method to call (must accept entity_id)
        - default_value: Default dict to use on error

        Example:
            return [
                ("conversations", "_get_conversation_stats", {"total": 0}),
                ("tool_calls", "_get_tool_stats", {"total_calls": 0}),
            ]
        """
        pass

    def get_entity_id(self, config: Dict[str, Any]) -> Optional[int]:
        """Extract entity ID from config. Override for entity-specific logic."""
        return config.get("entity_id")

    def get_entity_name(self, db: Session, entity_id: int) -> str:
        """Get human-readable name for the entity. Override in subclass."""
        return f"{self.entity_type.title()} {entity_id}"

    async def render(
        self,
        db: Session,
        ecosystem_id: int,
        period_start: datetime,
        period_end: datetime,
        config: Dict[str, Any],
    ) -> SectionResult:
        """Render the entity activity report."""

        is_platform_report = config.get("platform_scope", False)
        entity_id = self.get_entity_id(config)

        data = {
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "ecosystem_id": ecosystem_id if not is_platform_report else None,
            "entity_type": self.entity_type,
            "entity_id": entity_id,
            "modules": {},
        }

        # Add entity-specific info if we have an entity_id
        if entity_id:
            data["entity_name"] = self.get_entity_name(db, entity_id)

        # Execute each section with error isolation
        for key, method_name, default in self.get_sections():
            data["modules"][key] = self._safe_get_stats(
                method_name, db, ecosystem_id, period_start, period_end,
                is_platform_report, default, entity_id
            )

        # Calculate totals (subclass can override)
        data["totals"] = self._calculate_totals(data["modules"])

        # Generate markdown and metrics
        markdown = self._render_markdown(data, config)
        metrics = self.extract_metrics(data)

        return SectionResult(
            name=self.metadata.name,
            data=data,
            markdown=markdown,
            metrics=metrics,
        )

    def _calculate_totals(self, modules: Dict[str, Any]) -> Dict[str, Any]:
        """Calculate aggregate totals. Override in subclass for custom logic."""
        return {}

    @abstractmethod
    def _render_markdown(self, data: Dict[str, Any], config: Dict[str, Any]) -> str:
        """Generate markdown from data. Must be implemented by subclass."""
        pass

    def extract_metrics(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Extract key metrics for the summary."""
        return data.get("totals", {})

    # ========================================================================
    # SHARED STAT METHODS
    # These can be used by any entity report with entity-aware filtering.
    # Each method accepts entity_id for entity-specific scoping.
    # ========================================================================

    def _get_conversation_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get conversation stats using ConversationDataService.

        Delegates to the centralized ConversationDataService to avoid query duplication.
        """
        from modules.services.report_data_services import ConversationDataService

        service = ConversationDataService(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=agent_id,
            period_start=period_start,
            period_end=period_end,
        )

        stats = service.get_stats()

        return {
            "total_conversations": stats["total_conversations"],
            "total_messages": stats["total_messages"],
            "user_messages": stats["user_messages"],
            "agent_messages": stats["agent_messages"],
            "unique_users": stats.get("unique_users", 0),
            "avg_messages_per_conversation": stats.get("avg_messages_per_conversation", 0),
            "by_type": stats.get("by_type", {}),
        }

    def _get_tool_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get MCP tool call stats using ToolDataService.

        Delegates to the centralized ToolDataService to avoid query duplication.
        The service handles ecosystem, agent, and time filtering.
        """
        from modules.services.tool_data_service import ToolDataService

        service = ToolDataService(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=agent_id,
            period_start=period_start,
            period_end=period_end,
        )

        # Get usage summary and leaderboard from the service
        usage = service.get_usage_summary()
        leaderboard = service.get_tool_usage_leaderboard(limit=15)

        return {
            "total_calls": usage["total_tool_calls"],
            "successful": usage["successful_calls"],
            "failed": usage["failed_calls"],
            "success_rate": usage["success_rate"],
            "avg_latency_ms": usage["average_latency_ms"],
            "latency_p95_ms": usage.get("latency_p95_ms", 0),
            "top_tools": [
                {
                    "name": t["tool_name"],
                    "count": t["call_count"],
                    "avg_duration_ms": t["average_latency_ms"],
                    "success_rate": t["success_rate"],
                }
                for t in leaderboard
            ],
        }

    def _get_cost_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get cost stats using CostDataService.

        Delegates to the centralized CostDataService to avoid query duplication.
        """
        from modules.services.report_data_services import CostDataService

        service = CostDataService(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=agent_id,
            period_start=period_start,
            period_end=period_end,
        )

        stats = service.get_stats()

        return {
            "total_cost_usd": stats["total_cost_usd"],
            "total_input_tokens": stats["total_input_tokens"],
            "total_output_tokens": stats["total_output_tokens"],
            "total_tokens": stats.get("total_tokens", 0),
            "total_requests": stats.get("total_requests", 0),
            "by_provider": stats["by_provider"],
            "by_model": stats.get("by_model", []),
        }

    def _get_memory_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get memory stats using MemoryDataService.

        Delegates to the centralized MemoryDataService to avoid query duplication.
        """
        from modules.services.report_data_services import MemoryDataService

        service = MemoryDataService(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=agent_id,
            period_start=period_start,
            period_end=period_end,
        )

        stats = service.get_stats()

        return {
            "total_created": stats["total_created"],
            "avg_importance": stats["avg_importance"],
            "never_accessed": stats.get("never_accessed", 0),
            "with_embeddings": stats.get("with_embeddings", 0),
            "by_type": stats["by_type"],
            "by_category": stats.get("by_category", {}),
        }

    def _get_workflow_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get workflow execution stats using WorkflowDataServiceExtended.

        Note: WorkflowExecution doesn't have agent_id, so agent filtering is not
        applied. This returns ecosystem-scoped workflow stats.
        """
        from modules.services.report_data_services import WorkflowDataServiceExtended

        service = WorkflowDataServiceExtended(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=None,  # WorkflowExecution doesn't support agent filtering
            period_start=period_start,
            period_end=period_end,
        )

        stats = service.get_stats()

        return {
            "total_executions": stats["total_executions"],
            "completed": stats["completed"],
            "failed": stats["failed"],
            "running": stats.get("running", 0),
            "success_rate": stats["success_rate"],
            "total_cost_usd": stats["total_cost_usd"],
            "avg_duration_ms": stats.get("avg_duration_ms", 0),
            "top_workflows": [
                {
                    "name": w["name"],
                    "count": w["count"],
                    "cost": w.get("total_cost", 0),
                    "avg_duration_ms": w.get("avg_duration_ms", 0),
                }
                for w in stats["top_workflows"]
            ],
        }

    def _get_error_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get error stats using ErrorLogDataService.

        Delegates to the centralized ErrorLogDataService to avoid query duplication.
        """
        from modules.services.report_data_services import ErrorLogDataService

        service = ErrorLogDataService(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=agent_id,
            period_start=period_start,
            period_end=period_end,
        )

        stats = service.get_stats()

        return {
            "total_errors": stats["total_errors"],
            "total_warnings": stats["total_warnings"],
            "top_errors": stats["top_errors"],
            "error_trend": stats.get("error_trend", []),
        }

    def _get_degradation_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get degradation stats using DegradationDataService.

        Delegates to the centralized DegradationDataService to avoid query duplication.
        """
        from modules.services.report_data_services import DegradationDataService

        service = DegradationDataService(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=agent_id,
            period_start=period_start,
            period_end=period_end,
        )

        stats = service.get_stats(scope="agent")

        return {
            "current_state": stats["current_state"],
            "total_events": stats["total_events"],
            "degradations": stats["degradations"],
            "recoveries": stats["recoveries"],
            "disabled_events": stats.get("disabled_events", 0),
            "recent_events": stats.get("recent_events", []),
        }

    def _get_skill_stats_for_agent(
        self, db: Session, ecosystem_id: int,
        period_start: datetime, period_end: datetime,
        is_platform: bool, agent_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Get skill execution stats using SkillDataService.

        Delegates to the centralized SkillDataService to avoid query duplication.
        """
        from modules.services.report_data_services import SkillDataService

        service = SkillDataService(
            db,
            ecosystem_id=None if is_platform else ecosystem_id,
            agent_id=agent_id,
            period_start=period_start,
            period_end=period_end,
        )

        stats = service.get_stats()

        return {
            "total_executions": stats["total_executions"],
            "successful": stats["successful"],
            "failed": stats.get("failed", 0),
            "success_rate": stats["success_rate"],
            "top_skills": [
                {
                    "name": s["name"],
                    "count": s["count"],
                    "success_rate": s.get("success_rate", 0),
                }
                for s in stats["top_skills"]
            ],
        }
