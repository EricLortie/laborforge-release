"""
Alert Context Service

Provides formatted system alerts/notices for injection into agent prompts.
Enables agents to be aware of active platform issues, maintenance windows,
and other notices when making decisions.

Usage:
    from modules.services.alert_context_service import AlertContextService

    service = AlertContextService(db)
    context = service.get_alert_context_for_agent(ecosystem_id=123)
    # Returns formatted string for prompt injection, or None if no alerts
"""

import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from sqlalchemy import or_, desc

logger = logging.getLogger(__name__)


class AlertContextService:
    """
    Service for formatting system alerts/notices for agent consumption.

    Designed to be called from ConversationContextBuilder or task execution
    to inject active alerts into agent prompts.
    """

    # Severity order for sorting (higher = more important)
    SEVERITY_ORDER = {
        "critical": 4,
        "error": 3,
        "warning": 2,
        "info": 1,
    }

    # Default limits
    DEFAULT_MAX_ALERTS = 5
    DEFAULT_MAX_CHARS_PER_ALERT = 200

    def __init__(self, db: Session):
        self.db = db

    def get_active_alerts(
        self,
        ecosystem_id: Optional[int] = None,
        min_severity: str = "info",
        limit: int = DEFAULT_MAX_ALERTS,
        include_dismissed: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Fetch active alerts/notices for the given ecosystem.

        Args:
            ecosystem_id: Ecosystem to fetch alerts for. None = platform-wide only.
            min_severity: Minimum severity to include (info, warning, error, critical)
            limit: Maximum number of alerts to return
            include_dismissed: Whether to include notices that have been dismissed

        Returns:
            List of alert dictionaries sorted by severity (highest first) then priority
        """
        from modules.models import SitewideNotice

        now = datetime.now(timezone.utc)

        query = self.db.query(SitewideNotice).filter(
            SitewideNotice.is_active == True,
            or_(SitewideNotice.expires_at.is_(None), SitewideNotice.expires_at > now),
            or_(SitewideNotice.starts_at.is_(None), SitewideNotice.starts_at <= now)
        )

        # Platform-wide + ecosystem-specific
        if ecosystem_id is not None:
            query = query.filter(
                or_(
                    SitewideNotice.ecosystem_id.is_(None),
                    SitewideNotice.ecosystem_id == ecosystem_id
                )
            )
        else:
            query = query.filter(SitewideNotice.ecosystem_id.is_(None))

        # Filter by minimum severity
        min_severity_order = self.SEVERITY_ORDER.get(min_severity.lower(), 1)
        severity_filters = [
            sev for sev, order in self.SEVERITY_ORDER.items()
            if order >= min_severity_order
        ]
        if severity_filters:
            query = query.filter(SitewideNotice.severity.in_(severity_filters))

        # Order by priority (higher first), then created_at (newest first)
        query = query.order_by(
            desc(SitewideNotice.priority),
            desc(SitewideNotice.created_at)
        )

        notices = query.limit(limit).all()

        # Convert to dicts and sort by severity
        alerts = []
        for notice in notices:
            alerts.append({
                "id": notice.id,
                "title": notice.title,
                "message": notice.message,
                "severity": notice.severity or "info",
                "priority": notice.priority or 0,
                "notice_type": notice.notice_type,
                "created_at": notice.created_at.isoformat() if notice.created_at else None,
                "created_by_agent_id": notice.created_by_agent_id,
            })

        # Sort by severity (descending) then priority (descending)
        alerts.sort(
            key=lambda a: (
                -self.SEVERITY_ORDER.get(a["severity"], 0),
                -(a["priority"] or 0)
            )
        )

        return alerts[:limit]

    def format_alert_for_prompt(
        self,
        alert: Dict[str, Any],
        max_chars: int = DEFAULT_MAX_CHARS_PER_ALERT,
    ) -> str:
        """
        Format a single alert for inclusion in an agent prompt.

        Args:
            alert: Alert dictionary from get_active_alerts()
            max_chars: Maximum characters for the message portion

        Returns:
            Formatted alert string
        """
        severity = (alert.get("severity") or "info").upper()
        title = alert.get("title") or "Untitled Alert"
        message = alert.get("message") or ""

        # Truncate message if needed
        if len(message) > max_chars:
            message = message[:max_chars - 3] + "..."

        # Format: [SEVERITY] Title: Message
        if message:
            return f"[{severity}] {title}: {message}"
        return f"[{severity}] {title}"

    def get_alert_context_for_agent(
        self,
        ecosystem_id: Optional[int] = None,
        min_severity: str = "warning",
        max_alerts: int = DEFAULT_MAX_ALERTS,
        include_instructions: bool = True,
    ) -> Optional[str]:
        """
        Get formatted alert context for injection into agent prompts.

        This is the main method to call from ConversationContextBuilder or
        task execution.

        Args:
            ecosystem_id: Ecosystem to fetch alerts for
            min_severity: Minimum severity to include (default: warning)
            max_alerts: Maximum number of alerts to include
            include_instructions: Whether to include guidance on how to use the alerts

        Returns:
            Formatted string for prompt injection, or None if no alerts
        """
        try:
            alerts = self.get_active_alerts(
                ecosystem_id=ecosystem_id,
                min_severity=min_severity,
                limit=max_alerts,
            )

            if not alerts:
                return None

            lines = ["## Active System Alerts", ""]

            if include_instructions:
                lines.append(
                    "The following system alerts are currently active. "
                    "Consider these when deciding whether to create new alerts "
                    "(avoid duplicates) and when diagnosing issues:"
                )
                lines.append("")

            for alert in alerts:
                lines.append(f"- {self.format_alert_for_prompt(alert)}")

            lines.append("")

            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Failed to fetch alert context: {e}")
            return None

    def has_recent_similar_alert(
        self,
        ecosystem_id: Optional[int],
        title_contains: str,
        hours: float = 4.0,
    ) -> bool:
        """
        Check if there's a recent alert with similar title.

        Useful for agents to check before creating new alerts.

        Args:
            ecosystem_id: Ecosystem to check
            title_contains: Substring to look for in title (case-insensitive)
            hours: How far back to look

        Returns:
            True if a similar alert exists
        """
        from modules.models import SitewideNotice
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

        query = self.db.query(SitewideNotice).filter(
            SitewideNotice.is_active == True,
            SitewideNotice.created_at >= cutoff,
            SitewideNotice.title.ilike(f"%{title_contains}%")
        )

        if ecosystem_id is not None:
            query = query.filter(
                or_(
                    SitewideNotice.ecosystem_id.is_(None),
                    SitewideNotice.ecosystem_id == ecosystem_id
                )
            )

        return query.first() is not None


def get_alert_context(
    db: Session,
    ecosystem_id: Optional[int] = None,
    min_severity: str = "warning",
) -> Optional[str]:
    """
    Convenience function to get alert context for an ecosystem.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        min_severity: Minimum severity level

    Returns:
        Formatted alert context string or None
    """
    service = AlertContextService(db)
    return service.get_alert_context_for_agent(
        ecosystem_id=ecosystem_id,
        min_severity=min_severity,
    )
