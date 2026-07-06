"""
Workflow Metrics Aggregation Service

Aggregates workflow execution metrics into periodic snapshots for
trend analysis, performance monitoring, and capacity planning.
"""
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple
from decimal import Decimal

from sqlalchemy import func, case, and_, or_
from sqlalchemy.orm import Session

from modules.models import (
    WorkflowExecution,
    WorkflowNodeExecution,
    WorkflowMetricsSnapshot,
    LangGraphWorkflow,
    Ecosystem,
)

logger = logging.getLogger(__name__)


class WorkflowMetricsService:
    """
    Service for aggregating and querying workflow metrics.

    Provides methods to:
    - Create periodic metrics snapshots (hourly/daily/weekly)
    - Query aggregated metrics with trend analysis
    - Identify performance anomalies
    - Generate workflow health reports
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        """
        Initialize the workflow metrics service.

        Args:
            db: Database session
            ecosystem_id: Optional ecosystem filter (None = all ecosystems)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id

    def create_snapshot(
        self,
        period_type: str = "hourly",
        period_start: Optional[datetime] = None,
        period_end: Optional[datetime] = None,
        workflow_id: Optional[int] = None,
    ) -> List[WorkflowMetricsSnapshot]:
        """
        Create metrics snapshots for the specified period.

        Args:
            period_type: "hourly", "daily", or "weekly"
            period_start: Start of aggregation period (defaults to last complete period)
            period_end: End of aggregation period
            workflow_id: Optional specific workflow (None = all workflows)

        Returns:
            List of created WorkflowMetricsSnapshot records
        """
        now = datetime.now(timezone.utc)

        # Calculate period boundaries if not provided
        if period_start is None or period_end is None:
            period_start, period_end = self._calculate_period_boundaries(period_type, now)

        logger.info(
            f"Creating {period_type} workflow metrics snapshot: "
            f"{period_start.isoformat()} to {period_end.isoformat()}"
        )

        snapshots = []

        # Get ecosystems to process
        ecosystem_ids = self._get_ecosystems_to_process()

        for eco_id in ecosystem_ids:
            # Get workflows to process
            workflow_ids = self._get_workflows_to_process(eco_id, workflow_id)

            for wf_id in workflow_ids:
                snapshot = self._create_workflow_snapshot(
                    ecosystem_id=eco_id,
                    workflow_id=wf_id,
                    period_type=period_type,
                    period_start=period_start,
                    period_end=period_end,
                )
                if snapshot:
                    snapshots.append(snapshot)

            # Also create ecosystem-level aggregate (workflow_id=None)
            if workflow_id is None:
                eco_snapshot = self._create_workflow_snapshot(
                    ecosystem_id=eco_id,
                    workflow_id=None,
                    period_type=period_type,
                    period_start=period_start,
                    period_end=period_end,
                )
                if eco_snapshot:
                    snapshots.append(eco_snapshot)

        self.db.commit()
        logger.info(f"Created {len(snapshots)} workflow metrics snapshots")

        return snapshots

    def _calculate_period_boundaries(
        self,
        period_type: str,
        reference_time: datetime
    ) -> Tuple[datetime, datetime]:
        """Calculate the start and end of the last complete period."""
        if period_type == "hourly":
            # Last complete hour
            period_end = reference_time.replace(minute=0, second=0, microsecond=0)
            period_start = period_end - timedelta(hours=1)
        elif period_type == "daily":
            # Last complete day
            period_end = reference_time.replace(hour=0, minute=0, second=0, microsecond=0)
            period_start = period_end - timedelta(days=1)
        elif period_type == "weekly":
            # Last complete week (Monday to Sunday)
            days_since_monday = reference_time.weekday()
            period_end = (reference_time - timedelta(days=days_since_monday)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            period_start = period_end - timedelta(weeks=1)
        else:
            raise ValueError(f"Invalid period_type: {period_type}")

        return period_start, period_end

    def _get_ecosystems_to_process(self) -> List[int]:
        """Get list of ecosystem IDs to process."""
        if self.ecosystem_id:
            return [self.ecosystem_id]

        # Get all active ecosystems
        ecosystems = self.db.query(Ecosystem.id).filter(
            Ecosystem.is_active == True
        ).all()
        return [e.id for e in ecosystems]

    def _get_workflows_to_process(
        self,
        ecosystem_id: int,
        workflow_id: Optional[int]
    ) -> List[int]:
        """Get list of workflow IDs to process for an ecosystem."""
        if workflow_id:
            return [workflow_id]

        # Get all workflows in ecosystem
        workflows = self.db.query(LangGraphWorkflow.id).filter(
            LangGraphWorkflow.ecosystem_id == ecosystem_id
        ).all()
        return [w.id for w in workflows]

    def _create_workflow_snapshot(
        self,
        ecosystem_id: int,
        workflow_id: Optional[int],
        period_type: str,
        period_start: datetime,
        period_end: datetime,
    ) -> Optional[WorkflowMetricsSnapshot]:
        """Create a single metrics snapshot for a workflow or ecosystem."""
        # Build base query
        query = self.db.query(WorkflowExecution).filter(
            WorkflowExecution.started_at >= period_start,
            WorkflowExecution.started_at < period_end,
        )

        if ecosystem_id:
            query = query.filter(WorkflowExecution.ecosystem_id == ecosystem_id)

        if workflow_id:
            query = query.filter(WorkflowExecution.workflow_id == workflow_id)

        executions = query.all()

        if not executions:
            return None  # No data for this period

        # Calculate metrics
        total = len(executions)
        successful = sum(1 for e in executions if e.status == "completed")
        failed = sum(1 for e in executions if e.status == "failed")
        cancelled = sum(1 for e in executions if e.status == "cancelled")

        # Duration metrics
        durations = [e.duration_ms for e in executions if e.duration_ms is not None]
        if durations:
            durations.sort()
            avg_duration = sum(durations) // len(durations)
            min_duration = min(durations)
            max_duration = max(durations)
            p50_duration = durations[len(durations) // 2]
            p95_idx = int(len(durations) * 0.95)
            p99_idx = int(len(durations) * 0.99)
            p95_duration = durations[min(p95_idx, len(durations) - 1)]
            p99_duration = durations[min(p99_idx, len(durations) - 1)]
        else:
            avg_duration = min_duration = max_duration = None
            p50_duration = p95_duration = p99_duration = None

        # Cost metrics
        total_cost = sum(
            Decimal(str(e.total_cost_usd or 0)) for e in executions
        )
        total_input_tokens = sum(e.total_input_tokens or 0 for e in executions)
        total_output_tokens = sum(e.total_output_tokens or 0 for e in executions)
        avg_cost = total_cost / total if total > 0 else Decimal(0)

        # Node metrics
        total_nodes = sum(e.nodes_executed or 0 for e in executions)
        avg_nodes = Decimal(str(total_nodes / total)) if total > 0 else None

        # Trigger breakdown
        trigger_breakdown = {}
        for e in executions:
            trigger = e.trigger_type or "unknown"
            trigger_breakdown[trigger] = trigger_breakdown.get(trigger, 0) + 1

        # Error breakdown
        error_breakdown = {}
        for e in executions:
            if e.status == "failed" and e.error_message:
                # Extract error type from message (first line or class name)
                error_type = e.error_message.split(":")[0].strip()[:50]
                error_breakdown[error_type] = error_breakdown.get(error_type, 0) + 1

        # Top slow nodes (from node executions)
        top_slow_nodes = self._get_top_slow_nodes(
            [e.id for e in executions],
            limit=5
        )

        # Calculate change percentages vs previous period
        prev_snapshot = self._get_previous_snapshot(
            ecosystem_id, workflow_id, period_type, period_start
        )

        execution_change = None
        cost_change = None
        duration_change = None

        if prev_snapshot:
            if prev_snapshot.total_executions > 0:
                execution_change = Decimal(str(
                    ((total - prev_snapshot.total_executions) / prev_snapshot.total_executions) * 100
                ))
            if prev_snapshot.total_cost_usd > 0:
                cost_change = Decimal(str(
                    ((float(total_cost) - float(prev_snapshot.total_cost_usd)) /
                     float(prev_snapshot.total_cost_usd)) * 100
                ))
            if prev_snapshot.avg_duration_ms and avg_duration:
                duration_change = Decimal(str(
                    ((avg_duration - prev_snapshot.avg_duration_ms) /
                     prev_snapshot.avg_duration_ms) * 100
                ))

        # Create snapshot
        snapshot = WorkflowMetricsSnapshot(
            ecosystem_id=ecosystem_id,
            workflow_id=workflow_id,
            snapshot_time=datetime.now(timezone.utc),
            period_type=period_type,
            period_start=period_start,
            period_end=period_end,
            total_executions=total,
            successful_executions=successful,
            failed_executions=failed,
            cancelled_executions=cancelled,
            avg_duration_ms=avg_duration,
            min_duration_ms=min_duration,
            max_duration_ms=max_duration,
            p50_duration_ms=p50_duration,
            p95_duration_ms=p95_duration,
            p99_duration_ms=p99_duration,
            total_cost_usd=total_cost,
            avg_cost_per_execution=avg_cost,
            total_input_tokens=total_input_tokens,
            total_output_tokens=total_output_tokens,
            total_nodes_executed=total_nodes,
            avg_nodes_per_execution=avg_nodes,
            trigger_breakdown=trigger_breakdown,
            error_breakdown=error_breakdown,
            top_slow_nodes=top_slow_nodes,
            execution_change_pct=execution_change,
            cost_change_pct=cost_change,
            duration_change_pct=duration_change,
        )

        self.db.add(snapshot)
        return snapshot

    def _get_top_slow_nodes(
        self,
        execution_ids: List[int],
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """Get the slowest node types from the given executions."""
        if not execution_ids:
            return []

        results = (
            self.db.query(
                WorkflowNodeExecution.node_type,
                func.avg(WorkflowNodeExecution.duration_ms).label("avg_duration"),
                func.count(WorkflowNodeExecution.id).label("count"),
            )
            .filter(WorkflowNodeExecution.execution_id.in_(execution_ids))
            .filter(WorkflowNodeExecution.duration_ms.isnot(None))
            .group_by(WorkflowNodeExecution.node_type)
            .order_by(func.avg(WorkflowNodeExecution.duration_ms).desc())
            .limit(limit)
            .all()
        )

        return [
            {
                "node_type": r.node_type,
                "avg_duration_ms": int(r.avg_duration) if r.avg_duration else 0,
                "execution_count": r.count,
            }
            for r in results
        ]

    def _get_previous_snapshot(
        self,
        ecosystem_id: int,
        workflow_id: Optional[int],
        period_type: str,
        current_period_start: datetime,
    ) -> Optional[WorkflowMetricsSnapshot]:
        """Get the snapshot from the previous period for comparison."""
        return (
            self.db.query(WorkflowMetricsSnapshot)
            .filter(
                WorkflowMetricsSnapshot.ecosystem_id == ecosystem_id,
                WorkflowMetricsSnapshot.workflow_id == workflow_id,
                WorkflowMetricsSnapshot.period_type == period_type,
                WorkflowMetricsSnapshot.period_end <= current_period_start,
            )
            .order_by(WorkflowMetricsSnapshot.period_end.desc())
            .first()
        )

    def get_trend_analysis(
        self,
        workflow_id: Optional[int] = None,
        period_type: str = "daily",
        periods: int = 30,
    ) -> Dict[str, Any]:
        """
        Get trend analysis for workflow metrics.

        Args:
            workflow_id: Optional specific workflow (None = ecosystem aggregate)
            period_type: "hourly", "daily", or "weekly"
            periods: Number of periods to analyze

        Returns:
            Dict with trend data and analysis
        """
        query = (
            self.db.query(WorkflowMetricsSnapshot)
            .filter(WorkflowMetricsSnapshot.period_type == period_type)
        )

        if self.ecosystem_id:
            query = query.filter(
                WorkflowMetricsSnapshot.ecosystem_id == self.ecosystem_id
            )

        if workflow_id:
            query = query.filter(WorkflowMetricsSnapshot.workflow_id == workflow_id)
        else:
            query = query.filter(WorkflowMetricsSnapshot.workflow_id.is_(None))

        snapshots = (
            query
            .order_by(WorkflowMetricsSnapshot.period_start.desc())
            .limit(periods)
            .all()
        )

        if not snapshots:
            return {
                "data_points": [],
                "summary": None,
                "trends": None,
            }

        # Reverse to chronological order
        snapshots = list(reversed(snapshots))

        # Build data points
        data_points = [
            {
                "period_start": s.period_start.isoformat(),
                "period_end": s.period_end.isoformat(),
                "total_executions": s.total_executions,
                "successful_executions": s.successful_executions,
                "failed_executions": s.failed_executions,
                "success_rate": (
                    s.successful_executions / s.total_executions * 100
                    if s.total_executions > 0 else 0
                ),
                "avg_duration_ms": s.avg_duration_ms,
                "p95_duration_ms": s.p95_duration_ms,
                "total_cost_usd": float(s.total_cost_usd),
                "avg_cost_per_execution": float(s.avg_cost_per_execution or 0),
            }
            for s in snapshots
        ]

        # Calculate summary
        total_executions = sum(s.total_executions for s in snapshots)
        total_successful = sum(s.successful_executions for s in snapshots)
        total_cost = sum(float(s.total_cost_usd) for s in snapshots)

        summary = {
            "total_executions": total_executions,
            "total_successful": total_successful,
            "total_failed": sum(s.failed_executions for s in snapshots),
            "overall_success_rate": (
                total_successful / total_executions * 100 if total_executions > 0 else 0
            ),
            "total_cost_usd": total_cost,
            "avg_cost_per_execution": (
                total_cost / total_executions if total_executions > 0 else 0
            ),
        }

        # Calculate trends (comparing first half to second half)
        mid = len(snapshots) // 2
        if mid > 0:
            first_half = snapshots[:mid]
            second_half = snapshots[mid:]

            first_executions = sum(s.total_executions for s in first_half)
            second_executions = sum(s.total_executions for s in second_half)

            first_cost = sum(float(s.total_cost_usd) for s in first_half)
            second_cost = sum(float(s.total_cost_usd) for s in second_half)

            first_success = sum(s.successful_executions for s in first_half)
            second_success = sum(s.successful_executions for s in second_half)

            trends = {
                "execution_trend": (
                    "increasing" if second_executions > first_executions * 1.1
                    else "decreasing" if second_executions < first_executions * 0.9
                    else "stable"
                ),
                "cost_trend": (
                    "increasing" if second_cost > first_cost * 1.1
                    else "decreasing" if second_cost < first_cost * 0.9
                    else "stable"
                ),
                "success_rate_trend": (
                    "improving" if second_success / max(second_executions, 1) >
                                   first_success / max(first_executions, 1) * 1.05
                    else "degrading" if second_success / max(second_executions, 1) <
                                        first_success / max(first_executions, 1) * 0.95
                    else "stable"
                ),
                "execution_change_pct": (
                    ((second_executions - first_executions) / first_executions * 100)
                    if first_executions > 0 else 0
                ),
                "cost_change_pct": (
                    ((second_cost - first_cost) / first_cost * 100)
                    if first_cost > 0 else 0
                ),
            }
        else:
            trends = None

        return {
            "data_points": data_points,
            "summary": summary,
            "trends": trends,
        }

    def get_workflow_health_report(
        self,
        workflow_id: int,
    ) -> Dict[str, Any]:
        """
        Generate a health report for a specific workflow.

        Args:
            workflow_id: Workflow to analyze

        Returns:
            Dict with health status, metrics, and recommendations
        """
        # Get recent snapshots
        recent = (
            self.db.query(WorkflowMetricsSnapshot)
            .filter(
                WorkflowMetricsSnapshot.workflow_id == workflow_id,
                WorkflowMetricsSnapshot.period_type == "daily",
            )
            .order_by(WorkflowMetricsSnapshot.period_start.desc())
            .limit(7)
            .all()
        )

        if not recent:
            return {
                "status": "unknown",
                "message": "No recent metrics data available",
                "recommendations": ["Run workflow to generate metrics"],
            }

        # Calculate health indicators
        latest = recent[0]
        success_rate = (
            latest.successful_executions / latest.total_executions * 100
            if latest.total_executions > 0 else 100
        )

        # Determine health status
        if success_rate >= 95:
            status = "healthy"
        elif success_rate >= 80:
            status = "warning"
        else:
            status = "critical"

        # Generate recommendations
        recommendations = []

        if success_rate < 95:
            recommendations.append(
                f"Success rate is {success_rate:.1f}% - investigate recent failures"
            )

        if latest.error_breakdown:
            top_error = max(latest.error_breakdown.items(), key=lambda x: x[1])
            recommendations.append(
                f"Most common error: {top_error[0]} ({top_error[1]} occurrences)"
            )

        if latest.p95_duration_ms and latest.p95_duration_ms > 60000:
            recommendations.append(
                f"P95 latency is high ({latest.p95_duration_ms}ms) - consider optimization"
            )

        if latest.top_slow_nodes:
            slowest = latest.top_slow_nodes[0]
            recommendations.append(
                f"Slowest node type: {slowest['node_type']} "
                f"(avg {slowest['avg_duration_ms']}ms)"
            )

        if latest.cost_change_pct and latest.cost_change_pct > 20:
            recommendations.append(
                f"Cost increased {latest.cost_change_pct:.1f}% vs previous period"
            )

        return {
            "status": status,
            "success_rate": success_rate,
            "latest_metrics": {
                "total_executions": latest.total_executions,
                "successful": latest.successful_executions,
                "failed": latest.failed_executions,
                "avg_duration_ms": latest.avg_duration_ms,
                "p95_duration_ms": latest.p95_duration_ms,
                "total_cost_usd": float(latest.total_cost_usd),
            },
            "error_breakdown": latest.error_breakdown,
            "top_slow_nodes": latest.top_slow_nodes,
            "recommendations": recommendations if recommendations else ["Workflow is performing well"],
        }
