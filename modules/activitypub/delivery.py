"""
ActivityPub Delivery Service

Handles outbound delivery of ActivityPub activities to remote inboxes.
Supports queuing, retry logic, and shared inbox optimization.
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from modules.models import (
    ActivityPubActor,
    ActivityPubDelivery,
    ActivityPubFollower,
    ActivityPubOutbox,
    ActivityPubRemoteActor,
)

from .constants import AP_CONTENT_TYPE
from .signatures import SignatureService

logger = logging.getLogger(__name__)


class DeliveryService:
    """Handles outbound activity delivery to remote ActivityPub servers."""

    # Delivery settings
    TIMEOUT = 30.0
    MAX_RETRIES = 10
    RETRY_DELAYS = [60, 300, 900, 3600, 7200, 14400, 28800, 57600, 86400, 172800]

    def __init__(
        self,
        db: Session,
        domain: str = "laborforge.io",
        redis_client=None,
    ):
        """Initialize delivery service.

        Args:
            db: Database session.
            domain: Instance domain.
            redis_client: Optional Redis client for signature caching.
        """
        self.db = db
        self.domain = domain
        self.signature_service = SignatureService(redis_client)
        self._http_client: Optional[httpx.AsyncClient] = None

    @property
    def http_client(self) -> httpx.AsyncClient:
        """Lazy-initialize HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=self.TIMEOUT,
                follow_redirects=False,  # Don't follow redirects for inbox POSTs
                headers={
                    "User-Agent": "LaborForge/1.0 (ActivityPub)",
                },
            )
        return self._http_client

    async def queue_delivery(
        self,
        outbox_entry: ActivityPubOutbox,
        actor: ActivityPubActor,
        recipients: Optional[list[str]] = None,
    ) -> list[ActivityPubDelivery]:
        """Queue activity for delivery to recipient inboxes.

        Args:
            outbox_entry: The outbox entry containing the activity.
            actor: The sending actor.
            recipients: Explicit recipient actor URIs, or None to use followers.

        Returns:
            List of created delivery records.
        """
        deliveries = []

        if recipients:
            # Deliver to specific recipients
            inbox_urls = await self._resolve_inbox_urls(recipients)
        else:
            # Deliver to all followers (use shared inbox optimization)
            inbox_urls = await self.get_followers_inboxes(actor)

        # Create delivery records
        for inbox_url, actor_uri in inbox_urls:
            delivery = ActivityPubDelivery(
                outbox_id=outbox_entry.id,
                target_inbox_url=inbox_url,
                target_actor_uri=actor_uri,
                status="pending",
                attempts=0,
                next_attempt_at=datetime.now(timezone.utc),
            )
            self.db.add(delivery)
            deliveries.append(delivery)

        self.db.commit()

        for delivery in deliveries:
            self.db.refresh(delivery)

        logger.info(
            f"Queued {len(deliveries)} deliveries for activity {outbox_entry.activity_id}"
        )
        return deliveries

    async def deliver_activity(
        self,
        delivery: ActivityPubDelivery,
    ) -> bool:
        """Attempt to deliver activity to remote inbox.

        Args:
            delivery: The delivery record.

        Returns:
            True if delivery succeeded, False otherwise.
        """
        # Get the outbox entry and actor
        outbox = (
            self.db.query(ActivityPubOutbox)
            .filter(ActivityPubOutbox.id == delivery.outbox_id)
            .first()
        )

        if not outbox:
            logger.error(f"Outbox entry {delivery.outbox_id} not found")
            delivery.status = "failed"
            delivery.error_message = "Outbox entry not found"
            self.db.commit()
            return False

        actor = (
            self.db.query(ActivityPubActor)
            .filter(ActivityPubActor.id == outbox.sender_actor_id)
            .first()
        )

        if not actor or not actor.private_key_pem:
            logger.error(f"Actor or private key not found for outbox {outbox.id}")
            delivery.status = "failed"
            delivery.error_message = "Actor or private key not found"
            self.db.commit()
            return False

        # SSRF guard: inbox URLs are discovered from remote actor profiles
        # and could theoretically resolve to internal networks (e.g. an
        # attacker setting up an "actor" at their domain that advertises
        # an inbox at 127.0.0.1 or 169.254.169.254).  Validate before
        # delivering.
        from modules.security.url_validator import validate_url_for_ssrf

        is_valid, ssrf_err = validate_url_for_ssrf(delivery.target_inbox_url)
        if not is_valid:
            logger.error(
                "ActivityPub delivery blocked by SSRF guard for inbox %s: %s",
                delivery.target_inbox_url,
                ssrf_err,
            )
            delivery.status = "failed"
            delivery.error_message = f"Blocked by SSRF guard: {ssrf_err}"
            self.db.commit()
            return False

        # Prepare request
        body = json.dumps(outbox.activity_json).encode("utf-8")
        headers = {
            "Content-Type": AP_CONTENT_TYPE,
            "Accept": AP_CONTENT_TYPE,
        }

        # Sign the request
        key_id = actor.key_id
        signature_headers = self.signature_service.sign_request(
            private_key_pem=actor.private_key_pem,
            key_id=key_id,
            method="POST",
            url=delivery.target_inbox_url,
            headers=headers,
            body=body,
        )
        headers.update(signature_headers)

        # Update attempt tracking
        delivery.attempts += 1
        delivery.last_attempt_at = datetime.now(timezone.utc)

        try:
            response = await self.http_client.post(
                delivery.target_inbox_url,
                content=body,
                headers=headers,
            )

            delivery.response_code = response.status_code

            # Check for success (2xx status)
            if 200 <= response.status_code < 300:
                delivery.status = "delivered"
                delivery.delivered_at = datetime.now(timezone.utc)
                delivery.error_message = None
                self.db.commit()

                logger.info(
                    f"Successfully delivered activity to {delivery.target_inbox_url}"
                )
                return True

            # Non-retryable error (4xx except 429)
            if 400 <= response.status_code < 500 and response.status_code != 429:
                delivery.status = "failed"
                delivery.error_message = f"HTTP {response.status_code}: {response.text[:500]}"
                self.db.commit()

                logger.warning(
                    f"Permanent failure delivering to {delivery.target_inbox_url}: {response.status_code}"
                )
                return False

            # Retryable error (5xx or 429)
            delivery.response_body = response.text[:1000]
            delivery.error_message = f"HTTP {response.status_code}"
            self._schedule_retry(delivery)
            self.db.commit()

            logger.warning(
                f"Temporary failure delivering to {delivery.target_inbox_url}: {response.status_code}"
            )
            return False

        except httpx.TimeoutException:
            delivery.error_message = "Request timeout"
            self._schedule_retry(delivery)
            self.db.commit()

            logger.warning(f"Timeout delivering to {delivery.target_inbox_url}")
            return False

        except httpx.ConnectError as e:
            delivery.error_message = f"Connection error: {str(e)[:200]}"
            self._schedule_retry(delivery)
            self.db.commit()

            logger.warning(f"Connection error delivering to {delivery.target_inbox_url}: {e}")
            return False

        except Exception as e:
            delivery.error_message = f"Unexpected error: {str(e)[:200]}"
            self._schedule_retry(delivery)
            self.db.commit()

            logger.exception(f"Unexpected error delivering to {delivery.target_inbox_url}")
            return False

    def _schedule_retry(self, delivery: ActivityPubDelivery) -> None:
        """Schedule retry for failed delivery.

        Args:
            delivery: The delivery record.
        """
        if delivery.attempts >= self.MAX_RETRIES:
            delivery.status = "abandoned"
            delivery.next_attempt_at = None
            logger.warning(
                f"Abandoning delivery to {delivery.target_inbox_url} after {delivery.attempts} attempts"
            )
        else:
            # Exponential backoff
            delay_index = min(delivery.attempts - 1, len(self.RETRY_DELAYS) - 1)
            delay_seconds = self.RETRY_DELAYS[delay_index]
            delivery.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)

    async def get_followers_inboxes(
        self,
        actor: ActivityPubActor,
    ) -> list[tuple[str, Optional[str]]]:
        """Get deduplicated inbox URLs for all followers.

        Uses shared inbox optimization where available.

        Args:
            actor: The actor whose followers to get.

        Returns:
            List of (inbox_url, actor_uri) tuples.
        """
        followers = (
            self.db.query(ActivityPubFollower)
            .filter(
                ActivityPubFollower.actor_id == actor.id,
                ActivityPubFollower.status == "accepted",
            )
            .all()
        )

        # Deduplicate by shared inbox where available
        seen_inboxes = set()
        result = []

        # First pass: collect shared inboxes
        shared_inbox_followers = {}
        individual_inbox_followers = []

        for follower in followers:
            if follower.follower_shared_inbox_uri:
                if follower.follower_shared_inbox_uri not in shared_inbox_followers:
                    shared_inbox_followers[follower.follower_shared_inbox_uri] = follower.follower_uri
            else:
                individual_inbox_followers.append(follower)

        # Add shared inboxes
        for inbox_url, actor_uri in shared_inbox_followers.items():
            if inbox_url not in seen_inboxes:
                seen_inboxes.add(inbox_url)
                result.append((inbox_url, actor_uri))

        # Add individual inboxes (not covered by shared)
        for follower in individual_inbox_followers:
            if follower.follower_inbox_uri not in seen_inboxes:
                seen_inboxes.add(follower.follower_inbox_uri)
                result.append((follower.follower_inbox_uri, follower.follower_uri))

        return result

    async def _resolve_inbox_urls(
        self,
        actor_uris: list[str],
    ) -> list[tuple[str, str]]:
        """Resolve actor URIs to inbox URLs.

        Args:
            actor_uris: List of actor URIs.

        Returns:
            List of (inbox_url, actor_uri) tuples.
        """
        result = []

        for actor_uri in actor_uris:
            # Skip AS_PUBLIC
            if "activitystreams#Public" in actor_uri:
                continue

            # Check local cache first
            remote_actor = (
                self.db.query(ActivityPubRemoteActor)
                .filter(ActivityPubRemoteActor.actor_uri == actor_uri)
                .first()
            )

            if remote_actor and remote_actor.inbox_url:
                result.append((remote_actor.inbox_url, actor_uri))
            else:
                # Fetch actor profile to get inbox
                inbox_url = await self._fetch_actor_inbox(actor_uri)
                if inbox_url:
                    result.append((inbox_url, actor_uri))

        return result

    async def _fetch_actor_inbox(self, actor_uri: str) -> Optional[str]:
        """Fetch actor's inbox URL from their profile.

        Args:
            actor_uri: Actor URI to fetch.

        Returns:
            Inbox URL or None.
        """
        # SSRF guard: ``actor_uri`` can come from untrusted inbound
        # activities (e.g. an attacker's server advertising a fake actor).
        # Reject before making any outbound HTTP request.
        from modules.security.url_validator import validate_url_for_ssrf

        is_valid, ssrf_err = validate_url_for_ssrf(actor_uri)
        if not is_valid:
            logger.warning(
                "Refusing to fetch actor profile: SSRF guard rejected %s (%s)",
                actor_uri,
                ssrf_err,
            )
            return None

        try:
            response = await self.http_client.get(
                actor_uri,
                headers={"Accept": AP_CONTENT_TYPE},
            )
            response.raise_for_status()

            data = response.json()
            inbox_url = data.get("inbox")

            # Cache the remote actor
            if inbox_url:
                await self._cache_remote_actor(actor_uri, data)

            return inbox_url

        except Exception as e:
            logger.error(f"Failed to fetch inbox for {actor_uri}: {e}")
            return None

    async def _cache_remote_actor(self, actor_uri: str, data: dict) -> None:
        """Cache remote actor profile.

        Args:
            actor_uri: Actor URI.
            data: Actor profile data.
        """
        parsed = urlparse(actor_uri)
        instance_domain = parsed.netloc

        # Check for existing
        existing = (
            self.db.query(ActivityPubRemoteActor)
            .filter(ActivityPubRemoteActor.actor_uri == actor_uri)
            .first()
        )

        if existing:
            # Update existing
            existing.actor_type = data.get("type")
            existing.preferred_username = data.get("preferredUsername")
            existing.display_name = data.get("name")
            existing.summary = data.get("summary")
            existing.inbox_url = data.get("inbox")
            existing.outbox_url = data.get("outbox")
            existing.shared_inbox_url = data.get("endpoints", {}).get("sharedInbox")
            existing.fetched_at = datetime.now(timezone.utc)
            existing.expires_at = datetime.now(timezone.utc) + timedelta(hours=24)

            public_key = data.get("publicKey", {})
            if public_key:
                existing.public_key_pem = public_key.get("publicKeyPem")
                existing.key_id = public_key.get("id")

            icon = data.get("icon")
            if isinstance(icon, dict):
                existing.avatar_url = icon.get("url")

        else:
            # Create new
            public_key = data.get("publicKey", {})
            icon = data.get("icon")

            remote_actor = ActivityPubRemoteActor(
                actor_uri=actor_uri,
                actor_type=data.get("type"),
                preferred_username=data.get("preferredUsername"),
                display_name=data.get("name"),
                summary=data.get("summary"),
                inbox_url=data.get("inbox"),
                outbox_url=data.get("outbox"),
                shared_inbox_url=data.get("endpoints", {}).get("sharedInbox"),
                public_key_pem=public_key.get("publicKeyPem") if public_key else None,
                key_id=public_key.get("id") if public_key else None,
                avatar_url=icon.get("url") if isinstance(icon, dict) else None,
                instance_domain=instance_domain,
                fetched_at=datetime.now(timezone.utc),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            )
            self.db.add(remote_actor)

        self.db.commit()

    def get_pending_deliveries(self, limit: int = 100) -> list[ActivityPubDelivery]:
        """Get deliveries ready for retry.

        Args:
            limit: Maximum number of deliveries to return.

        Returns:
            List of delivery records.
        """
        now = datetime.now(timezone.utc)
        return (
            self.db.query(ActivityPubDelivery)
            .filter(
                ActivityPubDelivery.status == "pending",
                ActivityPubDelivery.next_attempt_at <= now,
            )
            .order_by(ActivityPubDelivery.next_attempt_at)
            .limit(limit)
            .all()
        )

    def get_delivery_stats(self, actor: Optional[ActivityPubActor] = None) -> dict:
        """Get delivery statistics.

        Args:
            actor: Optional actor to filter by.

        Returns:
            Statistics dict.
        """
        from sqlalchemy import func

        query = self.db.query(
            ActivityPubDelivery.status,
            func.count(ActivityPubDelivery.id),
        )

        if actor:
            query = query.join(ActivityPubOutbox).filter(
                ActivityPubOutbox.sender_actor_id == actor.id
            )

        query = query.group_by(ActivityPubDelivery.status)

        stats = {
            "pending": 0,
            "delivered": 0,
            "failed": 0,
            "abandoned": 0,
        }

        for status, count in query.all():
            stats[status] = count

        stats["total"] = sum(stats.values())
        return stats

    async def close(self) -> None:
        """Close HTTP client."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None
        await self.signature_service.close()
