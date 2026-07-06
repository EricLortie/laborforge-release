"""
Agent Delegation Service

Manages agent-to-agent task delegation with lifecycle tracking.
Enables coordinating agents to assign work to specialist agents
with status tracking, feedback, and result collection.

This is distinct from the Task system (background job scheduling).
AgentDelegation is for explicit work assignments between agents.
"""

import logging
import uuid
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone, timedelta

from sqlalchemy import or_, and_, func
from sqlalchemy.orm import Session

from modules.models import AgentDelegation, AgentDelegationActivity, Agent, Ecosystem

logger = logging.getLogger(__name__)


class DelegationStatus:
    """Valid delegation status values."""
    PENDING = "pending"        # Awaiting acceptance
    ACCEPTED = "accepted"      # Assignee confirmed
    IN_PROGRESS = "in_progress"  # Work started
    COMPLETED = "completed"    # Successfully finished
    FAILED = "failed"          # Could not complete
    CANCELLED = "cancelled"    # Delegator cancelled
    DECLINED = "declined"      # Assignee declined


class DelegationPriority:
    """Task priority levels."""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    CRITICAL = "critical"


class DelegationTaskType:
    """Common task types for delegation."""
    GENERAL = "general"
    RESEARCH = "research"
    CREATION = "creation"
    ANALYSIS = "analysis"
    REVIEW = "review"
    COMMUNICATION = "communication"
    MONITORING = "monitoring"


