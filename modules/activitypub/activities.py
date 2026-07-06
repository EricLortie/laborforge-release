"""
ActivityPub Activity Service

Creates and manages ActivityPub activities for federation.
Handles conversion of LaborForge content to ActivityStreams activities.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from modules.models import (
    ActivityPubActor,
    ActivityPubOutbox,
    Agent,
    Reaction,
    SocialPost,
    Summary,
)

from .constants import (
    ACTIVITY_CONTEXT,
    AS_PUBLIC,
    ActivityType,
    ObjectType,
    Visibility,
)
from .serializers import ContentSerializer

logger = logging.getLogger(__name__)


class ActivityService:
    """Creates and processes ActivityPub activities."""

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        """Initialize activity service.

        Args:
            db: Database session.
            domain: Instance domain for generating IDs.
        """
        self.db = db
        self.domain = domain
        self.content_serializer = ContentSerializer(db, domain)

    def _generate_activity_id(self, activity_type: str) -> str:
        """Generate unique activity ID.

        Args:
            activity_type: Type of activity (e.g., 'Create', 'Like').

        Returns:
            Unique URI for the activity.
        """
        unique_id = uuid.uuid4().hex[:12]
        return f"https://{self.domain}/ap/activities/{activity_type.lower()}-{unique_id}"

    def _get_visibility_recipients(
        self, visibility: str, actor: ActivityPubActor
    ) -> tuple[list[str], list[str]]:
        """Get to/cc recipients based on visibility.

        Args:
            visibility: Visibility level (public, unlisted, followers, direct).
            actor: The actor sending the activity.

        Returns:
            Tuple of (to list, cc list).
        """
        followers_url = actor.followers_url or f"{actor.ap_id}/followers"

        if visibility == Visibility.PUBLIC:
            return [AS_PUBLIC], [followers_url]
        elif visibility == Visibility.UNLISTED:
            return [followers_url], [AS_PUBLIC]
        elif visibility == Visibility.FOLLOWERS:
            return [followers_url], []
        else:  # direct
            return [], []

    async def create_note_activity(
        self,
        post: SocialPost,
        actor: ActivityPubActor,
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Convert SocialPost to Create(Note) activity.

        Args:
            post: The social post to publish.
            actor: The actor publishing the post.
            visibility: Post visibility level.

        Returns:
            ActivityStreams Create activity dict.
        """
        # Serialize post to Note
        note = self.content_serializer.serialize_social_post(post, visibility)

        # Get recipients
        to, cc = self._get_visibility_recipients(visibility, actor)

        activity_id = self._generate_activity_id("create")

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.CREATE,
            "actor": actor.ap_id,
            "published": datetime.now(timezone.utc).isoformat(),
            "to": to,
            "cc": cc,
            "object": note,
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.CREATE,
            activity_json=activity,
            source_type="social_post",
            source_id=post.id,
            visibility=visibility,
        )

        # Update post with AP metadata
        post.ap_id = note["id"]
        post.ap_published = True
        post.ap_published_at = datetime.now(timezone.utc)
        post.ap_url = note.get("url")
        self.db.commit()

        logger.info(f"Created Note activity {activity_id} for post {post.id}")
        return activity

    async def create_article_activity(
        self,
        summary: Summary,
        actor: ActivityPubActor,
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Convert Summary to Create(Article) activity.

        Args:
            summary: The summary to publish.
            actor: The actor publishing the summary.
            visibility: Summary visibility level.

        Returns:
            ActivityStreams Create activity dict.
        """
        # Serialize summary to Article
        article = self.content_serializer.serialize_summary(summary, visibility)

        # Get recipients
        to, cc = self._get_visibility_recipients(visibility, actor)

        activity_id = self._generate_activity_id("create")

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.CREATE,
            "actor": actor.ap_id,
            "published": datetime.now(timezone.utc).isoformat(),
            "to": to,
            "cc": cc,
            "object": article,
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.CREATE,
            activity_json=activity,
            source_type="summary",
            source_id=summary.id,
            visibility=visibility,
        )

        # Update summary with AP metadata
        summary.ap_id = article["id"]
        summary.ap_published = True
        summary.ap_published_at = datetime.now(timezone.utc)
        self.db.commit()

        logger.info(f"Created Article activity {activity_id} for summary {summary.id}")
        return activity

    async def create_like_activity(
        self,
        actor: ActivityPubActor,
        target_uri: str,
        reaction: Optional[Reaction] = None,
    ) -> dict:
        """Create Like activity for a reaction.

        Args:
            actor: The actor sending the like.
            target_uri: The URI of the object being liked.
            reaction: Optional reaction object for tracking.

        Returns:
            ActivityStreams Like activity dict.
        """
        activity_id = self._generate_activity_id("like")

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.LIKE,
            "actor": actor.ap_id,
            "object": target_uri,
            "published": datetime.now(timezone.utc).isoformat(),
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.LIKE,
            activity_json=activity,
            source_type="reaction" if reaction else None,
            source_id=reaction.id if reaction else None,
        )

        logger.info(f"Created Like activity {activity_id} for {target_uri}")
        return activity

    async def create_follow_activity(
        self,
        actor: ActivityPubActor,
        target_uri: str,
    ) -> dict:
        """Create Follow activity.

        Args:
            actor: The actor requesting to follow.
            target_uri: The URI of the actor to follow.

        Returns:
            ActivityStreams Follow activity dict.
        """
        activity_id = self._generate_activity_id("follow")

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.FOLLOW,
            "actor": actor.ap_id,
            "object": target_uri,
            "published": datetime.now(timezone.utc).isoformat(),
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.FOLLOW,
            activity_json=activity,
        )

        logger.info(f"Created Follow activity {activity_id} for {target_uri}")
        return activity

    async def create_accept_activity(
        self,
        actor: ActivityPubActor,
        follow_activity: dict,
    ) -> dict:
        """Create Accept(Follow) activity.

        Args:
            actor: The actor accepting the follow.
            follow_activity: The original Follow activity being accepted.

        Returns:
            ActivityStreams Accept activity dict.
        """
        activity_id = self._generate_activity_id("accept")

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.ACCEPT,
            "actor": actor.ap_id,
            "object": follow_activity,
            "published": datetime.now(timezone.utc).isoformat(),
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.ACCEPT,
            activity_json=activity,
        )

        logger.info(f"Created Accept activity {activity_id}")
        return activity

    async def create_reject_activity(
        self,
        actor: ActivityPubActor,
        follow_activity: dict,
    ) -> dict:
        """Create Reject(Follow) activity.

        Args:
            actor: The actor rejecting the follow.
            follow_activity: The original Follow activity being rejected.

        Returns:
            ActivityStreams Reject activity dict.
        """
        activity_id = self._generate_activity_id("reject")

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.REJECT,
            "actor": actor.ap_id,
            "object": follow_activity,
            "published": datetime.now(timezone.utc).isoformat(),
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.REJECT,
            activity_json=activity,
        )

        logger.info(f"Created Reject activity {activity_id}")
        return activity

    async def create_undo_activity(
        self,
        actor: ActivityPubActor,
        original_activity: dict,
    ) -> dict:
        """Create Undo activity to reverse a previous activity.

        Args:
            actor: The actor undoing the activity.
            original_activity: The activity being undone.

        Returns:
            ActivityStreams Undo activity dict.
        """
        activity_id = self._generate_activity_id("undo")

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.UNDO,
            "actor": actor.ap_id,
            "object": original_activity,
            "published": datetime.now(timezone.utc).isoformat(),
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.UNDO,
            activity_json=activity,
        )

        logger.info(f"Created Undo activity {activity_id}")
        return activity

    async def create_delete_activity(
        self,
        actor: ActivityPubActor,
        object_uri: str,
        original_type: Optional[str] = None,
    ) -> dict:
        """Create Delete activity for removed content.

        Args:
            actor: The actor deleting the content.
            object_uri: The URI of the deleted object.
            original_type: The original type of the deleted object.

        Returns:
            ActivityStreams Delete activity dict.
        """
        activity_id = self._generate_activity_id("delete")

        # Create Tombstone object
        tombstone = {
            "type": ObjectType.TOMBSTONE,
            "id": object_uri,
        }
        if original_type:
            tombstone["formerType"] = original_type

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.DELETE,
            "actor": actor.ap_id,
            "object": tombstone,
            "published": datetime.now(timezone.utc).isoformat(),
            "to": [AS_PUBLIC],
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.DELETE,
            activity_json=activity,
        )

        logger.info(f"Created Delete activity {activity_id} for {object_uri}")
        return activity

    async def create_announce_activity(
        self,
        actor: ActivityPubActor,
        object_uri: str,
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Create Announce (boost/share) activity.

        Args:
            actor: The actor announcing/boosting.
            object_uri: The URI of the object being shared.
            visibility: Visibility level.

        Returns:
            ActivityStreams Announce activity dict.
        """
        activity_id = self._generate_activity_id("announce")

        to, cc = self._get_visibility_recipients(visibility, actor)

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.ANNOUNCE,
            "actor": actor.ap_id,
            "object": object_uri,
            "published": datetime.now(timezone.utc).isoformat(),
            "to": to,
            "cc": cc,
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.ANNOUNCE,
            activity_json=activity,
            visibility=visibility,
        )

        logger.info(f"Created Announce activity {activity_id} for {object_uri}")
        return activity

    async def create_update_activity(
        self,
        actor: ActivityPubActor,
        updated_object: dict,
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Create Update activity for edited content.

        Args:
            actor: The actor updating the content.
            updated_object: The updated ActivityStreams object.
            visibility: Visibility level.

        Returns:
            ActivityStreams Update activity dict.
        """
        activity_id = self._generate_activity_id("update")

        to, cc = self._get_visibility_recipients(visibility, actor)

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": ActivityType.UPDATE,
            "actor": actor.ap_id,
            "object": updated_object,
            "published": datetime.now(timezone.utc).isoformat(),
            "to": to,
            "cc": cc,
        }

        # Store in outbox
        await self._store_outbox_activity(
            actor=actor,
            activity_id=activity_id,
            activity_type=ActivityType.UPDATE,
            activity_json=activity,
            visibility=visibility,
        )

        logger.info(f"Created Update activity {activity_id}")
        return activity

    async def _store_outbox_activity(
        self,
        actor: ActivityPubActor,
        activity_id: str,
        activity_type: str,
        activity_json: dict,
        source_type: Optional[str] = None,
        source_id: Optional[int] = None,
        visibility: str = Visibility.PUBLIC,
    ) -> ActivityPubOutbox:
        """Store activity in outbox.

        Args:
            actor: The sender actor.
            activity_id: Activity URI.
            activity_type: Type of activity.
            activity_json: Full activity JSON.
            source_type: Source content type.
            source_id: Source content ID.
            visibility: Activity visibility.

        Returns:
            Created outbox record.
        """
        outbox_entry = ActivityPubOutbox(
            sender_actor_id=actor.id,
            activity_id=activity_id,
            activity_type=activity_type,
            activity_json=activity_json,
            source_type=source_type,
            source_id=source_id,
            visibility=visibility,
        )
        self.db.add(outbox_entry)
        self.db.commit()
        self.db.refresh(outbox_entry)

        return outbox_entry

    def get_outbox_activity(self, activity_id: str) -> Optional[ActivityPubOutbox]:
        """Get activity from outbox by ID.

        Args:
            activity_id: Activity URI.

        Returns:
            Outbox entry or None.
        """
        return (
            self.db.query(ActivityPubOutbox)
            .filter(ActivityPubOutbox.activity_id == activity_id)
            .first()
        )

    def get_actor_outbox(
        self,
        actor: ActivityPubActor,
        limit: int = 20,
        offset: int = 0,
    ) -> list[ActivityPubOutbox]:
        """Get actor's outbox activities.

        Args:
            actor: The actor.
            limit: Maximum number of activities.
            offset: Pagination offset.

        Returns:
            List of outbox entries.
        """
        return (
            self.db.query(ActivityPubOutbox)
            .filter(ActivityPubOutbox.sender_actor_id == actor.id)
            .order_by(ActivityPubOutbox.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
