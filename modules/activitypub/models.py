"""
ActivityPub Pydantic Models

Pydantic models for ActivityStreams 2.0 objects used in ActivityPub federation.
These models handle serialization/deserialization of AS2 JSON.
"""

from datetime import datetime
from typing import Any, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .constants import (
    ACTOR_CONTEXT,
    ACTIVITY_CONTEXT,
    AS_PUBLIC,
    ActorType,
    ActivityType,
    ObjectType,
)


# =============================================================================
# BASE MODELS
# =============================================================================

class ASObject(BaseModel):
    """Base ActivityStreams object."""

    model_config = ConfigDict(
        populate_by_name=True,
        extra="allow",  # Allow unknown fields for compatibility
        ser_json_timedelta="iso8601",
    )

    id: Optional[str] = None
    type: str

    # Common properties
    name: Optional[str] = None
    summary: Optional[str] = None
    content: Optional[str] = None
    media_type: Optional[str] = Field(None, alias="mediaType")

    # Attribution
    attributed_to: Optional[Union[str, list[str]]] = Field(None, alias="attributedTo")

    # Timestamps
    published: Optional[datetime] = None
    updated: Optional[datetime] = None

    # URLs
    url: Optional[Union[str, list[str]]] = None

    # Addressing
    to: Optional[list[str]] = None
    cc: Optional[list[str]] = None
    bto: Optional[list[str]] = None
    bcc: Optional[list[str]] = None

    def model_dump_ap(self, **kwargs) -> dict:
        """Dump model for ActivityPub (excludes None values, uses aliases, serializes datetimes)."""
        return self.model_dump(
            by_alias=True,
            exclude_none=True,
            mode='json',  # Serialize datetime to ISO strings
            **kwargs
        )


class Link(BaseModel):
    """ActivityStreams Link object."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    type: str = "Link"
    href: str
    rel: Optional[str] = None
    media_type: Optional[str] = Field(None, alias="mediaType")
    name: Optional[str] = None
    hreflang: Optional[str] = None
    height: Optional[int] = None
    width: Optional[int] = None


# =============================================================================
# ACTOR MODELS
# =============================================================================

class PublicKey(BaseModel):
    """Actor public key for HTTP Signatures."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    owner: str
    public_key_pem: str = Field(alias="publicKeyPem")


class Endpoints(BaseModel):
    """Actor endpoints."""

    model_config = ConfigDict(populate_by_name=True)

    shared_inbox: Optional[str] = Field(None, alias="sharedInbox")
    oauth_authorization_endpoint: Optional[str] = Field(None, alias="oauthAuthorizationEndpoint")
    oauth_token_endpoint: Optional[str] = Field(None, alias="oauthTokenEndpoint")


class Image(BaseModel):
    """Image attachment for actors."""

    model_config = ConfigDict(populate_by_name=True)

    type: str = "Image"
    media_type: Optional[str] = Field(None, alias="mediaType")
    url: str


class PropertyValue(BaseModel):
    """Property value for actor profile fields."""

    model_config = ConfigDict(populate_by_name=True)

    type: str = "PropertyValue"
    name: str
    value: str


class Hashtag(BaseModel):
    """Hashtag for content tagging."""

    type: str = "Hashtag"
    href: str
    name: str  # Includes # prefix


class Actor(ASObject):
    """ActivityStreams Actor (Person, Service, Group, etc.)."""

    type: str = ActorType.SERVICE

    # Identity
    preferred_username: str = Field(alias="preferredUsername")

    # Endpoints
    inbox: str
    outbox: str
    followers: Optional[str] = None
    following: Optional[str] = None

    # Profile
    icon: Optional[Image] = None
    image: Optional[Image] = None  # Header/banner image

    # Cryptography
    public_key: Optional[PublicKey] = Field(None, alias="publicKey")

    # Endpoints object
    endpoints: Optional[Endpoints] = None

    # Mastodon extensions
    manually_approves_followers: bool = Field(False, alias="manuallyApprovesFollowers")
    discoverable: bool = True
    indexable: bool = True

    # Profile fields (attachments)
    attachment: Optional[list[PropertyValue]] = None

    # Tags
    tag: Optional[list[Hashtag]] = None

    # LaborForge extensions - A2A protocol reference
    a2a_skill_id: Optional[str] = Field(None, alias="a2aSkillId")

    def to_document(self) -> dict:
        """Convert to full ActivityPub actor document with context."""
        doc = {"@context": ACTOR_CONTEXT}
        doc.update(self.model_dump_ap())
        return doc


# =============================================================================
# ACTIVITY MODELS
# =============================================================================

class Activity(ASObject):
    """Base ActivityStreams Activity."""

    type: str
    actor: Union[str, Actor]
    object: Optional[Union[str, "ASObject", dict]] = None
    target: Optional[Union[str, "ASObject"]] = None
    origin: Optional[Union[str, "ASObject"]] = None
    instrument: Optional[Union[str, "ASObject"]] = None

    def to_document(self) -> dict:
        """Convert to full ActivityPub activity document with context."""
        doc = {"@context": ACTIVITY_CONTEXT}
        doc.update(self.model_dump_ap())
        return doc


class CreateActivity(Activity):
    """Create activity for new content."""
    type: str = ActivityType.CREATE


