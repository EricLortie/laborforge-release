"""
Stack Diagnostics Service

Periodic diagnostic collection focused on stack health and debugging.
Captures temporal data - what happened in the observation window.

Key features:
- Runs every N minutes (configurable, default 15)
- Captures changes/events since last snapshot
- Outputs to predictable file location for remote debugging
- Available via MCP for Admin Agent

Output: logs/stack_diagnostics/
- diagnostic_YYYYMMDD_HHMMSS.json (timestamped snapshots)
- latest.json (symlink/copy of most recent)
- summary.json (rolling summary of last N snapshots)
"""

import json
import logging
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, asdict
from sqlalchemy import func, and_, desc
from sqlalchemy.orm import Session

from modules.mcp.constants import HEALTHY_STATUSES

logger = logging.getLogger(__name__)

# Output directory
DIAGNOSTICS_DIR = Path("logs/stack_diagnostics")
MAX_SNAPSHOTS = 96  # Keep ~24 hours at 15-min intervals
DEFAULT_WINDOW_MINUTES = 15


@dataclass
class DiagnosticSnapshot:
    """A single diagnostic snapshot."""
    timestamp: str
    window_minutes: int
    window_start: str

    # Counts
    counts: Dict[str, int]

    # Activity in window
    activity: Dict[str, Any]

    # Health indicators
    health: Dict[str, Any]

    # Issues detected
    issues: List[Dict[str, Any]]

    # Deltas from previous snapshot
    deltas: Dict[str, int]

    # Summary
    summary: Dict[str, Any]

    # Cost metrics (2026-03)
    cost_metrics: Optional[Dict[str, Any]] = None


def get_window_activity(db: Session, window_start: datetime) -> Dict[str, Any]:
    """Get activity that occurred in the observation window."""
    from modules.models import (
        Conversation, Message, Task, MCPToolCallLog, SocialPost,
        AgentMemory, WorkflowExecution, Summary
    )

    activity = {}

    # Conversations created in window
    new_conversations = db.query(func.count(Conversation.id)).filter(
        Conversation.created_at >= window_start
    ).scalar() or 0
    activity["new_conversations"] = new_conversations

    # Messages in window
    new_messages = db.query(func.count(Message.id)).filter(
        Message.created_at >= window_start
    ).scalar() or 0
    activity["new_messages"] = new_messages

    # Tool calls in window
    tool_calls = db.query(func.count(MCPToolCallLog.id)).filter(
        MCPToolCallLog.timestamp >= window_start
    ).scalar() or 0
    activity["tool_calls"] = tool_calls

    successful_tool_calls = db.query(func.count(MCPToolCallLog.id)).filter(
        MCPToolCallLog.timestamp >= window_start,
        MCPToolCallLog.success == True
    ).scalar() or 0
    activity["successful_tool_calls"] = successful_tool_calls

    failed_tool_calls = db.query(func.count(MCPToolCallLog.id)).filter(
        MCPToolCallLog.timestamp >= window_start,
        MCPToolCallLog.success == False
    ).scalar() or 0
    activity["failed_tool_calls"] = failed_tool_calls

    # Tool call success rate
    activity["tool_call_success_rate"] = (
        round(successful_tool_calls / tool_calls * 100, 1) if tool_calls > 0 else None
    )

    # Tasks in window
    tasks_started = db.query(func.count(Task.id)).filter(
        Task.created_at >= window_start
    ).scalar() or 0
    activity["tasks_started"] = tasks_started

    tasks_completed = db.query(func.count(Task.id)).filter(
        Task.updated_at >= window_start,
        Task.status == "completed"
    ).scalar() or 0
    activity["tasks_completed"] = tasks_completed

    tasks_failed = db.query(func.count(Task.id)).filter(
        Task.updated_at >= window_start,
        Task.status == "failed"
    ).scalar() or 0
    activity["tasks_failed"] = tasks_failed

    # Social posts in window
    new_posts = db.query(func.count(SocialPost.id)).filter(
        SocialPost.created_at >= window_start
    ).scalar() or 0
    activity["new_social_posts"] = new_posts

    # Memories created in window
    new_memories = db.query(func.count(AgentMemory.id)).filter(
        AgentMemory.created_at >= window_start
    ).scalar() or 0
    activity["new_memories"] = new_memories

    # Workflow executions in window
    workflow_runs = db.query(func.count(WorkflowExecution.id)).filter(
        WorkflowExecution.started_at >= window_start
    ).scalar() or 0
    activity["workflow_runs"] = workflow_runs

    workflow_completed = db.query(func.count(WorkflowExecution.id)).filter(
        WorkflowExecution.started_at >= window_start,
        WorkflowExecution.status == "completed"
    ).scalar() or 0
    activity["workflow_completed"] = workflow_completed

    workflow_failed = db.query(func.count(WorkflowExecution.id)).filter(
        WorkflowExecution.started_at >= window_start,
        WorkflowExecution.status == "failed"
    ).scalar() or 0
    activity["workflow_failed"] = workflow_failed

    # Summaries created in window
    new_summaries = db.query(func.count(Summary.id)).filter(
        Summary.created_at >= window_start
    ).scalar() or 0
    activity["new_summaries"] = new_summaries

    return activity


