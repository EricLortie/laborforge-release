"""
External Asset Service

Downloads external images/assets from uploaded content and stores them locally
for reliability and performance. Handles deduplication across content items.
"""

import asyncio
import hashlib
import io
import ipaddress
import logging
import re
import socket
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from modules.models import (
    ExternalAssetMapping,
    ExternalAssetReference,
    FileRecord,
    Content,
)
from modules.services.file_storage_service import FileStorageService
from modules.services.image_variant_processor import ImageVariantProcessor

logger = logging.getLogger(__name__)


class BlockedHostError(Exception):
    """Raised mid-fetch when a request (the initial URL or a redirect target)
    resolves to a non-public IP — the SSRF backstop for the asset fetcher."""


class ExternalAssetService:
    """
    Service for downloading and localizing external assets from content.

    Features:
    - Deduplication: Same URL across multiple content items = single download
    - Safety checks: Blocked domains, size limits, timeout handling
    - Variant generation: Creates optimized image variants after download
    - Content rewriting: Replaces external URLs with local resource URLs
    """

    # HTTP request timeout in seconds
    FETCH_TIMEOUT = 30.0

    # Maximum file size to download (50MB)
    MAX_DOWNLOAD_SIZE = 50 * 1024 * 1024

    # User agent for requests
    USER_AGENT = "LaborForge-AssetLocalization/1.0 (+https://laborforge.io)"

    # Hostnames that always point at internal/metadata endpoints. IP-literal
    # internal addresses (loopback, RFC1918, link-local incl. 169.254 cloud
    # metadata, the full Docker 172.16/12 range, IPv6) are caught structurally
    # by `_ip_is_public`, not listed here. Public hostnames that *resolve* to
    # an internal IP are caught by `_block_ssrf_hook` on every request/redirect.
    BLOCKED_HOSTNAMES = frozenset([
        "localhost",
        "metadata.google.internal",
        "metadata",
        "metadata.goog",
    ])

    # Platform domains we refuse to hotlink/scrape (huge files, auth walls,
    # rate limits). This is a product policy, distinct from the SSRF guard
    # above — public-but-unwanted hosts are skipped before download.
    BLOCKED_PLATFORMS = frozenset([
        # Video platforms (would download huge files or face authentication)
        "youtube.com",
        "youtu.be",
        "vimeo.com",
        "dailymotion.com",
        # Social platforms (authentication required, rate limited)
        "twitter.com",
        "x.com",
        "facebook.com",
        "instagram.com",
        "tiktok.com",
    ])

    # Allowed image content types
    ALLOWED_CONTENT_TYPES = frozenset([
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/svg+xml",
        "image/bmp",
    ])

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the external asset service.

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
                max_redirects=5,
                headers={
                    "User-Agent": self.USER_AGENT,
                    "Accept": "image/*,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                },
                # SSRF backstop: validate the host of EVERY request, incl.
                # redirect targets, so a 3xx to an internal address is blocked.
                event_hooks={"request": [self._block_ssrf_hook]},
            )
        return self._http_client

    async def close(self):
        """Close the HTTP client."""
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    @staticmethod
    def _ip_is_public(addr) -> bool:
        """True only for ordinary public IPs. Rejects loopback, RFC1918,
        link-local (169.254/16 cloud metadata + IPv6 fe80::/10), unique-local,
        reserved, multicast, and unspecified — IPv4 and IPv6 alike."""
        return not (
            addr.is_private
            or addr.is_loopback
            or addr.is_link_local
            or addr.is_reserved
            or addr.is_multicast
            or addr.is_unspecified
        )

    def _is_blocked_domain(self, url: str) -> bool:
        """Sync gate run before download. Two independent purposes:

        1. SSRF fast-path: reject internal/loopback/link-local IP *literals*
           (incl. cloud metadata 169.254/16, full Docker 172.16/12, IPv6 ::1)
           and known-internal hostnames. Hostnames that need DNS are resolved
           by `_block_ssrf_hook`, which also re-checks every redirect hop.
        2. Hotlink prevention: reject social/video platforms we shouldn't
           scrape (YouTube, Twitter/X, etc.) — a product policy, not security.
        """
        try:
            host = (urlparse(url).hostname or "").lower()
            if not host:
                return True

            # (1) SSRF: internal hostnames + internal IP literals.
            if host in self.BLOCKED_HOSTNAMES:
                return True
            try:
                return not self._ip_is_public(ipaddress.ip_address(host))
            except ValueError:
                # Not an IP literal — a hostname. DNS resolution is deferred to
                # the async request hook; fall through to the platform check.
                pass

            # (2) Hotlink prevention: platform denylist (host or subdomain).
            for blocked in self.BLOCKED_PLATFORMS:
                if host == blocked or host.endswith("." + blocked):
                    return True

            return False
        except Exception:
            return True  # fail closed

    async def _host_is_public(self, host: Optional[str]) -> bool:
        """Resolve `host` and require EVERY resolved IP be public. Catches
        DNS-rebinding (a public name with an internal A/AAAA record) and
        internal hostnames. Fail-closed on any resolution error."""
        if not host:
            return False
        host = host.strip("[]").lower()
        if host in self.BLOCKED_HOSTNAMES:
            return False
        try:
            return self._ip_is_public(ipaddress.ip_address(host))
        except ValueError:
            pass  # not an IP literal — resolve it
        try:
            infos = await asyncio.get_event_loop().getaddrinfo(
                host, None, type=socket.SOCK_STREAM
            )
        except Exception:
            return False
        if not infos:
            return False
        for info in infos:
            ip_str = info[4][0].split("%")[0]
            try:
                if not self._ip_is_public(ipaddress.ip_address(ip_str)):
                    return False
            except ValueError:
                return False
        return True

    async def _block_ssrf_hook(self, request: "httpx.Request") -> None:
        """httpx request event hook: runs for the initial request AND every
        redirect, so a redirect to an internal address can't slip past."""
        if not await self._host_is_public(request.url.host):
            raise BlockedHostError(str(request.url.host))

    def _compute_url_hash(self, url: str) -> str:
        """Compute SHA-256 hash of URL for deduplication."""
        return hashlib.sha256(url.encode()).hexdigest()

    async def get_or_create_mapping(
        self,
        url: str,
        url_hash: Optional[str] = None,
        domain: Optional[str] = None,
    ) -> Tuple[ExternalAssetMapping, bool]:
        """
        Get existing mapping or create a new one for the URL.

        Args:
            url: External URL
            url_hash: Pre-computed URL hash (optional)
            domain: URL domain (optional)

        Returns:
            Tuple of (mapping, created) where created is True if new
        """
        if url_hash is None:
            url_hash = self._compute_url_hash(url)

        if domain is None:
            parsed = urlparse(url)
            domain = parsed.netloc

        # Check for existing mapping
        existing = self.db.query(ExternalAssetMapping).filter(
            ExternalAssetMapping.ecosystem_id == self.ecosystem_id,
            ExternalAssetMapping.url_hash == url_hash,
        ).first()

        if existing:
            return existing, False

        # Create new mapping
        mapping = ExternalAssetMapping(
            ecosystem_id=self.ecosystem_id,
            external_url=url,
            url_hash=url_hash,
            url_domain=domain,
            status="pending",
        )
        self.db.add(mapping)
        self.db.commit()
        self.db.refresh(mapping)

        return mapping, True

    async def create_reference(
        self,
        source_file_id: int,
        mapping_id: int,
        context_type: Optional[str] = None,
        alt_text: Optional[str] = None,
        position: Optional[int] = None,
    ) -> ExternalAssetReference:
        """
        Create a reference linking source content to an asset mapping.

        Args:
            source_file_id: ID of the source FileRecord
            mapping_id: ID of the ExternalAssetMapping
            context_type: Type of reference (e.g., 'markdown_image', 'html_img')
            alt_text: Alt text from the image reference
            position: Position in the source content

        Returns:
            The created ExternalAssetReference
        """
        reference = ExternalAssetReference(
            source_file_id=source_file_id,
            mapping_id=mapping_id,
            context_type=context_type,
            alt_text=alt_text,
            position_in_content=position,
        )
        self.db.add(reference)
        self.db.commit()
        self.db.refresh(reference)
        return reference

    async def download_asset(self, mapping_id: int, generate_variants: bool = True) -> Dict[str, Any]:
        """
        Download an external asset and store it locally.

        Args:
            mapping_id: ID of the ExternalAssetMapping to process
            generate_variants: Whether to generate image variants

        Returns:
            Dict with success status and details
        """
        mapping = self.db.query(ExternalAssetMapping).filter(
            ExternalAssetMapping.id == mapping_id
        ).first()

        if not mapping:
            return {"success": False, "error": "Mapping not found"}

        if mapping.status == "completed":
            return {"success": True, "status": "already_completed", "file_id": mapping.local_file_id}

        # Check if domain is blocked
        if self._is_blocked_domain(mapping.external_url):
            mapping.status = "skipped"
            mapping.failure_reason = "Domain blocked"
            self.db.commit()
            return {"success": False, "error": "Domain blocked", "status": "skipped"}

        # Update status to downloading
        mapping.status = "downloading"
        self.db.commit()

        try:
            # Fetch the asset
            response = await self.http_client.get(mapping.external_url)
            response.raise_for_status()

            # Check content type
            content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type not in self.ALLOWED_CONTENT_TYPES:
                mapping.status = "skipped"
                mapping.failure_reason = f"Invalid content type: {content_type}"
                self.db.commit()
                return {"success": False, "error": f"Invalid content type: {content_type}", "status": "skipped"}

            # Check size
            content_length = len(response.content)
            if content_length > self.MAX_DOWNLOAD_SIZE:
                mapping.status = "skipped"
                mapping.failure_reason = f"File too large: {content_length} bytes"
                self.db.commit()
                return {"success": False, "error": "File too large", "status": "skipped"}

            # Store metadata
            mapping.detected_content_type = content_type
            mapping.detected_size_bytes = content_length

            # Generate filename from URL
            parsed = urlparse(mapping.external_url)
            filename = parsed.path.split("/")[-1] or "asset"
            if not any(filename.lower().endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp"]):
                # Add extension based on content type
                ext_map = {
                    "image/jpeg": ".jpg",
                    "image/jpg": ".jpg",
                    "image/png": ".png",
                    "image/gif": ".gif",
                    "image/webp": ".webp",
                    "image/svg+xml": ".svg",
                    "image/bmp": ".bmp",
                }
                filename += ext_map.get(content_type, ".jpg")

            # Upload via FileStorageService
            storage_service = FileStorageService(self.db, self.ecosystem_id)
            file_data = io.BytesIO(response.content)

            upload_result = await storage_service.upload_file(
                file_data=file_data,
                filename=filename,
                content_type=content_type,
                kind="localized_asset",
            )

            if not upload_result.get("success"):
                mapping.status = "failed"
                mapping.failure_reason = upload_result.get("error_message", "Upload failed")
                mapping.retry_count = (mapping.retry_count or 0) + 1
                mapping.last_retry_at = datetime.now(timezone.utc)
                self.db.commit()
                return {"success": False, "error": upload_result.get("error_message"), "status": "failed"}

            # Update mapping with file reference
            mapping.local_file_id = upload_result["file_id"]
            mapping.status = "completed"
            mapping.downloaded_at = datetime.now(timezone.utc)
            self.db.commit()

            result = {
                "success": True,
                "status": "completed",
                "file_id": upload_result["file_id"],
                "canonical_key": upload_result["canonical_key"],
                "content_type": content_type,
                "size_bytes": content_length,
            }

            # Generate image variants
            if generate_variants and content_type in self.ALLOWED_CONTENT_TYPES and content_type != "image/svg+xml":
                try:
                    processor = ImageVariantProcessor(self.ecosystem_id)
                    variants = await processor.process_variants(
                        image_bytes=response.content,
                        input_content_type=content_type,
                    )

                    if variants:
                        # Store variants
                        base_name = filename.rsplit('.', 1)[0] if '.' in filename else filename
                        for size_name, variant in variants.items():
                            variant_key = f"{upload_result['canonical_key'].rsplit('.', 1)[0]}_{size_name}.webp"
                            variant_filename = f"{base_name}_{size_name}.webp"
                            variant_data = io.BytesIO(variant.bytes_data)

                            await storage_service.upload_file_with_canonical_key(
                                file_data=variant_data,
                                canonical_key=variant_key,
                                filename=variant_filename,
                                content_type=variant.content_type,
                            )

                        result["variants_generated"] = list(variants.keys())

                except Exception as e:
                    logger.warning(f"Failed to generate variants for asset {mapping_id}: {e}")
                    result["variant_error"] = str(e)

            return result

        except BlockedHostError as e:
            # SSRF guard fired during the fetch (host or a redirect hop resolved
            # to a non-public IP). Permanent policy block, not a transient error,
            # so skip without retry — mirrors the up-front "Domain blocked" path.
            logger.info("SSRF guard blocked asset fetch to non-public host: %s", e)
            mapping.status = "skipped"
            mapping.failure_reason = "Host resolves to a non-public address"
            self.db.commit()
            return {
                "success": False,
                "error": "Host resolves to a non-public address",
                "status": "skipped",
            }

        except httpx.HTTPStatusError as e:
            mapping.status = "failed"
            mapping.failure_reason = f"HTTP {e.response.status_code}"
            mapping.retry_count = (mapping.retry_count or 0) + 1
            mapping.last_retry_at = datetime.now(timezone.utc)
            self.db.commit()
            return {"success": False, "error": f"HTTP {e.response.status_code}", "status": "failed"}

        except httpx.TimeoutException:
            mapping.status = "failed"
            mapping.failure_reason = "Request timeout"
            mapping.retry_count = (mapping.retry_count or 0) + 1
            mapping.last_retry_at = datetime.now(timezone.utc)
            self.db.commit()
            return {"success": False, "error": "Request timeout", "status": "failed"}

        except Exception as e:
            logger.error(f"Failed to download asset {mapping_id}: {e}")
            mapping.status = "failed"
            mapping.failure_reason = str(e)[:500]
            mapping.retry_count = (mapping.retry_count or 0) + 1
            mapping.last_retry_at = datetime.now(timezone.utc)
            self.db.commit()
            return {"success": False, "error": str(e), "status": "failed"}

    async def rewrite_content_urls(self, content: str, file_id: int) -> Tuple[str, int]:
        """
        Rewrite external URLs in content to use local resource URLs.

        Args:
            content: The content text (markdown or HTML)
            file_id: The source file ID

        Returns:
            Tuple of (rewritten_content, replacement_count)
        """
        # Get all completed mappings for references from this file
        references = self.db.query(ExternalAssetReference).filter(
            ExternalAssetReference.source_file_id == file_id
        ).all()

        if not references:
            return content, 0

        # Build URL -> local URL mapping
        url_replacements = {}
        for ref in references:
            mapping = ref.mapping
            if mapping and mapping.status == "completed" and mapping.local_file:
                # Build local URL
                local_url = f"/api/images/{mapping.local_file.canonical_key}"
                url_replacements[mapping.external_url] = local_url

        if not url_replacements:
            return content, 0

        # Replace URLs in content
        rewritten = content
        count = 0

        for external_url, local_url in url_replacements.items():
            if external_url in rewritten:
                rewritten = rewritten.replace(external_url, local_url)
                count += 1

        return rewritten, count

    async def process_content_urls(
        self,
        external_urls: List[Dict[str, Any]],
        source_file_id: int,
    ) -> Dict[str, Any]:
        """
        Process a list of external URLs from content extraction.

        Creates mappings and references for each URL. Does not download - that
        happens asynchronously via Celery.

        Args:
            external_urls: List of URL info dicts from ContentExtractionService
            source_file_id: ID of the source FileRecord

        Returns:
            Summary of processing results
        """
        results = {
            "total_urls": len(external_urls),
            "new_mappings": 0,
            "existing_mappings": 0,
            "references_created": 0,
            "skipped_blocked": 0,
            "mapping_ids": [],
        }

        for url_info in external_urls:
            url = url_info.get("url")
            if not url:
                continue

            # Skip blocked domains
            if self._is_blocked_domain(url):
                results["skipped_blocked"] += 1
                continue

            # Get or create mapping
            mapping, created = await self.get_or_create_mapping(
                url=url,
                url_hash=url_info.get("url_hash"),
                domain=url_info.get("domain"),
            )

            if created:
                results["new_mappings"] += 1
            else:
                results["existing_mappings"] += 1

            results["mapping_ids"].append(mapping.id)

            # Create reference
            await self.create_reference(
                source_file_id=source_file_id,
                mapping_id=mapping.id,
                context_type=url_info.get("url_type"),
                alt_text=url_info.get("alt_text"),
                position=url_info.get("position"),
            )
            results["references_created"] += 1

        return results

    async def get_pending_mappings(self, limit: int = 100) -> List[ExternalAssetMapping]:
        """
        Get pending mappings that need to be downloaded.

        Args:
            limit: Maximum number of mappings to return

        Returns:
            List of ExternalAssetMapping objects
        """
        return self.db.query(ExternalAssetMapping).filter(
            ExternalAssetMapping.ecosystem_id == self.ecosystem_id,
            ExternalAssetMapping.status == "pending",
        ).limit(limit).all()

    async def get_failed_mappings(self, max_retries: int = 3, limit: int = 100) -> List[ExternalAssetMapping]:
        """
        Get failed mappings that can be retried.

        Args:
            max_retries: Maximum retry count to consider
            limit: Maximum number of mappings to return

        Returns:
            List of ExternalAssetMapping objects eligible for retry
        """
        return self.db.query(ExternalAssetMapping).filter(
            ExternalAssetMapping.ecosystem_id == self.ecosystem_id,
            ExternalAssetMapping.status == "failed",
            ExternalAssetMapping.retry_count < max_retries,
        ).limit(limit).all()
