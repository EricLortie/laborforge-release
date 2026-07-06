import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence
from urllib.parse import urlparse

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from modules.activitypub.actors import ActorService
from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    ActivityPubActor,
    ActivityPubActorFollow,
    ActivityPubFollower,
    ActivityPubFollowing,
    ActivityPubRemoteActor,
    Agent,
    Ecosystem,
    EcosystemFollower,
    User,
    UserEcosystemMembership,
)
from modules.services.actor_subscription_service import ActorSubscriptionService

logger = logging.getLogger(__name__)

LOCAL_ACTOR_TYPES = {"user", "agent", "ecosystem"}
FOLLOWABLE_FOLLOW_STATUSES = {"accepted", "pending", "muted"}
ACTIVE_FEED_STATUSES = {"accepted", "muted"}
PUBLIC_COUNT_STATUSES = {"accepted"}


class FollowGraphError(ValueError):
    """Raised for invalid or unauthorized follow-graph operations.

    `code` and `status_code` are used by the API exception handler: 404 for
    missing entities, 400 for disabled/inactive, 403 for policy blocks.
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "follow_graph_error",
        status_code: int = 400,
    ):
        super().__init__(message)
        self.code = code
        self.status_code = int(status_code)


class FollowGraphService:
    """Manage the canonical first-party follow graph for local actors."""

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        self.db = db
        self.domain = domain
        self.actor_service = ActorService(db, domain=domain)
        self.subscription_service = ActorSubscriptionService(db)

    async def ensure_local_actor(self, actor_type: str, actor_id: int) -> ActivityPubActor:
        normalized_type = self._normalize_local_actor_type(actor_type)
        actor = (
            self.db.query(ActivityPubActor)
            .filter(
                ActivityPubActor.actor_type == normalized_type,
                ActivityPubActor.actor_id == int(actor_id),
            )
            .first()
        )
        if actor:
            return actor

        if normalized_type == "user":
            entity = self.db.query(User).filter(User.id == int(actor_id)).first()
            if not entity:
                raise FollowGraphError("User not found", code="not_found", status_code=404)
            if not entity.is_active:
                raise FollowGraphError("User is not active", code="user_inactive", status_code=400)
            return await self.actor_service.create_actor_for_user(entity)

        if normalized_type == "agent":
            entity = self.db.query(Agent).filter(Agent.id == int(actor_id)).first()
            if not entity:
                raise FollowGraphError("Agent not found", code="not_found", status_code=404)
            if not entity.enabled:
                raise FollowGraphError(
                    "Agent is not available for following",
                    code="agent_disabled",
                    status_code=400,
                )
            return await self.actor_service.create_actor_for_agent(entity)

        entity = self.db.query(Ecosystem).filter(Ecosystem.id == int(actor_id)).first()
        if not entity:
            raise FollowGraphError("Ecosystem not found", code="not_found", status_code=404)
        if not entity.is_active:
            raise FollowGraphError("Ecosystem is not active", code="ecosystem_inactive", status_code=400)
        return await self.actor_service.create_actor_for_ecosystem(entity)

    async def migrate_legacy_ecosystem_follows(
        self,
        *,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> int:
        """
        Lazily migrate legacy `ecosystem_followers` rows into the actor follow graph.

        This keeps existing ecosystem follows alive without requiring a heavyweight
        migration that pre-creates ActivityPub actors for every user.
        """
        query = self.db.query(EcosystemFollower)
        if ecosystem_id is not None:
            query = query.filter(EcosystemFollower.ecosystem_id == int(ecosystem_id))
        if user_id is not None:
            query = query.filter(EcosystemFollower.user_id == int(user_id))

        legacy_rows = query.all()
        if not legacy_rows:
            return 0

        migrated = 0
        for row in legacy_rows:
            try:
                follower_actor = await self.ensure_local_actor("user", int(row.user_id))
                followed_actor = await self.ensure_local_actor("ecosystem", int(row.ecosystem_id))
            except FollowGraphError:
                continue

            existing = (
                self.db.query(ActivityPubActorFollow)
                .filter(
                    ActivityPubActorFollow.follower_actor_id == follower_actor.id,
                    ActivityPubActorFollow.followed_actor_id == followed_actor.id,
                )
                .first()
            )
            if existing:
                continue

            followed_at = row.followed_at
            if followed_at and followed_at.tzinfo is None:
                followed_at = followed_at.replace(tzinfo=timezone.utc)

            edge = ActivityPubActorFollow(
                follower_actor_id=follower_actor.id,
                followed_actor_id=followed_actor.id,
                status="accepted",
                notify_new_posts=bool(getattr(row, "notification_enabled", True)),
                source="migrated",
                follow_metadata={"legacy_source": "ecosystem_followers"},
                created_at=followed_at or datetime.now(timezone.utc),
                accepted_at=followed_at or datetime.now(timezone.utc),
            )
            self.db.add(edge)
            migrated += 1

        if migrated:
            self.db.commit()
            logger.info("Migrated %s legacy ecosystem follow rows", migrated)

        return migrated

    def can_follow_user(self, viewer: User, target_user: User) -> bool:
        if viewer.is_superuser or viewer.id == target_user.id:
            return True
        privacy = target_user.privacy_settings or {}
        if privacy.get("profile_public", True):
            return True
        shared_membership = (
            self.db.query(UserEcosystemMembership.id)
            .filter(
                UserEcosystemMembership.user_id == viewer.id,
                UserEcosystemMembership.ecosystem_id.in_(
                    self.db.query(UserEcosystemMembership.ecosystem_id).filter(
                        UserEcosystemMembership.user_id == target_user.id
                    )
                ),
            )
            .first()
        )
        return shared_membership is not None

    def can_follow_agent(self, viewer: User, agent: Agent) -> bool:
        if viewer.is_superuser:
            return True
        if agent.access_level in {"public", "direct_link"} and agent.listed:
            return True
        membership = (
            self.db.query(UserEcosystemMembership.id)
            .filter(
                UserEcosystemMembership.user_id == viewer.id,
                UserEcosystemMembership.ecosystem_id == agent.ecosystem_id,
            )
            .first()
        )
        return membership is not None

    def can_follow_ecosystem(self, viewer: User, ecosystem: Ecosystem) -> bool:
        if viewer.is_superuser:
            return True
        if ecosystem.access_level in {"public", "direct_link"} and ecosystem.listed:
            return True
        membership = (
            self.db.query(UserEcosystemMembership.id)
            .filter(
                UserEcosystemMembership.user_id == viewer.id,
                UserEcosystemMembership.ecosystem_id == ecosystem.id,
            )
            .first()
        )
        return membership is not None

    async def resolve_target_actor_for_viewer(
        self,
        *,
        viewer: User,
        target_type: str,
        target_id: int,
    ) -> ActivityPubActor:
        normalized_type = self._normalize_local_actor_type(target_type)

        if normalized_type == "user":
            target_user = self.db.query(User).filter(User.id == int(target_id)).first()
            if not target_user:
                raise FollowGraphError("User not found", code="not_found", status_code=404)
            if not target_user.is_active:
                raise FollowGraphError("User is not active", code="user_inactive", status_code=400)
            if not self.can_follow_user(viewer, target_user):
                raise FollowGraphError(
                    "You do not have access to follow this user",
                    code="forbidden",
                    status_code=403,
                )
            return await self.ensure_local_actor(normalized_type, target_user.id)

        if normalized_type == "agent":
            target_agent = self.db.query(Agent).filter(Agent.id == int(target_id)).first()
            if not target_agent:
                raise FollowGraphError("Agent not found", code="not_found", status_code=404)
            if not target_agent.enabled:
                raise FollowGraphError(
                    "Agent is not available for following",
                    code="agent_disabled",
                    status_code=400,
                )
            if not self.can_follow_agent(viewer, target_agent):
                raise FollowGraphError(
                    "You do not have access to follow this agent",
                    code="forbidden",
                    status_code=403,
                )
            return await self.ensure_local_actor(normalized_type, target_agent.id)

        target_ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == int(target_id)).first()
        if not target_ecosystem:
            raise FollowGraphError("Ecosystem not found", code="not_found", status_code=404)
        if not target_ecosystem.is_active:
            raise FollowGraphError("Ecosystem is not active", code="ecosystem_inactive", status_code=400)
        if not self.can_follow_ecosystem(viewer, target_ecosystem):
            raise FollowGraphError(
                "You do not have access to follow this ecosystem",
                code="forbidden",
                status_code=403,
            )
        return await self.ensure_local_actor(normalized_type, target_ecosystem.id)

    async def resolve_follower_actor_for_user(
        self,
        *,
        current_user: User,
        acting_type: str = "user",
        acting_id: Optional[int] = None,
    ) -> ActivityPubActor:
        normalized_type = self._normalize_local_actor_type(acting_type)
        resolved_id = int(acting_id or current_user.id)

        if normalized_type == "user":
            if resolved_id != int(current_user.id) and not current_user.is_superuser:
                raise FollowGraphError(
                    "You can only follow as yourself",
                    code="forbidden",
                    status_code=403,
                )
            return await self.ensure_local_actor("user", current_user.id)

        if normalized_type == "agent":
            agent = self.db.query(Agent).filter(Agent.id == resolved_id).first()
            if not agent:
                raise FollowGraphError("Acting agent not found", code="not_found", status_code=404)
            if not agent.enabled:
                raise FollowGraphError(
                    "Acting agent is not available",
                    code="agent_disabled",
                    status_code=400,
                )
            if not current_user.is_superuser:
                membership = (
                    self.db.query(UserEcosystemMembership.id)
                    .filter(
                        UserEcosystemMembership.user_id == current_user.id,
                        UserEcosystemMembership.ecosystem_id == agent.ecosystem_id,
                    )
                    .first()
                )
                if membership is None:
                    raise FollowGraphError(
                        "You cannot follow on behalf of this agent",
                        code="forbidden",
                        status_code=403,
                    )
            return await self.ensure_local_actor("agent", agent.id)

        raise FollowGraphError(
            "Only users and agents can initiate follows",
            code="invalid_request",
            status_code=400,
        )

    async def ensure_default_feed_subscriptions(
        self,
        *,
        actor: ActivityPubActor,
        ecosystem_id: Optional[int] = None,
        requested_by_user_id: Optional[int] = None,
    ) -> int:
        """
        Ensure baseline follows exist for feed-bearing local actors.

        Current policy:
        - Users follow the ecosystem they just joined / are currently viewing.
        - Agents follow their home ecosystem.
        """
        if actor.actor_type == "user" and actor.actor_id is not None and ecosystem_id is not None:
            membership = (
                self.db.query(UserEcosystemMembership.id)
                .filter(
                    UserEcosystemMembership.user_id == int(actor.actor_id),
                    UserEcosystemMembership.ecosystem_id == int(ecosystem_id),
                )
                .first()
            )
            user = self.db.query(User).filter(User.id == int(actor.actor_id)).first()
            if membership or bool(getattr(user, "is_superuser", False)):
                edge = await self._ensure_local_follow_edge(
                    follower_actor=actor,
                    followed_actor=await self.ensure_local_actor("ecosystem", int(ecosystem_id)),
                    requested_by_user_id=requested_by_user_id,
                    source="default",
                )
                return 1 if edge else 0
            return 0

        if actor.actor_type == "agent" and actor.actor_id is not None:
            agent = self.db.query(Agent).filter(Agent.id == int(actor.actor_id), Agent.enabled == True).first()
            if not agent or agent.ecosystem_id is None:
                return 0
            edge = await self._ensure_local_follow_edge(
                follower_actor=actor,
                followed_actor=await self.ensure_local_actor("ecosystem", int(agent.ecosystem_id)),
                requested_by_user_id=requested_by_user_id,
                source="default",
            )
            return 1 if edge else 0

        return 0

    def ensure_default_feed_subscriptions_sync(
        self,
        *,
        actor: ActivityPubActor,
        ecosystem_id: Optional[int] = None,
        requested_by_user_id: Optional[int] = None,
    ) -> int:
        return asyncio.run(
            self.ensure_default_feed_subscriptions(
                actor=actor,
                ecosystem_id=ecosystem_id,
                requested_by_user_id=requested_by_user_id,
            )
        )

    async def ensure_default_user_membership_follow(
        self,
        *,
        user_id: int,
        ecosystem_id: int,
        requested_by_user_id: Optional[int] = None,
    ) -> int:
        actor = await self.ensure_local_actor("user", int(user_id))
        return await self.ensure_default_feed_subscriptions(
            actor=actor,
            ecosystem_id=int(ecosystem_id),
            requested_by_user_id=requested_by_user_id,
        )

    def ensure_default_user_membership_follow_sync(
        self,
        *,
        user_id: int,
        ecosystem_id: int,
        requested_by_user_id: Optional[int] = None,
    ) -> int:
        return asyncio.run(
            self.ensure_default_user_membership_follow(
                user_id=user_id,
                ecosystem_id=ecosystem_id,
                requested_by_user_id=requested_by_user_id,
            )
        )

    async def ensure_default_agent_follow(
        self,
        *,
        agent_id: int,
        requested_by_user_id: Optional[int] = None,
    ) -> int:
        actor = await self.ensure_local_actor("agent", int(agent_id))
        return await self.ensure_default_feed_subscriptions(
            actor=actor,
            requested_by_user_id=requested_by_user_id,
        )

    def ensure_default_agent_follow_sync(
        self,
        *,
        agent_id: int,
        requested_by_user_id: Optional[int] = None,
    ) -> int:
        return asyncio.run(
            self.ensure_default_agent_follow(
                agent_id=agent_id,
                requested_by_user_id=requested_by_user_id,
            )
        )

    async def follow_local_actor(
        self,
        *,
        follower_actor: ActivityPubActor,
        followed_actor: ActivityPubActor,
        requested_by_user_id: Optional[int] = None,
        source: str = "local",
    ) -> ActivityPubActorFollow:
        if follower_actor.id == followed_actor.id:
            raise FollowGraphError(
                "Actors cannot follow themselves",
                code="invalid_request",
                status_code=400,
            )

        edge = (
            self.db.query(ActivityPubActorFollow)
            .filter(
                ActivityPubActorFollow.follower_actor_id == follower_actor.id,
                ActivityPubActorFollow.followed_actor_id == followed_actor.id,
            )
            .first()
        )

        status = "pending" if followed_actor.manually_approves_followers else "accepted"
        accepted_at = datetime.now(timezone.utc) if status == "accepted" else None
        if edge:
            edge.status = status
            edge.notify_new_posts = True
            edge.source = source
            edge.requested_by_user_id = requested_by_user_id
            edge.accepted_at = accepted_at
            edge.updated_at = datetime.now(timezone.utc)
        else:
            edge = ActivityPubActorFollow(
                follower_actor_id=follower_actor.id,
                followed_actor_id=followed_actor.id,
                status=status,
                notify_new_posts=True,
                source=source,
                requested_by_user_id=requested_by_user_id,
                accepted_at=accepted_at,
            )
            self.db.add(edge)

        self.db.commit()
        self.db.refresh(edge)
        config_ecosystem_id = self._get_config_ecosystem_id_for_actor(followed_actor)
        if config_ecosystem_id is not None:
            self.subscription_service.ensure_default_subscriptions_for_follow(
                subscriber_actor=follower_actor,
                ecosystem_id=int(config_ecosystem_id),
                target_actor=followed_actor,
                source=source if source in {"default", "activitypub"} else "default",
            )
        return edge

    async def _ensure_local_follow_edge(
        self,
        *,
        follower_actor: ActivityPubActor,
        followed_actor: ActivityPubActor,
        requested_by_user_id: Optional[int] = None,
        source: str = "local",
    ) -> Optional[ActivityPubActorFollow]:
        existing = self.get_edge(
            follower_actor_id=follower_actor.id,
            followed_actor_id=followed_actor.id,
        )
        if existing:
            return None
        return await self.follow_local_actor(
            follower_actor=follower_actor,
            followed_actor=followed_actor,
            requested_by_user_id=requested_by_user_id,
            source=source,
        )

    def unfollow_local_actor(
        self,
        *,
        follower_actor_id: int,
        followed_actor_id: int,
    ) -> bool:
        edge = (
            self.db.query(ActivityPubActorFollow)
            .filter(
                ActivityPubActorFollow.follower_actor_id == int(follower_actor_id),
                ActivityPubActorFollow.followed_actor_id == int(followed_actor_id),
            )
            .first()
        )
        if not edge:
            return False
        self.db.delete(edge)
        self.db.commit()
        return True

    def get_edge(
        self,
        *,
        follower_actor_id: int,
        followed_actor_id: int,
    ) -> Optional[ActivityPubActorFollow]:
        return (
            self.db.query(ActivityPubActorFollow)
            .filter(
                ActivityPubActorFollow.follower_actor_id == int(follower_actor_id),
                ActivityPubActorFollow.followed_actor_id == int(followed_actor_id),
            )
            .first()
        )

    def set_follow_notifications(
        self,
        *,
        follower_actor_id: int,
        followed_actor_id: int,
        enabled: bool,
    ) -> ActivityPubActorFollow:
        edge = self.get_edge(
            follower_actor_id=int(follower_actor_id),
            followed_actor_id=int(followed_actor_id),
        )
        if not edge:
            raise FollowGraphError("Follow not found", code="not_found", status_code=404)
        edge.notify_new_posts = bool(enabled)
        edge.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(edge)
        if edge.follower_actor and edge.followed_actor:
            self.subscription_service.update_actor_subscription(
                subscriber_actor=edge.follower_actor,
                ecosystem_id=self._get_config_ecosystem_id_for_actor(edge.followed_actor) or ADMIN_ECOSYSTEM_ID,
                scope_key="ecosystem_announcements" if edge.followed_actor.actor_type == "ecosystem" else "actor_posts",
                enabled=bool(enabled),
                target_actor=edge.followed_actor,
                source=edge.source or "local",
            )
        return edge

    async def get_target_summary(
        self,
        *,
        viewer: Optional[User],
        target_type: str,
        target_id: int,
        acting_actor: Optional[ActivityPubActor] = None,
    ) -> Dict[str, Any]:
        normalized_type = self._normalize_local_actor_type(target_type)
        if normalized_type == "ecosystem":
            await self.migrate_legacy_ecosystem_follows(ecosystem_id=int(target_id))

        target_actor = await self.ensure_local_actor(normalized_type, int(target_id))
        edge = None
        if acting_actor:
            edge = self.get_edge(follower_actor_id=acting_actor.id, followed_actor_id=target_actor.id)

        return {
            "target": self.build_actor_summary(target_actor, viewer=viewer),
            "follower_count": self.count_followers(target_actor.id),
            "following_count": self.count_following(target_actor.id),
            "counts": self.get_follow_count_summary(target_actor.id),
            "display": self.subscription_service.get_follow_display_config(
                self._get_config_ecosystem_id_for_actor(target_actor) or ADMIN_ECOSYSTEM_ID
            ),
            "relationship": self.serialize_relationship(edge),
        }

    async def list_followers(
        self,
        *,
        target_actor: ActivityPubActor,
        viewer: Optional[User],
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        if target_actor.actor_type == "ecosystem" and target_actor.actor_id:
            await self.migrate_legacy_ecosystem_follows(ecosystem_id=int(target_actor.actor_id))

        merged_items = self._collect_follower_items(target_actor=target_actor, viewer=viewer)
        total = len(merged_items)
        offset = max(page - 1, 0) * page_size
        summaries = merged_items[offset : offset + page_size]
        return {
            "items": summaries,
            "total": total,
            "page": page,
            "page_size": page_size,
            "has_more": offset + len(summaries) < total,
        }

    async def list_following(
        self,
        *,
        source_actor: ActivityPubActor,
        viewer: Optional[User],
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        if source_actor.actor_type == "user" and source_actor.actor_id:
            await self.migrate_legacy_ecosystem_follows(user_id=int(source_actor.actor_id))

        merged_items = self._collect_following_items(source_actor=source_actor, viewer=viewer)
        total = len(merged_items)
        offset = max(page - 1, 0) * page_size
        summaries = merged_items[offset : offset + page_size]
        return {
            "items": summaries,
            "total": total,
            "page": page,
            "page_size": page_size,
            "has_more": offset + len(summaries) < total,
        }

    async def follow_remote_actor(
        self,
        *,
        follower_actor: ActivityPubActor,
        target_uri: str,
    ) -> ActivityPubFollowing:
        existing = (
            self.db.query(ActivityPubFollowing)
            .filter(
                ActivityPubFollowing.actor_id == follower_actor.id,
                ActivityPubFollowing.target_uri == target_uri,
            )
            .first()
        )
        if existing:
            return existing

        row = ActivityPubFollowing(
            actor_id=follower_actor.id,
            target_uri=target_uri,
            status="pending",
            notify_new_posts=True,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        self.subscription_service.ensure_default_subscriptions_for_follow(
            subscriber_actor=follower_actor,
            ecosystem_id=self._get_config_ecosystem_id_for_actor(follower_actor) or ADMIN_ECOSYSTEM_ID,
            target_remote_actor_uri=target_uri,
            source="activitypub",
        )
        return row

    def set_remote_follow_notifications(
        self,
        *,
        follower_actor_id: int,
        target_uri: str,
        enabled: bool,
    ) -> ActivityPubFollowing:
        row = (
            self.db.query(ActivityPubFollowing)
            .filter(
                ActivityPubFollowing.actor_id == int(follower_actor_id),
                ActivityPubFollowing.target_uri == str(target_uri),
            )
            .first()
        )
        if not row:
            raise FollowGraphError("Remote follow not found", code="not_found", status_code=404)
        row.notify_new_posts = bool(enabled)
        self.db.commit()
        self.db.refresh(row)
        if row.actor:
            self.subscription_service.update_actor_subscription(
                subscriber_actor=row.actor,
                ecosystem_id=self._get_config_ecosystem_id_for_actor(row.actor) or ADMIN_ECOSYSTEM_ID,
                scope_key="actor_posts",
                enabled=bool(enabled),
                target_remote_actor_uri=row.target_uri,
                source="activitypub",
            )
        return row

    def count_followers(
        self,
        actor_id: int,
        *,
        include_remote: bool = True,
        statuses: Optional[Sequence[str]] = None,
    ) -> int:
        effective_statuses = tuple(statuses or PUBLIC_COUNT_STATUSES)
        local_count = int(
            self.db.query(func.count(ActivityPubActorFollow.id))
            .filter(
                ActivityPubActorFollow.followed_actor_id == int(actor_id),
                ActivityPubActorFollow.status.in_(effective_statuses),
            )
            .scalar()
            or 0
        )
        if not include_remote:
            return local_count
        remote_count = int(
            self.db.query(func.count(ActivityPubFollower.id))
            .filter(
                ActivityPubFollower.actor_id == int(actor_id),
                ActivityPubFollower.status.in_(effective_statuses),
            )
            .scalar()
            or 0
        )
        return local_count + remote_count

    def count_following(
        self,
        actor_id: int,
        *,
        include_remote: bool = True,
        statuses: Optional[Sequence[str]] = None,
    ) -> int:
        effective_statuses = tuple(statuses or PUBLIC_COUNT_STATUSES)
        local_count = int(
            self.db.query(func.count(ActivityPubActorFollow.id))
            .filter(
                ActivityPubActorFollow.follower_actor_id == int(actor_id),
                ActivityPubActorFollow.status.in_(effective_statuses),
            )
            .scalar()
            or 0
        )
        if not include_remote:
            return local_count
        remote_count = int(
            self.db.query(func.count(ActivityPubFollowing.id))
            .filter(
                ActivityPubFollowing.actor_id == int(actor_id),
                ActivityPubFollowing.status.in_(effective_statuses),
            )
            .scalar()
            or 0
        )
        return local_count + remote_count

    def get_follow_count_summary(self, actor_id: int) -> Dict[str, int]:
        follower_local = self.count_followers(int(actor_id), include_remote=False, statuses=PUBLIC_COUNT_STATUSES)
        follower_remote = int(
            self.db.query(func.count(ActivityPubFollower.id))
            .filter(
                ActivityPubFollower.actor_id == int(actor_id),
                ActivityPubFollower.status.in_(tuple(PUBLIC_COUNT_STATUSES)),
            )
            .scalar()
            or 0
        )
        following_local = self.count_following(int(actor_id), include_remote=False, statuses=PUBLIC_COUNT_STATUSES)
        following_remote = int(
            self.db.query(func.count(ActivityPubFollowing.id))
            .filter(
                ActivityPubFollowing.actor_id == int(actor_id),
                ActivityPubFollowing.status.in_(tuple(PUBLIC_COUNT_STATUSES)),
            )
            .scalar()
            or 0
        )
        follower_pending = int(
            self.db.query(func.count(ActivityPubActorFollow.id))
            .filter(
                ActivityPubActorFollow.followed_actor_id == int(actor_id),
                ActivityPubActorFollow.status == "pending",
            )
            .scalar()
            or 0
        )
        following_pending = int(
            self.db.query(func.count(ActivityPubActorFollow.id))
            .filter(
                ActivityPubActorFollow.follower_actor_id == int(actor_id),
                ActivityPubActorFollow.status == "pending",
            )
            .scalar()
            or 0
        ) + int(
            self.db.query(func.count(ActivityPubFollowing.id))
            .filter(
                ActivityPubFollowing.actor_id == int(actor_id),
                ActivityPubFollowing.status == "pending",
            )
            .scalar()
            or 0
        )
        return {
            "follower_local_count": follower_local,
            "follower_remote_count": follower_remote,
            "following_local_count": following_local,
            "following_remote_count": following_remote,
            "follower_pending_count": follower_pending,
            "following_pending_count": following_pending,
        }

    async def get_followed_actor_ids(self, source_actor: ActivityPubActor) -> Dict[str, List[int]]:
        if source_actor.actor_type == "user" and source_actor.actor_id:
            await self.migrate_legacy_ecosystem_follows(user_id=int(source_actor.actor_id))

        edges = (
            self.db.query(ActivityPubActorFollow, ActivityPubActor)
            .join(ActivityPubActor, ActivityPubActor.id == ActivityPubActorFollow.followed_actor_id)
            .filter(
                ActivityPubActorFollow.follower_actor_id == source_actor.id,
                ActivityPubActorFollow.status.in_(tuple(ACTIVE_FEED_STATUSES)),
            )
            .all()
        )

        grouped: Dict[str, List[int]] = {"user": [], "agent": [], "ecosystem": []}
        for _, actor in edges:
            if actor.actor_type in grouped and actor.actor_id is not None:
                grouped[actor.actor_type].append(int(actor.actor_id))
        return grouped

    async def get_followed_feed_sources(self, source_actor: ActivityPubActor) -> Dict[str, Any]:
        local_followed_ids = await self.get_followed_actor_ids(source_actor)
        remote_rows = (
            self.db.query(ActivityPubFollowing.target_uri)
            .filter(
                ActivityPubFollowing.actor_id == source_actor.id,
                ActivityPubFollowing.status.in_(tuple(ACTIVE_FEED_STATUSES)),
            )
            .all()
        )
        remote_actor_uris = sorted(
            {
                str(row.target_uri).strip()
                for row in remote_rows
                if getattr(row, "target_uri", None)
            }
        )
        remote_instance_domains = sorted(
            {
                urlparse(uri).netloc
                for uri in remote_actor_uris
                if urlparse(uri).netloc
            }
        )
        return {
            **local_followed_ids,
            "remote_actor_uris": remote_actor_uris,
            "remote_instance_domains": remote_instance_domains,
        }

    def build_actor_summary(
        self,
        actor: ActivityPubActor,
        *,
        viewer: Optional[User] = None,
    ) -> Dict[str, Any]:
        summary: Dict[str, Any] = {
            "ap_actor_id": actor.id,
            "ap_id": actor.ap_id,
            "type": actor.actor_type,
            "id": actor.actor_id,
            "preferred_username": actor.preferred_username,
            "display_name": actor.display_name,
            "avatar_url": actor.avatar_url,
            "summary": actor.summary,
            "discoverable": actor.discoverable,
            "federation_enabled": actor.federation_enabled,
            "url_path": None,
            "ecosystem": None,
        }

        if actor.actor_type == "user" and actor.actor_id is not None:
            user = self.db.query(User).filter(User.id == int(actor.actor_id)).first()
            if user:
                privacy = user.privacy_settings or {}
                summary["display_name"] = user.display_name or user.username
                summary["preferred_username"] = user.username
                if privacy.get("show_avatar", True):
                    summary["avatar_url"] = user.avatar_url
                summary["url_path"] = f"/discover/user/{user.username}"
        elif actor.actor_type == "agent" and actor.actor_id is not None:
            agent = self.db.query(Agent).filter(Agent.id == int(actor.actor_id)).first()
            if agent:
                summary["display_name"] = agent.name
                summary["preferred_username"] = agent.slug
                summary["avatar_url"] = agent.avatar_url
                summary["url_path"] = f"/discover/agent/{agent.slug}"
                if agent.ecosystem_id:
                    ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == int(agent.ecosystem_id)).first()
                    if ecosystem:
                        summary["ecosystem"] = {
                            "id": ecosystem.id,
                            "slug": ecosystem.slug,
                            "name": ecosystem.name,
                            "logo_url": ecosystem.logo_url,
                        }
        elif actor.actor_type == "ecosystem" and actor.actor_id is not None:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == int(actor.actor_id)).first()
            if ecosystem:
                summary["display_name"] = ecosystem.name
                summary["preferred_username"] = ecosystem.slug
                summary["avatar_url"] = ecosystem.logo_url
                summary["url_path"] = f"/discover/ecosystem/{ecosystem.slug}"

        return summary

    def build_remote_actor_summary(
        self,
        *,
        actor_uri: str,
        viewer: Optional[User] = None,
    ) -> Dict[str, Any]:
        remote_actor = (
            self.db.query(ActivityPubRemoteActor)
            .filter(ActivityPubRemoteActor.actor_uri == str(actor_uri))
            .first()
        )
        return {
            "ap_actor_id": 0,
            "ap_id": str(actor_uri),
            "type": "remote",
            "id": None,
            "preferred_username": getattr(remote_actor, "preferred_username", None) or str(actor_uri),
            "display_name": getattr(remote_actor, "display_name", None)
            or getattr(remote_actor, "preferred_username", None)
            or str(actor_uri),
            "avatar_url": getattr(remote_actor, "avatar_url", None),
            "summary": getattr(remote_actor, "summary", None),
            "discoverable": True,
            "federation_enabled": True,
            "url_path": None,
            "ecosystem": None,
        }

    def serialize_relationship(self, edge: Optional[ActivityPubActorFollow]) -> Dict[str, Any]:
        if not edge:
            return {
                "is_following": False,
                "status": "not_following",
                "notify_new_posts": False,
            }
        return {
            "is_following": edge.status in FOLLOWABLE_FOLLOW_STATUSES,
            "status": edge.status,
            "notify_new_posts": bool(edge.notify_new_posts),
            "accepted_at": edge.accepted_at.isoformat() if edge.accepted_at else None,
            "created_at": edge.created_at.isoformat() if edge.created_at else None,
            "source": edge.source,
        }

    def serialize_remote_relationship(
        self,
        row: Any,
        *,
        notify_new_posts: bool = False,
        source: str = "activitypub",
    ) -> Dict[str, Any]:
        return {
            "is_following": str(getattr(row, "status", "")) in FOLLOWABLE_FOLLOW_STATUSES,
            "status": getattr(row, "status", "accepted"),
            "notify_new_posts": bool(getattr(row, "notify_new_posts", notify_new_posts)),
            "accepted_at": row.accepted_at.isoformat() if getattr(row, "accepted_at", None) else None,
            "created_at": row.created_at.isoformat() if getattr(row, "created_at", None) else None,
            "source": source,
        }

    def _collect_follower_items(
        self,
        *,
        target_actor: ActivityPubActor,
        viewer: Optional[User],
    ) -> List[Dict[str, Any]]:
        local_rows = (
            self.db.query(ActivityPubActorFollow)
            .filter(
                ActivityPubActorFollow.followed_actor_id == target_actor.id,
                ActivityPubActorFollow.status.in_(tuple(PUBLIC_COUNT_STATUSES)),
            )
            .all()
        )
        remote_rows = (
            self.db.query(ActivityPubFollower)
            .filter(
                ActivityPubFollower.actor_id == target_actor.id,
                ActivityPubFollower.status.in_(tuple(PUBLIC_COUNT_STATUSES)),
            )
            .all()
        )
        items: List[Dict[str, Any]] = [
            {
                "relationship": self.serialize_relationship(item),
                "actor": self.build_actor_summary(item.follower_actor, viewer=viewer),
                "_sort_created_at": item.created_at,
                "_sort_id": item.id,
            }
            for item in local_rows
            if item.follower_actor
        ]
        items.extend(
            {
                "relationship": self.serialize_remote_relationship(item, source="activitypub"),
                "actor": self.build_remote_actor_summary(actor_uri=item.follower_uri, viewer=viewer),
                "_sort_created_at": item.created_at,
                "_sort_id": item.id,
            }
            for item in remote_rows
            if item.follower_uri
        )
        items.sort(
            key=lambda item: (
                item.get("_sort_created_at") or datetime.min.replace(tzinfo=timezone.utc),
                item.get("_sort_id") or 0,
            ),
            reverse=True,
        )
        for item in items:
            item.pop("_sort_created_at", None)
            item.pop("_sort_id", None)
        return items

    def _collect_following_items(
        self,
        *,
        source_actor: ActivityPubActor,
        viewer: Optional[User],
    ) -> List[Dict[str, Any]]:
        local_rows = (
            self.db.query(ActivityPubActorFollow)
            .filter(
                ActivityPubActorFollow.follower_actor_id == source_actor.id,
                ActivityPubActorFollow.status.in_(tuple(PUBLIC_COUNT_STATUSES)),
            )
            .all()
        )
        remote_rows = (
            self.db.query(ActivityPubFollowing)
            .filter(
                ActivityPubFollowing.actor_id == source_actor.id,
                ActivityPubFollowing.status.in_(tuple(PUBLIC_COUNT_STATUSES)),
            )
            .all()
        )
        items: List[Dict[str, Any]] = [
            {
                "relationship": self.serialize_relationship(item),
                "actor": self.build_actor_summary(item.followed_actor, viewer=viewer),
                "_sort_created_at": item.created_at,
                "_sort_id": item.id,
            }
            for item in local_rows
            if item.followed_actor
        ]
        items.extend(
            {
                "relationship": self.serialize_remote_relationship(
                    item,
                    notify_new_posts=bool(item.notify_new_posts),
                    source="activitypub",
                ),
                "actor": self.build_remote_actor_summary(actor_uri=item.target_uri, viewer=viewer),
                "_sort_created_at": item.created_at,
                "_sort_id": item.id,
            }
            for item in remote_rows
            if item.target_uri
        )
        items.sort(
            key=lambda item: (
                item.get("_sort_created_at") or datetime.min.replace(tzinfo=timezone.utc),
                item.get("_sort_id") or 0,
            ),
            reverse=True,
        )
        for item in items:
            item.pop("_sort_created_at", None)
            item.pop("_sort_id", None)
        return items

    def _get_config_ecosystem_id_for_actor(self, actor: ActivityPubActor) -> Optional[int]:
        if actor.actor_type == "ecosystem" and actor.actor_id is not None:
            return int(actor.actor_id)
        if actor.actor_type == "agent" and actor.actor_id is not None:
            agent = self.db.query(Agent).filter(Agent.id == int(actor.actor_id)).first()
            if agent and agent.ecosystem_id is not None:
                return int(agent.ecosystem_id)
        if actor.actor_type == "user" and actor.actor_id is not None:
            membership = (
                self.db.query(UserEcosystemMembership.ecosystem_id)
                .filter(UserEcosystemMembership.user_id == int(actor.actor_id))
                .order_by(UserEcosystemMembership.joined_at.asc(), UserEcosystemMembership.id.asc())
                .first()
            )
            if membership and membership.ecosystem_id is not None:
                return int(membership.ecosystem_id)
        return None

    def _normalize_local_actor_type(self, actor_type: str) -> str:
        normalized = (actor_type or "").strip().lower()
        if normalized not in LOCAL_ACTOR_TYPES:
            raise FollowGraphError(
                f"Unsupported actor type: {actor_type}",
                code="invalid_actor_type",
                status_code=400,
            )
        return normalized