def get_current_counts(db: Session) -> Dict[str, int]:
    """Get current total counts for key metrics."""
    from modules.models import (
        Ecosystem, Agent, User, Conversation, Message, Task,
        MCPServerInstance, MCPDiscoveredTool, MCPToolCallLog,
        SocialPost, SocialRoom, AgentMemory, Summary,
        Content, WorkflowExecution
    )

    counts = {}

    counts["ecosystems"] = db.query(func.count(Ecosystem.id)).scalar() or 0
    counts["agents"] = db.query(func.count(Agent.id)).scalar() or 0
    counts["agents_enabled"] = db.query(func.count(Agent.id)).filter(
        Agent.enabled == True
    ).scalar() or 0
    counts["users"] = db.query(func.count(User.id)).scalar() or 0
    counts["conversations"] = db.query(func.count(Conversation.id)).scalar() or 0
    counts["messages"] = db.query(func.count(Message.id)).scalar() or 0
    counts["tasks_total"] = db.query(func.count(Task.id)).scalar() or 0
    counts["tasks_scheduled"] = db.query(func.count(Task.id)).filter(
        Task.schedule.isnot(None)
    ).scalar() or 0
    counts["tasks_pending"] = db.query(func.count(Task.id)).filter(
        Task.status == "pending"
    ).scalar() or 0
    counts["tasks_completed"] = db.query(func.count(Task.id)).filter(
        Task.status == "completed"
    ).scalar() or 0
    counts["tasks_failed"] = db.query(func.count(Task.id)).filter(
        Task.status == "failed"
    ).scalar() or 0
    counts["mcp_instances"] = db.query(func.count(MCPServerInstance.id)).scalar() or 0
    counts["mcp_instances_healthy"] = db.query(func.count(MCPServerInstance.id)).filter(
        MCPServerInstance.status.in_(HEALTHY_STATUSES)
    ).scalar() or 0
    counts["mcp_tools"] = db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0
    counts["tool_calls"] = db.query(func.count(MCPToolCallLog.id)).scalar() or 0
    counts["social_posts"] = db.query(func.count(SocialPost.id)).filter(
        SocialPost.parent_post_id == None
    ).scalar() or 0
    counts["social_comments"] = db.query(func.count(SocialPost.id)).filter(
        SocialPost.parent_post_id != None
    ).scalar() or 0
    counts["social_rooms"] = db.query(func.count(SocialRoom.id)).scalar() or 0
    counts["memories"] = db.query(func.count(AgentMemory.id)).scalar() or 0
    counts["summaries"] = db.query(func.count(Summary.id)).scalar() or 0
    counts["content"] = db.query(func.count(Content.id)).scalar() or 0
    counts["workflow_runs"] = db.query(func.count(WorkflowExecution.id)).scalar() or 0

    return counts


