"""
Shared runtime approval services for paused conversations and workflows.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from langgraph.types import Command
from sqlalchemy.orm import Session

from modules.conversations.graph_executor import ConversationGraphExecutor
from modules.models import Conversation, Notification, WorkflowApprovalRequest, WorkflowExecution
from modules.timeline.emitters import emit_scoped_timeline_event
from modules.workflows.executor import WorkflowExecutor

logger = logging.getLogger(__name__)

TERMINAL_APPROVAL_STATUSES = {"approved", "denied", "rejected", "expired", "cancelled", "auto_approved"}


class ConversationApprovalDecisionService:
    """Apply approval decisions for interrupted conversation/tool execution."""

    def __init__(self, db: Session):
        self.db = db

    def _resolve_notification(self, *, notification_id: Optional[int], approval_id: Optional[int]) -> Notification:
        resolved_id = notification_id or approval_id
        if not resolved_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="notification_id or approval_id is required",
            )

        notification = self.db.query(Notification).filter(Notification.id == resolved_id).first()
        if not notification:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval notification not found")
        return notification

    def _load_group_notifications(self, notification: Notification) -> List[Notification]:
        data = notification.data or {}
        notification_ids = data.get("notification_ids") or [notification.id]
        rows = (
            self.db.query(Notification)
            .filter(Notification.id.in_(notification_ids))
            .all()
        )
        return rows or [notification]

    def _current_group_status(self, notifications: List[Notification]) -> Optional[str]:
        for notification in notifications:
            state = (notification.data or {}).get("approval_status")
            if state in TERMINAL_APPROVAL_STATUSES:
                return state
        return None

    def _mark_notification_review(
        self,
        *,
        notification: Notification,
        action: str,
        reviewer_user_id: Optional[int],
        reviewer_agent_id: Optional[int],
        reason: Optional[str],
    ) -> None:
        now = datetime.now(timezone.utc)
        payload = dict(notification.data or {})
        decision_key = "approved" if action == "approve" else "denied"
        payload.update(
            {
                decision_key: True,
                "approval_status": "approved" if action == "approve" else "denied",
                "reviewer_user_id": reviewer_user_id,
                "reviewer_agent_id": reviewer_agent_id,
                "review_reason": reason,
                "reviewed_at": now.isoformat(),
            }
        )
        notification.data = payload
        notification.is_read = True
        notification.read_at = now

    def _finalize_group_status(
        self,
        notifications: List[Notification],
        *,
        final_status: str,
        reason: Optional[str],
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        for notification in notifications:
            payload = dict(notification.data or {})
            payload["approval_status"] = final_status
            payload["reviewed_at"] = payload.get("reviewed_at") or now
            if reason and not payload.get("review_reason"):
                payload["review_reason"] = reason
            if final_status == "approved":
                payload["approved"] = True
            elif final_status in {"denied", "rejected"}:
                payload["denied"] = True
            notification.data = payload

    def _evaluate_strategy(self, notifications: List[Notification], strategy: str) -> Dict[str, Any]:
        states = [(notification.data or {}) for notification in notifications]
        approved_count = sum(1 for data in states if data.get("approved") or data.get("approval_status") == "approved")
        denied_count = sum(
            1
            for data in states
            if data.get("denied") or data.get("approval_status") in {"denied", "rejected"}
        )
        total_count = len(notifications)

        if strategy == "all_approve":
            if denied_count > 0:
                return {"final_status": "denied", "should_resume": True, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}
            if approved_count == total_count:
                return {"final_status": "approved", "should_resume": True, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}
            return {"final_status": "pending", "should_resume": False, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}

        if strategy == "any_approve":
            if approved_count > 0:
                return {"final_status": "approved", "should_resume": True, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}
            if denied_count == total_count:
                return {"final_status": "denied", "should_resume": True, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}
            return {"final_status": "pending", "should_resume": False, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}

        # Default: first approval/denial wins.
        if approved_count > 0:
            return {"final_status": "approved", "should_resume": True, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}
        if denied_count > 0:
            return {"final_status": "denied", "should_resume": True, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}
        return {"final_status": "pending", "should_resume": False, "approved_count": approved_count, "denied_count": denied_count, "total_count": total_count}

    async def decide(
        self,
        *,
        action: str,
        ecosystem_id: int,
        conversation: Optional[Conversation] = None,
        thread_id: Optional[str] = None,
        notification_id: Optional[int] = None,
        approval_id: Optional[int] = None,
        reviewer_user_id: Optional[int] = None,
        reviewer_agent_id: Optional[int] = None,
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        if action not in {"approve", "deny"}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action must be 'approve' or 'deny'")
        if not reviewer_user_id and not reviewer_agent_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Reviewer identity is required")

        notification = self._resolve_notification(notification_id=notification_id, approval_id=approval_id)
        payload = dict(notification.data or {})

        conversation_id = payload.get("conversation_id")
        if conversation is None:
            conversation = self.db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
        if conversation.id != conversation_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Approval does not belong to this conversation")

        if reviewer_user_id:
            if notification.user_id is not None and notification.user_id != reviewer_user_id:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User does not have permission to review this approval")
            if notification.user_id is None and notification.agent_id is not None:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This approval is assigned to an agent reviewer")
        if reviewer_agent_id and notification.agent_id != reviewer_agent_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Agent does not have permission to review this approval")

        group_notifications = self._load_group_notifications(notification)
        existing_group_status = self._current_group_status(group_notifications)
        if existing_group_status in {"approved", "denied", "rejected"}:
            return {
                "status": existing_group_status,
                "already_resolved": True,
                "conversation_id": conversation.id,
                "notification_id": notification.id,
                "strategy": payload.get("strategy", "first_approval"),
            }

        # Engagements are fire-and-forget: the agent parked the work and its turn
        # ended, so there is NO paused graph to Command(resume). Route the decision
        # to the engagement instead — resolve it (stopping the nudge sweep) and kick
        # off a fresh agent turn so the agent acts on the human's answer.
        engagement_id = payload.get("engagement_id")
        if engagement_id:
            return await self._decide_engagement(
                notification=notification,
                group_notifications=group_notifications,
                conversation=conversation,
                ecosystem_id=ecosystem_id,
                action=action,
                reason=reason,
                reviewer_user_id=reviewer_user_id,
                reviewer_agent_id=reviewer_agent_id,
                engagement_id=int(engagement_id),
            )

        effective_thread_id = thread_id or payload.get("thread_id")
        if not effective_thread_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="thread_id is required to resume the conversation")

        self._mark_notification_review(
            notification=notification,
            action=action,
            reviewer_user_id=reviewer_user_id,
            reviewer_agent_id=reviewer_agent_id,
            reason=reason,
        )
        self.db.commit()

        group_notifications = self._load_group_notifications(notification)
        strategy = payload.get("strategy", "first_approval")
        strategy_result = self._evaluate_strategy(group_notifications, strategy)
        if not strategy_result["should_resume"]:
            return {
                "status": "pending",
                "conversation_id": conversation.id,
                "notification_id": notification.id,
                "strategy": strategy,
                **strategy_result,
            }

        final_status = strategy_result["final_status"]
        resume_value = {
            "status": "approved" if final_status == "approved" else "denied",
            "reason": reason,
            "reviewer_user_id": reviewer_user_id,
            "reviewer_agent_id": reviewer_agent_id,
        }

        executor = ConversationGraphExecutor(self.db)
        graph = executor._get_or_build_graph(conversation)
        config = {
            "configurable": {
                "thread_id": effective_thread_id,
                "conversation_id": conversation.id,
                "ecosystem_id": ecosystem_id,
            }
        }

        await graph.ainvoke(Command(resume=resume_value), config=config)

        self._finalize_group_status(group_notifications, final_status=final_status, reason=reason)
        self.db.commit()

        return {
            "status": "resumed",
            "conversation_id": conversation.id,
            "notification_id": notification.id,
            "approval_id": notification.id,
            "strategy": strategy,
            "decision": final_status,
            "result": "Graph execution resumed successfully",
            **strategy_result,
        }

    async def _decide_engagement(
        self,
        *,
        notification,
        group_notifications,
        conversation: Conversation,
        ecosystem_id: int,
        action: str,
        reason: Optional[str],
        reviewer_user_id: Optional[int],
        reviewer_agent_id: Optional[int],
        engagement_id: int,
    ) -> Dict[str, Any]:
        """Resolve a human-paced engagement from an approval-pill decision and
        enqueue a fresh agent turn to act on the answer.

        Unlike the standard approval path this does NOT resume a paused graph — an
        engagement is fire-and-forget, so there is no interrupt to Command(resume).
        Instead it closes the engagement (stopping the nudge sweep) and schedules a
        new agent turn carrying the human's decision into the bound conversation.
        """
        import uuid
        from datetime import datetime, timezone

        from modules.models import Campaign, Task
        from modules.services.engagement_service import (
            ENGAGEMENT_SETTINGS_KEY,
            EngagementService,
        )

        decision = "approved" if action == "approve" else "declined"

        # The engagement's owning agent + ask, so we resume the right effort.
        campaign = (
            self.db.query(Campaign)
            .filter(Campaign.id == engagement_id, Campaign.ecosystem_id == ecosystem_id)
            .first()
        )
        state = ((campaign.settings or {}).get(ENGAGEMENT_SETTINGS_KEY) or {}) if campaign else {}
        owning_agent_id = state.get("opened_by_agent_id")
        ask_title = (state.get("ask") or {}).get("title") or "your request"

        # Record the human's review on the notification (closes the pill).
        self._mark_notification_review(
            notification=notification,
            action=action,
            reviewer_user_id=reviewer_user_id,
            reviewer_agent_id=reviewer_agent_id,
            reason=reason,
        )

        # Resolve the engagement so the nudge sweep stops immediately.
        await EngagementService(self.db, ecosystem_id).resolve(
            agent_id=owning_agent_id or 0,
            engagement_id=engagement_id,
            decision=decision,
            reason=reason,
        )

        # Kick off a fresh agent turn so the agent continues the parked effort with
        # the human's answer in hand.
        followup_enqueued = False
        if owning_agent_id:
            note = f' Their note: "{reason}"' if reason else ""
            now = datetime.now(timezone.utc)
            self.db.add(
                Task(
                    task_id=str(uuid.uuid4()),
                    ecosystem_id=ecosystem_id,
                    created_by="system",
                    provider="system",
                    action_type="engagement_decision",
                    target_agent_id=owning_agent_id,
                    function_name="execute_agent_task",
                    task_type="agent_task",
                    task_category="engagement",
                    description=f"Engagement {decision}: {ask_title}",
                    input_data={
                        "agent_id": owning_agent_id,
                        "message": (
                            f'The human {decision} your request: "{ask_title}".{note}\n\n'
                            "Continue the work accordingly."
                        ),
                        "conversation_type": "user-agent",
                        "priority": "normal",
                        "target_conversation_id": conversation.id,
                        "engagement_id": engagement_id,
                        "engagement_decision": decision,
                    },
                    status="scheduled",
                    next_run=now,
                    scheduled_for=now,
                    priority=5,
                    max_retries=2,
                )
            )
            followup_enqueued = True

        # Finalize the notification group (the pill now shows resolved).
        self._finalize_group_status(
            group_notifications,
            final_status="approved" if action == "approve" else "denied",
            reason=reason,
        )
        self.db.commit()

        return {
            "status": "resolved",
            "engagement_id": engagement_id,
            "decision": decision,
            "conversation_id": conversation.id,
            "notification_id": notification.id,
            "followup_enqueued": followup_enqueued,
            "resumed_via": "fresh_turn",
        }


class WorkflowRuntimeApprovalService:
    """Apply runtime approval decisions for paused workflow executions."""

    def __init__(self, db: Session):
        self.db = db

    async def decide_request(
        self,
        *,
        request_id: str,
        action: str,
        reviewer_user_id: Optional[int] = None,
        reviewer_agent_id: Optional[int] = None,
        reason: Optional[str] = None,
        checkpoint_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        normalized_action = "deny" if action == "reject" else action
        if normalized_action not in {"approve", "deny"}:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action must be 'approve' or 'deny'")
        if not reviewer_user_id and not reviewer_agent_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Reviewer identity is required")

        request = self.db.query(WorkflowApprovalRequest).filter(
            WorkflowApprovalRequest.request_id == request_id
        ).first()
        if not request:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow approval request not found")
        if request.status != "pending":
            return {
                "request_id": request.request_id,
                "status": request.status,
                "already_resolved": True,
                "execution_id": request.execution_id,
            }

        now = datetime.now(timezone.utc)
        if request.expires_at and request.expires_at < now:
            request.status = "expired"
            self.db.commit()
            if request.workflow_id:
                await emit_scoped_timeline_event(
                    self.db,
                    event_type="workflow_approval_expired",
                    ecosystem_id=int(request.ecosystem_id or 1),
                    agent_id=None,
                    title=f"Workflow approval expired: {request.request_id}",
                    summary=request.message,
                    source_type="workflow_approval",
                    source_id=int(request.id),
                    target_scope_type="workflow",
                    target_scope_id=int(request.workflow_id),
                    metadata={
                        "workflow_id": request.workflow_id,
                        "workflow_execution_id": request.execution_id,
                        "approval_request_id": request.request_id,
                        "subscription_target_label": (
                            request.workflow.name if getattr(request, "workflow", None) is not None else f"Workflow #{request.workflow_id}"
                        ),
                    },
                )
            return {
                "request_id": request.request_id,
                "status": "expired",
                "execution_id": request.execution_id,
            }

        request.status = "approved" if normalized_action == "approve" else "rejected"
        request.decision_by = reviewer_user_id
        request.decision_by_agent_id = reviewer_agent_id
        request.decision_at = now
        request.decision_reason = reason
        self.db.commit()
        if request.workflow_id:
            await emit_scoped_timeline_event(
                self.db,
                event_type="workflow_approval_approved" if request.status == "approved" else "workflow_approval_rejected",
                ecosystem_id=int(request.ecosystem_id or 1),
                agent_id=reviewer_agent_id,
                title=(
                    f"Workflow approval approved: {request.request_id}"
                    if request.status == "approved"
                    else f"Workflow approval rejected: {request.request_id}"
                ),
                summary=reason or request.message,
                source_type="workflow_approval",
                source_id=int(request.id),
                target_scope_type="workflow",
                target_scope_id=int(request.workflow_id),
                metadata={
                    "workflow_id": request.workflow_id,
                    "workflow_execution_id": request.execution_id,
                    "approval_request_id": request.request_id,
                    "actor_user_id": reviewer_user_id,
                    "actor_agent_id": reviewer_agent_id,
                    "decision_reason": reason,
                    "subscription_target_label": (
                        request.workflow.name if getattr(request, "workflow", None) is not None else f"Workflow #{request.workflow_id}"
                    ),
                },
            )

        execution = None
        if request.execution_id:
            execution = self.db.query(WorkflowExecution).filter(
                WorkflowExecution.id == request.execution_id
            ).first()

        events: List[Dict[str, Any]] = []
        resumed = False
        if execution and execution.status == "paused":
            executor = WorkflowExecutor()
            async for event in executor.resume_execution(execution, checkpoint_id=checkpoint_id):
                events.append(event)
            resumed = True

        final_execution_status = execution.status if execution else None
        if execution and resumed:
            refreshed = self.db.query(WorkflowExecution).filter(WorkflowExecution.id == execution.id).first()
            if refreshed:
                final_execution_status = refreshed.status

        return {
            "request_id": request.request_id,
            "status": request.status,
            "execution_id": request.execution_id,
            "workflow_id": request.workflow_id,
            "resumed": resumed,
            "execution_status": final_execution_status,
            "reviewer_user_id": reviewer_user_id,
            "reviewer_agent_id": reviewer_agent_id,
            "events": events,
        }
