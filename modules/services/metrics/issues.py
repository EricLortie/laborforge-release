"""
Generic over-time ISSUE metrics — errors, warnings, and failures across the
platform's own log/audit tables, at platform scope (no ecosystem narrowing;
these are operational signals, not tenant activity).

Mirrors rates.py's shape (one spec per line, one windowed count query) but
adds a status/severity condition on top of the timestamp window — "how many
rows landed" isn't the question here, it's "how many of those rows were bad".
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Type

from sqlalchemy import func

from modules.models import LogEntry, MCPToolCallLog, ProviderCallAttempt
from modules.services.metrics.base import BaseMetricsCollector
from modules.services.metrics.rates import compute_rate

# Matches the throughput/tok-s window this metric rides alongside in the
# Activity panel, so "errors in the last 5m" reads next to "tok/s over 5m".
WINDOW_SECONDS = 300


@dataclass(frozen=True)
class IssueSpec:
    key: str                          # "errors"
    label: str                        # "Errors"
    model: Type                       # SQLAlchemy model
    ts_attr: str                      # indexed timestamp column
    condition: Callable[[Type], Any]  # extra WHERE clause, e.g. lambda m: m.level >= 40


# log_entries.level: 10=DEBUG, 20=INFO, 30=WARNING, 40=ERROR, 50=CRITICAL.
# provider_call_attempts / mcp_tool_call_logs give a more specific breakdown
# (LLM vs. tool failures) than the platform-wide log stream alone.
ISSUE_SPECS = [
    IssueSpec("errors", "Errors", LogEntry, "timestamp", lambda m: m.level >= 40),
    IssueSpec("warnings", "Warnings", LogEntry, "timestamp", lambda m: m.level == 30),
    IssueSpec("llm_failures", "LLM failures", ProviderCallAttempt, "created_at", lambda m: m.status == "failed"),
    IssueSpec("tool_failures", "Tool failures", MCPToolCallLog, "timestamp", lambda m: m.success.is_(False)),
]


class IssueMetricsCollector(BaseMetricsCollector):
    """Count-based error/warning/failure metrics over a rolling window — platform scope only."""

    def collect(self, time_range: str = "rolling", *, window_seconds: int = WINDOW_SECONDS) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        since = now - timedelta(seconds=window_seconds)
        out: Dict[str, Any] = {}
        for spec in ISSUE_SPECS:
            ts = getattr(spec.model, spec.ts_attr)

            def _count(spec=spec, ts=ts):
                return (
                    self.db.query(func.count())
                    .select_from(spec.model)
                    .filter(ts >= since, ts < now, spec.condition(spec.model))
                    .scalar()
                )

            count = self._safe_count(spec.key, _count)
            out[spec.key] = {
                "label": spec.label,
                "unit": "min",
                "window_seconds": window_seconds,
                "count": count,
                "rate": compute_rate(count, window_seconds, "min"),
            }
        return out