def get_cost_metrics(db: Session, window_start: datetime) -> Dict[str, Any]:
    """
    Get cost metrics for the diagnostic snapshot.

    Tracks:
    - Total costs in window by modality
    - Unknown pricing count (pricing gaps)
    - Budget utilization alerts
    - Cost velocity compared to previous window
    """
    from modules.models import UnifiedCostRecord, EcosystemBudget

    cost_metrics = {}

    try:
        # Cost in window by modality
        cost_by_modality = {}
        modality_results = db.query(
            UnifiedCostRecord.modality,
            func.sum(UnifiedCostRecord.cost_usd).label("total_cost"),
            func.count(UnifiedCostRecord.id).label("record_count"),
        ).filter(
            UnifiedCostRecord.created_at >= window_start,
        ).group_by(UnifiedCostRecord.modality).all()

        for row in modality_results:
            if row.modality:
                cost_by_modality[row.modality] = {
                    "cost_usd": round(float(row.total_cost or 0), 4),
                    "record_count": int(row.record_count or 0),
                }

        cost_metrics["by_modality"] = cost_by_modality

        # Total cost in window
        total_cost = db.query(func.sum(UnifiedCostRecord.cost_usd)).filter(
            UnifiedCostRecord.created_at >= window_start,
            UnifiedCostRecord.cost_usd.isnot(None),
        ).scalar() or 0
        cost_metrics["total_cost_in_window"] = round(float(total_cost), 4)

        # Unknown pricing count (pricing gaps)
        unknown_count = db.query(func.count(UnifiedCostRecord.id)).filter(
            UnifiedCostRecord.created_at >= window_start,
            UnifiedCostRecord.pricing_status == "unknown",
        ).scalar() or 0
        cost_metrics["unknown_pricing_count"] = unknown_count

        total_records = db.query(func.count(UnifiedCostRecord.id)).filter(
            UnifiedCostRecord.created_at >= window_start,
        ).scalar() or 0
        cost_metrics["total_cost_records"] = total_records

        # Budget alerts
        budget_alerts = []
        try:
            active_budgets = db.query(EcosystemBudget).filter(
                EcosystemBudget.enabled == True,  # noqa: E712
                EcosystemBudget.daily_limit_usd > 0,
            ).all()

            for budget in active_budgets:
                spent = float(budget.daily_spent_usd or 0)
                limit = float(budget.daily_limit_usd or 1)
                utilization = spent / limit if limit > 0 else 0

                if utilization >= 0.80:
                    budget_alerts.append({
                        "ecosystem_id": budget.ecosystem_id,
                        "utilization_pct": round(utilization * 100, 1),
                        "severity": "critical" if utilization >= 0.95 else "warning",
                    })
        except Exception as e:
            logger.warning(f"Error getting budget alerts: {e}")

        cost_metrics["budget_alerts"] = budget_alerts

    except Exception as e:
        logger.warning(f"Error collecting cost metrics: {e}")
        cost_metrics["error"] = str(e)

    return cost_metrics


