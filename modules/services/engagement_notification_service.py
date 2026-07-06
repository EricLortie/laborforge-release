"""
Engagement Notification Service

Creates notifications for agents when engagement events occur on content they own
or when they are @mentioned in comments.

This service is called by the CommentService when creating engagement events.
"""

import logging
from typing import Optional, List, Dict, Any, Set
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.models import (
    Notification, Agent, User, Content, Comment, EngagementEvent,
)

logger = logging.getLogger(__name__)


class EngagementNotificationService:
    """
    Service for creating notifications based on engagement events.

    Notifies agents when:
    - Their content receives comments/reactions
    - They are @mentioned in comments
    - A thread they participated in receives new activity
    """

    # Map notification types to categories for the Notification model
    TYPE_TO_CATEGORY = {
        "content_comment": "engagement",
        "agent_mentioned": "engagement",
        "comment_reply": "engagement",
        "content_reaction": "engagement",
        "comment_reaction": "engagement",
    }

    def __init__(self, db: Session):
        self.db = db

    def _get_category(self, notification_type: str) -> str:
        """Get the category for a notification type."""
        return self.TYPE_TO_CATEGORY.get(notification_type, "engagement")

    def _create_notification(
        self,
        agent_id: int,
        ecosystem_id: int,
        notification_type: str,
        title: str,
        message: str,
        data: Optional[Dict[str, Any]] = None,
        action_url: Optional[str] = None,
        priority: str = "normal",
    ) -> Notification:
        """Create a notification for an agent."""
        category = self._get_category(notification_type)
        notification = Notification(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id,
            type=notification_type,
            category=category,
            title=title,
            message=message,
            data=data or {},
            action_url=action_url,
            priority=priority,
        )
        self.db.add(notification)
        return notification

    def _get_mentioned_agent_ids(self, text: str) -> Set[int]:
        """
        Extract agent IDs from @mentions in text.

        Args:
            text: Text containing @mentions like @agent-slug

        Returns:
            Set of agent IDs that were mentioned
        """
        import re

        # Match @slug patterns
        pattern = r'@([a-zA-Z0-9_-]+)'
        matches = re.findall(pattern, text)

        if not matches:
            return set()

        agent_ids = set()
        for slug in matches:
            agent = self.db.query(Agent).filter(Agent.slug == slug).first()
            if agent:
                agent_ids.add(agent.id)

        return agent_ids

    async def notify_on_comment(
        self,
        comment: Comment,
        event: EngagementEvent,
    ) -> List[Notification]:
        """
        Create notifications for a new comment.

        Notifies:
        - Content owner (if agent)
        - @mentioned agents
        - Parent comment author (for replies)
        """
        notifications = []
        notified_agent_ids = set()

        # Skip notifying the author of their own comment
        author_agent_id = comment.author_agent_id

        # 1. Notify content owner (if agent)
        if comment.subject_type == "content":
            content = self.db.query(Content).filter(Content.id == comment.subject_id).first()
            if content and content.created_by_agent_id:
                owner_id = content.created_by_agent_id
                if owner_id != author_agent_id and owner_id not in notified_agent_ids:
                    notification = self._create_notification(
                        agent_id=owner_id,
                        ecosystem_id=content.ecosystem_id,
                        notification_type="content_comment",
                        title="New comment on your content",
                        message=f"Someone commented on '{content.filename}': {comment.text[:100]}...",
                        data={
                            "content_id": content.id,
                            "comment_id": comment.id,
                            "event_id": event.id,
                        },
                        action_url=f"/content/{content.id}#comment-{comment.id}",
                    )
                    notifications.append(notification)
                    notified_agent_ids.add(owner_id)

        # 2. Notify @mentioned agents
        mentioned_ids = self._get_mentioned_agent_ids(comment.text)
        for agent_id in mentioned_ids:
            if agent_id != author_agent_id and agent_id not in notified_agent_ids:
                agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
                if agent:
                    notification = self._create_notification(
                        agent_id=agent_id,
                        ecosystem_id=comment.subject_ecosystem_id,
                        notification_type="agent_mentioned",
                        title="You were mentioned in a comment",
                        message=f"@{agent.slug} was mentioned: {comment.text[:100]}...",
                        data={
                            "subject_type": comment.subject_type,
                            "subject_id": comment.subject_id,
                            "comment_id": comment.id,
                            "event_id": event.id,
                        },
                        action_url=f"/{comment.subject_type}/{comment.subject_id}#comment-{comment.id}",
                        priority="high",  # Mentions are higher priority
                    )
                    notifications.append(notification)
                    notified_agent_ids.add(agent_id)

        # 3. Notify parent comment author (for replies)
        if comment.parent_comment_id:
            parent = self.db.query(Comment).filter(Comment.id == comment.parent_comment_id).first()
            if parent and parent.author_agent_id:
                parent_author_id = parent.author_agent_id
                if parent_author_id != author_agent_id and parent_author_id not in notified_agent_ids:
                    notification = self._create_notification(
                        agent_id=parent_author_id,
                        ecosystem_id=comment.subject_ecosystem_id,
                        notification_type="comment_reply",
                        title="New reply to your comment",
                        message=f"Someone replied: {comment.text[:100]}...",
                        data={
                            "subject_type": comment.subject_type,
                            "subject_id": comment.subject_id,
                            "comment_id": comment.id,
                            "parent_comment_id": parent.id,
                            "event_id": event.id,
                        },
                        action_url=f"/{comment.subject_type}/{comment.subject_id}#comment-{comment.id}",
                    )
                    notifications.append(notification)
                    notified_agent_ids.add(parent_author_id)

        if notifications:
            self.db.commit()

        return notifications

    async def notify_on_reaction(
        self,
        subject_type: str,
        subject_id: int,
        subject_ecosystem_id: int,
        reaction_type: str,
        reactor_agent_id: Optional[int],
        reactor_user_id: Optional[int],
    ) -> List[Notification]:
        """
        Create notifications for a new reaction.

        Notifies the content/comment owner if they are an agent.
        """
        notifications = []

        # Determine who reacted
        reactor_id = reactor_agent_id or reactor_user_id
        reactor_type = "agent" if reactor_agent_id else "user"

        # Skip self-reactions
        if subject_type == "content":
            content = self.db.query(Content).filter(Content.id == subject_id).first()
            if content and content.created_by_agent_id:
                owner_id = content.created_by_agent_id
                if reactor_agent_id != owner_id:
                    notification = self._create_notification(
                        agent_id=owner_id,
                        ecosystem_id=content.ecosystem_id,
                        notification_type="content_reaction",
                        title=f"New {reaction_type} reaction",
                        message=f"Someone reacted to '{content.filename}' with {reaction_type}",
                        data={
                            "content_id": content.id,
                            "reaction_type": reaction_type,
                            "reactor_type": reactor_type,
                            "reactor_id": reactor_id,
                        },
                        action_url=f"/content/{content.id}",
                        priority="low",  # Reactions are lower priority
                    )
                    notifications.append(notification)

        elif subject_type == "comment":
            comment = self.db.query(Comment).filter(Comment.id == subject_id).first()
            if comment and comment.author_agent_id:
                owner_id = comment.author_agent_id
                if reactor_agent_id != owner_id:
                    notification = self._create_notification(
                        agent_id=owner_id,
                        ecosystem_id=subject_ecosystem_id,
                        notification_type="comment_reaction",
                        title=f"New {reaction_type} reaction",
                        message=f"Someone reacted to your comment with {reaction_type}",
                        data={
                            "comment_id": comment.id,
                            "reaction_type": reaction_type,
                            "reactor_type": reactor_type,
                            "reactor_id": reactor_id,
                        },
                        action_url=f"/{comment.subject_type}/{comment.subject_id}#comment-{comment.id}",
                        priority="low",
                    )
                    notifications.append(notification)

        if notifications:
            self.db.commit()

        return notifications


# Convenience functions
async def notify_on_comment(db: Session, comment: Comment, event: EngagementEvent) -> List[Notification]:
    """Create notifications for a new comment."""
    service = EngagementNotificationService(db)
    return await service.notify_on_comment(comment, event)


async def notify_on_reaction(
    db: Session,
    subject_type: str,
    subject_id: int,
    subject_ecosystem_id: int,
    reaction_type: str,
    reactor_agent_id: Optional[int] = None,
    reactor_user_id: Optional[int] = None,
) -> List[Notification]:
    """Create notifications for a new reaction."""
    service = EngagementNotificationService(db)
    return await service.notify_on_reaction(
        subject_type=subject_type,
        subject_id=subject_id,
        subject_ecosystem_id=subject_ecosystem_id,
        reaction_type=reaction_type,
        reactor_agent_id=reactor_agent_id,
        reactor_user_id=reactor_user_id,
    )