class AgentDelegationService:
    """
    Service for managing agent-to-agent task delegations.

    Handles:
    - Creating delegations from one agent to another
    - Lifecycle management (accept, start, complete, cancel)
    - Progress tracking and updates
    - Feedback collection
    - Querying delegations by status, assignee, delegator
    """

    def __init__(self, db: Session, ecosystem_id: int, actor_agent_id: Optional[int] = None):
        """
        Initialize delegation service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem context
            actor_agent_id: Agent performing operations (for activity logging)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.actor_agent_id = actor_agent_id

    # =========================================================================
    # DELEGATION CREATION
    # =========================================================================

    def create_delegation(
        self,
        delegator_agent_id: int,
        assignee_agent_id: int,
        title: str,
        description: Optional[str] = None,
        instructions: Optional[str] = None,
        task_type: str = DelegationTaskType.GENERAL,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        priority: str = DelegationPriority.NORMAL,
        due_at: Optional[datetime] = None,
        due_in_hours: Optional[int] = None,
        input_data: Optional[Dict[str, Any]] = None,
        source_conversation_id: Optional[int] = None,
        parent_delegation_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
        auto_accept: bool = False,
    ) -> AgentDelegation:
        """
        Create a new task delegation from one agent to another.

        Args:
            delegator_agent_id: Agent creating the delegation
            assignee_agent_id: Agent who will execute the task
            title: Short description of the task
            description: Detailed description
            instructions: Specific instructions for the assignee
            task_type: Type of task (research, creation, etc.)
            category: Custom categorization
            tags: List of tags for filtering
            priority: Task priority level
            due_at: Specific due datetime
            due_in_hours: Alternative: due in N hours from now
            input_data: Structured input for the task
            source_conversation_id: Conversation where delegation originated
            parent_delegation_id: For sub-delegations
            metadata: Additional metadata
            auto_accept: If True, automatically set status to accepted

        Returns:
            Created AgentDelegation instance

        Raises:
            ValueError: If agents are invalid or same agent
        """
        # Validate agents
        delegator = self.db.query(Agent).filter(Agent.id == delegator_agent_id).first()
        assignee = self.db.query(Agent).filter(Agent.id == assignee_agent_id).first()

        if not delegator:
            raise ValueError(f"Delegator agent {delegator_agent_id} not found")
        if not assignee:
            raise ValueError(f"Assignee agent {assignee_agent_id} not found")
        if delegator_agent_id == assignee_agent_id:
            raise ValueError("Cannot delegate to self - use a task instead")

        # Validate assignee is in same ecosystem or is system agent
        if not assignee.is_platform_agent and assignee.ecosystem_id != self.ecosystem_id:
            raise ValueError(f"Assignee agent {assignee.slug} not accessible in this ecosystem")

        # Generate unique delegation ID
        delegation_id = f"del_{uuid.uuid4().hex[:16]}"

        # Calculate due_at from due_in_hours if provided
        if due_at is None and due_in_hours:
            due_at = datetime.now(timezone.utc) + timedelta(hours=due_in_hours)

        # Create delegation
        delegation = AgentDelegation(
            delegation_id=delegation_id,
            ecosystem_id=self.ecosystem_id,
            delegator_agent_id=delegator_agent_id,
            assignee_agent_id=assignee_agent_id,
            title=title,
            description=description,
            instructions=instructions,
            task_type=task_type,
            category=category,
            tags=tags or [],
            priority=priority,
            due_at=due_at,
            status=DelegationStatus.ACCEPTED if auto_accept else DelegationStatus.PENDING,
            source_conversation_id=source_conversation_id,
            parent_delegation_id=parent_delegation_id,
            input_data=input_data or {},
            delegation_metadata=metadata or {},
            accepted_at=datetime.now(timezone.utc) if auto_accept else None,
        )

        self.db.add(delegation)
        self.db.commit()
        self.db.refresh(delegation)

        # Log activity
        self._log_activity(
            delegation.id,
            "created",
            new_value=delegation.status,
            comment=f"Delegation created: {title}",
        )

        logger.info(
            "Delegation created: id=%s delegator=%s assignee=%s title='%s'",
            delegation.id,
            delegator.slug,
            assignee.slug,
            title[:50],
        )

        return delegation

    # =========================================================================
    # LIFECYCLE MANAGEMENT
    # =========================================================================

    def accept_delegation(
        self,
        delegation_id: int,
        actor_agent_id: int,
        comment: Optional[str] = None,
    ) -> AgentDelegation:
        """
        Accept a pending delegation.

        Args:
            delegation_id: Delegation to accept
            actor_agent_id: Agent accepting (must be assignee)
            comment: Optional acceptance comment

        Returns:
            Updated delegation

        Raises:
            ValueError: If delegation not found, wrong status, or wrong actor
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.assignee_agent_id != actor_agent_id:
            raise ValueError("Only the assignee can accept a delegation")
        if delegation.status != DelegationStatus.PENDING:
            raise ValueError(f"Cannot accept delegation in status '{delegation.status}'")

        old_status = delegation.status
        delegation.status = DelegationStatus.ACCEPTED
        delegation.accepted_at = datetime.now(timezone.utc)

        self.db.commit()

        self._log_activity(
            delegation_id,
            "status_changed",
            old_value=old_status,
            new_value=delegation.status,
            comment=comment or "Delegation accepted",
            actor_agent_id=actor_agent_id,
        )

        return delegation

    def decline_delegation(
        self,
        delegation_id: int,
        actor_agent_id: int,
        reason: Optional[str] = None,
    ) -> AgentDelegation:
        """
        Decline a pending delegation.

        Args:
            delegation_id: Delegation to decline
            actor_agent_id: Agent declining (must be assignee)
            reason: Reason for declining

        Returns:
            Updated delegation
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.assignee_agent_id != actor_agent_id:
            raise ValueError("Only the assignee can decline a delegation")
        if delegation.status != DelegationStatus.PENDING:
            raise ValueError(f"Cannot decline delegation in status '{delegation.status}'")

        old_status = delegation.status
        delegation.status = DelegationStatus.DECLINED
        delegation.completed_at = datetime.now(timezone.utc)

        self.db.commit()

        self._log_activity(
            delegation_id,
            "status_changed",
            old_value=old_status,
            new_value=delegation.status,
            comment=reason or "Delegation declined",
            actor_agent_id=actor_agent_id,
        )

        return delegation

    def start_delegation(
        self,
        delegation_id: int,
        actor_agent_id: int,
        result_conversation_id: Optional[int] = None,
        comment: Optional[str] = None,
    ) -> AgentDelegation:
        """
        Mark delegation as in progress.

        Args:
            delegation_id: Delegation to start
            actor_agent_id: Agent starting work (must be assignee)
            result_conversation_id: Conversation where work will be done
            comment: Optional status comment

        Returns:
            Updated delegation
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.assignee_agent_id != actor_agent_id:
            raise ValueError("Only the assignee can start work on a delegation")
        if delegation.status not in [DelegationStatus.PENDING, DelegationStatus.ACCEPTED]:
            raise ValueError(f"Cannot start delegation in status '{delegation.status}'")

        old_status = delegation.status
        delegation.status = DelegationStatus.IN_PROGRESS
        delegation.started_at = datetime.now(timezone.utc)
        if not delegation.accepted_at:
            delegation.accepted_at = datetime.now(timezone.utc)
        if result_conversation_id:
            delegation.result_conversation_id = result_conversation_id

        self.db.commit()

        self._log_activity(
            delegation_id,
            "status_changed",
            old_value=old_status,
            new_value=delegation.status,
            comment=comment or "Work started",
            actor_agent_id=actor_agent_id,
        )

        return delegation

    def complete_delegation(
        self,
        delegation_id: int,
        actor_agent_id: int,
        result_summary: Optional[str] = None,
        output_data: Optional[Dict[str, Any]] = None,
        result_conversation_id: Optional[int] = None,
    ) -> AgentDelegation:
        """
        Mark delegation as completed with results.

        Args:
            delegation_id: Delegation to complete
            actor_agent_id: Agent completing (must be assignee)
            result_summary: Human-readable summary of result
            output_data: Structured output data
            result_conversation_id: Conversation where work was done

        Returns:
            Updated delegation
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.assignee_agent_id != actor_agent_id:
            raise ValueError("Only the assignee can complete a delegation")
        if delegation.status not in [DelegationStatus.PENDING, DelegationStatus.ACCEPTED, DelegationStatus.IN_PROGRESS]:
            raise ValueError(f"Cannot complete delegation in status '{delegation.status}'")

        old_status = delegation.status
        delegation.status = DelegationStatus.COMPLETED
        delegation.completed_at = datetime.now(timezone.utc)
        delegation.progress_percent = 100

        if result_summary:
            delegation.result_summary = result_summary
        if output_data:
            delegation.output_data = output_data
        if result_conversation_id:
            delegation.result_conversation_id = result_conversation_id

        self.db.commit()

        self._log_activity(
            delegation_id,
            "status_changed",
            old_value=old_status,
            new_value=delegation.status,
            comment=result_summary or "Delegation completed",
            actor_agent_id=actor_agent_id,
        )

        return delegation

    def fail_delegation(
        self,
        delegation_id: int,
        actor_agent_id: int,
        reason: str,
        output_data: Optional[Dict[str, Any]] = None,
    ) -> AgentDelegation:
        """
        Mark delegation as failed.

        Args:
            delegation_id: Delegation that failed
            actor_agent_id: Agent reporting failure (must be assignee)
            reason: Reason for failure
            output_data: Any partial output or error details

        Returns:
            Updated delegation
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.assignee_agent_id != actor_agent_id:
            raise ValueError("Only the assignee can mark a delegation as failed")
        if delegation.status in [DelegationStatus.COMPLETED, DelegationStatus.CANCELLED]:
            raise ValueError(f"Cannot fail delegation in status '{delegation.status}'")

        old_status = delegation.status
        delegation.status = DelegationStatus.FAILED
        delegation.completed_at = datetime.now(timezone.utc)
        delegation.result_summary = reason
        if output_data:
            delegation.output_data = output_data

        self.db.commit()

        self._log_activity(
            delegation_id,
            "status_changed",
            old_value=old_status,
            new_value=delegation.status,
            comment=reason,
            actor_agent_id=actor_agent_id,
        )

        return delegation

    def cancel_delegation(
        self,
        delegation_id: int,
        actor_agent_id: int,
        reason: Optional[str] = None,
    ) -> AgentDelegation:
        """
        Cancel a delegation (by delegator).

        Args:
            delegation_id: Delegation to cancel
            actor_agent_id: Agent cancelling (must be delegator)
            reason: Reason for cancellation

        Returns:
            Updated delegation
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.delegator_agent_id != actor_agent_id:
            raise ValueError("Only the delegator can cancel a delegation")
        if delegation.status in [DelegationStatus.COMPLETED, DelegationStatus.CANCELLED]:
            raise ValueError(f"Cannot cancel delegation in status '{delegation.status}'")

        old_status = delegation.status
        delegation.status = DelegationStatus.CANCELLED
        delegation.completed_at = datetime.now(timezone.utc)

        self.db.commit()

        self._log_activity(
            delegation_id,
            "status_changed",
            old_value=old_status,
            new_value=delegation.status,
            comment=reason or "Delegation cancelled",
            actor_agent_id=actor_agent_id,
        )

        return delegation

    # =========================================================================
    # PROGRESS & FEEDBACK
    # =========================================================================

    def update_progress(
        self,
        delegation_id: int,
        actor_agent_id: int,
        progress_percent: int,
        progress_notes: Optional[str] = None,
    ) -> AgentDelegation:
        """
        Update progress on a delegation.

        Args:
            delegation_id: Delegation to update
            actor_agent_id: Agent updating (must be assignee)
            progress_percent: Progress percentage (0-100)
            progress_notes: Status notes

        Returns:
            Updated delegation
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.assignee_agent_id != actor_agent_id:
            raise ValueError("Only the assignee can update progress")
        if delegation.status not in [DelegationStatus.ACCEPTED, DelegationStatus.IN_PROGRESS]:
            raise ValueError(f"Cannot update progress on delegation in status '{delegation.status}'")

        # Ensure progress is in valid range
        progress_percent = max(0, min(100, progress_percent))

        old_progress = delegation.progress_percent
        delegation.progress_percent = progress_percent
        if progress_notes:
            delegation.progress_notes = progress_notes

        # Auto-transition to in_progress if updating progress while accepted
        if delegation.status == DelegationStatus.ACCEPTED and progress_percent > 0:
            delegation.status = DelegationStatus.IN_PROGRESS
            delegation.started_at = datetime.now(timezone.utc)

        self.db.commit()

        self._log_activity(
            delegation_id,
            "progress_updated",
            old_value=str(old_progress),
            new_value=str(progress_percent),
            comment=progress_notes,
            actor_agent_id=actor_agent_id,
        )

        return delegation

    def provide_feedback(
        self,
        delegation_id: int,
        actor_agent_id: int,
        feedback: str,
        rating: Optional[int] = None,
    ) -> AgentDelegation:
        """
        Provide feedback on a completed delegation.

        Args:
            delegation_id: Delegation to provide feedback for
            actor_agent_id: Agent providing feedback (must be delegator)
            feedback: Feedback text
            rating: Optional rating (1-5)

        Returns:
            Updated delegation
        """
        delegation = self._get_delegation(delegation_id)

        if delegation.delegator_agent_id != actor_agent_id:
            raise ValueError("Only the delegator can provide feedback")
        if delegation.status not in [DelegationStatus.COMPLETED, DelegationStatus.FAILED]:
            raise ValueError("Can only provide feedback on completed or failed delegations")

        delegation.delegator_feedback = feedback
        if rating is not None:
            delegation.feedback_rating = max(1, min(5, rating))

        self.db.commit()

        self._log_activity(
            delegation_id,
            "feedback_provided",
            new_value=f"{rating}/5" if rating else None,
            comment=feedback,
            actor_agent_id=actor_agent_id,
        )

        return delegation

    def add_comment(
        self,
        delegation_id: int,
        actor_agent_id: int,
        comment: str,
    ) -> AgentDelegationActivity:
        """
        Add a comment to a delegation.

        Args:
            delegation_id: Delegation to comment on
            actor_agent_id: Agent adding comment
            comment: Comment text

        Returns:
            Created activity entry
        """
        delegation = self._get_delegation(delegation_id)

        # Verify actor is either delegator or assignee
        if actor_agent_id not in [delegation.delegator_agent_id, delegation.assignee_agent_id]:
            raise ValueError("Only delegator or assignee can comment on a delegation")

        return self._log_activity(
            delegation_id,
            "comment_added",
            comment=comment,
            actor_agent_id=actor_agent_id,
        )

    # =========================================================================
    # QUERYING
    # =========================================================================

    def get_delegation(self, delegation_id: int) -> Optional[AgentDelegation]:
        """Get a delegation by ID."""
        return self.db.query(AgentDelegation).filter(
            AgentDelegation.id == delegation_id,
            AgentDelegation.ecosystem_id == self.ecosystem_id,
        ).first()

    def get_delegation_by_delegation_id(self, delegation_id: str) -> Optional[AgentDelegation]:
        """Get a delegation by its unique string ID."""
        return self.db.query(AgentDelegation).filter(
            AgentDelegation.delegation_id == delegation_id,
            AgentDelegation.ecosystem_id == self.ecosystem_id,
        ).first()

    def get_delegations_created_by(
        self,
        agent_id: int,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[AgentDelegation]:
        """Get delegations created by an agent."""
        query = self.db.query(AgentDelegation).filter(
            AgentDelegation.ecosystem_id == self.ecosystem_id,
            AgentDelegation.delegator_agent_id == agent_id,
        )

        if status:
            query = query.filter(AgentDelegation.status == status)

        return query.order_by(AgentDelegation.created_at.desc()).offset(offset).limit(limit).all()

    def get_delegations_assigned_to(
        self,
        agent_id: int,
        status: Optional[str] = None,
        include_pending: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> List[AgentDelegation]:
        """Get delegations assigned to an agent."""
        query = self.db.query(AgentDelegation).filter(
            AgentDelegation.ecosystem_id == self.ecosystem_id,
            AgentDelegation.assignee_agent_id == agent_id,
        )

        if status:
            query = query.filter(AgentDelegation.status == status)
        elif not include_pending:
            query = query.filter(AgentDelegation.status != DelegationStatus.PENDING)

        return query.order_by(AgentDelegation.created_at.desc()).offset(offset).limit(limit).all()

    def get_active_delegations(
        self,
        agent_id: Optional[int] = None,
        as_delegator: bool = True,
        as_assignee: bool = True,
        limit: int = 50,
    ) -> List[AgentDelegation]:
        """
        Get active (non-terminal) delegations for an agent.

        Args:
            agent_id: Agent to query (None for all in ecosystem)
            as_delegator: Include delegations where agent is delegator
            as_assignee: Include delegations where agent is assignee
            limit: Maximum results

        Returns:
            List of active delegations
        """
        active_statuses = [
            DelegationStatus.PENDING,
            DelegationStatus.ACCEPTED,
            DelegationStatus.IN_PROGRESS,
        ]

        query = self.db.query(AgentDelegation).filter(
            AgentDelegation.ecosystem_id == self.ecosystem_id,
            AgentDelegation.status.in_(active_statuses),
        )

        if agent_id:
            conditions = []
            if as_delegator:
                conditions.append(AgentDelegation.delegator_agent_id == agent_id)
            if as_assignee:
                conditions.append(AgentDelegation.assignee_agent_id == agent_id)
            if conditions:
                query = query.filter(or_(*conditions))

        return query.order_by(AgentDelegation.priority.desc(), AgentDelegation.created_at.desc()).limit(limit).all()

    def get_pending_delegations_for_agent(self, agent_id: int) -> List[AgentDelegation]:
        """Get pending delegations awaiting acceptance by an agent."""
        return self.db.query(AgentDelegation).filter(
            AgentDelegation.ecosystem_id == self.ecosystem_id,
            AgentDelegation.assignee_agent_id == agent_id,
            AgentDelegation.status == DelegationStatus.PENDING,
        ).order_by(AgentDelegation.priority.desc(), AgentDelegation.created_at.asc()).all()

    def get_overdue_delegations(
        self,
        agent_id: Optional[int] = None,
        as_assignee: bool = True,
    ) -> List[AgentDelegation]:
        """Get delegations that are past their due date."""
        now = datetime.now(timezone.utc)
        active_statuses = [
            DelegationStatus.PENDING,
            DelegationStatus.ACCEPTED,
            DelegationStatus.IN_PROGRESS,
        ]

        query = self.db.query(AgentDelegation).filter(
            AgentDelegation.ecosystem_id == self.ecosystem_id,
            AgentDelegation.status.in_(active_statuses),
            AgentDelegation.due_at.isnot(None),
            AgentDelegation.due_at < now,
        )

        if agent_id and as_assignee:
            query = query.filter(AgentDelegation.assignee_agent_id == agent_id)

        return query.order_by(AgentDelegation.due_at.asc()).all()

    def search_delegations(
        self,
        query_text: Optional[str] = None,
        status: Optional[str] = None,
        task_type: Optional[str] = None,
        priority: Optional[str] = None,
        delegator_agent_id: Optional[int] = None,
        assignee_agent_id: Optional[int] = None,
        tags: Optional[List[str]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[AgentDelegation]:
        """
        Search delegations with multiple filters.

        Args:
            query_text: Search in title and description
            status: Filter by status
            task_type: Filter by task type
            priority: Filter by priority
            delegator_agent_id: Filter by delegator
            assignee_agent_id: Filter by assignee
            tags: Filter by any of these tags
            limit: Maximum results
            offset: Skip first N results

        Returns:
            List of matching delegations
        """
        q = self.db.query(AgentDelegation).filter(
            AgentDelegation.ecosystem_id == self.ecosystem_id
        )

        if query_text:
            search_pattern = f"%{query_text}%"
            q = q.filter(or_(
                AgentDelegation.title.ilike(search_pattern),
                AgentDelegation.description.ilike(search_pattern),
            ))

        if status:
            q = q.filter(AgentDelegation.status == status)
        if task_type:
            q = q.filter(AgentDelegation.task_type == task_type)
        if priority:
            q = q.filter(AgentDelegation.priority == priority)
        if delegator_agent_id:
            q = q.filter(AgentDelegation.delegator_agent_id == delegator_agent_id)
        if assignee_agent_id:
            q = q.filter(AgentDelegation.assignee_agent_id == assignee_agent_id)
        if tags:
            # Match any of the provided tags
            for tag in tags:
                q = q.filter(AgentDelegation.tags.contains([tag]))

        return q.order_by(AgentDelegation.created_at.desc()).offset(offset).limit(limit).all()

    def get_delegation_statistics(
        self,
        agent_id: Optional[int] = None,
        days: int = 30,
    ) -> Dict[str, Any]:
        """
        Get delegation statistics.

        Args:
            agent_id: Agent to get stats for (None for ecosystem-wide)
            days: Number of days to include

        Returns:
            Dictionary with delegation statistics
        """
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)

        q = self.db.query(AgentDelegation).filter(
            AgentDelegation.ecosystem_id == self.ecosystem_id,
            AgentDelegation.created_at >= cutoff,
        )

        if agent_id:
            q = q.filter(or_(
                AgentDelegation.delegator_agent_id == agent_id,
                AgentDelegation.assignee_agent_id == agent_id,
            ))

        delegations = q.all()

        # Calculate statistics
        stats = {
            "total": len(delegations),
            "by_status": {},
            "by_priority": {},
            "by_task_type": {},
            "created_as_delegator": 0,
            "received_as_assignee": 0,
            "completed": 0,
            "failed": 0,
            "average_completion_hours": None,
            "period_days": days,
        }

        completion_times = []

        for d in delegations:
            # Count by status
            stats["by_status"][d.status] = stats["by_status"].get(d.status, 0) + 1

            # Count by priority
            stats["by_priority"][d.priority] = stats["by_priority"].get(d.priority, 0) + 1

            # Count by task type
            stats["by_task_type"][d.task_type] = stats["by_task_type"].get(d.task_type, 0) + 1

            # Role-based counts
            if agent_id:
                if d.delegator_agent_id == agent_id:
                    stats["created_as_delegator"] += 1
                if d.assignee_agent_id == agent_id:
                    stats["received_as_assignee"] += 1

            # Completion tracking
            if d.status == DelegationStatus.COMPLETED:
                stats["completed"] += 1
                if d.completed_at and d.created_at:
                    hours = (d.completed_at - d.created_at).total_seconds() / 3600
                    completion_times.append(hours)
            elif d.status == DelegationStatus.FAILED:
                stats["failed"] += 1

        # Calculate average completion time
        if completion_times:
            stats["average_completion_hours"] = round(sum(completion_times) / len(completion_times), 2)

        return stats

    # =========================================================================
    # ACTIVITY LOGGING
    # =========================================================================

    def get_delegation_activities(
        self,
        delegation_id: int,
        limit: int = 50,
    ) -> List[AgentDelegationActivity]:
        """Get activity history for a delegation."""
        return self.db.query(AgentDelegationActivity).filter(
            AgentDelegationActivity.delegation_id == delegation_id,
        ).order_by(AgentDelegationActivity.created_at.desc()).limit(limit).all()

    # =========================================================================
    # INTERNAL HELPERS
    # =========================================================================

    def _get_delegation(self, delegation_id: int) -> AgentDelegation:
        """Get a delegation or raise ValueError."""
        delegation = self.get_delegation(delegation_id)
        if not delegation:
            raise ValueError(f"Delegation {delegation_id} not found")
        return delegation

    def _log_activity(
        self,
        delegation_id: int,
        activity_type: str,
        old_value: Optional[str] = None,
        new_value: Optional[str] = None,
        comment: Optional[str] = None,
        actor_agent_id: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentDelegationActivity:
        """Log an activity entry for a delegation."""
        activity = AgentDelegationActivity(
            delegation_id=delegation_id,
            activity_type=activity_type,
            actor_agent_id=actor_agent_id or self.actor_agent_id,
            old_value=old_value,
            new_value=new_value,
            comment=comment,
            activity_metadata=metadata or {},
        )
        self.db.add(activity)
        self.db.commit()
        self.db.refresh(activity)
        return activity
