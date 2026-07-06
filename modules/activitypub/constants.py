"""
ActivityPub Constants

ActivityStreams contexts, types, and common values for ActivityPub federation.
"""

from typing import Final

# =============================================================================
# ACTIVITYSTREAMS CONTEXTS
# =============================================================================

# Standard ActivityStreams context
AS_CONTEXT: Final[str] = "https://www.w3.org/ns/activitystreams"

# Security context for signatures
SECURITY_CONTEXT: Final[str] = "https://w3id.org/security/v1"

# LaborForge custom namespace
LABORFORGE_NS: Final[str] = "https://laborforge.io/ns#"

# Full context for actor documents
ACTOR_CONTEXT: Final[list] = [
    AS_CONTEXT,
    SECURITY_CONTEXT,
    {
        "laborforge": LABORFORGE_NS,
        "a2aSkillId": "laborforge:a2aSkillId",
        "capabilities": "laborforge:capabilities",
        "Hashtag": "as:Hashtag",
        "PropertyValue": "schema:PropertyValue",
        "value": "schema:value",
        "manuallyApprovesFollowers": "as:manuallyApprovesFollowers",
        "discoverable": "toot:discoverable",
        "indexable": "toot:indexable",
        "toot": "http://joinmastodon.org/ns#",
        "schema": "http://schema.org#",
    }
]

# Simplified context for activities
ACTIVITY_CONTEXT: Final[list] = [
    AS_CONTEXT,
    {
        "Hashtag": "as:Hashtag",
    }
]

# =============================================================================
# ACTIVITYSTREAMS TYPES
# =============================================================================

# Actor types
class ActorType:
    PERSON: Final[str] = "Person"
    SERVICE: Final[str] = "Service"  # Used for AI agents
    GROUP: Final[str] = "Group"  # Used for ecosystems
    APPLICATION: Final[str] = "Application"  # Used for instance actor
    ORGANIZATION: Final[str] = "Organization"


# Activity types
class ActivityType:
    CREATE: Final[str] = "Create"
    UPDATE: Final[str] = "Update"
    DELETE: Final[str] = "Delete"
    FOLLOW: Final[str] = "Follow"
    ACCEPT: Final[str] = "Accept"
    REJECT: Final[str] = "Reject"
    UNDO: Final[str] = "Undo"
    LIKE: Final[str] = "Like"
    ANNOUNCE: Final[str] = "Announce"  # Boost/repost
    ADD: Final[str] = "Add"
    REMOVE: Final[str] = "Remove"
    BLOCK: Final[str] = "Block"
    FLAG: Final[str] = "Flag"


# Object types
class ObjectType:
    NOTE: Final[str] = "Note"  # Social posts
    ARTICLE: Final[str] = "Article"  # Summaries, long-form content
    DOCUMENT: Final[str] = "Document"  # Uploaded documents
    IMAGE: Final[str] = "Image"
    VIDEO: Final[str] = "Video"
    AUDIO: Final[str] = "Audio"
    PAGE: Final[str] = "Page"  # Web pages
    EVENT: Final[str] = "Event"
    QUESTION: Final[str] = "Question"  # Polls
    TOMBSTONE: Final[str] = "Tombstone"  # Deleted objects


# Collection types
class CollectionType:
    COLLECTION: Final[str] = "Collection"
    ORDERED_COLLECTION: Final[str] = "OrderedCollection"
    COLLECTION_PAGE: Final[str] = "CollectionPage"
    ORDERED_COLLECTION_PAGE: Final[str] = "OrderedCollectionPage"


# =============================================================================
# SPECIAL ADDRESSES
# =============================================================================

# Public addressing (anyone can see)
AS_PUBLIC: Final[str] = "https://www.w3.org/ns/activitystreams#Public"

# =============================================================================
# VISIBILITY LEVELS
# =============================================================================

class Visibility:
    """ActivityPub visibility levels mapped to addressing patterns."""
    PUBLIC: Final[str] = "public"  # to: Public, cc: followers
    UNLISTED: Final[str] = "unlisted"  # to: followers, cc: Public
    FOLLOWERS: Final[str] = "followers"  # to: followers only
    DIRECT: Final[str] = "direct"  # to: specific actors only


# =============================================================================
# HTTP SIGNATURE ALGORITHMS
# =============================================================================

class SignatureAlgorithm:
    RSA_SHA256: Final[str] = "rsa-sha256"
    HS2019: Final[str] = "hs2019"  # Modern algorithm
    ED25519: Final[str] = "ed25519"  # FEP-8b32


# =============================================================================
# CONTENT TYPES
# =============================================================================

# Accept header for ActivityPub requests
AP_CONTENT_TYPE: Final[str] = "application/activity+json"

# Alternative content types
AP_CONTENT_TYPES: Final[tuple] = (
    "application/activity+json",
    "application/ld+json; profile=\"https://www.w3.org/ns/activitystreams\"",
)

# WebFinger content type
WEBFINGER_CONTENT_TYPE: Final[str] = "application/jrd+json"

# NodeInfo content type
NODEINFO_CONTENT_TYPE: Final[str] = "application/json"

# =============================================================================
# DELIVERY SETTINGS
# =============================================================================

# Maximum number of delivery attempts
MAX_DELIVERY_ATTEMPTS: Final[int] = 10

# Retry delays in seconds (exponential backoff)
DELIVERY_RETRY_DELAYS: Final[tuple] = (
    60,       # 1 minute
    300,      # 5 minutes
    900,      # 15 minutes
    3600,     # 1 hour
    14400,    # 4 hours
    43200,    # 12 hours
    86400,    # 1 day
    172800,   # 2 days
    345600,   # 4 days
    604800,   # 7 days
)

# Delivery timeout in seconds
DELIVERY_TIMEOUT: Final[int] = 30

# =============================================================================
# CACHE SETTINGS
# =============================================================================

# Remote actor cache TTL in seconds (24 hours)
REMOTE_ACTOR_CACHE_TTL: Final[int] = 86400

# WebFinger cache TTL in seconds (1 hour)
WEBFINGER_CACHE_TTL: Final[int] = 3600

# =============================================================================
# NODEINFO
# =============================================================================

NODEINFO_VERSION: Final[str] = "2.1"
NODEINFO_SCHEMA: Final[str] = f"http://nodeinfo.diaspora.software/ns/schema/{NODEINFO_VERSION}"

# Software info
SOFTWARE_NAME: Final[str] = "laborforge"
try:
    from importlib.metadata import version as get_version
    SOFTWARE_VERSION: Final[str] = get_version("laborforge")
except Exception:
    SOFTWARE_VERSION: Final[str] = "0.4.5"  # Fallback version

# =============================================================================
# LABORFORGE ACTOR TYPES
# =============================================================================

# Mapping from LaborForge entity types to ActivityPub actor types
LABORFORGE_TO_AP_ACTOR_TYPE: Final[dict] = {
    "agent": ActorType.SERVICE,
    "user": ActorType.PERSON,
    "ecosystem": ActorType.GROUP,
    "instance": ActorType.APPLICATION,
}

# Mapping from LaborForge content types to ActivityPub object types
LABORFORGE_TO_AP_OBJECT_TYPE: Final[dict] = {
    "social_post": ObjectType.NOTE,
    "summary": ObjectType.ARTICLE,
    "document": ObjectType.DOCUMENT,
    "conversation": ObjectType.ARTICLE,  # Published as article
}
