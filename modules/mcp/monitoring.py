"""
MCP Server Monitoring Service

Tracks MCP server health metrics over time and triggers alerts
when servers become degraded or unresponsive.

Features:
- Health check scheduling and execution
- Latency and success rate tracking
- Alert generation for degraded servers
- Integration with notification system
- Dashboard-ready metrics
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Any, Optional
from enum import Enum
from collections import defaultdict

from sqlalchemy.orm import Session

from modules.models import MCPServerInstance, MCPServerDefinition
from modules.database import SessionLocal
from modules.mcp.state import evaluate_mcp_state
from modules.mcp.validation import (
    check_server_health,
    probe_authenticated_mcp_tool,
    get_server_criticality,
    ServerCriticality,
)
from modules.mcp.circuit_breaker import get_circuit_breaker, MCPCircuitBreaker
from modules.mcp.constants import MCPServerStatus
from modules.mcp.instance_status import demote_unreachable_instance
from modules.mcp.tenancy import get_runtime_probe_url, select_effective_runtime_instances

logger = logging.getLogger(__name__)


class AlertSeverity(str, Enum):
    """Alert severity levels."""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class AlertType(str, Enum):
    """Types of MCP alerts."""
    SERVER_UNREACHABLE = "server_unreachable"
    SERVER_DEGRADED = "server_degraded"
    SERVER_RECOVERED = "server_recovered"
    HIGH_LATENCY = "high_latency"
    TOOL_DISCOVERY_FAILED = "tool_discovery_failed"
    QUOTA_EXHAUSTED = "quota_exhausted"
    OAUTH_EXPIRING = "oauth_expiring"
    OAUTH_EXPIRED = "oauth_expired"


@dataclass
class MCPAlert:
    """Alert for MCP server issues."""
    alert_type: AlertType
    severity: AlertSeverity
    server_id: int
    server_name: str
    message: str
    details: Dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    resolved_at: Optional[datetime] = None


@dataclass
class ServerMetrics:
    """Health metrics for an MCP server."""
    server_id: int
    server_name: str
    instance_name: str
    ecosystem_id: Optional[int]

    # Current status
    is_healthy: bool = True
    runtime_health: str = "unknown"
    tenant_readiness: str = "unknown"
    catalog_state: str = "missing"
    overall_state: str = "degraded"
    last_check_time: Optional[datetime] = None
    last_check_latency_ms: Optional[int] = None
    last_error: Optional[str] = None

    # Rolling metrics (last hour)
    checks_total: int = 0
    checks_successful: int = 0
    checks_failed: int = 0
    avg_latency_ms: float = 0.0
    max_latency_ms: int = 0
    min_latency_ms: int = 0

    # Latency samples for rolling average
    latency_samples: List[int] = field(default_factory=list)

    # Tool metrics
    tools_discovered: int = 0
    tools_last_sync: Optional[datetime] = None

    # Alerts
    active_alerts: List[MCPAlert] = field(default_factory=list)
    alert_count_24h: int = 0

    @property
    def success_rate(self) -> float:
        """Calculate success rate as percentage."""
        if self.checks_total == 0:
            return 100.0
        return (self.checks_successful / self.checks_total) * 100

    def record_check(self, success: bool, latency_ms: Optional[int], error: Optional[str] = None):
        """Record a health check result."""
        self.checks_total += 1
        self.last_check_time = datetime.now(timezone.utc)

        if success:
            self.checks_successful += 1
            self.is_healthy = True
            self.last_error = None
            if latency_ms:
                self.last_check_latency_ms = latency_ms
                self.latency_samples.append(latency_ms)
                # Keep last 60 samples
                if len(self.latency_samples) > 60:
                    self.latency_samples.pop(0)
                self._update_latency_stats()
        else:
            self.checks_failed += 1
            self.is_healthy = False
            self.last_error = error

    def _update_latency_stats(self):
        """Update latency statistics from samples."""
        if self.latency_samples:
            self.avg_latency_ms = sum(self.latency_samples) / len(self.latency_samples)
            self.max_latency_ms = max(self.latency_samples)
            self.min_latency_ms = min(self.latency_samples)


class MCPMonitoringService:
    """
    Monitors MCP server health and generates alerts.

    Provides:
    - Periodic health checks
    - Metrics aggregation
    - Alert generation and management
    - Dashboard data
    """

    # Alert thresholds
    LATENCY_WARNING_MS = 1000  # 1 second
    LATENCY_CRITICAL_MS = 5000  # 5 seconds
    SUCCESS_RATE_WARNING = 90.0  # %
    SUCCESS_RATE_CRITICAL = 50.0  # %
    CONSECUTIVE_FAILURES_ALERT = 3

    def __init__(self, db: Optional[Session] = None):
        self.db = db
        self._metrics: Dict[int, ServerMetrics] = {}
        self._alerts: List[MCPAlert] = []
        self._consecutive_failures: Dict[int, int] = defaultdict(int)
        self._circuit_breaker: MCPCircuitBreaker = get_circuit_breaker()

    def _get_or_create_metrics(self, server: MCPServerInstance) -> ServerMetrics:
        """Get or create metrics for a server."""
        if server.id not in self._metrics:
            definition = None
            if self.db:
                definition = self.db.query(MCPServerDefinition).filter(
                    MCPServerDefinition.id == server.definition_id
                ).first()

            self._metrics[server.id] = ServerMetrics(
                server_id=server.id,
                server_name=definition.name if definition else "unknown",
                instance_name=server.instance_name,
                ecosystem_id=server.ecosystem_id,
            )
        return self._metrics[server.id]

    async def check_server(self, server_id: int) -> ServerMetrics:
        """
        Check health of a specific MCP server.

        Returns updated metrics for the server.
        """
        close_session = False
        if self.db is None:
            self.db = SessionLocal()
            close_session = True

        try:
            server = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.id == server_id
            ).first()

            if not server:
                raise ValueError(f"Server {server_id} not found")

            metrics = self._get_or_create_metrics(server)

            # Resolve runtime probe URL from the effective instance/definition config.
            url = get_runtime_probe_url(
                definition=server.definition,
                runtime_instance=server,
            )
            if not url:
                metrics.record_check(False, None, "No URL configured")
                self._handle_failure(server, metrics, "No URL configured")
                return metrics

            # Perform health check
            success, latency_ms, error = await check_server_health(url)

            # Record result
            metrics.record_check(success, latency_ms, error)
            state = evaluate_mcp_state(
                self.db,
                server,
                definition=server.definition,
                ecosystem_id=server.ecosystem_id,
                probe_success=success,
                probe_error=error,
            )
            metrics.runtime_health = state.runtime_health.value
            metrics.tenant_readiness = state.tenant_readiness.value
            metrics.catalog_state = state.catalog_state.value
            metrics.overall_state = state.overall_state.value
            metrics.is_healthy = state.ready

            # Update database status
            server.last_health_check = datetime.now(timezone.utc)
            previous_status = server.status
            server_name = server.definition.name if server.definition else f"id:{server.id}"
            if success:
                # Reachability passed. For auth-gated servers that opt in via
                # auth_config.health_probe_tool, ALSO confirm an authenticated
                # tools/call succeeds — "reachable" is not "agents can transact".
                # This closes the gap where Liminal reported healthy for days
                # while every tools/call returned "Authentication is required".
                auth_ok, auth_detail = await self._verify_authenticated_access(server, metrics)
                if auth_ok is False:
                    new_status = MCPServerStatus.ERROR.value
                    server.status = new_status
                    server.last_error = f"Reachable but authenticated calls rejected: {auth_detail}"
                    metrics.is_healthy = False
                    metrics.last_error = server.last_error
                    self._raise_auth_alert(server, metrics, auth_detail)
                    if previous_status != new_status:
                        logger.warning(
                            "[MCP_STATUS] Server %d (%s): %s -> %s (reachable but auth probe failed: %s)",
                            server.id, server_name, previous_status, new_status, auth_detail
                        )
                else:
                    # auth_ok is True (verified) or None (not applicable / inconclusive).
                    new_status = MCPServerStatus.HEALTHY.value
                    server.status = new_status
                    server.last_error = None
                    self._consecutive_failures[server_id] = 0
                    self._check_recovery(server, metrics)
                    if previous_status != new_status:
                        logger.info(
                            "[MCP_STATUS] Server %d (%s): %s -> %s (health check passed)",
                            server.id, server_name, previous_status, new_status
                        )
            else:
                # A single failed probe must not hide an existing tool
                # catalog: status drives catalog visibility (HEALTHY_STATUSES
                # in get_tools_for_agent), and during startup convergence
                # single-ping failures are routine. Servers with a discovered
                # catalog demote to ACTIVE (visible, last_error recorded);
                # servers without one go to ERROR. Sustained outages still
                # hard-disable via the circuit breaker in _handle_failure.
                demote_unreachable_instance(
                    self.db, server, error or "health check failed",
                    reason="health check failed",
                )
                self._handle_failure(server, metrics, error)

            self.db.commit()

            # Invalidate tool cache when server status changes to/from error
            # This prevents "Tool Availability Hallucination" where agents are told
            # about tools from unhealthy servers that will fail at execution time.
            if previous_status != server.status and server.status == "error":
                try:
                    from modules.tools.tool_cache import ToolCache
                    ToolCache.invalidate_mcp_tools(server.id)
                    logger.info(
                        "[MCP_HEALTH] Server %d became unhealthy, invalidated tool cache",
                        server.id
                    )
                except Exception as e:
                    logger.warning(f"Failed to invalidate tool cache for server {server.id}: {e}")

            # Check for latency alerts
            if success and latency_ms:
                self._check_latency_alert(server, metrics, latency_ms)

            return metrics

        finally:
            if close_session:
                self.db.close()
                self.db = None

    def _handle_failure(self, server: MCPServerInstance, metrics: ServerMetrics, error: Optional[str]):
        """Handle a failed health check with circuit breaker integration."""
        self._consecutive_failures[server.id] += 1
        failures = self._consecutive_failures[server.id]

        # Record failure with circuit breaker (handles automatic disabling)
        circuit_result = self._circuit_breaker.record_failure(server.id, error)

        # Generate alert after consecutive failures
        if failures >= self.CONSECUTIVE_FAILURES_ALERT:
            # Check if we already have an active alert
            has_active_alert = any(
                a.server_id == server.id and
                a.alert_type == AlertType.SERVER_UNREACHABLE and
                a.resolved_at is None
                for a in self._alerts
            )

            if not has_active_alert:
                criticality = get_server_criticality(metrics.server_name)
                severity = AlertSeverity.CRITICAL if criticality == ServerCriticality.CRITICAL else AlertSeverity.ERROR

                # Adjust message based on circuit breaker action
                if circuit_result.get("action") == "circuit_opened":
                    message = f"MCP server '{metrics.instance_name}' DISABLED by circuit breaker after {failures} consecutive failures"
                else:
                    message = f"MCP server '{metrics.instance_name}' is unreachable after {failures} consecutive failures"

                alert = MCPAlert(
                    alert_type=AlertType.SERVER_UNREACHABLE,
                    severity=severity,
                    server_id=server.id,
                    server_name=metrics.server_name,
                    message=message,
                    details={
                        "consecutive_failures": failures,
                        "last_error": error,
                        "criticality": criticality.value,
                        "circuit_breaker_action": circuit_result.get("action"),
                        "circuit_open": circuit_result.get("circuit_open", False),
                    }
                )
                self._alerts.append(alert)
                metrics.active_alerts.append(alert)
                metrics.alert_count_24h += 1
                logger.warning(f"[MCP_MONITOR] Alert: {alert.message}")

                # Trigger notification (async would require external handling)
                self._notify_alert(alert)

    def _check_recovery(self, server: MCPServerInstance, metrics: ServerMetrics):
        """Check if server has recovered from failure with circuit breaker integration."""
        # Record success with circuit breaker (handles automatic re-enabling)
        circuit_result = self._circuit_breaker.record_success(server.id)

        # Find and resolve active unreachable alerts
        for alert in metrics.active_alerts:
            if alert.alert_type == AlertType.SERVER_UNREACHABLE and alert.resolved_at is None:
                alert.resolved_at = datetime.now(timezone.utc)

                # Create recovery alert with circuit breaker context
                downtime_minutes = int((alert.resolved_at - alert.created_at).total_seconds() / 60)

                if circuit_result.get("recovered"):
                    message = f"MCP server '{metrics.instance_name}' RECOVERED - circuit breaker closed"
                else:
                    message = f"MCP server '{metrics.instance_name}' has recovered"

                recovery_alert = MCPAlert(
                    alert_type=AlertType.SERVER_RECOVERED,
                    severity=AlertSeverity.INFO,
                    server_id=server.id,
                    server_name=metrics.server_name,
                    message=message,
                    details={
                        "downtime_minutes": downtime_minutes,
                        "circuit_breaker_action": circuit_result.get("action"),
                        "consecutive_successes": circuit_result.get("consecutive_successes", 0),
                    }
                )
                self._alerts.append(recovery_alert)
                logger.info(f"[MCP_MONITOR] Recovery: {recovery_alert.message}")

    async def _verify_authenticated_access(self, server: MCPServerInstance, metrics: ServerMetrics):
        """For auth-gated servers that opt in via auth_config.health_probe_tool,
        confirm an authenticated tools/call succeeds.

        Returns tri-state ``(auth_ok, detail)``: True=verified, False=rejected,
        None=not applicable/inconclusive. Opt-in by manifest means every
        reachability-only server (and any auth server without a declared probe
        tool) keeps its existing behavior unchanged.
        """
        definition = server.definition
        if not definition or definition.auth_type not in ("shared_secret_jwt", "api_key"):
            return None, None
        cap = definition.capability_metadata if isinstance(definition.capability_metadata, dict) else {}
        auth_cfg = cap.get("auth_config") if isinstance(cap.get("auth_config"), dict) else {}
        probe_tool = auth_cfg.get("health_probe_tool")
        if not probe_tool:
            return None, None
        base_url = (
            server.connection_config.get("url")
            if isinstance(server.connection_config, dict)
            else None
        )
        if not base_url:
            return None, None
        return await probe_authenticated_mcp_tool(
            server, definition, self.db, probe_tool, base_url=base_url
        )

    def _raise_auth_alert(self, server: MCPServerInstance, metrics: ServerMetrics, detail: Optional[str]):
        """Surface a reachable-but-unauthenticated server.

        Distinct from the unreachable path: NO circuit-breaker escalation. Auth
        misconfiguration is not a down server, and disabling a reachable server
        would only flap against the reachability-only recovery probe. The
        operator sees an ERROR status + this alert + a clear last_error instead.
        """
        has_active = any(
            a.server_id == server.id and
            a.alert_type == AlertType.SERVER_DEGRADED and
            a.resolved_at is None
            for a in self._alerts
        )
        if has_active:
            return
        alert = MCPAlert(
            alert_type=AlertType.SERVER_DEGRADED,
            severity=AlertSeverity.ERROR,
            server_id=server.id,
            server_name=metrics.server_name,
            message=(
                f"MCP server '{metrics.instance_name}' is reachable but "
                f"authenticated calls are rejected"
            ),
            details={"auth_failure": detail, "reachable": True},
        )
        self._alerts.append(alert)
        metrics.active_alerts.append(alert)
        metrics.alert_count_24h += 1
        logger.warning(f"[MCP_MONITOR] Auth alert: {alert.message} — {detail}")
        self._notify_alert(alert)

    def _check_latency_alert(self, server: MCPServerInstance, metrics: ServerMetrics, latency_ms: int):
        """Check if latency warrants an alert."""
        if latency_ms >= self.LATENCY_CRITICAL_MS:
            # Check if we already have an active latency alert
            has_active_alert = any(
                a.server_id == server.id and
                a.alert_type == AlertType.HIGH_LATENCY and
                a.resolved_at is None
                for a in self._alerts
            )

            if not has_active_alert:
                alert = MCPAlert(
                    alert_type=AlertType.HIGH_LATENCY,
                    severity=AlertSeverity.WARNING,
                    server_id=server.id,
                    server_name=metrics.server_name,
                    message=f"MCP server '{metrics.instance_name}' has high latency: {latency_ms}ms",
                    details={
                        "latency_ms": latency_ms,
                        "threshold_ms": self.LATENCY_CRITICAL_MS,
                        "avg_latency_ms": metrics.avg_latency_ms,
                    }
                )
                self._alerts.append(alert)
                metrics.active_alerts.append(alert)
                logger.warning(f"[MCP_MONITOR] Alert: {alert.message}")

    def _notify_alert(self, alert: MCPAlert):
        """Send notification for an alert."""
        try:
            # Use internal notification system if available
            from modules.services.notification_service import send_admin_notification

            send_admin_notification(
                title=f"MCP Alert: {alert.alert_type.value}",
                message=alert.message,
                severity=alert.severity.value,
                category="mcp_monitoring",
                details=alert.details
            )
        except ImportError:
            logger.debug("Notification service not available, skipping alert notification")
        except Exception as e:
            logger.warning(f"Failed to send alert notification: {e}")

    async def check_all_servers(self, ecosystem_id: Optional[int] = None) -> Dict[str, Any]:
        """
        Check health of all enabled MCP servers.

        Args:
            ecosystem_id: If provided, only check servers for this ecosystem

        Returns:
            Summary of health check results
        """
        close_session = False
        if self.db is None:
            self.db = SessionLocal()
            close_session = True

        try:
            query = self.db.query(MCPServerInstance).filter(
                MCPServerInstance.enabled == True
            )

            if ecosystem_id is not None:
                query = query.filter(
                    (MCPServerInstance.ecosystem_id == ecosystem_id) |
                    (MCPServerInstance.ecosystem_id.is_(None))
                )

            servers = select_effective_runtime_instances(
                query.all(),
                ecosystem_id=ecosystem_id,
            )

            results = {
                "total_servers": len(servers),
                "healthy": 0,
                "unhealthy": 0,
                "degraded": 0,
                "alerts_generated": 0,
                "servers": []
            }

            for server in servers:
                try:
                    metrics = await self.check_server(server.id)
                    status = "healthy" if metrics.is_healthy else "unhealthy"
                    if metrics.is_healthy and metrics.avg_latency_ms > self.LATENCY_WARNING_MS:
                        status = "degraded"
                        results["degraded"] += 1
                    elif metrics.is_healthy:
                        results["healthy"] += 1
                    else:
                        results["unhealthy"] += 1

                    results["servers"].append({
                        "server_id": server.id,
                        "instance_name": metrics.instance_name,
                        "server_name": metrics.server_name,
                        "status": status,
                        "latency_ms": metrics.last_check_latency_ms,
                        "success_rate": round(metrics.success_rate, 1),
                        "active_alerts": len([a for a in metrics.active_alerts if a.resolved_at is None]),
                    })

                except Exception as e:
                    logger.error(f"Error checking server {server.id}: {e}")
                    results["unhealthy"] += 1

            results["alerts_generated"] = sum(1 for a in self._alerts if a.created_at > datetime.now(timezone.utc) - timedelta(hours=1))

            return results

        finally:
            if close_session:
                self.db.close()
                self.db = None

    def get_dashboard_metrics(self) -> Dict[str, Any]:
        """
        Get metrics formatted for dashboard display.

        Returns comprehensive metrics for all monitored servers.
        """
        total = len(self._metrics)
        healthy = sum(1 for m in self._metrics.values() if m.is_healthy)
        unhealthy = total - healthy

        active_alerts = [a for a in self._alerts if a.resolved_at is None]
        recent_alerts = [a for a in self._alerts if a.created_at > datetime.now(timezone.utc) - timedelta(hours=24)]

        return {
            "summary": {
                "total_servers": total,
                "healthy_servers": healthy,
                "unhealthy_servers": unhealthy,
                "health_percentage": round((healthy / total * 100) if total > 0 else 100, 1),
            },
            "alerts": {
                "active_count": len(active_alerts),
                "last_24h_count": len(recent_alerts),
                "active": [
                    {
                        "type": a.alert_type.value,
                        "severity": a.severity.value,
                        "server": a.server_name,
                        "message": a.message,
                        "created_at": a.created_at.isoformat(),
                    }
                    for a in active_alerts[:10]
                ],
            },
            "servers": [
                {
                    "server_id": m.server_id,
                    "server_name": m.server_name,
                    "instance_name": m.instance_name,
                    "is_healthy": m.is_healthy,
                    "success_rate": round(m.success_rate, 1),
                    "avg_latency_ms": round(m.avg_latency_ms, 1),
                    "max_latency_ms": m.max_latency_ms,
                    "checks_total": m.checks_total,
                    "tools_discovered": m.tools_discovered,
                    "last_error": m.last_error,
                    "active_alerts": len([a for a in m.active_alerts if a.resolved_at is None]),
                }
                for m in self._metrics.values()
            ],
        }

    def get_alerts(
        self,
        include_resolved: bool = False,
        severity: Optional[AlertSeverity] = None,
        limit: int = 100
    ) -> List[MCPAlert]:
        """Get alerts with optional filtering."""
        alerts = self._alerts

        if not include_resolved:
            alerts = [a for a in alerts if a.resolved_at is None]

        if severity:
            alerts = [a for a in alerts if a.severity == severity]

        # Sort by creation time, newest first
        alerts.sort(key=lambda a: a.created_at, reverse=True)

        return alerts[:limit]


# Global singleton instance
_monitoring_service: Optional[MCPMonitoringService] = None


def get_mcp_monitoring_service() -> MCPMonitoringService:
    """Get the global MCP monitoring service instance."""
    global _monitoring_service
    if _monitoring_service is None:
        _monitoring_service = MCPMonitoringService()
    return _monitoring_service
