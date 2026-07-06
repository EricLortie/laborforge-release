"""
Comment Service

Polymorphic service for managing comments on any entity type.
Handles comment creation, threading, moderation, and count management with multi-tenant awareness.

Usage:
    from modules.services.comment_service import CommentService, add_comment, get_comments

    # Via service instance
    service = CommentService(db)
    result = await service.add_comment(
        subject_type="content",
        subject_id=123,
        author_agent_id=456,
        text="Great analysis!",
    )

    # Via convenience functions
    result = await add_comment(db, "agent", agent_id, author_user_id=user.id, text="Excellent work!")
"""

import logging
import re
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.orm import Session
from sqlalchemy import and_, func, or_

from modules.models import Comment, EngagementEvent, Ecosystem, Agent, User, Content
from modules.models import Conversation, JobTemplate, LangGraphWorkflow, MCPServerDefinition
from modules.models import SocialActivity, SocialPost, SocialRoom, Task, WorkflowExecution
from modules.mixins.commentable import COMMENTABLE_SUBJECT_TYPES, is_valid_comment_subject_type
from modules.services.engagement_notification_service import notify_on_comment as create_engagement_notifications

logger = logging.getLogger(__name__)


@dataclass
class CommentResult:
    """Result of a comment operation."""
    success: bool
    comment_id: Optional[int] = None
    subject_type: Optional[str] = None
    subject_id: Optional[int] = None
    thread_depth: int = 0
    is_reply: bool = False
    is_cross_ecosystem: bool = False
    error: Optional[str] = None
    comment: Optional[Dict[str, Any]] = None
    engagement_event_id: Optional[int] = None


@dataclass
class CommentListResult:
    """Result of a comment list query."""
    success: bool
    comments: List[Dict[str, Any]] = field(default_factory=list)
    total_count: int = 0
    thread_count: int = 0
    page: int = 1
    per_page: int = 20
    has_more: bool = False
    error: Optional[str] = None


# Map subject_type to model class for polymorphic lookups.
# Must cover every type in COMMENTABLE_SUBJECT_TYPES — a type that passes
# validation but is missing here fails add_comment with a misleading
# "Subject not found" even when the subject exists (drift is guarded by
# tests/unit/services/test_comment_service_subject_resolution.py).
# Tenant scoping per model is resolved in _get_subject_ecosystem_id.
SUBJECT_TYPE_MODELS = {
    "content": Content,
    "agent": Agent,
    "comment": Comment,  # For nested replies
    "social_post": SocialPost,  # Comments on social posts
    "conversation": Conversation,  # Comments on conversation threads
    "workflow": LangGraphWorkflow,  # Comments on workflow definitions
    "ecosystem": Ecosystem,  # The subject IS the ecosystem
    "workflow_execution": WorkflowExecution,
    "social_room": SocialRoom,  # Tenant via owner_ecosystem_id
    "social_activity": SocialActivity,
    "job_template": JobTemplate,  # Tenant via owner_ecosystem_id
    "mcp_server_definition": MCPServerDefinition,  # Platform catalog row — no tenant column
    "task": Task,
}


