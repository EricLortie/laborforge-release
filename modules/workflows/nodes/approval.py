"""
Approval Nodes for LangGraph Workflows

Provides nodes for human-in-the-loop approval gates.
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional

from .base import WorkflowNode
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class ApprovalGateNode(WorkflowNode):
    """
    Human-in-the-loop approval gate that pauses workflow execution.

    This node creates an approval request and pauses the workflow until
    a human approver takes action (approve/reject) or the request expires.

    Config:
        request_type: str = "workflow_action"
            Type categorization for the approval request.

        context_key: str = None
            State key containing context data to show approvers.

        context: Dict = None
            Inline context data (interpolated). context_key takes precedence.

        message: str (required)
            Human-readable message describing what needs approval.
            Supports Jinja2 interpolation.

        approvers: List[str] (required)
            List of user IDs or role references (e.g., "role:admin").

        timeout_seconds: int = 86400
            Time before request expires (default 24 hours).

        escalation:
            enabled: bool = False
            after_seconds: int = 3600
            escalation_approvers: List[str] = []

        auto_approve_on_timeout: bool = False
            If True, auto-approve when timeout expires.

        require_reason: bool = False
            If True, approvers must provide a reason.

        output_key: str = "approval"
            State key where the approval result will be stored.

    Output State:
        {output_key}:
            request_id: str
            status: "approved" | "rejected" | "pending" | "expired" | "auto_approved"
            approver_id: int (if decided)
            approved_at: str (if approved)
            rejected_at: str (if rejected)
            decision_reason: str (if provided)
            escalated: bool
            wait_duration_seconds: int

    Behavior:
        - If status is "pending", sets should_stop=True to pause workflow
        - Workflow can be resumed when approval decision is made
        - Expired requests fail the workflow unless auto_approve_on_timeout is True
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "approval_gate", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        request_type = self._get_config_value("request_type", "workflow_action")
        context_key = self._get_config_value("context_key")
        inline_context = self._get_config_value("context", {})
        message_template = self._get_config_value("message", required=True)
        approvers = self._get_config_value("approvers", required=True)
        timeout_seconds = self._get_config_value("timeout_seconds", 86400)
        escalation_config = self._get_config_value("escalation", {})
        auto_approve_on_timeout = self._get_config_value("auto_approve_on_timeout", False)
        require_reason = self._get_config_value("require_reason", False)
        output_key = self._get_config_value("output_key", "approval")

        # Check if we're resuming from a previous approval request
        if hasattr(state, 'state') and isinstance(state.state, dict):
            existing_request = state.state.get(output_key)
            if existing_request and isinstance(existing_request, dict):
                request_id = existing_request.get("request_id")
                if request_id:
                    # Check status of existing request
                    updated_request = await self._check_approval_status(request_id)
                    if updated_request:
                        status = updated_request.get("status")

                        if status == "approved" or status == "auto_approved":
                            # Notify about the approval decision
                            await self._notify_decision(updated_request)
                            return {
                                "state": {output_key: updated_request},
                                "logs": [f"Approval granted by {updated_request.get('approver_id', 'system')}"],
                            }
                        elif status == "rejected":
                            # Notify about the rejection
                            await self._notify_decision(updated_request)
                            return {
                                "state": {output_key: updated_request},
                                "errors": [{"node_id": self.node_id, "error": "Approval rejected"}],
                                "should_stop": True,
                            }
                        elif status == "expired":
                            if auto_approve_on_timeout:
                                updated_request["status"] = "auto_approved"
                                updated_request["approved_at"] = datetime.now(timezone.utc).isoformat()
                                # Notify about auto-approval
                                await self._notify_decision(updated_request)
                                return {
                                    "state": {output_key: updated_request},
                                    "logs": ["Approval auto-approved due to timeout"],
                                }
                            else:
                                # Notify about expiration
                                await self._notify_decision(updated_request)
                                return {
                                    "state": {output_key: updated_request},
                                    "errors": [{"node_id": self.node_id, "error": "Approval request expired"}],
                                    "should_stop": True,
                                }
                        else:
                            # Still pending
                            return {
                                "state": {output_key: updated_request},
                                "logs": ["Awaiting approval decision"],
                                "pause_execution": True,
                                "pause_reason": "Awaiting approval decision",
                                "should_stop": True,
                            }

        # Get context
        if context_key and hasattr(state, 'state') and isinstance(state.state, dict):
            context = state.state.get(context_key, {})
        else:
            context = self._interpolate_dict(inline_context, state) if inline_context else {}

        # Interpolate message
        message = self._interpolate(message_template, state)

        # Validate approvers
        if not isinstance(approvers, list) or len(approvers) == 0:
            return {
                "state": {
                    output_key: {
                        "status": "auto_approved",
                        "approved_at": datetime.now(timezone.utc).isoformat(),
                        "decision_reason": "No approvers configured",
                    }
                },
                "logs": ["No approvers configured, auto-approving"],
            }

        # Create approval request
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=timeout_seconds)
        request_id = str(uuid.uuid4())

        request = {
            "request_id": request_id,
            "request_type": request_type,
            "status": "pending",
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
            "timeout_seconds": timeout_seconds,
            "node_id": self.node_id,
            "workflow_id": getattr(state, 'workflow_id', None),
            "execution_id": getattr(state, 'execution_id', None),
            "ecosystem_id": getattr(state, 'ecosystem_id', None),
            "approvers": approvers,
            "message": message,
            "context": context,
            "require_reason": require_reason,
            "auto_approve_on_timeout": auto_approve_on_timeout,
            "escalation": escalation_config,
            "escalated": False,
        }

        # Persist to database
        await self._persist_approval_request(request)

        # Notify approvers
        await self._notify_approvers(request)

        logger.info(
            f"ApprovalGateNode: Created approval request {request_id} "
            f"for {len(approvers)} approvers, expires {expires_at.isoformat()}"
        )

        return {
            "state": {output_key: request},
            "logs": [f"Approval request created, awaiting decision from {len(approvers)} approvers"],
            "pause_execution": True,
            "pause_reason": "Approval request created",
            "should_stop": True,  # Pause workflow
        }

    async def _check_approval_status(self, request_id: str) -> Optional[Dict[str, Any]]:
        """Check the status of an existing approval request."""
        try:
            from modules.database import SessionLocal
            from modules.models import WorkflowApprovalRequest

            db = SessionLocal()
            try:
                db_request = db.query(WorkflowApprovalRequest).filter(
                    WorkflowApprovalRequest.request_id == request_id
                ).first()

                if not db_request:
                    return None

                now = datetime.now(timezone.utc)

                # Check expiration
                if db_request.expires_at and now > db_request.expires_at:
                    if db_request.status == "pending":
                        db_request.status = "expired"
                        db.commit()

                created_at = db_request.created_at
                wait_duration = int((now - created_at).total_seconds()) if created_at else 0

                return {
                    "request_id": db_request.request_id,
                    "status": db_request.status,
                    "created_at": db_request.created_at.isoformat() if db_request.created_at else None,
                    "expires_at": db_request.expires_at.isoformat() if db_request.expires_at else None,
                    "approver_id": db_request.decision_by,
                    "approver_agent_id": db_request.decision_by_agent_id,
                    "decision_reason": db_request.decision_reason,
                    "approved_at": db_request.decision_at.isoformat() if db_request.decision_at and db_request.status in ("approved", "auto_approved") else None,
                    "rejected_at": db_request.decision_at.isoformat() if db_request.decision_at and db_request.status == "rejected" else None,
                    "escalated": False,
                    "wait_duration_seconds": wait_duration,
                }
            finally:
                db.close()
        except ImportError:
            logger.warning("WorkflowApprovalRequest model not found")
            return None
        except Exception as e:
            logger.error(f"ApprovalGateNode: Error checking approval status: {e}")
            return None

    async def _persist_approval_request(self, request: Dict[str, Any]) -> None:
        """Persist approval request to database."""
        try:
            from modules.database import SessionLocal
            from modules.models import WorkflowApprovalRequest

            db = SessionLocal()
            try:
                db_request = WorkflowApprovalRequest(
                    request_id=request["request_id"],
                    workflow_id=request.get("workflow_id"),
                    execution_id=request.get("execution_id"),
                    ecosystem_id=request.get("ecosystem_id"),
                    node_id=request["node_id"],
                    request_type=request.get("request_type", "workflow_action"),
                    status=request["status"],
                    approvers=request["approvers"],
                    context=request.get("context"),
                    message=request.get("message"),
                    expires_at=datetime.fromisoformat(request["expires_at"].replace("Z", "+00:00")),
                )
                db.add(db_request)
                db.commit()
            finally:
                db.close()
        except ImportError:
            logger.debug("WorkflowApprovalRequest model not found, skipping DB persist")
        except Exception as e:
            logger.warning(f"ApprovalGateNode: Failed to persist approval request: {e}")

    async def _notify_approvers(self, request: Dict[str, Any]) -> None:
        """
        Send notifications to approvers.

        Parses approver identifiers in formats:
        - "user:123" - specific user by ID
        - "role:admin" - all users with role in ecosystem
        - "agent:123" - specific agent by ID
        - "agent_slug:guard" - specific agent by slug in current/admin ecosystem
        """
        try:
            from modules.database import SessionLocal
            from modules.constants import ADMIN_ECOSYSTEM_ID
            from modules.models import Agent
            from modules.services.notification_service import NotificationService

            db = SessionLocal()
            try:
                ecosystem_id = request.get("ecosystem_id", 1)
                notification_service = NotificationService(db, ecosystem_id)

                user_ids = set()
                agent_targets = []

                for approver in request.get("approvers", []):
                    if approver.startswith("role:"):
                        # Get all users with this role in the ecosystem
                        role_name = approver[5:]
                        role_user_ids = await self._get_users_by_role(db, role_name, ecosystem_id)
                        user_ids.update(role_user_ids)
                    elif approver.startswith("user:"):
                        try:
                            user_id = int(approver[5:])
                            user_ids.add(user_id)
                        except ValueError:
                            logger.warning(f"ApprovalGateNode: Invalid user ID format: {approver}")
                    elif approver.startswith("agent:"):
                        try:
                            agent_targets.append(("id", int(approver[6:])))
                        except ValueError:
                            logger.warning(f"ApprovalGateNode: Invalid agent ID format: {approver}")
                    elif approver.startswith("agent_slug:"):
                        agent_slug = approver[11:].strip()
                        if agent_slug:
                            agent_targets.append(("slug", agent_slug))
                        else:
                            logger.warning(f"ApprovalGateNode: Invalid agent slug format: {approver}")
                    else:
                        # Try to parse as raw integer
                        try:
                            user_ids.add(int(approver))
                        except ValueError:
                            logger.warning(f"ApprovalGateNode: Unknown approver format: {approver}")

                # Send notifications to all resolved users
                for user_id in user_ids:
                    try:
                        await notification_service.create_notification(
                            user_id=user_id,
                            notification_type="approval_request",
                            title="Approval Required",
                            message=request.get("message", "A workflow requires your approval"),
                            data={
                                "request_id": request["request_id"],
                                "workflow_id": request.get("workflow_id"),
                                "execution_id": request.get("execution_id"),
                                "expires_at": request.get("expires_at"),
                                "node_id": request.get("node_id"),
                            },
                            action_url=f"/workflows/approvals/{request['request_id']}",
                            priority="high",
                            group_key=f"approval:{request['request_id']}",
                            dedupe_key=f"approval:{request['request_id']}:{user_id}",
                        )
                    except Exception as e:
                        logger.warning(f"ApprovalGateNode: Failed to notify user {user_id}: {e}")

                resolved_agent_ids = set()
                for target_type, target_value in agent_targets:
                    try:
                        query = db.query(Agent).filter(Agent.enabled == True)  # noqa: E712
                        if target_type == "id":
                            query = query.filter(Agent.id == target_value)
                        else:
                            query = query.filter(
                                Agent.slug == target_value,
                                Agent.ecosystem_id.in_([ecosystem_id, ADMIN_ECOSYSTEM_ID]),
                            )
                        agent = query.order_by(Agent.is_platform_agent.desc()).first()
                        if agent and agent.id:
                            resolved_agent_ids.add(int(agent.id))
                    except Exception as e:
                        logger.warning(f"ApprovalGateNode: Failed to resolve agent approver {target_value}: {e}")

                for agent_id in resolved_agent_ids:
                    try:
                        await notification_service.create_notification(
                            user_id=None,
                            agent_id=agent_id,
                            notification_type="approval_request",
                            title="Approval Required",
                            message=request.get("message", "A workflow requires your approval"),
                            data={
                                "request_id": request["request_id"],
                                "workflow_id": request.get("workflow_id"),
                                "execution_id": request.get("execution_id"),
                                "expires_at": request.get("expires_at"),
                                "node_id": request.get("node_id"),
                            },
                            action_url=None,
                            priority="high",
                            group_key=f"approval:{request['request_id']}",
                            dedupe_key=f"approval:{request['request_id']}:agent:{agent_id}",
                        )
                    except Exception as e:
                        logger.warning(f"ApprovalGateNode: Failed to notify agent {agent_id}: {e}")

                logger.info(
                    f"ApprovalGateNode: Sent notifications to {len(user_ids)} users and {len(resolved_agent_ids)} agents "
                    f"for request {request['request_id']}"
                )

            finally:
                db.close()

        except ImportError as e:
            logger.debug(f"ApprovalGateNode: Notification service not available: {e}")
        except Exception as e:
            logger.warning(f"ApprovalGateNode: Error sending notifications: {e}")

    async def _get_users_by_role(
        self, db, role_name: str, ecosystem_id: int
    ) -> List[int]:
        """Get user IDs with a specific role in the ecosystem."""
        try:
            from modules.models import UserEcosystemMembership
            from modules.constants import UserEcosystemRole

            # Map role name to role enum values
            role_map = {
                "admin": [UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER],
                "owner": [UserEcosystemRole.OWNER],
                "member": [UserEcosystemRole.MEMBER, UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER],
                "moderator": [UserEcosystemRole.MODERATOR, UserEcosystemRole.ADMIN, UserEcosystemRole.OWNER],
            }

            roles = role_map.get(role_name.lower(), [])
            if not roles:
                logger.warning(f"ApprovalGateNode: Unknown role name: {role_name}")
                return []

            memberships = db.query(UserEcosystemMembership).filter(
                UserEcosystemMembership.ecosystem_id == ecosystem_id,
                UserEcosystemMembership.role.in_(roles),
            ).all()

            return [m.user_id for m in memberships if m.user_id]

        except Exception as e:
            logger.warning(f"ApprovalGateNode: Error getting users by role: {e}")
            return []

    async def _notify_decision(self, request: Dict[str, Any]) -> None:
        """
        Notify about approval decision (approved/rejected/expired).

        Notifies the workflow initiator and original requesters.
        """
        try:
            from modules.database import SessionLocal
            from modules.services.notification_service import NotificationService

            db = SessionLocal()
            try:
                ecosystem_id = request.get("ecosystem_id", 1)
                notification_service = NotificationService(db, ecosystem_id)

                status = request.get("status", "unknown")
                status_emoji = {"approved": "✓", "rejected": "✗", "expired": "⏰", "auto_approved": "⚡"}.get(status, "•")

                # Notify ecosystem admins about the decision
                admin_user_ids = notification_service.get_ecosystem_admin_user_ids()

                for user_id in admin_user_ids:
                    try:
                        await notification_service.create_notification(
                            user_id=user_id,
                            notification_type="approval_decision",
                            title=f"Approval {status.replace('_', ' ').title()}",
                            message=f"{status_emoji} Approval request has been {status.replace('_', ' ')}",
                            data={
                                "request_id": request.get("request_id"),
                                "workflow_id": request.get("workflow_id"),
                                "execution_id": request.get("execution_id"),
                                "status": status,
                                "approver_id": request.get("approver_id"),
                                "decision_reason": request.get("decision_reason"),
                            },
                            action_url=f"/workflows/approvals/{request.get('request_id')}",
                            priority="normal",
                            group_key=f"approval_decision:{request.get('request_id')}",
                        )
                    except Exception as e:
                        logger.warning(f"ApprovalGateNode: Failed to notify admin {user_id}: {e}")

                logger.info(
                    f"ApprovalGateNode: Sent decision notifications for request "
                    f"{request.get('request_id')} (status: {status})"
                )

            finally:
                db.close()

        except ImportError as e:
            logger.debug(f"ApprovalGateNode: Notification service not available: {e}")
        except Exception as e:
            logger.warning(f"ApprovalGateNode: Error sending decision notifications: {e}")