class UpdateActivity(Activity):
    """Update activity for edited content."""
    type: str = ActivityType.UPDATE


class DeleteActivity(Activity):
    """Delete activity for removed content."""
    type: str = ActivityType.DELETE


class FollowActivity(Activity):
    """Follow activity for subscriptions."""
    type: str = ActivityType.FOLLOW


class AcceptActivity(Activity):
    """Accept activity (e.g., accepting a follow)."""
    type: str = ActivityType.ACCEPT


class RejectActivity(Activity):
    """Reject activity (e.g., rejecting a follow)."""
    type: str = ActivityType.REJECT


class UndoActivity(Activity):
    """Undo activity (e.g., unfollow, unlike)."""
    type: str = ActivityType.UNDO


class LikeActivity(Activity):
    """Like/favorite activity."""
    type: str = ActivityType.LIKE


class AnnounceActivity(Activity):
    """Announce/boost/repost activity."""
    type: str = ActivityType.ANNOUNCE


# =============================================================================
# CONTENT OBJECT MODELS
# =============================================================================

class Note(ASObject):
    """Note object for social posts."""

    type: str = ObjectType.NOTE

    # Note-specific properties
    in_reply_to: Optional[str] = Field(None, alias="inReplyTo")
    sensitive: bool = False

    # Tags (hashtags, mentions)
    tag: Optional[list[Union[Hashtag, dict]]] = None

    # Attachments (media)
    attachment: Optional[list[dict]] = None

    # Replies collection
    replies: Optional[dict] = None


class Article(ASObject):
    """Article object for long-form content (summaries, documents)."""

    type: str = ObjectType.ARTICLE

    # Note-specific properties
    in_reply_to: Optional[str] = Field(None, alias="inReplyTo")
    sensitive: bool = False

    # Tags
    tag: Optional[list[Union[Hashtag, dict]]] = None

    # Attachments
    attachment: Optional[list[dict]] = None


class Tombstone(ASObject):
    """Tombstone object for deleted content."""

    type: str = ObjectType.TOMBSTONE
    former_type: Optional[str] = Field(None, alias="formerType")
    deleted: Optional[datetime] = None


# =============================================================================
# COLLECTION MODELS
# =============================================================================

class Collection(BaseModel):
    """ActivityStreams Collection."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    id: str
    type: str = "Collection"
    total_items: int = Field(0, alias="totalItems")
    first: Optional[str] = None
    last: Optional[str] = None
    current: Optional[str] = None


class OrderedCollection(Collection):
    """ActivityStreams OrderedCollection."""

    type: str = "OrderedCollection"


class CollectionPage(BaseModel):
    """ActivityStreams CollectionPage."""

    model_config = ConfigDict(populate_by_name=True, extra="allow")

    id: str
    type: str = "CollectionPage"
    part_of: str = Field(alias="partOf")
    items: list[Any] = []
    next: Optional[str] = None
    prev: Optional[str] = None


class OrderedCollectionPage(CollectionPage):
    """ActivityStreams OrderedCollectionPage."""

    type: str = "OrderedCollectionPage"
    ordered_items: list[Any] = Field(default=[], alias="orderedItems")
    items: list[Any] = Field(default=[], exclude=True)  # Use orderedItems instead


# =============================================================================
# WEBFINGER MODELS
# =============================================================================

class WebFingerLink(BaseModel):
    """WebFinger link."""

    rel: str
    type: Optional[str] = None
    href: Optional[str] = None
    template: Optional[str] = None


class WebFingerResponse(BaseModel):
    """WebFinger response."""

    subject: str
    aliases: list[str] = []
    links: list[WebFingerLink] = []


# =============================================================================
# NODEINFO MODELS
# =============================================================================

class NodeInfoSoftware(BaseModel):
    """NodeInfo software information."""

    name: str
    version: str
    repository: Optional[str] = None
    homepage: Optional[str] = None


class NodeInfoUsage(BaseModel):
    """NodeInfo usage statistics."""

    users: dict = {"total": 0, "activeMonth": 0, "activeHalfyear": 0}
    local_posts: int = Field(0, alias="localPosts")
    local_comments: int = Field(0, alias="localComments")


class NodeInfoServices(BaseModel):
    """NodeInfo supported services."""

    inbound: list[str] = []
    outbound: list[str] = []


class NodeInfoMetadata(BaseModel):
    """NodeInfo metadata."""

    model_config = ConfigDict(extra="allow")

    node_name: Optional[str] = Field(None, alias="nodeName")
    node_description: Optional[str] = Field(None, alias="nodeDescription")
    maintainer: Optional[dict] = None
    features: list[str] = []


class NodeInfo(BaseModel):
    """NodeInfo document."""

    model_config = ConfigDict(populate_by_name=True)

    version: str = "2.1"
    software: NodeInfoSoftware
    protocols: list[str] = ["activitypub"]
    usage: NodeInfoUsage
    open_registrations: bool = Field(alias="openRegistrations")
    services: NodeInfoServices = NodeInfoServices()
    metadata: NodeInfoMetadata = NodeInfoMetadata()


class NodeInfoLink(BaseModel):
    """Link in well-known nodeinfo response."""

    rel: str
    href: str


class NodeInfoWellKnown(BaseModel):
    """Well-known nodeinfo response."""

    links: list[NodeInfoLink]
