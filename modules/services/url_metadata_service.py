"""
URL Metadata Service - Fetch and cache OpenGraph metadata from external URLs.

This service handles:
- Fetching HTML content from URLs
- Parsing OpenGraph meta tags (og:title, og:description, og:image, etc.)
- Fallback to standard HTML tags if OG tags not present
- Redis-based caching with configurable TTL
"""

import asyncio
import ipaddress
import logging
import re
import socket
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class BlockedHostError(Exception):
    """Raised mid-fetch when a request (the initial URL or a redirect target)
    resolves to a non-public IP — the SSRF backstop for the URL fetcher."""


@dataclass
class URLMetadata:
    """Metadata extracted from a URL."""
    url: str
    title: Optional[str] = None
    description: Optional[str] = None
    image_url: Optional[str] = None
    favicon_url: Optional[str] = None
    site_name: Optional[str] = None
    type: str = "website"
    fetch_status: str = "success"
    error_message: Optional[str] = None
    fetched_at: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert to dictionary for storage."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "URLMetadata":
        """Create from dictionary."""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


class URLMetadataService:
    """Service for fetching and caching URL metadata."""

    # Cache TTL in seconds (24 hours)
    CACHE_TTL = 86400

    # HTTP request timeout in seconds
    FETCH_TIMEOUT = 10.0

    # Maximum response size to parse (5MB)
    MAX_RESPONSE_SIZE = 5 * 1024 * 1024

    # User agent for requests
    USER_AGENT = "LaborForge-LinkPreview/1.0 (+https://laborforge.io)"

    # Hostnames that always point at internal/metadata endpoints. IP-literal
    # internal addresses (loopback, RFC1918, link-local incl. 169.254 cloud
    # metadata, IPv6) are caught structurally by `_ip_is_public`, not listed here.
    BLOCKED_HOSTNAMES = frozenset([
        "localhost",
        "metadata.google.internal",
        "metadata",
        "metadata.goog",
    ])

    def __init__(self, redis_client=None):
        """
        Initialize the URL metadata service.

        Args:
            redis_client: Optional Redis client for caching. If None, caching is disabled.
        """
        self.redis = redis_client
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
                    "Accept": "text/html,application/xhtml+xml",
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

    def _get_cache_key(self, url: str) -> str:
        """Generate cache key for URL."""
        return f"url_metadata:{url}"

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
        """Sync fast-path SSRF reject: blocks internal/loopback/link-local IP
        *literals* (incl. cloud metadata 169.254/16, Docker 172.16/12, IPv6 ::1)
        and known-internal hostnames. Hostnames that need DNS are resolved by
        `_block_ssrf_hook`, which also re-checks every redirect hop."""
        try:
            host = (urlparse(url).hostname or "").lower()
            if not host:
                return True
            if host in self.BLOCKED_HOSTNAMES:
                return True
            try:
                return not self._ip_is_public(ipaddress.ip_address(host))
            except ValueError:
                # A hostname (not an IP literal) — defer DNS resolution to the
                # async request hook. Not blocked at this sync layer.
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

    def _normalize_url(self, url: str) -> str:
        """Normalize URL (add https if missing, strip trailing slashes)."""
        url = url.strip()

        # Add https if no scheme
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        # Upgrade http to https
        if url.startswith("http://"):
            url = "https://" + url[7:]

        return url.rstrip("/")

    def _make_absolute_url(self, base_url: str, relative_url: Optional[str]) -> Optional[str]:
        """Convert relative URL to absolute URL."""
        if not relative_url:
            return None

        relative_url = relative_url.strip()

        # Already absolute
        if relative_url.startswith(("http://", "https://", "//")):
            if relative_url.startswith("//"):
                return "https:" + relative_url
            return relative_url

        # Relative URL - make absolute
        try:
            parsed_base = urlparse(base_url)
            base = f"{parsed_base.scheme}://{parsed_base.netloc}"

            if relative_url.startswith("/"):
                return base + relative_url
            else:
                # Handle relative paths
                path = parsed_base.path.rsplit("/", 1)[0] if "/" in parsed_base.path else ""
                return f"{base}{path}/{relative_url}"
        except Exception:
            return relative_url

    async def _get_from_cache(self, url: str) -> Optional[URLMetadata]:
        """Get metadata from cache."""
        if not self.redis:
            return None

        try:
            import json
            key = self._get_cache_key(url)
            data = await self.redis.get(key)
            if data:
                return URLMetadata.from_dict(json.loads(data))
        except Exception as e:
            logger.warning(f"Cache read error for {url}: {e}")

        return None

    async def _set_cache(self, url: str, metadata: URLMetadata):
        """Store metadata in cache."""
        if not self.redis:
            return

        try:
            import json
            key = self._get_cache_key(url)
            await self.redis.setex(
                key,
                self.CACHE_TTL,
                json.dumps(metadata.to_dict())
            )
        except Exception as e:
            logger.warning(f"Cache write error for {url}: {e}")

    def _parse_html(self, html: str, base_url: str) -> URLMetadata:
        """Parse HTML and extract metadata."""
        soup = BeautifulSoup(html, "html.parser")

        # Extract OpenGraph tags
        og_title = None
        og_description = None
        og_image = None
        og_site_name = None
        og_type = "website"

        for meta in soup.find_all("meta"):
            property_attr = meta.get("property", "").lower()
            name_attr = meta.get("name", "").lower()
            content = meta.get("content", "")

            if not content:
                continue

            # OpenGraph tags
            if property_attr == "og:title":
                og_title = content
            elif property_attr == "og:description":
                og_description = content
            elif property_attr == "og:image":
                og_image = content
            elif property_attr == "og:site_name":
                og_site_name = content
            elif property_attr == "og:type":
                og_type = content

            # Fallback: standard meta tags
            elif name_attr == "description" and not og_description:
                og_description = content
            elif name_attr == "twitter:title" and not og_title:
                og_title = content
            elif name_attr == "twitter:description" and not og_description:
                og_description = content
            elif name_attr == "twitter:image" and not og_image:
                og_image = content

        # Fallback to <title> tag
        if not og_title:
            title_tag = soup.find("title")
            if title_tag and title_tag.string:
                og_title = title_tag.string.strip()

        # Fallback to first h1
        if not og_title:
            h1_tag = soup.find("h1")
            if h1_tag:
                og_title = h1_tag.get_text(strip=True)[:200]

        # Make image URL absolute
        og_image = self._make_absolute_url(base_url, og_image)

        # Favicon: <link rel="icon" | "shortcut icon" | "apple-touch-icon">,
        # falling back to the conventional /favicon.ico at the domain root.
        favicon = None
        for link_tag in soup.find_all("link"):
            rel = link_tag.get("rel") or []
            rel_vals = [r.lower() for r in (rel if isinstance(rel, list) else [rel])]
            if "icon" in rel_vals or "apple-touch-icon" in rel_vals:
                href = link_tag.get("href")
                if href:
                    favicon = href
                    break
        favicon = self._make_absolute_url(base_url, favicon)
        if not favicon:
            try:
                parsed = urlparse(base_url)
                if parsed.scheme and parsed.netloc:
                    favicon = f"{parsed.scheme}://{parsed.netloc}/favicon.ico"
            except Exception:
                favicon = None

        # Truncate fields to reasonable lengths
        if og_title:
            og_title = og_title[:500]
        if og_description:
            og_description = og_description[:1000]

        return URLMetadata(
            url=base_url,
            title=og_title,
            description=og_description,
            image_url=og_image,
            favicon_url=favicon,
            site_name=og_site_name,
            type=og_type,
            fetch_status="success",
            fetched_at=datetime.now(timezone.utc).isoformat(),
        )

    async def fetch_metadata(self, url: str, use_cache: bool = True) -> URLMetadata:
        """
        Fetch metadata from a URL.

        Args:
            url: The URL to fetch metadata from.
            use_cache: Whether to use/update cache (default True).

        Returns:
            URLMetadata object with extracted information.
        """
        normalized_url = self._normalize_url(url)

        # Check cache first
        if use_cache:
            cached = await self._get_from_cache(normalized_url)
            if cached:
                logger.debug(f"Cache hit for URL: {normalized_url}")
                return cached

        # Check for blocked domains
        if self._is_blocked_domain(normalized_url):
            return URLMetadata(
                url=normalized_url,
                fetch_status="blocked",
                error_message="Domain is blocked for security reasons",
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )

        try:
            # Fetch the URL
            response = await self.http_client.get(normalized_url)

            # Check status code
            if response.status_code >= 400:
                return URLMetadata(
                    url=normalized_url,
                    fetch_status="error",
                    error_message=f"HTTP {response.status_code}",
                    fetched_at=datetime.now(timezone.utc).isoformat(),
                )

            # Check content type
            content_type = response.headers.get("content-type", "")
            if not any(ct in content_type.lower() for ct in ["text/html", "application/xhtml"]):
                return URLMetadata(
                    url=normalized_url,
                    fetch_status="unsupported",
                    error_message=f"Unsupported content type: {content_type}",
                    fetched_at=datetime.now(timezone.utc).isoformat(),
                )

            # Check response size
            content_length = response.headers.get("content-length")
            if content_length and int(content_length) > self.MAX_RESPONSE_SIZE:
                return URLMetadata(
                    url=normalized_url,
                    fetch_status="error",
                    error_message="Response too large",
                    fetched_at=datetime.now(timezone.utc).isoformat(),
                )

            # Parse HTML
            html = response.text
            if len(html) > self.MAX_RESPONSE_SIZE:
                html = html[:self.MAX_RESPONSE_SIZE]

            metadata = self._parse_html(html, str(response.url))

            # Cache the result
            if use_cache:
                await self._set_cache(normalized_url, metadata)

            return metadata

        except BlockedHostError as e:
            logger.info("SSRF guard blocked fetch to non-public host: %s", e)
            return URLMetadata(
                url=normalized_url,
                fetch_status="blocked",
                error_message="Host resolves to a non-public address",
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )
        except httpx.TimeoutException:
            logger.warning(f"Timeout fetching URL: {normalized_url}")
            return URLMetadata(
                url=normalized_url,
                fetch_status="timeout",
                error_message="Request timed out",
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )
        except httpx.TooManyRedirects:
            logger.warning(f"Too many redirects for URL: {normalized_url}")
            return URLMetadata(
                url=normalized_url,
                fetch_status="error",
                error_message="Too many redirects",
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )
        except Exception as e:
            logger.exception(f"Error fetching URL metadata: {normalized_url}")
            return URLMetadata(
                url=normalized_url,
                fetch_status="error",
                error_message=str(e)[:200],
                fetched_at=datetime.now(timezone.utc).isoformat(),
            )


# Module-level singleton instance (initialized lazily)
_service_instance: Optional[URLMetadataService] = None


async def get_url_metadata_service() -> URLMetadataService:
    """Get or create the URL metadata service singleton."""
    global _service_instance

    if _service_instance is None:
        # Try to get Redis client if available
        redis_client = None
        try:
            from modules.redis_client import get_redis_client
            redis_client = await get_redis_client()
        except Exception:
            logger.info("Redis not available, URL metadata caching disabled")

        _service_instance = URLMetadataService(redis_client=redis_client)

    return _service_instance


async def fetch_url_metadata(url: str, use_cache: bool = True) -> URLMetadata:
    """
    Convenience function to fetch URL metadata.

    Args:
        url: The URL to fetch metadata from.
        use_cache: Whether to use/update cache (default True).

    Returns:
        URLMetadata object with extracted information.
    """
    service = await get_url_metadata_service()
    return await service.fetch_metadata(url, use_cache=use_cache)
