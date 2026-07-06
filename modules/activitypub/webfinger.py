"""
WebFinger Resolution

Implements WebFinger (RFC 7033) for ActivityPub actor discovery.
WebFinger allows federated servers to discover actor URIs from usernames.

Reference: https://webfinger.net/
"""

import logging
import re
from typing import Optional

from sqlalchemy.orm import Session

from .models import WebFingerLink, WebFingerResponse

logger = logging.getLogger(__name__)


class WebFingerService:
    """WebFinger resolution service."""

    # Pattern for acct: URI (acct:username@domain)
    ACCT_PATTERN = re.compile(r"^acct:([^@]+)@(.+)$")

    def __init__(self, db: Session, domain: str = "laborforge.io"):
        """Initialize WebFinger service.

        Args:
            db: Database session.
            domain: Instance domain.
        """
        self.db = db
        self.domain = domain
        self.base_url = f"https://{domain}"

    def _get_actor_model(self):
        """Get ActivityPubActor model (lazy import to avoid circular deps)."""
        from modules.models import ActivityPubActor
        return ActivityPubActor

    def resolve(self, resource: str) -> Optional[WebFingerResponse]:
        """Resolve a WebFinger resource query.

        Args:
            resource: The resource to look up (acct:user@domain or URL).

        Returns:
            WebFingerResponse or None if not found.
        """
        if resource.startswith("acct:"):
            return self._resolve_acct(resource)
        elif resource.startswith("https://") or resource.startswith("http://"):
            return self._resolve_url(resource)
        else:
            logger.warning(f"Unsupported WebFinger resource format: {resource}")
            return None

    def _resolve_acct(self, resource: str) -> Optional[WebFingerResponse]:
        """Resolve acct: URI to WebFinger response.

        Args:
            resource: acct:username@domain URI.

        Returns:
            WebFingerResponse or None.
        """
        match = self.ACCT_PATTERN.match(resource)
        if not match:
            logger.warning(f"Invalid acct URI: {resource}")
            return None

        username = match.group(1)
        domain = match.group(2)

        # Only respond for our domain
        if domain.lower() != self.domain.lower():
            logger.debug(f"WebFinger request for external domain: {domain}")
            return None

        ActivityPubActor = self._get_actor_model()

        # Look up actor by preferred_username
        actor = self.db.query(ActivityPubActor).filter(
            ActivityPubActor.preferred_username == username,
            ActivityPubActor.federation_enabled == True,
        ).first()

        if not actor:
            logger.debug(f"No actor found for username: {username}")
            return None

        return self._build_response(actor, resource)

    def _resolve_url(self, resource: str) -> Optional[WebFingerResponse]:
        """Resolve URL to WebFinger response.

        Args:
            resource: Full URL to actor.

        Returns:
            WebFingerResponse or None.
        """
        # Check if URL is for our domain
        if not resource.startswith(self.base_url):
            logger.debug(f"WebFinger request for external URL: {resource}")
            return None

        ActivityPubActor = self._get_actor_model()

        # Look up actor by AP ID
        actor = self.db.query(ActivityPubActor).filter(
            ActivityPubActor.ap_id == resource,
            ActivityPubActor.federation_enabled == True,
        ).first()

        if not actor:
            logger.debug(f"No actor found for URL: {resource}")
            return None

        # Build acct: subject
        subject = f"acct:{actor.preferred_username}@{self.domain}"
        return self._build_response(actor, subject)

    def _build_response(
        self,
        actor: "ActivityPubActor",
        subject: str
    ) -> WebFingerResponse:
        """Build WebFinger response for an actor.

        Args:
            actor: ActivityPubActor instance.
            subject: The subject URI for the response.

        Returns:
            WebFingerResponse instance.
        """
        # Build aliases
        aliases = [actor.ap_id]

        # Add profile URL as alias
        if actor.actor_type == "agent":
            profile_url = f"{self.base_url}/agents/{actor.preferred_username}"
        elif actor.actor_type == "user":
            profile_url = f"{self.base_url}/users/{actor.preferred_username}"
        elif actor.actor_type == "ecosystem":
            profile_url = f"{self.base_url}/ecosystem/{actor.preferred_username}"
        else:
            profile_url = actor.ap_id

        if profile_url != actor.ap_id:
            aliases.append(profile_url)

        # Build links
        links = [
            # ActivityPub actor (self link)
            WebFingerLink(
                rel="self",
                type="application/activity+json",
                href=actor.ap_id,
            ),
            # HTML profile page
            WebFingerLink(
                rel="http://webfinger.net/rel/profile-page",
                type="text/html",
                href=profile_url,
            ),
        ]

        # Add A2A link for agents (dual-protocol discovery)
        if actor.actor_type == "agent":
            from modules.models import Agent
            agent = self.db.query(Agent).get(actor.actor_id)
            if agent:
                links.append(WebFingerLink(
                    rel="https://google.github.io/a2a",
                    type="application/json",
                    href=f"{self.base_url}/a2a/v1/skills/agent:{agent.slug}",
                ))

        # Add subscribe link (for remote following)
        links.append(WebFingerLink(
            rel="http://ostatus.org/schema/1.0/subscribe",
            template=f"{self.base_url}/authorize_interaction?uri={{uri}}",
        ))

        return WebFingerResponse(
            subject=subject,
            aliases=aliases,
            links=links,
        )

    def resolve_remote(self, username: str, domain: str) -> Optional[str]:
        """Resolve a remote actor via WebFinger.

        Args:
            username: The username to look up.
            domain: The remote domain.

        Returns:
            Actor URI or None.
        """
        import httpx

        webfinger_url = f"https://{domain}/.well-known/webfinger"
        resource = f"acct:{username}@{domain}"

        try:
            response = httpx.get(
                webfinger_url,
                params={"resource": resource},
                headers={"Accept": "application/jrd+json"},
                timeout=10.0,
                follow_redirects=True,
            )
            response.raise_for_status()

            data = response.json()
            links = data.get("links", [])

            # Find self link
            for link in links:
                if link.get("rel") == "self" and "activity" in link.get("type", ""):
                    return link.get("href")

            logger.warning(f"No ActivityPub self link in WebFinger for {resource}")
            return None

        except Exception as e:
            logger.error(f"WebFinger lookup failed for {resource}: {e}")
            return None
