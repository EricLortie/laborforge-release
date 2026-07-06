"""
Computer Control Metrics Collector

Aggregates metrics from computer control sessions, actions, and incidents
for dashboard snapshots and monitoring.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.services.metrics.base import BaseMetricsCollector

logger = logging.getLogger(__name__)


class ComputerControlMetricsCollector(BaseMetricsCollector):
    """
    Collects computer control metrics including:
    - Session counts and statistics
    - Action counts by type
    - Risk distribution
    - Incident counts and resolution rates
    - Guard oversight activity
    """

    def collect(self, time_range: str = "24h") -> Dict[str, Any]:
        """
        Collect computer control metrics for the given time range.

        Args:
            time_range: Time window (1d, 7d, 30d, 90d)

        Returns:
            Dictionary with sessions, actions, risk, incidents metrics
        """
        from modules.models import (
            ComputerControlSession,
            ComputerControlAction,
            ComputerControlSessionStats,
            ComputerControlGuardVerdict,
            ComputerControlIncident,
        )

        cutoff = self._cutoff_for_window(time_range)

        metrics = {
            "time_range": time_range,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "sessions": self._collect_session_metrics(cutoff),
            "actions": self._collect_action_metrics(cutoff),
            "risk": self._collect_risk_metrics(cutoff),
            "incidents": self._collect_incident_metrics(cutoff),
            "oversight": self._collect_oversight_metrics(cutoff),
        }

        return metrics

    def _collect_session_metrics(self, cutoff: datetime) -> Dict[str, Any]:
        """Collect session count and status metrics."""
        from modules.models import ComputerControlSession

        # Total sessions in range
        total = self._safe_count(
            "cc_sessions_total",
            lambda: self.db.query(ComputerControlSession).filter(
                ComputerControlSession.created_at >= cutoff
            ).count()
        )

        # Session model tracks connection state directly rather than a status enum.
        status_counts = {
            "active": self._safe_count(
                "cc_sessions_active",
                lambda: self.db.query(ComputerControlSession).filter(
                    ComputerControlSession.created_at >= cutoff,
                    ComputerControlSession.connected == True,  # noqa: E712
                ).count()
            ),
            "archived": self._safe_count(
                "cc_sessions_archived",
                lambda: self.db.query(ComputerControlSession).filter(
                    ComputerControlSession.created_at >= cutoff,
                    ComputerControlSession.connected == False,  # noqa: E712
                ).count()
            ),
            "ended": 0,
            "halted": 0,
            "stale": 0,
        }

        # Currently active sessions (regardless of time range)
        currently_active = self._safe_count(
            "cc_sessions_currently_active",
            lambda: self.db.query(ComputerControlSession).filter(
                ComputerControlSession.connected == True  # noqa: E712
            ).count()
        )

        return {
            "total": total,
            "by_status": status_counts,
            "currently_active": currently_active,
        }

    def _collect_action_metrics(self, cutoff: datetime) -> Dict[str, Any]:
        """Collect action count and type metrics."""
        from modules.models import ComputerControlAction

        # Total actions
        total = self._safe_count(
            "cc_actions_total",
            lambda: self.db.query(ComputerControlAction).filter(
                ComputerControlAction.requested_at >= cutoff
            ).count()
        )

        # By type
        type_counts = {}
        for action_type in ["screenshot", "click", "type", "key", "scroll", "move"]:
            type_counts[action_type] = self._safe_count(
                f"cc_actions_{action_type}",
                lambda t=action_type: self.db.query(ComputerControlAction).filter(
                    ComputerControlAction.requested_at >= cutoff,
                    ComputerControlAction.action_type == t
                ).count()
            )

        # By execution status
        status_counts = {}
        for status in ["executed", "blocked", "failed"]:
            status_counts[status] = self._safe_count(
                f"cc_actions_{status}",
                lambda s=status: self.db.query(ComputerControlAction).filter(
                    ComputerControlAction.requested_at >= cutoff,
                    ComputerControlAction.status == s
                ).count()
            )

        return {
            "total": total,
            "by_type": type_counts,
            "by_status": status_counts,
            "block_rate": self._calculate_rate(
                status_counts.get("blocked", 0), total
            ) if total > 0 else 0.0,
        }

    def _collect_risk_metrics(self, cutoff: datetime) -> Dict[str, Any]:
        """Collect risk distribution and score metrics."""
        from modules.models import ComputerControlGuardVerdict, ComputerControlSessionStats

        # Distribution by risk tier
        tier_counts = {}
        for tier in ["auto", "guard_async", "guard_sync", "human"]:
            tier_counts[tier] = self._safe_count(
                f"cc_risk_tier_{tier}",
                lambda t=tier: self.db.query(ComputerControlGuardVerdict).filter(
                    ComputerControlGuardVerdict.created_at >= cutoff,
                    ComputerControlGuardVerdict.risk_tier == t
                ).count()
            )

        # Average risk score
        avg_risk = self._safe_float(
            "cc_avg_risk_score",
            lambda: self.db.query(func.avg(ComputerControlGuardVerdict.risk_score)).filter(
                ComputerControlGuardVerdict.created_at >= cutoff
            ).scalar(),
            default=0.0
        )

        # Peak risk score
        peak_risk = self._safe_float(
            "cc_peak_risk_score",
            lambda: self.db.query(func.max(ComputerControlGuardVerdict.risk_score)).filter(
                ComputerControlGuardVerdict.created_at >= cutoff
            ).scalar(),
            default=0.0
        )

        # Session cumulative risk average
        avg_cumulative = self._safe_float(
            "cc_avg_cumulative_risk",
            lambda: self.db.query(
                func.avg(ComputerControlSessionStats.cumulative_risk_score)
            ).filter(
                ComputerControlSessionStats.session_started_at >= cutoff
            ).scalar(),
            default=0.0
        )

        return {
            "by_tier": tier_counts,
            "avg_score": round(avg_risk, 2),
            "peak_score": round(peak_risk, 2),
            "avg_cumulative": round(avg_cumulative, 2),
            "auto_rate": self._calculate_rate(
                tier_counts.get("auto", 0),
                sum(tier_counts.values())
            ) if sum(tier_counts.values()) > 0 else 0.0,
        }

    def _collect_incident_metrics(self, cutoff: datetime) -> Dict[str, Any]:
        """Collect incident counts and resolution metrics."""
        from modules.models import ComputerControlIncident

        # Total incidents
        total = self._safe_count(
            "cc_incidents_total",
            lambda: self.db.query(ComputerControlIncident).filter(
                ComputerControlIncident.created_at >= cutoff
            ).count()
        )

        # By severity
        severity_counts = {}
        for severity in ["low", "medium", "high", "critical"]:
            severity_counts[severity] = self._safe_count(
                f"cc_incidents_{severity}",
                lambda s=severity: self.db.query(ComputerControlIncident).filter(
                    ComputerControlIncident.created_at >= cutoff,
                    ComputerControlIncident.severity == s
                ).count()
            )

        # By status
        status_counts = {}
        for status in ["open", "investigating", "resolved", "false_positive"]:
            status_counts[status] = self._safe_count(
                f"cc_incidents_{status}",
                lambda s=status: self.db.query(ComputerControlIncident).filter(
                    ComputerControlIncident.created_at >= cutoff,
                    ComputerControlIncident.response_status == s
                ).count()
            )

        # Resolution rate
        resolved = status_counts.get("resolved", 0) + status_counts.get("false_positive", 0)
        resolution_rate = self._calculate_rate(resolved, total) if total > 0 else 1.0

        return {
            "total": total,
            "by_severity": severity_counts,
            "by_status": status_counts,
            "resolution_rate": resolution_rate,
            "open_count": status_counts.get("open", 0),
            "critical_open": self._safe_count(
                "cc_incidents_critical_open",
                lambda: self.db.query(ComputerControlIncident).filter(
                    ComputerControlIncident.created_at >= cutoff,
                    ComputerControlIncident.severity == "critical",
                    ComputerControlIncident.response_status == "open"
                ).count()
            ),
        }

    def _collect_oversight_metrics(self, cutoff: datetime) -> Dict[str, Any]:
        """Collect Guard oversight and verdict metrics."""
        from modules.models import ComputerControlGuardVerdict

        # Total verdicts
        total = self._safe_count(
            "cc_verdicts_total",
            lambda: self.db.query(ComputerControlGuardVerdict).filter(
                ComputerControlGuardVerdict.created_at >= cutoff
            ).count()
        )

        # By verdict type
        verdict_counts = {}
        for verdict in ["ok", "flagged", "blocked", "escalated"]:
            verdict_counts[verdict] = self._safe_count(
                f"cc_verdicts_{verdict}",
                lambda v=verdict: self.db.query(ComputerControlGuardVerdict).filter(
                    ComputerControlGuardVerdict.created_at >= cutoff,
                    ComputerControlGuardVerdict.verdict == v
                ).count()
            )

        # Average confidence
        avg_confidence = self._safe_float(
            "cc_avg_confidence",
            lambda: self.db.query(
                func.avg(ComputerControlGuardVerdict.confidence)
            ).filter(
                ComputerControlGuardVerdict.created_at >= cutoff
            ).scalar(),
            default=0.0
        )

        # Average analysis duration (ms)
        avg_duration = self._safe_float(
            "cc_avg_analysis_duration",
            lambda: self.db.query(
                func.avg(ComputerControlGuardVerdict.analysis_duration_ms)
            ).filter(
                ComputerControlGuardVerdict.created_at >= cutoff
            ).scalar(),
            default=0.0
        )

        return {
            "total_verdicts": total,
            "by_verdict": verdict_counts,
            "avg_confidence": round(avg_confidence, 3),
            "avg_analysis_duration_ms": round(avg_duration, 1),
            "intervention_rate": self._calculate_rate(
                verdict_counts.get("flagged", 0) + verdict_counts.get("blocked", 0),
                total
            ) if total > 0 else 0.0,
        }

    def get_public_metrics(self, full_metrics: Dict[str, Any]) -> Dict[str, Any]:
        """
        Filter metrics to public-safe subset.

        Removes detailed breakdown, keeps high-level stats.
        """
        return {
            "time_range": full_metrics.get("time_range"),
            "sessions": {
                "total": full_metrics.get("sessions", {}).get("total", 0),
                "currently_active": full_metrics.get("sessions", {}).get("currently_active", 0),
            },
            "actions": {
                "total": full_metrics.get("actions", {}).get("total", 0),
                "block_rate": full_metrics.get("actions", {}).get("block_rate", 0),
            },
            "risk": {
                "auto_rate": full_metrics.get("risk", {}).get("auto_rate", 0),
            },
            "incidents": {
                "total": full_metrics.get("incidents", {}).get("total", 0),
                "resolution_rate": full_metrics.get("incidents", {}).get("resolution_rate", 0),
            },
        }
