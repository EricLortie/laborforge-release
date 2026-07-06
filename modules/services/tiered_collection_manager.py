"""
Tiered Collection Manager
Manages vector collections across the 7-tier hierarchy for RAG.

Tiers (broadest → narrowest):
1. Platform - searchable by all authenticated agents
2. Public - searchable by everyone including federated peers
3. Ecosystem - ecosystem members only (default)
4. Team - team/department members only
5. Agent - specific agent only
6. Conversation - conversation participants only
7. Private - creator only (user or agent)

This service handles:
- Collection naming patterns for each tier
- Lazy collection creation on first document
- Collection lifecycle management
- Tier authorization checks
"""

import logging
import re
from typing import Dict, Any, Optional, List, Set
from datetime import datetime, timezone
from enum import Enum
from sqlalchemy.orm import Session
from sqlalchemy import and_

from modules.models import (
    EcosystemVectorCollection,
    EcosystemVectorProvider,
    Agent,
    Team,
    Conversation,
    User,
)
from modules.models.vector_db import SearchTierConfig
from modules.services.vector_provider_service import VectorProviderService
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


class SearchTier(str, Enum):
    """Content visibility tiers for RAG search."""
    PLATFORM = "platform"
    PUBLIC = "public"
    ECOSYSTEM = "ecosystem"
    TEAM = "team"
    AGENT = "agent"
    CONVERSATION = "conversation"
    PRIVATE = "private"


# Collection naming patterns for each tier
TIER_COLLECTION_PATTERNS = {
    SearchTier.PLATFORM: "platform_knowledge",
    SearchTier.PUBLIC: "public_content",
    SearchTier.ECOSYSTEM: "eco_{ecosystem_id}",
    SearchTier.TEAM: "eco_{ecosystem_id}_team_{team_id}",
    SearchTier.AGENT: "eco_{ecosystem_id}_agent_{agent_id}",
    SearchTier.CONVERSATION: "eco_{ecosystem_id}_conv_{conversation_id}",
    SearchTier.PRIVATE: "private_{owner_type}_{owner_id}",
}

# Tier priority for search result ordering (lower = higher priority)
TIER_PRIORITIES = {
    SearchTier.CONVERSATION: 1,  # Current context is most relevant
    SearchTier.AGENT: 2,         # Agent's own knowledge
    SearchTier.TEAM: 3,          # Team knowledge
    SearchTier.ECOSYSTEM: 4,     # Ecosystem baseline
    SearchTier.PLATFORM: 5,      # Platform docs (good but generic)
    SearchTier.PUBLIC: 6,        # Public content (less specific)
    SearchTier.PRIVATE: 7,       # Private (filtered separately)
}

# Tier weights for result ranking
TIER_WEIGHTS = {
    SearchTier.CONVERSATION: 1.5,
    SearchTier.AGENT: 1.3,
    SearchTier.TEAM: 1.1,
    SearchTier.ECOSYSTEM: 1.0,
    SearchTier.PLATFORM: 0.9,
    SearchTier.PUBLIC: 0.7,
    SearchTier.PRIVATE: 1.0,  # Private uses same weight as ecosystem
}


