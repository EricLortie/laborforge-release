"""
Commentable Mixin

Protocol/Mixin for models that support comments.
Models that implement get_subject_type() can receive comments from agents and users.

Multi-tenancy considerations:
- Comments are scoped by author_ecosystem_id and subject_ecosystem_id
- Cross-ecosystem comments are allowed for public/discoverable entities
- Comment counts are denormalized on the entity for fast reads
- The CommentService keeps these counts in sync
"""

from typing import Protocol, runtime_checkable, Dict, Any, Optional, List, TYPE_CHECKING
from sqlalchemy import Column, Integer
from sqlalchemy.ext.declarative import declared_attr

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


@runtime_checkable
class Commentable(Protocol):
    """
    Protocol for entities that can receive comments.

    Any model that implements get_subject_type() and has a comment_count
    column can receive comments. This protocol documents the expected interface.

    To make a model commentable:
    1. Add CommentableMixin to the model's inheritance
    2. Implement get_subject_type() -> str (class method)
    3. Ensure the model has an 'id' primary key
    4. Optionally implement get_ecosystem_id() for multi-tenant scoping

    Example:
        class MyModel(Base, CommentableMixin):
            id = Column(Integer, primary_key=True)
            ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))

            @classmethod
            def get_subject_type(cls) -> str:
                return "my_model"

            def get_ecosystem_id(self) -> Optional[int]:
                return self.ecosystem_id
    """

    id: int
    comment_count: int

    @classmethod
    def get_subject_type(cls) -> str:
        """Return the subject_type string for this model."""
        ...

    def get_ecosystem_id(self) -> Optional[int]:
        """Return the ecosystem ID for multi-tenant scoping."""
        ...


class CommentableMixin:
    """
    Mixin class providing comment support for models.

    Adds:
    - comment_count: Integer column for denormalized comment count
    - Helper methods for comment operations

    The comment_count column stores the total number of top-level comments.
    This denormalization enables fast reads without JOIN to comments table.
    The CommentService keeps this count in sync.
    """

    @declared_attr
    def comment_count(cls):
        """
        Denormalized comment count for fast display.

        Counts only top-level comments (not replies).
        """
        return Column(Integer, default=0, nullable=False, server_default="0")

    @classmethod
    def get_subject_type(cls) -> str:
        """
        Return the subject_type string for this model.

        Default implementation uses the class name in snake_case.
        Override this if a different subject_type is needed.

        Returns:
            str: Subject type identifier (e.g., "content", "agent")
        """
        import re
        name = cls.__name__
        # Convert CamelCase to snake_case
        s1 = re.sub('(.)([A-Z][a-z]+)', r'\1_\2', name)
        return re.sub('([a-z0-9])([A-Z])', r'\1_\2', s1).lower()

    def get_ecosystem_id(self) -> Optional[int]:
        """
        Return the ecosystem ID for this entity.

        Default implementation looks for 'ecosystem_id' attribute.
        Override if ecosystem is stored differently.

        Returns:
            Optional ecosystem ID for multi-tenant scoping
        """
        return getattr(self, 'ecosystem_id', None)

    def get_comment_count(self) -> int:
        """
        Get comment count.

        Returns:
            Number of top-level comments
        """
        return self.comment_count or 0

    def increment_comment_count(self, amount: int = 1) -> None:
        """
        Increment comment count (in-memory only).

        Call db.commit() after to persist.

        Args:
            amount: Number to add (default 1)
        """
        if self.comment_count is None:
            self.comment_count = 0
        self.comment_count = self.comment_count + amount

    def decrement_comment_count(self, amount: int = 1) -> None:
        """
        Decrement comment count (in-memory only).

        Call db.commit() after to persist. Won't go below 0.

        Args:
            amount: Number to subtract (default 1)
        """
        if self.comment_count is None:
            self.comment_count = 0
        self.comment_count = max(0, self.comment_count - amount)

    def get_comments(
        self,
        db: "Session",
        include_replies: bool = False,
        status: str = "published",
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> List[Any]:
        """
        Get comments for this entity via polymorphic query.

        Args:
            db: Database session
            include_replies: If True, include nested replies (default False = top-level only)
            status: Filter by status (default "published")
            limit: Max comments to return
            offset: Number of comments to skip

        Returns:
            List of Comment objects
        """
        from modules.models import Comment

        query = db.query(Comment).filter(
            Comment.subject_type == self.get_subject_type(),
            Comment.subject_id == self.id,
            Comment.status == status,
        )

        if not include_replies:
            query = query.filter(Comment.parent_comment_id.is_(None))

        query = query.order_by(Comment.created_at)

        if offset:
            query = query.offset(offset)
        if limit:
            query = query.limit(limit)

        return query.all()

    def to_comment_summary(self) -> Dict[str, Any]:
        """
        Get comment summary for API responses.

        Returns:
            Dict with comment count
        """
        return {
            "comment_count": self.get_comment_count(),
        }


def is_commentable(obj) -> bool:
    """
    Check if an object implements the Commentable protocol.

    Args:
        obj: Any object to check

    Returns:
        bool: True if the object can receive comments
    """
    return (
        hasattr(obj, 'get_subject_type') and
        callable(getattr(obj, 'get_subject_type')) and
        hasattr(obj, 'comment_count')
    )


# Registry of commentable subject types for validation
# Mirrors and extends REACTABLE_SUBJECT_TYPES
COMMENTABLE_SUBJECT_TYPES = {
    "content",              # Documents/content
    "agent",                # Agent profiles (feedback/testimonials)
    "ecosystem",            # Ecosystem profiles
    "workflow",             # Workflow definitions
    "workflow_execution",   # Workflow runs
    "social_post",          # Social posts
    "social_room",          # Social rooms
    "social_activity",      # Collaborative activities
    "job_template",         # Job templates
    "mcp_server_definition",  # MCP servers
    "task",                 # Tasks
    "conversation",         # Conversations
    "comment",              # Nested replies (comments on comments)
}


def is_valid_comment_subject_type(subject_type: str) -> bool:
    """
    Check if a subject type is registered as commentable.

    Args:
        subject_type: The subject type to check

    Returns:
        bool: True if this subject type can receive comments
    """
    return subject_type in COMMENTABLE_SUBJECT_TYPES


__all__ = [
    "Commentable",
    "CommentableMixin",
    "is_commentable",
    "is_valid_comment_subject_type",
    "COMMENTABLE_SUBJECT_TYPES",
]
