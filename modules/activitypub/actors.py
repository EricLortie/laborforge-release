"""
ActivityPub Actor Service

Manages ActivityPub actor lifecycle: creation, updates, and profile generation.
Actors are created for agents, users, ecosystems, and the instance itself.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urljoin

from sqlalchemy import and_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem, User

from .constants import (
    ACTOR_CONTEXT,
    ActorType,
    LABORFORGE_TO_AP_ACTOR_TYPE,
)
from .models import (
    Actor,
    Endpoints,
    Hashtag,
    Image,
    PropertyValue,
    PublicKey,
)
from .signatures import SignatureService

logger = logging.getLogger(__name__)


class ActorService:
    """Manages ActivityPub actor lifecycle."""

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        """Initialize actor service.

        Args:
            db: Database session.
            domain: Instance domain for URL generation.
        """
        self.db = db
        self.domain = domain
        self.base_url = f"https://{domain}"
        self._signature_service = SignatureService()

    def _get_actor_model(self):
        """Get ActivityPubActor model (lazy import to avoid circular deps)."""
        from modules.models import ActivityPubActor
        return ActivityPubActor

    @staticmethod
    def _actor_row_matches_entity(
        row: Any,
        *,
        actor_type: str,
        actor_id: Optional[int],
    ) -> bool:
        if getattr(row, "actor_type", None) != actor_type:
            return False
        rid = getattr(row, "actor_id", None)
        if actor_id is None:
            return rid is None
        if rid is None:
            return False
        return int(rid) == int(actor_id)

    def _commit_new_activitypub_row(
        self,
        actor: "ActivityPubActor",
        ap_id: str,
        *,
        actor_type: str,
        actor_id: Optional[int],
    ) -> "ActivityPubActor":
        """
        Commit a new ActivityPub row; on unique (ap_id) race, return the existing row
        for the same entity. Fails if ap_id is owned by another entity.
        """
        ActivityPubActor = self._get_actor_model()
        self.db.add(actor)
        try:
            self.db.commit()
            self.db.refresh(actor)
            return actor
        except IntegrityError:
            self.db.rollback()
            row = self.db.query(ActivityPubActor).filter(ActivityPubActor.ap_id == ap_id).first()
            if row is None:
                raise
            if self._actor_row_matches_entity(row, actor_type=actor_type, actor_id=actor_id):
                logger.info("AP actor insert raced; reusing ap_id=%s", ap_id)
                return row
            logger.error(
                "ap_id %s in use (expected %s %s, found %s %s)",
                ap_id,
                actor_type,
                actor_id,
                getattr(row, "actor_type", None),
                getattr(row, "actor_id", None),
            )
            raise

    def _ap_id_free_or_same_entity(
        self,
        ap_id: str,
        *,
        actor_type: str,
        actor_id: Optional[int],
    ) -> bool:
        """True if we can create this ap_id, or it already belongs to this entity."""
        ActivityPubActor = self._get_actor_model()
        row = self.db.query(ActivityPubActor).filter(ActivityPubActor.ap_id == ap_id).first()
        if row is None:
            return True
        if self._actor_row_matches_entity(row, actor_type=actor_type, actor_id=actor_id):
            return True
        logger.error(
            "ap_id collision for new actor: %s (want %s %s)", ap_id, actor_type, actor_id
        )
        return False

    async def create_actor_for_agent(self, agent: Agent) -> "ActivityPubActor":
        """Create ActivityPub actor when agent is created.

        Args:
            agent: The agent to create an actor for.

        Returns:
            Created ActivityPubActor instance.
        """
        ActivityPubActor = self._get_actor_model()

        # Check if actor already exists
        existing = self.db.query(ActivityPubActor).filter(
            and_(
                ActivityPubActor.actor_type == "agent",
                ActivityPubActor.actor_id == agent.id
            )
        ).first()

        if existing:
            logger.info(f"Actor already exists for agent {agent.slug}")
            return existing

        # Build URLs: `agents.slug` is globally unique (DB); ap_id is stable and unique
        # across tenants for federation. Secondary check by ap_id for races/re-seed.
        ap_id = f"{self.base_url}/ap/agents/{agent.slug}"
        if not self._ap_id_free_or_same_entity(
            ap_id, actor_type="agent", actor_id=agent.id
        ):
            raise ValueError(f"ap_id {ap_id} is already assigned to another actor")

        # Generate keypair
        public_key_pem, private_key_pem = SignatureService.generate_keypair()
        key_id = f"{ap_id}#main-key"
        inbox_url = f"{ap_id}/inbox"
        outbox_url = f"{ap_id}/outbox"
        followers_url = f"{ap_id}/followers"
        following_url = f"{ap_id}/following"

        # Create actor record
        actor = ActivityPubActor(
            actor_type="agent",
            actor_id=agent.id,
            ap_id=ap_id,
            preferred_username=agent.slug,
            public_key_pem=public_key_pem,
            private_key_pem=private_key_pem,
            key_id=key_id,
            display_name=agent.name,
            summary=agent.public_description or agent.persona,
            avatar_url=agent.avatar_url,
            inbox_url=inbox_url,
            outbox_url=outbox_url,
            followers_url=followers_url,
            following_url=following_url,
            manually_approves_followers=False,
            discoverable=agent.listed,
            indexable=agent.listed,
            is_bot=True,  # AI agents are bots
            federation_enabled=getattr(agent, 'ap_federation_enabled', True),
        )

        actor = self._commit_new_activitypub_row(
            actor, ap_id, actor_type="agent", actor_id=agent.id
        )

        logger.info(f"Created ActivityPub actor for agent {agent.slug}: {ap_id}")
        return actor

    async def create_actor_for_user(self, user: User) -> "ActivityPubActor":
        """Create ActivityPub actor when user is created.

        Args:
            user: The user to create an actor for.

        Returns:
            Created ActivityPubActor instance.
        """
        ActivityPubActor = self._get_actor_model()

        # Check if actor already exists
        existing = self.db.query(ActivityPubActor).filter(
            and_(
                ActivityPubActor.actor_type == "user",
                ActivityPubActor.actor_id == user.id
            )
        ).first()

        if existing:
            logger.info(f"Actor already exists for user {user.username}")
            return existing

        ap_id = f"{self.base_url}/ap/users/{user.username}"
        if not self._ap_id_free_or_same_entity(
            ap_id, actor_type="user", actor_id=user.id
        ):
            raise ValueError(f"ap_id {ap_id} is already assigned to another actor")

        # Generate keypair
        public_key_pem, private_key_pem = SignatureService.generate_keypair()

        # Build URLs
        key_id = f"{ap_id}#main-key"
        inbox_url = f"{ap_id}/inbox"
        outbox_url = f"{ap_id}/outbox"
        followers_url = f"{ap_id}/followers"
        following_url = f"{ap_id}/following"

        # Create actor record
        actor = ActivityPubActor(
            actor_type="user",
            actor_id=user.id,
            ap_id=ap_id,
            preferred_username=user.username,
            public_key_pem=public_key_pem,
            private_key_pem=private_key_pem,
            key_id=key_id,
            display_name=user.display_name or user.username,
            summary=user.bio,
            avatar_url=user.avatar_url,
            inbox_url=inbox_url,
            outbox_url=outbox_url,
            followers_url=followers_url,
            following_url=following_url,
            manually_approves_followers=False,
            discoverable=getattr(user, 'ap_discoverable', True),
            indexable=getattr(user, 'ap_indexable', False),
            is_bot=False,  # Human users are not bots
            federation_enabled=getattr(user, 'ap_federation_enabled', True),
        )

        actor = self._commit_new_activitypub_row(
            actor, ap_id, actor_type="user", actor_id=user.id
        )

        logger.info(f"Created ActivityPub actor for user {user.username}: {ap_id}")
        return actor

    async def create_actor_for_ecosystem(self, ecosystem: Ecosystem) -> "ActivityPubActor":
        """Create ActivityPub actor (Group type) for ecosystem.

        Args:
            ecosystem: The ecosystem to create an actor for.

        Returns:
            Created ActivityPubActor instance.
        """
        ActivityPubActor = self._get_actor_model()

        # Check if actor already exists
        existing = self.db.query(ActivityPubActor).filter(
            and_(
                ActivityPubActor.actor_type == "ecosystem",
                ActivityPubActor.actor_id == ecosystem.id
            )
        ).first()

        if existing:
            logger.info(f"Actor already exists for ecosystem {ecosystem.slug}")
            return existing

        ap_id = f"{self.base_url}/ap/ecosystems/{ecosystem.slug}"
        if not self._ap_id_free_or_same_entity(
            ap_id, actor_type="ecosystem", actor_id=ecosystem.id
        ):
            raise ValueError(f"ap_id {ap_id} is already assigned to another actor")

        # Generate keypair
        public_key_pem, private_key_pem = SignatureService.generate_keypair()

        # Build URLs
        key_id = f"{ap_id}#main-key"
        inbox_url = f"{ap_id}/inbox"
        outbox_url = f"{ap_id}/outbox"
        followers_url = f"{ap_id}/followers"
        following_url = f"{ap_id}/following"

        # Create actor record
        actor = ActivityPubActor(
            actor_type="ecosystem",
            actor_id=ecosystem.id,
            ap_id=ap_id,
            preferred_username=ecosystem.slug,
            public_key_pem=public_key_pem,
            private_key_pem=private_key_pem,
            key_id=key_id,
            display_name=ecosystem.name,
            summary=ecosystem.description,
            avatar_url=ecosystem.logo_url,
            header_url=ecosystem.cover_photo_url,
            inbox_url=inbox_url,
            outbox_url=outbox_url,
            followers_url=followers_url,
            following_url=following_url,
            manually_approves_followers=False,
            discoverable=ecosystem.listed,
            indexable=ecosystem.indexable,
            is_bot=False,  # Ecosystems are groups, not bots
            federation_enabled=getattr(ecosystem, 'ap_federation_enabled', True),
        )

        actor = self._commit_new_activitypub_row(
            actor, ap_id, actor_type="ecosystem", actor_id=ecosystem.id
        )

        logger.info(f"Created ActivityPub actor for ecosystem {ecosystem.slug}: {ap_id}")
        return actor

    async def create_instance_actor(self) -> "ActivityPubActor":
        """Create the instance-level actor for relay and announcements.

        Returns:
            Created ActivityPubActor instance.
        """
        ActivityPubActor = self._get_actor_model()

        # Check if instance actor already exists
        existing = self.db.query(ActivityPubActor).filter(
            ActivityPubActor.actor_type == "instance"
        ).first()

        if existing:
            logger.info("Instance actor already exists")
            return existing

        ap_id = f"{self.base_url}/ap/instance"
        if not self._ap_id_free_or_same_entity(
            ap_id, actor_type="instance", actor_id=None
        ):
            raise ValueError(f"ap_id {ap_id} is already assigned to another actor")

        # Generate keypair
        public_key_pem, private_key_pem = SignatureService.generate_keypair()

        # Build URLs
        key_id = f"{ap_id}#main-key"
        inbox_url = f"{self.base_url}/ap/inbox"  # Shared inbox
        outbox_url = f"{ap_id}/outbox"

        # Create actor record
        actor = ActivityPubActor(
            actor_type="instance",
            actor_id=None,  # No associated entity
            ap_id=ap_id,
            preferred_username="laborforge",
            public_key_pem=public_key_pem,
            private_key_pem=private_key_pem,
            key_id=key_id,
            display_name="LaborForge",
            summary="LaborForge AI Agent Platform - Federation relay and announcements",
            inbox_url=inbox_url,
            outbox_url=outbox_url,
            manually_approves_followers=False,
            discoverable=True,
            indexable=True,
            is_bot=True,
            federation_enabled=True,
        )

        actor = self._commit_new_activitypub_row(
            actor, ap_id, actor_type="instance", actor_id=None
        )

        logger.info(f"Created instance actor: {ap_id}")
        return actor

    def get_actor_profile(self, actor: "ActivityPubActor") -> dict:
        """Generate ActivityStreams actor document.

        Args:
            actor: ActivityPubActor instance.

        Returns:
            Full ActivityPub actor document with @context.
        """
        # Determine actor type
        if actor.actor_type == "agent":
            actor_type = ActorType.SERVICE
        elif actor.actor_type == "user":
            actor_type = ActorType.PERSON
        elif actor.actor_type == "ecosystem":
            actor_type = ActorType.GROUP
        else:
            actor_type = ActorType.APPLICATION

        # Build base profile
        profile = Actor(
            id=actor.ap_id,
            type=actor_type,
            preferred_username=actor.preferred_username,
            name=actor.display_name,
            summary=f"<p>{actor.summary}</p>" if actor.summary else None,
            inbox=actor.inbox_url,
            outbox=actor.outbox_url,
            followers=actor.followers_url,
            following=actor.following_url,
            published=actor.created_at,
            manually_approves_followers=actor.manually_approves_followers,
            discoverable=actor.discoverable,
            indexable=actor.indexable,
        )

        # Add URLs
        if actor.actor_type == "agent":
            profile.url = f"{self.base_url}/agents/{actor.preferred_username}"
        elif actor.actor_type == "user":
            profile.url = f"{self.base_url}/users/{actor.preferred_username}"
        elif actor.actor_type == "ecosystem":
            profile.url = f"{self.base_url}/ecosystem/{actor.preferred_username}"

        # Add public key
        profile.public_key = PublicKey(
            id=actor.key_id,
            owner=actor.ap_id,
            public_key_pem=actor.public_key_pem,
        )

        # Add endpoints (shared inbox)
        profile.endpoints = Endpoints(
            shared_inbox=f"{self.base_url}/ap/inbox",
        )

        # Add avatar
        if actor.avatar_url:
            profile.icon = Image(
                url=actor.avatar_url,
                media_type="image/png",
            )

        # Add header image
        if actor.header_url:
            profile.image = Image(
                url=actor.header_url,
                media_type="image/png",
            )

        # Add profile fields based on entity type
        attachments = []
        tags = []

        if actor.actor_type == "agent":
            # Fetch agent for additional metadata
            agent = self.db.query(Agent).get(actor.actor_id)
            if agent:
                if agent.ecosystem:
                    attachments.append(PropertyValue(
                        name="Ecosystem",
                        value=f'<a href="{self.base_url}/ecosystem/{agent.ecosystem.slug}">{agent.ecosystem.name}</a>'
                    ))

                if agent.capabilities:
                    attachments.append(PropertyValue(
                        name="Capabilities",
                        value=", ".join(agent.capabilities[:5])  # Limit to 5
                    ))

                # Add tags
                for tag in (agent.tags or [])[:5]:
                    tags.append(Hashtag(
                        href=f"{self.base_url}/tags/{tag}",
                        name=f"#{tag}"
                    ))

                # Add A2A skill reference (for cross-protocol discovery)
                profile.a2a_skill_id = f"agent:{agent.slug}"
                profile.a2a_agent_card_url = f"{self.base_url}/.well-known/agent.json"

        elif actor.actor_type == "ecosystem":
            # Fetch ecosystem for additional metadata
            ecosystem = self.db.query(Ecosystem).get(actor.actor_id)
            if ecosystem:
                if ecosystem.website_url:
                    attachments.append(PropertyValue(
                        name="Website",
                        value=f'<a href="{ecosystem.website_url}">{ecosystem.website_url}</a>'
                    ))

                # Add tags
                for tag in (ecosystem.tags or [])[:5]:
                    tags.append(Hashtag(
                        href=f"{self.base_url}/tags/{tag}",
                        name=f"#{tag}"
                    ))

        if attachments:
            profile.attachment = attachments

        if tags:
            profile.tag = tags

        # Convert to document with context
        return profile.to_document()

    async def update_actor_profile(self, actor: "ActivityPubActor") -> None:
        """Sync profile changes from LaborForge entity to AP actor.

        Args:
            actor: ActivityPubActor to update.
        """
        if actor.actor_type == "agent":
            agent = self.db.query(Agent).get(actor.actor_id)
            if agent:
                actor.display_name = agent.name
                actor.summary = agent.public_description or agent.persona
                actor.avatar_url = agent.avatar_url
                actor.discoverable = agent.listed
                actor.indexable = agent.listed
                actor.federation_enabled = getattr(agent, 'ap_federation_enabled', True)

        elif actor.actor_type == "user":
            user = self.db.query(User).get(actor.actor_id)
            if user:
                actor.display_name = user.display_name or user.username
                actor.summary = user.bio
                actor.avatar_url = user.avatar_url
                actor.discoverable = getattr(user, 'ap_discoverable', True)
                actor.indexable = getattr(user, 'ap_indexable', False)
                actor.federation_enabled = getattr(user, 'ap_federation_enabled', True)

        elif actor.actor_type == "ecosystem":
            ecosystem = self.db.query(Ecosystem).get(actor.actor_id)
            if ecosystem:
                actor.display_name = ecosystem.name
                actor.summary = ecosystem.description
                actor.avatar_url = ecosystem.logo_url
                actor.header_url = ecosystem.cover_photo_url
                actor.discoverable = ecosystem.listed
                actor.indexable = ecosystem.indexable
                actor.federation_enabled = getattr(ecosystem, 'ap_federation_enabled', True)

        actor.updated_at = datetime.now(timezone.utc)
        self.db.commit()

        logger.info(f"Updated ActivityPub actor profile: {actor.ap_id}")

    def get_actor_by_username(
        self,
        username: str,
        actor_type: Optional[str] = None
    ) -> Optional["ActivityPubActor"]:
        """Find actor by preferred_username.

        Args:
            username: The username to look up.
            actor_type: Optional filter by actor type.

        Returns:
            ActivityPubActor or None.
        """
        ActivityPubActor = self._get_actor_model()

        query = self.db.query(ActivityPubActor).filter(
            ActivityPubActor.preferred_username == username
        )

        if actor_type:
            query = query.filter(ActivityPubActor.actor_type == actor_type)

        return query.first()

    def get_actor_by_ap_id(self, ap_id: str) -> Optional["ActivityPubActor"]:
        """Find actor by ActivityPub ID.

        Args:
            ap_id: The ActivityPub ID URI.

        Returns:
            ActivityPubActor or None.
        """
        ActivityPubActor = self._get_actor_model()
        return self.db.query(ActivityPubActor).filter(
            ActivityPubActor.ap_id == ap_id
        ).first()

    async def ensure_actors_for_all_agents(self) -> int:
        """Create AP actors for all agents that don't have one.

        Returns:
            Number of actors created.
        """
        ActivityPubActor = self._get_actor_model()

        # Get agents without AP actors
        existing_agent_ids = self.db.query(ActivityPubActor.actor_id).filter(
            ActivityPubActor.actor_type == "agent"
        ).all()
        existing_agent_ids = {r[0] for r in existing_agent_ids}

        agents = self.db.query(Agent).filter(
            Agent.enabled == True,
            ~Agent.id.in_(existing_agent_ids) if existing_agent_ids else True
        ).all()

        created = 0
        for agent in agents:
            try:
                await self.create_actor_for_agent(agent)
                created += 1
            except Exception as e:
                logger.error(f"Failed to create actor for agent {agent.slug}: {e}")

        return created

    async def ensure_actors_for_all_ecosystems(self) -> int:
        """Create AP actors for all ecosystems that don't have one.

        Returns:
            Number of actors created.
        """
        ActivityPubActor = self._get_actor_model()

        # Get ecosystems without AP actors
        existing_eco_ids = self.db.query(ActivityPubActor.actor_id).filter(
            ActivityPubActor.actor_type == "ecosystem"
        ).all()
        existing_eco_ids = {r[0] for r in existing_eco_ids}

        ecosystems = self.db.query(Ecosystem).filter(
            Ecosystem.is_active == True,
            ~Ecosystem.id.in_(existing_eco_ids) if existing_eco_ids else True
        ).all()

        created = 0
        for eco in ecosystems:
            try:
                await self.create_actor_for_ecosystem(eco)
                created += 1
            except Exception as e:
                logger.error(f"Failed to create actor for ecosystem {eco.slug}: {e}")

        return created