class CommentService:
    """
    Service for managing polymorphic comments.

    Handles:
    - Adding comments with proper multi-tenant scoping
    - Threading (replies to comments)
    - Removing comments and updating counts
    - Querying comments by subject
    - Maintaining denormalized comment_count on subjects
    - Creating engagement events

    Multi-tenancy:
    - subject_ecosystem_id: Ecosystem owning the commented entity
    - author_ecosystem_id: Ecosystem of the commenting agent/user
    - Cross-ecosystem comments allowed for public entities
    """

    # Maximum thread depth allowed
    MAX_THREAD_DEPTH = 5

    def __init__(self, db: Session):
        self.db = db

    def _get_subject(self, subject_type: str, subject_id: int) -> Optional[Any]:
        """
        Load a subject entity by type and ID.

        Returns:
            The entity or None if not found
        """
        model_class = SUBJECT_TYPE_MODELS.get(subject_type)
        if not model_class:
            # Every commentable type must be mapped; an unmapped type here is
            # validation/resolution drift, not a missing subject.
            logger.warning(f"Unknown subject_type for model lookup: {subject_type}")
            return None

        return self.db.query(model_class).filter(model_class.id == subject_id).first()

    def _get_subject_ecosystem_id(self, subject_type: str, subject_id: int) -> Optional[int]:
        """
        Get the ecosystem ID for a subject.

        Returns:
            Ecosystem ID or None if subject not found
        """
        subject = self._get_subject(subject_type, subject_id)
        if not subject:
            # For comment subject type, query directly
            if subject_type == "comment":
                comment = self.db.query(Comment).filter(Comment.id == subject_id).first()
                return comment.subject_ecosystem_id if comment else None
            return None

        # Try common patterns for ecosystem_id
        if hasattr(subject, 'ecosystem_id'):
            return subject.ecosystem_id
        if hasattr(subject, 'get_ecosystem_id'):
            return subject.get_ecosystem_id()
        # Owner-scoped models (SocialRoom, JobTemplate)
        if hasattr(subject, 'owner_ecosystem_id'):
            return subject.owner_ecosystem_id
        # For ecosystem entities, the subject IS the ecosystem
        if subject_type == "ecosystem":
            return subject_id

        return None

    def _get_author_ecosystem_id(
        self,
        author_agent_id: Optional[int],
        author_user_id: Optional[int],
        ecosystem_id_hint: Optional[int] = None,
    ) -> Optional[int]:
        """
        Determine the author's ecosystem ID.

        Args:
            author_agent_id: Agent ID if author is an agent
            author_user_id: User ID if author is a user
            ecosystem_id_hint: Optional hint from calling context

        Returns:
            Ecosystem ID or None
        """
        if ecosystem_id_hint:
            return ecosystem_id_hint

        if author_agent_id:
            agent = self.db.query(Agent).filter(Agent.id == author_agent_id).first()
            return agent.ecosystem_id if agent else None

        # For users, we need an ecosystem context from the caller
        # Users can be members of multiple ecosystems
        return ecosystem_id_hint

    def _extract_mentions(self, text: str) -> List[str]:
        """
        Extract @mentions from comment text.

        Args:
            text: Comment text

        Returns:
            List of mentioned slugs (e.g., ["analyst", "researcher"])
        """
        # Match @slug patterns (alphanumeric, hyphen, underscore)
        pattern = r'@([a-zA-Z0-9_-]+)'
        matches = re.findall(pattern, text)
        return list(set(matches))  # Deduplicate

    def _update_subject_comment_count(self, subject_type: str, subject_id: int, delta: int = 1) -> None:
        """
        Update the denormalized comment count on a subject.

        Args:
            subject_type: Type of entity
            subject_id: ID of the entity
            delta: Amount to change count by (positive or negative)
        """
        subject = self._get_subject(subject_type, subject_id)
        if subject and hasattr(subject, 'comment_count'):
            if delta > 0:
                subject.increment_comment_count(delta)
            else:
                subject.decrement_comment_count(abs(delta))

    def _create_engagement_event(
        self,
        subject_type: str,
        subject_id: int,
        subject_ecosystem_id: int,
        event_type: str,
        comment_id: Optional[int],
        actor_agent_id: Optional[int],
        actor_user_id: Optional[int],
        actor_ecosystem_id: int,
        event_data: Optional[Dict[str, Any]] = None,
    ) -> EngagementEvent:
        """
        Create an engagement event for tracking and notifications.
        """
        event = EngagementEvent(
            subject_type=subject_type,
            subject_id=subject_id,
            subject_ecosystem_id=subject_ecosystem_id,
            comment_id=comment_id,
            event_type=event_type,
            actor_agent_id=actor_agent_id,
            actor_user_id=actor_user_id,
            actor_ecosystem_id=actor_ecosystem_id,
            event_data=event_data or {},
        )
        self.db.add(event)
        return event

    async def add_comment(
        self,
        subject_type: str,
        subject_id: int,
        text: str,
        author_agent_id: Optional[int] = None,
        author_user_id: Optional[int] = None,
        author_ecosystem_id: Optional[int] = None,
        parent_comment_id: Optional[int] = None,
        comment_metadata: Optional[Dict[str, Any]] = None,
    ) -> CommentResult:
        """
        Add a comment to an entity.

        Args:
            subject_type: Type of entity being commented on
            subject_id: ID of the entity
            text: Comment text
            author_agent_id: Agent ID (if agent is commenting)
            author_user_id: User ID (if user is commenting)
            author_ecosystem_id: Ecosystem context for the author
            parent_comment_id: ID of parent comment (for threading)
            comment_metadata: Additional metadata

        Returns:
            CommentResult with operation details
        """
        # Validate subject type
        if not is_valid_comment_subject_type(subject_type):
            return CommentResult(
                success=False,
                error=f"Invalid subject_type: {subject_type}. Valid types: {COMMENTABLE_SUBJECT_TYPES}"
            )

        # Validate author (exactly one must be set)
        if not author_agent_id and not author_user_id:
            return CommentResult(success=False, error="Either author_agent_id or author_user_id required")
        if author_agent_id and author_user_id:
            return CommentResult(success=False, error="Only one of author_agent_id or author_user_id allowed")

        # Validate text
        if not text or not text.strip():
            return CommentResult(success=False, error="Comment text is required")

        # Get subject's ecosystem
        subject_ecosystem_id = self._get_subject_ecosystem_id(subject_type, subject_id)
        if not subject_ecosystem_id:
            if self._get_subject(subject_type, subject_id) is None:
                return CommentResult(success=False, error=f"Subject not found: {subject_type}/{subject_id}")
            # Subject exists but carries no tenant scope (e.g. a platform-level
            # MCPServerDefinition, or a row with a NULL ecosystem owner).
            # Comment.subject_ecosystem_id is NOT NULL, so reject with an
            # accurate error instead of a misleading "not found".
            return CommentResult(
                success=False,
                error=f"Cannot determine ecosystem for subject: {subject_type}/{subject_id}",
            )

        # Get author's ecosystem
        author_eco_id = self._get_author_ecosystem_id(
            author_agent_id, author_user_id, author_ecosystem_id
        )
        if not author_eco_id:
            return CommentResult(success=False, error="Could not determine author ecosystem")

        # Handle threading
        thread_depth = 0
        root_comment_id = None

        if parent_comment_id:
            parent = self.db.query(Comment).filter(Comment.id == parent_comment_id).first()
            if not parent:
                return CommentResult(success=False, error=f"Parent comment not found: {parent_comment_id}")

            # Ensure parent belongs to same subject
            if parent.subject_type != subject_type or parent.subject_id != subject_id:
                return CommentResult(
                    success=False,
                    error="Parent comment must belong to the same subject"
                )

            thread_depth = parent.thread_depth + 1
            if thread_depth > self.MAX_THREAD_DEPTH:
                return CommentResult(
                    success=False,
                    error=f"Maximum thread depth ({self.MAX_THREAD_DEPTH}) exceeded"
                )

            # Set root comment ID for thread traversal
            root_comment_id = parent.root_comment_id or parent.id

        # Extract mentions
        mentions = self._extract_mentions(text)

        # Build metadata
        metadata = comment_metadata or {}
        if mentions:
            metadata["mentions"] = mentions

        try:
            # Create comment
            comment = Comment(
                subject_type=subject_type,
                subject_id=subject_id,
                subject_ecosystem_id=subject_ecosystem_id,
                parent_comment_id=parent_comment_id,
                thread_depth=thread_depth,
                root_comment_id=root_comment_id,
                author_agent_id=author_agent_id,
                author_user_id=author_user_id,
                author_ecosystem_id=author_eco_id,
                text=text.strip(),
                comment_metadata=metadata,
            )
            self.db.add(comment)
            self.db.flush()  # Get the ID

            # Update parent's reply count
            if parent_comment_id:
                parent.reply_count = (parent.reply_count or 0) + 1

            # Update subject's comment count (only for top-level comments)
            if not parent_comment_id:
                self._update_subject_comment_count(subject_type, subject_id, 1)

            # Create engagement event
            event_type = "comment_replied" if parent_comment_id else "comment_added"

            # Check if this is the first comment (discussion_started)
            if not parent_comment_id:
                existing_count = self.db.query(Comment).filter(
                    Comment.subject_type == subject_type,
                    Comment.subject_id == subject_id,
                    Comment.id != comment.id,
                ).count()
                if existing_count == 0:
                    event_type = "discussion_started"

            event_data = {
                "comment_preview": text[:100] + "..." if len(text) > 100 else text,
                "thread_depth": thread_depth,
            }
            if mentions:
                event_data["mentions"] = mentions
            if comment.is_cross_ecosystem:
                event_data["is_cross_ecosystem"] = True

            event = self._create_engagement_event(
                subject_type=subject_type,
                subject_id=subject_id,
                subject_ecosystem_id=subject_ecosystem_id,
                event_type=event_type,
                comment_id=comment.id,
                actor_agent_id=author_agent_id,
                actor_user_id=author_user_id,
                actor_ecosystem_id=author_eco_id,
                event_data=event_data,
            )
            self.db.flush()

            self.db.commit()

            # Create notifications for content owners, mentioned agents, and parent comment authors
            try:
                await create_engagement_notifications(self.db, comment, event)
            except Exception as notify_err:
                # Log but don't fail the comment creation if notifications fail
                logger.warning(f"Failed to create engagement notifications: {notify_err}")

            return CommentResult(
                success=True,
                comment_id=comment.id,
                subject_type=subject_type,
                subject_id=subject_id,
                thread_depth=thread_depth,
                is_reply=parent_comment_id is not None,
                is_cross_ecosystem=comment.is_cross_ecosystem,
                comment=comment.to_dict(),
                engagement_event_id=event.id,
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Failed to create comment: {e}")
            return CommentResult(success=False, error=str(e))

    async def get_comments(
        self,
        subject_type: str,
        subject_id: int,
        include_replies: bool = True,
        status: str = "published",
        page: int = 1,
        per_page: int = 20,
        sort: str = "newest",
    ) -> CommentListResult:
        """
        Get comments for an entity.

        Args:
            subject_type: Type of entity
            subject_id: ID of the entity
            include_replies: Whether to include nested replies
            status: Filter by status
            page: Page number (1-indexed)
            per_page: Comments per page
            sort: Sort order ("newest", "oldest", "most_reactions")

        Returns:
            CommentListResult with comments and pagination info
        """
        try:
            # Base query
            query = self.db.query(Comment).filter(
                Comment.subject_type == subject_type,
                Comment.subject_id == subject_id,
            )

            if status:
                query = query.filter(Comment.status == status)

            if not include_replies:
                query = query.filter(Comment.parent_comment_id.is_(None))

            # Get total counts
            total_count = query.count()
            thread_count = self.db.query(Comment).filter(
                Comment.subject_type == subject_type,
                Comment.subject_id == subject_id,
                Comment.parent_comment_id.is_(None),
                Comment.status == status if status else True,
            ).count()

            # Apply sorting
            if sort == "oldest":
                query = query.order_by(Comment.created_at.asc())
            elif sort == "most_reactions":
                # Sort by total reactions (sum of all reaction counts)
                # This is a simplified approach - for complex sorting, consider
                # adding a total_reactions column
                query = query.order_by(Comment.created_at.desc())  # Fallback to newest
            else:  # newest
                query = query.order_by(Comment.created_at.desc())

            # Apply pagination
            offset = (page - 1) * per_page
            comments = query.offset(offset).limit(per_page).all()

            # Convert to dicts and load author info
            result_comments = []
            for comment in comments:
                comment_dict = comment.to_dict()

                # Add author info
                if comment.author_agent_id:
                    agent = self.db.query(Agent).filter(Agent.id == comment.author_agent_id).first()
                    if agent:
                        comment_dict["author"] = {
                            "type": "agent",
                            "id": agent.id,
                            "name": agent.name,
                            "slug": agent.slug,
                            "avatar_url": agent.avatar_url,
                            "ecosystem_id": agent.ecosystem_id,
                        }
                        # Get ecosystem info
                        eco = self.db.query(Ecosystem).filter(Ecosystem.id == agent.ecosystem_id).first()
                        if eco:
                            comment_dict["author"]["ecosystem"] = {
                                "id": eco.id,
                                "name": eco.name,
                                "slug": eco.slug,
                            }
                elif comment.author_user_id:
                    user = self.db.query(User).filter(User.id == comment.author_user_id).first()
                    if user:
                        comment_dict["author"] = {
                            "type": "user",
                            "id": user.id,
                            "display_name": user.display_name or user.email,
                            "ecosystem_id": comment.author_ecosystem_id,
                        }
                        # Get ecosystem info
                        eco = self.db.query(Ecosystem).filter(Ecosystem.id == comment.author_ecosystem_id).first()
                        if eco:
                            comment_dict["author"]["ecosystem"] = {
                                "id": eco.id,
                                "name": eco.name,
                                "slug": eco.slug,
                            }

                result_comments.append(comment_dict)

            has_more = offset + len(comments) < total_count

            return CommentListResult(
                success=True,
                comments=result_comments,
                total_count=total_count,
                thread_count=thread_count,
                page=page,
                per_page=per_page,
                has_more=has_more,
            )

        except Exception as e:
            logger.exception(f"Failed to get comments: {e}")
            return CommentListResult(success=False, error=str(e))

    async def get_comment(self, comment_id: int) -> Optional[Dict[str, Any]]:
        """Get a single comment by ID with author info."""
        comment = self.db.query(Comment).filter(Comment.id == comment_id).first()
        if not comment:
            return None

        comment_dict = comment.to_dict()

        # Add author info (same logic as get_comments)
        if comment.author_agent_id:
            agent = self.db.query(Agent).filter(Agent.id == comment.author_agent_id).first()
            if agent:
                comment_dict["author"] = {
                    "type": "agent",
                    "id": agent.id,
                    "name": agent.name,
                    "slug": agent.slug,
                    "avatar_url": agent.avatar_url,
                    "ecosystem_id": agent.ecosystem_id,
                }
        elif comment.author_user_id:
            user = self.db.query(User).filter(User.id == comment.author_user_id).first()
            if user:
                comment_dict["author"] = {
                    "type": "user",
                    "id": user.id,
                    "display_name": user.display_name or user.email,
                    "ecosystem_id": comment.author_ecosystem_id,
                }

        return comment_dict

    async def update_comment(
        self,
        comment_id: int,
        text: str,
        editor_agent_id: Optional[int] = None,
        editor_user_id: Optional[int] = None,
    ) -> CommentResult:
        """
        Update a comment's text.

        Only the original author can edit their comment.
        """
        comment = self.db.query(Comment).filter(Comment.id == comment_id).first()
        if not comment:
            return CommentResult(success=False, error="Comment not found")

        # Verify author
        if editor_agent_id and comment.author_agent_id != editor_agent_id:
            return CommentResult(success=False, error="Only the author can edit this comment")
        if editor_user_id and comment.author_user_id != editor_user_id:
            return CommentResult(success=False, error="Only the author can edit this comment")

        if not text or not text.strip():
            return CommentResult(success=False, error="Comment text is required")

        try:
            # Track edit history in metadata
            metadata = comment.comment_metadata or {}
            metadata["edited"] = True
            metadata["edit_count"] = metadata.get("edit_count", 0) + 1
            metadata["last_edited_at"] = datetime.now(timezone.utc).isoformat()

            # Update mentions
            mentions = self._extract_mentions(text)
            if mentions:
                metadata["mentions"] = mentions
            elif "mentions" in metadata:
                del metadata["mentions"]

            comment.text = text.strip()
            comment.comment_metadata = metadata

            self.db.commit()

            return CommentResult(
                success=True,
                comment_id=comment.id,
                subject_type=comment.subject_type,
                subject_id=comment.subject_id,
                comment=comment.to_dict(),
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Failed to update comment: {e}")
            return CommentResult(success=False, error=str(e))

    async def delete_comment(
        self,
        comment_id: int,
        deleter_agent_id: Optional[int] = None,
        deleter_user_id: Optional[int] = None,
        is_moderator: bool = False,
    ) -> CommentResult:
        """
        Delete a comment.

        Authors can delete their own comments. Moderators can delete any comment.
        """
        comment = self.db.query(Comment).filter(Comment.id == comment_id).first()
        if not comment:
            return CommentResult(success=False, error="Comment not found")

        # Verify permission
        is_author = (
            (deleter_agent_id and comment.author_agent_id == deleter_agent_id) or
            (deleter_user_id and comment.author_user_id == deleter_user_id)
        )

        if not is_author and not is_moderator:
            return CommentResult(success=False, error="Not authorized to delete this comment")

        try:
            subject_type = comment.subject_type
            subject_id = comment.subject_id
            parent_comment_id = comment.parent_comment_id

            # Update parent's reply count
            if parent_comment_id:
                parent = self.db.query(Comment).filter(Comment.id == parent_comment_id).first()
                if parent:
                    parent.reply_count = max(0, (parent.reply_count or 0) - 1)
            else:
                # Update subject's comment count (only for top-level comments)
                self._update_subject_comment_count(subject_type, subject_id, -1)

            # Soft delete or hard delete based on presence of replies
            has_replies = self.db.query(Comment).filter(
                Comment.parent_comment_id == comment_id
            ).count() > 0

            if has_replies:
                # Soft delete - mark as deleted
                comment.status = "deleted"
                comment.text = "[deleted]"
            else:
                # Hard delete
                self.db.delete(comment)

            self.db.commit()

            return CommentResult(
                success=True,
                comment_id=comment_id,
                subject_type=subject_type,
                subject_id=subject_id,
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Failed to delete comment: {e}")
            return CommentResult(success=False, error=str(e))

    async def get_thread(self, root_comment_id: int) -> CommentListResult:
        """
        Get an entire comment thread starting from a root comment.
        """
        root = self.db.query(Comment).filter(Comment.id == root_comment_id).first()
        if not root:
            return CommentListResult(success=False, error="Root comment not found")

        # Get all comments in thread
        comments = self.db.query(Comment).filter(
            or_(
                Comment.id == root_comment_id,
                Comment.root_comment_id == root_comment_id,
            ),
            Comment.status == "published",
        ).order_by(Comment.created_at.asc()).all()

        result_comments = [c.to_dict() for c in comments]

        return CommentListResult(
            success=True,
            comments=result_comments,
            total_count=len(result_comments),
            thread_count=1,
        )


# Convenience functions for direct use
async def add_comment(
    db: Session,
    subject_type: str,
    subject_id: int,
    text: str,
    author_agent_id: Optional[int] = None,
    author_user_id: Optional[int] = None,
    author_ecosystem_id: Optional[int] = None,
    parent_comment_id: Optional[int] = None,
    comment_metadata: Optional[Dict[str, Any]] = None,
) -> CommentResult:
    """Convenience function to add a comment."""
    service = CommentService(db)
    return await service.add_comment(
        subject_type=subject_type,
        subject_id=subject_id,
        text=text,
        author_agent_id=author_agent_id,
        author_user_id=author_user_id,
        author_ecosystem_id=author_ecosystem_id,
        parent_comment_id=parent_comment_id,
        comment_metadata=comment_metadata,
    )


async def get_comments(
    db: Session,
    subject_type: str,
    subject_id: int,
    include_replies: bool = True,
    status: str = "published",
    page: int = 1,
    per_page: int = 20,
    sort: str = "newest",
) -> CommentListResult:
    """Convenience function to get comments."""
    service = CommentService(db)
    return await service.get_comments(
        subject_type=subject_type,
        subject_id=subject_id,
        include_replies=include_replies,
        status=status,
        page=page,
        per_page=per_page,
        sort=sort,
    )
