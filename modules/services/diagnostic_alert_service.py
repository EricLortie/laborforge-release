"""
Diagnostic Alert Service

Handles alerting for critical diagnostic issues. Provides a pluggable
architecture for multiple notification channels.

Channels:
- Database notifications (always enabled)
- Email (via EmailService)
- Slack (webhook API)
- Discord (webhook API)
- PagerDuty (Events API v2)
- Webhooks (generic HTTP POST)
"""

import logging
import json
import os
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Dict, Any, Optional, List
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session

from modules.database import SessionLocal
from modules.models import DiagnosticHistory, Notification

logger = logging.getLogger(__name__)

# Timeout for external HTTP requests
ALERT_HTTP_TIMEOUT = 10.0


class AlertSeverity(Enum):
    """Alert severity levels."""
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertChannel(Enum):
    """Available alert channels."""
    DATABASE = "database"  # Always enabled - creates Notification record
    EMAIL = "email"
    SLACK = "slack"
    DISCORD = "discord"
    PAGERDUTY = "pagerduty"
    WEBHOOK = "webhook"


@dataclass
class AlertConfig:
    """Configuration for alert routing."""
    channels: List[AlertChannel]
    severity_threshold: AlertSeverity = AlertSeverity.WARNING
    rate_limit_minutes: int = 15  # Suppress duplicate alerts within this window
    webhook_url: Optional[str] = None
    slack_channel: Optional[str] = None
    email_recipients: Optional[List[str]] = None


