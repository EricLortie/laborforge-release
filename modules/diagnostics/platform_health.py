"""
Platform Health Diagnostics

Comprehensive diagnostic tool for analyzing platform health across:
- Object counts (what agents create vs use)
- Task system health
- Memory extraction status
- Celery worker health
- MCP server status
- Database/migration health

Usage:
    python -m modules.diagnostics.platform_health
    python -m modules.diagnostics.platform_health --json
    python -m modules.diagnostics.platform_health --section tasks
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from sqlalchemy import func, text
from sqlalchemy.orm import Session


def get_object_counts(db: Session) -> Dict[str, int]:
    """Get counts of key platform objects."""
    from modules.models import (
        Summary, AgentMemory, SocialPost, Task, WorkflowExecution,
        MCPToolCallLog, MCPServerInstance, MCPDiscoveredTool,
        MemoryExtractionTracking, Conversation, Message, Agent, User, Ecosystem
    )

    counts = {}

    # Core entities
    counts["ecosystems"] = db.query(func.count(Ecosystem.id)).scalar() or 0
    counts["users"] = db.query(func.count(User.id)).scalar() or 0
    counts["agents"] = db.query(func.count(Agent.id)).scalar() or 0
    counts["conversations"] = db.query(func.count(Conversation.id)).scalar() or 0
    counts["messages"] = db.query(func.count(Message.id)).scalar() or 0

    # Agent-created objects
    counts["summaries"] = db.query(func.count(Summary.id)).scalar() or 0
    counts["agent_memories"] = db.query(func.count(AgentMemory.id)).scalar() or 0
    counts["social_posts"] = db.query(func.count(SocialPost.id)).scalar() or 0
    counts["mcp_tool_call_logs"] = db.query(func.count(MCPToolCallLog.id)).scalar() or 0

    # Agent-used objects
    counts["tasks"] = db.query(func.count(Task.id)).scalar() or 0
    counts["workflow_executions"] = db.query(func.count(WorkflowExecution.id)).scalar() or 0
    counts["mcp_server_instances"] = db.query(func.count(MCPServerInstance.id)).scalar() or 0
    counts["mcp_discovered_tools"] = db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0

    # Tracking
    counts["memory_extraction_tracking"] = db.query(func.count(MemoryExtractionTracking.id)).scalar() or 0

    return counts


def get_task_health(db: Session) -> Dict[str, Any]:
    """Analyze task system health."""
    from modules.models import Task

    now = datetime.now(timezone.utc)

    # Status distribution
    status_query = db.query(
        Task.task_type,
        Task.status,
        func.count(Task.id).label("count")
    ).group_by(Task.task_type, Task.status).all()

    status_breakdown = {}
    for row in status_query:
        if row.task_type not in status_breakdown:
            status_breakdown[row.task_type] = {}
        status_breakdown[row.task_type][row.status] = row.count

    # Find stuck tasks (pending/scheduled but past due)
    stuck_query = db.query(
        Task.task_type,
        Task.status,
        func.count(Task.id).label("count")
    ).filter(
        Task.status.in_(["pending", "scheduled"]),
        Task.scheduled_for <= now
    ).group_by(Task.task_type, Task.status).all()

    stuck_tasks = []
    for row in stuck_query:
        stuck_tasks.append({
            "task_type": row.task_type,
            "status": row.status,
            "count": row.count
        })

    # Tasks with errors
    error_query = db.query(
        Task.task_type,
        func.count(Task.id).label("count")
    ).filter(
        Task.last_error.isnot(None)
    ).group_by(Task.task_type).all()

    tasks_with_errors = {row.task_type: row.count for row in error_query}

    # Summary stats
    total_tasks = db.query(func.count(Task.id)).scalar() or 0
    completed = db.query(func.count(Task.id)).filter(Task.status == "completed").scalar() or 0
    failed = db.query(func.count(Task.id)).filter(Task.status == "failed").scalar() or 0
    pending = db.query(func.count(Task.id)).filter(Task.status == "pending").scalar() or 0
    scheduled = db.query(func.count(Task.id)).filter(Task.status == "scheduled").scalar() or 0

    return {
        "summary": {
            "total": total_tasks,
            "completed": completed,
            "failed": failed,
            "pending": pending,
            "scheduled": scheduled
        },
        "status_breakdown": status_breakdown,
        "stuck_tasks": stuck_tasks,
        "tasks_with_errors": tasks_with_errors,
        "issues": _identify_task_issues(stuck_tasks, tasks_with_errors, pending, scheduled)
    }


def _identify_task_issues(stuck_tasks: List, tasks_with_errors: Dict, pending: int, scheduled: int) -> List[Dict]:
    """Identify specific task issues."""
    issues = []

    # Check for pending tasks that should be scheduled
    for stuck in stuck_tasks:
        if stuck["status"] == "pending" and stuck["count"] > 0:
            issues.append({
                "severity": "high",
                "issue": f"{stuck['count']} {stuck['task_type']} tasks stuck in 'pending' status",
                "cause": "Tasks created with status='pending' instead of 'scheduled'",
                "fix": "Update task creation to use status='scheduled' OR update task checker query"
            })

    # Check for tasks with errors
    for task_type, count in tasks_with_errors.items():
        if count > 0:
            issues.append({
                "severity": "medium",
                "issue": f"{count} {task_type} tasks have errors",
                "cause": "Execution failures",
                "fix": "Check last_error column for details"
            })

    return issues


def get_memory_extraction_health(db: Session) -> Dict[str, Any]:
    """Analyze memory extraction status."""
    from modules.models import MemoryExtractionTracking, AgentMemory

    # Status distribution
    status_query = db.query(
        MemoryExtractionTracking.extraction_status,
        func.count(MemoryExtractionTracking.id).label("count"),
        func.sum(MemoryExtractionTracking.error_count).label("total_errors"),
        func.avg(MemoryExtractionTracking.messages_since_extraction).label("avg_messages")
    ).group_by(MemoryExtractionTracking.extraction_status).all()

    status_breakdown = {}
    for row in status_query:
        status_breakdown[row.extraction_status] = {
            "count": row.count,
            "total_errors": int(row.total_errors or 0),
            "avg_messages": float(row.avg_messages or 0)
        }

    # Messages since extraction distribution
    message_dist_query = db.query(
        MemoryExtractionTracking.messages_since_extraction,
        func.count(MemoryExtractionTracking.id).label("count")
    ).group_by(MemoryExtractionTracking.messages_since_extraction).all()

    message_distribution = {row.messages_since_extraction: row.count for row in message_dist_query}

    # Count memories actually extracted
    total_memories = db.query(func.count(AgentMemory.id)).scalar() or 0

    # Check if threshold is preventing extraction
    pending_below_threshold = db.query(func.count(MemoryExtractionTracking.id)).filter(
        MemoryExtractionTracking.extraction_status == "pending",
        MemoryExtractionTracking.messages_since_extraction < 3
    ).scalar() or 0

    pending_at_threshold = db.query(func.count(MemoryExtractionTracking.id)).filter(
        MemoryExtractionTracking.extraction_status == "pending",
        MemoryExtractionTracking.messages_since_extraction >= 3
    ).scalar() or 0

    issues = []
    if total_memories == 0 and pending_below_threshold > 0:
        issues.append({
            "severity": "info",
            "issue": f"No memories extracted yet ({pending_below_threshold} conversations below 3-message threshold)",
            "cause": "Memory extraction requires >= 3 messages since last extraction",
            "fix": "Wait for more conversation activity OR lower the threshold in memory_extraction_task.py"
        })

    if pending_at_threshold > 0:
        issues.append({
            "severity": "high",
            "issue": f"{pending_at_threshold} conversations ready for extraction but not processed",
            "cause": "Memory extraction task may not be running",
            "fix": "Check Celery Beat logs for 'memory-extraction-every-15-minutes'"
        })

    return {
        "total_memories_extracted": total_memories,
        "status_breakdown": status_breakdown,
        "message_distribution": message_distribution,
        "pending_below_threshold": pending_below_threshold,
        "pending_at_threshold": pending_at_threshold,
        "issues": issues
    }


def get_mcp_health(db: Session) -> Dict[str, Any]:
    """Analyze MCP server health."""
    from modules.models import MCPServerInstance, MCPDiscoveredTool

    # Instance status
    instance_query = db.query(
        MCPServerInstance.status,
        func.count(MCPServerInstance.id).label("count")
    ).group_by(MCPServerInstance.status).all()

    instance_status = {row.status: row.count for row in instance_query}

    # Unhealthy instances: anything outside the canonical HEALTHY_STATUSES.
    from modules.mcp.constants import HEALTHY_STATUSES
    unhealthy = db.query(MCPServerInstance).filter(
        ~MCPServerInstance.status.in_(HEALTHY_STATUSES)
    ).all()

    unhealthy_list = []
    for inst in unhealthy:
        unhealthy_list.append({
            "server_name": inst.instance_name,
            "status": inst.status,
            "error": inst.last_error
        })

    # Tool counts
    total_tools = db.query(func.count(MCPDiscoveredTool.id)).scalar() or 0

    issues = []
    if unhealthy_list:
        for inst in unhealthy_list:
            issues.append({
                "severity": "medium",
                "issue": f"MCP server '{inst['server_name']}' is {inst['status']}",
                "cause": inst.get("error", "Unknown"),
                "fix": "Check MCP server logs and health endpoint"
            })

    return {
        "instance_status": instance_status,
        "total_tools": total_tools,
        "unhealthy_instances": unhealthy_list,
        "issues": issues
    }


def get_database_health(db: Session) -> Dict[str, Any]:
    """Check database and migration health."""
    import os
    import subprocess

    health = {
        "connected": True,
        "migration_status": "unknown",
        "issues": []
    }

    try:
        # Test connection
        db.execute(text("SELECT 1"))

        # Check alembic current (if running in container context)
        try:
            result = subprocess.run(
                ["alembic", "current"],
                capture_output=True,
                text=True,
                timeout=10
            )
            if "head" in result.stdout.lower():
                health["migration_status"] = "up_to_date"
            elif result.stderr and "cycle" in result.stderr.lower():
                health["migration_status"] = "cycle_detected"
                health["issues"].append({
                    "severity": "medium",
                    "issue": "Migration revision cycle detected",
                    "cause": "Circular down_revision dependencies",
                    "fix": "Review alembic/versions/ for conflicting down_revision pointers"
                })
            else:
                health["migration_status"] = "pending"
        except Exception:
            health["migration_status"] = "check_failed"

    except Exception as e:
        health["connected"] = False
        health["issues"].append({
            "severity": "critical",
            "issue": "Database connection failed",
            "cause": str(e),
            "fix": "Check DATABASE_URL and postgres container status"
        })

    return health


def run_full_diagnostic(db: Session) -> Dict[str, Any]:
    """Run complete platform diagnostic."""
    diagnostic = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sections": {}
    }

    # Object counts
    diagnostic["sections"]["object_counts"] = get_object_counts(db)

    # Task health
    diagnostic["sections"]["task_health"] = get_task_health(db)

    # Memory extraction
    diagnostic["sections"]["memory_extraction"] = get_memory_extraction_health(db)

    # MCP health
    diagnostic["sections"]["mcp_health"] = get_mcp_health(db)

    # Database health
    diagnostic["sections"]["database_health"] = get_database_health(db)

    # Aggregate issues
    all_issues = []
    for section_name, section_data in diagnostic["sections"].items():
        if isinstance(section_data, dict) and "issues" in section_data:
            for issue in section_data["issues"]:
                issue["section"] = section_name
                all_issues.append(issue)

    # Sort by severity
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    all_issues.sort(key=lambda x: severity_order.get(x.get("severity", "info"), 5))

    diagnostic["all_issues"] = all_issues
    diagnostic["issue_summary"] = {
        "critical": len([i for i in all_issues if i.get("severity") == "critical"]),
        "high": len([i for i in all_issues if i.get("severity") == "high"]),
        "medium": len([i for i in all_issues if i.get("severity") == "medium"]),
        "low": len([i for i in all_issues if i.get("severity") == "low"]),
        "info": len([i for i in all_issues if i.get("severity") == "info"])
    }

    return diagnostic


def print_diagnostic(diagnostic: Dict[str, Any], format: str = "text"):
    """Print diagnostic results."""
    if format == "json":
        print(json.dumps(diagnostic, indent=2, default=str))
        return

    print("=" * 60)
    print("PLATFORM HEALTH DIAGNOSTIC")
    print(f"Timestamp: {diagnostic['timestamp']}")
    print("=" * 60)

    # Issue summary
    summary = diagnostic.get("issue_summary", {})
    print(f"\nISSUE SUMMARY: {summary.get('critical', 0)} critical, {summary.get('high', 0)} high, "
          f"{summary.get('medium', 0)} medium, {summary.get('info', 0)} info")

    # Object counts
    print("\n--- OBJECT COUNTS ---")
    counts = diagnostic["sections"].get("object_counts", {})
    for key, value in sorted(counts.items()):
        print(f"  {key}: {value}")

    # Task health
    print("\n--- TASK HEALTH ---")
    task_health = diagnostic["sections"].get("task_health", {})
    task_summary = task_health.get("summary", {})
    print(f"  Total: {task_summary.get('total', 0)}")
    print(f"  Completed: {task_summary.get('completed', 0)}")
    print(f"  Pending: {task_summary.get('pending', 0)}")
    print(f"  Scheduled: {task_summary.get('scheduled', 0)}")
    print(f"  Failed: {task_summary.get('failed', 0)}")

    stuck = task_health.get("stuck_tasks", [])
    if stuck:
        print(f"  STUCK TASKS: {sum(s['count'] for s in stuck)} total")
        for s in stuck:
            print(f"    - {s['task_type']}: {s['count']} ({s['status']})")

    # Memory extraction
    print("\n--- MEMORY EXTRACTION ---")
    mem = diagnostic["sections"].get("memory_extraction", {})
    print(f"  Memories extracted: {mem.get('total_memories_extracted', 0)}")
    print(f"  Pending below threshold: {mem.get('pending_below_threshold', 0)}")
    print(f"  Ready for extraction: {mem.get('pending_at_threshold', 0)}")

    # MCP health
    print("\n--- MCP HEALTH ---")
    mcp = diagnostic["sections"].get("mcp_health", {})
    print(f"  Total tools: {mcp.get('total_tools', 0)}")
    print(f"  Instance status: {mcp.get('instance_status', {})}")
    unhealthy = mcp.get("unhealthy_instances", [])
    if unhealthy:
        print(f"  UNHEALTHY: {len(unhealthy)} servers")
        for u in unhealthy:
            print(f"    - {u['server_name']}: {u['status']}")

    # All issues
    all_issues = diagnostic.get("all_issues", [])
    if all_issues:
        print("\n--- ALL ISSUES ---")
        for issue in all_issues:
            severity = issue.get("severity", "info").upper()
            print(f"\n[{severity}] {issue.get('issue')}")
            print(f"  Section: {issue.get('section')}")
            print(f"  Cause: {issue.get('cause')}")
            print(f"  Fix: {issue.get('fix')}")
    else:
        print("\n--- NO ISSUES FOUND ---")

    print("\n" + "=" * 60)


def main():
    parser = argparse.ArgumentParser(description="Platform Health Diagnostics")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    parser.add_argument("--section", choices=["counts", "tasks", "memory", "mcp", "database"],
                        help="Run only specific section")
    args = parser.parse_args()

    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        if args.section:
            section_map = {
                "counts": get_object_counts,
                "tasks": get_task_health,
                "memory": get_memory_extraction_health,
                "mcp": get_mcp_health,
                "database": get_database_health
            }
            result = section_map[args.section](db)
            if args.json:
                print(json.dumps(result, indent=2, default=str))
            else:
                print(json.dumps(result, indent=2, default=str))
        else:
            diagnostic = run_full_diagnostic(db)
            print_diagnostic(diagnostic, format="json" if args.json else "text")
    finally:
        db.close()


if __name__ == "__main__":
    main()
