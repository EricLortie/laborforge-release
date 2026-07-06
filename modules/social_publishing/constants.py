"""Constants for the outbound social-publishing (syndication) subsystem."""
from __future__ import annotations

from typing import Dict


class SocialVisibility:
    """Internal audience of a SocialPost (mirrors ``SocialPost.visibility``)."""

    PRIVATE = "private"
    ECOSYSTEM = "ecosystem"
    PUBLIC = "public"
    ALL = (PRIVATE, ECOSYSTEM, PUBLIC)


class SocialSyndicationTarget:
    """External networks a public post can be syndicated to."""

    MASTODON = "mastodon"
    TWITTER = "twitter"
    LINKEDIN = "linkedin"
    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"
    REDDIT = "reddit"
    BLUESKY = "bluesky"
    ALL = (MASTODON, TWITTER, LINKEDIN, FACEBOOK, INSTAGRAM, REDDIT, BLUESKY)


class SyndicationStatus:
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"
    SKIPPED = "skipped"


# Hard per-platform content limits (chars). Mirrors
# ``BaseCommunicationProvider.max_message_length`` for chat providers.
PLATFORM_LIMITS: Dict[str, int] = {
    SocialSyndicationTarget.MASTODON: 500,
    SocialSyndicationTarget.TWITTER: 280,
    SocialSyndicationTarget.LINKEDIN: 3000,
    SocialSyndicationTarget.FACEBOOK: 63206,
    SocialSyndicationTarget.INSTAGRAM: 2200,
    SocialSyndicationTarget.REDDIT: 40000,
    SocialSyndicationTarget.BLUESKY: 300,
}

# Only PUBLIC posts may leave the tenant and be syndicated to third-party
# networks — the same gate the ActivityPub path enforces.
SYNDICATABLE_VISIBILITIES = frozenset({SocialVisibility.PUBLIC})

# Backoff schedule (seconds) for the syndication retry sweeper — mirrors the
# ActivityPub DeliveryService retry curve.
RETRY_DELAYS = (60, 300, 900, 3600, 21600)
MAX_SYNDICATION_ATTEMPTS = len(RETRY_DELAYS)
