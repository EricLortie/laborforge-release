"""
ActivityPub Inbox Processor

Processes incoming ActivityPub activities from remote servers.
Handles Follow, Undo, Like, Announce, Create, Update, Delete activities.

Integrates with LaborForge models:
- Follow → ActivityPubFollower
- Like → Reaction
- Announce → SocialPost share tracking
- Create(Note) → Comment on existing posts or notification
"""

import logging
import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from modules.models import (
    ActivityPubActor,
    ActivityPubActorFollow,
    ActivityPubFollower,
    ActivityPubInbox,
    ActivityPubRemoteActor,
    Agent,
    Notification,
    Reaction,
    SocialPost,
    Comment,
)
from modules.services.federated_post_cache_service import FederatedPostCacheService
from modules.services.social_follow_notification_service import notify_on_new_remote_social_post

from .activities import ActivityService
from .constants import ActivityType
from .delivery import DeliveryService

logger = logging.getLogger(__name__)


class InboxProcessor:
    """Processes incoming ActivityPub activities."""

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        """Initialize inbox processor.

        Args:
            db: Database session.
            domain: Instance domain.
        """
        self.db = db
        self.domain = domain
        self.activity_service = ActivityService(db, domain)
        self.delivery_service = DeliveryService(db, domain)
        self.federated_post_cache = FederatedPostCacheService(db)

    async def process_activity(self, inbox_entry: ActivityPubInbox) -> None:
        """Route activity to appropriate handler.

        Args:
            inbox_entry: The inbox entry to process.
        """
        activity = inbox_entry.activity_json
        activity_type = activity.get("type", "").lower()

        # Get recipient actor
        recipient = (
            self.db.query(ActivityPubActor)
            .filter(ActivityPubActor.id == inbox_entry.recipient_actor_id)
            .first()
        )

        if not recipient:
            inbox_entry.status = "failed"
            inbox_entry.error_message = "Recipient actor not found"
            self.db.commit()
            return

        try:
            handler = getattr(self, f"handle_{activity_type}", None)
            if handler:
                await handler(activity, recipient, inbox_entry)
                inbox_entry.status = "processed"
                inbox_entry.processed_at = datetime.now(timezone.utc)
            else:
                logger.info(f"No handler for activity type: {activity_type}")
                inbox_entry.status = "processed"  # Mark as processed even if unhandled
                inbox_entry.processed_at = datetime.now(timezone.utc)

            self.db.commit()

            # Emit analytics event
            await self._emit_activity_metric(activity_type, inbox_entry.sender_actor_uri)

        except Exception as e:
            logger.exception(f"Error processing {activity_type} activity")
            inbox_entry.status = "failed"
            inbox_entry.error_message = str(e)[:500]
            self.db.commit()
            raise

    async def handle_follow(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Follow request.

        Auto-accepts follows by default. Creates follower record and sends Accept.

        Args:
            activity: The Follow activity.
            recipient: The actor being followed.
            inbox_entry: The inbox entry.
        """
        follower_uri = activity.get("actor")
        if isinstance(follower_uri, dict):
            follower_uri = follower_uri.get("id")

        if not follower_uri:
            raise ValueError("Follow activity missing actor")

        # Check for existing follower
        existing = (
            self.db.query(ActivityPubFollower)
            .filter(
                ActivityPubFollower.actor_id == recipient.id,
                ActivityPubFollower.follower_uri == follower_uri,
            )
            .first()
        )

        if existing:
            logger.info(f"Follower {follower_uri} already exists for {recipient.ap_id}")
            return

        # Fetch/cache remote actor info
        remote_actor = await self._ensure_remote_actor(follower_uri)

        inbox_url = remote_actor.inbox_url if remote_actor else None
        shared_inbox_url = remote_actor.shared_inbox_url if remote_actor else None

        if not inbox_url:
            inbox_url = await self.delivery_service._fetch_actor_inbox(follower_uri)

        if not inbox_url:
            raise ValueError(f"Could not determine inbox for follower {follower_uri}")

        follow_status = "pending" if recipient.manually_approves_followers else "accepted"

        # Create follower record
        follower = ActivityPubFollower(
            actor_id=recipient.id,
            follower_uri=follower_uri,
            follower_inbox_uri=inbox_url,
            follower_shared_inbox_uri=shared_inbox_url,
            status=follow_status,
            follow_activity_id=activity.get("id"),
            accepted_at=datetime.now(timezone.utc) if follow_status == "accepted" else None,
        )
        self.db.add(follower)
        self.db.commit()

        logger.info(
            f"{'Queued' if follow_status == 'pending' else 'Accepted'} follow from {follower_uri} to {recipient.ap_id}",
            extra={
                "follower_uri": follower_uri,
                "recipient_ap_id": recipient.ap_id,
                "category": "activitypub_follow",
            }
        )

        if follow_status == "accepted":
            # Send Accept activity
            accept_activity = await self.activity_service.create_accept_activity(
                actor=recipient,
                follow_activity=activity,
            )

            # Queue delivery to follower's inbox
            outbox = self.activity_service.get_outbox_activity(accept_activity["id"])
            if outbox:
                await self.delivery_service.queue_delivery(
                    outbox_entry=outbox,
                    actor=recipient,
                    recipients=[follower_uri],
                )

    async def handle_undo(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Undo activity (unfollow, unlike, etc.).

        Args:
            activity: The Undo activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        undone_object = activity.get("object")
        if not undone_object:
            raise ValueError("Undo activity missing object")

        # Object can be a dict or URI string
        if isinstance(undone_object, str):
            undone_type = None
            undone_id = undone_object
        else:
            undone_type = undone_object.get("type", "").lower()
            undone_id = undone_object.get("id")

        actor_uri = activity.get("actor")
        if isinstance(actor_uri, dict):
            actor_uri = actor_uri.get("id")

        if undone_type == "follow" or (undone_id and "follow" in str(undone_id).lower()):
            await self._handle_undo_follow(actor_uri, recipient)
        elif undone_type == "like":
            await self._handle_undo_like(actor_uri, undone_object, recipient)
        elif undone_type == "announce":
            await self._handle_undo_announce(actor_uri, undone_object, recipient)
        else:
            logger.info(f"Unhandled Undo type: {undone_type}")

    async def _handle_undo_follow(
        self,
        follower_uri: str,
        recipient: ActivityPubActor,
    ) -> None:
        """Remove follower record.

        Args:
            follower_uri: The unfollowing actor's URI.
            recipient: The actor being unfollowed.
        """
        deleted = (
            self.db.query(ActivityPubFollower)
            .filter(
                ActivityPubFollower.actor_id == recipient.id,
                ActivityPubFollower.follower_uri == follower_uri,
            )
            .delete()
        )

        if deleted:
            self.db.commit()
            logger.info(
                f"Removed follower {follower_uri} from {recipient.ap_id}",
                extra={"category": "activitypub_unfollow"}
            )
        else:
            logger.warning(f"Follower {follower_uri} not found for {recipient.ap_id}")

    async def _handle_undo_like(
        self,
        actor_uri: str,
        like_object: dict,
        recipient: ActivityPubActor,
    ) -> None:
        """Remove like/reaction.

        Args:
            actor_uri: The actor removing their like.
            like_object: The Like activity being undone.
            recipient: The recipient actor.
        """
        # Get the object that was liked
        liked_uri = like_object.get("object") if isinstance(like_object, dict) else None
        if not liked_uri:
            return

        # Find the post by AP ID
        post = self.db.query(SocialPost).filter(SocialPost.ap_id == liked_uri).first()
        if not post:
            return

        # Find and remove the reaction
        # We track remote likes by storing actor_uri in a metadata field
        # For now, we look for reactions without a local author
        deleted = (
            self.db.query(Reaction)
            .filter(
                Reaction.subject_type == "social_post",
                Reaction.subject_id == post.id,
                Reaction.author_user_id == None,
                Reaction.author_agent_id == None,
            )
            .delete()
        )

        if deleted:
            # Update reaction counts
            if post.reaction_counts and "appreciate" in post.reaction_counts:
                post.reaction_counts["appreciate"] = max(0, post.reaction_counts.get("appreciate", 0) - 1)
            self.db.commit()
            logger.info(f"Removed remote like from {actor_uri} on post {post.id}")

    async def _handle_undo_announce(
        self,
        actor_uri: str,
        announce_object: dict,
        recipient: ActivityPubActor,
    ) -> None:
        """Handle undo of announce/boost.

        Args:
            actor_uri: The actor removing their boost.
            announce_object: The Announce activity being undone.
            recipient: The recipient actor.
        """
        # Track boost removal - decrement share count
        announced_uri = announce_object.get("object") if isinstance(announce_object, dict) else None
        if not announced_uri:
            return

        post = self.db.query(SocialPost).filter(SocialPost.ap_id == announced_uri).first()
        if post and post.share_count:
            post.share_count = max(0, post.share_count - 1)
            self.db.commit()
            logger.info(f"Decremented share count for post {post.id}")

    async def handle_like(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Like activity.

        Creates corresponding Reaction in LaborForge.

        Args:
            activity: The Like activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        actor_uri = activity.get("actor")
        if isinstance(actor_uri, dict):
            actor_uri = actor_uri.get("id")

        object_uri = activity.get("object")
        if isinstance(object_uri, dict):
            object_uri = object_uri.get("id")

        if not object_uri:
            logger.warning("Like activity missing object")
            return

        # Find the post being liked
        post = self.db.query(SocialPost).filter(SocialPost.ap_id == object_uri).first()
        if not post:
            logger.info(f"Post not found for like: {object_uri}")
            return

        # Check for duplicate reaction
        existing = (
            self.db.query(Reaction)
            .filter(
                Reaction.subject_type == "social_post",
                Reaction.subject_id == post.id,
                Reaction.remote_actor_uri == actor_uri,
            )
            .first()
        )

        if existing:
            logger.debug(f"Duplicate like from {actor_uri} on post {post.id}")
            return

        # Create reaction
        reaction = Reaction(
            ecosystem_id=post.ecosystem_id,
            subject_type="social_post",
            subject_id=post.id,
            reaction_type="appreciate",  # Map Like to appreciate
            remote_actor_uri=actor_uri,  # Track remote actor
        )
        self.db.add(reaction)

        # Update reaction counts
        if not post.reaction_counts:
            post.reaction_counts = {}
        post.reaction_counts["appreciate"] = post.reaction_counts.get("appreciate", 0) + 1

        self.db.commit()

        logger.info(
            f"Created reaction from {actor_uri} on post {post.id}",
            extra={
                "post_id": post.id,
                "actor_uri": actor_uri,
                "category": "activitypub_like",
            }
        )

    async def handle_announce(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Announce (boost/share) activity.

        Args:
            activity: The Announce activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        actor_uri = activity.get("actor")
        if isinstance(actor_uri, dict):
            actor_uri = actor_uri.get("id")

        object_uri = activity.get("object")
        if isinstance(object_uri, dict):
            object_uri = object_uri.get("id")

        if not object_uri:
            return

        cached_post = self.federated_post_cache.upsert_from_announce(activity, recipient=recipient)
        if cached_post:
            await notify_on_new_remote_social_post(self.db, cached_post)

        # Find the post being boosted
        post = self.db.query(SocialPost).filter(SocialPost.ap_id == object_uri).first()
        if not post:
            if cached_post:
                logger.info(
                    f"Cached remote Announce for {object_uri}",
                    extra={"category": "activitypub_announce"},
                )
            else:
                logger.info(f"Post not found for announce: {object_uri}")
            return

        # Increment share count
        if post.share_count is None:
            post.share_count = 0
        post.share_count += 1
        self.db.commit()

        logger.info(
            f"Received Announce from {actor_uri} on post {post.id}",
            extra={
                "post_id": post.id,
                "actor_uri": actor_uri,
                "category": "activitypub_announce",
            }
        )

    async def handle_create(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Create activity (replies, mentions).

        Args:
            activity: The Create activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        actor_uri = activity.get("actor")
        if isinstance(actor_uri, dict):
            actor_uri = actor_uri.get("id")

        created_object = activity.get("object", {})
        if not isinstance(created_object, dict):
            return

        cached_post = self.federated_post_cache.upsert_from_create(activity, recipient=recipient)
        if cached_post:
            await notify_on_new_remote_social_post(self.db, cached_post)

        object_type = created_object.get("type", "").lower()
        in_reply_to = created_object.get("inReplyTo")
        content = created_object.get("content", "")

        # Handle replies to our posts
        if in_reply_to:
            post = self.db.query(SocialPost).filter(SocialPost.ap_id == in_reply_to).first()
            if post:
                await self._create_comment_from_activity(
                    post=post,
                    activity=activity,
                    content=content,
                    actor_uri=actor_uri,
                )
                return

        # Handle mentions
        mentions = self._extract_mentions(created_object)
        if recipient.ap_id in mentions:
            logger.info(
                f"Received mention from {actor_uri}",
                extra={
                    "actor_uri": actor_uri,
                    "object_type": object_type,
                    "category": "activitypub_mention",
                }
            )
            # Create notification for mention if recipient is an agent
            if recipient.actor_type == "agent" and recipient.actor_id:
                agent = self.db.query(Agent).filter(Agent.id == recipient.actor_id).first()
                if agent:
                    # Get remote actor display name for notification
                    remote_actor = await self._ensure_remote_actor(actor_uri)
                    sender_name = remote_actor.display_name if remote_actor else actor_uri

                    notification = Notification(
                        agent_id=agent.id,
                        ecosystem_id=agent.ecosystem_id,
                        type="activitypub_mention",
                        category="federation",
                        priority="normal",
                        title=f"Mentioned by {sender_name}",
                        message=f"You were mentioned in a federated post from {sender_name}",
                        data={
                            "actor_uri": actor_uri,
                            "object_type": object_type,
                            "object_id": created_object.get("id"),
                            "content_preview": content[:200] if content else None,
                        },
                        action_url=created_object.get("id"),
                        group_key=f"ap_mention:{agent.id}",
                    )
                    self.db.add(notification)
                    self.db.commit()
                    logger.info(f"Created mention notification for agent {agent.id}")

        logger.info(
            f"Received Create({object_type}) from {actor_uri}",
            extra={"category": "activitypub_create"}
        )

    async def _create_comment_from_activity(
        self,
        post: SocialPost,
        activity: dict,
        content: str,
        actor_uri: str,
    ) -> None:
        """Create a comment from an incoming activity.

        Args:
            post: The post being replied to.
            activity: The full activity.
            content: The comment content (HTML).
            actor_uri: The remote actor URI.
        """
        # Strip HTML tags for plain text storage
        plain_content = self._strip_html(content)

        # Get remote actor info
        remote_actor = await self._ensure_remote_actor(actor_uri)
        author_name = remote_actor.display_name if remote_actor else actor_uri

        comment = Comment(
            subject_type="social_post",
            subject_id=post.id,
            subject_ecosystem_id=post.ecosystem_id,
            author_ecosystem_id=None,
            text=plain_content,
            remote_actor_uri=actor_uri,
            remote_actor_name=author_name,
            ap_id=activity.get("object", {}).get("id"),
            comment_metadata={
                "source": "activitypub",
                "activity_id": activity.get("id"),
            },
        )
        self.db.add(comment)

        # Update comment count
        post.comment_count = (post.comment_count or 0) + 1

        self.db.commit()

        logger.info(
            f"Created comment from {actor_uri} on post {post.id}",
            extra={
                "post_id": post.id,
                "actor_uri": actor_uri,
                "category": "activitypub_reply",
            }
        )

    async def handle_update(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Update activity (edited posts, profile updates).

        Args:
            activity: The Update activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        updated_object = activity.get("object", {})
        if not isinstance(updated_object, dict):
            return

        object_type = updated_object.get("type", "").lower()
        object_id = updated_object.get("id")

        # Handle remote actor profile updates
        if object_type in ("person", "service", "group", "application"):
            await self._update_remote_actor(object_id, updated_object)
            return

        cached_post = self.federated_post_cache.apply_update(activity)
        if cached_post:
            logger.info(
                f"Updated cached remote post: {cached_post.ap_id}",
                extra={"category": "activitypub_update"},
            )
            return

        logger.info(
            f"Received Update({object_type}) for {object_id}",
            extra={"category": "activitypub_update"}
        )

    async def _update_remote_actor(self, actor_uri: str, actor_data: dict) -> None:
        """Update cached remote actor data.

        Args:
            actor_uri: The actor URI.
            actor_data: Updated actor profile data.
        """
        remote_actor = (
            self.db.query(ActivityPubRemoteActor)
            .filter(ActivityPubRemoteActor.actor_uri == actor_uri)
            .first()
        )

        if remote_actor:
            remote_actor.display_name = actor_data.get("name")
            remote_actor.summary = actor_data.get("summary")

            icon = actor_data.get("icon")
            if isinstance(icon, dict):
                remote_actor.avatar_url = icon.get("url")

            remote_actor.updated_at = datetime.now(timezone.utc)
            self.db.commit()
            logger.info(f"Updated remote actor profile: {actor_uri}")

    async def handle_delete(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Delete activity.

        Args:
            activity: The Delete activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        deleted_object = activity.get("object")
        if isinstance(deleted_object, dict):
            object_id = deleted_object.get("id")
        else:
            object_id = deleted_object

        if not object_id:
            return

        # Delete any comments from this remote object
        deleted_comments = (
            self.db.query(Comment)
            .filter(Comment.ap_id == object_id)
            .delete()
        )

        if deleted_comments:
            self.db.commit()
            logger.info(f"Deleted remote comment: {object_id}")

        cached_post = self.federated_post_cache.apply_delete(activity)
        if cached_post:
            logger.info(f"Marked cached remote post deleted: {object_id}")

        logger.info(
            f"Received Delete for {object_id}",
            extra={"category": "activitypub_delete"}
        )

    async def handle_accept(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Accept activity (follow accepted).

        Args:
            activity: The Accept activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        accepted_object = activity.get("object", {})

        # Handle Accept(Follow)
        if isinstance(accepted_object, dict) and accepted_object.get("type") == "Follow":
            from modules.models import ActivityPubFollowing

            target_uri = accepted_object.get("object")
            if isinstance(target_uri, dict):
                target_uri = target_uri.get("id")

            if target_uri:
                # Update our following record to accepted
                following = (
                    self.db.query(ActivityPubFollowing)
                    .filter(
                        ActivityPubFollowing.actor_id == recipient.id,
                        ActivityPubFollowing.target_uri == target_uri,
                    )
                    .first()
                )

                if following:
                    following.status = "accepted"
                    following.accepted_at = datetime.now(timezone.utc)
                    self.db.commit()
                    logger.info(f"Follow accepted: {recipient.ap_id} -> {target_uri}")

    async def handle_reject(
        self,
        activity: dict,
        recipient: ActivityPubActor,
        inbox_entry: ActivityPubInbox,
    ) -> None:
        """Process Reject activity (follow rejected).

        Args:
            activity: The Reject activity.
            recipient: The recipient actor.
            inbox_entry: The inbox entry.
        """
        rejected_object = activity.get("object", {})

        # Handle Reject(Follow)
        if isinstance(rejected_object, dict) and rejected_object.get("type") == "Follow":
            from modules.models import ActivityPubFollowing

            target_uri = rejected_object.get("object")
            if isinstance(target_uri, dict):
                target_uri = target_uri.get("id")

            if target_uri:
                # Update our following record to rejected
                following = (
                    self.db.query(ActivityPubFollowing)
                    .filter(
                        ActivityPubFollowing.actor_id == recipient.id,
                        ActivityPubFollowing.target_uri == target_uri,
                    )
                    .first()
                )

                if following:
                    following.status = "rejected"
                    self.db.commit()
                    logger.info(f"Follow rejected: {recipient.ap_id} -> {target_uri}")

    async def _ensure_remote_actor(self, actor_uri: str) -> Optional[ActivityPubRemoteActor]:
        """Ensure remote actor is cached.

        Args:
            actor_uri: The actor URI.

        Returns:
            Cached remote actor or None.
        """
        remote_actor = (
            self.db.query(ActivityPubRemoteActor)
            .filter(ActivityPubRemoteActor.actor_uri == actor_uri)
            .first()
        )

        if not remote_actor:
            # Fetch and cache
            await self.delivery_service._fetch_actor_inbox(actor_uri)
            remote_actor = (
                self.db.query(ActivityPubRemoteActor)
                .filter(ActivityPubRemoteActor.actor_uri == actor_uri)
                .first()
            )

        return remote_actor

    def _extract_mentions(self, obj: dict) -> list[str]:
        """Extract mention URIs from an object.

        Args:
            obj: ActivityStreams object.

        Returns:
            List of mentioned actor URIs.
        """
        mentions = []
        tags = obj.get("tag", [])

        for tag in tags:
            if isinstance(tag, dict) and tag.get("type") == "Mention":
                href = tag.get("href")
                if href:
                    mentions.append(href)

        return mentions

    def _strip_html(self, html: str) -> str:
        """Strip HTML tags from content.

        Args:
            html: HTML content.

        Returns:
            Plain text content.
        """
        if not html:
            return ""

        # Simple HTML tag stripping
        clean = re.sub(r'<[^>]+>', '', html)
        # Decode common entities
        clean = clean.replace("&nbsp;", " ")
        clean = clean.replace("&amp;", "&")
        clean = clean.replace("&lt;", "<")
        clean = clean.replace("&gt;", ">")
        clean = clean.replace("&quot;", '"')
        clean = clean.replace("&#39;", "'")

        return clean.strip()

    async def _emit_activity_metric(self, activity_type: str, sender_uri: str) -> None:
        """Emit analytics metric for processed activity.

        Args:
            activity_type: Type of activity processed.
            sender_uri: Sender actor URI.
        """
        try:
            from modules.analytics_collector import emit_event

            parsed = urlparse(sender_uri)
            sender_instance = parsed.netloc

            emit_event(
                event_type="activitypub_activity_received",
                metadata={
                    "activity_type": activity_type,
                    "sender_instance": sender_instance,
                }
            )
        except Exception as e:
            logger.debug(f"Failed to emit analytics: {e}")