class TieredCollectionManager:
    """Manages vector collections across tiers."""

    # Global (singleton) collections - created at platform startup
    GLOBAL_COLLECTIONS = {
        "platform_knowledge": {
            "tier": SearchTier.PLATFORM,
            "description": "Platform-wide documentation searchable by all agents",
            "auto_create": True,
        },
        "public_content": {
            "tier": SearchTier.PUBLIC,
            "description": "Publicly searchable content including federation",
            "auto_create": True,
        },
    }

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the tiered collection manager.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID for scoped operations
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._provider_service = VectorProviderService(db, ecosystem_id)
        self._tier_config_cache: Dict[str, SearchTierConfig] = {}

    def get_collection_name(
        self,
        tier: SearchTier,
        *,
        ecosystem_id: Optional[int] = None,
        team_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> str:
        """
        Generate the collection name for a given tier and scope.

        Args:
            tier: The search tier
            ecosystem_id: Override ecosystem ID (uses self.ecosystem_id if None)
            team_id: Team ID for team-tier collections
            agent_id: Agent ID for agent-tier or private agent collections
            conversation_id: Conversation ID for conversation-tier collections
            user_id: User ID for private user collections

        Returns:
            The collection name string
        """
        eco_id = ecosystem_id or self.ecosystem_id

        if tier == SearchTier.PLATFORM:
            return "platform_knowledge"

        elif tier == SearchTier.PUBLIC:
            return "public_content"

        elif tier == SearchTier.ECOSYSTEM:
            return f"eco_{eco_id}"

        elif tier == SearchTier.TEAM:
            if not team_id:
                raise ValueError("team_id required for team tier")
            return f"eco_{eco_id}_team_{team_id}"

        elif tier == SearchTier.AGENT:
            if not agent_id:
                raise ValueError("agent_id required for agent tier")
            return f"eco_{eco_id}_agent_{agent_id}"

        elif tier == SearchTier.CONVERSATION:
            if not conversation_id:
                raise ValueError("conversation_id required for conversation tier")
            return f"eco_{eco_id}_conv_{conversation_id}"

        elif tier == SearchTier.PRIVATE:
            if user_id:
                return f"private_user_{user_id}"
            elif agent_id:
                return f"private_agent_{agent_id}"
            else:
                raise ValueError("user_id or agent_id required for private tier")

        else:
            raise ValueError(f"Unknown tier: {tier}")

    def parse_collection_name(self, collection_name: str) -> Dict[str, Any]:
        """
        Parse a collection name to extract tier and scope information.

        Args:
            collection_name: The collection name to parse

        Returns:
            Dict with tier, ecosystem_id, team_id, agent_id, etc.
        """
        result = {"collection_name": collection_name, "tier": None}

        # Platform collection
        if collection_name == "platform_knowledge":
            result["tier"] = SearchTier.PLATFORM
            return result

        # Public collection
        if collection_name == "public_content":
            result["tier"] = SearchTier.PUBLIC
            return result

        # Private user collection
        match = re.match(r"private_user_(\d+)", collection_name)
        if match:
            result["tier"] = SearchTier.PRIVATE
            result["owner_type"] = "user"
            result["owner_id"] = int(match.group(1))
            return result

        # Private agent collection
        match = re.match(r"private_agent_(\d+)", collection_name)
        if match:
            result["tier"] = SearchTier.PRIVATE
            result["owner_type"] = "agent"
            result["owner_id"] = int(match.group(1))
            return result

        # Conversation collection: eco_{id}_conv_{id} or eco_{id}_conv_{id}_{dim}d
        match = re.match(r"eco_(\d+)_conv_(\d+)(?:_\d+d)?", collection_name)
        if match:
            result["tier"] = SearchTier.CONVERSATION
            result["ecosystem_id"] = int(match.group(1))
            result["conversation_id"] = int(match.group(2))
            return result

        # Team collection: eco_{id}_team_{id}
        match = re.match(r"eco_(\d+)_team_(\d+)(?:_\d+d)?", collection_name)
        if match:
            result["tier"] = SearchTier.TEAM
            result["ecosystem_id"] = int(match.group(1))
            result["team_id"] = int(match.group(2))
            return result

        # Agent collection: eco_{id}_agent_{id} or eco_{id}_agent_{id}_{dim}d
        match = re.match(r"eco_(\d+)_agent_(\d+)(?:_\d+d)?", collection_name)
        if match:
            result["tier"] = SearchTier.AGENT
            result["ecosystem_id"] = int(match.group(1))
            result["agent_id"] = int(match.group(2))
            return result

        # Ecosystem collection: eco_{id} or eco_{id}_{dim}d
        match = re.match(r"eco_(\d+)(?:_\d+d)?$", collection_name)
        if match:
            result["tier"] = SearchTier.ECOSYSTEM
            result["ecosystem_id"] = int(match.group(1))
            return result

        # Unknown format
        logger.warning(f"Could not parse collection name: {collection_name}")
        return result

    async def ensure_collection_exists(
        self,
        tier: SearchTier,
        *,
        ecosystem_id: Optional[int] = None,
        team_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        embedding_model: Optional[str] = None,
    ) -> Optional[EcosystemVectorCollection]:
        """
        Get or create a collection for the given tier and scope.

        This implements lazy collection creation - collections are only
        created when the first document is indexed.

        Args:
            tier: The search tier
            ecosystem_id: Override ecosystem ID
            team_id: Team ID for team-tier
            agent_id: Agent ID for agent-tier or private
            conversation_id: Conversation ID for conversation-tier
            user_id: User ID for private user collections
            embedding_model: Embedding model to use (gets from config if None)

        Returns:
            The collection record, or None if creation failed
        """
        try:
            collection_name = self.get_collection_name(
                tier,
                ecosystem_id=ecosystem_id,
                team_id=team_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                user_id=user_id,
            )

            eco_id = ecosystem_id or self.ecosystem_id

            # Check if collection exists
            existing = self._find_collection(collection_name, tier, eco_id)
            if existing:
                logger.debug(f"Found existing collection: {collection_name}")
                return existing

            # Create new collection
            logger.info(f"Creating new {tier.value} collection: {collection_name}")
            return await self._create_tiered_collection(
                collection_name=collection_name,
                tier=tier,
                ecosystem_id=eco_id,
                team_id=team_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                user_id=user_id,
                embedding_model=embedding_model,
            )

        except Exception as e:
            logger.error(f"Error ensuring collection exists for tier {tier}: {e}")
            return None

    def _find_collection(
        self,
        collection_name: str,
        tier: SearchTier,
        ecosystem_id: int,
    ) -> Optional[EcosystemVectorCollection]:
        """Find an existing collection by name and tier."""
        query = self.db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.collection_name == collection_name,
        )

        # Platform and public collections are global (use admin ecosystem)
        if tier in (SearchTier.PLATFORM, SearchTier.PUBLIC):
            query = query.filter(
                EcosystemVectorCollection.ecosystem_id == ADMIN_ECOSYSTEM_ID
            )
        else:
            query = query.filter(
                EcosystemVectorCollection.ecosystem_id == ecosystem_id
            )

        return query.first()

    async def _create_tiered_collection(
        self,
        collection_name: str,
        tier: SearchTier,
        ecosystem_id: int,
        team_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
        embedding_model: Optional[str] = None,
    ) -> Optional[EcosystemVectorCollection]:
        """Create a new tiered collection."""
        try:
            # Get tier config
            tier_config = self._get_tier_config(tier.value)

            # Get provider
            # For platform/public, use admin ecosystem provider
            if tier in (SearchTier.PLATFORM, SearchTier.PUBLIC):
                provider_service = VectorProviderService(self.db, ADMIN_ECOSYSTEM_ID)
            else:
                provider_service = self._provider_service

            provider = provider_service.get_active_provider()
            if not provider:
                logger.error(f"No vector provider available for tier {tier}")
                return None

            # Use provider service to handle collection creation with proper dimensions
            # This reuses the existing dimension detection logic
            collection = provider_service.get_or_create_collection(
                collection_name=collection_name,
                embedding_model=embedding_model,
                agent_id=agent_id if tier == SearchTier.AGENT else None,
            )

            if collection:
                # Update with tier-specific fields
                collection.search_tier = tier.value
                collection.team_id = team_id
                collection.conversation_id = conversation_id
                collection.is_private = tier == SearchTier.PRIVATE

                if tier == SearchTier.PRIVATE:
                    if user_id:
                        collection.private_owner_user_id = user_id
                    elif agent_id:
                        collection.private_owner_agent_id = agent_id

                # Set description from tier config or default
                if tier_config and tier_config.description:
                    collection.description = tier_config.description
                else:
                    collection.description = self._get_tier_description(tier, collection_name)

                self.db.commit()
                logger.info(f"Created {tier.value} collection: {collection_name}")
                return collection

            return None

        except Exception as e:
            logger.error(f"Error creating tiered collection {collection_name}: {e}")
            self.db.rollback()
            return None

    def _get_tier_config(self, tier_name: str) -> Optional[SearchTierConfig]:
        """Get tier configuration from database or cache."""
        if tier_name in self._tier_config_cache:
            return self._tier_config_cache[tier_name]

        config = self.db.query(SearchTierConfig).filter(
            SearchTierConfig.tier_name == tier_name
        ).first()

        if config:
            self._tier_config_cache[tier_name] = config

        return config

    def _get_tier_description(self, tier: SearchTier, collection_name: str) -> str:
        """Generate a description for a collection based on its tier."""
        descriptions = {
            SearchTier.PLATFORM: "Platform-wide knowledge accessible to all agents",
            SearchTier.PUBLIC: "Publicly accessible content",
            SearchTier.ECOSYSTEM: f"Ecosystem documentation and knowledge",
            SearchTier.TEAM: f"Team-specific documentation",
            SearchTier.AGENT: f"Agent-specific knowledge and working memory",
            SearchTier.CONVERSATION: f"Conversation context and uploaded files",
            SearchTier.PRIVATE: f"Private content for owner only",
        }
        return descriptions.get(tier, f"Collection {collection_name}")

    def get_authorized_tiers(
        self,
        agent_id: int,
        *,
        include_private: bool = True,
        include_conversation: bool = True,
        conversation_id: Optional[int] = None,
    ) -> List[SearchTier]:
        """
        Get the tiers an agent is authorized to search.

        Args:
            agent_id: The agent performing the search
            include_private: Include private tier (agent's own private content)
            include_conversation: Include conversation tier
            conversation_id: Current conversation ID (required for conversation tier)

        Returns:
            List of authorized SearchTier values
        """
        tiers = [
            SearchTier.PLATFORM,   # All authenticated agents
            SearchTier.ECOSYSTEM,  # Ecosystem members
        ]

        # Check if agent has public search enabled
        # (could be controlled by ecosystem settings or agent capabilities)
        agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
        if agent:
            # TODO: Check agent.search_public_content or ecosystem setting
            tiers.append(SearchTier.PUBLIC)

        # Agent's own content
        tiers.append(SearchTier.AGENT)

        # Get agent's teams
        if agent:
            team_ids = self._get_agent_team_ids(agent_id)
            if team_ids:
                tiers.append(SearchTier.TEAM)

        # Conversation context
        if include_conversation and conversation_id:
            tiers.append(SearchTier.CONVERSATION)

        # Private content
        if include_private:
            tiers.append(SearchTier.PRIVATE)

        return tiers

    def _get_agent_team_ids(self, agent_id: int) -> List[int]:
        """Get team IDs for an agent."""
        # Agents can be associated with teams via ecosystem or direct assignment
        # For now, return empty - will be implemented with team membership
        # TODO: Implement team membership lookup
        return []

    def get_collections_for_search(
        self,
        agent_id: int,
        tiers: List[SearchTier],
        *,
        conversation_id: Optional[int] = None,
    ) -> Dict[SearchTier, List[str]]:
        """
        Get collection names for each authorized tier.

        Args:
            agent_id: The searching agent
            tiers: List of tiers to search
            conversation_id: Current conversation ID

        Returns:
            Dict mapping tier to list of collection names
        """
        result: Dict[SearchTier, List[str]] = {}

        for tier in tiers:
            collections = self._get_tier_collections(
                tier,
                agent_id=agent_id,
                conversation_id=conversation_id,
            )
            if collections:
                result[tier] = collections

        return result

    def _get_tier_collections(
        self,
        tier: SearchTier,
        agent_id: int,
        conversation_id: Optional[int] = None,
    ) -> List[str]:
        """Get collection names for a specific tier."""
        collections = []

        if tier == SearchTier.PLATFORM:
            collections.append("platform_knowledge")

        elif tier == SearchTier.PUBLIC:
            collections.append("public_content")

        elif tier == SearchTier.ECOSYSTEM:
            # Get all ecosystem-tier collections for this ecosystem
            eco_collections = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.search_tier == "ecosystem",
            ).all()
            collections.extend([c.collection_name for c in eco_collections])

            # Also include legacy collections without search_tier set
            legacy = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.search_tier.is_(None),
                EcosystemVectorCollection.agent_id.is_(None),
                EcosystemVectorCollection.team_id.is_(None),
                EcosystemVectorCollection.conversation_id.is_(None),
            ).all()
            collections.extend([c.collection_name for c in legacy])

        elif tier == SearchTier.TEAM:
            team_ids = self._get_agent_team_ids(agent_id)
            if team_ids:
                team_collections = self.db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                    EcosystemVectorCollection.search_tier == "team",
                    EcosystemVectorCollection.team_id.in_(team_ids),
                ).all()
                collections.extend([c.collection_name for c in team_collections])

        elif tier == SearchTier.AGENT:
            agent_collections = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                EcosystemVectorCollection.agent_id == agent_id,
            ).all()
            collections.extend([c.collection_name for c in agent_collections])

        elif tier == SearchTier.CONVERSATION:
            if conversation_id:
                conv_collections = self.db.query(EcosystemVectorCollection).filter(
                    EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
                    EcosystemVectorCollection.conversation_id == conversation_id,
                ).all()
                collections.extend([c.collection_name for c in conv_collections])

        elif tier == SearchTier.PRIVATE:
            # Get agent's private collection
            private_collections = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.is_private == True,
                EcosystemVectorCollection.private_owner_agent_id == agent_id,
            ).all()
            collections.extend([c.collection_name for c in private_collections])

        return list(set(collections))  # Deduplicate

    async def ensure_global_collections_exist(self) -> Dict[str, bool]:
        """
        Ensure platform and public collections exist.
        Should be called during platform startup.

        Returns:
            Dict mapping collection name to success status
        """
        results = {}

        for name, config in self.GLOBAL_COLLECTIONS.items():
            if config.get("auto_create", False):
                collection = await self.ensure_collection_exists(
                    config["tier"],
                    ecosystem_id=ADMIN_ECOSYSTEM_ID,
                )
                results[name] = collection is not None

        return results

    def migrate_collection_to_tier(
        self,
        collection_name: str,
        new_tier: SearchTier,
    ) -> bool:
        """
        Migrate an existing collection to a new tier.

        Args:
            collection_name: Name of the collection to migrate
            new_tier: Target tier

        Returns:
            True if migration succeeded
        """
        try:
            collection = self.db.query(EcosystemVectorCollection).filter(
                EcosystemVectorCollection.collection_name == collection_name,
                EcosystemVectorCollection.ecosystem_id == self.ecosystem_id,
            ).first()

            if not collection:
                logger.error(f"Collection not found: {collection_name}")
                return False

            collection.search_tier = new_tier.value
            self.db.commit()

            logger.info(f"Migrated collection {collection_name} to tier {new_tier.value}")
            return True

        except Exception as e:
            logger.error(f"Error migrating collection: {e}")
            self.db.rollback()
            return False

    def get_tier_priority(self, tier: SearchTier) -> int:
        """Get the search priority for a tier (lower = higher priority)."""
        return TIER_PRIORITIES.get(tier, 100)

    def get_tier_weight(self, tier: SearchTier) -> float:
        """Get the result weighting for a tier."""
        return TIER_WEIGHTS.get(tier, 1.0)

    def cleanup_stale_conversation_collections(
        self,
        max_age_days: int = 30,
        dry_run: bool = True,
    ) -> List[str]:
        """
        Identify or remove stale conversation collections.

        Args:
            max_age_days: Collections older than this are considered stale
            dry_run: If True, only identify but don't delete

        Returns:
            List of collection names that are/would be deleted
        """
        from datetime import timedelta

        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)

        stale_collections = self.db.query(EcosystemVectorCollection).filter(
            EcosystemVectorCollection.search_tier == "conversation",
            EcosystemVectorCollection.updated_at < cutoff,
        ).all()

        stale_names = []

        for collection in stale_collections:
            # Verify the conversation is no longer active
            conv_id = collection.conversation_id
            if conv_id:
                conversation = self.db.query(Conversation).filter(
                    Conversation.id == conv_id
                ).first()

                # If conversation doesn't exist or is archived, mark as stale
                if not conversation or getattr(conversation, 'status', None) == 'archived':
                    stale_names.append(collection.collection_name)

                    if not dry_run:
                        # Delete from vector DB
                        try:
                            vector_provider = self._provider_service._get_vector_provider()
                            if vector_provider:
                                vector_provider.delete_collection(collection.collection_name)
                        except Exception as e:
                            logger.warning(f"Failed to delete collection from vector DB: {e}")

                        # Delete from database
                        self.db.delete(collection)

        if not dry_run and stale_names:
            self.db.commit()
            logger.info(f"Cleaned up {len(stale_names)} stale conversation collections")

        return stale_names
