"""
Workflow Execution Metrics and Monitoring

Provides comprehensive metrics collection for workflow execution:
- Execution duration tracking
- Node execution metrics
- Success/failure rates
- Performance monitoring
- Throughput tracking
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone, timedelta
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum

logger = logging.getLogger(__name__)


class MetricType(Enum):
    """Types of metrics collected."""
    COUNTER = "counter"
    GAUGE = "gauge"
    HISTOGRAM = "histogram"
    SUMMARY = "summary"


@dataclass
class ExecutionMetrics:
    """Metrics for a single workflow execution."""
    execution_id: int
    workflow_id: int
    workflow_name: str
    status: str
    duration_ms: int
    nodes_executed: int
    nodes_failed: int
    started_at: datetime
    completed_at: Optional[datetime] = None
    trigger_type: str = "manual"
    error_category: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "execution_id": self.execution_id,
            "workflow_id": self.workflow_id,
            "workflow_name": self.workflow_name,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "nodes_executed": self.nodes_executed,
            "nodes_failed": self.nodes_failed,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "trigger_type": self.trigger_type,
            "error_category": self.error_category
        }


@dataclass
class NodeMetrics:
    """Metrics for a single node execution."""
    node_id: str
    node_type: str
    execution_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    total_duration_ms: int = 0
    min_duration_ms: int = 0
    max_duration_ms: int = 0
    avg_duration_ms: float = 0.0
    
    def update(self, duration_ms: int, success: bool):
        """Update metrics with new execution."""
        self.execution_count += 1
        if success:
            self.success_count += 1
        else:
            self.failure_count += 1
        
        self.total_duration_ms += duration_ms
        
        if self.min_duration_ms == 0 or duration_ms < self.min_duration_ms:
            self.min_duration_ms = duration_ms
        
        if duration_ms > self.max_duration_ms:
            self.max_duration_ms = duration_ms
        
        self.avg_duration_ms = self.total_duration_ms / self.execution_count
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "node_id": self.node_id,
            "node_type": self.node_type,
            "execution_count": self.execution_count,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "success_rate": self.success_count / self.execution_count if self.execution_count > 0 else 0,
            "total_duration_ms": self.total_duration_ms,
            "min_duration_ms": self.min_duration_ms,
            "max_duration_ms": self.max_duration_ms,
            "avg_duration_ms": self.avg_duration_ms
        }


@dataclass
class WorkflowMetrics:
    """Aggregated metrics for a workflow."""
    workflow_id: int
    workflow_name: str
    execution_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    total_duration_ms: int = 0
    min_duration_ms: int = 0
    max_duration_ms: int = 0
    avg_duration_ms: float = 0.0
    node_metrics: Dict[str, NodeMetrics] = field(default_factory=dict)
    error_categories: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    trigger_types: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    
    def update(self, execution: ExecutionMetrics):
        """Update metrics with new execution."""
        self.execution_count += 1
        
        if execution.status == "completed":
            self.success_count += 1
        elif execution.status == "failed":
            self.failure_count += 1
            if execution.error_category:
                self.error_categories[execution.error_category] += 1
        
        self.total_duration_ms += execution.duration_ms
        
        if self.min_duration_ms == 0 or execution.duration_ms < self.min_duration_ms:
            self.min_duration_ms = execution.duration_ms
        
        if execution.duration_ms > self.max_duration_ms:
            self.max_duration_ms = execution.duration_ms
        
        self.avg_duration_ms = self.total_duration_ms / self.execution_count
        
        # Track trigger types
        self.trigger_types[execution.trigger_type] += 1
    
    def update_node(self, node_id: str, node_type: str, duration_ms: int, success: bool):
        """Update node-level metrics."""
        if node_id not in self.node_metrics:
            self.node_metrics[node_id] = NodeMetrics(node_id=node_id, node_type=node_type)
        
        self.node_metrics[node_id].update(duration_ms, success)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "workflow_id": self.workflow_id,
            "workflow_name": self.workflow_name,
            "execution_count": self.execution_count,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "success_rate": self.success_count / self.execution_count if self.execution_count > 0 else 0,
            "total_duration_ms": self.total_duration_ms,
            "min_duration_ms": self.min_duration_ms,
            "max_duration_ms": self.max_duration_ms,
            "avg_duration_ms": self.avg_duration_ms,
            "node_metrics": {node_id: metrics.to_dict() for node_id, metrics in self.node_metrics.items()},
            "error_categories": dict(self.error_categories),
            "trigger_types": dict(self.trigger_types)
        }


class MetricsCollector:
    """
    Collects and aggregates workflow execution metrics.
    
    Provides real-time and historical metrics for monitoring and analysis.
    """
    
    def __init__(self):
        """Initialize metrics collector."""
        self.workflow_metrics: Dict[int, WorkflowMetrics] = {}
        self.recent_executions: List[ExecutionMetrics] = []
        self.max_recent_executions = 1000
    
    def record_execution(self, execution_metrics: ExecutionMetrics):
        """
        Record execution metrics.
        
        Args:
            execution_metrics: Metrics for the execution
        """
        # Get or create workflow metrics
        if execution_metrics.workflow_id not in self.workflow_metrics:
            self.workflow_metrics[execution_metrics.workflow_id] = WorkflowMetrics(
                workflow_id=execution_metrics.workflow_id,
                workflow_name=execution_metrics.workflow_name
            )
        
        # Update workflow metrics
        self.workflow_metrics[execution_metrics.workflow_id].update(execution_metrics)
        
        # Store recent execution
        self.recent_executions.append(execution_metrics)
        
        # Trim if needed
        if len(self.recent_executions) > self.max_recent_executions:
            self.recent_executions = self.recent_executions[-self.max_recent_executions:]
        
        logger.debug(f"Recorded execution metrics for workflow {execution_metrics.workflow_id}")
    
    def record_node_execution(
        self,
        workflow_id: int,
        workflow_name: str,
        node_id: str,
        node_type: str,
        duration_ms: int,
        success: bool
    ):
        """
        Record node execution metrics.
        
        Args:
            workflow_id: ID of workflow
            workflow_name: Name of workflow
            node_id: ID of node
            node_type: Type of node
            duration_ms: Execution duration in milliseconds
            success: Whether execution succeeded
        """
        # Get or create workflow metrics
        if workflow_id not in self.workflow_metrics:
            self.workflow_metrics[workflow_id] = WorkflowMetrics(
                workflow_id=workflow_id,
                workflow_name=workflow_name
            )
        
        # Update node metrics
        self.workflow_metrics[workflow_id].update_node(node_id, node_type, duration_ms, success)
    
    def get_workflow_metrics(self, workflow_id: int) -> Optional[Dict[str, Any]]:
        """
        Get metrics for a specific workflow.
        
        Args:
            workflow_id: ID of workflow
            
        Returns:
            Dict with workflow metrics or None if not found
        """
        if workflow_id not in self.workflow_metrics:
            return None
        
        return self.workflow_metrics[workflow_id].to_dict()
    
    def get_all_workflow_metrics(self) -> List[Dict[str, Any]]:
        """
        Get metrics for all workflows.
        
        Returns:
            List of workflow metrics dicts
        """
        return [metrics.to_dict() for metrics in self.workflow_metrics.values()]
    
    def get_recent_executions(self, limit: int = 100) -> List[Dict[str, Any]]:
        """
        Get recent executions.
        
        Args:
            limit: Maximum number of executions to return
            
        Returns:
            List of execution metrics dicts
        """
        return [exec.to_dict() for exec in self.recent_executions[-limit:]]
    
    def get_system_metrics(self) -> Dict[str, Any]:
        """
        Get system-wide metrics.
        
        Returns:
            Dict with aggregated system metrics
        """
        total_executions = sum(wf.execution_count for wf in self.workflow_metrics.values())
        total_successes = sum(wf.success_count for wf in self.workflow_metrics.values())
        total_failures = sum(wf.failure_count for wf in self.workflow_metrics.values())
        
        # Calculate average durations
        avg_duration = 0
        if total_executions > 0:
            total_duration = sum(wf.total_duration_ms for wf in self.workflow_metrics.values())
            avg_duration = total_duration / total_executions
        
        # Aggregate error categories
        all_errors = defaultdict(int)
        for wf in self.workflow_metrics.values():
            for category, count in wf.error_categories.items():
                all_errors[category] += count
        
        # Aggregate trigger types
        all_triggers = defaultdict(int)
        for wf in self.workflow_metrics.values():
            for trigger, count in wf.trigger_types.items():
                all_triggers[trigger] += count
        
        return {
            "total_workflows": len(self.workflow_metrics),
            "total_executions": total_executions,
            "total_successes": total_successes,
            "total_failures": total_failures,
            "success_rate": total_successes / total_executions if total_executions > 0 else 0,
            "avg_duration_ms": avg_duration,
            "error_categories": dict(all_errors),
            "trigger_types": dict(all_triggers),
            "recent_executions_count": len(self.recent_executions)
        }
    
    def get_metrics_summary(
        self,
        workflow_id: Optional[int] = None,
        time_window: Optional[timedelta] = None
    ) -> Dict[str, Any]:
        """
        Get metrics summary with optional filtering.
        
        Args:
            workflow_id: Optional workflow ID to filter by
            time_window: Optional time window (e.g., last 24 hours)
            
        Returns:
            Dict with metrics summary
        """
        executions = self.recent_executions
        
        # Filter by workflow
        if workflow_id is not None:
            executions = [e for e in executions if e.workflow_id == workflow_id]
        
        # Filter by time window
        if time_window is not None:
            cutoff = datetime.now(timezone.utc) - time_window
            executions = [e for e in executions if e.started_at >= cutoff]
        
        if not executions:
            return {
                "execution_count": 0,
                "success_count": 0,
                "failure_count": 0,
                "success_rate": 0,
                "avg_duration_ms": 0
            }
        
        success_count = sum(1 for e in executions if e.status == "completed")
        failure_count = sum(1 for e in executions if e.status == "failed")
        total_duration = sum(e.duration_ms for e in executions)
        
        return {
            "execution_count": len(executions),
            "success_count": success_count,
            "failure_count": failure_count,
            "success_rate": success_count / len(executions),
            "avg_duration_ms": total_duration / len(executions),
            "min_duration_ms": min(e.duration_ms for e in executions),
            "max_duration_ms": max(e.duration_ms for e in executions)
        }
    
    def get_node_performance(self, node_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Get node performance metrics across all workflows.
        
        Args:
            node_type: Optional node type to filter by
            
        Returns:
            List of node metrics sorted by execution count
        """
        all_nodes = {}
        
        for wf_metrics in self.workflow_metrics.values():
            for node_id, node_metrics in wf_metrics.node_metrics.items():
                if node_type and node_metrics.node_type != node_type:
                    continue
                
                key = f"{node_metrics.node_type}:{node_id}"
                if key not in all_nodes:
                    all_nodes[key] = node_metrics.to_dict()
                else:
                    # Aggregate across workflows
                    all_nodes[key]["execution_count"] += node_metrics.execution_count
                    all_nodes[key]["success_count"] += node_metrics.success_count
                    all_nodes[key]["failure_count"] += node_metrics.failure_count
        
        # Sort by execution count
        sorted_nodes = sorted(
            all_nodes.values(),
            key=lambda x: x["execution_count"],
            reverse=True
        )
        
        return sorted_nodes
    
    def clear_metrics(self, workflow_id: Optional[int] = None):
        """
        Clear metrics.
        
        Args:
            workflow_id: Optional workflow ID to clear, or None to clear all
        """
        if workflow_id is not None:
            if workflow_id in self.workflow_metrics:
                del self.workflow_metrics[workflow_id]
            self.recent_executions = [
                e for e in self.recent_executions if e.workflow_id != workflow_id
            ]
        else:
            self.workflow_metrics.clear()
            self.recent_executions.clear()
        
        logger.info(f"Cleared metrics for workflow {workflow_id if workflow_id else 'all'}")


