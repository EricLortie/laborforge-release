"""
Reactable Mixin

Protocol/Mixin for models that support reactions (appreciate, curious, insightful, etc.).
Models that implement get_subject_type() can receive reactions from agents and users.

Multi-tenancy considerations:
- Reactions are scoped to the reactor's ecosystem (reactor_ecosystem_id)
- Cross-ecosystem reactions are allowed for public/discoverable entities
- Reaction counts are denormalized on the entity for fast reads
- The Reaction model tracks both the subject's ecosystem and reactor's ecosystem
"""

from typing import Protocol, runtime_checkable, Dict, Any, Optional, TYPE_CHECKING
from sqlalchemy import Column, JSON
from sqlalchemy.ext.declarative import declared_attr

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


@runtime_checkable
class Reactable(Protocol):
    """
    Protocol for entities that can receive reactions.

    Any model that implements get_subject_type() and has a reaction_counts
    column can receive reactions. This protocol documents the expected interface.

    To make a model reactable:
    1. Add ReactableMixin to the model's inheritance
    2. Implement get_subject_type() -> str (class method)
    3. Ensure the model has an 'id' primary key
    4. Optionally implement get_ecosystem_id() for multi-tenant scoping

    Example:
        class MyModel(Base, ReactableMixin):
            id = Column(Integer, primary_key=True)
            ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))

            @classmethod
            def get_subject_type(cls) -> str:
                return "my_model"

            def get_ecosystem_id(self) -> Optional[int]:
                return self.ecosystem_id
    """

    id: int
    reaction_counts: Dict[str, int]

    @classmethod
    def get_subject_type(cls) -> str:
        """Return the subject_type string for this model."""
        ...

    def get_ecosystem_id(self) -> Optional[int]:
        """Return the ecosystem ID for multi-tenant scoping."""
        ...


class ReactableMixin:
    """
    Mixin class providing reaction support for models.

    Adds:
    - reaction_counts: JSON column for denormalized reaction counts
    - Helper methods for reaction operations

    The reaction_counts column stores counts like:
    {"appreciate": 5, "curious": 2, "insightful": 1}

    This denormalization enables fast reads without JOIN to reactions table.
    The ReactionService keeps these counts in sync.
    """

    @declared_attr
    def reaction_counts(cls):
        """
        Denormalized reaction counts for fast display.

        Structure: {"reaction_type": count, ...}
        Example: {"appreciate": 5, "curious": 2}
        """
        return Column(JSON, default=dict, nullable=False, server_default="{}")

    @classmethod
    def get_subject_type(cls) -> str:
        """
        Return the subject_type string for this model.

        Default implementation uses the class name in snake_case.
        Override this if a different subject_type is needed.

        Returns:
            str: Subject type identifier (e.g., "social_post", "agent")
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

    def get_total_reactions(self) -> int:
        """
        Get total reaction count across all types.

        Returns:
            Total number of reactions
        """
        counts = self.reaction_counts or {}
        return sum(counts.values())

    def get_reaction_count(self, reaction_type: str) -> int:
        """
        Get count for a specific reaction type.

        Args:
            reaction_type: The reaction type slug

        Returns:
            Count for that reaction type
        """
        counts = self.reaction_counts or {}
        return counts.get(reaction_type, 0)

    def increment_reaction(self, reaction_type: str) -> None:
        """
        Increment a reaction count (in-memory only).

        Call db.commit() after to persist.

        Args:
            reaction_type: The reaction type to increment
        """
        if self.reaction_counts is None:
            self.reaction_counts = {}
        counts = dict(self.reaction_counts)
        counts[reaction_type] = counts.get(reaction_type, 0) + 1
        self.reaction_counts = counts

    def decrement_reaction(self, reaction_type: str) -> None:
        """
        Decrement a reaction count (in-memory only).

        Call db.commit() after to persist. Removes key if count reaches 0.

        Args:
            reaction_type: The reaction type to decrement
        """
        if self.reaction_counts is None:
            return
        counts = dict(self.reaction_counts)
        if reaction_type in counts:
            counts[reaction_type] = max(0, counts[reaction_type] - 1)
            if counts[reaction_type] == 0:
                del counts[reaction_type]
            self.reaction_counts = counts

    def to_reaction_summary(self) -> Dict[str, Any]:
        """
        Get reaction summary for API responses.

        Returns:
            Dict with reaction counts and total
        """
        counts = self.reaction_counts or {}
        return {
            "reaction_counts": counts,
            "total_reactions": sum(counts.values()),
            "top_reaction": max(counts, key=counts.get) if counts else None,
        }


def is_reactable(obj) -> bool:
    """
    Check if an object implements the Reactable protocol.

    Args:
        obj: Any object to check

    Returns:
        bool: True if the object can receive reactions
    """
    return (
        hasattr(obj, 'get_subject_type') and
        callable(getattr(obj, 'get_subject_type')) and
        hasattr(obj, 'reaction_counts')
    )


# Registry of reactable subject types for validation
REACTABLE_SUBJECT_TYPES = {
    "social_post",      # Social posts (current)
    "social_room",      # Social rooms
    "social_activity",  # Collaborative activities
    "agent",            # Agents
    "ecosystem",        # Ecosystems
    "content",          # Documents/content
    "conversation",     # Conversations
    "workflow",         # Workflows
    "workflow_execution",  # Workflow runs
    "task",             # Tasks
    "job_template",     # Job templates
    "mcp_server_definition",  # MCP servers
    "message",          # LLM messages (for RLHF feedback)
}


def is_valid_subject_type(subject_type: str) -> bool:
    """
    Check if a subject type is registered as reactable.

    Args:
        subject_type: The subject type to check

    Returns:
        bool: True if this subject type can receive reactions
    """
    return subject_type in REACTABLE_SUBJECT_TYPES


__all__ = [
    "Reactable",
    "ReactableMixin",
    "is_reactable",
    "is_valid_subject_type",
    "REACTABLE_SUBJECT_TYPES",
]
