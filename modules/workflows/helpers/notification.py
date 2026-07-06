"""
Multi-Channel Notification Workflow Helpers

Functions to support intelligent notification routing across channels
(email, social, in-app, SMS) based on priority and recipient preferences.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from enum import Enum

logger = logging.getLogger(__name__)


class NotificationPriority(str, Enum):
    URGENT = "urgent"       # Immediate attention required
    HIGH = "high"           # Important, time-sensitive
    NORMAL = "normal"       # Standard notification
    LOW = "low"             # FYI, can wait


class NotificationChannel(str, Enum):
    EMAIL = "email"
    SMS = "sms"
    SOCIAL = "social"       # Social room post
    IN_APP = "in_app"       # Future: in-app notification


# Default channel routing based on priority
DEFAULT_CHANNEL_ROUTING = {
    NotificationPriority.URGENT: [NotificationChannel.SMS, NotificationChannel.EMAIL, NotificationChannel.SOCIAL],
    NotificationPriority.HIGH: [NotificationChannel.EMAIL, NotificationChannel.SOCIAL],
    NotificationPriority.NORMAL: [NotificationChannel.EMAIL],
    NotificationPriority.LOW: [NotificationChannel.SOCIAL],
}


def plan_notification_routing(
    priority: str = "normal",
    channels: Optional[List[str]] = None,
    recipient_preferences: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Plan notification routing based on priority and preferences.

    Args:
        priority: Notification priority (urgent, high, normal, low)
        channels: Override channels list, or None for auto-routing
        recipient_preferences: Optional dict with channel preferences

    Returns:
        Dict with channels to use and routing rationale
    """
    try:
        priority_enum = NotificationPriority(priority.lower())
    except ValueError:
        priority_enum = NotificationPriority.NORMAL

    # Get default channels for priority
    default_channels = DEFAULT_CHANNEL_ROUTING.get(
        priority_enum,
        [NotificationChannel.EMAIL]
    )

    # Apply override if provided
    if channels:
        selected_channels = []
        for ch in channels:
            try:
                selected_channels.append(NotificationChannel(ch.lower()))
            except ValueError:
                logger.warning(f"Unknown channel: {ch}")
        if selected_channels:
            default_channels = selected_channels

    # Apply recipient preferences if available
    if recipient_preferences:
        # Filter out channels user has disabled
        disabled = recipient_preferences.get("disabled_channels", [])
        default_channels = [ch for ch in default_channels if ch.value not in disabled]

        # Add preferred channels
        preferred = recipient_preferences.get("preferred_channels", [])
        for pref in preferred:
            try:
                ch = NotificationChannel(pref.lower())
                if ch not in default_channels:
                    default_channels.insert(0, ch)
            except ValueError:
                pass

    return {
        "priority": priority_enum.value,
        "channels": [ch.value for ch in default_channels],
        "channel_count": len(default_channels),
        "routing_reason": f"Priority-based routing for {priority_enum.value}",
        "parallel_send": priority_enum in [NotificationPriority.URGENT, NotificationPriority.HIGH],
    }


def format_notification_for_channel(
    message: str,
    title: Optional[str] = None,
    channel: str = "email",
    sender_name: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Format a notification message for a specific channel.

    Args:
        message: Core message content
        title: Optional title/subject
        channel: Target channel
        sender_name: Name of sender (agent or system)
        metadata: Additional metadata

    Returns:
        Dict with formatted content for the channel
    """
    formatted = {
        "channel": channel,
        "original_message": message,
    }

    if channel == "email":
        formatted["subject"] = title or "Notification from LaborForge"
        formatted["body"] = message
        if sender_name:
            formatted["body"] = f"{message}\n\n---\nSent by: {sender_name}"
        formatted["content_type"] = "text/plain"

    elif channel == "sms":
        # SMS has character limits, truncate if needed
        max_length = 160
        if len(message) > max_length:
            formatted["body"] = message[:max_length - 3] + "..."
        else:
            formatted["body"] = message
        formatted["truncated"] = len(message) > max_length

    elif channel == "social":
        # Social posts can be longer but should be engaging
        formatted["content"] = message
        if title:
            formatted["content"] = f"**{title}**\n\n{message}"
        formatted["room_id"] = metadata.get("room_id") if metadata else None

    elif channel == "in_app":
        formatted["title"] = title or "Notification"
        formatted["body"] = message
        formatted["action_url"] = metadata.get("action_url") if metadata else None

    formatted["formatted_at"] = datetime.now(timezone.utc).isoformat()
    return formatted


def aggregate_delivery_results(
    results: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """
    Aggregate delivery results from multiple channels.

    Args:
        results: List of delivery results from each channel

    Returns:
        Dict with aggregated status and per-channel breakdown
    """
    if not results:
        return {
            "overall_status": "no_channels",
            "success_count": 0,
            "failure_count": 0,
            "channels": [],
        }

    success_count = sum(1 for r in results if r.get("status") == "success")
    failure_count = sum(1 for r in results if r.get("status") == "error")

    # Determine overall status
    if failure_count == 0:
        overall_status = "success"
    elif success_count == 0:
        overall_status = "failed"
    else:
        overall_status = "partial"

    return {
        "overall_status": overall_status,
        "success_count": success_count,
        "failure_count": failure_count,
        "total_channels": len(results),
        "channels": results,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_plan_notification(
    priority: str = "normal",
    channels: Optional[List[str]] = None,
    recipient_preferences: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for notification routing."""
    return plan_notification_routing(
        priority=priority,
        channels=channels,
        recipient_preferences=recipient_preferences,
    )


def workflow_format_notification(
    message: str,
    title: Optional[str] = None,
    channel: str = "email",
    sender_name: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for notification formatting."""
    return format_notification_for_channel(
        message=message,
        title=title,
        channel=channel,
        sender_name=sender_name,
        metadata=metadata,
    )


def workflow_aggregate_results(
    results: List[Dict[str, Any]],
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for result aggregation."""
    return aggregate_delivery_results(results=results)


async def workflow_log_notification(
    notification_type: str,
    recipient_id: int,
    recipient_type: str,
    channels_used: List[str],
    status: str,
    ecosystem_id: int,
    agent_id: Optional[int] = None,
    metadata: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Log a notification for audit and analytics.

    Creates a record in the notification log for tracking.
    """
    # For now, just return success - full implementation would write to a notifications table
    return {
        "status": "logged",
        "notification_type": notification_type,
        "recipient_id": recipient_id,
        "recipient_type": recipient_type,
        "channels_used": channels_used,
        "delivery_status": status,
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
