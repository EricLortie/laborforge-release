"""
Content Cache Service for LaborForge

Provides per-ecosystem HTTP caching configuration with:
- Cache-Control header generation
- Surrogate key management for CDN purging
- External CDN provider integration (Cloudflare, Fastly)
- Cache invalidation via webhooks

This service handles browser/CDN caching for public content pages,
distinct from the Redis-based application cache (cache_manager.py).
"""

import logging
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
from enum import Enum
import httpx

from sqlalchemy.orm import Session

from modules.cascading_config import CascadingConfigManager
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


class ContentType(Enum):
    """Content types for cache TTL lookup."""
    ECOSYSTEM_PAGE = "ecosystem_page"
    AGENT_PAGE = "agent_page"
    CONTENT_PAGE = "content_page"
    SOCIAL_POST = "social_post"
    SOCIAL_FEED = "social_feed"
    DEFAULT = "default"


class CDNProvider(Enum):
    """Supported CDN providers for cache invalidation."""
    PLATFORM = "platform"  # Default - relies on Cache-Control headers
    CLOUDFLARE = "cloudflare"
    FASTLY = "fastly"
    GCP_CDN = "gcp_cdn"


@dataclass
class CacheHeaders:
    """Cache-Control header components."""
    cache_control: str
    surrogate_control: Optional[str] = None
    surrogate_key: Optional[str] = None
    vary: Optional[str] = None
    cdn_cache_control: Optional[str] = None

    def to_dict(self) -> Dict[str, str]:
        """Convert to headers dictionary."""
        headers = {"Cache-Control": self.cache_control}
        if self.surrogate_control:
            headers["Surrogate-Control"] = self.surrogate_control
        if self.surrogate_key:
            headers["Surrogate-Key"] = self.surrogate_key
        if self.vary:
            headers["Vary"] = self.vary
        if self.cdn_cache_control:
            headers["CDN-Cache-Control"] = self.cdn_cache_control
        return headers


@dataclass
class CacheConfig:
    """Resolved cache configuration for an ecosystem."""
    enabled: bool
    browser_ttl: int
    cdn_ttl: int
    stale_while_revalidate: int
    surrogate_key_prefix: str
    include_ecosystem_in_key: bool
    vary_headers: List[str]
    cdn_provider: Optional[str]


