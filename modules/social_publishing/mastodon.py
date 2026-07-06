"""Mastodon publishing provider (Mastodon REST API v1).

Mastodon is the reference provider: an instance URL + an access token (created
under a Mastodon account's Preferences -> Development -> New application, or a
throwaway token) is all it needs — there is **no** OAuth-app approval gate — so
it validates the whole ABC/factory/model/task stack at ``$0``. Posts go out as
the connected account via ``POST /api/v1/statuses``.
"""
from __future__ import annotations

import logging
from typing import Any, Dict

import httpx

from modules.social_publishing.base import (
    OutboundSocialPost,
    SocialPublishResult,
    SocialPublishingProvider,
)
from modules.social_publishing.constants import (
    PLATFORM_LIMITS,
    SocialSyndicationTarget,
)

logger = logging.getLogger(__name__)

# Internal visibility names -> Mastodon status visibility values. Mirrors the
# translation ActivityService._get_visibility_recipients does for the fediverse.
_VISIBILITY_MAP = {
    "public": "public",
    "ecosystem": "unlisted",
    "unlisted": "unlisted",
    "private": "private",
    "followers": "private",
    "direct": "direct",
}


class MastodonProvider(SocialPublishingProvider):
    provider_name = SocialSyndicationTarget.MASTODON
    DISPLAY_NAME = "Mastodon"
    DESCRIPTION = "Post to a Mastodon account via the Mastodon REST API."

    supports_media = True
    supports_threads = True
    supports_delete = True
    max_content_length = PLATFORM_LIMITS[SocialSyndicationTarget.MASTODON]

    def __init__(self, access_token: str = "", refresh_token: str = "", **config: Any):
        super().__init__(access_token=access_token, refresh_token=refresh_token, **config)
        # instance_url identifies the Mastodon server (e.g. https://mastodon.social).
        raw = str(
            self.config.get("instance_url") or self.config.get("base_url") or ""
        ).strip()
        self.instance_url = raw.rstrip("/")

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}

    async def verify_credentials(self) -> bool:
        if not self.instance_url or not self.access_token:
            return False
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{self.instance_url}/api/v1/accounts/verify_credentials",
                    headers=self._headers(),
                )
            return resp.status_code == 200
        except Exception as exc:
            logger.warning("Mastodon verify_credentials failed: %s", exc)
            return False

    async def publish(self, post: OutboundSocialPost) -> SocialPublishResult:
        if not self.instance_url or not self.access_token:
            return SocialPublishResult(
                success=False,
                error_message="Mastodon account not configured (missing instance_url/access_token)",
            )
        body = self.format_body(post)
        payload: Dict[str, Any] = {
            "status": body,
            "visibility": _VISIBILITY_MAP.get(
                (post.visibility or "public").lower(), "public"
            ),
        }
        if post.in_reply_to_external_id:
            payload["in_reply_to_id"] = post.in_reply_to_external_id

        headers = self._headers()
        # Idempotency-Key lets the Mastodon server dedup retried sends.
        if post.idempotency_key:
            headers["Idempotency-Key"] = post.idempotency_key

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.post(
                    f"{self.instance_url}/api/v1/statuses",
                    headers=headers,
                    data=payload,
                )
            if resp.status_code in (200, 201):
                data = resp.json()
                pid = data.get("id")
                return SocialPublishResult(
                    success=True,
                    external_post_id=str(pid) if pid is not None else None,
                    external_url=data.get("url") or data.get("uri"),
                    provider_response={"id": pid, "url": data.get("url")},
                )
            return SocialPublishResult(
                success=False,
                error_message=f"Mastodon API {resp.status_code}: {resp.text[:300]}",
            )
        except Exception as exc:
            logger.warning("Mastodon publish failed: %s", exc)
            return SocialPublishResult(success=False, error_message=str(exc))

    async def delete(self, external_id: str) -> bool:
        if not self.instance_url or not self.access_token:
            return False
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.delete(
                    f"{self.instance_url}/api/v1/statuses/{external_id}",
                    headers=self._headers(),
                )
            return resp.status_code in (200, 204)
        except Exception as exc:
            logger.warning("Mastodon delete failed: %s", exc)
            return False
