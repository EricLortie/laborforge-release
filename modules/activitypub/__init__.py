"""
ActivityPub Module

Implements ActivityPub federation for LaborForge, enabling interoperability
with the fediverse (Mastodon, Pixelfed, Lemmy, etc.).

Key Components:
- ActorService: Manages ActivityPub actor lifecycle
- WebFingerService: Handles WebFinger discovery
- SignatureService: HTTP Signatures for request authentication
- ContentSerializer: Converts LaborForge objects to ActivityStreams
- ActivitySerializer: Creates activity wrappers for content

Usage:
    from modules.activitypub import ActorService, WebFingerService

    # Create actor for an agent
    actor_service = ActorService(db, domain="laborforge.io")
    actor = await actor_service.create_actor_for_agent(agent)

    # Resolve WebFinger query
    webfinger = WebFingerService(db, domain="laborforge.io")
    response = webfinger.resolve("acct:molly@laborforge.io")
"""

from .activities import ActivityService
from .actors import ActorService
from .constants import (
    ACTOR_CONTEXT,
    ACTIVITY_CONTEXT,
    AP_CONTENT_TYPE,
    AS_PUBLIC,
    ActorType,
    ActivityType,
    NODEINFO_CONTENT_TYPE,
    ObjectType,
    Visibility,
    WEBFINGER_CONTENT_TYPE,
)
from .models import (
    Actor,
    Activity,
    Article,
    Collection,
    CollectionPage,
    CreateActivity,
    FollowActivity,
    Hashtag,
    Image,
    LikeActivity,
    NodeInfo,
    NodeInfoWellKnown,
    Note,
    OrderedCollection,
    OrderedCollectionPage,
    PublicKey,
    WebFingerLink,
    WebFingerResponse,
)
from .delivery import DeliveryService
from .inbox_processor import InboxProcessor
from .serializers import ActivitySerializer, ContentSerializer
from .signatures import SignatureService
from .webfinger import WebFingerService

__all__ = [
    # Services
    "ActivityService",
    "ActorService",
    "DeliveryService",
    "InboxProcessor",
    "WebFingerService",
    "SignatureService",
    "ContentSerializer",
    "ActivitySerializer",
    # Constants
    "ACTOR_CONTEXT",
    "ACTIVITY_CONTEXT",
    "AP_CONTENT_TYPE",
    "AS_PUBLIC",
    "ActorType",
    "ActivityType",
    "NODEINFO_CONTENT_TYPE",
    "ObjectType",
    "Visibility",
    "WEBFINGER_CONTENT_TYPE",
    # Models
    "Actor",
    "Activity",
    "Article",
    "Collection",
    "CollectionPage",
    "CreateActivity",
    "FollowActivity",
    "Hashtag",
    "Image",
    "LikeActivity",
    "NodeInfo",
    "NodeInfoWellKnown",
    "Note",
    "OrderedCollection",
    "OrderedCollectionPage",
    "PublicKey",
    "WebFingerLink",
    "WebFingerResponse",
]
