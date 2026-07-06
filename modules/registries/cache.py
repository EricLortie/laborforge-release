"""
Caching wrapper for external skill registries.

Provides Redis-based caching for registry search results, skill previews,
and health checks to reduce load on external APIs.
"""
import hashlib
import json
import logging
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, TypeVar

from .types import (
    ExternalSkillContent,
    ExternalSkillMetadata,
    RegistryHealthResult,
    RegistryHealthStatus,
    RegistrySearchResult,
)

logger = logging.getLogger(__name__)

# Type variable for cached functions
T = TypeVar("T")


def _get_redis_client():
    """Get Redis client, return None if unavailable."""
    try:
        from modules.cache_manager import CacheManager

        return CacheManager.get_redis_client()
    except Exception as e:
        logger.debug(f"Redis not available for registry cache: {e}")
        return None


def _hash_params(*args, **kwargs) -> str:
    """Create a hash from function parameters for cache key."""
    data = json.dumps({"args": args, "kwargs": kwargs}, sort_keys=True, default=str)
    return hashlib.sha256(data.encode()).hexdigest()[:16]


class RegistryCache:
    """
    Caching layer for skill registry operations.

    Cache key patterns:
    - skill_registry:{slug}:search:{hash} - Search results
    - skill_registry:{slug}:skill:{skill_slug} - Skill content
    - skill_registry:{slug}:metadata:{skill_slug} - Skill metadata
    - skill_registry:{slug}:categories - Category list
    - skill_registry:{slug}:health - Health status
    """

    # Default TTLs in seconds
    DEFAULT_SEARCH_TTL = 3600  # 1 hour
    DEFAULT_SKILL_TTL = 14400  # 4 hours
    DEFAULT_CATEGORIES_TTL = 86400  # 24 hours
    DEFAULT_HEALTH_TTL = 300  # 5 minutes

    def __init__(self, registry_slug: str, default_ttl: int = 3600):
        """
        Initialize cache for a specific registry.

        Args:
            registry_slug: The registry identifier.
            default_ttl: Default TTL in seconds.
        """
        self.registry_slug = registry_slug
        self.default_ttl = default_ttl
        self._prefix = f"skill_registry:{registry_slug}"

    def _make_key(self, *parts: str) -> str:
        """Create a cache key from parts."""
        return f"{self._prefix}:{':'.join(parts)}"

    def _serialize(self, value: Any) -> str:
        """Serialize a value for Redis storage."""
        if hasattr(value, "__dict__"):
            # Dataclass or object
            data = {"_type": type(value).__name__, "_data": self._to_dict(value)}
        elif isinstance(value, (list, dict)):
            data = value
        else:
            data = {"_value": value}
        return json.dumps(data, default=str)

    def _to_dict(self, obj: Any) -> Dict[str, Any]:
        """Convert dataclass or object to dict."""
        if hasattr(obj, "__dict__"):
            result = {}
            for key, value in obj.__dict__.items():
                if isinstance(value, (list, tuple)):
                    result[key] = [self._to_dict(v) if hasattr(v, "__dict__") else v for v in value]
                elif hasattr(value, "__dict__"):
                    result[key] = self._to_dict(value)
                elif isinstance(value, datetime):
                    result[key] = value.isoformat()
                else:
                    result[key] = value
            return result
        return obj

    def _deserialize_metadata(self, data: Dict) -> ExternalSkillMetadata:
        """Deserialize to ExternalSkillMetadata."""
        # Handle datetime fields
        for field in ["created_at", "updated_at"]:
            if data.get(field) and isinstance(data[field], str):
                try:
                    data[field] = datetime.fromisoformat(data[field])
                except ValueError:
                    data[field] = None

        return ExternalSkillMetadata(**data)

    def _deserialize_content(self, data: Dict) -> ExternalSkillContent:
        """Deserialize to ExternalSkillContent."""
        # Handle datetime fields
        for field in ["created_at", "updated_at"]:
            if data.get(field) and isinstance(data[field], str):
                try:
                    data[field] = datetime.fromisoformat(data[field])
                except ValueError:
                    data[field] = None

        return ExternalSkillContent(**data)

    def _deserialize_search_result(self, data: Dict) -> RegistrySearchResult:
        """Deserialize to RegistrySearchResult."""
        skills_data = data.get("skills", [])
        skills = [self._deserialize_metadata(s) for s in skills_data]

        return RegistrySearchResult(
            skills=skills,
            total_count=data.get("total_count", 0),
            offset=data.get("offset", 0),
            limit=data.get("limit", 20),
            query=data.get("query", ""),
            category=data.get("category"),
            registry_slug=data.get("registry_slug", self.registry_slug),
        )

    def _deserialize_health_result(self, data: Dict) -> RegistryHealthResult:
        """Deserialize to RegistryHealthResult."""
        # Handle datetime
        if data.get("last_successful_fetch") and isinstance(data["last_successful_fetch"], str):
            try:
                data["last_successful_fetch"] = datetime.fromisoformat(data["last_successful_fetch"])
            except ValueError:
                data["last_successful_fetch"] = None

        # Handle status enum
        if "status" in data and isinstance(data["status"], str):
            try:
                data["status"] = RegistryHealthStatus(data["status"])
            except ValueError:
                data["status"] = RegistryHealthStatus.UNKNOWN

        return RegistryHealthResult(**data)

    async def get_search(
        self,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Optional[RegistrySearchResult]:
        """Get cached search results."""
        redis = _get_redis_client()
        if not redis:
            return None

        try:
            cache_hash = _hash_params(query, category, tags, limit, offset)
            key = self._make_key("search", cache_hash)
            cached = redis.get(key)

            if cached:
                data = json.loads(cached)
                if "_data" in data:
                    return self._deserialize_search_result(data["_data"])
                return self._deserialize_search_result(data)

        except Exception as e:
            logger.debug(f"Cache get failed for search: {e}")

        return None

    async def set_search(
        self,
        result: RegistrySearchResult,
        query: str,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
        ttl: int = None,
    ) -> None:
        """Cache search results."""
        redis = _get_redis_client()
        if not redis:
            return

        try:
            cache_hash = _hash_params(query, category, tags, limit, offset)
            key = self._make_key("search", cache_hash)
            redis.setex(key, ttl or self.DEFAULT_SEARCH_TTL, self._serialize(result))

        except Exception as e:
            logger.debug(f"Cache set failed for search: {e}")

    async def get_skill(self, skill_slug: str) -> Optional[ExternalSkillContent]:
        """Get cached skill content."""
        redis = _get_redis_client()
        if not redis:
            return None

        try:
            key = self._make_key("skill", skill_slug)
            cached = redis.get(key)

            if cached:
                data = json.loads(cached)
                if "_data" in data:
                    return self._deserialize_content(data["_data"])
                return self._deserialize_content(data)

        except Exception as e:
            logger.debug(f"Cache get failed for skill: {e}")

        return None

    async def set_skill(self, skill_slug: str, content: ExternalSkillContent, ttl: int = None) -> None:
        """Cache skill content."""
        redis = _get_redis_client()
        if not redis:
            return

        try:
            key = self._make_key("skill", skill_slug)
            redis.setex(key, ttl or self.DEFAULT_SKILL_TTL, self._serialize(content))

        except Exception as e:
            logger.debug(f"Cache set failed for skill: {e}")

    async def get_categories(self) -> Optional[List[str]]:
        """Get cached category list."""
        redis = _get_redis_client()
        if not redis:
            return None

        try:
            key = self._make_key("categories")
            cached = redis.get(key)

            if cached:
                return json.loads(cached)

        except Exception as e:
            logger.debug(f"Cache get failed for categories: {e}")

        return None

    async def set_categories(self, categories: List[str], ttl: int = None) -> None:
        """Cache category list."""
        redis = _get_redis_client()
        if not redis:
            return

        try:
            key = self._make_key("categories")
            redis.setex(key, ttl or self.DEFAULT_CATEGORIES_TTL, json.dumps(categories))

        except Exception as e:
            logger.debug(f"Cache set failed for categories: {e}")

    async def get_health(self) -> Optional[RegistryHealthResult]:
        """Get cached health status."""
        redis = _get_redis_client()
        if not redis:
            return None

        try:
            key = self._make_key("health")
            cached = redis.get(key)

            if cached:
                data = json.loads(cached)
                if "_data" in data:
                    return self._deserialize_health_result(data["_data"])
                return self._deserialize_health_result(data)

        except Exception as e:
            logger.debug(f"Cache get failed for health: {e}")

        return None

    async def set_health(self, health: RegistryHealthResult, ttl: int = None) -> None:
        """Cache health status."""
        redis = _get_redis_client()
        if not redis:
            return

        try:
            key = self._make_key("health")
            redis.setex(key, ttl or self.DEFAULT_HEALTH_TTL, self._serialize(health))

        except Exception as e:
            logger.debug(f"Cache set failed for health: {e}")

    async def invalidate_skill(self, skill_slug: str) -> None:
        """Invalidate cached skill content."""
        redis = _get_redis_client()
        if not redis:
            return

        try:
            key = self._make_key("skill", skill_slug)
            redis.delete(key)
            # Also invalidate metadata
            meta_key = self._make_key("metadata", skill_slug)
            redis.delete(meta_key)

        except Exception as e:
            logger.debug(f"Cache invalidate failed for skill: {e}")

    async def invalidate_all(self) -> None:
        """Invalidate all cached data for this registry."""
        redis = _get_redis_client()
        if not redis:
            return

        try:
            # Use SCAN to find and delete all keys with our prefix
            pattern = f"{self._prefix}:*"
            cursor = 0
            while True:
                cursor, keys = redis.scan(cursor, match=pattern, count=100)
                if keys:
                    redis.delete(*keys)
                if cursor == 0:
                    break

        except Exception as e:
            logger.debug(f"Cache invalidate_all failed: {e}")
