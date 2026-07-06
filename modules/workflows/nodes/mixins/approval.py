"""
Approval Mixin for Workflow Nodes

Provides human-in-the-loop approval gate capabilities.
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from .base import NodeMixin

if TYPE_CHECKING:
    from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class ApprovalStatus(str, Enum):
    """Status of an approval request."""
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    ESCALATED = "escalated"
    AUTO_APPROVED = "auto_approved"
    CANCELLED = "cancelled"


class ApprovalMixin(NodeMixin):
    """
    Mixin that provides human-in-the-loop approval gate capabilities.

    Creates approval requests that pause workflow execution until
    a human approver takes action.

    Configuration (under 'approval' namespace):
        required: bool = False
            Whether approval is required for this node

        approvers: List[str] = []
            List of user IDs or role references (e.g., "role:admin")
            that can approve this request

        timeout_seconds: int = 86400
            Time before request expires (default 24 hours)

        escalation_chain: List[str] = []
            Ordered list of approvers to escalate to if no response

        escalate_after_seconds: int = 3600
            Time before escalating to next approver (default 1 hour)

        auto_approve_on_timeout: bool = False
            Whether to auto-approve if timeout expires

        require_reason: bool = False
            Whether approvers must provide a reason

        notify_on_create: bool = True
            Whether to notify approvers when request is created

        notify_on_decision: bool = True
            Whether to notify requester when decision is made

    Usage:
        class MyNode(WorkflowNode, ApprovalMixin):
            async def execute(self, state):
                # Check if this operation needs approval
                if self._approval_required():
                    request = await self._request_approval(
                        state,
                        context={"action": "delete_data", "data_id": 123}
                    )

                    if request["status"] == "pending":
                        # Workflow will pause here
                        return {
                            "state": {"approval_request": request},
                            "pause_execution": True,
                            "pause_reason": "Awaiting approval",
                            "should_stop": True,  # Pause for approval
                            "logs": ["Awaiting approval"]
                        }

                    if request["status"] == "rejected":
                        return {
                            "errors": [{"node_id": self.node_id, "error": "Approval rejected"}],
                            "should_stop": True
                        }

                # Proceed with approved action
                result = await self._perform_action(state)
                return {"state": {"result": result}}
    """

    CONFIG_NAMESPACE = "approval"

    def _approval_required(self) -> bool:
        """Check if approval is required for this node."""
        return self._get_mixin_config_bool("required", False)

    def _get_approvers(self) -> List[str]:
        """Get list of approvers from config."""
        return self._get_mixin_config_list("approvers", [])

    async def _request_approval(
        self,
        state: "WorkflowState",
        context: Optional[Dict[str, Any]] = None,
        message: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create an approval request.

        Args:
            state: Current workflow state
            context: Context information for the approver
            message: Human-readable message describing what needs approval

        Returns:
            Approval request dictionary with status and metadata
        """
        request_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        timeout_seconds = self._get_mixin_config_int("timeout_seconds", 86400)
        expires_at = now + timedelta(seconds=timeout_seconds)

        approvers = self._get_approvers()
        if not approvers:
            self._log_mixin("warning", "No approvers configured, auto-approving")
            return {
                "request_id": request_id,
                "status": ApprovalStatus.AUTO_APPROVED.value,
                "approved_at": now.isoformat(),
                "decision_reason": "No approvers configured",
            }

        request = {
            "request_id": request_id,
            "status": ApprovalStatus.PENDING.value,
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
            "timeout_seconds": timeout_seconds,
            "node_id": getattr(self, 'node_id', 'unknown'),
            "node_type": getattr(self, 'node_type', 'unknown'),
            "workflow_id": getattr(state, 'workflow_id', None),
            "execution_id": getattr(state, 'execution_id', None),
            "ecosystem_id": getattr(state, 'ecosystem_id', None),
            "approvers": approvers,
            "escalation_chain": self._get_mixin_config_list("escalation_chain", []),
            "current_approver_index": 0,
            "escalated": False,
            "context": context or {},
            "message": message or f"Approval required for {getattr(self, 'node_id', 'unknown')}",
            "require_reason": self._get_mixin_config_bool("require_reason", False),
            "auto_approve_on_timeout": self._get_mixin_config_bool("auto_approve_on_timeout", False),
        }

        # Persist to database
        await self._persist_approval_request(request)

        # Send notifications if configured
        if self._get_mixin_config_bool("notify_on_create", True):
            await self._notify_approvers(request)

        self._log_mixin(
            "info",
            f"Created approval request {request_id} for {len(approvers)} approvers, "
            f"expires at {expires_at.isoformat()}"
        )

        return request

    async def _check_approval(
        self,
        state: "WorkflowState",
        request_id: str,
    ) -> Dict[str, Any]:
        """
        Check the status of an approval request.

        Args:
            state: Current workflow state
            request_id: ID of the approval request

        Returns:
            Updated approval request with current status
        """
        request = await self._get_approval_request(request_id)

        if not request:
            return {
                "request_id": request_id,
                "status": "not_found",
                "error": "Approval request not found",
            }

        # Check for expiration
        now = datetime.now(timezone.utc)
        expires_at = datetime.fromisoformat(request["expires_at"].replace("Z", "+00:00"))

        if now > expires_at and request["status"] == ApprovalStatus.PENDING.value:
            if request.get("auto_approve_on_timeout", False):
                request["status"] = ApprovalStatus.AUTO_APPROVED.value
                request["approved_at"] = now.isoformat()
                request["decision_reason"] = "Auto-approved due to timeout"
                await self._update_approval_request(request)
                self._log_mixin("info", f"Request {request_id} auto-approved due to timeout")
            else:
                request["status"] = ApprovalStatus.EXPIRED.value
                request["expired_at"] = now.isoformat()
                await self._update_approval_request(request)
                self._log_mixin("info", f"Request {request_id} expired")

        # Check for escalation
        elif request["status"] == ApprovalStatus.PENDING.value:
            escalate_after = self._get_mixin_config_int("escalate_after_seconds", 3600)
            created_at = datetime.fromisoformat(request["created_at"].replace("Z", "+00:00"))
            escalation_chain = request.get("escalation_chain", [])
            current_idx = request.get("current_approver_index", 0)

            if escalation_chain and current_idx < len(escalation_chain):
                elapsed = (now - created_at).total_seconds()
                expected_escalations = int(elapsed / escalate_after)

                if expected_escalations > current_idx:
                    await self._escalate(state, request_id)
                    request = await self._get_approval_request(request_id)

        return request

    async def _escalate(
        self,
        state: "WorkflowState",
        request_id: str,
    ) -> None:
        """
        Escalate an approval request to the next approver.

        Args:
            state: Current workflow state
            request_id: ID of the approval request
        """
        request = await self._get_approval_request(request_id)
        if not request:
            return

        escalation_chain = request.get("escalation_chain", [])
        current_idx = request.get("current_approver_index", 0)

        if current_idx >= len(escalation_chain):
            self._log_mixin("warning", f"No more approvers in escalation chain for {request_id}")
            return

        # Move to next approver
        request["current_approver_index"] = current_idx + 1
        request["escalated"] = True
        request["escalated_at"] = datetime.now(timezone.utc).isoformat()
        request["approvers"].append(escalation_chain[current_idx])

        await self._update_approval_request(request)

        # Notify new approver
        if self._get_mixin_config_bool("notify_on_create", True):
            await self._notify_approvers(request, [escalation_chain[current_idx]])

        self._log_mixin(
            "info",
            f"Escalated request {request_id} to {escalation_chain[current_idx]}"
        )

    async def _approve(
        self,
        request_id: str,
        approver_id: int,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Approve a request.

        Args:
            request_id: ID of the approval request
            approver_id: ID of the approving user
            reason: Optional approval reason

        Returns:
            Updated approval request
        """
        request = await self._get_approval_request(request_id)
        if not request:
            return {"error": "Request not found"}

        if request["status"] != ApprovalStatus.PENDING.value:
            return {"error": f"Request is already {request['status']}"}

        # Check if reason is required
        if request.get("require_reason") and not reason:
            return {"error": "Reason is required"}

        now = datetime.now(timezone.utc)
        request.update({
            "status": ApprovalStatus.APPROVED.value,
            "approved_at": now.isoformat(),
            "approver_id": approver_id,
            "decision_reason": reason,
        })

        await self._update_approval_request(request)

        # Notify if configured
        if self._get_mixin_config_bool("notify_on_decision", True):
            await self._notify_decision(request)

        self._log_mixin("info", f"Request {request_id} approved by user {approver_id}")

        return request

    async def _reject(
        self,
        request_id: str,
        approver_id: int,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Reject a request.

        Args:
            request_id: ID of the approval request
            approver_id: ID of the rejecting user
            reason: Optional rejection reason

        Returns:
            Updated approval request
        """
        request = await self._get_approval_request(request_id)
        if not request:
            return {"error": "Request not found"}

        if request["status"] != ApprovalStatus.PENDING.value:
            return {"error": f"Request is already {request['status']}"}

        now = datetime.now(timezone.utc)
        request.update({
            "status": ApprovalStatus.REJECTED.value,
            "rejected_at": now.isoformat(),
            "approver_id": approver_id,
            "decision_reason": reason,
        })

        await self._update_approval_request(request)

        # Notify if configured
        if self._get_mixin_config_bool("notify_on_decision", True):
            await self._notify_decision(request)

        self._log_mixin("info", f"Request {request_id} rejected by user {approver_id}")

        return request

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
            # Model doesn't exist yet, store in memory
            self._log_mixin("debug", "WorkflowApprovalRequest model not found, skipping DB persist")
        except Exception as e:
            self._log_mixin("warning", f"Failed to persist approval request: {e}")

    async def _get_approval_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        """Get approval request from database."""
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

                return {
                    "request_id": db_request.request_id,
                    "status": db_request.status,
                    "workflow_id": db_request.workflow_id,
                    "execution_id": db_request.execution_id,
                    "ecosystem_id": db_request.ecosystem_id,
                    "node_id": db_request.node_id,
                    "approvers": db_request.approvers or [],
                    "context": db_request.context or {},
                    "message": db_request.message,
                    "created_at": db_request.created_at.isoformat() if db_request.created_at else None,
                    "expires_at": db_request.expires_at.isoformat() if db_request.expires_at else None,
                    "approver_id": db_request.decision_by,
                    "approver_agent_id": db_request.decision_by_agent_id,
                    "decision_reason": db_request.decision_reason,
                    "approved_at": db_request.decision_at.isoformat() if db_request.decision_at else None,
                    "escalation_chain": [],
                    "current_approver_index": 0,
                    "escalated": False,
                    "require_reason": False,
                    "auto_approve_on_timeout": False,
                }
            finally:
                db.close()
        except ImportError:
            return None
        except Exception as e:
            self._log_mixin("warning", f"Failed to get approval request: {e}")
            return None

    async def _update_approval_request(self, request: Dict[str, Any]) -> None:
        """Update approval request in database."""
        try:
            from modules.database import SessionLocal
            from modules.models import WorkflowApprovalRequest

            db = SessionLocal()
            try:
                db_request = db.query(WorkflowApprovalRequest).filter(
                    WorkflowApprovalRequest.request_id == request["request_id"]
                ).first()

                if db_request:
                    db_request.status = request["status"]
                    if "approver_id" in request:
                        db_request.decision_by = request["approver_id"]
                    if "approver_agent_id" in request:
                        db_request.decision_by_agent_id = request["approver_agent_id"]
                    if "decision_reason" in request:
                        db_request.decision_reason = request["decision_reason"]
                    if "approved_at" in request or "rejected_at" in request:
                        decision_time = request.get("approved_at") or request.get("rejected_at")
                        if decision_time:
                            db_request.decision_at = datetime.fromisoformat(
                                decision_time.replace("Z", "+00:00")
                            )
                    db.commit()
            finally:
                db.close()
        except ImportError:
            pass
        except Exception as e:
            self._log_mixin("warning", f"Failed to update approval request: {e}")

    async def _notify_approvers(
        self,
        request: Dict[str, Any],
        approvers: Optional[List[str]] = None,
    ) -> None:
        """Send notifications to approvers."""
        target_approvers = approvers or request.get("approvers", [])

        for approver in target_approvers:
            try:
                # TODO: Integrate with notification system
                self._log_mixin(
                    "debug",
                    f"Would notify {approver} about approval request {request['request_id']}"
                )
            except Exception as e:
                self._log_mixin("warning", f"Failed to notify approver {approver}: {e}")

    async def _notify_decision(self, request: Dict[str, Any]) -> None:
        """Send notification about approval decision."""
        try:
            # TODO: Integrate with notification system
            self._log_mixin(
                "debug",
                f"Would notify about decision on request {request['request_id']}: {request['status']}"
            )
        except Exception as e:
            self._log_mixin("warning", f"Failed to send decision notification: {e}")
