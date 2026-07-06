"""
OAuth Analytics Service

Tracks OAuth events and provides analytics for MCP server OAuth integrations.

Use Cases:
- Track OAuth flow success/failure rates
- Monitor token refresh health
- Analyze scope usage patterns
- Audit OAuth activity for security
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, and_, desc

from modules.models import MCPOAuthEvent, MCPServerInstance, MCPOAuthProvider
from modules.log_handlers_utils import get_logger

logger = get_logger("oauth_analytics")


class OAuthAnalyticsService:
    """
    Service for tracking and analyzing OAuth events.

    Provides:
    - Event tracking for OAuth operations
    - Analytics queries for OAuth health
    - Scope usage analysis
    - Provider performance metrics
    """

    def __init__(self, db: Session, ecosystem_id: int = None):
        self.db = db
        self.ecosystem_id = ecosystem_id

    # =========================================================================
    # Event Tracking
    # =========================================================================

    def track_auth_initiated(
        self,
        mcp_instance_id: int,
        ecosystem_id: int,
        provider_id: int,
        user_id: int,
        scopes: List[str] = None
    ) -> MCPOAuthEvent:
        """Track when OAuth authorization flow is initiated."""
        event = MCPOAuthEvent(
            event_type="auth_initiated",
            mcp_instance_id=mcp_instance_id,
            ecosystem_id=ecosystem_id,
            provider_id=provider_id,
            user_id=user_id,
            success=True,
            scopes_requested=scopes or []
        )
        self.db.add(event)
        self.db.commit()
        logger.info(
            f"OAuth auth initiated for instance {mcp_instance_id}",
            extra={"ecosystem_id": ecosystem_id, "user_id": user_id}
        )
        return event

    def track_auth_completed(
        self,
        mcp_instance_id: int,
        ecosystem_id: int,
        provider_id: int,
        user_id: int,
        scopes_granted: List[str] = None,
        token_expires_at: datetime = None,
        has_refresh_token: bool = True,
        duration_ms: int = None
    ) -> MCPOAuthEvent:
        """Track successful OAuth authorization completion."""
        event = MCPOAuthEvent(
            event_type="auth_completed",
            mcp_instance_id=mcp_instance_id,
            ecosystem_id=ecosystem_id,
            provider_id=provider_id,
            user_id=user_id,
            success=True,
            scopes_granted=scopes_granted or [],
            token_expires_at=token_expires_at,
            has_refresh_token=has_refresh_token,
            duration_ms=duration_ms
        )
        self.db.add(event)
        self.db.commit()
        logger.info(
            f"OAuth auth completed for instance {mcp_instance_id}",
            extra={"ecosystem_id": ecosystem_id, "user_id": user_id}
        )
        return event

    def track_auth_failed(
        self,
        mcp_instance_id: Optional[int],
        ecosystem_id: int,
        provider_id: Optional[int],
        user_id: Optional[int],
        error_code: str,
        error_message: str,
        scopes_requested: List[str] = None,
        duration_ms: int = None
    ) -> MCPOAuthEvent:
        """Track OAuth authorization failure."""
        event = MCPOAuthEvent(
            event_type="auth_failed",
            mcp_instance_id=mcp_instance_id,
            ecosystem_id=ecosystem_id,
            provider_id=provider_id,
            user_id=user_id,
            success=False,
            error_code=error_code,
            error_message=error_message,
            scopes_requested=scopes_requested or [],
            duration_ms=duration_ms
        )
        self.db.add(event)
        self.db.commit()
        logger.warning(
            f"OAuth auth failed: {error_code} - {error_message}",
            extra={"ecosystem_id": ecosystem_id, "mcp_instance_id": mcp_instance_id}
        )
        return event

    def track_token_refresh_success(
        self,
        mcp_instance_id: int,
        ecosystem_id: int,
        provider_id: int,
        token_expires_at: datetime = None,
        has_new_refresh_token: bool = False,
        duration_ms: int = None
    ) -> MCPOAuthEvent:
        """Track successful token refresh."""
        event = MCPOAuthEvent(
            event_type="token_refresh_success",
            mcp_instance_id=mcp_instance_id,
            ecosystem_id=ecosystem_id,
            provider_id=provider_id,
            success=True,
            token_expires_at=token_expires_at,
            has_refresh_token=has_new_refresh_token,
            duration_ms=duration_ms
        )
        self.db.add(event)
        self.db.commit()
        logger.debug(
            f"OAuth token refreshed for instance {mcp_instance_id}",
            extra={"ecosystem_id": ecosystem_id}
        )
        return event

    def track_token_refresh_failed(
        self,
        mcp_instance_id: int,
        ecosystem_id: int,
        provider_id: int,
        error_code: str,
        error_message: str,
        duration_ms: int = None
    ) -> MCPOAuthEvent:
        """Track token refresh failure."""
        event = MCPOAuthEvent(
            event_type="token_refresh_failed",
            mcp_instance_id=mcp_instance_id,
            ecosystem_id=ecosystem_id,
            provider_id=provider_id,
            success=False,
            error_code=error_code,
            error_message=error_message,
            duration_ms=duration_ms
        )
        self.db.add(event)
        self.db.commit()
        logger.warning(
            f"OAuth token refresh failed for instance {mcp_instance_id}: {error_code}",
            extra={"ecosystem_id": ecosystem_id}
        )
        return event

    def track_token_revoked(
        self,
        mcp_instance_id: int,
        ecosystem_id: int,
        provider_id: int,
        user_id: int = None
    ) -> MCPOAuthEvent:
        """Track token revocation."""
        event = MCPOAuthEvent(
            event_type="token_revoked",
            mcp_instance_id=mcp_instance_id,
            ecosystem_id=ecosystem_id,
            provider_id=provider_id,
            user_id=user_id,
            success=True
        )
        self.db.add(event)
        self.db.commit()
        logger.info(
            f"OAuth token revoked for instance {mcp_instance_id}",
            extra={"ecosystem_id": ecosystem_id, "user_id": user_id}
        )
        return event

    def track_token_accessed(
        self,
        mcp_instance_id: int,
        ecosystem_id: int,
        success: bool = True,
        error_message: str = None
    ) -> MCPOAuthEvent:
        """Track when a token is accessed for use."""
        event = MCPOAuthEvent(
            event_type="token_accessed",
            mcp_instance_id=mcp_instance_id,
            ecosystem_id=ecosystem_id,
            success=success,
            error_message=error_message
        )
        self.db.add(event)
        # Don't commit for token_accessed - let caller batch if needed
        return event

    # =========================================================================
    # Analytics Queries
    # =========================================================================

    def get_oauth_health_summary(
        self,
        ecosystem_id: int = None,
        days: int = 7
    ) -> Dict[str, Any]:
        """
        Get OAuth health summary for an ecosystem or platform-wide.

        Returns:
            Dictionary with success rates, failure counts, and health indicators
        """
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = self.db.query(
            MCPOAuthEvent.event_type,
            MCPOAuthEvent.success,
            func.count(MCPOAuthEvent.id).label("count")
        ).filter(
            MCPOAuthEvent.timestamp >= since
        )

        if ecosystem_id:
            query = query.filter(MCPOAuthEvent.ecosystem_id == ecosystem_id)

        results = query.group_by(
            MCPOAuthEvent.event_type,
            MCPOAuthEvent.success
        ).all()

        # Aggregate by event type
        stats = {}
        for event_type, success, count in results:
            if event_type not in stats:
                stats[event_type] = {"success": 0, "failure": 0}
            if success:
                stats[event_type]["success"] = count
            else:
                stats[event_type]["failure"] = count

        # Calculate key metrics
        auth_attempts = stats.get("auth_initiated", {}).get("success", 0)
        auth_completed = stats.get("auth_completed", {}).get("success", 0)
        auth_failed = stats.get("auth_failed", {}).get("failure", 0)

        refresh_success = stats.get("token_refresh_success", {}).get("success", 0)
        refresh_failed = stats.get("token_refresh_failed", {}).get("failure", 0)

        return {
            "period_days": days,
            "ecosystem_id": ecosystem_id,
            "auth_flow": {
                "initiated": auth_attempts,
                "completed": auth_completed,
                "failed": auth_failed,
                "success_rate": auth_completed / auth_attempts if auth_attempts > 0 else 0
            },
            "token_refresh": {
                "success": refresh_success,
                "failed": refresh_failed,
                "success_rate": refresh_success / (refresh_success + refresh_failed) if (refresh_success + refresh_failed) > 0 else 1.0
            },
            "revocations": stats.get("token_revoked", {}).get("success", 0),
            "raw_stats": stats,
            "health_status": self._calculate_health_status(stats)
        }

    def _calculate_health_status(self, stats: Dict) -> str:
        """Calculate overall OAuth health status."""
        auth_completed = stats.get("auth_completed", {}).get("success", 0)
        auth_failed = stats.get("auth_failed", {}).get("failure", 0)
        refresh_failed = stats.get("token_refresh_failed", {}).get("failure", 0)

        total_failures = auth_failed + refresh_failed
        total_success = auth_completed + stats.get("token_refresh_success", {}).get("success", 0)

        if total_success == 0 and total_failures == 0:
            return "no_activity"

        failure_rate = total_failures / (total_success + total_failures) if (total_success + total_failures) > 0 else 0

        if failure_rate > 0.3:
            return "critical"
        elif failure_rate > 0.1:
            return "degraded"
        elif total_failures > 0:
            return "warning"
        else:
            return "healthy"

    def get_provider_stats(
        self,
        days: int = 30,
        ecosystem_id: int = None
    ) -> List[Dict[str, Any]]:
        """Get OAuth statistics broken down by provider."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = self.db.query(
            MCPOAuthProvider.name,
            MCPOAuthProvider.display_name,
            MCPOAuthEvent.event_type,
            MCPOAuthEvent.success,
            func.count(MCPOAuthEvent.id).label("count"),
            func.avg(MCPOAuthEvent.duration_ms).label("avg_duration_ms")
        ).join(
            MCPOAuthEvent, MCPOAuthEvent.provider_id == MCPOAuthProvider.id
        ).filter(
            MCPOAuthEvent.timestamp >= since
        )

        if ecosystem_id:
            query = query.filter(MCPOAuthEvent.ecosystem_id == ecosystem_id)

        results = query.group_by(
            MCPOAuthProvider.name,
            MCPOAuthProvider.display_name,
            MCPOAuthEvent.event_type,
            MCPOAuthEvent.success
        ).all()

        # Aggregate by provider
        provider_stats = {}
        for name, display_name, event_type, success, count, avg_duration in results:
            if name not in provider_stats:
                provider_stats[name] = {
                    "name": name,
                    "display_name": display_name,
                    "events": {},
                    "total_events": 0,
                    "success_count": 0,
                    "failure_count": 0,
                    "avg_duration_ms": []
                }

            if event_type not in provider_stats[name]["events"]:
                provider_stats[name]["events"][event_type] = {"success": 0, "failure": 0}

            if success:
                provider_stats[name]["events"][event_type]["success"] = count
                provider_stats[name]["success_count"] += count
            else:
                provider_stats[name]["events"][event_type]["failure"] = count
                provider_stats[name]["failure_count"] += count

            provider_stats[name]["total_events"] += count
            if avg_duration:
                provider_stats[name]["avg_duration_ms"].append(avg_duration)

        # Calculate averages
        for name, stats in provider_stats.items():
            durations = stats.pop("avg_duration_ms")
            stats["avg_duration_ms"] = sum(durations) / len(durations) if durations else None
            total = stats["success_count"] + stats["failure_count"]
            stats["success_rate"] = stats["success_count"] / total if total > 0 else 0

        return list(provider_stats.values())

    def get_scope_usage(
        self,
        days: int = 30,
        ecosystem_id: int = None
    ) -> Dict[str, int]:
        """Get OAuth scope usage statistics."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        query = self.db.query(MCPOAuthEvent.scopes_granted).filter(
            MCPOAuthEvent.timestamp >= since,
            MCPOAuthEvent.event_type == "auth_completed",
            MCPOAuthEvent.scopes_granted.isnot(None)
        )

        if ecosystem_id:
            query = query.filter(MCPOAuthEvent.ecosystem_id == ecosystem_id)

        results = query.all()

        # Count scope usage
        scope_counts = {}
        for (scopes,) in results:
            if scopes:
                for scope in scopes:
                    scope_counts[scope] = scope_counts.get(scope, 0) + 1

        return scope_counts

    def get_recent_failures(
        self,
        limit: int = 20,
        ecosystem_id: int = None
    ) -> List[Dict[str, Any]]:
        """Get recent OAuth failures for debugging."""
        query = self.db.query(MCPOAuthEvent).filter(
            MCPOAuthEvent.success == False,
            MCPOAuthEvent.event_type.in_(["auth_failed", "token_refresh_failed"])
        )

        if ecosystem_id:
            query = query.filter(MCPOAuthEvent.ecosystem_id == ecosystem_id)

        events = query.order_by(desc(MCPOAuthEvent.timestamp)).limit(limit).all()

        return [
            {
                "id": e.id,
                "event_type": e.event_type,
                "mcp_instance_id": e.mcp_instance_id,
                "ecosystem_id": e.ecosystem_id,
                "provider_id": e.provider_id,
                "error_code": e.error_code,
                "error_message": e.error_message,
                "timestamp": e.timestamp.isoformat() if e.timestamp else None
            }
            for e in events
        ]

    def get_instance_oauth_history(
        self,
        mcp_instance_id: int,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        """Get OAuth event history for a specific MCP instance."""
        events = self.db.query(MCPOAuthEvent).filter(
            MCPOAuthEvent.mcp_instance_id == mcp_instance_id
        ).order_by(desc(MCPOAuthEvent.timestamp)).limit(limit).all()

        return [
            {
                "id": e.id,
                "event_type": e.event_type,
                "success": e.success,
                "error_code": e.error_code,
                "error_message": e.error_message,
                "scopes_granted": e.scopes_granted,
                "duration_ms": e.duration_ms,
                "timestamp": e.timestamp.isoformat() if e.timestamp else None
            }
            for e in events
        ]

    def cleanup_old_events(
        self,
        days_to_keep: int = 90
    ) -> int:
        """
        Delete OAuth events older than specified days.

        Returns:
            Number of records deleted
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=days_to_keep)

        deleted = self.db.query(MCPOAuthEvent).filter(
            MCPOAuthEvent.timestamp < cutoff
        ).delete()
        self.db.commit()

        if deleted > 0:
            logger.info(f"Cleaned up {deleted} OAuth events older than {days_to_keep} days")

        return deleted


def get_oauth_analytics_service(db: Session, ecosystem_id: int = None) -> OAuthAnalyticsService:
    """Factory function to create an OAuthAnalyticsService instance."""
    return OAuthAnalyticsService(db, ecosystem_id)