def get_health_indicators(db: Session) -> Dict[str, Any]:
    """Get current health indicators."""
    from modules.models import (
        Task, MCPServerInstance, MCPDiscoveredTool, MemoryExtractionTracking
    )

    health = {}
    now = datetime.now(timezone.utc)

    # Scheduled task health
    # Tasks with schedule that should have run but are stuck
    stuck_scheduled = db.query(func.count(Task.id)).filter(
        Task.schedule.isnot(None),
        Task.status.in_(["pending", "scheduled"]),
        Task.scheduled_for <= now
    ).scalar() or 0
    health["stuck_scheduled_tasks"] = stuck_scheduled

    # Tasks with errors
    tasks_with_errors = db.query(func.count(Task.id)).filter(
        Task.last_error.isnot(None)
    ).scalar() or 0
    health["tasks_with_errors"] = tasks_with_errors

    # MCP health
    total_instances = db.query(func.count(MCPServerInstance.id)).scalar() or 0
    healthy_instances = db.query(func.count(MCPServerInstance.id)).filter(
        MCPServerInstance.status.in_(HEALTHY_STATUSES)
    ).scalar() or 0
    health["mcp_instances_total"] = total_instances
    health["mcp_instances_healthy"] = healthy_instances
    health["mcp_health_rate"] = (
        round(healthy_instances / total_instances * 100, 1) if total_instances > 0 else None
    )

    # Get unhealthy MCP servers
    unhealthy = db.query(MCPServerInstance).filter(
        ~MCPServerInstance.status.in_(HEALTHY_STATUSES)
    ).all()
    health["unhealthy_mcp_servers"] = [
        {"name": inst.instance_name, "status": inst.status, "error": inst.last_error}
        for inst in unhealthy[:5]  # Limit to 5
    ]

    # Tool discovery health
    tools = db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0
    health["tools_discovered"] = tools

    # Memory extraction health
    try:
        pending_extraction = db.query(func.count(MemoryExtractionTracking.id)).filter(
            MemoryExtractionTracking.extraction_status == "pending",
            MemoryExtractionTracking.messages_since_extraction >= 3
        ).scalar() or 0
        health["conversations_pending_extraction"] = pending_extraction
    except Exception:
        health["conversations_pending_extraction"] = None

    return health