# Global metrics collector instance
_metrics_collector = MetricsCollector()


def get_metrics_collector() -> MetricsCollector:
    """Get global metrics collector instance."""
    return _metrics_collector


def record_execution_metrics(
    execution_id: int,
    workflow_id: int,
    workflow_name: str,
    status: str,
    duration_ms: int,
    nodes_executed: int,
    nodes_failed: int,
    started_at: datetime,
    completed_at: Optional[datetime] = None,
    trigger_type: str = "manual",
    error_category: Optional[str] = None
):
    """
    Convenience function to record execution metrics.
    
    Args:
        execution_id: Execution ID
        workflow_id: Workflow ID
        workflow_name: Workflow name
        status: Execution status
        duration_ms: Duration in milliseconds
        nodes_executed: Number of nodes executed
        nodes_failed: Number of nodes that failed
        started_at: Start time
        completed_at: Completion time
        trigger_type: Type of trigger
        error_category: Error category if failed
    """
    metrics = ExecutionMetrics(
        execution_id=execution_id,
        workflow_id=workflow_id,
        workflow_name=workflow_name,
        status=status,
        duration_ms=duration_ms,
        nodes_executed=nodes_executed,
        nodes_failed=nodes_failed,
        started_at=started_at,
        completed_at=completed_at,
        trigger_type=trigger_type,
        error_category=error_category
    )
    
    collector = get_metrics_collector()
    collector.record_execution(metrics)

