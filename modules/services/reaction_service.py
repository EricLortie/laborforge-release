"""
Reaction Service

Polymorphic service for managing reactions to any entity type.
Handles reaction creation, removal, and count management with multi-tenant awareness.

Usage:
    from modules.services.reaction_service import ReactionService, add_reaction, remove_reaction

    # Via service instance
    service = ReactionService(db)
    result = await service.add_reaction(
        subject_type="agent",
        subject_id=123,
        reactor_agent_id=456,
        reaction_type="appreciate",
    )

    # Via convenience functions
    result = await add_reaction(db, "social_post", post_id, reactor_user_id=user.id, reaction_type="curious")
"""

import logging
from typing import Dict, Any, Optional, List, Tuple, Union
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session
from sqlalchemy import and_, func

from modules.models import Reaction, SocialReaction, Ecosystem, Agent, User
from modules.models import SocialPost, Message, Content, Conversation, LangGraphWorkflow
from modules.models import JobTemplate, MCPServerDefinition, SocialActivity, SocialRoom
from modules.models import Task, WorkflowExecution
from modules.services.reaction_type_service import get_valid_reaction_slugs, is_valid_reaction
from modules.mixins.reactable import REACTABLE_SUBJECT_TYPES, is_valid_subject_type

logger = logging.getLogger(__name__)


@dataclass
class ReactionResult:
    """Result of a reaction operation."""
    success: bool
    reaction_id: Optional[int] = None
    reaction_type: Optional[str] = None
    subject_type: Optional[str] = None
    subject_id: Optional[int] = None
    is_new: bool = False
    is_update: bool = False
    is_removal: bool = False
    old_reaction_type: Optional[str] = None
    reaction_counts: Optional[Dict[str, int]] = None
    error: Optional[str] = None
    action_cost: int = 0


# Map subject_type to model class for polymorphic lookups.
# Must cover every type in REACTABLE_SUBJECT_TYPES — a type that passes
# validation but is missing here fails add_reaction with a misleading
# "Subject not found" even when the subject exists (drift is guarded by
# tests/unit/services/test_reaction_service_subject_resolution.py).
# Tenant scoping per model is resolved in _get_subject_ecosystem_id.
SUBJECT_TYPE_MODELS = {
    "social_post": SocialPost,
    "message": Message,  # LLM messages (for RLHF feedback) - gets ecosystem via conversation
    "content": Content,  # Documents for content engagement
    "agent": Agent,  # React to agents (appreciate, etc.)
    "conversation": Conversation,  # React to conversation threads
    "workflow": LangGraphWorkflow,  # React to workflow definitions
    "ecosystem": Ecosystem,  # The subject IS the ecosystem
    "workflow_execution": WorkflowExecution,
    "social_room": SocialRoom,  # Tenant via owner_ecosystem_id
    "social_activity": SocialActivity,
    "job_template": JobTemplate,  # Tenant via owner_ecosystem_id
    "mcp_server_definition": MCPServerDefinition,  # Platform catalog row — no tenant column
    "task": Task,
}


