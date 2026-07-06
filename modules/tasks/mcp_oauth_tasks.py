"""
MCP OAuth Background Tasks

Handles automatic token refresh for MCP servers that use OAuth authentication.

Tasks:
- refresh_mcp_oauth_tokens: Refresh tokens for a specific MCP instance
- refresh_all_expiring_tokens: Batch refresh for all instances with expiring tokens
- cleanup_expired_oauth_states: Clean up expired authorization states
"""

import logging
import asyncio
import os
from datetime import datetime, timedelta
from typing import Optional

from celery import shared_task
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.tasks.base import DatabaseTask
from modules.models import MCPServerInstance, MCPServerDefinition
from modules.celery_app import celery_app

logger = logging.getLogger(__name__)


def is_google_oauth_configured() -> bool:
    """Check if Google OAuth is configured (client ID and secret set)."""
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "")
    return bool(client_id and client_secret and client_id != "placeholder")


# ============================================================================
# Token Refresh Tasks
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="mcp_oauth.refresh_tokens",
    max_retries=3,
    default_retry_delay=60,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=1800,  # 30 minutes max
    retry_jitter=True
)
def refresh_mcp_oauth_tokens(self, instance_id: int) -> dict:
    """
    Refresh OAuth tokens for a specific MCP server instance.

    Args:
        instance_id: ID of the MCPServerInstance to refresh

    Returns:
        Dict with refresh status
    """
    from modules.mcp.oauth_service import MCPOAuthService

    db = self.db

    instance = db.query(MCPServerInstance).filter(
        MCPServerInstance.id == instance_id
    ).first()

    if not instance:
        logger.warning(f"MCP instance {instance_id} not found for token refresh")
        return {"success": False, "error": "instance_not_found"}

    if not instance.definition or instance.definition.auth_type != 'oauth':
        return {"success": False, "error": "not_oauth_instance"}

    if instance.oauth_status not in ['authenticated', 'expired']:
        return {
            "success": False,
            "error": "cannot_refresh",
            "oauth_status": instance.oauth_status
        }

    service = MCPOAuthService(db)

    # Run async refresh
    result = asyncio.run(service.refresh_tokens(instance))

    if result['success']:
        logger.info(f"Successfully refreshed OAuth tokens for MCP instance {instance_id}")
    else:
        logger.warning(
            f"Failed to refresh OAuth tokens for MCP instance {instance_id}: "
            f"{result.get('error', 'unknown')}"
        )

        # If it's a permanent failure (not transient), don't retry
        if result.get('error') in ['no_refresh_token', 'refresh_not_supported', 'not_oauth']:
            return result

        # Otherwise retry
        if self.request.retries < self.max_retries:
            raise self.retry(
                exc=Exception(result.get('error_description', result['error']))
            )

    return result


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="mcp_oauth.refresh_all_expiring",
    max_retries=1
)
def refresh_all_expiring_tokens(
    self,
    threshold_minutes: int = 15,
    ecosystem_id: Optional[int] = None
) -> dict:
    """
    Batch refresh OAuth tokens for all MCP instances with expiring tokens.

    This task should be scheduled to run periodically (e.g., every 10 minutes).

    Args:
        threshold_minutes: Refresh tokens expiring within this threshold
        ecosystem_id: Optional filter by ecosystem (None = all ecosystems)

    Returns:
        Dict with batch refresh results
    """
    from modules.mcp.oauth_service import MCPOAuthService

    db = self.db

    # Query instances that need refresh
    query = db.query(MCPServerInstance).join(MCPServerDefinition).filter(
        MCPServerDefinition.auth_type == 'oauth',
        MCPServerInstance.enabled == True,
        MCPServerInstance.oauth_status.in_(['authenticated', 'expired'])
    )

    if ecosystem_id:
        query = query.filter(MCPServerInstance.ecosystem_id == ecosystem_id)

    instances = query.all()

    if not instances:
        return {"success": True, "checked": 0, "refreshed": 0}

    service = MCPOAuthService(db)
    refreshed = 0
    failed = 0
    skipped = 0

    for instance in instances:
        try:
            # Check if token is expiring soon
            if not service.is_token_expiring_soon(instance, threshold_minutes):
                skipped += 1
                continue

            # Dispatch individual refresh task for async processing
            # This allows better retry handling and load distribution
            refresh_mcp_oauth_tokens.delay(instance.id)
            refreshed += 1

        except Exception as e:
            logger.error(f"Error checking token expiry for instance {instance.id}: {e}")
            failed += 1

    logger.info(
        f"Token refresh batch: checked={len(instances)}, "
        f"queued={refreshed}, skipped={skipped}, failed={failed}"
    )

    return {
        "success": True,
        "checked": len(instances),
        "refreshed": refreshed,
        "skipped": skipped,
        "failed": failed
    }


