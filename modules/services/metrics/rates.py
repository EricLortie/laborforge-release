"""
Generic over-time RATE metrics — "new rows per unit, over a rolling window", at
platform / ecosystem / agent scope.

This generalizes the throughput collector (which sums tokens/cost from the cost
ledger): the same shape — count rows in an indexed (ecosystem_id, <timestamp>)
window — applies to ANY entity. Each metric is one `RateSpec` line. A metric is
per-ecosystem-capable iff its table has an indexed `ecosystem_id` column;
`messages` reach ecosystem only via a join, so they're platform-only here.

Each metric averages over a window sized to its unit (sec→5m, min→15m, hr→1h),
so an hourly rate is a real hourly count, not a 5-minute sample extrapolated.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Type

from sqlalchemy import func

from modules.models import AgentEvent, Conversation, Message, WorkflowExecution
from modules.services.metrics.base import BaseMetricsCollector

# seconds per unit, and the averaging window used for that unit
UNIT_SECONDS = {"sec": 1, "min": 60, "hr": 3600}
UNIT_WINDOW = {"sec": 300, "min": 900, "hr": 3600}


@dataclass(frozen=True)
class RateSpec:
    key: str                       # "actions"
    label: str                     # "Actions"
    unit: str                      # sec | min | hr
    model: Type                    # SQLAlchemy model
    ts_attr: str                   # the creation/timestamp column
    eco_attr: Optional[str]        # indexed ecosystem column, or None → platform-only
    agent_attr: Optional[str] = None


# Each metric is ONE line. Verified against the schema: agent_events has a
# dedicated (ecosystem_id, timestamp) index; conversations/workflow_executions
# carry ecosystem_id; messages do not (join-only) → platform-only.
RATE_SPECS = [
    RateSpec("actions", "Actions", "min", AgentEvent, "timestamp", "ecosystem_id", "agent_id"),
    RateSpec("messages", "Messages", "min", Message, "created_at", None, None),
    RateSpec("conversations", "Conversations", "hr", Conversation, "created_at", "ecosystem_id", "agent_id"),
    RateSpec("workflows", "Workflow runs", "hr", WorkflowExecution, "started_at", "ecosystem_id", None),
]


class RateMetricsCollector(BaseMetricsCollector):
    """Count-based rate metrics over rolling windows."""

    def collect(
        self,
        time_range: str = "rolling",
        *,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        out: Dict[str, Any] = {}
        for spec in RATE_SPECS:
            # Skip metrics that can't be scoped to a requested ecosystem cheaply.
            if ecosystem_id is not None and spec.eco_attr is None:
                continue
            window = UNIT_WINDOW.get(spec.unit, 900)
            since = now - timedelta(seconds=window)
            ts = getattr(spec.model, spec.ts_attr)
            query = self.db.query(func.count()).select_from(spec.model).filter(ts >= since, ts < now)
            if ecosystem_id is not None and spec.eco_attr:
                query = query.filter(getattr(spec.model, spec.eco_attr) == ecosystem_id)
            if agent_id is not None and spec.agent_attr:
                query = query.filter(getattr(spec.model, spec.agent_attr) == agent_id)
            count = int(query.scalar() or 0)
            out[spec.key] = {
                "label": spec.label,
                "unit": spec.unit,
                "window_seconds": window,
                "count": count,
                "rate": compute_rate(count, window, spec.unit),
            }
        return out


def compute_rate(count: int, window_seconds: int, unit: str) -> float:
    """count over `window_seconds`, expressed per `unit` (sec/min/hr)."""
    window_seconds = max(1, int(window_seconds))
    per = UNIT_SECONDS.get(unit, 60)
    return round(float(count) / (window_seconds / per), 2)
