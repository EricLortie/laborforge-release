"""
Workflow Data Service

Provides analytics and statistics for LangGraph workflows without modifying
workflow behavior or execution flow.

This service consolidates all workflow-related queries and metrics, eliminating
duplication between dashboard endpoints and agent tools.
"""

from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, desc, case
from datetime import datetime, timedelta, timezone

from modules.models import (
    LangGraphWorkflow,
    WorkflowVersion,
    WorkflowExecution,
    WorkflowNodeExecution,
    PromptGraph,
    PromptGraphExecution
)
from modules.cascading_config import CascadingConfigManager
from modules.services.database_aware_query_service import DatabaseAwareQueryService
from modules.log_handlers_utils import get_logger

logger = get_logger("workflow_data_service")


class WorkflowDataService:
    """
    Analytics service for LangGraph workflows and prompt graphs.
    
    Provides structured data for dashboards and reports without
    interfering with workflow execution.
    
    Usage:
        # Platform-level (all ecosystems)
        service = WorkflowDataService(db)
        stats = service.get_all_stats()
        
        # Ecosystem-level
        service = WorkflowDataService(db, ecosystem_id=5)
        stats = service.get_all_stats()
    """
    
    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize service.
        
        Args:
            db: Database session (system database)
            ecosystem_id: Optional ecosystem ID for scoped queries
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        # Pass db to avoid connection leaks in long-running processes
        self.config_manager = CascadingConfigManager(self.db)
        self.db_service = DatabaseAwareQueryService(db)
    
    def _get_session(self) -> Session:
        """Get the appropriate database session (system or ecosystem-specific)."""
        if self.ecosystem_id:
            return self.db_service.get_ecosystem_session(self.ecosystem_id)
        return self.db
    
    def _filter_by_ecosystem(self, query, model):
        """Apply ecosystem filter to query if ecosystem_id is set."""
        if self.ecosystem_id:
            # WorkflowVersion has no ecosystem_id; WorkflowExecution is attributed by execution.ecosystem_id.
            if model == WorkflowVersion:
                return query.join(LangGraphWorkflow, WorkflowVersion.workflow_id == LangGraphWorkflow.id).filter(
                    LangGraphWorkflow.ecosystem_id == self.ecosystem_id
                )
            elif model == WorkflowExecution:
                return query.filter(WorkflowExecution.ecosystem_id == self.ecosystem_id)
            elif model == WorkflowNodeExecution:
                # WorkflowNodeExecution -> WorkflowExecution (attribute by execution.ecosystem_id)
                from sqlalchemy.orm import aliased
                execution_alias = aliased(WorkflowExecution)
                return query.join(
                    execution_alias, WorkflowNodeExecution.execution_id == execution_alias.id
                ).filter(
                    execution_alias.ecosystem_id == self.ecosystem_id
                )
            return query.filter(model.ecosystem_id == self.ecosystem_id)
        return query
    
    def _filter_by_time_range(self, query, model, time_range: str = "7d", timestamp_field: str = "created_at"):
        """Apply time range filter to query."""
        time_map = {
            "1d": timedelta(days=1),
            "7d": timedelta(days=7),
            "30d": timedelta(days=30),
            "90d": timedelta(days=90)
        }
        
        if time_range not in time_map:
            time_range = "7d"
        
        cutoff = datetime.now(timezone.utc) - time_map[time_range]
        
        # Use the specified timestamp field
        timestamp_col = getattr(model, timestamp_field)
        return query.filter(timestamp_col >= cutoff)
    
    def get_workflow_overview(self) -> Dict[str, Any]:
        """
        Get high-level workflow statistics.
        
        Returns:
            Dictionary with workflow counts and status
        """
        session = self._get_session()
        
        # Get workflow definitions
        workflow_query = session.query(LangGraphWorkflow)
        workflow_query = self._filter_by_ecosystem(workflow_query, LangGraphWorkflow)
        
        total_workflows = workflow_query.count()
        active_workflows = workflow_query.filter(LangGraphWorkflow.is_active == True).count()
        
        # Get workflow versions
        version_query = session.query(WorkflowVersion)
        version_query = self._filter_by_ecosystem(version_query, WorkflowVersion)
        total_versions = version_query.count()
        
        return {
            "total_workflows": total_workflows,
            "active_workflows": active_workflows,
            "inactive_workflows": total_workflows - active_workflows,
            "total_versions": total_versions,
            "avg_versions_per_workflow": total_versions / total_workflows if total_workflows > 0 else 0
        }
    
    def get_execution_summary(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get workflow execution statistics.
        
        Args:
            time_range: Time range for statistics (1d, 7d, 30d, 90d)
        
        Returns:
            Dictionary with execution counts, success rates, durations
        """
        session = self._get_session()
        
        # Get executions - WorkflowExecution uses started_at
        exec_query = session.query(WorkflowExecution)
        exec_query = self._filter_by_ecosystem(exec_query, WorkflowExecution)
        exec_query = self._filter_by_time_range(exec_query, WorkflowExecution, time_range, "started_at")
        
        total_executions = exec_query.count()
        
        # Count by status
        completed = exec_query.filter(WorkflowExecution.status == "completed").count()
        failed = exec_query.filter(WorkflowExecution.status == "failed").count()
        running = exec_query.filter(WorkflowExecution.status == "running").count()
        pending = exec_query.filter(WorkflowExecution.status == "pending").count()
        cancelled = exec_query.filter(WorkflowExecution.status == "cancelled").count()
        
        # Calculate success rate
        finished = completed + failed
        success_rate = (completed / finished * 100) if finished > 0 else 0
        
        # Average duration (for completed executions) - WorkflowExecution uses duration_ms
        avg_duration = session.query(func.avg(WorkflowExecution.duration_ms)).filter(
            WorkflowExecution.status == "completed",
            WorkflowExecution.duration_ms.isnot(None)
        )
        avg_duration = self._filter_by_ecosystem(avg_duration, WorkflowExecution)
        avg_duration = self._filter_by_time_range(avg_duration, WorkflowExecution, time_range, "started_at")
        avg_duration_result = avg_duration.scalar() or 0
        
        # Total cost - sum from WorkflowExecution.total_cost_usd
        total_cost_query = session.query(func.sum(WorkflowExecution.total_cost_usd))
        total_cost_query = self._filter_by_ecosystem(total_cost_query, WorkflowExecution)
        total_cost_query = self._filter_by_time_range(total_cost_query, WorkflowExecution, time_range, "started_at")
        total_cost_result = total_cost_query.scalar() or 0.0
        
        return {
            "total_executions": total_executions,
            "completed": completed,
            "failed": failed,
            "running": running,
            "pending": pending,
            "cancelled": cancelled,
            "success_rate": round(success_rate, 2),
            "average_duration_ms": round(avg_duration_result, 2),
            "total_cost": float(total_cost_result),
            "time_range": time_range
        }
    
    def get_node_execution_stats(self, time_range: str = "7d", limit: int = 20) -> List[Dict[str, Any]]:
        """
        Get node-level execution statistics.
        
        Args:
            time_range: Time range for statistics
            limit: Maximum number of node types to return
        
        Returns:
            List of node statistics ordered by execution count
        """
        session = self._get_session()
        
        # Get node executions - WorkflowNodeExecution uses node_label, not node_name
        node_query = session.query(
            WorkflowNodeExecution.node_label,
            WorkflowNodeExecution.node_type,
            func.count(WorkflowNodeExecution.id).label("execution_count"),
            func.sum(case((WorkflowNodeExecution.status == "completed", 1), else_=0)).label("completed_count"),
            func.sum(case((WorkflowNodeExecution.status == "failed", 1), else_=0)).label("failed_count"),
            func.avg(WorkflowNodeExecution.duration_ms).label("avg_duration"),
            func.sum(0).label("total_cost")  # WorkflowNodeExecution doesn't have cost field
        )
        
        node_query = self._filter_by_ecosystem(node_query, WorkflowNodeExecution)
        # WorkflowNodeExecution uses started_at instead of created_at
        node_query = self._filter_by_time_range(node_query, WorkflowNodeExecution, time_range, "started_at")
        
        node_query = node_query.group_by(
            WorkflowNodeExecution.node_label,
            WorkflowNodeExecution.node_type
        ).order_by(desc("execution_count")).limit(limit)
        
        results = []
        for row in node_query.all():
            finished = row.completed_count + row.failed_count
            success_rate = (row.completed_count / finished * 100) if finished > 0 else 0
            
            results.append({
                "node_name": row.node_label,  # Using node_label from query
                "node_type": row.node_type,
                "execution_count": row.execution_count,
                "completed_count": row.completed_count,
                "failed_count": row.failed_count,
                "success_rate": round(success_rate, 2),
                "average_duration_ms": round(float(row.avg_duration or 0), 2),
                "total_cost": float(row.total_cost or 0)
            })
        
        return results
    
    def get_workflow_leaderboard(self, time_range: str = "7d", limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get most executed workflows.
        
        Args:
            time_range: Time range for statistics
            limit: Maximum number of workflows to return
        
        Returns:
            List of workflow statistics ordered by execution count
        """
        session = self._get_session()
        
        # Join workflows with executions
        workflow_stats = session.query(
            LangGraphWorkflow.id,
            LangGraphWorkflow.name,
            LangGraphWorkflow.description,
            func.count(WorkflowExecution.id).label("execution_count"),
            func.sum(case((WorkflowExecution.status == "completed", 1), else_=0)).label("completed_count"),
            func.sum(case((WorkflowExecution.status == "failed", 1), else_=0)).label("failed_count"),
            func.avg(WorkflowExecution.duration_ms).label("avg_duration"),
            func.sum(0).label("total_cost")  # WorkflowExecution doesn't have cost field
        ).join(
            WorkflowExecution,
            WorkflowExecution.workflow_id == LangGraphWorkflow.id
        )
        
        # Definitions are filtered by workflow.ecosystem_id; execution stats inside the join are filtered by execution.ecosystem_id.
        # Use execution attribution so “system workflows stored in admin” don’t inflate admin execution counts.
        workflow_stats = self._filter_by_ecosystem(workflow_stats, WorkflowExecution)
        workflow_stats = self._filter_by_time_range(workflow_stats, WorkflowExecution, time_range, "started_at")
        
        workflow_stats = workflow_stats.group_by(
            LangGraphWorkflow.id,
            LangGraphWorkflow.name,
            LangGraphWorkflow.description
        ).order_by(desc("execution_count")).limit(limit)
        
        results = []
        for row in workflow_stats.all():
            finished = row.completed_count + row.failed_count
            success_rate = (row.completed_count / finished * 100) if finished > 0 else 0
            
            results.append({
                "workflow_id": row.id,
                "workflow_name": row.name,
                "description": row.description,
                "execution_count": row.execution_count,
                "completed_count": row.completed_count,
                "failed_count": row.failed_count,
                "success_rate": round(success_rate, 2),
                "average_duration_ms": round(float(row.avg_duration or 0), 2),
                "total_cost": float(row.total_cost or 0)
            })
        
        return results
    
    def get_prompt_graph_stats(self, time_range: str = "7d") -> Dict[str, Any]:
        """
        Get prompt graph execution statistics.
        
        Args:
            time_range: Time range for statistics
        
        Returns:
            Dictionary with prompt graph statistics
        """
        session = self._get_session()
        
        # Get prompt graphs
        graph_query = session.query(PromptGraph)
        graph_query = self._filter_by_ecosystem(graph_query, PromptGraph)
        
        total_graphs = graph_query.count()
        
        # Get executions
        exec_query = session.query(PromptGraphExecution)
        exec_query = self._filter_by_ecosystem(exec_query, PromptGraphExecution)
        exec_query = self._filter_by_time_range(exec_query, PromptGraphExecution, time_range)
        
        total_executions = exec_query.count()
        
        # Count by status
        completed = exec_query.filter(PromptGraphExecution.status == "completed").count()
        failed = exec_query.filter(PromptGraphExecution.status == "failed").count()
        running = exec_query.filter(PromptGraphExecution.status == "running").count()
        
        # Calculate success rate
        finished = completed + failed
        success_rate = (completed / finished * 100) if finished > 0 else 0
        
        # Total tokens and cost - PromptGraphExecution has tokens_used
        total_tokens = session.query(func.sum(PromptGraphExecution.tokens_used))
        total_tokens = self._filter_by_ecosystem(total_tokens, PromptGraphExecution)
        total_tokens = self._filter_by_time_range(total_tokens, PromptGraphExecution, time_range)
        total_tokens_result = total_tokens.scalar() or 0
        
        # PromptGraphExecution has cost, not total_cost
        total_cost = session.query(func.sum(PromptGraphExecution.cost))
        total_cost = self._filter_by_ecosystem(total_cost, PromptGraphExecution)
        total_cost = self._filter_by_time_range(total_cost, PromptGraphExecution, time_range)
        total_cost_result = total_cost.scalar() or 0
        
        return {
            "total_graphs": total_graphs,
            "total_executions": total_executions,
            "completed": completed,
            "failed": failed,
            "running": running,
            "success_rate": round(success_rate, 2),
            "total_tokens": int(total_tokens_result),
            "total_cost": float(total_cost_result),
            "time_range": time_range
        }
    
    def get_all_stats(
        self,
        time_range: str = "7d",
        include_node_stats: bool = True,
        include_leaderboard: bool = True,
        include_prompt_graphs: bool = True,
        node_limit: int = 20,
        workflow_limit: int = 10
    ) -> Dict[str, Any]:
        """
        Get comprehensive workflow statistics (all data in one call).
        
        This is the primary method for getting all workflow data at once.
        Used by dashboard endpoints and comprehensive agent tools.
        
        Args:
            time_range: Time range for statistics (1d, 7d, 30d, 90d)
            include_node_stats: Include node-level statistics
            include_leaderboard: Include workflow leaderboard
            include_prompt_graphs: Include prompt graph statistics
            node_limit: Max nodes in node stats
            workflow_limit: Max workflows in leaderboard
        
        Returns:
            Comprehensive dictionary with all workflow statistics
        """
        stats = {
            "overview": self.get_workflow_overview(),
            "execution_summary": self.get_execution_summary(time_range),
            "ecosystem_id": self.ecosystem_id,
            "time_range": time_range,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
        
        if include_node_stats:
            stats["node_stats"] = self.get_node_execution_stats(time_range, node_limit)
        
        if include_leaderboard:
            stats["workflow_leaderboard"] = self.get_workflow_leaderboard(time_range, workflow_limit)
        
        if include_prompt_graphs:
            stats["prompt_graphs"] = self.get_prompt_graph_stats(time_range)
        
        return stats

