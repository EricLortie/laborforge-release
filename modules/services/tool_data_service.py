"""
Tool Data Service

Provides analytics and statistics for tool usage without modifying
tool behavior or execution flow.

This service consolidates all tool-related queries and metrics, eliminating
duplication between dashboard endpoints and agent tools.
"""

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, case
from datetime import datetime, timedelta, timezone

from modules.models import (
    MCPDiscoveredTool,
    MCPToolCallLog
)
from modules.log_handlers_utils import get_logger

logger = get_logger("tool_data_service")


class ToolDataService:
    """
    Tool Data Service - MCP Migration Complete

    This service now provides MCP-focused tool analytics and insights.
    Legacy tool registry and configuration analytics have been migrated to MCP-only approach.

    All methods return data based on MCPToolCallLog and MCPDiscoveredTool tables.

    Usage:
        # Platform-level (all ecosystems)
        service = ToolDataService(db)
        stats = service.get_all_stats()

        # Ecosystem-level
        service = ToolDataService(db, ecosystem_id=5)
        stats = service.get_all_stats()

        # Agent-level (for reports)
        service = ToolDataService(db, ecosystem_id=5, agent_id=10)
        stats = service.get_usage_summary()

        # With explicit period (for reports)
        service = ToolDataService(db, ecosystem_id=5, agent_id=10,
                                  period_start=start, period_end=end)
        stats = service.get_usage_summary()
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
    ):
        """
        Initialize service.

        Args:
            db: Database session (system database)
            ecosystem_id: Optional ecosystem ID for scoped queries
            agent_id: Optional agent ID for agent-scoped queries
            period_start: Optional explicit period start (overrides time_range)
            period_end: Optional explicit period end (overrides time_range)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.period_start = period_start
        self.period_end = period_end
    
    def _filter_by_ecosystem(self, query, model):
        """Apply ecosystem filter to query if ecosystem_id is set."""
        if self.ecosystem_id and hasattr(model, "ecosystem_id"):
            return query.filter(model.ecosystem_id == self.ecosystem_id)
        return query

    def _filter_by_agent(self, query, model):
        """Apply agent filter to query if agent_id is set."""
        if self.agent_id and hasattr(model, "agent_id"):
            return query.filter(model.agent_id == self.agent_id)
        return query

    def _filter_by_time_range(self, query, model, time_range: str = "7d", timestamp_field: str = "created_at"):
        """Apply time range filter to query.

        If period_start/period_end were set in constructor, uses those.
        Otherwise falls back to time_range string (1d, 7d, 30d, 90d).
        """
        timestamp_col = getattr(model, timestamp_field)

        # Use explicit period if set
        if self.period_start and self.period_end:
            return query.filter(
                timestamp_col >= self.period_start,
                timestamp_col <= self.period_end
            )

        # Fall back to time_range string
        time_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90)
        }

        if time_range not in time_map:
            time_range = "7d"

        cutoff = datetime.now(timezone.utc) - time_map[time_range]
        return query.filter(timestamp_col >= cutoff)
    
    def get_tool_overview(self) -> Dict[str, Any]:
        """
        Get high-level tool statistics.
        
        Returns:
            Dictionary with tool counts and configuration status
        """
        # MCP migration: tool registry is MCPDiscoveredTool; access control is via server instances.
        total_discovered = self.db.query(MCPDiscoveredTool).count()

        return {
            "total_tools_registered": total_discovered,
            "enabled_tools_registered": total_discovered,
            "disabled_tools_registered": 0,
            "mcp_tools_discovered": total_discovered,
            "total_available_tools": total_discovered
        }
    
    def get_usage_summary(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get tool usage statistics.

        Args:
            time_range: Time range for statistics (1d, 7d, 30d, 90d)
                       Ignored if period_start/period_end set in constructor.

        Returns:
            Dictionary with usage counts, success rates, latencies
        """
        # Get tool usage analytics from MCP tool call logs
        usage_query = self.db.query(MCPToolCallLog)
        usage_query = self._filter_by_ecosystem(usage_query, MCPToolCallLog)
        usage_query = self._filter_by_agent(usage_query, MCPToolCallLog)
        usage_query = self._filter_by_time_range(usage_query, MCPToolCallLog, time_range, "timestamp")
        
        total_calls = usage_query.count()
        
        # Count by status using MCP tool call logs
        successful = usage_query.filter(MCPToolCallLog.success == True).count()
        failed = usage_query.filter(MCPToolCallLog.success == False).count()

        # Calculate success rate
        success_rate = (successful / total_calls * 100) if total_calls > 0 else 0

        # Average latency (duration_ms)
        avg_latency = self.db.query(func.avg(MCPToolCallLog.duration_ms)).filter(
            MCPToolCallLog.duration_ms.isnot(None)
        )
        avg_latency = self._filter_by_ecosystem(avg_latency, MCPToolCallLog)
        avg_latency = self._filter_by_agent(avg_latency, MCPToolCallLog)
        avg_latency = self._filter_by_time_range(avg_latency, MCPToolCallLog, time_range, "timestamp")
        avg_latency_result = avg_latency.scalar() or 0

        # Latency percentiles using duration_ms
        latencies = self.db.query(MCPToolCallLog.duration_ms).filter(
            MCPToolCallLog.duration_ms.isnot(None)
        )
        latencies = self._filter_by_ecosystem(latencies, MCPToolCallLog)
        latencies = self._filter_by_agent(latencies, MCPToolCallLog)
        latencies = self._filter_by_time_range(latencies, MCPToolCallLog, time_range, "timestamp")
        latencies = latencies.order_by(MCPToolCallLog.duration_ms).all()
        
        latency_values = [l[0] for l in latencies if l[0] is not None]
        p50 = latency_values[len(latency_values) // 2] if latency_values else 0
        p95 = latency_values[int(len(latency_values) * 0.95)] if latency_values else 0
        p99 = latency_values[int(len(latency_values) * 0.99)] if latency_values else 0
        
        return {
            "total_tool_calls": total_calls,
            "successful_calls": successful,
            "failed_calls": failed,
            "success_rate": round(success_rate, 2),
            "average_latency_ms": round(avg_latency_result, 2),
            "latency_p50_ms": round(p50, 2),
            "latency_p95_ms": round(p95, 2),
            "latency_p99_ms": round(p99, 2),
            "time_range": time_range
        }
    
    def get_tool_usage_leaderboard(self, time_range: str = "7d", limit: int = 20) -> List[Dict[str, Any]]:
        """
        Get most used tools.
        
        Args:
            time_range: Time range for statistics
            limit: Maximum number of tools to return
        
        Returns:
            List of tool statistics ordered by usage count
        """
        tool_stats = self.db.query(
            MCPToolCallLog.tool_name.label("tool_name"),
            func.count(MCPToolCallLog.id).label("call_count"),
            func.sum(case((MCPToolCallLog.success == True, 1), else_=0)).label("successful_count"),
            func.sum(case((MCPToolCallLog.success == False, 1), else_=0)).label("failed_count"),
            func.avg(MCPToolCallLog.duration_ms).label("avg_latency"),
            func.max(MCPToolCallLog.duration_ms).label("max_latency"),
        )
        tool_stats = self._filter_by_ecosystem(tool_stats, MCPToolCallLog)
        tool_stats = self._filter_by_agent(tool_stats, MCPToolCallLog)
        tool_stats = self._filter_by_time_range(tool_stats, MCPToolCallLog, time_range, "timestamp")
        tool_stats = tool_stats.group_by(MCPToolCallLog.tool_name).order_by(desc("call_count")).limit(limit)
        
        results = []
        for row in tool_stats.all():
            success_rate = (row.successful_count / row.call_count * 100) if row.call_count > 0 else 0
            
            results.append({
                "tool_name": row.tool_name,
                "call_count": row.call_count,
                "successful_count": row.successful_count,
                "failed_count": row.failed_count,
                "success_rate": round(success_rate, 2),
                "average_latency_ms": round(float(row.avg_latency or 0), 2),
                "max_latency_ms": round(float(row.max_latency or 0), 2)
            })
        
        return results
    
    def get_tool_timeseries(
        self,
        time_range: str = "7d",
        granularity: str = "hourly",
        tool_name: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Get tool usage over time.
        
        Args:
            time_range: Time range for statistics
            granularity: "hourly" or "daily"
            tool_name: Optional filter for specific tool
        
        Returns:
            List of data points with timestamp and metrics
        """
        if granularity == "hourly":
            time_bucket = func.date_trunc('hour', MCPToolCallLog.timestamp)
        else:
            time_bucket = func.date_trunc('day', MCPToolCallLog.timestamp)

        timeseries = self.db.query(
            time_bucket.label("time_bucket"),
            func.count(MCPToolCallLog.id).label("call_count"),
            func.sum(case((MCPToolCallLog.success == True, 1), else_=0)).label("successful_count"),
            func.avg(MCPToolCallLog.duration_ms).label("avg_latency"),
        )
        timeseries = self._filter_by_ecosystem(timeseries, MCPToolCallLog)
        timeseries = self._filter_by_agent(timeseries, MCPToolCallLog)
        timeseries = self._filter_by_time_range(timeseries, MCPToolCallLog, time_range, "timestamp")
        if tool_name:
            timeseries = timeseries.filter(MCPToolCallLog.tool_name == tool_name)
        timeseries = timeseries.group_by("time_bucket").order_by("time_bucket")
        
        results = []
        for row in timeseries.all():
            success_rate = (row.successful_count / row.call_count * 100) if row.call_count > 0 else 0
            
            results.append({
                "timestamp": row.time_bucket.isoformat() if row.time_bucket else None,
                "call_count": row.call_count,
                "successful_count": row.successful_count,
                "success_rate": round(success_rate, 2),
                "average_latency_ms": round(float(row.avg_latency or 0), 2)
            })
        
        return results
    
    def get_agent_tool_usage(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get tool usage by agent.
        
        Args:
            limit: Maximum number of agents to return
        
        Returns:
            List of agent tool usage statistics
        """
        # Keep this ecosystem-scoped to avoid expensive platform-wide grouping.
        if not self.ecosystem_id:
            return []

        q = self.db.query(
            MCPToolCallLog.agent_id.label("agent_id"),
            func.count(MCPToolCallLog.id).label("total_tool_calls"),
            func.count(func.distinct(MCPToolCallLog.tool_name)).label("unique_tools_used"),
        )
        q = self._filter_by_ecosystem(q, MCPToolCallLog)
        q = q.group_by(MCPToolCallLog.agent_id).order_by(desc("total_tool_calls")).limit(limit)

        return [
            {
                "agent_id": row.agent_id,
                "total_tool_calls": int(row.total_tool_calls or 0),
                "unique_tools_used": int(row.unique_tools_used or 0),
            }
            for row in q.all()
        ]
    
    def get_tool_configuration(self) -> Dict[str, Any]:
        """
        Get tool configuration details for the ecosystem.
        
        Returns:
            Dictionary with tool configuration info
        """
        # MCP migration: tool configuration is not stored in legacy tables anymore.
        return {}
    
    def get_all_stats(
        self,
        time_range: str = "7d",
        include_leaderboard: bool = True,
        include_timeseries: bool = False,
        include_agent_usage: bool = False,
        include_configuration: bool = False,
        tool_limit: int = 20,
        agent_limit: int = 10,
        timeseries_granularity: str = "hourly"
    ) -> Dict[str, Any]:
        """
        Get comprehensive tool statistics (all data in one call).
        
        This is the primary method for getting all tool data at once.
        Used by dashboard endpoints and comprehensive agent tools.
        
        Args:
            time_range: Time range for statistics (1d, 7d, 30d, 90d)
            include_leaderboard: Include tool usage leaderboard
            include_timeseries: Include time-series data
            include_agent_usage: Include per-agent tool usage
            include_configuration: Include tool configuration details
            tool_limit: Max tools in leaderboard
            agent_limit: Max agents in agent usage
            timeseries_granularity: "hourly" or "daily"
        
        Returns:
            Comprehensive dictionary with all tool statistics
        """
        stats = {
            "overview": self.get_tool_overview(),
            "usage_summary": self.get_usage_summary(time_range),
            "ecosystem_id": self.ecosystem_id,
            "agent_id": self.agent_id,
            "time_range": time_range,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        if include_leaderboard:
            stats["tool_leaderboard"] = self.get_tool_usage_leaderboard(time_range, tool_limit)
        
        if include_timeseries:
            stats["timeseries"] = self.get_tool_timeseries(time_range, timeseries_granularity)
        
        if include_agent_usage:
            stats["agent_usage"] = self.get_agent_tool_usage(agent_limit)
        
        if include_configuration:
            stats["configuration"] = self.get_tool_configuration()
        
        return stats

