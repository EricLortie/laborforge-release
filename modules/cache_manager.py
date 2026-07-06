"""
Redis Cache Manager for LaborForge

Provides centralized Redis caching with ecosystem-aware configuration,
performance monitoring, and fallback mechanisms.
"""

import os
import json
import logging
from typing import Dict, Any, Optional, List, Iterable, Tuple
from datetime import datetime
import redis

from modules.cascading_config import CascadingConfigManager
from modules.redis_url import resolve_redis_url

logger = logging.getLogger(__name__)

class RedisCacheManager:
    """Centralized Redis cache manager with ecosystem-aware configuration."""
    
    def __init__(self):
        self.redis_url = self._resolve_redis_url()
        self._redis_client = None
        self._connection_tested = False
        self.cascading_config = CascadingConfigManager()
        self._key_prefix = self._resolve_key_prefix()
        
        # Performance tracking
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _resolve_redis_url() -> str:
        """
        Resolve Redis connection URL from environment.

        Prefers REDIS_URL (via the shared resolver); otherwise builds from
        REDIS_HOST/REDIS_PORT/REDIS_DB.
        """
        host = os.getenv("REDIS_HOST", "redis")
        port = os.getenv("REDIS_PORT", "6379")
        db = os.getenv("REDIS_DB", "0")
        return resolve_redis_url(default=f"redis://{host}:{port}/{db}")

    @staticmethod
    def _resolve_key_prefix() -> str:
        """
        Prefix used for application-owned keys.

        Includes environment to reduce collisions across stacks that share Redis.
        """
        env = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "development").strip().lower()
        return f"lf:{env}"

    def build_key(self, *parts: str) -> str:
        """
        Build a namespaced application cache key.

        Example:
            build_key("api", "providers", "v1", "eco", "1")
            -> "lf:development:api:providers:v1:eco:1"
        """
        safe_parts = [str(p).strip(":") for p in parts if p is not None and str(p) != ""]
        return ":".join([self._key_prefix] + safe_parts)

    @property
    def key_prefix(self) -> str:
        """Expose the application key prefix (e.g., 'lf:development')."""
        return self._key_prefix

    def count_keys(self, pattern: str, *, limit: int = 5000) -> Dict[str, Any]:
        """
        Count keys matching pattern, up to a limit (SCAN-based).

        Returns:
            { "pattern": str, "count": int, "truncated": bool }
        """
        if not self._is_available():
            return {"pattern": pattern, "count": 0, "truncated": False, "status": "unavailable"}

        count = 0
        truncated = False
        try:
            for _ in self._scan_keys(pattern):
                count += 1
                if limit and count >= limit:
                    truncated = True
                    break
        except Exception as e:
            return {"pattern": pattern, "count": 0, "truncated": False, "error": str(e)}

        return {"pattern": pattern, "count": count, "truncated": truncated}
    
    @property
    def redis_client(self):
        """Lazy-load Redis client with connection testing."""
        if self._redis_client is None:
            # NOTE: redis-py client is threadsafe; pipelines are not.
            self._redis_client = redis.Redis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=2,
                retry_on_timeout=True,
                health_check_interval=30,
            )
            
            # Test connection only once
            if not self._connection_tested:
                try:
                    self._redis_client.ping()
                    logger.info("Redis cache manager connected successfully")
                    self._connection_tested = True
                except redis.ConnectionError as e:
                    logger.warning(f"Redis connection failed, caching disabled: {e}")
                    self._redis_client = None
                    self._connection_tested = True
        
        return self._redis_client
    
    def _is_available(self) -> bool:
        """Check if Redis is available."""
        return self.redis_client is not None

    def _scan_keys(self, pattern: str, *, count: int = 500) -> Iterable[str]:
        """Iterate keys using SCAN to avoid blocking Redis."""
        if not self._is_available():
            return []
        return self.redis_client.scan_iter(match=pattern, count=count)

    def delete_pattern(self, pattern: str, *, scan_count: int = 500, batch_size: int = 500) -> int:
        """
        Delete keys matching pattern using SCAN + pipelined deletes.

        Returns number of deleted keys (best-effort).
        """
        if not self._is_available():
            return 0

        deleted = 0
        try:
            pipe = self.redis_client.pipeline()
            buffered = 0
            for key in self._scan_keys(pattern, count=scan_count):
                pipe.delete(key)
                buffered += 1
                if buffered >= batch_size:
                    results = pipe.execute()
                    deleted += sum(int(r or 0) for r in results)
                    buffered = 0
            if buffered:
                results = pipe.execute()
                deleted += sum(int(r or 0) for r in results)
            return deleted
        except Exception as e:
            logger.error("Failed to delete cache keys for pattern %s: %s", pattern, e)
            return deleted

    def delete_many(self, keys: List[str]) -> int:
        """Delete many keys (best-effort)."""
        if not self._is_available() or not keys:
            return 0
        try:
            return int(self.redis_client.delete(*keys) or 0)
        except Exception as e:
            logger.error("Failed to delete cache keys: %s", e)
            return 0
    
    def cache_capabilities(self, provider: str, model: str, capabilities: Dict[str, bool], 
                          ecosystem_id: int = 1) -> bool:
        """Cache provider capabilities with TTL."""
        if not self._is_available():
            return False
        
        try:
            cache_config = self._get_cache_config(ecosystem_id)
            ttl = cache_config.get("capability_ttl", 86400)  # 24 hours default
            
            key = self.build_key("capabilities", provider, model, str(ecosystem_id))
            value = json.dumps({
                "capabilities": capabilities,
                "timestamp": datetime.now().isoformat(),
                "ecosystem_id": ecosystem_id
            })

            result = self.redis_client.setex(key, ttl, value)
            logger.debug("Cached capabilities for %s:%s (ecosystem_id=%s, ttl=%ss)", provider, model, ecosystem_id, ttl)
            return result
            
        except Exception as e:
            logger.error(f"Failed to cache capabilities for {provider}:{model}: {e}")
            return False
    
    def get_cached_capabilities(self, provider: str, model: str, 
                               ecosystem_id: int = 1) -> Optional[Dict[str, bool]]:
        """Get cached capabilities."""
        if not self._is_available():
            return None
        
        try:
            key = self.build_key("capabilities", provider, model, str(ecosystem_id))
            cached_data = self.redis_client.get(key)

            if cached_data:
                data = json.loads(cached_data)
                self.hits += 1
                logger.debug("Cache HIT for capabilities: %s:%s (ecosystem_id=%s)", provider, model, ecosystem_id)
                return data["capabilities"]
            else:
                self.misses += 1
                logger.debug("Cache MISS for capabilities: %s:%s (ecosystem_id=%s)", provider, model, ecosystem_id)
                return None
                
        except Exception as e:
            logger.error(f"Failed to get cached capabilities for {provider}:{model}: {e}")
            return None
    
    def cache_provider_pricing(self, provider: str, pricing: Dict[str, Any], 
                              ecosystem_id: int = 1) -> bool:
        """Cache provider pricing data."""
        if not self._is_available():
            return False
        
        try:
            cache_config = self._get_cache_config(ecosystem_id)
            ttl = cache_config.get("pricing_ttl", 86400)  # 24 hours default
            
            key = self.build_key("pricing", provider, str(ecosystem_id))
            value = json.dumps({
                "pricing": pricing,
                "timestamp": datetime.now().isoformat(),
                "ecosystem_id": ecosystem_id
            })

            result = self.redis_client.setex(key, ttl, value)
            logger.debug("Cached pricing for %s (ecosystem_id=%s, ttl=%ss)", provider, ecosystem_id, ttl)
            return result
            
        except Exception as e:
            logger.error(f"Failed to cache pricing for {provider}: {e}")
            return False
    
    def get_cached_provider_pricing(self, provider: str, 
                                   ecosystem_id: int = 1) -> Optional[Dict[str, Any]]:
        """Get cached provider pricing."""
        if not self._is_available():
            return None
        
        try:
            key = self.build_key("pricing", provider, str(ecosystem_id))
            cached_data = self.redis_client.get(key)

            if cached_data:
                data = json.loads(cached_data)
                self.hits += 1
                logger.debug("Cache HIT for pricing: %s (ecosystem_id=%s)", provider, ecosystem_id)
                return data["pricing"]
            else:
                self.misses += 1
                logger.debug("Cache MISS for pricing: %s (ecosystem_id=%s)", provider, ecosystem_id)
                return None
                
        except Exception as e:
            logger.error(f"Failed to get cached pricing for {provider}: {e}")
            return None
    
    def invalidate_capabilities(self, provider: str = None, ecosystem_id: Optional[int] = 1) -> int:
        """Invalidate capability cache for provider or all providers."""
        if not self._is_available():
            return 0
        
        try:
            # Use key_prefix for pattern matching to ensure environment isolation
            prefix = self._key_prefix
            if ecosystem_id is None:
                pattern = f"{prefix}:capabilities:{provider}:*:*" if provider else f"{prefix}:capabilities:*:*:*"
            else:
                pattern = f"{prefix}:capabilities:{provider}:*:{ecosystem_id}" if provider else f"{prefix}:capabilities:*:*:{ecosystem_id}"

            deleted = self.delete_pattern(pattern)
            if deleted:
                logger.info("Invalidated %s capability cache entries (pattern=%s)", deleted, pattern)
            return deleted
            
        except Exception as e:
            logger.error(f"Failed to invalidate capability cache: {e}")
            return 0
    
    def invalidate_pricing(self, provider: str = None, ecosystem_id: Optional[int] = 1) -> int:
        """Invalidate pricing cache for provider or all providers."""
        if not self._is_available():
            return 0
        
        try:
            # Use key_prefix for pattern matching to ensure environment isolation
            prefix = self._key_prefix
            if ecosystem_id is None:
                pattern = f"{prefix}:pricing:{provider}:*" if provider else f"{prefix}:pricing:*:*"
            else:
                pattern = f"{prefix}:pricing:{provider}:{ecosystem_id}" if provider else f"{prefix}:pricing:*:{ecosystem_id}"

            deleted = self.delete_pattern(pattern)
            if deleted:
                logger.info("Invalidated %s pricing cache entries (pattern=%s)", deleted, pattern)
            return deleted
            
        except Exception as e:
            logger.error(f"Failed to invalidate pricing cache: {e}")
            return 0
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache performance metrics."""
        if not self._is_available():
            return {
                "status": "unavailable",
                "hit_ratio": 0,
                "total_requests": 0,
                "hits": 0,
                "misses": 0
            }
        
        try:
            redis_info = self.redis_client.info()
            keyspace = self.redis_client.info("keyspace") or {}
            
            # Calculate hit ratio
            total_requests = self.hits + self.misses
            hit_ratio = (self.hits / total_requests * 100) if total_requests > 0 else 0

            # Redis keyspace format varies; normalize to total keys (all DBs)
            def _parse_keyspace_entry(v: Any) -> int:
                if isinstance(v, dict):
                    return int(v.get("keys", 0) or 0)
                if isinstance(v, str):
                    # e.g. "keys=12,expires=0,avg_ttl=0"
                    for part in v.split(","):
                        if part.startswith("keys="):
                            return int(part.split("=", 1)[1] or 0)
                return 0

            key_count_total = 0
            for _, entry in (keyspace or {}).items():
                key_count_total += _parse_keyspace_entry(entry)
            
            return {
                "hit_ratio": round(hit_ratio, 2),
                "total_requests": total_requests,
                "hits": self.hits,
                "misses": self.misses,
                "cache_size": key_count_total,
                "memory_usage_mb": round(redis_info.get("used_memory", 0) / 1024 / 1024, 2),
                "memory_usage_human": redis_info.get("used_memory_human", "0B"),
                "max_memory": redis_info.get("maxmemory", 0),
                "max_memory_policy": redis_info.get("maxmemory_policy", "unknown"),
                "connected_clients": redis_info.get("connected_clients", 0),
                "uptime_seconds": redis_info.get("uptime_in_seconds", 0)
            }
            
        except Exception as e:
            logger.error(f"Failed to get cache stats: {e}")
            return {
                "error": str(e),
                "hit_ratio": 0,
                "total_requests": 0,
                "hits": 0,
                "misses": 0
            }
    
    def clear_all_cache(self) -> int:
        """
        Clear application cache entries (safe).

        IMPORTANT: Redis is also used by Celery broker/backend in dev. This method
        intentionally avoids flushing the full DB or deleting unrelated keys.
        """
        if not self._is_available():
            return 0
        
        try:
            patterns = [
                # New namespaced keys (v1)
                f"{self._key_prefix}:*",

                # Legacy keys (pre-namespace)
                "capabilities:*",
                "pricing:*",
                "models:*",
                "providers:ecosystem:*",
                "provider_full_config:*",
                "default-models:*",
                "provider_capabilities:*",
                "tool_cache:*",
                "file_cache:*",
            ]
            deleted_total = 0
            for pattern in patterns:
                deleted_total += self.delete_pattern(pattern)
            logger.info("Cleared application cache entries: %s keys", deleted_total)
            return deleted_total
            
        except Exception as e:
            logger.error(f"Failed to clear all cache: {e}")
            return 0
    
    def get_cache_keys(self, pattern: str = "*", limit: int = 5000) -> List[str]:
        """Get cache keys matching pattern (bounded)."""
        if not self._is_available():
            return []
        
        try:
            keys: List[str] = []
            for key in self._scan_keys(pattern):
                keys.append(key)
                if limit and len(keys) >= limit:
                    break
            return keys
        except Exception as e:
            logger.error(f"Failed to get cache keys: {e}")
            return []
    
    def _get_cache_config(self, ecosystem_id: int) -> Dict[str, Any]:
        """Get cache configuration for ecosystem."""
        try:
            # Use cascading config to get ecosystem-specific settings
            # For now, use defaults - can be enhanced later
            return {
                "capability_ttl": 86400,  # 24 hours
                "pricing_ttl": 86400,     # 24 hours
                "max_memory": "1gb",
                "policy": "allkeys-lru"
            }
        except Exception as e:
            logger.error(f"Failed to get cache config for ecosystem {ecosystem_id}: {e}")
            return {
                "capability_ttl": 86400,
                "pricing_ttl": 86400,
                "max_memory": "1gb",
                "policy": "allkeys-lru"
            }
    
    def get_json(self, key: str) -> Optional[Any]:
        """Get JSON data from cache."""
        if not self._is_available():
            return None
        
        try:
            cached_data = self.redis_client.get(key)
            if cached_data:
                self.hits += 1
                return json.loads(cached_data)
            else:
                self.misses += 1
                return None
        except Exception as e:
            logger.error(f"Failed to get JSON from cache for key {key}: {e}")
            return None
    
    def set_json(self, key: str, data: Any, ttl: int = 3600) -> bool:
        """Set JSON data in cache with TTL."""
        if not self._is_available():
            return False
        
        try:
            value = json.dumps(data)
            result = self.redis_client.setex(key, ttl, value)
            logger.debug("Cached JSON data for key %s (ttl=%ss)", key, ttl)
            return result
        except Exception as e:
            logger.error(f"Failed to set JSON in cache for key {key}: {e}")
            return False
    
    def delete(self, key: str) -> bool:
        """Delete a cache key."""
        if not self._is_available():
            return False

        try:
            result = self.redis_client.delete(key)
            logger.debug(f"Deleted cache key {key}")
            return bool(result)
        except Exception as e:
            logger.error(f"Failed to delete cache key {key}: {e}")
            return False

    def get_ecosystem_by_id(self, ecosystem_id: int, db) -> Optional[Dict[str, Any]]:
        """
        Get ecosystem data with caching.

        Avoids repeated DB queries for ecosystem lookups by caching results.
        """
        if not ecosystem_id:
            return None

        cache_key = self.build_key("ecosystem", "by_id", str(ecosystem_id))

        # Try cache first
        cached = self.get_json(cache_key)
        if cached:
            return cached

        # Query DB
        try:
            from modules.models import Ecosystem
            eco = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if eco:
                result = {"id": eco.id, "slug": eco.slug, "name": eco.name}
                self.set_json(cache_key, result, ttl=1800)  # 30 min cache
                return result
        except Exception as e:
            logger.error(f"Failed to get ecosystem {ecosystem_id}: {e}")

        return None

    def health_check(self) -> Dict[str, Any]:
        """Check Redis cache health."""
        if not self._is_available():
            return {
                "status": "unavailable",
                "connection": "disconnected",
                "operations": "disabled",
                "message": "Redis connection not available",
                "timestamp": datetime.now().isoformat()
            }
        
        try:
            # Test basic operations
            test_key = "health_check_test"
            test_value = "test_value"
            
            # Set test value
            self.redis_client.setex(test_key, 10, test_value)
            
            # Get test value
            retrieved = self.redis_client.get(test_key)
            
            # Clean up
            self.redis_client.delete(test_key)
            
            return {
                "status": "healthy" if retrieved == test_value else "unhealthy",
                "connection": "connected",
                "operations": "working" if retrieved == test_value else "failing",
                "timestamp": datetime.now().isoformat()
            }
            
        except Exception as e:
            return {
                "status": "unhealthy",
                "connection": "disconnected",
                "operations": "failing",
                "error": str(e),
                "timestamp": datetime.now().isoformat()
            }

# Global cache manager instance
cache_manager = RedisCacheManager()


def get_redis_client():
    """
    Get the shared Redis client for rate limiting and other operations.

    This provides a unified Redis connection for:
    - Rate limiting (global, MCP, auth, public API)
    - Caching
    - Session management

    Returns the Redis client or None if unavailable.
    Falls back gracefully to in-memory alternatives when Redis is down.
    """
    return cache_manager.redis_client


def rate_limit_incr(key: str, ttl_seconds: int) -> int | None:
    """
    Increment a rate limit counter atomically with TTL.

    Used by all rate limiters in the platform for consistent behavior.

    Args:
        key: Rate limit key (e.g., "ratelimit:auth:user123:1234567890")
        ttl_seconds: Seconds until key expires

    Returns:
        Current count after increment, or None if Redis unavailable
    """
    client = get_redis_client()
    if client is None:
        return None

    try:
        pipe = client.pipeline()
        pipe.incr(key, 1)
        pipe.expire(key, ttl_seconds)
        results = pipe.execute()
        return int(results[0])
    except Exception as e:
        logger.warning(f"Rate limit incr failed for {key}: {e}")
        return None


def rate_limit_get(key: str) -> int | None:
    """
    Get current rate limit counter value.

    Args:
        key: Rate limit key

    Returns:
        Current count or None if key doesn't exist or Redis unavailable
    """
    client = get_redis_client()
    if client is None:
        return None

    try:
        count = client.get(key)
        return int(count) if count else None
    except Exception as e:
        logger.warning(f"Rate limit get failed for {key}: {e}")
        return None