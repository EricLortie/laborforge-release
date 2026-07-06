"""Base social-publishing provider — outbound syndication to external networks.

Structural sibling of ``BaseCommunicationProvider`` (chat), but for one-to-many
broadcast posting (Mastodon, X/Twitter, LinkedIn, ...). A provider takes a
normalized ``OutboundSocialPost`` and returns a ``SocialPublishResult``. Adding
a network is a single provider file + one factory registration line — the same
marginal cost as adding a chat or campaign provider.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


@dataclass
class SocialMediaAttachment:
    """Normalized media attachment for an outbound post."""

    url: Optional[str] = None
    data_b64: Optional[str] = None
    content_type: Optional[str] = None
    alt_text: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class OutboundSocialPost:
    """Normalized outbound post handed to a publishing provider."""

    text: str
    link: Optional[str] = None
    media: List[SocialMediaAttachment] = field(default_factory=list)
    in_reply_to_external_id: Optional[str] = None
    visibility: str = "public"
    idempotency_key: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class SocialPublishResult:
    """Result of a publish operation (mirror of CommunicationSendResult)."""

    success: bool
    external_post_id: Optional[str] = None
    external_url: Optional[str] = None
    provider_response: Optional[Dict[str, Any]] = None
    error_message: Optional[str] = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class SocialPublishingProvider(ABC):
    """Base interface for outbound social-network publishing providers."""

    provider_name: str = "base"
    DISPLAY_NAME: str = "Social Provider"
    DESCRIPTION: str = ""

    supports_media: bool = False
    supports_threads: bool = False
    supports_link_preview: bool = True
    supports_delete: bool = False
    supports_scheduling: bool = False
    max_content_length: Optional[int] = None

    def __init__(self, access_token: str = "", refresh_token: str = "", **config: Any):
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.config = config or {}

    @abstractmethod
    async def publish(self, post: OutboundSocialPost) -> SocialPublishResult:
        """Publish a post to the network."""
        raise NotImplementedError

    @abstractmethod
    async def verify_credentials(self) -> bool:
        """Return True if the stored credentials authenticate successfully."""
        raise NotImplementedError

    async def delete(self, external_id: str) -> bool:
        """Delete a previously-published post. Optional per provider."""
        raise NotImplementedError(f"{self.provider_name} does not support delete")

    def format_body(self, post: OutboundSocialPost) -> str:
        """Compose + length-limit outbound text, appending the link if it fits.

        Networks have hard per-post limits (see ``PLATFORM_LIMITS``); this keeps
        the link intact and truncates the prose to make room rather than losing
        the URL.
        """
        text = (post.text or "").strip()
        link = (post.link or "").strip()
        limit = self.max_content_length

        if link and link not in text:
            candidate = f"{text}\n\n{link}" if text else link
        else:
            candidate = text

        if limit and len(candidate) > limit:
            if link and link not in text:
                room = max(0, limit - len(link) - 2)
                candidate = (
                    text[:room].rstrip() + "\n\n" + link if room else link[:limit]
                )
            else:
                candidate = candidate[:limit]
        return candidate
