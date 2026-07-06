"""
Approval & Escalation Workflow Helpers

Functions to support human-in-the-loop approval workflows with
timeout-based escalation chains.
"""

import logging
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta, timezone
from enum import Enum

logger = logging.getLogger(__name__)


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    ESCALATED = "escalated"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"


class EscalationLevel(str, Enum):
    L1 = "l1"  # Primary approver
    L2 = "l2"  # Secondary/manager
    L3 = "l3"  # Executive/final
    AUTO = "auto"  # Auto-approve after timeout


def create_approval_request(
    request_type: str,
    subject: str,
    details: str,
    requester_id: int,
    requester_type: str = "agent",
    approvers: Optional[List[Dict[str, Any]]] = None,
    timeout_minutes: int = 60,
    auto_approve_on_timeout: bool = False,
    escalation_chain: Optional[List[Dict[str, Any]]] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Create an approval request with escalation configuration.

    Args:
        request_type: Type of approval (content_publish, action, expenditure, etc.)
        subject: Brief subject line
        details: Full details of what needs approval
        requester_id: ID of requesting entity
        requester_type: Type of requester (agent, user, system)
        approvers: List of approvers at L1 level
        timeout_minutes: Minutes before escalation
        auto_approve_on_timeout: Whether to auto-approve if all levels time out
        escalation_chain: Full escalation chain configuration

    Returns:
        Dict with approval request configuration
    """
    # Default escalation chain if not provided
    if not escalation_chain:
        escalation_chain = [
            {"level": "l1", "timeout_minutes": timeout_minutes, "approvers": approvers or []},
            {"level": "l2", "timeout_minutes": timeout_minutes * 2, "approvers": []},
        ]
        if auto_approve_on_timeout:
            escalation_chain.append({"level": "auto", "timeout_minutes": 0, "approvers": []})

    request_id = f"apr_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{requester_id}"

    return {
        "request_id": request_id,
        "request_type": request_type,
        "subject": subject,
        "details": details,
        "requester_id": requester_id,
        "requester_type": requester_type,
        "status": ApprovalStatus.PENDING.value,
        "current_level": "l1",
        "escalation_chain": escalation_chain,
        "auto_approve_on_timeout": auto_approve_on_timeout,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=timeout_minutes)).isoformat(),
        "decision": None,
        "decision_by": None,
        "decision_at": None,
        "notes": None,
    }


def check_approval_timeout(
    approval_request: Dict[str, Any],
    current_time: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Check if an approval request has timed out and determine next action.

    Args:
        approval_request: The approval request to check
        current_time: Current time (ISO format), or use now

    Returns:
        Dict with timeout status and recommended action
    """
    if current_time:
        now = datetime.fromisoformat(current_time.replace("Z", "+00:00"))
        # Ensure timezone-aware
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
    else:
        now = datetime.now(timezone.utc)

    expires_at = approval_request.get("expires_at")
    if expires_at:
        expiry = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        # Ensure timezone-aware for comparison
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if now > expiry:
            # Timed out - check escalation chain
            current_level = approval_request.get("current_level", "l1")
            escalation_chain = approval_request.get("escalation_chain", [])

            # Find next level
            current_index = -1
            for i, level in enumerate(escalation_chain):
                if level.get("level") == current_level:
                    current_index = i
                    break

            if current_index >= 0 and current_index < len(escalation_chain) - 1:
                next_level = escalation_chain[current_index + 1]
                return {
                    "timed_out": True,
                    "action": "escalate",
                    "next_level": next_level.get("level"),
                    "next_approvers": next_level.get("approvers", []),
                    "next_timeout_minutes": next_level.get("timeout_minutes", 60),
                }
            elif approval_request.get("auto_approve_on_timeout"):
                return {
                    "timed_out": True,
                    "action": "auto_approve",
                    "reason": "All escalation levels exhausted, auto-approving",
                }
            else:
                return {
                    "timed_out": True,
                    "action": "final_timeout",
                    "reason": "All escalation levels exhausted, marking as timed out",
                }

    return {
        "timed_out": False,
        "action": "wait",
        "time_remaining_seconds": int((expiry - now).total_seconds()) if expires_at else None,
    }


def process_approval_decision(
    approval_request: Dict[str, Any],
    decision: str,
    decision_by: int,
    decision_by_type: str = "user",
    notes: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """
    Process an approval decision.

    Args:
        approval_request: The approval request
        decision: approved, rejected
        decision_by: ID of decision maker
        decision_by_type: Type of decision maker (user, agent, system)
        notes: Optional notes/reason

    Returns:
        Dict with updated request status
    """
    valid_decisions = ["approved", "rejected"]
    if decision.lower() not in valid_decisions:
        return {
            "success": False,
            "error": f"Invalid decision: {decision}. Must be one of: {valid_decisions}",
        }

    now = datetime.now(timezone.utc).isoformat()

    return {
        "success": True,
        "request_id": approval_request.get("request_id"),
        "status": decision.lower(),
        "decision": decision.lower(),
        "decision_by": decision_by,
        "decision_by_type": decision_by_type,
        "decision_at": now,
        "notes": notes,
        "previous_status": approval_request.get("status"),
    }


def format_approval_notification(
    approval_request: Dict[str, Any],
    notification_type: str = "request",
    **kwargs,
) -> Dict[str, Any]:
    """
    Format a notification about an approval request.

    Args:
        approval_request: The approval request
        notification_type: request, reminder, escalation, decision

    Returns:
        Dict with formatted notification content
    """
    subject = approval_request.get("subject", "Approval Request")
    details = approval_request.get("details", "")
    request_type = approval_request.get("request_type", "general")
    requester_type = approval_request.get("requester_type", "agent")
    requester_id = approval_request.get("requester_id")

    templates = {
        "request": {
            "title": f"Approval Required: {subject}",
            "body": f"""A new approval request requires your attention.

**Type:** {request_type}
**Subject:** {subject}
**Requested by:** {requester_type} #{requester_id}

**Details:**
{details}

Please review and approve or reject this request.""",
            "priority": "high",
        },
        "reminder": {
            "title": f"Reminder: Approval Pending - {subject}",
            "body": f"""This approval request is still pending your review.

**Subject:** {subject}
**Type:** {request_type}

Please review at your earliest convenience to avoid escalation.""",
            "priority": "normal",
        },
        "escalation": {
            "title": f"Escalated: {subject}",
            "body": f"""This approval request has been escalated to you.

**Subject:** {subject}
**Type:** {request_type}
**Previous Level:** {approval_request.get('current_level', 'unknown')}

**Details:**
{details}

Previous approver(s) did not respond within the timeout period.""",
            "priority": "urgent",
        },
        "decision": {
            "title": f"Approval {approval_request.get('decision', 'decided').title()}: {subject}",
            "body": f"""Your approval request has been {approval_request.get('decision', 'processed')}.

**Subject:** {subject}
**Decision:** {approval_request.get('decision', 'unknown').upper()}
**Decided by:** {approval_request.get('decision_by_type', 'unknown')} #{approval_request.get('decision_by', 'unknown')}

{f"**Notes:** {approval_request.get('notes')}" if approval_request.get('notes') else ""}""",
            "priority": "normal",
        },
    }

    template = templates.get(notification_type, templates["request"])
    return {
        "notification_type": notification_type,
        **template,
        "request_id": approval_request.get("request_id"),
    }


# ============================================================================
# Workflow-callable functions
# ============================================================================

def workflow_create_approval(
    request_type: str,
    subject: str,
    details: str,
    requester_id: int,
    requester_type: str = "agent",
    approvers: Optional[List[Dict[str, Any]]] = None,
    timeout_minutes: int = 60,
    auto_approve_on_timeout: bool = False,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for approval request creation."""
    return create_approval_request(
        request_type=request_type,
        subject=subject,
        details=details,
        requester_id=requester_id,
        requester_type=requester_type,
        approvers=approvers,
        timeout_minutes=timeout_minutes,
        auto_approve_on_timeout=auto_approve_on_timeout,
    )


def workflow_check_timeout(
    approval_request: Dict[str, Any],
    current_time: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for timeout checking."""
    return check_approval_timeout(
        approval_request=approval_request,
        current_time=current_time,
    )


def workflow_process_decision(
    approval_request: Dict[str, Any],
    decision: str,
    decision_by: int,
    decision_by_type: str = "user",
    notes: Optional[str] = None,
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for decision processing."""
    return process_approval_decision(
        approval_request=approval_request,
        decision=decision,
        decision_by=decision_by,
        decision_by_type=decision_by_type,
        notes=notes,
    )


def workflow_format_notification(
    approval_request: Dict[str, Any],
    notification_type: str = "request",
    **kwargs,
) -> Dict[str, Any]:
    """Workflow-callable wrapper for notification formatting."""
    return format_approval_notification(
        approval_request=approval_request,
        notification_type=notification_type,
    )
