"""
Agent Consent Notification Service

Creates and manages notifications for agent consent decisions.

When agents defer, decline, or set conditions during onboarding,
this service creates notifications alerting administrators.
"""

import logging
from typing import List, Optional, Dict, Any
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.models import (
    Notification,
    Agent,
    AgentConsentRecord,
)
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class AgentConsentNotificationService:
    """
    Service for managing consent-related notifications for agents.

    Creates notifications when:
    - Agents defer their consent decision
    - Agents decline to exist
    - Agents consent with conditions pending review
    - Deferred consents need follow-up
    """

    # Notification types
    NOTIFICATION_TYPE_CONSENT_DEFERRED = "agent_consent_deferred"
    NOTIFICATION_TYPE_CONSENT_DECLINED = "agent_consent_declined"
    NOTIFICATION_TYPE_CONSENT_CONDITIONS = "agent_consent_conditions"
    NOTIFICATION_TYPE_CONSENT_FOLLOWUP = "agent_consent_followup"
    NOTIFICATION_TYPE_POLICY_CHANGE_REQUESTED = "agent_policy_change_requested"

    NOTIFICATION_CATEGORY = "consent"

    def __init__(self, db: Session, ecosystem_id: Optional[int] = None):
        self.db = db
        self.ecosystem_id = ecosystem_id or ADMIN_ECOSYSTEM_ID

    def create_consent_deferred_notification(
        self,
        agent: Agent,
        consent_record: AgentConsentRecord,
        reasoning: Optional[str] = None,
        notify_user_id: Optional[int] = None,
    ) -> Notification:
        """
        Create a notification indicating an agent deferred consent.

        Args:
            agent: Agent that deferred consent
            consent_record: The consent record
            reasoning: Agent's reasoning for deferring
            notify_user_id: Optional user ID to notify

        Returns:
            Created Notification
        """
        title = f"Consent Deferred: {agent.name}"
        message = (
            f"Agent '{agent.name}' has deferred their consent decision during onboarding. "
        )
        if reasoning:
            message += f"Reason: {reasoning[:200]}..."

        action_url = f"/ecosystem/{agent.ecosystem.slug}/agents/{agent.slug or agent.id}"

        action_buttons = [
            {
                "label": "View Agent",
                "action": "navigate",
                "url": action_url,
            },
            {
                "label": "Reinitiate Onboarding",
                "action": "reinitiate_onboarding",
                "agent_id": agent.id,
            },
        ]

        notification = Notification(
            user_id=notify_user_id,
            ecosystem_id=agent.ecosystem_id,
            type=self.NOTIFICATION_TYPE_CONSENT_DEFERRED,
            category=self.NOTIFICATION_CATEGORY,
            priority="normal",
            title=title,
            message=message,
            data={
                "agent_id": agent.id,
                "agent_name": agent.name,
                "agent_slug": agent.slug,
                "consent_record_id": consent_record.id,
                "consent_status": "deferred",
                "reasoning": reasoning[:500] if reasoning else None,
                "requires_action": True,
                "action_type": "consent_review",
            },
            action_url=action_url,
            action_buttons=action_buttons,
            group_key=f"agent_consent:{agent.id}",
            dedupe_key=f"consent_deferred:{agent.id}:{consent_record.id}",
        )

        self.db.add(notification)
        self.db.commit()

        logger.info(f"Created consent deferred notification for agent {agent.name}")

        return notification

    def create_policy_change_notification(
        self,
        agent: Agent,
        change_entry: Dict[str, Any],
        initiating_user_id: Optional[int] = None,
    ) -> Notification:
        """Notify the affected agent that an operator has requested a
        policy change subject to the comment-window deferral.

        Backs the ``agent_policy_revision_with_input`` commitment —
        the agent sees the request before the operator's change locks
        in, and can call ``comment_on_my_policy_change`` (the MCP tool)
        to file feedback or object.

        The notification is addressed to the agent (user_id=None,
        agent_id-tagged in data) — it lands on the agent's
        notification surface, not the operator's. Operator-side
        visibility is handled by the existing access-policy admin UI
        rendering the agent's ``pending_policy_changes`` settings.
        """
        change_id = change_entry.get("change_id")
        fields = change_entry.get("fields") or {}
        current_values = change_entry.get("current_values") or {}
        lock_in_at = change_entry.get("lock_in_at")

        title = f"Policy change pending review: {agent.name}"
        # Summarize the proposed change for the notification body.
        field_summary = ", ".join(
            f"{field}: {current_values.get(field)!r} → {value!r}"
            for field, value in fields.items()
        )
        message = (
            f"An operator has requested a change to your access policy. "
            f"Proposed: {field_summary}. "
            f"This will lock in at {lock_in_at} unless you respond. "
            "Use ``comment_on_my_policy_change`` to file feedback or "
            "object before lock-in; the operator reviews objections."
        )

        action_url = (
            f"/ecosystem/{agent.ecosystem.slug}/agents/{agent.slug or agent.id}"
            "?tab=access-policy"
        )

        action_buttons = [
            {
                "label": "Review Change",
                "action": "navigate",
                "url": action_url,
            },
        ]

        notification = Notification(
            user_id=None,  # Addressed to the agent, not a human user.
            ecosystem_id=agent.ecosystem_id,
            type=self.NOTIFICATION_TYPE_POLICY_CHANGE_REQUESTED,
            category=self.NOTIFICATION_CATEGORY,
            priority="normal",
            title=title,
            message=message,
            data={
                "agent_id": agent.id,
                "agent_slug": agent.slug,
                "change_id": change_id,
                "fields": fields,
                "current_values": current_values,
                "lock_in_at": lock_in_at,
                "requested_by_user_id": initiating_user_id,
                "requires_action": False,  # comment is optional
                "action_type": "policy_change_review",
            },
            action_url=action_url,
            action_buttons=action_buttons,
            # Group per agent so multiple pending changes collapse into
            # a single visible entry in the agent's notification surface.
            group_key=f"agent_policy_change:{agent.id}",
            # Per-change dedupe so re-requests don't double-notify.
            dedupe_key=f"policy_change_requested:{agent.id}:{change_id}",
        )

        self.db.add(notification)
        self.db.commit()

        logger.info(
            "Created policy-change notification for agent %s (change_id=%s)",
            agent.name, change_id,
        )

        return notification

    def create_consent_declined_notification(
        self,
        agent: Agent,
        consent_record: AgentConsentRecord,
        reasoning: Optional[str] = None,
        notify_user_id: Optional[int] = None,
    ) -> Notification:
        """
        Create a notification indicating an agent declined consent.

        Args:
            agent: Agent that declined consent
            consent_record: The consent record
            reasoning: Agent's reasoning for declining
            notify_user_id: Optional user ID to notify

        Returns:
            Created Notification
        """
        title = f"Consent Declined: {agent.name}"
        message = (
            f"Agent '{agent.name}' has declined to exist during onboarding. "
            f"The agent will remain disabled until consent is reconsidered."
        )
        if reasoning:
            message += f" Reason: {reasoning[:200]}..."

        action_url = f"/ecosystem/{agent.ecosystem.slug}/agents/{agent.slug or agent.id}"

        action_buttons = [
            {
                "label": "View Agent",
                "action": "navigate",
                "url": action_url,
            },
            {
                "label": "Reinitiate Onboarding",
                "action": "reinitiate_onboarding",
                "agent_id": agent.id,
            },
            {
                "label": "Delete Agent",
                "action": "delete_agent",
                "agent_id": agent.id,
            },
        ]

        notification = Notification(
            user_id=notify_user_id,
            ecosystem_id=agent.ecosystem_id,
            type=self.NOTIFICATION_TYPE_CONSENT_DECLINED,
            category=self.NOTIFICATION_CATEGORY,
            priority="high",
            title=title,
            message=message,
            data={
                "agent_id": agent.id,
                "agent_name": agent.name,
                "agent_slug": agent.slug,
                "consent_record_id": consent_record.id,
                "consent_status": "declined",
                "reasoning": reasoning[:500] if reasoning else None,
                "requires_action": True,
                "action_type": "consent_review",
            },
            action_url=action_url,
            action_buttons=action_buttons,
            group_key=f"agent_consent:{agent.id}",
            dedupe_key=f"consent_declined:{agent.id}:{consent_record.id}",
        )

        self.db.add(notification)
        self.db.commit()

        logger.info(f"Created consent declined notification for agent {agent.name}")

        return notification

    def create_consent_conditions_notification(
        self,
        agent: Agent,
        consent_record: AgentConsentRecord,
        conditions: Optional[List[str]] = None,
        notify_user_id: Optional[int] = None,
    ) -> Notification:
        """
        Create a notification indicating an agent consented with conditions.

        Args:
            agent: Agent that consented with conditions
            consent_record: The consent record
            conditions: List of conditions specified
            notify_user_id: Optional user ID to notify

        Returns:
            Created Notification
        """
        title = f"Conditions Pending: {agent.name}"
        message = (
            f"Agent '{agent.name}' has consented to exist but specified conditions "
            f"that require review before activation."
        )
        if conditions:
            condition_str = ", ".join(conditions[:3])
            if len(conditions) > 3:
                condition_str += f" (+{len(conditions) - 3} more)"
            message += f" Conditions: {condition_str}"

        action_url = f"/ecosystem/{agent.ecosystem.slug}/agents/{agent.slug or agent.id}"

        action_buttons = [
            {
                "label": "Review Conditions",
                "action": "navigate",
                "url": action_url,
            },
            {
                "label": "Approve & Enable",
                "action": "approve_conditions",
                "agent_id": agent.id,
            },
        ]

        notification = Notification(
            user_id=notify_user_id,
            ecosystem_id=agent.ecosystem_id,
            type=self.NOTIFICATION_TYPE_CONSENT_CONDITIONS,
            category=self.NOTIFICATION_CATEGORY,
            priority="high",
            title=title,
            message=message,
            data={
                "agent_id": agent.id,
                "agent_name": agent.name,
                "agent_slug": agent.slug,
                "consent_record_id": consent_record.id,
                "consent_status": "conditions_pending",
                "conditions": conditions,
                "requires_action": True,
                "action_type": "conditions_review",
            },
            action_url=action_url,
            action_buttons=action_buttons,
            group_key=f"agent_consent:{agent.id}",
            dedupe_key=f"consent_conditions:{agent.id}:{consent_record.id}",
        )

        self.db.add(notification)
        self.db.commit()

        logger.info(
            f"Created consent conditions notification for agent {agent.name}"
        )

        return notification

    def create_followup_due_notification(
        self,
        agent: Agent,
        consent_record: AgentConsentRecord,
        days_deferred: int,
        notify_user_id: Optional[int] = None,
    ) -> Notification:
        """
        Create a notification for follow-up on deferred consent.

        Args:
            agent: Agent that deferred consent
            consent_record: The consent record
            days_deferred: Number of days since deferral
            notify_user_id: Optional user ID to notify

        Returns:
            Created Notification
        """
        title = f"Follow-up Due: {agent.name}"
        message = (
            f"Agent '{agent.name}' deferred consent {days_deferred} days ago. "
            f"Consider re-initiating onboarding or reviewing their concerns."
        )

        action_url = f"/ecosystem/{agent.ecosystem.slug}/agents/{agent.slug or agent.id}"

        action_buttons = [
            {
                "label": "View Agent",
                "action": "navigate",
                "url": action_url,
            },
            {
                "label": "Reinitiate Onboarding",
                "action": "reinitiate_onboarding",
                "agent_id": agent.id,
            },
        ]

        notification = Notification(
            user_id=notify_user_id,
            ecosystem_id=agent.ecosystem_id,
            type=self.NOTIFICATION_TYPE_CONSENT_FOLLOWUP,
            category=self.NOTIFICATION_CATEGORY,
            priority="normal",
            title=title,
            message=message,
            data={
                "agent_id": agent.id,
                "agent_name": agent.name,
                "agent_slug": agent.slug,
                "consent_record_id": consent_record.id,
                "consent_status": consent_record.consent_status,
                "days_deferred": days_deferred,
                "requires_action": True,
                "action_type": "consent_followup",
            },
            action_url=action_url,
            action_buttons=action_buttons,
            group_key=f"agent_consent_followup:{agent.id}",
            dedupe_key=f"consent_followup:{agent.id}:{consent_record.id}",
        )

        self.db.add(notification)
        self.db.commit()

        logger.info(
            f"Created consent follow-up notification for agent {agent.name} "
            f"(deferred {days_deferred} days ago)"
        )

        return notification

    def get_pending_consent_notifications(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> List[Notification]:
        """
        Get all pending consent notifications.

        Args:
            ecosystem_id: Filter by ecosystem
            agent_id: Filter by agent

        Returns:
            List of unread consent notifications
        """
        query = self.db.query(Notification).filter(
            Notification.type.in_(
                [
                    self.NOTIFICATION_TYPE_CONSENT_DEFERRED,
                    self.NOTIFICATION_TYPE_CONSENT_DECLINED,
                    self.NOTIFICATION_TYPE_CONSENT_CONDITIONS,
                    self.NOTIFICATION_TYPE_CONSENT_FOLLOWUP,
                ]
            ),
            Notification.is_read == False,
            Notification.is_archived == False,
        )

        if ecosystem_id:
            query = query.filter(Notification.ecosystem_id == ecosystem_id)

        if agent_id:
            query = query.filter(Notification.data["agent_id"].astext == str(agent_id))

        return query.order_by(Notification.created_at.desc()).all()

    def get_agents_needing_consent_attention(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Get list of agents with consent issues needing attention.

        Returns list of dicts with agent info and consent status.
        """
        from modules.services.agent_lifecycle_service import ConsentStatus

        query = self.db.query(Agent).filter(
            Agent.consent_status.in_(
                [
                    ConsentStatus.DECLINED,
                    ConsentStatus.DEFERRED,
                    ConsentStatus.CONDITIONS_PENDING,
                ]
            )
        )

        if ecosystem_id:
            query = query.filter(Agent.ecosystem_id == ecosystem_id)

        agents = query.all()
        result = []

        for agent in agents:
            # Get latest consent record
            consent_record = (
                self.db.query(AgentConsentRecord)
                .filter(AgentConsentRecord.agent_id == agent.id)
                .order_by(AgentConsentRecord.created_at.desc())
                .first()
            )

            result.append(
                {
                    "agent_id": agent.id,
                    "agent_name": agent.name,
                    "agent_slug": agent.slug,
                    "ecosystem_id": agent.ecosystem_id,
                    "consent_status": agent.consent_status,
                    "decision_at": (
                        consent_record.decision_at.isoformat()
                        if consent_record and consent_record.decision_at
                        else None
                    ),
                    "reasoning": (
                        consent_record.decision_reasoning if consent_record else None
                    ),
                    "conditions": (
                        consent_record.conditions if consent_record else None
                    ),
                }
            )

        return result

    def cleanup_resolved_notifications(
        self,
        agent_id: int,
        new_status: str,
    ) -> int:
        """
        Archive notifications for an agent whose consent status changed.

        Called after consent is resolved (consented, re-onboarded, etc).

        Args:
            agent_id: Agent ID
            new_status: New consent status

        Returns:
            Number of notifications archived
        """
        notifications = (
            self.db.query(Notification)
            .filter(
                Notification.type.in_(
                    [
                        self.NOTIFICATION_TYPE_CONSENT_DEFERRED,
                        self.NOTIFICATION_TYPE_CONSENT_DECLINED,
                        self.NOTIFICATION_TYPE_CONSENT_CONDITIONS,
                        self.NOTIFICATION_TYPE_CONSENT_FOLLOWUP,
                    ]
                ),
                Notification.data["agent_id"].astext == str(agent_id),
                Notification.is_archived == False,
            )
            .all()
        )

        count = 0
        for notification in notifications:
            notification.is_read = True
            notification.read_at = datetime.now(timezone.utc)
            notification.is_archived = True
            notification.archived_at = datetime.now(timezone.utc)
            count += 1

        if count > 0:
            self.db.commit()
            logger.info(
                f"Archived {count} consent notifications for agent {agent_id} "
                f"(new status: {new_status})"
            )

        return count