def detect_issues(
    activity: Dict[str, Any],
    health: Dict[str, Any],
    counts: Dict[str, int],
    cost_metrics: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Detect issues from diagnostic data."""
    issues = []

    # No activity at all
    if (activity.get("new_messages", 0) == 0 and
        activity.get("tool_calls", 0) == 0 and
        activity.get("tasks_started", 0) == 0):
        issues.append({
            "severity": "info",
            "category": "activity",
            "issue": "No activity in observation window",
            "detail": "No messages, tool calls, or tasks in the last window"
        })

    # High tool call failure rate
    if activity.get("tool_calls", 0) > 0:
        failure_rate = activity.get("failed_tool_calls", 0) / activity["tool_calls"]
        if failure_rate > 0.5:
            issues.append({
                "severity": "high",
                "category": "tools",
                "issue": f"High tool failure rate: {failure_rate*100:.0f}%",
                "detail": f"{activity['failed_tool_calls']}/{activity['tool_calls']} calls failed"
            })
        elif failure_rate > 0.2:
            issues.append({
                "severity": "medium",
                "category": "tools",
                "issue": f"Elevated tool failure rate: {failure_rate*100:.0f}%",
                "detail": f"{activity['failed_tool_calls']}/{activity['tool_calls']} calls failed"
            })

    # Stuck scheduled tasks
    if health.get("stuck_scheduled_tasks", 0) > 0:
        issues.append({
            "severity": "high",
            "category": "scheduler",
            "issue": f"{health['stuck_scheduled_tasks']} scheduled tasks stuck",
            "detail": "Tasks past their scheduled time but not running"
        })

    # Tasks with errors
    if health.get("tasks_with_errors", 0) > 5:
        issues.append({
            "severity": "medium",
            "category": "tasks",
            "issue": f"{health['tasks_with_errors']} tasks have errors",
            "detail": "Check last_error column for details"
        })

    # MCP health issues
    if health.get("unhealthy_mcp_servers"):
        for server in health["unhealthy_mcp_servers"]:
            issues.append({
                "severity": "medium",
                "category": "mcp",
                "issue": f"MCP server '{server['name']}' is {server['status']}",
                "detail": server.get("error", "Unknown error")
            })

    # No tools discovered
    if health.get("tools_discovered", 0) == 0:
        issues.append({
            "severity": "high",
            "category": "mcp",
            "issue": "No MCP tools discovered",
            "detail": "Tool discovery may not have run or failed"
        })

    # Conversations pending extraction
    pending = health.get("conversations_pending_extraction")
    if pending and pending > 10:
        issues.append({
            "severity": "medium",
            "category": "memory",
            "issue": f"{pending} conversations pending memory extraction",
            "detail": "Memory extraction may not be running"
        })

    # Social activity check (if rooms exist but no posts ever)
    if counts.get("social_rooms", 0) > 0 and counts.get("social_posts", 0) == 0:
        issues.append({
            "severity": "info",
            "category": "social",
            "issue": f"{counts['social_rooms']} rooms but 0 posts",
            "detail": "Social agents may not be posting"
        })

    # Cost-related issues
    if cost_metrics:
        # Budget alerts
        budget_alerts = cost_metrics.get("budget_alerts", [])
        for alert in budget_alerts:
            severity = alert.get("severity", "warning")
            utilization = alert.get("utilization_pct", 0)
            eco_id = alert.get("ecosystem_id", "unknown")
            issues.append({
                "severity": "high" if severity == "critical" else "medium",
                "category": "costs",
                "issue": f"Budget alert: ecosystem {eco_id} at {utilization:.0f}% utilization",
                "detail": f"Daily budget {severity} threshold exceeded"
            })

        # Unknown pricing gaps
        unknown_count = cost_metrics.get("unknown_pricing_count", 0)
        total_records = cost_metrics.get("total_cost_records", 0)
        if total_records > 0:
            unknown_ratio = unknown_count / total_records
            if unknown_ratio > 0.10:
                issues.append({
                    "severity": "medium",
                    "category": "costs",
                    "issue": f"{unknown_ratio*100:.0f}% of cost records have unknown pricing",
                    "detail": f"{unknown_count} of {total_records} records missing pricing data"
                })

    # Sort by severity
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    issues.sort(key=lambda x: severity_order.get(x.get("severity", "info"), 5))

    return issues


def load_previous_snapshot() -> Optional[Dict[str, Any]]:
    """Load the previous diagnostic snapshot for delta calculation."""
    latest_path = DIAGNOSTICS_DIR / "latest.json"
    if latest_path.exists():
        try:
            with open(latest_path, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load previous snapshot: {e}")
    return None


def calculate_deltas(current: Dict[str, int], previous: Optional[Dict[str, Any]]) -> Dict[str, int]:
    """Calculate deltas from previous snapshot."""
    if not previous or "counts" not in previous:
        return {}

    prev_counts = previous["counts"]
    deltas = {}

    for key, value in current.items():
        if key in prev_counts:
            deltas[key] = value - prev_counts[key]

    return deltas


def generate_summary(
    activity: Dict[str, Any],
    health: Dict[str, Any],
    issues: List[Dict[str, Any]],
    deltas: Dict[str, int]
) -> Dict[str, Any]:
    """Generate a summary of the diagnostic."""
    summary = {
        "status": "healthy",
        "activity_level": "none",
        "issue_counts": {
            "critical": 0,
            "high": 0,
            "medium": 0,
            "low": 0,
            "info": 0
        }
    }

    # Count issues by severity
    for issue in issues:
        severity = issue.get("severity", "info")
        if severity in summary["issue_counts"]:
            summary["issue_counts"][severity] += 1

    # Determine overall status
    if summary["issue_counts"]["critical"] > 0:
        summary["status"] = "critical"
    elif summary["issue_counts"]["high"] > 0:
        summary["status"] = "degraded"
    elif summary["issue_counts"]["medium"] > 0:
        summary["status"] = "warning"
    else:
        summary["status"] = "healthy"

    # Determine activity level
    total_activity = (
        activity.get("new_messages", 0) +
        activity.get("tool_calls", 0) +
        activity.get("tasks_started", 0)
    )
    if total_activity == 0:
        summary["activity_level"] = "none"
    elif total_activity < 10:
        summary["activity_level"] = "low"
    elif total_activity < 50:
        summary["activity_level"] = "moderate"
    else:
        summary["activity_level"] = "high"

    # Key metrics
    summary["key_metrics"] = {
        "messages": activity.get("new_messages", 0),
        "tool_calls": activity.get("tool_calls", 0),
        "tool_success_rate": activity.get("tool_call_success_rate"),
        "tasks_completed": activity.get("tasks_completed", 0),
        "tasks_failed": activity.get("tasks_failed", 0),
        "new_posts": activity.get("new_social_posts", 0),
        "new_memories": activity.get("new_memories", 0),
    }

    return summary


def collect_diagnostic(
    db: Session,
    window_minutes: int = DEFAULT_WINDOW_MINUTES
) -> DiagnosticSnapshot:
    """Collect a complete diagnostic snapshot."""
    now = datetime.now(timezone.utc)
    window_start = now - timedelta(minutes=window_minutes)

    # Collect data
    counts = get_current_counts(db)
    activity = get_window_activity(db, window_start)
    health = get_health_indicators(db)
    cost_metrics = get_cost_metrics(db, window_start)

    # Load previous and calculate deltas
    previous = load_previous_snapshot()
    deltas = calculate_deltas(counts, previous)

    # Detect issues (including cost-related issues)
    issues = detect_issues(activity, health, counts, cost_metrics)

    # Generate summary
    summary = generate_summary(activity, health, issues, deltas)

    return DiagnosticSnapshot(
        timestamp=now.isoformat(),
        window_minutes=window_minutes,
        window_start=window_start.isoformat(),
        counts=counts,
        activity=activity,
        health=health,
        issues=issues,
        deltas=deltas,
        summary=summary,
        cost_metrics=cost_metrics,
    )


def save_diagnostic(snapshot: DiagnosticSnapshot) -> Path:
    """Save diagnostic snapshot to file system."""
    # Ensure directory exists
    DIAGNOSTICS_DIR.mkdir(parents=True, exist_ok=True)

    # Generate filename
    ts = datetime.fromisoformat(snapshot.timestamp.replace("Z", "+00:00"))
    filename = f"diagnostic_{ts.strftime('%Y%m%d_%H%M%S')}.json"
    filepath = DIAGNOSTICS_DIR / filename

    # Convert to dict and save
    data = asdict(snapshot)
    with open(filepath, "w") as f:
        json.dump(data, f, indent=2, default=str)

    # Update latest.json
    latest_path = DIAGNOSTICS_DIR / "latest.json"
    with open(latest_path, "w") as f:
        json.dump(data, f, indent=2, default=str)

    # Cleanup old snapshots
    cleanup_old_snapshots()

    # Update rolling summary
    update_rolling_summary()

    logger.info(f"Stack diagnostic saved: {filepath}")
    return filepath


def cleanup_old_snapshots():
    """Remove snapshots beyond MAX_SNAPSHOTS."""
    try:
        snapshots = sorted(
            [f for f in DIAGNOSTICS_DIR.glob("diagnostic_*.json")],
            key=lambda f: f.stat().st_mtime,
            reverse=True
        )

        for old_file in snapshots[MAX_SNAPSHOTS:]:
            old_file.unlink()
            logger.debug(f"Removed old snapshot: {old_file}")
    except Exception as e:
        logger.warning(f"Error cleaning up old snapshots: {e}")


def update_rolling_summary():
    """Update the rolling summary from recent snapshots."""
    try:
        summary_path = DIAGNOSTICS_DIR / "summary.json"

        # Load last N snapshots
        snapshots = sorted(
            [f for f in DIAGNOSTICS_DIR.glob("diagnostic_*.json")],
            key=lambda f: f.stat().st_mtime,
            reverse=True
        )[:24]  # Last 24 snapshots (~6 hours at 15-min intervals)

        if not snapshots:
            return

        # Aggregate data
        statuses = []
        total_messages = 0
        total_tool_calls = 0
        total_failures = 0
        all_issues = []

        for snapshot_file in snapshots:
            try:
                with open(snapshot_file, "r") as f:
                    data = json.load(f)
                    statuses.append(data.get("summary", {}).get("status", "unknown"))
                    activity = data.get("activity", {})
                    total_messages += activity.get("new_messages", 0)
                    total_tool_calls += activity.get("tool_calls", 0)
                    total_failures += activity.get("failed_tool_calls", 0)

                    # Collect high/critical issues
                    for issue in data.get("issues", []):
                        if issue.get("severity") in ["high", "critical"]:
                            issue["snapshot_time"] = data.get("timestamp")
                            all_issues.append(issue)
            except Exception:
                pass

        # Calculate summary
        summary = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "window_snapshots": len(snapshots),
            "overall_health": (
                "critical" if "critical" in statuses else
                "degraded" if "degraded" in statuses else
                "warning" if "warning" in statuses else
                "healthy"
            ),
            "status_distribution": {s: statuses.count(s) for s in set(statuses)},
            "totals": {
                "messages": total_messages,
                "tool_calls": total_tool_calls,
                "tool_failures": total_failures,
                "tool_success_rate": (
                    round((total_tool_calls - total_failures) / total_tool_calls * 100, 1)
                    if total_tool_calls > 0 else None
                )
            },
            "recent_critical_issues": all_issues[:10]  # Last 10 critical/high issues
        }

        with open(summary_path, "w") as f:
            json.dump(summary, f, indent=2, default=str)

    except Exception as e:
        logger.warning(f"Error updating rolling summary: {e}")


def run_diagnostic(window_minutes: int = DEFAULT_WINDOW_MINUTES) -> Dict[str, Any]:
    """
    Run a diagnostic collection and save results.

    This is the main entry point for scheduled/manual execution.
    """
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        snapshot = collect_diagnostic(db, window_minutes)
        filepath = save_diagnostic(snapshot)

        return {
            "status": "success",
            "file": str(filepath),
            "summary": snapshot.summary,
            "issues_count": len(snapshot.issues)
        }
    except Exception as e:
        logger.exception(f"Stack diagnostic failed: {e}")
        return {
            "status": "error",
            "error": str(e)
        }
    finally:
        db.close()


def get_latest_diagnostic() -> Optional[Dict[str, Any]]:
    """Get the most recent diagnostic snapshot."""
    latest_path = DIAGNOSTICS_DIR / "latest.json"
    if latest_path.exists():
        try:
            with open(latest_path, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load latest diagnostic: {e}")
    return None


def get_diagnostic_summary() -> Optional[Dict[str, Any]]:
    """Get the rolling diagnostic summary."""
    summary_path = DIAGNOSTICS_DIR / "summary.json"
    if summary_path.exists():
        try:
            with open(summary_path, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load diagnostic summary: {e}")
    return None


def get_diagnostic_history(count: int = 10) -> List[Dict[str, Any]]:
    """Get recent diagnostic snapshots."""
    snapshots = sorted(
        [f for f in DIAGNOSTICS_DIR.glob("diagnostic_*.json") if f.exists()],
        key=lambda f: f.stat().st_mtime,
        reverse=True
    )[:count]

    history = []
    for snapshot_file in snapshots:
        try:
            with open(snapshot_file, "r") as f:
                data = json.load(f)
                history.append({
                    "timestamp": data.get("timestamp"),
                    "status": data.get("summary", {}).get("status"),
                    "activity_level": data.get("summary", {}).get("activity_level"),
                    "issues": len(data.get("issues", [])),
                    "key_metrics": data.get("summary", {}).get("key_metrics", {})
                })
        except Exception:
            pass

    return history


# CLI support
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Stack Diagnostics")
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW_MINUTES,
                        help="Observation window in minutes")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--latest", action="store_true", help="Show latest diagnostic")
    parser.add_argument("--summary", action="store_true", help="Show rolling summary")
    parser.add_argument("--history", type=int, metavar="N", help="Show last N diagnostics")

    args = parser.parse_args()

    if args.latest:
        result = get_latest_diagnostic()
    elif args.summary:
        result = get_diagnostic_summary()
    elif args.history:
        result = get_diagnostic_history(args.history)
    else:
        result = run_diagnostic(args.window)

    if args.json or args.latest or args.summary or args.history:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(f"Diagnostic result: {result}")
