"""
MCP Server Monitoring Tasks

Background tasks for monitoring MCP server health and generating alerts.
Scheduled to run every 5 minutes by default via Celery Beat.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Any

from modules.celery_app import celery_app, celery_llm_priority_context
from modules.tasks.base import DatabaseTask
from modules.timeline.emitters import emit_scoped_timeline_event_sync

logger = logging.getLogger(__name__)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_monitoring_tasks.check_mcp_health',
    max_retries=2,
    soft_time_limit=240,  # 4 minutes
    time_limit=300  # 5 minutes
)
def check_mcp_health(self) -> Dict[str, Any]:
    """
    Periodically check health of all enabled MCP servers.

    Runs every 5 minutes via Celery Beat.
    Generates alerts for:
    - Unreachable servers (after 3 consecutive failures)
    - High latency (>5 seconds response time)
    - Recovery events (server came back online)

    LLM Priority: LOW (via 'low' queue)
    - Health checks are non-urgent background work
    - Will yield to NORMAL and CRITICAL priority tasks

    Returns:
        Dict with health check statistics
    """
    with celery_llm_priority_context('low'):
        try:
            logger.info("[MCP_MONITOR] Starting periodic health check for all MCP servers")

            from modules.mcp.monitoring import get_mcp_monitoring_service

            monitoring = get_mcp_monitoring_service()

            # Run health checks for all servers
            result = asyncio.run(monitoring.check_all_servers())

            logger.info(
                f"[MCP_MONITOR] Health check completed: "
                f"Total: {result.get('total_servers', 0)}, "
                f"Healthy: {result.get('healthy', 0)}, "
                f"Unhealthy: {result.get('unhealthy', 0)}, "
                f"Degraded: {result.get('degraded', 0)}, "
                f"Alerts: {result.get('alerts_generated', 0)}"
            )

            return {
                "success": True,
                "total_servers": result.get("total_servers", 0),
                "healthy": result.get("healthy", 0),
                "unhealthy": result.get("unhealthy", 0),
                "degraded": result.get("degraded", 0),
                "alerts_generated": result.get("alerts_generated", 0),
                "checked_at": datetime.now(timezone.utc).isoformat()
            }

        except Exception as e:
            logger.error(f"[MCP_MONITOR] Health check task failed: {e}", exc_info=True)
            self.retry(exc=e, countdown=60)  # Retry in 1 minute
            return {
                "success": False,
                "error": str(e)
            }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_monitoring_tasks.check_oauth_expiration',
    max_retries=1,
    soft_time_limit=120,  # 2 minutes
    time_limit=180  # 3 minutes
)
def check_oauth_expiration(self) -> Dict[str, Any]:
    """
    Check for OAuth tokens that are expiring soon and generate alerts.

    Runs hourly via Celery Beat.
    Alerts (both MCPAlert for monitoring and DiagnosticAlert for persistence):
    - OAUTH_EXPIRING: Token expires within 24 hours
    - OAUTH_EXPIRED: Token has already expired
    - OAUTH_AGE_WARNING: Token connected > 30 days without refresh token

    Returns:
        Dict with OAuth check statistics
    """
    with celery_llm_priority_context('low'):
        try:
            logger.info("[MCP_MONITOR] Checking OAuth token expiration")

            from modules.models import MCPServerInstance, MCPServerDefinition
            from modules.mcp.monitoring import (
                get_mcp_monitoring_service,
                MCPAlert,
                AlertType,
                AlertSeverity
            )
            from modules.mcp.oauth_service import MCPOAuthService
            from modules.services.diagnostic_alert_service import DiagnosticAlertService
            from modules.providers.secrets import SecretsProviderFactory
            from datetime import timezone, timedelta

            # Use self.db from DatabaseTask base class (auto-managed session)
            db = self.db
            monitoring = get_mcp_monitoring_service()
            alert_service = DiagnosticAlertService(db)
            oauth_service = MCPOAuthService(db)

            now = datetime.now(timezone.utc)
            expiring_soon = now + timedelta(hours=24)

            expiring_count = 0
            expired_count = 0
            age_warning_count = 0
            issues = []

            # Get all servers with OAuth authentication
            servers = db.query(MCPServerInstance).filter(
                MCPServerInstance.enabled == True,
                MCPServerInstance.oauth_status.in_(['authenticated', 'expired'])
            ).all()

            for server in servers:
                # Get server name
                definition = db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()
                server_name = definition.name if definition else "unknown"
                ecosystem_id = server.ecosystem_id or 1

                # Get actual token metadata from secrets provider
                token_metadata = oauth_service.get_token_metadata(server)
                expires_at = None
                connected_at = None
                has_refresh_token = False

                if token_metadata:
                    if 'expires_at' in token_metadata:
                        try:
                            expires_at = datetime.fromisoformat(token_metadata['expires_at'])
                            if expires_at.tzinfo is None:
                                expires_at = expires_at.replace(tzinfo=timezone.utc)
                        except (ValueError, TypeError):
                            pass
                    if 'connected_at' in token_metadata:
                        try:
                            connected_at = datetime.fromisoformat(token_metadata['connected_at'])
                            if connected_at.tzinfo is None:
                                connected_at = connected_at.replace(tzinfo=timezone.utc)
                        except (ValueError, TypeError):
                            pass
                    has_refresh_token = token_metadata.get('has_refresh_token', False)

                # Fallback to estimation if no metadata
                if not expires_at and server.last_token_refresh:
                    # Estimate: assume token expires 1 hour after last refresh
                    expires_at = server.last_token_refresh + timedelta(hours=1)
                    if expires_at.tzinfo is None:
                        expires_at = expires_at.replace(tzinfo=timezone.utc)

                if not connected_at:
                    connected_at = server.oauth_connected_at

                # Check expiration status
                if expires_at:
                    if expires_at < now:
                        # Token has expired
                        expired_count += 1
                        hours_expired = int((now - expires_at).total_seconds() / 3600)

                        # MCPAlert for monitoring dashboard
                        alert = MCPAlert(
                            alert_type=AlertType.OAUTH_EXPIRED,
                            severity=AlertSeverity.ERROR,
                            server_id=server.id,
                            server_name=server_name,
                            message=f"OAuth token for '{server.instance_name}' has expired",
                            details={
                                "expired_at": expires_at.isoformat(),
                                "hours_expired": hours_expired
                            }
                        )
                        monitoring._alerts.append(alert)

                        issues.append({
                            "instance_id": server.id,
                            "instance_name": server.instance_name,
                            "server_name": server_name,
                            "ecosystem_id": ecosystem_id,
                            "alert_level": "expired",
                            "hours_expired": hours_expired,
                        })
                        logger.warning(f"[MCP_MONITOR] {alert.message}")

                    elif expires_at < expiring_soon:
                        # Token expiring soon
                        expiring_count += 1
                        hours_until = int((expires_at - now).total_seconds() / 3600)

                        alert = MCPAlert(
                            alert_type=AlertType.OAUTH_EXPIRING,
                            severity=AlertSeverity.WARNING,
                            server_id=server.id,
                            server_name=server_name,
                            message=f"OAuth token for '{server.instance_name}' expires in {hours_until} hours",
                            details={
                                "expires_at": expires_at.isoformat(),
                                "hours_until_expiry": hours_until
                            }
                        )
                        monitoring._alerts.append(alert)

                        issues.append({
                            "instance_id": server.id,
                            "instance_name": server.instance_name,
                            "server_name": server_name,
                            "ecosystem_id": ecosystem_id,
                            "alert_level": "warning",
                            "hours_until_expiry": hours_until,
                        })
                        logger.info(f"[MCP_MONITOR] {alert.message}")

                # Check token age (for tokens without refresh capability)
                if connected_at and not has_refresh_token:
                    token_age_days = (now - connected_at).days
                    if token_age_days > 30:
                        age_warning_count += 1
                        issues.append({
                            "instance_id": server.id,
                            "instance_name": server.instance_name,
                            "server_name": server_name,
                            "ecosystem_id": ecosystem_id,
                            "alert_level": "age_warning",
                            "token_age_days": token_age_days,
                            "has_refresh_token": False,
                        })
                        logger.info(
                            f"[MCP_MONITOR] OAuth token for '{server.instance_name}' is "
                            f"{token_age_days} days old without refresh capability"
                        )

            # Send consolidated DiagnosticAlert for persistence if there are issues
            if issues:
                expired_issues = [i for i in issues if i.get("alert_level") == "expired"]
                warning_issues = [i for i in issues if i.get("alert_level") in ("warning", "age_warning")]

                if expired_issues:
                    instances_list = ", ".join(
                        i["instance_name"] for i in expired_issues[:5]
                    )
                    more_count = len(expired_issues) - 5
                    if more_count > 0:
                        instances_list += f" and {more_count} more"

                    alert_service.create_alert(
                        title="OAuth Token Expired",
                        message=f"OAuth tokens have expired for: {instances_list}. Re-authorization required.",
                        severity="error",
                        category="security",
                        metadata={
                            "instances": expired_issues,
                            "check_timestamp": now.isoformat(),
                            "alert_type": "oauth_expired",
                        },
                    )

                if warning_issues:
                    alert_service.create_alert(
                        title="OAuth Token Expiration Warning",
                        message=f"{len(warning_issues)} OAuth token(s) expiring soon or aging without refresh.",
                        severity="warning",
                        category="security",
                        metadata={
                            "instances": warning_issues,
                            "check_timestamp": now.isoformat(),
                            "alert_type": "oauth_warning",
                        },
                    )

            logger.info(
                f"[MCP_MONITOR] OAuth check completed: "
                f"{expired_count} expired, {expiring_count} expiring soon, "
                f"{age_warning_count} age warnings"
            )

            return {
                "success": True,
                "servers_checked": len(servers),
                "expired_count": expired_count,
                "expiring_soon_count": expiring_count,
                "age_warning_count": age_warning_count,
                "checked_at": now.isoformat()
            }

        except Exception as e:
            logger.error(f"[MCP_MONITOR] OAuth check task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_monitoring_tasks.cleanup_old_alerts',
    max_retries=1,
    soft_time_limit=60,  # 1 minute
    time_limit=90  # 1.5 minutes
)
def cleanup_old_alerts(self, days: int = 7) -> Dict[str, Any]:
    """
    Clean up resolved alerts older than specified days.

    Runs daily via Celery Beat.

    Args:
        days: Number of days to keep resolved alerts (default 7)

    Returns:
        Dict with cleanup statistics
    """
    with celery_llm_priority_context('low'):
        try:
            logger.info(f"[MCP_MONITOR] Cleaning up resolved alerts older than {days} days")

            from modules.mcp.monitoring import get_mcp_monitoring_service
            from datetime import timezone, timedelta

            monitoring = get_mcp_monitoring_service()
            now = datetime.now(timezone.utc)
            cutoff = now - timedelta(days=days)

            # Count alerts before cleanup
            before_count = len(monitoring._alerts)

            # Remove old resolved alerts
            monitoring._alerts = [
                alert for alert in monitoring._alerts
                if alert.resolved_at is None or alert.resolved_at > cutoff
            ]

            after_count = len(monitoring._alerts)
            removed = before_count - after_count

            logger.info(f"[MCP_MONITOR] Cleaned up {removed} old alerts")

            return {
                "success": True,
                "alerts_before": before_count,
                "alerts_after": after_count,
                "alerts_removed": removed,
                "cutoff_date": cutoff.isoformat()
            }

        except Exception as e:
            logger.error(f"[MCP_MONITOR] Alert cleanup task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_monitoring_tasks.check_secrets_rotation',
    max_retries=1,
    soft_time_limit=120,  # 2 minutes
    time_limit=180  # 3 minutes
)
def check_secrets_rotation(self) -> Dict[str, Any]:
    """
    Check for MCP servers that need secret rotation and generate alerts.

    Runs daily via Celery Beat.
    Alerts:
    - Servers with upcoming rotation (warning)
    - Servers with overdue rotation (urgent)

    Returns:
        Dict with rotation check statistics
    """
    with celery_llm_priority_context('low'):
        try:
            logger.info("[MCP_SECRETS] Checking secret rotation status")

            from modules.mcp.secrets_rotation import get_secrets_rotation_service
            from modules.mcp.monitoring import (
                get_mcp_monitoring_service,
                MCPAlert,
                AlertType,
                AlertSeverity
            )
            from datetime import timezone

            rotation_service = get_secrets_rotation_service()
            monitoring = get_mcp_monitoring_service()

            servers_needing_rotation = rotation_service.get_servers_needing_rotation()

            urgent_count = 0
            warning_count = 0

            for server_info in servers_needing_rotation:
                alert_level = server_info.get("alert_level", "none")

                if alert_level == "urgent":
                    urgent_count += 1
                    # Check if we already have an active alert
                    has_alert = any(
                        a.server_id == server_info["server_id"] and
                        a.alert_type == AlertType.QUOTA_EXHAUSTED and  # Reusing for rotation alerts
                        a.resolved_at is None
                        for a in monitoring._alerts
                    )
                    if not has_alert:
                        alert = MCPAlert(
                            alert_type=AlertType.QUOTA_EXHAUSTED,  # Note: Could add SECRETS_ROTATION_DUE type
                            severity=AlertSeverity.WARNING,
                            server_id=server_info["server_id"],
                            server_name=server_info.get("server_name", "unknown"),
                            message=f"Secret rotation overdue for '{server_info.get('instance_name', 'unknown')}'",
                            details={
                                "days_overdue": abs(server_info.get("days_until_rotation", 0)),
                                "alert_type": "secrets_rotation_overdue"
                            }
                        )
                        monitoring._alerts.append(alert)
                        logger.warning(f"[MCP_SECRETS] {alert.message}")

                elif alert_level == "warning":
                    warning_count += 1
                    logger.info(
                        f"[MCP_SECRETS] Rotation upcoming for server {server_info['server_id']}: "
                        f"{server_info.get('days_until_rotation', 0)} days remaining"
                    )

            logger.info(
                f"[MCP_SECRETS] Rotation check completed: "
                f"{urgent_count} overdue, {warning_count} upcoming"
            )

            return {
                "success": True,
                "servers_checked": len(servers_needing_rotation),
                "urgent_count": urgent_count,
                "warning_count": warning_count,
                "checked_at": datetime.now(timezone.utc).isoformat()
            }

        except Exception as e:
            logger.error(f"[MCP_SECRETS] Rotation check failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_monitoring_tasks.probe_disabled_mcp_recovery',
    max_retries=1,
    soft_time_limit=180,  # 3 minutes
    time_limit=240  # 4 minutes
)
def probe_disabled_mcp_recovery(self) -> Dict[str, Any]:
    """
    Probe disabled MCP instances to check if they can be recovered.

    This task addresses the catch-22 where disabled instances can't be health-checked
    (because check_mcp_health only checks enabled instances), so they can never
    prove they've recovered.

    Runs every 5 minutes via Celery Beat.

    For each disabled instance:
    1. Check if the server is actually reachable now
    2. If reachable, re-enable the instance and close the circuit breaker
    3. Log a RecoveryEvaluation record for diagnostics

    Returns:
        Dict with recovery probe statistics
    """
    with celery_llm_priority_context('low'):
        try:
            logger.info("[MCP_RECOVERY] Probing disabled MCP instances for recovery")

            from modules.models import (
                MCPServerInstance,
                MCPServerDefinition,
                DegradationState,
                DegradationEvent,
                RecoveryEvaluation,
            )
            from modules.mcp.tenancy import get_runtime_probe_url
            from modules.mcp.validation import check_server_health
            from modules.mcp.constants import MCPServerStatus
            from modules.services.degradation_thresholds import (
                DegradationScope,
                DegradationStatus,
            )
            from datetime import timezone

            db = self.db
            now = datetime.now(timezone.utc)

            # Find disabled MCP instances with auto recovery mode
            disabled_states = db.query(DegradationState).filter(
                DegradationState.scope == DegradationScope.MCP_INSTANCE.value,
                DegradationState.status == DegradationStatus.DISABLED.value,
                DegradationState.recovery_mode == "auto",
            ).all()

            results = {
                "timestamp": now.isoformat(),
                "disabled_found": len(disabled_states),
                "probed": 0,
                "recovered": [],
                "still_down": [],
                "skipped": [],
                "errors": [],
            }

            if not disabled_states:
                logger.debug("[MCP_RECOVERY] No disabled MCP instances with auto-recovery")
                return results

            logger.info(
                f"[MCP_RECOVERY] Found {len(disabled_states)} disabled MCP instance(s) to probe"
            )

            async def probe_all():
                for deg_state in disabled_states:
                    instance_id = deg_state.entity_id
                    try:
                        instance = db.query(MCPServerInstance).filter(
                            MCPServerInstance.id == instance_id
                        ).first()

                        if not instance:
                            results["skipped"].append({
                                "instance_id": instance_id,
                                "reason": "Instance not found in database"
                            })
                            continue

                        # Normalize DB status for disabled instances so optional/non-runnable
                        # services do not linger in an "error" state indefinitely.
                        if not instance.enabled and instance.status != MCPServerStatus.DISABLED.value:
                            instance.status = MCPServerStatus.DISABLED.value

                        definition = db.query(MCPServerDefinition).filter(
                            MCPServerDefinition.id == instance.definition_id
                        ).first()

                        # Resolve the same probe target used by MCP monitoring and admin surfaces.
                        url = get_runtime_probe_url(
                            definition=definition,
                            runtime_instance=instance,
                        )
                        if not url:
                            # Log evaluation: not eligible due to no URL
                            eval_record = RecoveryEvaluation(
                                scope=DegradationScope.MCP_INSTANCE.value,
                                entity_id=instance_id,
                                entity_name=instance.instance_name,
                                eligible=False,
                                blocking_reason="No URL configured for health check",
                                recovery_mode="auto",
                                current_status=deg_state.status,
                                evaluated_by="probe_disabled_mcp_recovery",
                                evaluated_at=now,
                            )
                            db.add(eval_record)
                            results["skipped"].append({
                                "instance_id": instance_id,
                                "instance_name": instance.instance_name,
                                "reason": "No URL configured"
                            })
                            continue

                        # Probe the server
                        results["probed"] += 1
                        success, latency_ms, error = await check_server_health(url)

                        server_name = definition.name if definition else "unknown"

                        if success:
                            # Server is healthy - recover it
                            previous_status = instance.status
                            instance.enabled = True
                            instance.status = MCPServerStatus.HEALTHY.value
                            instance.last_error = None
                            instance.last_health_check = now

                            # Update degradation state
                            deg_state.status = DegradationStatus.HEALTHY.value
                            deg_state.recovered_at = now
                            deg_state.recovered_by = "probe_disabled_mcp_recovery"
                            deg_state.recovery_attempts += 1
                            deg_state.last_recovery_attempt_at = now

                            # Create recovery event
                            event = DegradationEvent(
                                scope=DegradationScope.MCP_INSTANCE.value,
                                entity_id=instance_id,
                                previous_status=DegradationStatus.DISABLED.value,
                                new_status=DegradationStatus.HEALTHY.value,
                                event_type="recovery",
                                reason=f"Recovery probe successful (latency: {latency_ms}ms)",
                                triggered_by="probe_disabled_mcp_recovery",
                                actor_type="system",
                                metrics_snapshot={
                                    "latency_ms": latency_ms,
                                    "recovery_method": "disabled_instance_probe",
                                },
                            )
                            db.add(event)

                            # Log successful recovery evaluation
                            eval_record = RecoveryEvaluation(
                                scope=DegradationScope.MCP_INSTANCE.value,
                                entity_id=instance_id,
                                entity_name=instance.instance_name,
                                eligible=True,
                                recovery_mode="auto",
                                current_status=DegradationStatus.HEALTHY.value,
                                evaluated_by="probe_disabled_mcp_recovery",
                                evaluated_at=now,
                            )
                            db.add(eval_record)

                            results["recovered"].append({
                                "instance_id": instance_id,
                                "instance_name": instance.instance_name,
                                "server_name": server_name,
                                "latency_ms": latency_ms,
                            })

                            logger.info(
                                f"[MCP_RECOVERY] Recovered MCP {instance_id} ({instance.instance_name}) - {latency_ms}ms"
                            )
                        else:
                            # Server still down - log evaluation
                            eval_record = RecoveryEvaluation(
                                scope=DegradationScope.MCP_INSTANCE.value,
                                entity_id=instance_id,
                                entity_name=instance.instance_name,
                                eligible=False,
                                blocking_reason=f"Health check failed: {error}",
                                recovery_mode="auto",
                                current_status=deg_state.status,
                                evaluated_by="probe_disabled_mcp_recovery",
                                evaluated_at=now,
                            )
                            db.add(eval_record)

                            results["still_down"].append({
                                "instance_id": instance_id,
                                "instance_name": instance.instance_name,
                                "error": error,
                            })

                    except Exception as e:
                        logger.error(
                            f"[MCP_RECOVERY] Error probing instance {instance_id}: {e}"
                        )
                        results["errors"].append({
                            "instance_id": instance_id,
                            "error": str(e),
                        })

            # Run async probes
            asyncio.run(probe_all())

            # Commit all changes
            db.commit()
            for recovered in results["recovered"]:
                emit_scoped_timeline_event_sync(
                    db,
                    event_type="mcp_instance_recovered",
                    ecosystem_id=1,
                    agent_id=None,
                    title=f"MCP instance recovered: {recovered['instance_name']}",
                    summary=f"Latency {recovered['latency_ms']}ms",
                    source_type="mcp_server_instance",
                    source_id=int(recovered["instance_id"]),
                    target_scope_type="mcp_server_instance",
                    target_scope_id=int(recovered["instance_id"]),
                    metadata={
                        "instance_id": int(recovered["instance_id"]),
                        "subscription_target_label": recovered["instance_name"],
                        "latency_ms": recovered["latency_ms"],
                        "action_url": "/mcp-registry",
                    },
                )

            logger.info(
                f"[MCP_RECOVERY] Probe complete: {len(results['recovered'])} recovered, "
                f"{len(results['still_down'])} still down, {len(results['skipped'])} skipped"
            )

            return results

        except Exception as e:
            logger.error(f"[MCP_RECOVERY] Recovery probe task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.mcp_monitoring_tasks.cleanup_expired_secrets',
    max_retries=1,
    soft_time_limit=60,  # 1 minute
    time_limit=90  # 1.5 minutes
)
def cleanup_expired_secrets(self) -> Dict[str, Any]:
    """
    Clean up expired old secrets that have passed their grace period.

    Runs daily via Celery Beat.
    Removes backup copies of rotated secrets once the grace period ends.

    Returns:
        Dict with cleanup statistics
    """
    with celery_llm_priority_context('low'):
        try:
            logger.info("[MCP_SECRETS] Cleaning up expired old secrets")

            from modules.mcp.secrets_rotation import get_secrets_rotation_service

            service = get_secrets_rotation_service()
            result = service.cleanup_expired_old_secrets()

            if result.get("success"):
                logger.info(
                    f"[MCP_SECRETS] Cleanup completed: "
                    f"{result.get('secrets_cleaned', 0)} secrets removed from "
                    f"{result.get('servers_affected', 0)} servers"
                )
            else:
                logger.warning(f"[MCP_SECRETS] Cleanup failed: {result.get('error')}")

            return result

        except Exception as e:
            logger.error(f"[MCP_SECRETS] Cleanup task failed: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
