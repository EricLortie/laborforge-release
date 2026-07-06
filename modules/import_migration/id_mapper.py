"""
ID Mapper for Ecosystem Import

Handles entity reference resolution during import, mapping source IDs to target IDs.

Export files contain numeric IDs from the source environment. During import,
these need to be mapped to new IDs in the target environment. The ID mapper:

1. Resolves references by slug/name first (preferred for reproducibility)
2. Falls back to creating new entities when needed
3. Tracks mappings for foreign key resolution

Usage:
    mapper = IDMapper(db, target_ecosystem_id)

    # Register a mapping
    mapper.register("agent", source_id=5, target_id=12)

    # Resolve a reference
    target_id = mapper.resolve(EntityRef(entity_type="agent", source_id=5))
    # or
    target_id = mapper.resolve(EntityRef(entity_type="agent", slug="my-agent"))
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional, Set

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class ConflictMode(str, Enum):
    """How to handle conflicts when an entity already exists."""
    SKIP = "skip"           # Skip importing, use existing entity
    UPDATE = "update"       # Update existing entity with imported data
    CREATE_NEW = "create_new"  # Create new entity with different slug


@dataclass
class EntityRef:
    """Reference to an entity for resolution."""
    entity_type: str
    source_id: Optional[int] = None
    slug: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None

    def __post_init__(self):
        if not any([self.source_id, self.slug, self.name, self.email]):
            raise ValueError("EntityRef requires at least one identifier")


@dataclass
class MappingResult:
    """Result of resolving an entity reference."""
    target_id: int
    action: str  # "mapped", "created", "updated", "skipped"
    entity_type: str
    source_ref: EntityRef


class IDMapper:
    """
    Maps entity IDs from source to target environment during import.

    Resolution order:
    1. Check existing mappings (already processed)
    2. Try to find by slug (most reliable)
    3. Try to find by name (fallback)
    4. Try to find by email (for users)
    5. Apply conflict mode (skip, update, or create new)
    """

    def __init__(
        self,
        db: Session,
        target_ecosystem_id: int,
        conflict_mode: ConflictMode = ConflictMode.SKIP,
    ):
        self.db = db
        self.target_ecosystem_id = target_ecosystem_id
        self.conflict_mode = conflict_mode

        # Mapping storage: {entity_type: {source_id: target_id}}
        self._id_mappings: Dict[str, Dict[int, int]] = {}

        # Track which entities were skipped (already existed)
        self._skipped: Set[str] = set()

        # Track which entities were created
        self._created: Set[str] = set()

        # Track which entities were updated
        self._updated: Set[str] = set()

    def register(self, entity_type: str, source_id: int, target_id: int) -> None:
        """Register a mapping from source ID to target ID."""
        if entity_type not in self._id_mappings:
            self._id_mappings[entity_type] = {}
        self._id_mappings[entity_type][source_id] = target_id
        logger.debug(f"Registered mapping: {entity_type} {source_id} -> {target_id}")

    def get_mapped_id(self, entity_type: str, source_id: int) -> Optional[int]:
        """Get the target ID for a source ID, if mapped."""
        return self._id_mappings.get(entity_type, {}).get(source_id)

    def resolve(self, ref: EntityRef) -> Optional[int]:
        """
        Resolve an entity reference to a target ID.

        Returns the target ID, or None if resolution failed.
        """
        # Check existing mapping first
        if ref.source_id:
            mapped_id = self.get_mapped_id(ref.entity_type, ref.source_id)
            if mapped_id:
                return mapped_id

        # Try to find existing entity
        target_id = self._find_existing(ref)
        if target_id:
            if ref.source_id:
                self.register(ref.entity_type, ref.source_id, target_id)
            return target_id

        return None

    def resolve_or_fail(self, ref: EntityRef) -> int:
        """Resolve an entity reference, raising if not found."""
        target_id = self.resolve(ref)
        if target_id is None:
            raise ValueError(f"Could not resolve reference: {ref}")
        return target_id

    def _find_existing(self, ref: EntityRef) -> Optional[int]:
        """Find an existing entity matching the reference."""
        entity_type = ref.entity_type

        if entity_type == "ecosystem":
            return self._find_ecosystem(ref)
        elif entity_type == "agent":
            return self._find_agent(ref)
        elif entity_type == "user":
            return self._find_user(ref)
        elif entity_type == "conversation":
            return self._find_conversation(ref)
        elif entity_type == "job_template":
            return self._find_job_template(ref)
        elif entity_type == "content":
            return self._find_content(ref)
        elif entity_type == "content_category":
            return self._find_content_category(ref)
        else:
            logger.warning(f"Unknown entity type for resolution: {entity_type}")
            return None

    def _find_ecosystem(self, ref: EntityRef) -> Optional[int]:
        """Find an ecosystem by slug or name."""
        from modules.models import Ecosystem

        if ref.slug:
            eco = self.db.query(Ecosystem).filter(Ecosystem.slug == ref.slug).first()
            if eco:
                return eco.id

        if ref.name:
            eco = self.db.query(Ecosystem).filter(Ecosystem.name == ref.name).first()
            if eco:
                return eco.id

        return None

    def _find_agent(self, ref: EntityRef) -> Optional[int]:
        """Find an agent by slug, name, or email within target ecosystem."""
        from modules.models import Agent

        if ref.slug:
            agent = self.db.query(Agent).filter(
                Agent.ecosystem_id == self.target_ecosystem_id,
                Agent.slug == ref.slug,
            ).first()
            if agent:
                return agent.id

        if ref.name:
            agent = self.db.query(Agent).filter(
                Agent.ecosystem_id == self.target_ecosystem_id,
                Agent.name == ref.name,
            ).first()
            if agent:
                return agent.id

        if ref.email:
            agent = self.db.query(Agent).filter(
                Agent.ecosystem_id == self.target_ecosystem_id,
                Agent.email == ref.email,
            ).first()
            if agent:
                return agent.id

        return None

    def _find_user(self, ref: EntityRef) -> Optional[int]:
        """Find a user by email or username (users are global, not per-ecosystem)."""
        from modules.models import User

        if ref.email:
            user = self.db.query(User).filter(User.email == ref.email).first()
            if user:
                return user.id

        if ref.slug:  # username
            user = self.db.query(User).filter(User.username == ref.slug).first()
            if user:
                return user.id

        if ref.name:  # also try as username
            user = self.db.query(User).filter(User.username == ref.name).first()
            if user:
                return user.id

        return None

    def _find_conversation(self, ref: EntityRef) -> Optional[int]:
        """Find a conversation by metadata slug (if stored) within target ecosystem."""
        from modules.models import Conversation

        # Conversations don't have natural keys, but we can check metadata
        if ref.slug:
            # Check if conversation has a slug in metadata
            conversations = self.db.query(Conversation).filter(
                Conversation.ecosystem_id == self.target_ecosystem_id,
            ).all()

            for conv in conversations:
                if conv.conversation_metadata and conv.conversation_metadata.get("slug") == ref.slug:
                    return conv.id

        return None

    def _find_job_template(self, ref: EntityRef) -> Optional[int]:
        """Find a job template by slug."""
        from modules.models import JobTemplate

        if ref.slug:
            template = self.db.query(JobTemplate).filter(
                JobTemplate.slug == ref.slug
            ).first()
            if template:
                return template.id

        return None

    def _find_content(self, ref: EntityRef) -> Optional[int]:
        """Find content by slug or filename within target ecosystem."""
        from modules.models import Content

        if ref.slug:
            content = self.db.query(Content).filter(
                Content.ecosystem_id == self.target_ecosystem_id,
                Content.slug == ref.slug,
            ).first()
            if content:
                return content.id

        if ref.name:  # try as filename
            content = self.db.query(Content).filter(
                Content.ecosystem_id == self.target_ecosystem_id,
                Content.filename == ref.name,
            ).first()
            if content:
                return content.id

        return None

    def _find_content_category(self, ref: EntityRef) -> Optional[int]:
        """Find content category by slug within target ecosystem."""
        from modules.models import ContentCategory

        if ref.slug:
            category = self.db.query(ContentCategory).filter(
                ContentCategory.ecosystem_id == self.target_ecosystem_id,
                ContentCategory.slug == ref.slug,
            ).first()
            if category:
                return category.id

        if ref.name:
            category = self.db.query(ContentCategory).filter(
                ContentCategory.ecosystem_id == self.target_ecosystem_id,
                ContentCategory.name == ref.name,
            ).first()
            if category:
                return category.id

        return None

    def mark_skipped(self, entity_type: str, identifier: str) -> None:
        """Mark an entity as skipped (already existed)."""
        self._skipped.add(f"{entity_type}:{identifier}")

    def mark_created(self, entity_type: str, identifier: str) -> None:
        """Mark an entity as created."""
        self._created.add(f"{entity_type}:{identifier}")

    def mark_updated(self, entity_type: str, identifier: str) -> None:
        """Mark an entity as updated."""
        self._updated.add(f"{entity_type}:{identifier}")

    def get_stats(self) -> Dict[str, Any]:
        """Get statistics about the mapping operation."""
        return {
            "total_mappings": sum(len(m) for m in self._id_mappings.values()),
            "mappings_by_type": {k: len(v) for k, v in self._id_mappings.items()},
            "skipped_count": len(self._skipped),
            "created_count": len(self._created),
            "updated_count": len(self._updated),
        }

    def get_all_mappings(self) -> Dict[str, Dict[int, int]]:
        """Get all registered mappings."""
        return self._id_mappings.copy()

    def preload_agents(self) -> None:
        """Pre-load all agent mappings for bulk operations."""
        from modules.models import Agent

        agents = self.db.query(Agent.id, Agent.slug).filter(
            Agent.ecosystem_id == self.target_ecosystem_id
        ).all()

        if "agent" not in self._id_mappings:
            self._id_mappings["agent"] = {}

        # Build reverse lookup: slug -> id
        self._agent_slug_to_id = {a.slug: a.id for a in agents}
        logger.debug(f"Preloaded {len(agents)} agent mappings")

    def preload_users(self) -> None:
        """Pre-load all user mappings for bulk operations."""
        from modules.models import User

        users = self.db.query(User.id, User.email, User.username).all()

        if "user" not in self._id_mappings:
            self._id_mappings["user"] = {}

        # Build reverse lookups
        self._user_email_to_id = {u.email: u.id for u in users if u.email}
        self._user_username_to_id = {u.username: u.id for u in users if u.username}
        logger.debug(f"Preloaded {len(users)} user mappings")

    def preload_conversations(self) -> None:
        """Pre-load all conversation mappings for bulk operations."""
        from modules.models import Conversation

        convs = self.db.query(Conversation.id).filter(
            Conversation.ecosystem_id == self.target_ecosystem_id
        ).all()

        if "conversation" not in self._id_mappings:
            self._id_mappings["conversation"] = {}

        logger.debug(f"Preloaded {len(convs)} conversation IDs")

    def preload_all(self) -> None:
        """Pre-load all entity mappings for optimal import performance."""
        self.preload_agents()
        self.preload_users()
        self.preload_conversations()

    def resolve_fast(self, entity_type: str, slug: str = None, email: str = None) -> Optional[int]:
        """
        Fast resolution using pre-loaded mappings.

        Use after calling preload_* methods for bulk operations.
        Falls back to database lookup if not preloaded.
        """
        if entity_type == "agent" and slug and hasattr(self, '_agent_slug_to_id'):
            return self._agent_slug_to_id.get(slug)

        if entity_type == "user":
            if email and hasattr(self, '_user_email_to_id'):
                return self._user_email_to_id.get(email)
            if slug and hasattr(self, '_user_username_to_id'):
                return self._user_username_to_id.get(slug)

        # Fall back to standard resolution
        ref = EntityRef(entity_type=entity_type, slug=slug, email=email)
        return self.resolve(ref)
