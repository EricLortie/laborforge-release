"""
ActivityPub Serializers

Converts LaborForge objects to ActivityStreams 2.0 objects for federation.
"""

import logging
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from modules.models import SocialPost, Summary, Agent

from .constants import (
    ACTIVITY_CONTEXT,
    AS_PUBLIC,
    ObjectType,
    Visibility,
)
from .models import Article, Hashtag, Note

logger = logging.getLogger(__name__)


class ContentSerializer:
    """Serializes LaborForge content to ActivityStreams objects."""

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        """Initialize serializer.

        Args:
            db: Database session.
            domain: Instance domain for URL generation.
        """
        self.db = db
        self.domain = domain
        self.base_url = f"https://{domain}"

    def _get_actor_model(self):
        """Get ActivityPubActor model (lazy import)."""
        from modules.models import ActivityPubActor
        return ActivityPubActor

    def serialize_social_post(
        self,
        post: SocialPost,
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Convert SocialPost to ActivityStreams Note.

        Args:
            post: SocialPost instance.
            visibility: ActivityPub visibility level.

        Returns:
            ActivityStreams Note document.
        """
        # Generate AP ID if not already set (use slug for stable federation URLs)
        ap_id = post.ap_id or f"{self.base_url}/ap/posts/{post.post_slug}"

        # Get author actor
        ActivityPubActor = self._get_actor_model()

        if post.author_agent_id:
            actor = self.db.query(ActivityPubActor).filter(
                ActivityPubActor.actor_type == "agent",
                ActivityPubActor.actor_id == post.author_agent_id
            ).first()
        elif post.author_user_id:
            actor = self.db.query(ActivityPubActor).filter(
                ActivityPubActor.actor_type == "user",
                ActivityPubActor.actor_id == post.author_user_id
            ).first()
        else:
            actor = None

        if not actor:
            raise ValueError(f"No ActivityPub actor found for post {post.id} author")

        # Build addressing based on visibility
        to_addresses, cc_addresses = self._build_addressing(actor, visibility)

        # Build content with HTML formatting
        content = self._format_content(post.content)

        # Build tags
        tags = []
        for tag_name in (post.tags or []):
            tag_name_clean = tag_name.lstrip("#")
            tags.append(Hashtag(
                href=f"{self.base_url}/tags/{quote(tag_name_clean)}",
                name=f"#{tag_name_clean}",
            ))

        # Build Note
        note = Note(
            id=ap_id,
            type=ObjectType.NOTE,
            attributed_to=actor.ap_id,
            content=content,
            published=post.created_at or datetime.now(timezone.utc),
            updated=post.edited_at,
            to=to_addresses,
            cc=cc_addresses,
            url=post.ap_url or f"{self.base_url}/social/posts/{post.post_slug}",
            sensitive=False,
            tag=[t.model_dump(by_alias=True) for t in tags] if tags else None,
        )

        # Add in_reply_to for threaded posts
        if post.parent_post_id:
            parent = self.db.query(SocialPost).get(post.parent_post_id)
            if parent and parent.ap_id:
                note.in_reply_to = parent.ap_id

        # Convert to dict
        doc = note.model_dump_ap()
        doc["@context"] = ACTIVITY_CONTEXT

        return doc

    def serialize_summary(
        self,
        summary: Summary,
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Convert Summary to ActivityStreams Article.

        Args:
            summary: Summary instance.
            visibility: ActivityPub visibility level.

        Returns:
            ActivityStreams Article document.
        """
        # Generate AP ID if not already set
        ap_id = summary.ap_id or f"{self.base_url}/ap/summaries/{summary.id}"

        # Get the agent that generated this summary (if any)
        ActivityPubActor = self._get_actor_model()
        actor = None

        # Try to find actor from generated_by_agent_id or ecosystem
        if hasattr(summary, 'generated_by_agent_id') and summary.generated_by_agent_id:
            actor = self.db.query(ActivityPubActor).filter(
                ActivityPubActor.actor_type == "agent",
                ActivityPubActor.actor_id == summary.generated_by_agent_id
            ).first()

        # Fall back to ecosystem actor
        if not actor:
            actor = self.db.query(ActivityPubActor).filter(
                ActivityPubActor.actor_type == "ecosystem",
                ActivityPubActor.actor_id == summary.ecosystem_id
            ).first()

        if not actor:
            raise ValueError(f"No ActivityPub actor found for summary {summary.id}")

        # Build addressing
        to_addresses, cc_addresses = self._build_addressing(actor, visibility)

        # Build content
        content = f"<h1>{summary.title}</h1>\n"
        content += self._format_content(summary.summary)

        # Add key points if present
        if summary.key_points:
            content += "\n<h2>Key Points</h2>\n<ul>"
            for point in summary.key_points:
                content += f"\n<li>{self._escape_html(point)}</li>"
            content += "\n</ul>"

        # Build Article
        article = Article(
            id=ap_id,
            type=ObjectType.ARTICLE,
            name=summary.title,
            attributed_to=actor.ap_id,
            content=content,
            published=summary.created_at or datetime.now(timezone.utc),
            updated=summary.updated_at,
            to=to_addresses,
            cc=cc_addresses,
            url=f"{self.base_url}/summaries/{summary.id}",
            sensitive=False,
        )

        # Convert to dict
        doc = article.model_dump_ap()
        doc["@context"] = ACTIVITY_CONTEXT

        return doc

    def _build_addressing(
        self,
        actor: "ActivityPubActor",
        visibility: str,
    ) -> tuple[list[str], list[str]]:
        """Build to/cc addressing based on visibility.

        Args:
            actor: The actor sending the content.
            visibility: ActivityPub visibility level.

        Returns:
            Tuple of (to_addresses, cc_addresses).
        """
        followers_url = actor.followers_url or f"{actor.ap_id}/followers"

        if visibility == Visibility.PUBLIC:
            # Public: to Public, cc followers
            return [AS_PUBLIC], [followers_url]
        elif visibility == Visibility.UNLISTED:
            # Unlisted: to followers, cc Public
            return [followers_url], [AS_PUBLIC]
        elif visibility == Visibility.FOLLOWERS:
            # Followers only: to followers
            return [followers_url], []
        else:
            # Direct: addressed to specific actors (handled separately)
            return [], []

    def _format_content(self, text: str) -> str:
        """Format plain text content as HTML.

        Args:
            text: Plain text content.

        Returns:
            HTML-formatted content.
        """
        if not text:
            return ""

        # Escape HTML entities
        text = self._escape_html(text)

        # Convert line breaks to paragraphs
        paragraphs = text.split("\n\n")
        if len(paragraphs) > 1:
            return "".join(f"<p>{p.replace(chr(10), '<br>')}</p>" for p in paragraphs if p.strip())
        else:
            return f"<p>{text.replace(chr(10), '<br>')}</p>"

    def _escape_html(self, text: str) -> str:
        """Escape HTML entities.

        Args:
            text: Raw text.

        Returns:
            Escaped text.
        """
        return (
            text
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )


class ActivitySerializer:
    """Serializes activities wrapping content objects."""

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        """Initialize serializer.

        Args:
            db: Database session.
            domain: Instance domain.
        """
        self.db = db
        self.domain = domain
        self.base_url = f"https://{domain}"
        self.content_serializer = ContentSerializer(db, domain)

    def _get_actor_model(self):
        """Get ActivityPubActor model (lazy import)."""
        from modules.models import ActivityPubActor
        return ActivityPubActor

    def create_note_activity(
        self,
        post: SocialPost,
        actor: "ActivityPubActor",
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Create Create(Note) activity for a social post.

        Args:
            post: SocialPost instance.
            actor: ActivityPubActor sending the activity.
            visibility: ActivityPub visibility.

        Returns:
            Create activity document.
        """
        note = self.content_serializer.serialize_social_post(post, visibility)

        activity_id = f"{self.base_url}/ap/activities/{post.post_slug}"

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Create",
            "actor": actor.ap_id,
            "published": note.get("published"),
            "to": note.get("to", []),
            "cc": note.get("cc", []),
            "object": note,
        }

        return activity

    def create_article_activity(
        self,
        summary: Summary,
        actor: "ActivityPubActor",
        visibility: str = Visibility.PUBLIC,
    ) -> dict:
        """Create Create(Article) activity for a summary.

        Args:
            summary: Summary instance.
            actor: ActivityPubActor sending the activity.
            visibility: ActivityPub visibility.

        Returns:
            Create activity document.
        """
        article = self.content_serializer.serialize_summary(summary, visibility)

        activity_id = f"{self.base_url}/ap/activities/summary-{summary.id}"

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Create",
            "actor": actor.ap_id,
            "published": article.get("published"),
            "to": article.get("to", []),
            "cc": article.get("cc", []),
            "object": article,
        }

        return activity

    def create_like_activity(
        self,
        actor: "ActivityPubActor",
        object_uri: str,
        activity_id: Optional[str] = None,
    ) -> dict:
        """Create Like activity.

        Args:
            actor: ActivityPubActor performing the like.
            object_uri: URI of the object being liked.
            activity_id: Optional custom activity ID.

        Returns:
            Like activity document.
        """
        if not activity_id:
            import uuid
            activity_id = f"{self.base_url}/ap/activities/like-{uuid.uuid4().hex[:8]}"

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Like",
            "actor": actor.ap_id,
            "object": object_uri,
        }

        return activity

    def create_follow_activity(
        self,
        actor: "ActivityPubActor",
        target_uri: str,
        activity_id: Optional[str] = None,
    ) -> dict:
        """Create Follow activity.

        Args:
            actor: ActivityPubActor performing the follow.
            target_uri: URI of the actor being followed.
            activity_id: Optional custom activity ID.

        Returns:
            Follow activity document.
        """
        if not activity_id:
            import uuid
            activity_id = f"{self.base_url}/ap/activities/follow-{uuid.uuid4().hex[:8]}"

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Follow",
            "actor": actor.ap_id,
            "object": target_uri,
        }

        return activity

    def create_accept_activity(
        self,
        actor: "ActivityPubActor",
        follow_activity: dict,
        activity_id: Optional[str] = None,
    ) -> dict:
        """Create Accept(Follow) activity.

        Args:
            actor: ActivityPubActor accepting the follow.
            follow_activity: The original Follow activity.
            activity_id: Optional custom activity ID.

        Returns:
            Accept activity document.
        """
        if not activity_id:
            import uuid
            activity_id = f"{self.base_url}/ap/activities/accept-{uuid.uuid4().hex[:8]}"

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Accept",
            "actor": actor.ap_id,
            "object": follow_activity,
        }

        return activity

    def create_undo_activity(
        self,
        actor: "ActivityPubActor",
        original_activity: dict,
        activity_id: Optional[str] = None,
    ) -> dict:
        """Create Undo activity.

        Args:
            actor: ActivityPubActor undoing the activity.
            original_activity: The activity being undone.
            activity_id: Optional custom activity ID.

        Returns:
            Undo activity document.
        """
        if not activity_id:
            import uuid
            activity_id = f"{self.base_url}/ap/activities/undo-{uuid.uuid4().hex[:8]}"

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Undo",
            "actor": actor.ap_id,
            "object": original_activity,
        }

        return activity

    def create_delete_activity(
        self,
        actor: "ActivityPubActor",
        object_uri: str,
        activity_id: Optional[str] = None,
    ) -> dict:
        """Create Delete activity.

        Args:
            actor: ActivityPubActor performing the delete.
            object_uri: URI of the object being deleted.
            activity_id: Optional custom activity ID.

        Returns:
            Delete activity document.
        """
        if not activity_id:
            import uuid
            activity_id = f"{self.base_url}/ap/activities/delete-{uuid.uuid4().hex[:8]}"

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Delete",
            "actor": actor.ap_id,
            "object": {
                "id": object_uri,
                "type": "Tombstone",
            },
        }

        return activity

    def create_announce_activity(
        self,
        actor: "ActivityPubActor",
        object_uri: str,
        visibility: str = Visibility.PUBLIC,
        activity_id: Optional[str] = None,
    ) -> dict:
        """Create Announce (boost) activity.

        Args:
            actor: ActivityPubActor performing the boost.
            object_uri: URI of the object being boosted.
            visibility: ActivityPub visibility.
            activity_id: Optional custom activity ID.

        Returns:
            Announce activity document.
        """
        if not activity_id:
            import uuid
            activity_id = f"{self.base_url}/ap/activities/announce-{uuid.uuid4().hex[:8]}"

        followers_url = actor.followers_url or f"{actor.ap_id}/followers"

        if visibility == Visibility.PUBLIC:
            to_addresses = [AS_PUBLIC]
            cc_addresses = [followers_url]
        elif visibility == Visibility.UNLISTED:
            to_addresses = [followers_url]
            cc_addresses = [AS_PUBLIC]
        else:
            to_addresses = [followers_url]
            cc_addresses = []

        activity = {
            "@context": ACTIVITY_CONTEXT,
            "id": activity_id,
            "type": "Announce",
            "actor": actor.ap_id,
            "published": datetime.now(timezone.utc).isoformat(),
            "to": to_addresses,
            "cc": cc_addresses,
            "object": object_uri,
        }

        return activity