class ContentCacheService:
    """
    Service for managing HTTP caching of public content.

    Uses CascadingConfigManager to resolve per-ecosystem cache settings.
    Generates appropriate Cache-Control headers and surrogate keys.
    """

    # Default cache configuration (fallback if not in ecosystem settings)
    DEFAULT_CONFIG = {
        "enabled": True,
        "ttl": {
            "ecosystem_page": {"browser": 300, "cdn": 3600, "stale_while_revalidate": 86400},
            "agent_page": {"browser": 300, "cdn": 1800, "stale_while_revalidate": 86400},
            "content_page": {"browser": 600, "cdn": 3600, "stale_while_revalidate": 86400},
            "social_post": {"browser": 60, "cdn": 300, "stale_while_revalidate": 3600},
            "social_feed": {"browser": 30, "cdn": 60, "stale_while_revalidate": 300},
            "default": {"browser": 300, "cdn": 1800, "stale_while_revalidate": 86400},
        },
        "surrogate_keys": {
            "enabled": True,
            "include_ecosystem": True,
            "prefix": "lf",
        },
        "vary_headers": ["Accept-Encoding"],
        "cdn_provider": None,
    }

    def __init__(self, db: Optional[Session] = None):
        """
        Initialize ContentCacheService.

        Args:
            db: Optional database session. Creates new if not provided.
        """
        self._db = db
        self._owns_db = db is None
        self._config_manager: Optional[CascadingConfigManager] = None

    @property
    def db(self) -> Session:
        """Lazy-load database session."""
        if self._db is None:
            self._db = SessionLocal()
        return self._db

    @property
    def config_manager(self) -> CascadingConfigManager:
        """Lazy-load cascading config manager."""
        if self._config_manager is None:
            self._config_manager = CascadingConfigManager(self.db)
        return self._config_manager

    def __del__(self):
        """Clean up database session if we own it."""
        if self._owns_db and self._db is not None:
            try:
                self._db.close()
            except Exception:
                pass

    def get_cache_config(
        self,
        ecosystem_id: int,
        content_type: ContentType = ContentType.DEFAULT
    ) -> CacheConfig:
        """
        Get resolved cache configuration for an ecosystem and content type.

        Uses cascading config: ecosystem → admin → defaults.

        Args:
            ecosystem_id: The ecosystem to get config for
            content_type: Type of content being cached

        Returns:
            CacheConfig with resolved TTLs and settings
        """
        # Get http_cache settings with cascading fallback
        http_cache = self.config_manager.get_setting(
            ecosystem_id,
            "http_cache",
            default=self.DEFAULT_CONFIG
        )

        if not isinstance(http_cache, dict):
            http_cache = self.DEFAULT_CONFIG

        enabled = http_cache.get("enabled", True)

        # Get TTL configuration for this content type
        ttl_config = http_cache.get("ttl", self.DEFAULT_CONFIG["ttl"])
        content_ttl = ttl_config.get(
            content_type.value,
            ttl_config.get("default", self.DEFAULT_CONFIG["ttl"]["default"])
        )

        # Get surrogate key settings
        surrogate_config = http_cache.get(
            "surrogate_keys",
            self.DEFAULT_CONFIG["surrogate_keys"]
        )

        return CacheConfig(
            enabled=enabled,
            browser_ttl=content_ttl.get("browser", 300),
            cdn_ttl=content_ttl.get("cdn", 1800),
            stale_while_revalidate=content_ttl.get("stale_while_revalidate", 86400),
            surrogate_key_prefix=surrogate_config.get("prefix", "lf"),
            include_ecosystem_in_key=surrogate_config.get("include_ecosystem", True),
            vary_headers=http_cache.get("vary_headers", ["Accept-Encoding"]),
            cdn_provider=http_cache.get("cdn_provider"),
        )

    def build_cache_headers(
        self,
        ecosystem_id: int,
        content_type: ContentType = ContentType.DEFAULT,
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None,
        is_public: bool = True,
        extra_surrogate_keys: Optional[List[str]] = None,
    ) -> CacheHeaders:
        """
        Build Cache-Control headers for a response.

        Args:
            ecosystem_id: The ecosystem serving the content
            content_type: Type of content for TTL lookup
            entity_type: Optional entity type (e.g., "ecosystem", "agent")
            entity_id: Optional entity ID for surrogate key
            is_public: Whether content is public (vs private)
            extra_surrogate_keys: Additional surrogate keys to include

        Returns:
            CacheHeaders with all necessary headers
        """
        config = self.get_cache_config(ecosystem_id, content_type)

        if not config.enabled:
            return CacheHeaders(
                cache_control="no-store, no-cache, must-revalidate"
            )

        # Build Cache-Control header
        if is_public:
            cache_control = (
                f"public, "
                f"max-age={config.browser_ttl}, "
                f"s-maxage={config.cdn_ttl}, "
                f"stale-while-revalidate={config.stale_while_revalidate}"
            )
        else:
            cache_control = f"private, max-age={config.browser_ttl}"

        # Build surrogate key for CDN purging
        surrogate_keys = []

        # Add ecosystem-level key
        if config.include_ecosystem_in_key:
            surrogate_keys.append(f"{config.surrogate_key_prefix}:eco:{ecosystem_id}")

        # Add entity-specific key
        if entity_type and entity_id:
            surrogate_keys.append(
                f"{config.surrogate_key_prefix}:{entity_type}:{entity_id}"
            )

        # Add content type key
        surrogate_keys.append(
            f"{config.surrogate_key_prefix}:type:{content_type.value}"
        )

        # Add extra keys
        if extra_surrogate_keys:
            surrogate_keys.extend(extra_surrogate_keys)

        # Build Surrogate-Control for CDN-specific TTL
        surrogate_control = f"max-age={config.cdn_ttl}"

        # Build CDN-Cache-Control (Cloudflare-specific)
        cdn_cache_control = f"max-age={config.cdn_ttl}"

        return CacheHeaders(
            cache_control=cache_control,
            surrogate_control=surrogate_control,
            surrogate_key=" ".join(surrogate_keys),
            vary=", ".join(config.vary_headers) if config.vary_headers else None,
            cdn_cache_control=cdn_cache_control,
        )

    def build_surrogate_key(
        self,
        ecosystem_id: int,
        entity_type: str,
        entity_id: Optional[int] = None,
    ) -> str:
        """
        Build a surrogate key for cache invalidation.

        Args:
            ecosystem_id: The ecosystem
            entity_type: Type of entity ("ecosystem", "agent", "content", etc.)
            entity_id: Optional specific entity ID

        Returns:
            Surrogate key string
        """
        config = self.get_cache_config(ecosystem_id)
        prefix = config.surrogate_key_prefix

        if entity_id:
            return f"{prefix}:{entity_type}:{entity_id}"
        else:
            return f"{prefix}:eco:{ecosystem_id}:{entity_type}"

    async def invalidate_cache(
        self,
        ecosystem_id: int,
        surrogate_keys: Optional[List[str]] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Invalidate cache for specific content.

        For platform CDN (GCP), this is a no-op as we rely on TTL expiration.
        For external CDNs (Cloudflare, Fastly), this triggers purge API calls.

        Args:
            ecosystem_id: The ecosystem to invalidate
            surrogate_keys: Specific surrogate keys to purge
            entity_type: Entity type to build key from
            entity_id: Entity ID to build key from

        Returns:
            Result dict with status and details
        """
        config = self.get_cache_config(ecosystem_id)

        # Build keys to invalidate
        keys_to_purge = list(surrogate_keys) if surrogate_keys else []

        if entity_type:
            key = self.build_surrogate_key(ecosystem_id, entity_type, entity_id)
            keys_to_purge.append(key)

        if not keys_to_purge:
            # Invalidate entire ecosystem
            keys_to_purge.append(f"{config.surrogate_key_prefix}:eco:{ecosystem_id}")

        # Dispatch to appropriate CDN provider
        if config.cdn_provider == "cloudflare":
            return await self._purge_cloudflare(ecosystem_id, keys_to_purge)
        elif config.cdn_provider == "fastly":
            return await self._purge_fastly(ecosystem_id, keys_to_purge)
        else:
            # Platform default - log and return (TTL-based expiration)
            logger.info(
                "Cache invalidation requested for ecosystem %s, keys: %s (platform CDN - TTL expiration)",
                ecosystem_id,
                keys_to_purge,
            )
            return {
                "status": "acknowledged",
                "provider": "platform",
                "keys": keys_to_purge,
                "message": "Using TTL-based expiration (no active purge)"
            }

    async def _purge_cloudflare(
        self,
        ecosystem_id: int,
        surrogate_keys: List[str]
    ) -> Dict[str, Any]:
        """Purge cache via Cloudflare API."""
        http_cache = self.config_manager.get_setting(
            ecosystem_id, "http_cache", default={}
        )
        cf_config = http_cache.get("cloudflare", {})

        if not cf_config:
            return {
                "status": "error",
                "provider": "cloudflare",
                "message": "Cloudflare configuration not found"
            }

        zone_id = cf_config.get("zone_id")
        api_token_secret = cf_config.get("api_token_secret")

        if not zone_id or not api_token_secret:
            return {
                "status": "error",
                "provider": "cloudflare",
                "message": "Missing zone_id or api_token_secret"
            }

        # Resolve API token from secrets provider
        try:
            from modules.services.credential_service import UnifiedCredentialService
            cred_service = UnifiedCredentialService(self.db, ecosystem_id)
            api_token = cred_service.get_secret(api_token_secret)

            if not api_token:
                return {
                    "status": "error",
                    "provider": "cloudflare",
                    "message": f"Secret '{api_token_secret}' not found"
                }
        except Exception as e:
            logger.error("Failed to resolve Cloudflare API token: %s", e)
            return {
                "status": "error",
                "provider": "cloudflare",
                "message": str(e)
            }

        # Call Cloudflare purge API
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    f"https://api.cloudflare.com/client/v4/zones/{zone_id}/purge_cache",
                    headers={
                        "Authorization": f"Bearer {api_token}",
                        "Content-Type": "application/json",
                    },
                    json={"tags": surrogate_keys},
                    timeout=10.0,
                )
                response.raise_for_status()
                result = response.json()

                return {
                    "status": "success" if result.get("success") else "error",
                    "provider": "cloudflare",
                    "keys": surrogate_keys,
                    "result": result,
                }
        except Exception as e:
            logger.error("Cloudflare purge failed: %s", e)
            return {
                "status": "error",
                "provider": "cloudflare",
                "message": str(e),
                "keys": surrogate_keys,
            }

    async def _purge_fastly(
        self,
        ecosystem_id: int,
        surrogate_keys: List[str]
    ) -> Dict[str, Any]:
        """Purge cache via Fastly API."""
        http_cache = self.config_manager.get_setting(
            ecosystem_id, "http_cache", default={}
        )
        fastly_config = http_cache.get("fastly", {})

        if not fastly_config:
            return {
                "status": "error",
                "provider": "fastly",
                "message": "Fastly configuration not found"
            }

        service_id = fastly_config.get("service_id")
        api_key_secret = fastly_config.get("api_key_secret")

        if not service_id or not api_key_secret:
            return {
                "status": "error",
                "provider": "fastly",
                "message": "Missing service_id or api_key_secret"
            }

        # Resolve API key from secrets provider
        try:
            from modules.services.credential_service import UnifiedCredentialService
            cred_service = UnifiedCredentialService(self.db, ecosystem_id)
            api_key = cred_service.get_secret(api_key_secret)

            if not api_key:
                return {
                    "status": "error",
                    "provider": "fastly",
                    "message": f"Secret '{api_key_secret}' not found"
                }
        except Exception as e:
            logger.error("Failed to resolve Fastly API key: %s", e)
            return {
                "status": "error",
                "provider": "fastly",
                "message": str(e)
            }

        # Call Fastly purge API for each key
        results = []
        try:
            async with httpx.AsyncClient() as client:
                for key in surrogate_keys:
                    response = await client.post(
                        f"https://api.fastly.com/service/{service_id}/purge/{key}",
                        headers={
                            "Fastly-Key": api_key,
                        },
                        timeout=10.0,
                    )
                    results.append({
                        "key": key,
                        "status": response.status_code,
                        "success": response.status_code == 200,
                    })

                return {
                    "status": "success" if all(r["success"] for r in results) else "partial",
                    "provider": "fastly",
                    "keys": surrogate_keys,
                    "results": results,
                }
        except Exception as e:
            logger.error("Fastly purge failed: %s", e)
            return {
                "status": "error",
                "provider": "fastly",
                "message": str(e),
                "keys": surrogate_keys,
            }

    def get_cache_stats(self, ecosystem_id: int) -> Dict[str, Any]:
        """
        Get cache configuration and statistics for an ecosystem.

        Args:
            ecosystem_id: The ecosystem to get stats for

        Returns:
            Dict with configuration and stats
        """
        config = self.get_cache_config(ecosystem_id)
        http_cache = self.config_manager.get_setting(
            ecosystem_id, "http_cache", default=self.DEFAULT_CONFIG
        )

        return {
            "ecosystem_id": ecosystem_id,
            "enabled": config.enabled,
            "cdn_provider": config.cdn_provider or "platform",
            "ttl_config": http_cache.get("ttl", {}),
            "surrogate_keys": {
                "enabled": True,
                "prefix": config.surrogate_key_prefix,
                "include_ecosystem": config.include_ecosystem_in_key,
            },
            "vary_headers": config.vary_headers,
        }


# Convenience function for getting cache headers
def get_cache_headers(
    db: Session,
    ecosystem_id: int,
    content_type: ContentType = ContentType.DEFAULT,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    is_public: bool = True,
) -> Dict[str, str]:
    """
    Convenience function to get cache headers for a response.

    Args:
        db: Database session
        ecosystem_id: The ecosystem serving the content
        content_type: Type of content for TTL lookup
        entity_type: Optional entity type for surrogate key
        entity_id: Optional entity ID for surrogate key
        is_public: Whether content is public

    Returns:
        Dict of headers to add to response
    """
    service = ContentCacheService(db)
    headers = service.build_cache_headers(
        ecosystem_id=ecosystem_id,
        content_type=content_type,
        entity_type=entity_type,
        entity_id=entity_id,
        is_public=is_public,
    )
    return headers.to_dict()
