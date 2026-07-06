"""
Google API Quota Monitoring Service

Tracks and monitors API usage for Google services to prevent quota exhaustion.

Google API Quotas (standard):
- Calendar API: 1,000,000 queries/day, 100 queries/100 seconds/user
- Drive API: 1,000,000,000 queries/day, 1000 queries/100 seconds/user
- Gmail API: 250 quota units/second/user

This service provides:
- API call tracking per ecosystem
- Quota usage analytics
- Rate limit warnings
- Proactive quota monitoring
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from collections import defaultdict
from dataclasses import dataclass, field
from sqlalchemy.orm import Session
from sqlalchemy import func, and_

from modules.models import MCPOAuthEvent, MCPServerInstance, Ecosystem
from modules.log_handlers_utils import get_logger

logger = get_logger("google_quota")


@dataclass
class GoogleAPIQuota:
    """Quota configuration for a Google API."""
    name: str
    daily_limit: int
    rate_limit_queries: int  # Queries per rate_limit_seconds
    rate_limit_seconds: int = 100
    quota_unit: str = "query"


# Standard Google API quotas
GOOGLE_API_QUOTAS = {
    "calendar": GoogleAPIQuota(
        name="Google Calendar",
        daily_limit=1_000_000,
        rate_limit_queries=100,
        rate_limit_seconds=100,
    ),
    "drive": GoogleAPIQuota(
        name="Google Drive",
        daily_limit=1_000_000_000,
        rate_limit_queries=1000,
        rate_limit_seconds=100,
    ),
    "gmail": GoogleAPIQuota(
        name="Gmail",
        daily_limit=1_000_000,
        rate_limit_queries=250,
        rate_limit_seconds=1,
        quota_unit="unit",
    ),
    "sheets": GoogleAPIQuota(
        name="Google Sheets",
        daily_limit=500_000_000,
        rate_limit_queries=500,
        rate_limit_seconds=100,
    ),
}


@dataclass
class QuotaUsage:
    """Current quota usage for a Google API."""
    api_name: str
    daily_used: int = 0
    daily_limit: int = 0
    daily_remaining: int = 0
    daily_usage_percent: float = 0.0
    rate_window_used: int = 0
    rate_limit: int = 0
    rate_remaining: int = 0
    rate_usage_percent: float = 0.0
    is_near_daily_limit: bool = False
    is_near_rate_limit: bool = False
    last_reset: Optional[datetime] = None


@dataclass
class EcosystemQuotaSnapshot:
    """Quota usage snapshot for an ecosystem."""
    ecosystem_id: int
    ecosystem_name: str
    apis: Dict[str, QuotaUsage] = field(default_factory=dict)
    total_calls_today: int = 0
    health_status: str = "healthy"  # healthy, warning, critical


class GoogleQuotaService:
    """
    Service for monitoring Google API quota usage.

    Tracks API calls and provides quota analytics to prevent exceeding limits.
    """

    # Warning thresholds
    DAILY_WARNING_THRESHOLD = 0.8  # Warn at 80% daily usage
    DAILY_CRITICAL_THRESHOLD = 0.95  # Critical at 95% daily usage
    RATE_WARNING_THRESHOLD = 0.7  # Warn at 70% rate limit

    def __init__(self, db: Session):
        self.db = db
        # In-memory rate limiting windows (per ecosystem per API)
        self._rate_windows: Dict[str, List[datetime]] = defaultdict(list)

    def _get_rate_window_key(self, ecosystem_id: int, api_name: str) -> str:
        """Get cache key for rate window."""
        return f"{ecosystem_id}:{api_name}"

    def track_api_call(
        self,
        ecosystem_id: int,
        api_name: str,
        call_count: int = 1,
        quota_units: int = 1
    ) -> Dict[str, Any]:
        """
        Track a Google API call for quota monitoring.

        Args:
            ecosystem_id: Ecosystem making the call
            api_name: API being called (e.g., 'calendar', 'drive')
            call_count: Number of API calls (default 1)
            quota_units: Quota units consumed (default 1)

        Returns:
            Dict with quota status and any warnings
        """
        now = datetime.now(timezone.utc)

        # Add to rate window
        window_key = self._get_rate_window_key(ecosystem_id, api_name)
        self._rate_windows[window_key].append(now)

        # Clean old entries from rate window
        quota = GOOGLE_API_QUOTAS.get(api_name)
        if quota:
            cutoff = now - timedelta(seconds=quota.rate_limit_seconds)
            self._rate_windows[window_key] = [
                ts for ts in self._rate_windows[window_key]
                if ts > cutoff
            ]

        # Check rate limit
        rate_usage = len(self._rate_windows[window_key])
        rate_limit = quota.rate_limit_queries if quota else 100

        warnings = []

        if quota and rate_usage >= quota.rate_limit_queries * self.RATE_WARNING_THRESHOLD:
            warnings.append({
                "type": "rate_limit_warning",
                "api": api_name,
                "current": rate_usage,
                "limit": quota.rate_limit_queries,
                "percent": rate_usage / quota.rate_limit_queries * 100
            })
            logger.warning(
                f"Rate limit warning for {api_name} in ecosystem {ecosystem_id}: "
                f"{rate_usage}/{quota.rate_limit_queries} queries"
            )

        # Get daily usage
        daily_usage = self.get_daily_usage(ecosystem_id, api_name)

        if quota and daily_usage >= quota.daily_limit * self.DAILY_CRITICAL_THRESHOLD:
            warnings.append({
                "type": "daily_limit_critical",
                "api": api_name,
                "current": daily_usage,
                "limit": quota.daily_limit,
                "percent": daily_usage / quota.daily_limit * 100
            })
            logger.error(
                f"Daily quota critical for {api_name} in ecosystem {ecosystem_id}: "
                f"{daily_usage}/{quota.daily_limit} queries"
            )
        elif quota and daily_usage >= quota.daily_limit * self.DAILY_WARNING_THRESHOLD:
            warnings.append({
                "type": "daily_limit_warning",
                "api": api_name,
                "current": daily_usage,
                "limit": quota.daily_limit,
                "percent": daily_usage / quota.daily_limit * 100
            })
            logger.warning(
                f"Daily quota warning for {api_name} in ecosystem {ecosystem_id}: "
                f"{daily_usage}/{quota.daily_limit} queries"
            )

        return {
            "tracked": True,
            "api": api_name,
            "ecosystem_id": ecosystem_id,
            "rate_usage": rate_usage,
            "rate_limit": rate_limit,
            "daily_usage": daily_usage,
            "daily_limit": quota.daily_limit if quota else None,
            "warnings": warnings,
            "is_rate_limited": rate_usage >= rate_limit,
            "timestamp": now.isoformat()
        }

    def get_daily_usage(self, ecosystem_id: int, api_name: str) -> int:
        """
        Get daily API usage count from OAuth events.

        Counts token_accessed events as proxy for API calls.
        """
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        # Count OAuth events for this ecosystem today
        # We use token_accessed as a proxy for API calls
        count = self.db.query(func.count(MCPOAuthEvent.id)).filter(
            MCPOAuthEvent.ecosystem_id == ecosystem_id,
            MCPOAuthEvent.event_type == "token_accessed",
            MCPOAuthEvent.timestamp >= today_start
        ).scalar() or 0

        return count

    def get_quota_usage(
        self,
        ecosystem_id: int,
        api_name: str
    ) -> QuotaUsage:
        """Get current quota usage for a specific API."""
        quota = GOOGLE_API_QUOTAS.get(api_name)
        if not quota:
            return QuotaUsage(
                api_name=api_name,
                daily_limit=0,
                rate_limit=0
            )

        daily_used = self.get_daily_usage(ecosystem_id, api_name)
        daily_remaining = max(0, quota.daily_limit - daily_used)
        daily_usage_percent = (daily_used / quota.daily_limit * 100) if quota.daily_limit > 0 else 0

        window_key = self._get_rate_window_key(ecosystem_id, api_name)
        rate_window_used = len(self._rate_windows[window_key])
        rate_remaining = max(0, quota.rate_limit_queries - rate_window_used)
        rate_usage_percent = (rate_window_used / quota.rate_limit_queries * 100) if quota.rate_limit_queries > 0 else 0

        return QuotaUsage(
            api_name=api_name,
            daily_used=daily_used,
            daily_limit=quota.daily_limit,
            daily_remaining=daily_remaining,
            daily_usage_percent=daily_usage_percent,
            rate_window_used=rate_window_used,
            rate_limit=quota.rate_limit_queries,
            rate_remaining=rate_remaining,
            rate_usage_percent=rate_usage_percent,
            is_near_daily_limit=daily_usage_percent >= self.DAILY_WARNING_THRESHOLD * 100,
            is_near_rate_limit=rate_usage_percent >= self.RATE_WARNING_THRESHOLD * 100,
            last_reset=datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        )

    def get_ecosystem_quota_snapshot(
        self,
        ecosystem_id: int
    ) -> EcosystemQuotaSnapshot:
        """Get complete quota snapshot for an ecosystem."""
        ecosystem = self.db.query(Ecosystem).filter(
            Ecosystem.id == ecosystem_id
        ).first()

        ecosystem_name = ecosystem.name if ecosystem else f"Ecosystem {ecosystem_id}"

        apis = {}
        total_calls = 0
        has_warning = False
        has_critical = False

        for api_name in GOOGLE_API_QUOTAS.keys():
            usage = self.get_quota_usage(ecosystem_id, api_name)
            apis[api_name] = usage
            total_calls += usage.daily_used

            if usage.daily_usage_percent >= self.DAILY_CRITICAL_THRESHOLD * 100:
                has_critical = True
            elif usage.is_near_daily_limit or usage.is_near_rate_limit:
                has_warning = True

        health_status = "healthy"
        if has_critical:
            health_status = "critical"
        elif has_warning:
            health_status = "warning"

        return EcosystemQuotaSnapshot(
            ecosystem_id=ecosystem_id,
            ecosystem_name=ecosystem_name,
            apis=apis,
            total_calls_today=total_calls,
            health_status=health_status
        )

    def get_platform_quota_summary(self) -> Dict[str, Any]:
        """Get platform-wide quota summary across all ecosystems."""
        # Get all ecosystems with OAuth activity
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        active_ecosystems = self.db.query(MCPOAuthEvent.ecosystem_id).filter(
            MCPOAuthEvent.timestamp >= today_start
        ).distinct().all()

        ecosystem_ids = [e[0] for e in active_ecosystems]

        snapshots = []
        total_calls = 0
        critical_count = 0
        warning_count = 0

        for eco_id in ecosystem_ids:
            snapshot = self.get_ecosystem_quota_snapshot(eco_id)
            snapshots.append(snapshot)
            total_calls += snapshot.total_calls_today

            if snapshot.health_status == "critical":
                critical_count += 1
            elif snapshot.health_status == "warning":
                warning_count += 1

        platform_health = "healthy"
        if critical_count > 0:
            platform_health = "critical"
        elif warning_count > 0:
            platform_health = "warning"

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "platform_health": platform_health,
            "total_calls_today": total_calls,
            "active_ecosystems": len(ecosystem_ids),
            "critical_ecosystems": critical_count,
            "warning_ecosystems": warning_count,
            "ecosystems": [
                {
                    "id": s.ecosystem_id,
                    "name": s.ecosystem_name,
                    "health": s.health_status,
                    "total_calls": s.total_calls_today
                }
                for s in snapshots
            ],
            "api_totals": {
                api_name: sum(s.apis.get(api_name, QuotaUsage(api_name)).daily_used for s in snapshots)
                for api_name in GOOGLE_API_QUOTAS.keys()
            }
        }

    def check_quota_before_call(
        self,
        ecosystem_id: int,
        api_name: str
    ) -> Dict[str, Any]:
        """
        Check if an API call can be made without exceeding quotas.

        Returns:
            Dict with can_proceed flag and any warnings
        """
        usage = self.get_quota_usage(ecosystem_id, api_name)

        can_proceed = True
        reason = None

        if usage.daily_remaining <= 0:
            can_proceed = False
            reason = "daily_quota_exceeded"
        elif usage.rate_remaining <= 0:
            can_proceed = False
            reason = "rate_limit_exceeded"

        return {
            "can_proceed": can_proceed,
            "reason": reason,
            "usage": {
                "daily": {
                    "used": usage.daily_used,
                    "remaining": usage.daily_remaining,
                    "limit": usage.daily_limit
                },
                "rate": {
                    "used": usage.rate_window_used,
                    "remaining": usage.rate_remaining,
                    "limit": usage.rate_limit
                }
            },
            "warnings": {
                "near_daily_limit": usage.is_near_daily_limit,
                "near_rate_limit": usage.is_near_rate_limit
            }
        }

    def get_quota_health_check(self) -> Dict[str, Any]:
        """
        Run a health check on Google API quotas.

        Returns summary suitable for monitoring dashboards.
        """
        summary = self.get_platform_quota_summary()

        return {
            "service": "google_api_quota",
            "status": summary["platform_health"],
            "timestamp": summary["timestamp"],
            "metrics": {
                "total_calls_today": summary["total_calls_today"],
                "active_ecosystems": summary["active_ecosystems"],
                "critical_ecosystems": summary["critical_ecosystems"],
                "warning_ecosystems": summary["warning_ecosystems"]
            },
            "api_usage": summary["api_totals"],
            "requires_attention": summary["platform_health"] != "healthy"
        }


def get_google_quota_service(db: Session) -> GoogleQuotaService:
    """Factory function to create a GoogleQuotaService instance."""
    return GoogleQuotaService(db)
