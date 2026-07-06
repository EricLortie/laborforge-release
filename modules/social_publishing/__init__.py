"""Outbound social-publishing (syndication) subsystem.

Generalizes the existing ActivityPub outbound path into a pluggable provider
layer so a *public* SocialPost can be syndicated to third-party networks
(Mastodon, X/Twitter, LinkedIn, ...). Structural sibling of
``modules/communication_providers`` (chat) and ``modules/campaign_providers``:
a base ABC + a factory that resolves a per-ecosystem/per-agent
``SocialPublishingAccount`` and pulls its credentials from the encrypted
``UnifiedCredentialService`` store.

The "internal vs external" split mirrors the platform convention: a post's
``visibility`` governs the *internal* audience (private/ecosystem/public), and
only ``public`` posts may be syndicated *externally* — the same rule the
fediverse path already follows via ``SocialPost.ap_published``.
"""

from modules.social_publishing.base import (  # noqa: F401
    OutboundSocialPost,
    SocialMediaAttachment,
    SocialPublishResult,
    SocialPublishingProvider,
)
from modules.social_publishing.factory import (  # noqa: F401
    get_social_publishing_client,
    list_available_social_providers,
    register_social_provider,
)