# ============================================================================
# Cleanup Tasks
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="mcp_oauth.cleanup_expired_states",
    max_retries=1
)
def cleanup_expired_oauth_states(self) -> dict:
    """
    Clean up expired OAuth state records.

    This task should be scheduled to run periodically (e.g., every hour).

    Returns:
        Dict with cleanup results
    """
    from modules.mcp.oauth_service import MCPOAuthService

    db = self.db
    service = MCPOAuthService(db)

    deleted = service.cleanup_expired_states()

    return {
        "success": True,
        "deleted": deleted
    }


# ============================================================================
# Health Check Task
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="mcp_oauth.health_check"
)
def check_oauth_health(self, ecosystem_id: Optional[int] = None) -> dict:
    """
    Check OAuth health for MCP instances.

    Reports on instances that need attention (expired, needs_auth, error).

    Args:
        ecosystem_id: Optional filter by ecosystem

    Returns:
        Dict with health status
    """
    db = self.db

    query = db.query(MCPServerInstance).join(MCPServerDefinition).filter(
        MCPServerDefinition.auth_type == 'oauth'
    )

    if ecosystem_id:
        query = query.filter(MCPServerInstance.ecosystem_id == ecosystem_id)

    instances = query.all()

    status_counts = {
        'authenticated': 0,
        'expired': 0,
        'needs_auth': 0,
        'error': 0,
        'not_required': 0
    }

    issues = []

    for instance in instances:
        status = instance.oauth_status
        status_counts[status] = status_counts.get(status, 0) + 1

        if status in ['expired', 'needs_auth', 'error']:
            issues.append({
                'instance_id': instance.id,
                'instance_name': instance.instance_name,
                'ecosystem_id': instance.ecosystem_id,
                'oauth_status': status,
                'oauth_error': instance.oauth_error,
                'last_refresh': instance.last_token_refresh.isoformat() if instance.last_token_refresh else None
            })

    return {
        'success': True,
        'total_oauth_instances': len(instances),
        'status_counts': status_counts,
        'issues': issues,
        'healthy': len(issues) == 0
    }


# ============================================================================
# Google Quota Monitoring Tasks
# ============================================================================

@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="mcp_oauth.google_quota_check"
)
def check_google_quota_health(self) -> dict:
    """
    Check Google API quota health across all ecosystems.

    Monitors quota usage and alerts if approaching limits.

    Returns:
        Dict with quota health status
    """
    # Skip if Google OAuth isn't configured
    if not is_google_oauth_configured():
        logger.debug("[MCP_OAUTH] Google OAuth not configured, skipping quota check")
        return {"status": "skipped", "reason": "Google OAuth not configured"}

    from modules.services.google_quota_service import GoogleQuotaService

    db = self.db
    service = GoogleQuotaService(db)

    health = service.get_quota_health_check()

    if health["requires_attention"]:
        logger.warning(
            f"Google API quota attention required: status={health['status']}, "
            f"critical_ecosystems={health['metrics']['critical_ecosystems']}, "
            f"warning_ecosystems={health['metrics']['warning_ecosystems']}"
        )
    else:
        logger.debug(
            f"Google API quota healthy: total_calls={health['metrics']['total_calls_today']}"
        )

    return health


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name="mcp_oauth.oauth_analytics_cleanup"
)
def cleanup_old_oauth_events(self, days_to_keep: int = 90) -> dict:
    """
    Clean up old OAuth analytics events.

    Args:
        days_to_keep: Number of days of events to retain

    Returns:
        Dict with cleanup results
    """
    from modules.services.oauth_analytics_service import OAuthAnalyticsService

    db = self.db
    service = OAuthAnalyticsService(db)

    deleted = service.cleanup_old_events(days_to_keep)

    return {
        "success": True,
        "deleted": deleted,
        "days_retained": days_to_keep
    }


# ============================================================================
# Scheduled Task Registration
# ============================================================================

def register_oauth_scheduled_tasks():
    """
    Register OAuth background tasks with the scheduler.

    This should be called during application startup.
    """
    from modules.scheduler import UnifiedTaskScheduler

    try:
        scheduler = UnifiedTaskScheduler()

        # Refresh expiring tokens every 10 minutes
        scheduler.schedule_interval_task(
            task_id="mcp_oauth_refresh_expiring",
            task_func="modules.tasks.mcp_oauth_tasks.refresh_all_expiring_tokens",
            interval_minutes=10,
            description="Refresh expiring MCP OAuth tokens",
            priority="normal"
        )

        # Cleanup expired states every hour
        scheduler.schedule_interval_task(
            task_id="mcp_oauth_cleanup_states",
            task_func="modules.tasks.mcp_oauth_tasks.cleanup_expired_oauth_states",
            interval_minutes=60,
            description="Cleanup expired OAuth states",
            priority="low"
        )

        # Health check every 30 minutes
        scheduler.schedule_interval_task(
            task_id="mcp_oauth_health_check",
            task_func="modules.tasks.mcp_oauth_tasks.check_oauth_health",
            interval_minutes=30,
            description="Check MCP OAuth health",
            priority="low"
        )

        logger.info("Registered MCP OAuth scheduled tasks")

    except Exception as e:
        logger.warning(f"Could not register OAuth scheduled tasks: {e}")