class ReactionService:
    """
    Service for managing polymorphic reactions.

    Handles:
    - Adding/updating reactions with proper multi-tenant scoping
    - Removing reactions and updating counts
    - Querying reactions by subject or reactor
    - Maintaining denormalized reaction_counts on subjects

    Multi-tenancy:
    - subject_ecosystem_id: Ecosystem owning the reacted-to entity
    - reactor_ecosystem_id: Ecosystem of the reacting agent/user
    - Cross-ecosystem reactions allowed for public entities
    """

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
            logger.warning(f"Unknown subject_type: {subject_type}")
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

    def _get_reactor_ecosystem_id(
        self,
        reactor_agent_id: Optional[int],
        reactor_user_id: Optional[int],
        ecosystem_id_hint: Optional[int] = None,
    ) -> Optional[int]:
        """
        Determine the reactor's ecosystem ID.

        Args:
            reactor_agent_id: Agent ID if reactor is an agent
            reactor_user_id: User ID if reactor is a user
            ecosystem_id_hint: Optional hint from calling context

        Returns:
            Ecosystem ID or None
        """
        if ecosystem_id_hint:
            return ecosystem_id_hint

        if reactor_agent_id:
            agent = self.db.query(Agent).filter(Agent.id == reactor_agent_id).first()
            return agent.ecosystem_id if agent else None

        # For users, we need an ecosystem context from the caller
        # Users can be members of multiple ecosystems
        return ecosystem_id_hint

    async def add_reaction(
        self,
        subject_type: str,
        subject_id: int,
        reaction_type: str,
        reactor_agent_id: Optional[int] = None,
        reactor_user_id: Optional[int] = None,
        reactor_ecosystem_id: Optional[int] = None,
    ) -> ReactionResult:
        """
        Add or update a reaction to an entity.

        Each reactor can have only one reaction per subject.
        If they already reacted, updates to the new type.

        Args:
            subject_type: Type of entity being reacted to
            subject_id: ID of the entity
            reaction_type: Reaction type slug
            reactor_agent_id: Agent ID (if agent is reacting)
            reactor_user_id: User ID (if user is reacting)
            reactor_ecosystem_id: Ecosystem context for the reactor

        Returns:
            ReactionResult with operation details
        """
        # Validate subject type
        if not is_valid_subject_type(subject_type):
            return ReactionResult(
                success=False,
                error=f"Invalid subject_type: {subject_type}. Valid types: {REACTABLE_SUBJECT_TYPES}"
            )

        # Validate reactor (exactly one must be set)
        if not reactor_agent_id and not reactor_user_id:
            return ReactionResult(success=False, error="Either reactor_agent_id or reactor_user_id required")
        if reactor_agent_id and reactor_user_id:
            return ReactionResult(success=False, error="Only one of reactor_agent_id or reactor_user_id allowed")

        # Get subject's ecosystem
        subject_ecosystem_id = self._get_subject_ecosystem_id(subject_type, subject_id)
        if not subject_ecosystem_id:
            if self._get_subject(subject_type, subject_id) is None:
                return ReactionResult(success=False, error=f"Subject not found: {subject_type}/{subject_id}")
            # Subject exists but carries no tenant scope (e.g. a platform-level
            # MCPServerDefinition, or a row with a NULL ecosystem owner).
            # Reaction.subject_ecosystem_id is NOT NULL, so reject with an
            # accurate error instead of a misleading "not found".
            return ReactionResult(
                success=False,
                error=f"Cannot determine ecosystem for subject: {subject_type}/{subject_id}",
            )

        # Get reactor's ecosystem
        reactor_eco_id = self._get_reactor_ecosystem_id(
            reactor_agent_id, reactor_user_id, reactor_ecosystem_id
        )
        if not reactor_eco_id:
            return ReactionResult(success=False, error="Could not determine reactor ecosystem")

        # Validate reaction type for the subject's ecosystem
        valid_reactions = get_valid_reaction_slugs(subject_ecosystem_id, self.db)
        if reaction_type not in valid_reactions:
            return ReactionResult(
                success=False,
                error=f"Invalid reaction_type: {reaction_type}. Valid: {valid_reactions}"
            )

        try:
            # Check for existing reaction
            existing = self._find_existing_reaction(
                subject_type, subject_id, reactor_agent_id, reactor_user_id
            )

            old_reaction_type = None
            is_new = existing is None
            is_update = False

            if existing:
                if existing.reaction_type == reaction_type:
                    # Same reaction - no change needed
                    return ReactionResult(
                        success=True,
                        reaction_id=existing.id,
                        reaction_type=reaction_type,
                        subject_type=subject_type,
                        subject_id=subject_id,
                        is_new=False,
                        is_update=False,
                        reaction_counts=self._get_reaction_counts(subject_type, subject_id),
                    )

                # Update existing reaction
                old_reaction_type = existing.reaction_type
                existing.reaction_type = reaction_type
                existing.updated_at = datetime.now(timezone.utc)
                is_update = True
                reaction = existing
            else:
                # Create new reaction
                reaction = Reaction(
                    subject_type=subject_type,
                    subject_id=subject_id,
                    subject_ecosystem_id=subject_ecosystem_id,
                    reactor_agent_id=reactor_agent_id,
                    reactor_user_id=reactor_user_id,
                    reactor_ecosystem_id=reactor_eco_id,
                    reaction_type=reaction_type,
                )
                self.db.add(reaction)

            # Update denormalized counts on subject
            self._update_subject_counts(
                subject_type, subject_id,
                add_type=reaction_type,
                remove_type=old_reaction_type,
            )

            self.db.commit()
            self.db.refresh(reaction)

            # Get action cost for logging
            from modules.resource_management.action_costs import get_action_cost_service, ActionType
            cost_service = get_action_cost_service()
            cost = cost_service.get_action_cost(reactor_eco_id, ActionType.SOCIAL_REACTION.value, db=self.db)

            return ReactionResult(
                success=True,
                reaction_id=reaction.id,
                reaction_type=reaction_type,
                subject_type=subject_type,
                subject_id=subject_id,
                is_new=is_new,
                is_update=is_update,
                old_reaction_type=old_reaction_type,
                reaction_counts=self._get_reaction_counts(subject_type, subject_id),
                action_cost=cost.cost,
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Error adding reaction: {e}")
            return ReactionResult(success=False, error=str(e))

    async def remove_reaction(
        self,
        subject_type: str,
        subject_id: int,
        reactor_agent_id: Optional[int] = None,
        reactor_user_id: Optional[int] = None,
    ) -> ReactionResult:
        """
        Remove a reaction from an entity.

        Args:
            subject_type: Type of entity
            subject_id: ID of the entity
            reactor_agent_id: Agent ID (if agent is removing)
            reactor_user_id: User ID (if user is removing)

        Returns:
            ReactionResult with operation details
        """
        if not reactor_agent_id and not reactor_user_id:
            return ReactionResult(success=False, error="Either reactor_agent_id or reactor_user_id required")

        try:
            existing = self._find_existing_reaction(
                subject_type, subject_id, reactor_agent_id, reactor_user_id
            )

            if not existing:
                return ReactionResult(
                    success=False,
                    error="No reaction found to remove",
                    subject_type=subject_type,
                    subject_id=subject_id,
                )

            old_reaction_type = existing.reaction_type
            self.db.delete(existing)

            # Update denormalized counts
            self._update_subject_counts(
                subject_type, subject_id,
                remove_type=old_reaction_type,
            )

            self.db.commit()

            return ReactionResult(
                success=True,
                subject_type=subject_type,
                subject_id=subject_id,
                is_removal=True,
                old_reaction_type=old_reaction_type,
                reaction_counts=self._get_reaction_counts(subject_type, subject_id),
            )

        except Exception as e:
            self.db.rollback()
            logger.exception(f"Error removing reaction: {e}")
            return ReactionResult(success=False, error=str(e))

    def _find_existing_reaction(
        self,
        subject_type: str,
        subject_id: int,
        reactor_agent_id: Optional[int],
        reactor_user_id: Optional[int],
    ) -> Optional[Reaction]:
        """Find an existing reaction by the same reactor on the same subject."""
        query = self.db.query(Reaction).filter(
            Reaction.subject_type == subject_type,
            Reaction.subject_id == subject_id,
        )

        if reactor_agent_id:
            query = query.filter(Reaction.reactor_agent_id == reactor_agent_id)
        else:
            query = query.filter(Reaction.reactor_user_id == reactor_user_id)

        return query.first()

    def _update_subject_counts(
        self,
        subject_type: str,
        subject_id: int,
        add_type: Optional[str] = None,
        remove_type: Optional[str] = None,
    ) -> None:
        """
        Update denormalized reaction_counts on the subject entity.

        Args:
            subject_type: Type of entity
            subject_id: ID of the entity
            add_type: Reaction type to increment
            remove_type: Reaction type to decrement
        """
        subject = self._get_subject(subject_type, subject_id)
        if not subject or not hasattr(subject, 'reaction_counts'):
            return

        counts = dict(subject.reaction_counts or {})

        if remove_type and remove_type in counts:
            counts[remove_type] = max(0, counts[remove_type] - 1)
            if counts[remove_type] == 0:
                del counts[remove_type]

        if add_type:
            counts[add_type] = counts.get(add_type, 0) + 1

        subject.reaction_counts = counts

    def _get_reaction_counts(self, subject_type: str, subject_id: int) -> Dict[str, int]:
        """Get current reaction counts for a subject."""
        subject = self._get_subject(subject_type, subject_id)
        if subject and hasattr(subject, 'reaction_counts'):
            return subject.reaction_counts or {}
        return {}

    def get_reactions(
        self,
        subject_type: str,
        subject_id: int,
        reaction_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Reaction]:
        """
        Get reactions for a subject.

        Args:
            subject_type: Type of entity
            subject_id: ID of the entity
            reaction_type: Optional filter by reaction type
            limit: Maximum reactions to return

        Returns:
            List of Reaction objects
        """
        query = self.db.query(Reaction).filter(
            Reaction.subject_type == subject_type,
            Reaction.subject_id == subject_id,
        )

        if reaction_type:
            query = query.filter(Reaction.reaction_type == reaction_type)

        return query.order_by(Reaction.created_at.desc()).limit(limit).all()

    def get_reactor_reaction(
        self,
        subject_type: str,
        subject_id: int,
        reactor_agent_id: Optional[int] = None,
        reactor_user_id: Optional[int] = None,
    ) -> Optional[str]:
        """
        Get a specific reactor's reaction on a subject.

        Returns:
            Reaction type string or None if no reaction
        """
        reaction = self._find_existing_reaction(
            subject_type, subject_id, reactor_agent_id, reactor_user_id
        )
        return reaction.reaction_type if reaction else None

    def count_reactions_by_type(
        self,
        subject_type: str,
        subject_id: int,
    ) -> Dict[str, int]:
        """
        Count reactions by type for a subject (from Reaction table, not denormalized).

        Useful for verifying denormalized counts.

        Returns:
            Dict of {reaction_type: count}
        """
        results = (
            self.db.query(Reaction.reaction_type, func.count(Reaction.id))
            .filter(
                Reaction.subject_type == subject_type,
                Reaction.subject_id == subject_id,
            )
            .group_by(Reaction.reaction_type)
            .all()
        )
        return {r[0]: r[1] for r in results}


# Convenience functions for common operations

async def add_reaction(
    db: Session,
    subject_type: str,
    subject_id: int,
    reaction_type: str,
    reactor_agent_id: Optional[int] = None,
    reactor_user_id: Optional[int] = None,
    reactor_ecosystem_id: Optional[int] = None,
) -> ReactionResult:
    """Add a reaction - convenience wrapper."""
    service = ReactionService(db)
    return await service.add_reaction(
        subject_type=subject_type,
        subject_id=subject_id,
        reaction_type=reaction_type,
        reactor_agent_id=reactor_agent_id,
        reactor_user_id=reactor_user_id,
        reactor_ecosystem_id=reactor_ecosystem_id,
    )


async def remove_reaction(
    db: Session,
    subject_type: str,
    subject_id: int,
    reactor_agent_id: Optional[int] = None,
    reactor_user_id: Optional[int] = None,
) -> ReactionResult:
    """Remove a reaction - convenience wrapper."""
    service = ReactionService(db)
    return await service.remove_reaction(
        subject_type=subject_type,
        subject_id=subject_id,
        reactor_agent_id=reactor_agent_id,
        reactor_user_id=reactor_user_id,
    )


def get_reaction(
    db: Session,
    subject_type: str,
    subject_id: int,
    reactor_agent_id: Optional[int] = None,
    reactor_user_id: Optional[int] = None,
) -> Optional[str]:
    """Get a reactor's reaction - convenience wrapper."""
    service = ReactionService(db)
    return service.get_reactor_reaction(
        subject_type=subject_type,
        subject_id=subject_id,
        reactor_agent_id=reactor_agent_id,
        reactor_user_id=reactor_user_id,
    )


__all__ = [
    "ReactionResult",
    "ReactionService",
    "add_reaction",
    "remove_reaction",
    "get_reaction",
    "SUBJECT_TYPE_MODELS",
]