class DiagnosticAlertService:
    """
    Service for sending diagnostic alerts.

    Handles rate limiting, severity routing, and multiple channels.
    """

    # Default configuration - can be overridden via settings
    DEFAULT_CONFIG = AlertConfig(
        channels=[AlertChannel.DATABASE],
        severity_threshold=AlertSeverity.WARNING,
        rate_limit_minutes=15,
    )

    def __init__(self, db: Optional[Session] = None, config: Optional[AlertConfig] = None):
        """
        Initialize alert service.

        Args:
            db: Database session (created if not provided)
            config: Alert configuration (uses defaults if not provided)
        """
        self._db = db
        self._owns_db = db is None
        self.config = config or self.DEFAULT_CONFIG

    def _get_db(self) -> Session:
        """Get or create database session."""
        if self._db is None:
            self._db = SessionLocal()
        return self._db

    def _close_db(self):
        """Close database session if we own it."""
        if self._owns_db and self._db is not None:
            self._db.close()
            self._db = None

    def send_health_alert(
        self,
        status: str,
        summary: Dict[str, Any],
        diagnostic_id: Optional[int] = None,
        details: Optional[str] = None,
    ) -> Optional[int]:
        """
        Send an alert for health check results.

        Args:
            status: Health status (healthy, degraded, unhealthy, error)
            summary: Health check summary dict
            diagnostic_id: ID of DiagnosticHistory record
            details: Additional details

        Returns:
            Alert/Notification ID if created, None if suppressed
        """
        # Map status to severity
        severity_map = {
            "unhealthy": AlertSeverity.CRITICAL,
            "error": AlertSeverity.CRITICAL,
            "degraded": AlertSeverity.WARNING,
            "healthy": AlertSeverity.INFO,
        }
        severity = severity_map.get(status, AlertSeverity.WARNING)

        # Check severity threshold
        if self._severity_below_threshold(severity):
            logger.debug("Alert suppressed: severity %s below threshold %s",
                        severity.value, self.config.severity_threshold.value)
            return None

        # Build alert message
        title = f"Platform Health: {status.upper()}"
        message = self._build_health_message(status, summary, details)

        return self._send_alert(
            title=title,
            message=message,
            severity=severity,
            alert_type="health_check",
            source_id=diagnostic_id,
            metadata={"status": status, "summary": summary},
        )

    def send_integrity_alert(
        self,
        status: str,
        failed_checks: List[Dict[str, Any]],
        report_id: Optional[int] = None,
    ) -> Optional[int]:
        """
        Send an alert for integrity check failures.

        Args:
            status: Integrity status (pass, warn, fail)
            failed_checks: List of failed check results
            report_id: ID of integrity report

        Returns:
            Alert/Notification ID if created
        """
        if status == "pass":
            return None

        severity = AlertSeverity.CRITICAL if status == "fail" else AlertSeverity.WARNING

        title = f"Integrity Check: {status.upper()}"
        message = self._build_integrity_message(failed_checks)

        return self._send_alert(
            title=title,
            message=message,
            severity=severity,
            alert_type="integrity_check",
            source_id=report_id,
            metadata={"status": status, "failed_count": len(failed_checks)},
        )

    def send_degradation_alert(
        self,
        scope: str,
        entity_id: Optional[int],
        entity_name: Optional[str],
        reason: str,
    ) -> Optional[int]:
        """
        Send an alert when an entity enters degradation.

        Args:
            scope: Entity scope (agent, ecosystem, platform)
            entity_id: ID of the entity
            entity_name: Name of the entity
            reason: Reason for degradation

        Returns:
            Alert/Notification ID if created
        """
        title = f"Degradation Alert: {scope.title()}"
        if entity_name:
            title += f" - {entity_name}"

        message = f"{scope.title()}"
        if entity_name:
            message += f" '{entity_name}'"
        message += f" has entered degraded state.\n\nReason: {reason}"

        return self._send_alert(
            title=title,
            message=message,
            severity=AlertSeverity.WARNING,
            alert_type="degradation",
            source_id=entity_id,
            metadata={"scope": scope, "entity_name": entity_name, "reason": reason},
        )

    def send_cost_anomaly_alert(
        self,
        anomaly_type: str,
        severity_level: str,
        ecosystem_id: Optional[int] = None,
        ecosystem_name: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        """
        Send an alert for cost anomalies.

        Args:
            anomaly_type: Type of anomaly (velocity_spike, budget_critical, pricing_gap, etc.)
            severity_level: Severity level (warning, critical)
            ecosystem_id: ID of affected ecosystem (if applicable)
            ecosystem_name: Name of affected ecosystem
            details: Additional details about the anomaly

        Returns:
            Alert/Notification ID if created
        """
        details = details or {}

        # Map anomaly types to human-readable titles and messages
        anomaly_messages = {
            "velocity_spike": {
                "title": "Cost Velocity Spike",
                "message": "Spending rate significantly higher than baseline",
            },
            "velocity_elevated": {
                "title": "Cost Velocity Elevated",
                "message": "Spending rate moderately higher than baseline",
            },
            "budget_critical": {
                "title": "Budget Alert: Critical",
                "message": "Daily budget nearing exhaustion (95%+)",
            },
            "budget_warning": {
                "title": "Budget Alert: Warning",
                "message": "Daily budget significantly utilized (80%+)",
            },
            "pricing_gap": {
                "title": "Pricing Data Gap",
                "message": "Significant number of cost records missing pricing data",
            },
            "agent_cost_anomaly": {
                "title": "Agent Cost Anomaly",
                "message": "Agent spending significantly above normal",
            },
        }

        anomaly_info = anomaly_messages.get(anomaly_type, {
            "title": f"Cost Anomaly: {anomaly_type}",
            "message": "A cost anomaly has been detected",
        })

        title = anomaly_info["title"]
        if ecosystem_name:
            title += f" - {ecosystem_name}"

        # Build detailed message
        lines = [anomaly_info["message"], ""]

        if ecosystem_name:
            lines.append(f"**Ecosystem:** {ecosystem_name} (ID: {ecosystem_id})")

        if details:
            lines.append("")
            lines.append("**Details:**")
            for key, value in details.items():
                if isinstance(value, float):
                    lines.append(f"- {key}: {value:.4f}")
                else:
                    lines.append(f"- {key}: {value}")

        lines.append("")
        lines.append("Use `cost_status` diagnostic tool for full analysis.")

        message = "\n".join(lines)

        # Map severity
        severity = AlertSeverity.CRITICAL if severity_level == "critical" else AlertSeverity.WARNING

        return self._send_alert(
            title=title,
            message=message,
            severity=severity,
            alert_type="cost_anomaly",
            source_id=ecosystem_id,
            metadata={
                "anomaly_type": anomaly_type,
                "ecosystem_id": ecosystem_id,
                "ecosystem_name": ecosystem_name,
                **details,
            },
        )

    def _send_alert(
        self,
        title: str,
        message: str,
        severity: AlertSeverity,
        alert_type: str,
        source_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        """
        Send alert through configured channels.

        Args:
            title: Alert title
            message: Alert message
            severity: Alert severity
            alert_type: Type of alert for categorization
            source_id: ID of source record
            metadata: Additional metadata

        Returns:
            Notification ID if created via database channel
        """
        db = self._get_db()
        notification_id = None

        try:
            # Check rate limiting
            if self._is_rate_limited(db, alert_type, title):
                logger.info("Alert rate-limited: %s - %s", alert_type, title)
                return None

            # Send to each configured channel
            for channel in self.config.channels:
                try:
                    if channel == AlertChannel.DATABASE:
                        notification_id = self._send_db_notification(
                            db, title, message, severity, alert_type, metadata
                        )
                    elif channel == AlertChannel.SLACK:
                        self._send_slack_alert(title, message, severity)
                    elif channel == AlertChannel.DISCORD:
                        self._send_discord_alert(title, message, severity)
                    elif channel == AlertChannel.EMAIL:
                        self._send_email_alert(title, message, severity)
                    elif channel == AlertChannel.WEBHOOK:
                        self._send_webhook_alert(title, message, severity, metadata)
                    elif channel == AlertChannel.PAGERDUTY:
                        self._send_pagerduty_alert(title, message, severity)
                except Exception as e:
                    logger.error("Failed to send alert via %s: %s", channel.value, e)

            return notification_id

        except Exception as e:
            logger.error("Error sending alert: %s", e, exc_info=True)
            return None
        finally:
            self._close_db()

    def _severity_below_threshold(self, severity: AlertSeverity) -> bool:
        """Check if severity is below configured threshold."""
        severity_order = {
            AlertSeverity.INFO: 0,
            AlertSeverity.WARNING: 1,
            AlertSeverity.CRITICAL: 2,
        }
        return severity_order[severity] < severity_order[self.config.severity_threshold]

    def _is_rate_limited(self, db: Session, alert_type: str, title: str) -> bool:
        """Check if similar alert was sent recently."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=self.config.rate_limit_minutes)

        # Check for recent similar notifications
        recent = db.query(Notification).filter(
            Notification.created_at > cutoff,
            Notification.title == title,
        ).first()

        return recent is not None

    def _send_db_notification(
        self,
        db: Session,
        title: str,
        message: str,
        severity: AlertSeverity,
        alert_type: str,
        metadata: Optional[Dict[str, Any]],
    ) -> int:
        """Create notification record in database."""
        # ADMIN_ECOSYSTEM_ID = 1 for system-level diagnostic alerts
        ADMIN_ECOSYSTEM_ID = 1

        notification = Notification(
            title=title,
            message=message,
            type="diagnostic_alert",
            category="system",  # Required field - diagnostic alerts are system category
            ecosystem_id=ADMIN_ECOSYSTEM_ID,  # Required field - diagnostic alerts scope to admin
            priority="high" if severity == AlertSeverity.CRITICAL else "normal",
            data={
                "alert_type": alert_type,
                "severity": severity.value,
                **(metadata or {}),
            },
            is_read=False,
        )
        db.add(notification)
        db.commit()
        db.refresh(notification)

        logger.info("Created diagnostic alert notification: %d - %s", notification.id, title)
        return notification.id

    def _build_health_message(
        self,
        status: str,
        summary: Dict[str, Any],
        details: Optional[str],
    ) -> str:
        """Build health alert message."""
        lines = [f"Platform health status is now: **{status.upper()}**", ""]

        if summary:
            lines.append("**Summary:**")
            for key, value in summary.items():
                lines.append(f"- {key}: {value}")
            lines.append("")

        if details:
            lines.append("**Details:**")
            lines.append(details)

        lines.append("")
        lines.append("Use `health_quick` or `health_comprehensive` for full details.")

        return "\n".join(lines)

    def _build_integrity_message(self, failed_checks: List[Dict[str, Any]]) -> str:
        """Build integrity alert message."""
        lines = ["Platform integrity checks detected issues:", ""]

        for check in failed_checks[:10]:  # Limit to 10
            status = check.get("status", "unknown")
            name = check.get("check_key") or check.get("name", "unknown")
            message = check.get("message", "")
            lines.append(f"- [{status}] {name}: {message}")

        if len(failed_checks) > 10:
            lines.append(f"... and {len(failed_checks) - 10} more issues")

        lines.append("")
        lines.append("Use `integrity_report` for full details.")

        return "\n".join(lines)

    # External channel implementations
    def _get_alert_credentials(self) -> Dict[str, Any]:
        """
        Get alert credentials from ecosystem configuration or environment.

        Checks:
        1. Ecosystem settings (via CascadingConfigManager)
        2. Environment variables as fallback
        """
        creds = {}

        # Try ecosystem config first
        try:
            from modules.cascading_config import CascadingConfigManager
            config_mgr = CascadingConfigManager(self._get_db())

            # Slack
            slack_webhook = config_mgr.get_effective_value(
                ecosystem_id=1, key="slack_webhook_url", category="alerts"
            )
            if slack_webhook:
                creds["slack_webhook_url"] = slack_webhook

            # Discord
            discord_webhook = config_mgr.get_effective_value(
                ecosystem_id=1, key="discord_webhook_url", category="alerts"
            )
            if discord_webhook:
                creds["discord_webhook_url"] = discord_webhook

            # PagerDuty
            pagerduty_key = config_mgr.get_effective_value(
                ecosystem_id=1, key="pagerduty_routing_key", category="alerts"
            )
            if pagerduty_key:
                creds["pagerduty_routing_key"] = pagerduty_key

            # Generic webhook
            webhook_url = config_mgr.get_effective_value(
                ecosystem_id=1, key="alert_webhook_url", category="alerts"
            )
            if webhook_url:
                creds["webhook_url"] = webhook_url

        except Exception as e:
            logger.debug(f"Could not get alert credentials from config: {e}")

        # Environment variable fallbacks
        if "slack_webhook_url" not in creds:
            creds["slack_webhook_url"] = os.getenv("SLACK_ALERT_WEBHOOK_URL")
        if "discord_webhook_url" not in creds:
            creds["discord_webhook_url"] = os.getenv("DISCORD_ALERT_WEBHOOK_URL")
        if "pagerduty_routing_key" not in creds:
            creds["pagerduty_routing_key"] = os.getenv("PAGERDUTY_ROUTING_KEY")
        if "webhook_url" not in creds:
            creds["webhook_url"] = self.config.webhook_url or os.getenv("ALERT_WEBHOOK_URL")

        return creds

    def _severity_to_color(self, severity: AlertSeverity) -> str:
        """Map severity to hex color for Slack/Discord embeds."""
        colors = {
            AlertSeverity.INFO: "#36a64f",      # Green
            AlertSeverity.WARNING: "#ff9800",   # Orange
            AlertSeverity.CRITICAL: "#dc3545",  # Red
        }
        return colors.get(severity, "#808080")

    def _send_slack_alert(self, title: str, message: str, severity: AlertSeverity):
        """
        Send alert to Slack via incoming webhook.

        Uses Slack Block Kit for rich formatting.
        """
        creds = self._get_alert_credentials()
        webhook_url = creds.get("slack_webhook_url")

        if not webhook_url:
            logger.debug("Slack alert skipped: no webhook URL configured")
            return

        try:
            # Build Slack message with blocks
            color = self._severity_to_color(severity)
            payload = {
                "attachments": [
                    {
                        "color": color,
                        "blocks": [
                            {
                                "type": "header",
                                "text": {
                                    "type": "plain_text",
                                    "text": f"🚨 {title}",
                                    "emoji": True,
                                }
                            },
                            {
                                "type": "section",
                                "text": {
                                    "type": "mrkdwn",
                                    "text": message[:3000],  # Slack limit
                                }
                            },
                            {
                                "type": "context",
                                "elements": [
                                    {
                                        "type": "mrkdwn",
                                        "text": f"*Severity:* {severity.value.upper()} | *Time:* {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}"
                                    }
                                ]
                            }
                        ]
                    }
                ]
            }

            # Add channel override if configured
            if self.config.slack_channel:
                payload["channel"] = self.config.slack_channel

            with httpx.Client(timeout=ALERT_HTTP_TIMEOUT) as client:
                response = client.post(webhook_url, json=payload)
                response.raise_for_status()

            logger.info(f"Slack alert sent: {title}")

        except httpx.HTTPError as e:
            logger.error(f"Failed to send Slack alert: {e}")
        except Exception as e:
            logger.error(f"Unexpected error sending Slack alert: {e}")

    def _send_discord_alert(self, title: str, message: str, severity: AlertSeverity):
        """
        Send alert to Discord via webhook.

        Uses Discord embeds for rich formatting.
        """
        creds = self._get_alert_credentials()
        webhook_url = creds.get("discord_webhook_url")

        if not webhook_url:
            logger.debug("Discord alert skipped: no webhook URL configured")
            return

        try:
            # Map severity to Discord color (decimal format)
            color_map = {
                AlertSeverity.INFO: 3066993,      # Green
                AlertSeverity.WARNING: 16744448,  # Orange
                AlertSeverity.CRITICAL: 14370117, # Red
            }
            color = color_map.get(severity, 8421504)

            payload = {
                "embeds": [
                    {
                        "title": f"🚨 {title}",
                        "description": message[:4096],  # Discord limit
                        "color": color,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "footer": {
                            "text": f"Severity: {severity.value.upper()} | LaborForge Platform"
                        }
                    }
                ]
            }

            with httpx.Client(timeout=ALERT_HTTP_TIMEOUT) as client:
                response = client.post(webhook_url, json=payload)
                response.raise_for_status()

            logger.info(f"Discord alert sent: {title}")

        except httpx.HTTPError as e:
            logger.error(f"Failed to send Discord alert: {e}")
        except Exception as e:
            logger.error(f"Unexpected error sending Discord alert: {e}")

    def _send_email_alert(self, title: str, message: str, severity: AlertSeverity):
        """
        Send alert via email using the platform's EmailService.

        Requires email_recipients in config or ALERT_EMAIL_RECIPIENTS env var.
        """
        recipients = self.config.email_recipients or []

        # Fallback to environment variable
        if not recipients:
            env_recipients = os.getenv("ALERT_EMAIL_RECIPIENTS", "")
            if env_recipients:
                recipients = [r.strip() for r in env_recipients.split(",") if r.strip()]

        if not recipients:
            logger.debug("Email alert skipped: no recipients configured")
            return

        try:
            # Use Celery task for async email sending
            from modules.tasks.email_tasks import send_email

            # Build HTML email body
            severity_colors = {
                AlertSeverity.INFO: "#28a745",
                AlertSeverity.WARNING: "#ffc107",
                AlertSeverity.CRITICAL: "#dc3545",
            }
            color = severity_colors.get(severity, "#6c757d")

            html_body = f"""
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
                <div style="background-color: {color}; color: white; padding: 20px; text-align: center;">
                    <h1 style="margin: 0;">🚨 {title}</h1>
                </div>
                <div style="padding: 20px; background-color: #f8f9fa;">
                    <p style="white-space: pre-wrap; font-family: monospace;">{message}</p>
                </div>
                <div style="padding: 10px; background-color: #e9ecef; text-align: center; font-size: 12px;">
                    <p>Severity: {severity.value.upper()} | Time: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}</p>
                    <p>LaborForge Platform Alert</p>
                </div>
            </div>
            """

            for recipient in recipients:
                send_email.delay(
                    recipient=recipient,
                    subject=f"[{severity.value.upper()}] {title}",
                    body=html_body,
                    ecosystem_id=1,  # Use admin ecosystem
                    is_html=True,
                )

            logger.info(f"Email alert queued for {len(recipients)} recipients: {title}")

        except Exception as e:
            logger.error(f"Failed to send email alert: {e}")

    def _send_webhook_alert(
        self,
        title: str,
        message: str,
        severity: AlertSeverity,
        metadata: Optional[Dict[str, Any]],
    ):
        """
        Send alert to a generic webhook endpoint.

        Sends a JSON payload with alert details.
        """
        creds = self._get_alert_credentials()
        webhook_url = creds.get("webhook_url")

        if not webhook_url:
            logger.debug("Webhook alert skipped: no URL configured")
            return

        # SSRF guard: this URL is tenant-configurable, so block access to
        # private networks, cloud metadata endpoints, and loopback before
        # dispatching.  Without this, a malicious (or simply curious)
        # admin could point the alert webhook at internal services.
        from modules.security.url_validator import validate_url_for_ssrf

        is_valid, err = validate_url_for_ssrf(webhook_url)
        if not is_valid:
            logger.error(
                "Webhook alert rejected by SSRF guard: %s (url suppressed)",
                err,
            )
            return

        try:
            payload = {
                "event": "diagnostic_alert",
                "title": title,
                "message": message,
                "severity": severity.value,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "source": "laborforge_platform",
                "metadata": metadata or {},
            }

            with httpx.Client(timeout=ALERT_HTTP_TIMEOUT) as client:
                response = client.post(
                    webhook_url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )
                response.raise_for_status()

            logger.info(f"Webhook alert sent: {title}")

        except httpx.HTTPError as e:
            logger.error(f"Failed to send webhook alert: {e}")
        except Exception as e:
            logger.error(f"Unexpected error sending webhook alert: {e}")

    def _send_pagerduty_alert(self, title: str, message: str, severity: AlertSeverity):
        """
        Send alert to PagerDuty via Events API v2.

        Creates an incident with appropriate severity mapping.
        """
        creds = self._get_alert_credentials()
        routing_key = creds.get("pagerduty_routing_key")

        if not routing_key:
            logger.debug("PagerDuty alert skipped: no routing key configured")
            return

        try:
            # Map severity to PagerDuty severity
            pd_severity_map = {
                AlertSeverity.INFO: "info",
                AlertSeverity.WARNING: "warning",
                AlertSeverity.CRITICAL: "critical",
            }
            pd_severity = pd_severity_map.get(severity, "warning")

            # PagerDuty Events API v2 payload
            payload = {
                "routing_key": routing_key,
                "event_action": "trigger",
                "dedup_key": f"laborforge-{title[:100]}-{datetime.now(timezone.utc).strftime('%Y%m%d%H')}",
                "payload": {
                    "summary": title[:1024],  # PagerDuty limit
                    "severity": pd_severity,
                    "source": "laborforge_platform",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "custom_details": {
                        "message": message[:10000],
                        "platform": "LaborForge",
                    }
                }
            }

            with httpx.Client(timeout=ALERT_HTTP_TIMEOUT) as client:
                response = client.post(
                    "https://events.pagerduty.com/v2/enqueue",
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )
                response.raise_for_status()

            logger.info(f"PagerDuty alert sent: {title}")

        except httpx.HTTPError as e:
            logger.error(f"Failed to send PagerDuty alert: {e}")
        except Exception as e:
            logger.error(f"Unexpected error sending PagerDuty alert: {e}")


# Convenience functions for common alert patterns
def send_health_alert(
    status: str,
    summary: Dict[str, Any],
    diagnostic_id: Optional[int] = None,
    details: Optional[str] = None,
) -> Optional[int]:
    """Send a health check alert."""
    service = DiagnosticAlertService()
    return service.send_health_alert(status, summary, diagnostic_id, details)


def send_degradation_alert(
    scope: str,
    entity_id: Optional[int],
    entity_name: Optional[str],
    reason: str,
) -> Optional[int]:
    """Send a degradation alert."""
    service = DiagnosticAlertService()
    return service.send_degradation_alert(scope, entity_id, entity_name, reason)


def send_cost_anomaly_alert(
    anomaly_type: str,
    severity_level: str,
    ecosystem_id: Optional[int] = None,
    ecosystem_name: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    """
    Send a cost anomaly alert.

    Args:
        anomaly_type: Type (velocity_spike, budget_critical, pricing_gap, etc.)
        severity_level: Severity (warning, critical)
        ecosystem_id: Affected ecosystem ID
        ecosystem_name: Affected ecosystem name
        details: Additional context (velocity_ratio, utilization, etc.)

    Returns:
        Notification ID if created, None if suppressed
    """
    service = DiagnosticAlertService()
    return service.send_cost_anomaly_alert(
        anomaly_type=anomaly_type,
        severity_level=severity_level,
        ecosystem_id=ecosystem_id,
        ecosystem_name=ecosystem_name,
        details=details,
    )
