"""
Embed Metadata Service

Fetches and stores oEmbed metadata for embedded content URLs (YouTube, Twitter,
Spotify, etc.) to enable rich previews without iframe rendering.
"""

import logging
import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlencode

import httpx
from sqlalchemy.orm import Session

from modules.models import (
    EmbedMetadata,
    EmbedReference,
    FileRecord,
)

logger = logging.getLogger(__name__)


_INT_RE = re.compile(r"-?\d+")


def _coerce_int_or_none(value: Any) -> Optional[int]:
    """oEmbed responses can include responsive width/height values like ``"100%"``,
    ``"auto"``, percentages, floats, or even strings with units (``"560px"``).
    Storing any of those into ``EmbedMetadata.width / .height`` (both integer
    columns) crashed the INSERT with a Postgres ``InvalidTextRepresentation``
    error and rolled back the whole oEmbed-fetch transaction.

    Coerce to int when possible; return ``None`` for unparseable / fractional /
    percentage values so the column ends up NULL rather than the request fails.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        # Reject percentage / responsive values outright.
        if "%" in s:
            return None
        # Extract first integer if the value has a unit suffix (e.g. "560px").
        m = _INT_RE.search(s)
        if m is None:
            return None
        try:
            return int(m.group(0))
        except (ValueError, TypeError):
            return None
    return None


class EmbedMetadataService:
    """
    Service for fetching and managing oEmbed metadata for embedded content.

    Features:
    - Deduplication: Same URL across multiple content items = single fetch
    - Provider detection: Automatic identification of embed provider
    - oEmbed fetching: Retrieves metadata from provider endpoints
    - Retry logic: Handles transient failures with backoff
    """

    # HTTP request timeout in seconds
    FETCH_TIMEOUT = 15.0

    # User agent for requests
    USER_AGENT = "LaborForge-EmbedMetadata/1.0 (+https://laborforge.io)"

    # oEmbed endpoint URLs
    OEMBED_ENDPOINTS = {
        'youtube': 'https://www.youtube.com/oembed',
        'vimeo': 'https://vimeo.com/api/oembed.json',
        'twitter': 'https://publish.twitter.com/oembed',
        'spotify': 'https://open.spotify.com/oembed',
        'soundcloud': 'https://soundcloud.com/oembed',
        'tiktok': 'https://www.tiktok.com/oembed',
        'instagram': 'https://graph.facebook.com/v10.0/instagram_oembed',
        'loom': 'https://www.loom.com/v1/oembed',
        'figma': 'https://www.figma.com/api/oembed',
        'codepen': 'https://codepen.io/api/oembed',
    }

    # Providers that don't support oEmbed but we can still track
    NON_OEMBED_PROVIDERS = {'twitch', 'notion', 'google_drive', 'github_gist'}

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the embed metadata service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID for multi-tenancy
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._http_client = None

    @property
    def http_client(self) -> httpx.AsyncClient:
        """Lazy-initialize HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=self.FETCH_TIMEOUT,
                follow_redirects=True,
                max_redirects=3,
                headers={
                    "User-Agent": self.USER_AGENT,
                    "Accept": "application/json",
                },
            )
        return self._http_client

    async def close(self):
        """Close the HTTP client."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    def _compute_url_hash(self, url: str) -> str:
        """Compute SHA-256 hash of URL for deduplication."""
        return hashlib.sha256(url.encode()).hexdigest()

    async def get_or_create_metadata(
        self,
        url: str,
        provider: str,
        url_hash: Optional[str] = None,
        domain: Optional[str] = None,
    ) -> Tuple[EmbedMetadata, bool]:
        """
        Get existing metadata or create a new record for the URL.

        Args:
            url: External URL
            provider: Embed provider name (youtube, twitter, etc.)
            url_hash: Pre-computed URL hash (optional)
            domain: URL domain (optional)

        Returns:
            Tuple of (metadata, created) where created is True if new
        """
        if url_hash is None:
            url_hash = self._compute_url_hash(url)

        if domain is None:
            parsed = urlparse(url)
            domain = parsed.netloc

        # Check for existing metadata
        existing = self.db.query(EmbedMetadata).filter(
            EmbedMetadata.ecosystem_id == self.ecosystem_id,
            EmbedMetadata.url_hash == url_hash,
        ).first()

        if existing:
            return existing, False

        # Create new metadata record
        metadata = EmbedMetadata(
            ecosystem_id=self.ecosystem_id,
            external_url=url,
            url_hash=url_hash,
            url_domain=domain,
            provider_name=provider,
            status="pending",
        )
        self.db.add(metadata)
        self.db.commit()
        self.db.refresh(metadata)

        return metadata, True

    async def create_reference(
        self,
        source_file_id: int,
        metadata_id: int,
        context_type: Optional[str] = None,
        position: Optional[int] = None,
    ) -> EmbedReference:
        """
        Create a reference linking source content to embed metadata.

        Args:
            source_file_id: ID of the source FileRecord
            metadata_id: ID of the EmbedMetadata
            context_type: Type of reference (e.g., 'markdown_link', 'raw_url')
            position: Position in the source content

        Returns:
            The created EmbedReference
        """
        reference = EmbedReference(
            source_file_id=source_file_id,
            metadata_id=metadata_id,
            context_type=context_type,
            position_in_content=position,
        )
        self.db.add(reference)
        self.db.commit()
        self.db.refresh(reference)
        return reference

    async def fetch_oembed(self, metadata_id: int) -> Dict[str, Any]:
        """
        Fetch oEmbed metadata from the provider endpoint.

        Args:
            metadata_id: ID of the EmbedMetadata to process

        Returns:
            Dict with success status and details
        """
        metadata = self.db.query(EmbedMetadata).filter(
            EmbedMetadata.id == metadata_id
        ).first()

        if not metadata:
            return {"success": False, "error": "Metadata not found"}

        if metadata.status == "completed":
            return {"success": True, "status": "already_completed"}

        provider = metadata.provider_name

        # Check if provider supports oEmbed
        if provider not in self.OEMBED_ENDPOINTS:
            if provider in self.NON_OEMBED_PROVIDERS:
                metadata.status = "unsupported"
                metadata.failure_reason = f"Provider {provider} does not support oEmbed"
                self.db.commit()
                return {"success": False, "status": "unsupported", "error": "No oEmbed support"}
            else:
                metadata.status = "unsupported"
                metadata.failure_reason = f"Unknown provider: {provider}"
                self.db.commit()
                return {"success": False, "status": "unsupported", "error": "Unknown provider"}

        # Update status to fetching
        metadata.status = "fetching"
        self.db.commit()

        try:
            endpoint = self.OEMBED_ENDPOINTS[provider]

            # Build oEmbed request URL
            params = {
                "url": metadata.external_url,
                "format": "json",
            }

            # Some providers need specific parameters
            if provider == "youtube":
                params["maxwidth"] = 800
                params["maxheight"] = 600
            elif provider == "twitter":
                params["omit_script"] = "true"
                params["hide_thread"] = "false"

            request_url = f"{endpoint}?{urlencode(params)}"

            # Fetch oEmbed data
            response = await self.http_client.get(request_url)
            response.raise_for_status()

            oembed_data = response.json()

            # Update metadata with oEmbed response
            metadata.embed_type = oembed_data.get("type")
            metadata.title = oembed_data.get("title")
            metadata.author_name = oembed_data.get("author_name")
            metadata.author_url = oembed_data.get("author_url")
            metadata.provider_url = oembed_data.get("provider_url")
            metadata.thumbnail_url = oembed_data.get("thumbnail_url")
            metadata.thumbnail_width = _coerce_int_or_none(oembed_data.get("thumbnail_width"))
            metadata.thumbnail_height = _coerce_int_or_none(oembed_data.get("thumbnail_height"))
            metadata.width = _coerce_int_or_none(oembed_data.get("width"))
            metadata.height = _coerce_int_or_none(oembed_data.get("height"))

            # Extract duration if available (some providers include it)
            if "duration" in oembed_data:
                metadata.duration_seconds = _coerce_int_or_none(oembed_data.get("duration"))

            # Store full response
            metadata.oembed_response = oembed_data
            metadata.status = "completed"
            metadata.fetched_at = datetime.now(timezone.utc)
            self.db.commit()

            return {
                "success": True,
                "status": "completed",
                "title": metadata.title,
                "thumbnail_url": metadata.thumbnail_url,
                "embed_type": metadata.embed_type,
            }

        except httpx.HTTPStatusError as e:
            metadata.status = "failed"
            metadata.failure_reason = f"HTTP {e.response.status_code}"
            metadata.retry_count = (metadata.retry_count or 0) + 1
            metadata.last_retry_at = datetime.now(timezone.utc)
            self.db.commit()
            return {"success": False, "error": f"HTTP {e.response.status_code}", "status": "failed"}

        except httpx.TimeoutException:
            metadata.status = "failed"
            metadata.failure_reason = "Request timeout"
            metadata.retry_count = (metadata.retry_count or 0) + 1
            metadata.last_retry_at = datetime.now(timezone.utc)
            self.db.commit()
            return {"success": False, "error": "Request timeout", "status": "failed"}

        except Exception as e:
            logger.error(f"Failed to fetch oEmbed for {metadata_id}: {e}")
            metadata.status = "failed"
            metadata.failure_reason = str(e)[:500]
            metadata.retry_count = (metadata.retry_count or 0) + 1
            metadata.last_retry_at = datetime.now(timezone.utc)
            self.db.commit()
            return {"success": False, "error": str(e), "status": "failed"}

    async def process_embed_urls(
        self,
        embed_urls: List[Dict[str, Any]],
        source_file_id: int,
    ) -> Dict[str, Any]:
        """
        Process a list of embed URLs from content extraction.

        Creates metadata records and references for each URL. Does not fetch
        oEmbed data - that happens asynchronously via Celery.

        Args:
            embed_urls: List of URL info dicts from ContentExtractionService
            source_file_id: ID of the source FileRecord

        Returns:
            Summary of processing results
        """
        results = {
            "total_urls": len(embed_urls),
            "new_metadata": 0,
            "existing_metadata": 0,
            "references_created": 0,
            "unsupported": 0,
            "metadata_ids": [],
        }

        for url_info in embed_urls:
            url = url_info.get("url")
            provider = url_info.get("provider")

            if not url or not provider:
                continue

            # Get or create metadata
            metadata, created = await self.get_or_create_metadata(
                url=url,
                provider=provider,
                url_hash=url_info.get("url_hash"),
                domain=url_info.get("domain"),
            )

            if created:
                results["new_metadata"] += 1
            else:
                results["existing_metadata"] += 1

            results["metadata_ids"].append(metadata.id)

            # Create reference
            await self.create_reference(
                source_file_id=source_file_id,
                metadata_id=metadata.id,
                context_type=url_info.get("context_type", "markdown_link"),
                position=url_info.get("position"),
            )
            results["references_created"] += 1

        return results

    async def get_pending_metadata(self, limit: int = 100) -> List[EmbedMetadata]:
        """
        Get pending metadata records that need oEmbed fetching.

        Args:
            limit: Maximum number of records to return

        Returns:
            List of EmbedMetadata objects
        """
        return self.db.query(EmbedMetadata).filter(
            EmbedMetadata.ecosystem_id == self.ecosystem_id,
            EmbedMetadata.status == "pending",
            EmbedMetadata.provider_name.in_(list(self.OEMBED_ENDPOINTS.keys())),
        ).limit(limit).all()

    async def get_failed_metadata(self, max_retries: int = 3, limit: int = 100) -> List[EmbedMetadata]:
        """
        Get failed metadata records that can be retried.

        Args:
            max_retries: Maximum retry count to consider
            limit: Maximum number of records to return

        Returns:
            List of EmbedMetadata objects eligible for retry
        """
        return self.db.query(EmbedMetadata).filter(
            EmbedMetadata.ecosystem_id == self.ecosystem_id,
            EmbedMetadata.status == "failed",
            EmbedMetadata.retry_count < max_retries,
            EmbedMetadata.provider_name.in_(list(self.OEMBED_ENDPOINTS.keys())),
        ).limit(limit).all()

    async def get_embeds_for_content(self, file_id: int) -> List[Dict[str, Any]]:
        """
        Get all embed metadata for a content file.

        Args:
            file_id: The source file ID

        Returns:
            List of embed metadata dictionaries
        """
        references = self.db.query(EmbedReference).filter(
            EmbedReference.source_file_id == file_id
        ).all()

        embeds = []
        for ref in references:
            metadata = ref.embed
            if metadata and metadata.status == "completed":
                embeds.append({
                    "url": metadata.external_url,
                    "provider": metadata.provider_name,
                    "embed_type": metadata.embed_type,
                    "title": metadata.title,
                    "author_name": metadata.author_name,
                    "thumbnail_url": metadata.thumbnail_url,
                    "duration_seconds": metadata.duration_seconds,
                    "position": ref.position_in_content,
                })

        return embeds
