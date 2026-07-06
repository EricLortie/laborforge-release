"""
User Mention Notification Service

Notifies users when they are @mentioned in conversations.
"""

import logging
from typing import Dict, List, Optional
from sqlalchemy.orm import Session

from modules.models import User, Notification, Conversation, Message

logger = logging.getLogger(__name__)


class UserMentionNotificationService:
    """Notify users when they are @mentioned."""

    @classmethod
    async def notify_mentioned_users(
        cls,
        mentions: List[Dict],
        conversation: Conversation,
        message: Message,
        mentioner_user_id: int,
        ecosystem_id: int,
        db: Session,
    ) -> Dict:
        """
        Create notifications for mentioned users.

        Args:
            mentions: List of user mention dicts from MentionParser
            conversation: The conversation containing the mention
            message: The message with the mention
            mentioner_user_id: ID of user who made the mention
            ecosystem_id: Current ecosystem ID
            db: Database session

        Returns:
            {
                "notified": [list of user_ids notified],
                "skipped": [list of {user_id, reason} for skipped users]
            }
        """
        results = {"notified": [], "skipped": []}

        for mention in mentions:
            user_id = mention.get("user_id")
            if not user_id:
                continue

            # Don't notify yourself
            if user_id == mentioner_user_id:
                results["skipped"].append({"user_id": user_id, "reason": "self_mention"})
                continue

            # Get user to check notification preferences
            user = db.query(User).filter(User.id == user_id).first()
            if not user:
                results["skipped"].append({"user_id": user_id, "reason": "user_not_found"})
                continue

            # Check notification preferences
            if not cls._should_notify(user):
                results["skipped"].append({"user_id": user_id, "reason": "preferences"})
                continue

            # Get mentioner info for notification
            mentioner = db.query(User).filter(User.id == mentioner_user_id).first()
            mentioner_name = mentioner.display_name if mentioner else "Someone"

            # Build action URL
            action_url = f"/conversations/{conversation.id}"

            # Create notification
            notification = Notification(
                user_id=user_id,
                ecosystem_id=ecosystem_id,
                type="user_mention",
                category="conversation",
                priority="high",
                title=f"{mentioner_name} mentioned you",
                message=cls._truncate_content(message.content, 100),
                action_url=action_url,
                data={
                    "conversation_id": conversation.id,
                    "message_id": message.id,
                    "mentioned_by_user_id": mentioner_user_id,
                    "mentioned_by_username": mentioner.username if mentioner else None,
                },
            )
            db.add(notification)
            results["notified"].append(user_id)

            logger.info(
                f"Created mention notification for user {user_id} "
                f"(mentioned by user {mentioner_user_id} in conversation {conversation.id})"
            )

        try:
            db.commit()
        except Exception as e:
            db.rollback()
            logger.error(f"Failed to create mention notifications: {e}")
            raise

        return results

    @classmethod
    def _should_notify(cls, user: User) -> bool:
        """
        Check if user should receive mention notifications.

        Args:
            user: User to check

        Returns:
            True if user should be notified
        """
        if not user.is_active:
            return False

        # Check notification preferences
        prefs = user.notification_preferences or {}
        mention_prefs = prefs.get("mentions", {})

        # Default to enabled if not explicitly disabled
        if mention_prefs.get("enabled") is False:
            return False

        return True

    @classmethod
    def _truncate_content(cls, content: str, max_length: int = 100) -> str:
        """
        Truncate content for notification preview.

        Args:
            content: Full message content
            max_length: Maximum length

        Returns:
            Truncated content with ellipsis if needed
        """
        if not content:
            return ""

        if len(content) <= max_length:
            return content

        return content[:max_length - 3] + "..."
