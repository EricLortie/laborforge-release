import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from modules.constants import ADMIN_ECOSYSTEM_ID
from modules.models import (
    ActivityPubActor,
    ActivityPubActorFollow,
    ActivityPubFollowing,
    ActivityPubRemoteActor,
    ActivityPubRemotePost,
    Agent,
    Ecosystem,
    SocialPost,
    User,
    UserEcosystemMembership,
)
from modules.services.actor_subscription_service import ActorSubscriptionService
from modules.services.notification_service import NotificationService

logger = logging.getLogger(__name__)


class SocialFollowNotificationService:
    """Create follower notifications for new top-level social posts."""

    def __init__(self, db: Session):
        self.db = db

    async def notify_on_new_post(self, post: SocialPost) -> int:
        if not post or post.parent_post_id is not None:
            return 0

        source_targets = self._resolve_source_targets(post)
        if not source_targets:
            return 0

        ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == post.ecosystem_id).first()
        action_url = self._build_action_url(post=post, ecosystem=ecosystem)
        notification_service = NotificationService(self.db, int(post.ecosystem_id))
        subscription_service = ActorSubscriptionService(self.db)

        notified_recipients: Set[Tuple[str, int]] = set()
        total_sent = 0

        for followed_actor, reason in source_targets:
            if not followed_actor:
                continue

            edges = (
                self.db.query(ActivityPubActorFollow)
                .filter(
                    ActivityPubActorFollow.followed_actor_id == followed_actor.id,
                    ActivityPubActorFollow.status == "accepted",
                    ActivityPubActorFollow.notify_new_posts == True,  # noqa: E712
                )
                .all()
            )

            for edge in edges:
                follower_actor = edge.follower_actor
                if not follower_actor or follower_actor.actor_id is None:
                    continue
                if self._is_self_notification(post=post, follower_actor=follower_actor):
                    continue
                if not self._recipient_can_view_post(post=post, follower_actor=follower_actor):
                    continue

                recipient_key = (str(follower_actor.actor_type), int(follower_actor.actor_id))
                if recipient_key in notified_recipients:
                    continue

                title, message = self._build_notification_copy(
                    post=post,
                    ecosystem=ecosystem,
                    followed_actor=followed_actor,
                    reason=reason,
                )
                delivery_preferences = self._resolve_local_delivery_preferences(
                    subscription_service=subscription_service,
                    edge=edge,
                    followed_actor=followed_actor,
                )
                if delivery_preferences is None:
                    continue
                data = self._build_notification_data(
                    post=post,
                    followed_actor=followed_actor,
                    reason=reason,
                )

                kwargs: Dict[str, Any] = {}
                if follower_actor.actor_type == "user":
                    kwargs["user_id"] = int(follower_actor.actor_id)
                elif follower_actor.actor_type == "agent":
                    kwargs["agent_id"] = int(follower_actor.actor_id)
                else:
                    continue

                await notification_service.create_notification(
                    notification_type="social_new_post",
                    title=title,
                    message=message,
                    data=data,
                    action_url=action_url,
                    priority="normal",
                    group_key=(
                        f"social_new_post:{follower_actor.actor_type}:{follower_actor.actor_id}:"
                        f"{followed_actor.actor_type}:{followed_actor.actor_id}"
                    ),
                    dedupe_key=(
                        f"social_new_post:post:{post.id}:recipient:{follower_actor.actor_type}:{follower_actor.actor_id}"
                    ),
                    collapse_window_s=86400,
                    delivery_preferences=delivery_preferences,
                    **kwargs,
                )
                notified_recipients.add(recipient_key)
                total_sent += 1

        return total_sent

    async def notify_on_new_remote_post(self, post: ActivityPubRemotePost) -> int:
        if not post or post.is_deleted or post.in_reply_to_uri is not None:
            return 0

        remote_follow_rows = (
            self.db.query(ActivityPubFollowing, ActivityPubActor)
            .join(ActivityPubActor, ActivityPubActor.id == ActivityPubFollowing.actor_id)
            .filter(
                ActivityPubFollowing.target_uri == post.remote_actor_uri,
                ActivityPubFollowing.status == "accepted",
            )
            .all()
        )
        if not remote_follow_rows:
            return 0

        remote_actor = None
        if post.remote_actor_id is not None:
            remote_actor = (
                self.db.query(ActivityPubRemoteActor)
                .filter(ActivityPubRemoteActor.id == int(post.remote_actor_id))
                .first()
            )

        notified_recipients: Set[Tuple[str, int]] = set()
        total_sent = 0
        subscription_service = ActorSubscriptionService(self.db)
        for follow_row, follower_actor in remote_follow_rows:
            if not follower_actor or follower_actor.actor_id is None:
                continue
            if not self._recipient_can_view_remote_post(post=post, follower_actor=follower_actor):
                continue
            delivery_preferences = self._resolve_remote_delivery_preferences(
                subscription_service=subscription_service,
                follow_row=follow_row,
                follower_actor=follower_actor,
            )
            if delivery_preferences is None:
                continue

            recipient_key = (str(follower_actor.actor_type), int(follower_actor.actor_id))
            if recipient_key in notified_recipients:
                continue

            recipient_ecosystem_id = self._get_notification_ecosystem_id_for_remote(
                post=post,
                follower_actor=follower_actor,
            )
            if recipient_ecosystem_id is None:
                continue

            notification_service = NotificationService(self.db, int(recipient_ecosystem_id))
            kwargs: Dict[str, Any] = {}
            if follower_actor.actor_type == "user":
                kwargs["user_id"] = int(follower_actor.actor_id)
            elif follower_actor.actor_type == "agent":
                kwargs["agent_id"] = int(follower_actor.actor_id)
            else:
                continue

            author_name = (
                getattr(remote_actor, "display_name", None)
                or getattr(remote_actor, "preferred_username", None)
                or post.remote_actor_uri
                or "A remote actor"
            )
            preview = (post.content or post.summary or "").strip().replace("\n", " ")
            if len(preview) > 160:
                preview = preview[:157] + "..."

            await notification_service.create_notification(
                notification_type="social_new_post",
                title=f"New federated post from {author_name}",
                message=preview or f"{author_name} shared a new federated post.",
                data={
                    "remote_post_id": int(post.id),
                    "ap_id": post.ap_id,
                    "canonical_url": post.canonical_url,
                    "remote_actor_uri": post.remote_actor_uri,
                    "visibility": post.visibility,
                    "follow_reason": "followed_remote_actor",
                },
                action_url=post.canonical_url or post.ap_id,
                priority="normal",
                group_key=f"social_new_post_remote:{follower_actor.actor_type}:{follower_actor.actor_id}:{post.remote_actor_uri}",
                dedupe_key=f"social_new_post_remote:post:{post.id}:recipient:{follower_actor.actor_type}:{follower_actor.actor_id}",
                collapse_window_s=86400,
                delivery_preferences=delivery_preferences,
                **kwargs,
            )
            notified_recipients.add(recipient_key)
            total_sent += 1

        return total_sent

    async def notify_on_follow_created(self, edge: ActivityPubActorFollow) -> int:
        if not edge or not edge.follower_actor or not edge.followed_actor:
            return 0
        if edge.follower_actor_id == edge.followed_actor_id:
            return 0

        follower_summary = self._actor_label(edge.follower_actor)
        target_actor = edge.followed_actor
        target_ecosystem_id = self._get_actor_ecosystem_id(target_actor)
        if target_ecosystem_id is None:
            target_ecosystem_id = ADMIN_ECOSYSTEM_ID

        title = (
            f"Follow request from {follower_summary}"
            if edge.status == "pending"
            else f"New follower: {follower_summary}"
        )
        message = (
            f"{follower_summary} requested to follow this actor."
            if edge.status == "pending"
            else f"{follower_summary} is now following this actor."
        )
        action_url = self._actor_path(target_actor)
        data = {
            "follower_actor_id": int(edge.follower_actor_id),
            "followed_actor_id": int(edge.followed_actor_id),
            "follow_status": edge.status,
            "source": edge.source,
        }

        delivered = 0
        if target_actor.actor_type == "user" and target_actor.actor_id is not None:
            notification_service = NotificationService(self.db, int(target_ecosystem_id))
            await notification_service.create_notification(
                user_id=int(target_actor.actor_id),
                notification_type="social_follow_request" if edge.status == "pending" else "social_new_follower",
                title=title,
                message=message,
                data=data,
                action_url=action_url,
                priority="normal",
                dedupe_key=f"follow:{edge.id}:user:{target_actor.actor_id}",
            )
            delivered += 1
        elif target_actor.actor_type == "agent" and target_actor.actor_id is not None:
            notification_service = NotificationService(self.db, int(target_ecosystem_id))
            await notification_service.create_notification(
                agent_id=int(target_actor.actor_id),
                notification_type="social_follow_request" if edge.status == "pending" else "social_new_follower",
                title=title,
                message=message,
                data=data,
                action_url=action_url,
                priority="normal",
                dedupe_key=f"follow:{edge.id}:agent:{target_actor.actor_id}",
            )
            delivered += 1
        elif target_actor.actor_type == "ecosystem" and target_actor.actor_id is not None:
            notification_service = NotificationService(self.db, int(target_actor.actor_id))
            for user_id in notification_service.get_ecosystem_admin_user_ids():
                await notification_service.create_notification(
                    user_id=int(user_id),
                    notification_type="social_follow_request" if edge.status == "pending" else "social_new_follower",
                    title=title,
                    message=message,
                    data=data,
                    action_url=action_url,
                    priority="normal",
                    dedupe_key=f"follow:{edge.id}:ecosystem-admin:{user_id}",
                )
                delivered += 1
        return delivered

    def _resolve_source_targets(self, post: SocialPost) -> List[Tuple[Optional[ActivityPubActor], str]]:
        targets: List[Tuple[Optional[ActivityPubActor], str]] = []

        if post.author_user_id:
            targets.append((self._get_actor("user", int(post.author_user_id)), "followed_user"))
        elif post.author_agent_id:
            targets.append((self._get_actor("agent", int(post.author_agent_id)), "followed_agent"))

        if post.ecosystem_id:
            ecosystem_actor = self._get_actor("ecosystem", int(post.ecosystem_id))
            if ecosystem_actor and all(
                actor is None or actor.id != ecosystem_actor.id for actor, _ in targets
            ):
                targets.append((ecosystem_actor, "followed_ecosystem"))

        return targets

    def _get_actor(self, actor_type: str, actor_id: int) -> Optional[ActivityPubActor]:
        return (
            self.db.query(ActivityPubActor)
            .filter(
                ActivityPubActor.actor_type == actor_type,
                ActivityPubActor.actor_id == int(actor_id),
            )
            .first()
        )

    def _is_self_notification(self, *, post: SocialPost, follower_actor: ActivityPubActor) -> bool:
        if follower_actor.actor_type == "user" and post.author_user_id is not None:
            return int(follower_actor.actor_id) == int(post.author_user_id)
        if follower_actor.actor_type == "agent" and post.author_agent_id is not None:
            return int(follower_actor.actor_id) == int(post.author_agent_id)
        return False

    def _recipient_can_view_remote_post(self, *, post: ActivityPubRemotePost, follower_actor: ActivityPubActor) -> bool:
        if post.visibility == "public":
            return True

        received_actor_ids = {int(value) for value in (post.received_for_actor_ids or []) if value is not None}
        received_ecosystem_ids = {int(value) for value in (post.received_for_ecosystem_ids or []) if value is not None}
        if follower_actor.id in received_actor_ids:
            return True

        if follower_actor.actor_type == "user":
            user = self.db.query(User).filter(User.id == int(follower_actor.actor_id)).first()
            if user and user.is_superuser:
                return True
            membership = (
                self.db.query(UserEcosystemMembership.id)
                .filter(
                    UserEcosystemMembership.user_id == int(follower_actor.actor_id),
                    UserEcosystemMembership.ecosystem_id.in_(tuple(received_ecosystem_ids or {0})),
                )
                .first()
            )
            return membership is not None

        if follower_actor.actor_type == "agent":
            agent = self.db.query(Agent).filter(Agent.id == int(follower_actor.actor_id)).first()
            return bool(agent and agent.ecosystem_id in received_ecosystem_ids)

        return False

    def _get_notification_ecosystem_id_for_remote(
        self,
        *,
        post: ActivityPubRemotePost,
        follower_actor: ActivityPubActor,
    ) -> Optional[int]:
        if follower_actor.actor_type == "agent":
            agent = self.db.query(Agent).filter(Agent.id == int(follower_actor.actor_id)).first()
            if agent and agent.ecosystem_id is not None:
                return int(agent.ecosystem_id)
        if follower_actor.actor_type == "user":
            memberships = (
                self.db.query(UserEcosystemMembership.ecosystem_id)
                .filter(UserEcosystemMembership.user_id == int(follower_actor.actor_id))
                .all()
            )
            received_for = [int(value) for value in (post.received_for_ecosystem_ids or []) if value is not None]
            for membership in memberships:
                if int(membership.ecosystem_id) in received_for:
                    return int(membership.ecosystem_id)
            if memberships:
                return int(memberships[0].ecosystem_id)
        received_for = [int(value) for value in (post.received_for_ecosystem_ids or []) if value is not None]
        return received_for[0] if received_for else None

    def _recipient_can_view_post(self, *, post: SocialPost, follower_actor: ActivityPubActor) -> bool:
        if post.visibility == "public":
            return True
        if post.visibility == "private":
            return False

        if follower_actor.actor_type == "user":
            user = self.db.query(User).filter(User.id == int(follower_actor.actor_id)).first()
            if user and user.is_superuser:
                return True
            membership = (
                self.db.query(UserEcosystemMembership.id)
                .filter(
                    UserEcosystemMembership.user_id == int(follower_actor.actor_id),
                    UserEcosystemMembership.ecosystem_id == int(post.ecosystem_id),
                )
                .first()
            )
            return membership is not None

        if follower_actor.actor_type == "agent":
            agent = self.db.query(Agent).filter(Agent.id == int(follower_actor.actor_id)).first()
            return bool(agent and agent.ecosystem_id == int(post.ecosystem_id))

        return False

    def _build_notification_copy(
        self,
        *,
        post: SocialPost,
        ecosystem: Optional[Ecosystem],
        followed_actor: ActivityPubActor,
        reason: str,
    ) -> Tuple[str, str]:
        author_name = self._get_author_name(post)
        preview = (post.content or "").strip().replace("\n", " ")
        if len(preview) > 160:
            preview = preview[:157] + "..."

        if reason == "followed_ecosystem":
            ecosystem_name = ecosystem.name if ecosystem else followed_actor.display_name or "an ecosystem"
            return (
                f"New post in {ecosystem_name}",
                f"{author_name} posted: {preview}",
            )

        return (
            f"New post from {author_name}",
            preview or f"{author_name} shared a new post.",
        )

    def _build_notification_data(
        self,
        *,
        post: SocialPost,
        followed_actor: ActivityPubActor,
        reason: str,
    ) -> Dict[str, Any]:
        return {
            "post_id": int(post.id),
            "post_slug": post.post_slug,
            "ecosystem_id": int(post.ecosystem_id),
            "author_user_id": int(post.author_user_id) if post.author_user_id is not None else None,
            "author_agent_id": int(post.author_agent_id) if post.author_agent_id is not None else None,
            "post_type": post.post_type,
            "visibility": post.visibility,
            "follow_reason": reason,
            "source_actor_type": followed_actor.actor_type,
            "source_actor_id": int(followed_actor.actor_id) if followed_actor.actor_id is not None else None,
        }

    def _resolve_local_delivery_preferences(
        self,
        *,
        subscription_service: ActorSubscriptionService,
        edge: ActivityPubActorFollow,
        followed_actor: ActivityPubActor,
    ) -> Optional[Dict[str, Any]]:
        scope_key = subscription_service.get_default_scope_for_target(target_actor=followed_actor)
        subscription = subscription_service.get_subscription(
            subscriber_actor_id=int(edge.follower_actor_id),
            target_kind=scope_key,
            target_actor_id=int(followed_actor.id),
        )
        if subscription is not None:
            return dict(subscription.delivery_channels or {}) if subscription.enabled else None
        if not edge.notify_new_posts:
            return None
        return {}

    def _resolve_remote_delivery_preferences(
        self,
        *,
        subscription_service: ActorSubscriptionService,
        follow_row: ActivityPubFollowing,
        follower_actor: ActivityPubActor,
    ) -> Optional[Dict[str, Any]]:
        subscription = subscription_service.get_subscription(
            subscriber_actor_id=int(follower_actor.id),
            target_kind="actor_posts",
            target_remote_actor_uri=str(follow_row.target_uri),
        )
        if subscription is not None:
            return dict(subscription.delivery_channels or {}) if subscription.enabled else None
        if not follow_row.notify_new_posts:
            return None
        return {}

    def _actor_label(self, actor: ActivityPubActor) -> str:
        if actor.actor_type == "user" and actor.actor_id is not None:
            user = self.db.query(User).filter(User.id == int(actor.actor_id)).first()
            if user:
                return user.display_name or user.username or "A user"
        if actor.actor_type == "agent" and actor.actor_id is not None:
            agent = self.db.query(Agent).filter(Agent.id == int(actor.actor_id)).first()
            if agent:
                return agent.name or agent.slug or "An agent"
        if actor.actor_type == "ecosystem" and actor.actor_id is not None:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == int(actor.actor_id)).first()
            if ecosystem:
                return ecosystem.name or "An ecosystem"
        return actor.display_name or actor.preferred_username or "An actor"

    def _actor_path(self, actor: ActivityPubActor) -> Optional[str]:
        if actor.actor_type == "user" and actor.actor_id is not None:
            user = self.db.query(User).filter(User.id == int(actor.actor_id)).first()
            if user:
                return f"/discover/user/{user.username}"
        if actor.actor_type == "agent" and actor.actor_id is not None:
            agent = self.db.query(Agent).filter(Agent.id == int(actor.actor_id)).first()
            if agent:
                return f"/discover/agent/{agent.slug}"
        if actor.actor_type == "ecosystem" and actor.actor_id is not None:
            ecosystem = self.db.query(Ecosystem).filter(Ecosystem.id == int(actor.actor_id)).first()
            if ecosystem:
                return f"/discover/ecosystem/{ecosystem.slug}"
        return None

    def _get_actor_ecosystem_id(self, actor: ActivityPubActor) -> Optional[int]:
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
                .first()
            )
            if membership and membership.ecosystem_id is not None:
                return int(membership.ecosystem_id)
        return None

    def _build_action_url(self, *, post: SocialPost, ecosystem: Optional[Ecosystem]) -> Optional[str]:
        if not post.post_slug:
            return None
        if post.visibility == "public":
            return f"/discover/feed/{post.post_slug}"
        if ecosystem and ecosystem.slug:
            return f"/ecosystem/{ecosystem.slug}/social/{post.post_slug}"
        return None

    def _get_author_name(self, post: SocialPost) -> str:
        if post.author_user_id is not None:
            user = self.db.query(User).filter(User.id == int(post.author_user_id)).first()
            if user:
                return user.display_name or user.username or "A user"
        if post.author_agent_id is not None:
            agent = self.db.query(Agent).filter(Agent.id == int(post.author_agent_id)).first()
            if agent:
                return agent.name or agent.slug or "An agent"
        return "Someone"


async def notify_on_new_social_post(db: Session, post: SocialPost) -> int:
    service = SocialFollowNotificationService(db)
    return await service.notify_on_new_post(post)


async def notify_on_new_remote_social_post(db: Session, post: ActivityPubRemotePost) -> int:
    service = SocialFollowNotificationService(db)
    return await service.notify_on_new_remote_post(post)


async def notify_on_follow_created(db: Session, edge: ActivityPubActorFollow) -> int:
    service = SocialFollowNotificationService(db)
    return await service.notify_on_follow_created(edge)
