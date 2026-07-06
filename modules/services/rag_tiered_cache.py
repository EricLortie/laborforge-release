"""
Tiered RAG Cache
Caching layer for tiered search with tier-specific TTLs.

Features:
- Redis-backed caching for search results
- Tier-specific TTLs (platform caches longer than agent)
- Collection metadata caching
- Query embedding caching
- Cache invalidation on content updates
"""

import json
import hashlib
import logging
import os
from modules.redis_url import resolve_redis_url
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
from dataclasses import asdict

import redis

logger = logging.getLogger(__name__)

# Redis client singleton
_redis_client: Optional[redis.Redis] = None


def get_redis_client() -> Optional[redis.Redis]:
    """Get Redis client for RAG caching."""
    global _redis_client
    if _redis_client is None:
        try:
            redis_url = resolve_redis_url()
            _redis_client = redis.from_url(redis_url, decode_responses=True)
            # Test connection
            _redis_client.ping()
            logger.debug("RAG tiered cache: Redis connection established")
        except Exception as e:
            logger.warning(f"RAG tiered cache: Failed to connect to Redis: {e}")
            _redis_client = None
    return _redis_client


# Tier-specific cache TTLs in seconds
TIER_CACHE_TTLS = {
    "platform": 3600,      # 1 hour - platform docs change rarely
    "public": 1800,        # 30 min - public content moderately stable
    "ecosystem": 600,      # 10 min - ecosystem content changes more
    "team": 600,           # 10 min
    "agent": 300,          # 5 min - agent content may change often
    "conversation": 60,    # 1 min - conversation context is ephemeral
    "private": 300,        # 5 min
    "default": 300,        # 5 min fallback
}

# Cache key prefixes
CACHE_PREFIX = "rag_tiered:"
SEARCH_CACHE_PREFIX = f"{CACHE_PREFIX}search:"
COLLECTION_CACHE_PREFIX = f"{CACHE_PREFIX}collection:"
EMBEDDING_CACHE_PREFIX = f"{CACHE_PREFIX}embedding:"


