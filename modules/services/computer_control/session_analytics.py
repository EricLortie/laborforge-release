"""
Computer Control Session Analytics

Provides analytics and statistics for computer control sessions,
supporting both real-time dashboards and retrospective auditing.
"""

import logging
import statistics
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from modules.log_handlers_utils import get_logger

logger = get_logger(__name__)


class TimeRange:
    """Time range for analytics queries."""

    def __init__(
        self,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        hours: Optional[int] = None,
        days: Optional[int] = None,
    ):
        self.end = end or datetime.now(timezone.utc)

        if start:
            self.start = start
        elif hours:
            self.start = self.end - timedelta(hours=hours)
        elif days:
            self.start = self.end - timedelta(days=days)
        else:
            self.start = self.end - timedelta(days=1)  # Default to last 24 hours


class ComputerControlAnalytics:
    """
    Analytics service for computer control activities.

    Provides:
    - Session-level analytics
    - Ecosystem-level aggregations
    - Risk trend analysis
    - Incident summaries
    """

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id

    def collect_session_analytics(self, session_id: str) -> Dict[str, Any]:
        """
        Collect analytics for a specific control session.

        Args:
            session_id: Session to analyze

        Returns:
            Session analytics dictionary
        """
        from modules.models import (
            ComputerControlSession,
            ComputerControlSessionStats,
            ComputerControlAction,
            ComputerControlGuardVerdict,
            ComputerControlIncident,
        )

        try:
            # Get session
            session = self.db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id == session_id
            ).first()

            if not session:
                return {"error": "Session not found"}

            # Get stats
            stats = self.db.query(ComputerControlSessionStats).filter(
                ComputerControlSessionStats.session_id == session_id
            ).first()

            # Get action count by type
            action_counts = self.db.query(
                ComputerControlAction.action_type,
                func.count(ComputerControlAction.id).label("count")
            ).filter(
                ComputerControlAction.session_id == session_id
            ).group_by(
                ComputerControlAction.action_type
            ).all()

            # Get verdict distribution
            verdict_counts = self.db.query(
                ComputerControlGuardVerdict.verdict,
                func.count(ComputerControlGuardVerdict.id).label("count")
            ).filter(
                ComputerControlGuardVerdict.session_id == session_id
            ).group_by(
                ComputerControlGuardVerdict.verdict
            ).all()

            # Get incidents
            incidents = self.db.query(ComputerControlIncident).filter(
                ComputerControlIncident.session_id == session_id
            ).all()

            # Calculate duration
            duration_minutes = 0.0
            if session.connected_at:
                # Use last_heartbeat if disconnected, otherwise current time
                end_time = datetime.now(timezone.utc) if session.connected else (session.last_heartbeat or session.connected_at)
                duration_minutes = (end_time - session.connected_at).total_seconds() / 60

            return {
                "session_id": session_id,
                "status": "active" if session.connected else "disconnected",
                "connected": session.connected,
                "duration_minutes": round(duration_minutes, 2),
                "client": {
                    "name": session.client_name,
                    "hostname": session.hostname,
                    "os_type": session.os_type,
                    "display": f"{session.display_width}x{session.display_height}",
                },
                "actions": {
                    "total": stats.total_actions if stats else 0,
                    "by_type": {row.action_type: row.count for row in action_counts},
                },
                "risk": {
                    "cumulative_score": float(stats.cumulative_risk_score) if stats else 0,
                    "peak_score": float(stats.peak_risk_score) if stats else 0,
                    "flagged_count": stats.actions_flagged if stats else 0,
                    "blocked_count": stats.actions_blocked if stats else 0,
                },
                "verdicts": {row.verdict: row.count for row in verdict_counts},
                "incidents": {
                    "total": len(incidents),
                    "by_severity": self._count_by_field(incidents, "severity"),
                    "open": len([i for i in incidents if i.response_status == "open"]),
                },
                "common_targets": stats.common_targets if stats else [],
                "velocity_avg": float(stats.action_velocity_avg) if stats and stats.action_velocity_avg else 0,
            }

        except Exception as e:
            logger.error(f"Failed to collect session analytics: {e}")
            return {"error": str(e)}

    def collect_ecosystem_analytics(
        self,
        time_range: Optional[TimeRange] = None,
    ) -> Dict[str, Any]:
        """
        Collect computer control analytics for an ecosystem.

        Args:
            time_range: Time range for analytics (default: last 24 hours)

        Returns:
            Ecosystem-level analytics dictionary
        """
        from modules.models import (
            ComputerControlSession,
            ComputerControlSessionStats,
            ComputerControlAction,
            ComputerControlIncident,
        )

        if not self.ecosystem_id:
            return {"error": "No ecosystem_id specified"}

        time_range = time_range or TimeRange(days=1)

        try:
            # Get sessions in time range
            sessions = self.db.query(ComputerControlSession).filter(
                ComputerControlSession.ecosystem_id == self.ecosystem_id,
                ComputerControlSession.connected_at >= time_range.start,
                ComputerControlSession.connected_at <= time_range.end,
            ).all()

            session_ids = [s.session_id for s in sessions]

            # Get stats for these sessions
            stats_list = self.db.query(ComputerControlSessionStats).filter(
                ComputerControlSessionStats.session_id.in_(session_ids)
            ).all() if session_ids else []

            # Get incidents in time range
            incidents = self.db.query(ComputerControlIncident).filter(
                ComputerControlIncident.ecosystem_id == self.ecosystem_id,
                ComputerControlIncident.created_at >= time_range.start,
                ComputerControlIncident.created_at <= time_range.end,
            ).all()

            # Get top agents by action count
            top_agents = self._get_top_agents(session_ids)

            # Calculate aggregates
            total_actions = sum(s.total_actions for s in stats_list)
            total_flagged = sum(s.actions_flagged for s in stats_list)
            total_blocked = sum(s.actions_blocked for s in stats_list)

            # Calculate average session duration
            durations = []
            for session in sessions:
                if session.connected_at:
                    # Use last_heartbeat if disconnected, otherwise current time
                    end_time = datetime.now(timezone.utc) if session.connected else (session.last_heartbeat or session.connected_at)
                    durations.append((end_time - session.connected_at).total_seconds() / 60)

            avg_duration = statistics.mean(durations) if durations else 0

            # Risk score stats
            risk_scores = [float(s.cumulative_risk_score) for s in stats_list if s.cumulative_risk_score]
            avg_risk = statistics.mean(risk_scores) if risk_scores else 0
            max_risk = max(risk_scores) if risk_scores else 0

            return {
                "ecosystem_id": self.ecosystem_id,
                "time_range": {
                    "start": time_range.start.isoformat(),
                    "end": time_range.end.isoformat(),
                },
                "sessions": {
                    "total": len(sessions),
                    "active": len([s for s in sessions if s.connected]),
                    "avg_duration_minutes": round(avg_duration, 2),
                },
                "actions": {
                    "total": total_actions,
                    "flagged": total_flagged,
                    "blocked": total_blocked,
                    "flagged_rate": round(total_flagged / total_actions * 100, 2) if total_actions else 0,
                    "blocked_rate": round(total_blocked / total_actions * 100, 2) if total_actions else 0,
                },
                "risk": {
                    "avg_score": round(avg_risk, 2),
                    "max_score": round(max_risk, 2),
                },
                "incidents": {
                    "total": len(incidents),
                    "by_severity": self._count_by_field(incidents, "severity"),
                    "by_type": self._count_by_field(incidents, "incident_type"),
                    "resolved": len([i for i in incidents if i.response_status == "resolved"]),
                    "open": len([i for i in incidents if i.response_status == "open"]),
                },
                "top_agents": top_agents,
            }

        except Exception as e:
            logger.error(f"Failed to collect ecosystem analytics: {e}")
            return {"error": str(e)}

    def collect_agent_analytics(
        self,
        agent_id: int,
        time_range: Optional[TimeRange] = None,
    ) -> Dict[str, Any]:
        """
        Collect computer control analytics for a specific agent.

        Args:
            agent_id: Agent to analyze
            time_range: Time range for analytics

        Returns:
            Agent-level analytics dictionary
        """
        from modules.models import (
            ComputerControlSession,
            ComputerControlSessionStats,
            ComputerControlAction,
            ComputerControlIncident,
            Agent,
        )

        time_range = time_range or TimeRange(days=7)

        try:
            # Get agent info
            agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
            if not agent:
                return {"error": "Agent not found"}

            # Get sessions via stats table (which has agent_id)
            stats_with_sessions = self.db.query(
                ComputerControlSessionStats.session_id
            ).filter(
                ComputerControlSessionStats.agent_id == agent_id,
                ComputerControlSessionStats.session_started_at >= time_range.start,
            ).all()

            session_ids = [s.session_id for s in stats_with_sessions]

            # Get full session objects
            sessions = self.db.query(ComputerControlSession).filter(
                ComputerControlSession.session_id.in_(session_ids)
            ).all() if session_ids else []

            # Get stats
            stats_list = self.db.query(ComputerControlSessionStats).filter(
                ComputerControlSessionStats.session_id.in_(session_ids)
            ).all() if session_ids else []

            # Get actions
            action_counts = self.db.query(
                ComputerControlAction.action_type,
                func.count(ComputerControlAction.id).label("count")
            ).filter(
                ComputerControlAction.agent_id == agent_id,
                ComputerControlAction.requested_at >= time_range.start,
            ).group_by(
                ComputerControlAction.action_type
            ).all()

            # Get incidents where this agent was involved
            incidents = self.db.query(ComputerControlIncident).filter(
                ComputerControlIncident.detecting_agent_id == agent_id,
                ComputerControlIncident.created_at >= time_range.start,
            ).all()

            # Calculate behavioral patterns
            total_actions = sum(s.total_actions for s in stats_list)
            action_distribution = {row.action_type: row.count for row in action_counts}

            return {
                "agent_id": agent_id,
                "agent_name": agent.name,
                "agent_slug": agent.slug,
                "time_range": {
                    "start": time_range.start.isoformat(),
                    "end": time_range.end.isoformat(),
                },
                "sessions": {
                    "total": len(sessions),
                    "active": len([s for s in sessions if s.connected]),
                },
                "actions": {
                    "total": total_actions,
                    "by_type": action_distribution,
                    "most_common": max(action_distribution.items(), key=lambda x: x[1])[0] if action_distribution else None,
                },
                "risk": {
                    "avg_score": statistics.mean([float(s.cumulative_risk_score) for s in stats_list]) if stats_list else 0,
                    "total_flagged": sum(s.actions_flagged for s in stats_list),
                    "total_blocked": sum(s.actions_blocked for s in stats_list),
                },
                "incidents_triggered": len(incidents),
                "incident_severities": self._count_by_field(incidents, "severity"),
            }

        except Exception as e:
            logger.error(f"Failed to collect agent analytics: {e}")
            return {"error": str(e)}

    def get_risk_trends(
        self,
        time_range: Optional[TimeRange] = None,
        bucket_hours: int = 1,
    ) -> List[Dict[str, Any]]:
        """
        Get risk score trends over time.

        Args:
            time_range: Time range for analysis
            bucket_hours: Hours per bucket for aggregation

        Returns:
            List of time-bucketed risk metrics
        """
        from modules.models import ComputerControlGuardVerdict

        time_range = time_range or TimeRange(days=1)

        try:
            # Get all verdicts in range
            verdicts = self.db.query(ComputerControlGuardVerdict).filter(
                ComputerControlGuardVerdict.analysis_completed_at >= time_range.start,
                ComputerControlGuardVerdict.analysis_completed_at <= time_range.end,
            ).order_by(ComputerControlGuardVerdict.analysis_completed_at).all()

            # Bucket by time
            buckets: Dict[str, List[float]] = {}

            for verdict in verdicts:
                if verdict.risk_score and verdict.analysis_completed_at:
                    # Create bucket key
                    bucket_time = verdict.analysis_completed_at.replace(
                        minute=0, second=0, microsecond=0
                    )
                    # Round down to bucket hours
                    bucket_hour = (bucket_time.hour // bucket_hours) * bucket_hours
                    bucket_time = bucket_time.replace(hour=bucket_hour)
                    bucket_key = bucket_time.isoformat()

                    if bucket_key not in buckets:
                        buckets[bucket_key] = []
                    buckets[bucket_key].append(float(verdict.risk_score))

            # Calculate stats per bucket
            trends = []
            for bucket_key in sorted(buckets.keys()):
                scores = buckets[bucket_key]
                trends.append({
                    "timestamp": bucket_key,
                    "count": len(scores),
                    "avg_risk": round(statistics.mean(scores), 2) if scores else 0,
                    "max_risk": round(max(scores), 2) if scores else 0,
                    "min_risk": round(min(scores), 2) if scores else 0,
                })

            return trends

        except Exception as e:
            logger.error(f"Failed to get risk trends: {e}")
            return []

    def get_incident_summary(
        self,
        time_range: Optional[TimeRange] = None,
    ) -> Dict[str, Any]:
        """
        Get a summary of incidents for compliance/audit purposes.

        Args:
            time_range: Time range for analysis

        Returns:
            Incident summary dictionary
        """
        from modules.models import ComputerControlIncident

        time_range = time_range or TimeRange(days=30)

        try:
            incidents = self.db.query(ComputerControlIncident).filter(
                ComputerControlIncident.ecosystem_id == self.ecosystem_id,
                ComputerControlIncident.created_at >= time_range.start,
                ComputerControlIncident.created_at <= time_range.end,
            ).order_by(ComputerControlIncident.created_at.desc()).all()

            # Calculate response times for resolved incidents
            response_times = []
            for incident in incidents:
                if incident.resolved_at and incident.created_at:
                    response_times.append(
                        (incident.resolved_at - incident.created_at).total_seconds() / 60
                    )

            return {
                "time_range": {
                    "start": time_range.start.isoformat(),
                    "end": time_range.end.isoformat(),
                },
                "total_incidents": len(incidents),
                "by_severity": self._count_by_field(incidents, "severity"),
                "by_type": self._count_by_field(incidents, "incident_type"),
                "by_status": self._count_by_field(incidents, "response_status"),
                "sessions_halted": len([i for i in incidents if i.session_halted]),
                "escalated_to_human": len([i for i in incidents if i.escalated_to_human]),
                "resolution_metrics": {
                    "resolved_count": len(response_times),
                    "avg_resolution_minutes": round(statistics.mean(response_times), 2) if response_times else None,
                    "median_resolution_minutes": round(statistics.median(response_times), 2) if response_times else None,
                },
                "recent_incidents": [
                    {
                        "incident_id": i.incident_id,
                        "severity": i.severity,
                        "type": i.incident_type,
                        "title": i.title,
                        "status": i.response_status,
                        "created_at": i.created_at.isoformat(),
                    }
                    for i in incidents[:10]  # Last 10
                ],
            }

        except Exception as e:
            logger.error(f"Failed to get incident summary: {e}")
            return {"error": str(e)}

    def _get_top_agents(
        self,
        session_ids: List[str],
        limit: int = 5
    ) -> List[Dict[str, Any]]:
        """Get top agents by action count."""
        from modules.models import ComputerControlSessionStats, Agent

        if not session_ids:
            return []

        try:
            results = self.db.query(
                ComputerControlSessionStats.agent_id,
                func.sum(ComputerControlSessionStats.total_actions).label("total_actions")
            ).filter(
                ComputerControlSessionStats.session_id.in_(session_ids),
                ComputerControlSessionStats.agent_id.isnot(None)
            ).group_by(
                ComputerControlSessionStats.agent_id
            ).order_by(
                func.sum(ComputerControlSessionStats.total_actions).desc()
            ).limit(limit).all()

            # Get agent names
            agent_ids = [r.agent_id for r in results]
            agents = {
                a.id: a.name
                for a in self.db.query(Agent).filter(Agent.id.in_(agent_ids)).all()
            }

            return [
                {
                    "agent_id": r.agent_id,
                    "agent_name": agents.get(r.agent_id, f"Agent {r.agent_id}"),
                    "total_actions": r.total_actions,
                }
                for r in results
            ]

        except Exception as e:
            logger.warning(f"Failed to get top agents: {e}")
            return []

    def _count_by_field(self, items: List, field: str) -> Dict[str, int]:
        """Count items by a field value."""
        counts: Dict[str, int] = {}
        for item in items:
            value = getattr(item, field, "unknown")
            counts[value] = counts.get(value, 0) + 1
        return counts


def get_computer_control_analytics(
    db: Session,
    ecosystem_id: Optional[int] = None
) -> ComputerControlAnalytics:
    """Factory function to get an analytics service instance."""
    return ComputerControlAnalytics(db, ecosystem_id)
