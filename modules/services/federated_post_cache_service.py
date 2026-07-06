import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from modules.models import (
    ActivityPubActor,
    ActivityPubRemoteActor,
    ActivityPubRemotePost,
    Agent,
    UserEcosystemMembership,
)

logger = logging.getLogger(__name__)

PUBLIC_AUDIENCE = "https://www.w3.org/ns/activitystreams#Public"
REMOTE_POST_TYPES = {"note", "article", "page", "question"}


class FederatedPostCacheService:
    """Normalize remote ActivityPub posts into a local cache."""

    def __init__(self, db: Session):
        self.db = db

    def upsert_from_create(
        self,
        activity: Dict[str, Any],
        *,
        recipient: Optional[ActivityPubActor] = None,
    ) -> Optional[ActivityPubRemotePost]:
        actor_uri = self._normalize_uri(activity.get("actor"))
        obj = activity.get("object")
        if not actor_uri or not isinstance(obj, dict):
            return None

        object_type = str(obj.get("type") or "").lower()
        if object_type not in REMOTE_POST_TYPES:
            return None

        remote_actor = self._get_remote_actor(actor_uri)
        post = self._get_or_create_post(ap_id=self._normalize_uri(obj.get("id")))
        if not post:
            return None

        self._populate_post(
            post=post,
            actor_uri=actor_uri,
            remote_actor=remote_actor,
            activity=activity,
            obj=obj,
            recipient=recipient,
            is_boost=False,
        )
        return post

    def upsert_from_announce(
        self,
        activity: Dict[str, Any],
        *,
        recipient: Optional[ActivityPubActor] = None,
    ) -> Optional[ActivityPubRemotePost]:
        actor_uri = self._normalize_uri(activity.get("actor"))
        announced = activity.get("object")
        if not actor_uri:
            return None

        obj: Dict[str, Any]
        if isinstance(announced, dict):
            obj = announced
        else:
            object_uri = self._normalize_uri(announced)
            if not object_uri:
                return None
            obj = {"id": object_uri, "type": "Note", "url": object_uri}

        remote_actor = self._get_remote_actor(actor_uri)
        post = self._get_or_create_post(ap_id=self._normalize_uri(obj.get("id")))
        if not post:
            return None

        self._populate_post(
            post=post,
            actor_uri=self._normalize_uri(obj.get("attributedTo")) or actor_uri,
            remote_actor=remote_actor,
            activity=activity,
            obj=obj,
            recipient=recipient,
            is_boost=True,
            boosted_actor_uri=actor_uri,
        )

        metadata = dict(post.remote_post_metadata or {})
        boosted_by = list(metadata.get("boosted_by_actor_uris") or [])
        if actor_uri and actor_uri not in boosted_by:
            boosted_by.append(actor_uri)
        metadata["boosted_by_actor_uris"] = boosted_by
        post.remote_post_metadata = metadata
        post.share_count = len(boosted_by)
        self.db.add(post)
        return post

    def apply_update(self, activity: Dict[str, Any]) -> Optional[ActivityPubRemotePost]:
        obj = activity.get("object")
        actor_uri = self._normalize_uri(activity.get("actor"))
        if not isinstance(obj, dict):
            return None

        ap_id = self._normalize_uri(obj.get("id"))
        if not ap_id:
            return None

        post = self.db.query(ActivityPubRemotePost).filter(ActivityPubRemotePost.ap_id == ap_id).first()
        if not post:
            return None

        remote_actor = self._get_remote_actor(actor_uri or post.remote_actor_uri)
        self._populate_post(
            post=post,
            actor_uri=actor_uri or post.remote_actor_uri,
            remote_actor=remote_actor,
            activity=activity,
            obj=obj,
            recipient=None,
            is_boost=bool(post.is_boost),
            boosted_actor_uri=post.boosted_actor_uri,
        )
        post.remote_updated_at = self._parse_datetime(obj.get("updated")) or datetime.now(timezone.utc)
        self.db.add(post)
        return post

    def apply_delete(self, activity: Dict[str, Any]) -> Optional[ActivityPubRemotePost]:
        deleted_object = activity.get("object")
        ap_id = self._normalize_uri(deleted_object.get("id") if isinstance(deleted_object, dict) else deleted_object)
        if not ap_id:
            return None

        post = self.db.query(ActivityPubRemotePost).filter(ActivityPubRemotePost.ap_id == ap_id).first()
        if not post:
            return None

        post.is_deleted = True
        post.deleted_at = datetime.now(timezone.utc)
        post.last_seen_at = datetime.now(timezone.utc)
        metadata = dict(post.remote_post_metadata or {})
        metadata["deleted_by_activity_id"] = self._normalize_uri(activity.get("id"))
        post.remote_post_metadata = metadata
        self.db.add(post)
        return post

    def commit(self) -> None:
        self.db.commit()

    def _populate_post(
        self,
        *,
        post: ActivityPubRemotePost,
        actor_uri: Optional[str],
        remote_actor: Optional[ActivityPubRemoteActor],
        activity: Dict[str, Any],
        obj: Dict[str, Any],
        recipient: Optional[ActivityPubActor],
        is_boost: bool,
        boosted_actor_uri: Optional[str] = None,
    ) -> None:
        now = datetime.now(timezone.utc)
        ap_id = self._normalize_uri(obj.get("id"))
        metadata = dict(post.remote_post_metadata or {})
        metadata.update(
            {
                "activity_to": self._normalize_uri_list(activity.get("to")),
                "activity_cc": self._normalize_uri_list(activity.get("cc")),
                "object_to": self._normalize_uri_list(obj.get("to")),
                "object_cc": self._normalize_uri_list(obj.get("cc")),
                "object_bto": self._normalize_uri_list(obj.get("bto")),
                "object_bcc": self._normalize_uri_list(obj.get("bcc")),
            }
        )

        post.ap_id = ap_id
        post.activity_id = self._normalize_uri(activity.get("id"))
        post.activity_type = str(activity.get("type") or "") or None
        post.object_type = str(obj.get("type") or "") or None
        post.remote_actor_id = remote_actor.id if remote_actor else None
        post.remote_actor_uri = actor_uri or post.remote_actor_uri
        post.source_instance_domain = self._get_domain(actor_uri or ap_id)
        post.canonical_url = self._extract_object_url(obj) or post.canonical_url or ap_id
        post.conversation_uri = self._normalize_uri(obj.get("conversation"))
        post.in_reply_to_uri = self._normalize_uri(obj.get("inReplyTo"))
        post.title = obj.get("name") or post.title
        post.summary = obj.get("summary") or post.summary
        post.content_html = obj.get("content") or post.content_html
        post.content = self._strip_html(obj.get("content") or obj.get("summary") or post.content or "")
        post.visibility = self._classify_visibility(activity=activity, obj=obj)
        post.language = obj.get("contentMap", {}).keys().__iter__().__next__() if isinstance(obj.get("contentMap"), dict) and obj.get("contentMap") else post.language
        post.sensitive = bool(obj.get("sensitive", False))
        post.audience = {
            "to": self._normalize_uri_list(obj.get("to") or activity.get("to")),
            "cc": self._normalize_uri_list(obj.get("cc") or activity.get("cc")),
        }
        post.tags = self._extract_tags(obj)
        post.attachments = self._extract_attachments(obj)
        post.attachment_count = len(post.attachments or [])
        post.is_boost = bool(is_boost)
        post.boosted_object_uri = self._normalize_uri(activity.get("object")) if not isinstance(activity.get("object"), dict) else self._normalize_uri(activity.get("object", {}).get("id"))
        post.boosted_actor_uri = boosted_actor_uri
        post.is_deleted = False
        post.remote_published_at = self._parse_datetime(obj.get("published")) or post.remote_published_at
        post.remote_updated_at = self._parse_datetime(obj.get("updated")) or post.remote_updated_at
        post.published_at = (
            self._parse_datetime(obj.get("published"))
            or self._parse_datetime(activity.get("published"))
            or post.published_at
            or now
        )
        post.last_seen_at = now
        post.received_for_actor_ids = self._merge_int_list(
            post.received_for_actor_ids,
            [recipient.id] if recipient and recipient.id is not None else [],
        )
        post.received_for_ecosystem_ids = self._merge_int_list(
            post.received_for_ecosystem_ids,
            self._recipient_ecosystem_ids(recipient),
        )
        post.remote_post_metadata = metadata

        if remote_actor:
            post.remote_actor = remote_actor

        self.db.add(post)

    def _get_remote_actor(self, actor_uri: Optional[str]) -> Optional[ActivityPubRemoteActor]:
        if not actor_uri:
            return None
        return (
            self.db.query(ActivityPubRemoteActor)
            .filter(ActivityPubRemoteActor.actor_uri == actor_uri)
            .first()
        )

    def _get_or_create_post(self, *, ap_id: Optional[str]) -> Optional[ActivityPubRemotePost]:
        if not ap_id:
            return None
        post = self.db.query(ActivityPubRemotePost).filter(ActivityPubRemotePost.ap_id == ap_id).first()
        if post:
            return post
        post = ActivityPubRemotePost(ap_id=ap_id, remote_actor_uri="")
        self.db.add(post)
        return post

    def _classify_visibility(self, *, activity: Dict[str, Any], obj: Dict[str, Any]) -> str:
        audiences = set(self._normalize_uri_list(obj.get("to") or []))
        audiences.update(self._normalize_uri_list(obj.get("cc") or []))
        audiences.update(self._normalize_uri_list(activity.get("to") or []))
        audiences.update(self._normalize_uri_list(activity.get("cc") or []))

        if PUBLIC_AUDIENCE in audiences:
            return "public"
        if any(uri.endswith("/followers") for uri in audiences):
            return "followers"
        if audiences:
            return "unknown"
        return "unknown"

    def _extract_tags(self, obj: Dict[str, Any]) -> List[Dict[str, Any]]:
        tags: List[Dict[str, Any]] = []
        for tag in obj.get("tag") or []:
            if not isinstance(tag, dict):
                continue
            tags.append(
                {
                    "type": tag.get("type"),
                    "name": tag.get("name"),
                    "href": tag.get("href"),
                }
            )
        return tags

    def _extract_attachments(self, obj: Dict[str, Any]) -> List[Dict[str, Any]]:
        attachments: List[Dict[str, Any]] = []
        raw_attachments = obj.get("attachment") or []
        if isinstance(raw_attachments, dict):
            raw_attachments = [raw_attachments]
        for attachment in raw_attachments:
            if not isinstance(attachment, dict):
                continue
            attachments.append(
                {
                    "type": attachment.get("type"),
                    "media_type": attachment.get("mediaType"),
                    "url": attachment.get("url"),
                    "name": attachment.get("name"),
                }
            )
        return attachments

    def _extract_object_url(self, obj: Dict[str, Any]) -> Optional[str]:
        raw_url = obj.get("url")
        if isinstance(raw_url, str):
            return raw_url
        if isinstance(raw_url, dict):
            return self._normalize_uri(raw_url.get("href") or raw_url.get("url"))
        if isinstance(raw_url, list):
            for item in raw_url:
                if isinstance(item, str):
                    return item
                if isinstance(item, dict):
                    resolved = self._normalize_uri(item.get("href") or item.get("url"))
                    if resolved:
                        return resolved
        return None

    def _recipient_ecosystem_ids(self, recipient: Optional[ActivityPubActor]) -> List[int]:
        if not recipient or recipient.actor_id is None:
            return []
        if recipient.actor_type == "ecosystem":
            return [int(recipient.actor_id)]
        if recipient.actor_type == "agent":
            agent = self.db.query(Agent).filter(Agent.id == int(recipient.actor_id)).first()
            if agent and agent.ecosystem_id is not None:
                return [int(agent.ecosystem_id)]
            return []
        if recipient.actor_type == "user":
            rows = (
                self.db.query(UserEcosystemMembership.ecosystem_id)
                .filter(UserEcosystemMembership.user_id == int(recipient.actor_id))
                .all()
            )
            return [int(row.ecosystem_id) for row in rows if getattr(row, "ecosystem_id", None) is not None]
        return []

    def _merge_int_list(self, existing: Any, additions: List[int]) -> List[int]:
        merged = {int(value) for value in (existing or []) if value is not None}
        merged.update(int(value) for value in additions if value is not None)
        return sorted(merged)

    def _normalize_uri(self, value: Any) -> Optional[str]:
        if isinstance(value, dict):
            value = value.get("id") or value.get("url")
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    def _normalize_uri_list(self, values: Any) -> List[str]:
        if values is None:
            return []
        if not isinstance(values, list):
            values = [values]
        result: List[str] = []
        for value in values:
            normalized = self._normalize_uri(value)
            if normalized:
                result.append(normalized)
        return result

    def _get_domain(self, uri: Optional[str]) -> Optional[str]:
        if not uri:
            return None
        try:
            return urlparse(uri).netloc or None
        except Exception:
            return None

    def _parse_datetime(self, value: Any) -> Optional[datetime]:
        if not value or not isinstance(value, str):
            return None
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            logger.debug("Unable to parse federated datetime '%s'", value)
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed

    def _strip_html(self, html: str) -> str:
        if not html:
            return ""
        import re

        clean = re.sub(r"<[^>]+>", "", html)
        clean = clean.replace("&nbsp;", " ")
        clean = clean.replace("&amp;", "&")
        clean = clean.replace("&lt;", "<")
        clean = clean.replace("&gt;", ">")
        clean = clean.replace("&quot;", '"')
        clean = clean.replace("&#39;", "'")
        return clean.strip()