class TieredRagCache:
    """
    Caching layer for tiered RAG search.

    Uses Redis for distributed caching with tier-specific TTLs.
    """

    def __init__(self, ecosystem_id: int):
        """
        Initialize the cache.

        Args:
            ecosystem_id: Ecosystem ID for cache scoping
        """
        self.ecosystem_id = ecosystem_id
        self._redis = None
        self._enabled = True

    @property
    def redis(self):
        """Lazy Redis client initialization."""
        if self._redis is None:
            try:
                self._redis = get_redis_client()
            except Exception as e:
                logger.warning(f"Redis not available, caching disabled: {e}")
                self._enabled = False
                return None
        return self._redis

    def _generate_search_key(
        self,
        query: str,
        tiers: List[str],
        agent_id: int,
        top_k: int,
    ) -> str:
        """Generate a cache key for a search query."""
        # Create a deterministic key from search parameters
        key_data = {
            "query": query,
            "tiers": sorted(tiers),
            "agent_id": agent_id,
            "top_k": top_k,
            "ecosystem_id": self.ecosystem_id,
        }
        key_hash = hashlib.sha256(
            json.dumps(key_data, sort_keys=True).encode()
        ).hexdigest()[:16]

        return f"{SEARCH_CACHE_PREFIX}{self.ecosystem_id}:{key_hash}"

    def get_search_results(
        self,
        query: str,
        tiers: List[str],
        agent_id: int,
        top_k: int,
    ) -> Optional[Dict[str, Any]]:
        """
        Get cached search results.

        Args:
            query: Search query
            tiers: Tiers searched
            agent_id: Agent performing search
            top_k: Number of results

        Returns:
            Cached results or None
        """
        if not self._enabled:
            return None

        try:
            redis = self.redis
            if not redis:
                return None

            key = self._generate_search_key(query, tiers, agent_id, top_k)
            cached = redis.get(key)

            if cached:
                logger.debug(f"Cache hit for search: {query[:50]}...")
                return json.loads(cached)

            return None

        except Exception as e:
            logger.warning(f"Cache get error: {e}")
            return None

    def set_search_results(
        self,
        query: str,
        tiers: List[str],
        agent_id: int,
        top_k: int,
        results: Dict[str, Any],
    ) -> bool:
        """
        Cache search results.

        Args:
            query: Search query
            tiers: Tiers searched
            agent_id: Agent performing search
            top_k: Number of results
            results: Search results to cache

        Returns:
            True if cached successfully
        """
        if not self._enabled:
            return False

        try:
            redis = self.redis
            if not redis:
                return False

            key = self._generate_search_key(query, tiers, agent_id, top_k)

            # Use the shortest TTL among searched tiers
            ttl = min(
                TIER_CACHE_TTLS.get(tier, TIER_CACHE_TTLS["default"])
                for tier in tiers
            )

            # Serialize results (handle dataclasses)
            serializable_results = self._make_serializable(results)

            redis.setex(
                key,
                ttl,
                json.dumps(serializable_results),
            )

            logger.debug(f"Cached search results (TTL={ttl}s): {query[:50]}...")
            return True

        except Exception as e:
            logger.warning(f"Cache set error: {e}")
            return False

    def _make_serializable(self, obj: Any) -> Any:
        """Convert objects to JSON-serializable form."""
        if hasattr(obj, "__dataclass_fields__"):
            return asdict(obj)
        elif isinstance(obj, dict):
            return {k: self._make_serializable(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self._make_serializable(item) for item in obj]
        elif isinstance(obj, datetime):
            return obj.isoformat()
        elif hasattr(obj, "value"):  # Enum
            return obj.value
        else:
            return obj

    def get_collection_info(self, collection_name: str) -> Optional[Dict[str, Any]]:
        """Get cached collection metadata."""
        if not self._enabled:
            return None

        try:
            redis = self.redis
            if not redis:
                return None

            key = f"{COLLECTION_CACHE_PREFIX}{collection_name}"
            cached = redis.get(key)

            if cached:
                return json.loads(cached)

            return None

        except Exception as e:
            logger.warning(f"Cache get error for collection: {e}")
            return None

    def set_collection_info(
        self,
        collection_name: str,
        info: Dict[str, Any],
        ttl: int = 300,
    ) -> bool:
        """Cache collection metadata."""
        if not self._enabled:
            return False

        try:
            redis = self.redis
            if not redis:
                return False

            key = f"{COLLECTION_CACHE_PREFIX}{collection_name}"
            redis.setex(key, ttl, json.dumps(info))
            return True

        except Exception as e:
            logger.warning(f"Cache set error for collection: {e}")
            return False

    def get_query_embedding(self, query: str, model: str) -> Optional[List[float]]:
        """Get cached query embedding."""
        if not self._enabled:
            return None

        try:
            redis = self.redis
            if not redis:
                return None

            # Create key from query and model
            key_hash = hashlib.sha256(
                f"{query}:{model}".encode()
            ).hexdigest()[:16]
            key = f"{EMBEDDING_CACHE_PREFIX}{key_hash}"

            cached = redis.get(key)
            if cached:
                return json.loads(cached)

            return None

        except Exception as e:
            logger.warning(f"Cache get error for embedding: {e}")
            return None

    def set_query_embedding(
        self,
        query: str,
        model: str,
        embedding: List[float],
        ttl: int = 3600,
    ) -> bool:
        """Cache query embedding."""
        if not self._enabled:
            return False

        try:
            redis = self.redis
            if not redis:
                return False

            key_hash = hashlib.sha256(
                f"{query}:{model}".encode()
            ).hexdigest()[:16]
            key = f"{EMBEDDING_CACHE_PREFIX}{key_hash}"

            redis.setex(key, ttl, json.dumps(embedding))
            return True

        except Exception as e:
            logger.warning(f"Cache set error for embedding: {e}")
            return False

    def invalidate_ecosystem_cache(self) -> int:
        """
        Invalidate all cache entries for this ecosystem.

        Returns:
            Number of keys deleted
        """
        if not self._enabled:
            return 0

        try:
            redis = self.redis
            if not redis:
                return 0

            pattern = f"{SEARCH_CACHE_PREFIX}{self.ecosystem_id}:*"
            keys = list(redis.scan_iter(pattern))

            if keys:
                redis.delete(*keys)

            logger.info(f"Invalidated {len(keys)} cache entries for ecosystem {self.ecosystem_id}")
            return len(keys)

        except Exception as e:
            logger.warning(f"Cache invalidation error: {e}")
            return 0

    def invalidate_collection_cache(self, collection_name: str) -> bool:
        """Invalidate cache for a specific collection."""
        if not self._enabled:
            return False

        try:
            redis = self.redis
            if not redis:
                return False

            key = f"{COLLECTION_CACHE_PREFIX}{collection_name}"
            redis.delete(key)
            return True

        except Exception as e:
            logger.warning(f"Cache invalidation error: {e}")
            return False

    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache statistics for this ecosystem."""
        if not self._enabled:
            return {"enabled": False}

        try:
            redis = self.redis
            if not redis:
                return {"enabled": False}

            # Count keys by type
            search_keys = len(list(redis.scan_iter(f"{SEARCH_CACHE_PREFIX}{self.ecosystem_id}:*")))
            collection_keys = len(list(redis.scan_iter(f"{COLLECTION_CACHE_PREFIX}*")))
            embedding_keys = len(list(redis.scan_iter(f"{EMBEDDING_CACHE_PREFIX}*")))

            return {
                "enabled": True,
                "search_cached": search_keys,
                "collections_cached": collection_keys,
                "embeddings_cached": embedding_keys,
                "tier_ttls": TIER_CACHE_TTLS,
            }

        except Exception as e:
            logger.warning(f"Cache stats error: {e}")
            return {"enabled": False, "error": str(e)}


def invalidate_content_cache(ecosystem_id: int, content_id: int = None) -> int:
    """
    Invalidate cache when content is updated.

    This should be called from content update hooks.

    Args:
        ecosystem_id: Ecosystem ID
        content_id: Optional specific content ID (invalidates all if None)

    Returns:
        Number of cache entries invalidated
    """
    cache = TieredRagCache(ecosystem_id)
    return cache.invalidate_ecosystem_cache()
