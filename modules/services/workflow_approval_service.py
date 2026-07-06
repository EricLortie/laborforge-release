"""
Workflow Approval Service

Implements human-in-loop approval workflow for critical workflow operations.
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from sqlalchemy import and_, or_

from modules.models import (
    LangGraphWorkflow, WorkflowApproval, WorkflowVersion,
    Agent, User, Ecosystem
)
from modules.timeline.emitters import emit_scoped_timeline_event
from modules.services.version_service import VersionService

logger = logging.getLogger(__name__)


class WorkflowApprovalService:
    """
    Service for managing workflow approval requests.

    Implements human-in-loop gates for:
    - Deploying new versions to production
    - Enabling self-healing features
    - Publishing as template
    - Sharing publicly
    """

    def __init__(self, db: Session, ecosystem_id: int, user_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    async def request_approval(
        self,
        workflow_id: int,
        approval_type: str,
        target_workspace: Optional[str] = None,
        target_version: Optional[int] = None,
        request_reason: Optional[str] = None,
        request_context: Optional[Dict[str, Any]] = None,
        requested_by_user_id: Optional[int] = None,
        requested_by_agent_id: Optional[int] = None,
        priority: str = "normal",
        expires_in_hours: int = 72,
    ) -> WorkflowApproval:
        """
        Create a new approval request.

        Args:
            workflow_id: Workflow requiring approval
            approval_type: Type of approval (deployment, publish_template, share_public, enable_self_healing)
            target_workspace: Target workspace for deployment
            target_version: Version number to deploy
            request_reason: Why approval is needed
            request_context: Additional context (e.g., diff summary)
            requested_by_user_id: User requesting approval
            requested_by_agent_id: Agent requesting approval
            priority: Request priority (low, normal, high, critical)
            expires_in_hours: Hours until request expires
        """
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            raise ValueError(f"Workflow {workflow_id} not found")

        # Check if workflow requires approval
        if not workflow.requires_approval:
            raise ValueError(f"Workflow {workflow_id} does not require approval")

        # Check for existing pending approval
        existing = self.db.query(WorkflowApproval).filter(
            WorkflowApproval.workflow_id == workflow_id,
            WorkflowApproval.approval_type == approval_type,
            WorkflowApproval.status == "pending",
        ).first()

        if existing:
            raise ValueError(f"Pending approval request already exists: {existing.id}")

        # Create approval request
        approval = WorkflowApproval(
            workflow_id=workflow_id,
            ecosystem_id=self.ecosystem_id,
            approval_type=approval_type,
            target_workspace=target_workspace,
            target_version=target_version,
            status="pending",
            priority=priority,
            requested_by_user_id=requested_by_user_id,
            requested_by_agent_id=requested_by_agent_id,
            request_reason=request_reason,
            request_context=request_context,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=expires_in_hours),
        )

        self.db.add(approval)
        self.db.commit()
        self.db.refresh(approval)

        logger.info(f"Created approval request {approval.id} for workflow {workflow_id}")
        await emit_scoped_timeline_event(
            self.db,
            event_type="workflow_approval_requested",
            ecosystem_id=int(self.ecosystem_id),
            agent_id=requested_by_agent_id,
            title=f"Workflow approval requested: {workflow.name}",
            summary=request_reason,
            source_type="workflow_approval",
            source_id=int(approval.id),
            target_scope_type="workflow",
            target_scope_id=int(workflow.id),
            metadata={
                "workflow_id": int(workflow.id),
                "approval_type": approval_type,
                "approval_id": int(approval.id),
                "actor_user_id": requested_by_user_id,
                "actor_agent_id": requested_by_agent_id,
                "subscription_target_label": workflow.name,
            },
        )
        return approval

    async def approve(
        self,
        approval_id: int,
        reviewed_by_user_id: int,
        review_comments: Optional[str] = None,
        auto_execute: bool = True,
    ) -> WorkflowApproval:
        """
        Approve a pending request.

        Args:
            approval_id: Approval request ID
            reviewed_by_user_id: User approving the request
            review_comments: Optional approval comments
            auto_execute: If True, execute the approved action immediately
        """
        approval = self.db.query(WorkflowApproval).filter(
            WorkflowApproval.id == approval_id,
            WorkflowApproval.ecosystem_id == self.ecosystem_id,
        ).first()

        if not approval:
            raise ValueError(f"Approval request {approval_id} not found")

        if approval.status != "pending":
            raise ValueError(f"Approval request {approval_id} is not pending (status: {approval.status})")

        if approval.expires_at and approval.expires_at < datetime.now(timezone.utc):
            approval.status = "expired"
            self.db.commit()
            raise ValueError(f"Approval request {approval_id} has expired")

        # Update approval
        approval.status = "approved"
        approval.review_decision = "approved"
        approval.reviewed_by_user_id = reviewed_by_user_id
        approval.reviewed_at = datetime.now(timezone.utc)
        approval.review_comments = review_comments

        # Execute if auto_execute is enabled
        if auto_execute:
            try:
                result = await self._execute_approved_action(approval)
                approval.executed_at = datetime.now(timezone.utc)
                approval.execution_result = result
            except Exception as e:
                logger.error(f"Failed to execute approved action: {e}")
                approval.execution_result = {"error": str(e)}

        self.db.commit()
        self.db.refresh(approval)

        logger.info(f"Approved request {approval_id} by user {reviewed_by_user_id}")
        await emit_scoped_timeline_event(
            self.db,
            event_type="workflow_approval_approved",
            ecosystem_id=int(self.ecosystem_id),
            agent_id=None,
            title=f"Workflow approval approved: {approval.workflow.name if approval.workflow else approval.workflow_id}",
            summary=review_comments,
            source_type="workflow_approval",
            source_id=int(approval.id),
            target_scope_type="workflow",
            target_scope_id=int(approval.workflow_id),
            metadata={
                "workflow_id": int(approval.workflow_id),
                "approval_id": int(approval.id),
                "approval_type": approval.approval_type,
                "actor_user_id": reviewed_by_user_id,
                "subscription_target_label": approval.workflow.name if approval.workflow else f"Workflow #{approval.workflow_id}",
            },
        )
        return approval

    async def reject(
        self,
        approval_id: int,
        reviewed_by_user_id: int,
        review_comments: str,
    ) -> WorkflowApproval:
        """
        Reject a pending request.

        Args:
            approval_id: Approval request ID
            reviewed_by_user_id: User rejecting the request
            review_comments: Reason for rejection (required)
        """
        if not review_comments:
            raise ValueError("Review comments are required for rejection")

        approval = self.db.query(WorkflowApproval).filter(
            WorkflowApproval.id == approval_id,
            WorkflowApproval.ecosystem_id == self.ecosystem_id,
        ).first()

        if not approval:
            raise ValueError(f"Approval request {approval_id} not found")

        if approval.status != "pending":
            raise ValueError(f"Approval request {approval_id} is not pending (status: {approval.status})")

        approval.status = "rejected"
        approval.review_decision = "rejected"
        approval.reviewed_by_user_id = reviewed_by_user_id
        approval.reviewed_at = datetime.now(timezone.utc)
        approval.review_comments = review_comments

        self.db.commit()
        self.db.refresh(approval)

        logger.info(f"Rejected request {approval_id} by user {reviewed_by_user_id}: {review_comments}")
        await emit_scoped_timeline_event(
            self.db,
            event_type="workflow_approval_rejected",
            ecosystem_id=int(self.ecosystem_id),
            agent_id=None,
            title=f"Workflow approval rejected: {approval.workflow.name if approval.workflow else approval.workflow_id}",
            summary=review_comments,
            source_type="workflow_approval",
            source_id=int(approval.id),
            target_scope_type="workflow",
            target_scope_id=int(approval.workflow_id),
            metadata={
                "workflow_id": int(approval.workflow_id),
                "approval_id": int(approval.id),
                "approval_type": approval.approval_type,
                "actor_user_id": reviewed_by_user_id,
                "subscription_target_label": approval.workflow.name if approval.workflow else f"Workflow #{approval.workflow_id}",
            },
        )
        return approval

    async def cancel(
        self,
        approval_id: int,
        cancelled_by_user_id: Optional[int] = None,
        cancelled_by_agent_id: Optional[int] = None,
    ) -> WorkflowApproval:
        """Cancel a pending approval request."""
        approval = self.db.query(WorkflowApproval).filter(
            WorkflowApproval.id == approval_id,
            WorkflowApproval.ecosystem_id == self.ecosystem_id,
        ).first()

        if not approval:
            raise ValueError(f"Approval request {approval_id} not found")

        if approval.status != "pending":
            raise ValueError(f"Approval request {approval_id} is not pending (status: {approval.status})")

        # Only requester or admin can cancel
        if cancelled_by_user_id and approval.requested_by_user_id:
            if cancelled_by_user_id != approval.requested_by_user_id:
                raise ValueError("Only the requester can cancel the request")

        approval.status = "cancelled"
        approval.reviewed_at = datetime.now(timezone.utc)
        approval.review_comments = f"Cancelled by {'user ' + str(cancelled_by_user_id) if cancelled_by_user_id else 'agent ' + str(cancelled_by_agent_id)}"

        self.db.commit()
        self.db.refresh(approval)

        await emit_scoped_timeline_event(
            self.db,
            event_type="workflow_approval_cancelled",
            ecosystem_id=int(self.ecosystem_id),
            agent_id=cancelled_by_agent_id,
            title=f"Workflow approval cancelled: {approval.workflow.name if approval.workflow else approval.workflow_id}",
            summary=approval.review_comments,
            source_type="workflow_approval",
            source_id=int(approval.id),
            target_scope_type="workflow",
            target_scope_id=int(approval.workflow_id),
            metadata={
                "workflow_id": int(approval.workflow_id),
                "approval_id": int(approval.id),
                "approval_type": approval.approval_type,
                "actor_user_id": cancelled_by_user_id,
                "actor_agent_id": cancelled_by_agent_id,
                "subscription_target_label": approval.workflow.name if approval.workflow else f"Workflow #{approval.workflow_id}",
            },
        )
        return approval

    async def _execute_approved_action(self, approval: WorkflowApproval) -> Dict[str, Any]:
        """Execute the approved action."""
        workflow = approval.workflow

        if approval.approval_type == "deployment":
            # Deploy version to workspace
            if not approval.target_version or not approval.target_workspace:
                raise ValueError("Target version and workspace required for deployment")

            version_service = VersionService(self.db, user_id=approval.reviewed_by_user_id)
            result = await version_service.deploy_version(
                entity_type="workflow",
                entity_id=workflow.id,
                version_number=approval.target_version,
                workspace=approval.target_workspace,
            )
            return {"action": "deployment", "version": approval.target_version, "workspace": approval.target_workspace, "success": True}

        elif approval.approval_type == "publish_template":
            # Publish as template
            workflow.is_template = True
            workflow.template_category = approval.request_context.get("category") if approval.request_context else None
            workflow.template_description = approval.request_context.get("description") if approval.request_context else None
            self.db.commit()
            return {"action": "publish_template", "success": True}

        elif approval.approval_type == "share_public":
            # Share publicly
            workflow.is_public = True
            self.db.commit()
            return {"action": "share_public", "success": True}

        elif approval.approval_type == "enable_self_healing":
            # Enable self-healing
            if approval.request_context:
                if "auto_rollback" in approval.request_context:
                    workflow.auto_rollback_enabled = approval.request_context["auto_rollback"].get("enabled", True)
                    workflow.auto_rollback_threshold = approval.request_context["auto_rollback"].get("threshold", 0.3)
                if "circuit_breaker" in approval.request_context:
                    workflow.circuit_breaker_enabled = approval.request_context["circuit_breaker"].get("enabled", True)
                    workflow.circuit_breaker_max_failures = approval.request_context["circuit_breaker"].get("max_failures", 5)
                    workflow.circuit_breaker_reset_seconds = approval.request_context["circuit_breaker"].get("reset_seconds", 300)
            self.db.commit()
            return {"action": "enable_self_healing", "success": True}

        else:
            raise ValueError(f"Unknown approval type: {approval.approval_type}")

    def get_pending_approvals(
        self,
        workflow_id: Optional[int] = None,
        approval_type: Optional[str] = None,
        priority: Optional[str] = None,
    ) -> List[WorkflowApproval]:
        """Get pending approval requests."""
        query = self.db.query(WorkflowApproval).filter(
            WorkflowApproval.ecosystem_id == self.ecosystem_id,
            WorkflowApproval.status == "pending",
        )

        if workflow_id:
            query = query.filter(WorkflowApproval.workflow_id == workflow_id)
        if approval_type:
            query = query.filter(WorkflowApproval.approval_type == approval_type)
        if priority:
            query = query.filter(WorkflowApproval.priority == priority)

        # Order by priority and requested_at
        priority_order = {"critical": 0, "high": 1, "normal": 2, "low": 3}
        return query.order_by(WorkflowApproval.requested_at.asc()).all()

    def get_approval_history(
        self,
        workflow_id: Optional[int] = None,
        limit: int = 50,
    ) -> List[WorkflowApproval]:
        """Get approval history."""
        query = self.db.query(WorkflowApproval).filter(
            WorkflowApproval.ecosystem_id == self.ecosystem_id,
        )

        if workflow_id:
            query = query.filter(WorkflowApproval.workflow_id == workflow_id)

        return query.order_by(WorkflowApproval.requested_at.desc()).limit(limit).all()

    def check_workflow_requires_approval(
        self,
        workflow_id: int,
        action_type: str,
    ) -> bool:
        """Check if a workflow action requires approval."""
        workflow = self.db.query(LangGraphWorkflow).filter(
            LangGraphWorkflow.id == workflow_id
        ).first()

        if not workflow:
            return False

        if not workflow.requires_approval:
            return False

        # Check approval policy
        policy = workflow.approval_policy or {}
        required_actions = policy.get("required_actions", ["deployment"])

        return action_type in required_actions

    def expire_old_approvals(self) -> int:
        """Expire old pending approvals. Returns count of expired."""
        now = datetime.now(timezone.utc)

        expired = self.db.query(WorkflowApproval).filter(
            WorkflowApproval.status == "pending",
            WorkflowApproval.expires_at < now,
        ).all()

        count = 0
        for approval in expired:
            approval.status = "expired"
            count += 1

        if count > 0:
            self.db.commit()
            logger.info(f"Expired {count} approval requests")

        return count
