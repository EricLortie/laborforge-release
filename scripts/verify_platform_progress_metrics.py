#!/usr/bin/env python3
"""
Measure platform workflow-health fixes (run inside API container).

  docker exec laborforge-dev-api-1 python scripts/verify_platform_progress_metrics.py

Exits 0 always; prints JSON-friendly lines for gates you can script in CI.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List

from sqlalchemy import func

from modules.database import SessionLocal
from modules.models import Task, MCPToolCallLog


def _print_block(title: str, data: Dict[str, Any]) -> None:
    print(f"\n=== {title} ===")
    print(json.dumps(data, indent=2, default=str))


def main() -> int:
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        since = now - timedelta(hours=24)

        # 1) High-priority agent tasks should carry priority_score (scheduler ordering)
        hi = (
            db.query(Task)
            .filter(Task.priority == "high", Task.priority_score.isnot(None))
            .order_by(Task.updated_at.desc())
            .limit(5)
            .all()
        )
        hi_payload = [
            {
                "id": t.id,
                "priority": t.priority,
                "priority_score": float(t.priority_score or 0),
                "status": t.status,
                "description": (t.description or "")[:120],
            }
            for t in hi
        ]
        _print_block(
            "recent_high_priority_tasks_with_score",
            {"count": len(hi_payload), "sample": hi_payload},
        )

        # 2) External invoke_agent failures should log MCPToolCallLog.success=False when gateway fixed
        invoke_rows = (
            db.query(MCPToolCallLog.success, func.count(MCPToolCallLog.id))
            .filter(MCPToolCallLog.timestamp >= since, MCPToolCallLog.tool_name == "invoke_agent")
            .group_by(MCPToolCallLog.success)
            .all()
        )
        invoke_hist = {str(bool(k)): int(v) for k, v in invoke_rows}
        _print_block(
            "invoke_agent_outcomes_24h",
            invoke_hist,
        )

        # 3) Task backlog snapshot (operational, not a strict gate)
        status_counts = dict(db.query(Task.status, func.count(Task.id)).group_by(Task.status).all())
        _print_block("task_status_counts", status_counts)

        gates: List[str] = []
        if hi_payload:
            bad = [x for x in hi_payload if x["priority_score"] < 70]
            if bad:
                gates.append(f"WARNING: {len(bad)} recent high tasks have priority_score < 70")

        print("\n=== gates ===")
        if gates:
            for g in gates:
                print(g)
        else:
            print("No automated warnings (manual review still required).")

        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
