"""
Three-Tier Distributed Credential Cache Manager

Provides a high-performance credential lookup system with:
- L1: Process-local LRU cache (30s TTL, 1000 entries) - <1ms lookup
- L2: Redis distributed cache (5min TTL, encrypted) - <5ms lookup
- L3: Database (source of truth) - fallback only

Features:
- Batch loading (1 query loads all ecosystem credentials)
- Pub/sub invalidation (real-time cross-container updates)
- Startup preloading (warm cache on boot)
- Encrypted Redis storage (defense in depth)
- Cascade support (admin ecosystem fallback)

Configuration via environment:
    CREDENTIAL_CACHE_L1_TTL=30           # Process cache TTL (seconds)
    CREDENTIAL_CACHE_L2_TTL=300          # Redis cache TTL (seconds)
    CREDENTIAL_CACHE_ENABLED=true        # Enable/disable caching
    CREDENTIAL_CACHE_L1_MAX_SIZE=1000    # Max L1 entries per ecosystem
"""

import os
import json
import time
import logging
import threading
from typing import Dict, Any, Optional, List, Tuple, Set
from datetime import datetime, timezone
from collections import OrderedDict
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Configuration defaults
DEFAULT_L1_TTL = 30  # 30 seconds
DEFAULT_L2_TTL = 300  # 5 minutes
DEFAULT_L1_MAX_SIZE = 1000
DEFAULT_PRELOAD_DELAY = 10  # seconds


@dataclass
class CacheEntry:
    """A cached credential entry with metadata."""
    value: str
    cached_at: float
    ttl: float
    source_ecosystem_id: Optional[int] = None  # For cascade tracking

    @property
    def is_expired(self) -> bool:
        return time.time() > (self.cached_at + self.ttl)

    @property
    def age_seconds(self) -> float:
        return time.time() - self.cached_at


class CacheStats:
    """
    Thread-safe statistics for cache performance monitoring.

    Uses a lock to ensure atomic increments under concurrent access.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._l1_hits = 0
        self._l1_misses = 0
        self._l2_hits = 0
        self._l2_misses = 0
        self._l3_hits = 0
        self._l3_misses = 0
        self._invalidations = 0
        self._preloads = 0
        self._errors = 0

    def _increment(self, attr: str, value: int = 1) -> None:
        """Thread-safe increment."""
        with self._lock:
            setattr(self, f"_{attr}", getattr(self, f"_{attr}") + value)

    @property
    def l1_hits(self) -> int:
        return self._l1_hits

    @l1_hits.setter
    def l1_hits(self, value: int) -> None:
        with self._lock:
            self._l1_hits = value

    def incr_l1_hits(self) -> None:
        self._increment("l1_hits")

    @property
    def l1_misses(self) -> int:
        return self._l1_misses

    def incr_l1_misses(self) -> None:
        self._increment("l1_misses")

    @property
    def l2_hits(self) -> int:
        return self._l2_hits

    def incr_l2_hits(self) -> None:
        self._increment("l2_hits")

    @property
    def l2_misses(self) -> int:
        return self._l2_misses

    def incr_l2_misses(self) -> None:
        self._increment("l2_misses")

    @property
    def l3_hits(self) -> int:
        return self._l3_hits

    def incr_l3_hits(self) -> None:
        self._increment("l3_hits")

    @property
    def l3_misses(self) -> int:
        return self._l3_misses

    def incr_l3_misses(self) -> None:
        self._increment("l3_misses")

    @property
    def invalidations(self) -> int:
        return self._invalidations

    def incr_invalidations(self) -> None:
        self._increment("invalidations")

    @property
    def preloads(self) -> int:
        return self._preloads

    def incr_preloads(self) -> None:
        self._increment("preloads")

    @property
    def errors(self) -> int:
        return self._errors

    def incr_errors(self) -> None:
        self._increment("errors")

    @property
    def total_requests(self) -> int:
        with self._lock:
            return self._l1_hits + self._l2_hits + self._l3_hits + self._l3_misses

    @property
    def l1_hit_ratio(self) -> float:
        with self._lock:
            total_l1 = self._l1_hits + self._l1_misses
            return (self._l1_hits / total_l1 * 100) if total_l1 > 0 else 0

    @property
    def overall_hit_ratio(self) -> float:
        with self._lock:
            hits = self._l1_hits + self._l2_hits + self._l3_hits
            total = hits + self._l3_misses
            return (hits / total * 100) if total > 0 else 0

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "l1_hits": self._l1_hits,
                "l1_misses": self._l1_misses,
                "l2_hits": self._l2_hits,
                "l2_misses": self._l2_misses,
                "l3_hits": self._l3_hits,
                "l3_misses": self._l3_misses,
                "invalidations": self._invalidations,
                "preloads": self._preloads,
                "errors": self._errors,
                "total_requests": self._l1_hits + self._l2_hits + self._l3_hits + self._l3_misses,
                "l1_hit_ratio": round(
                    (self._l1_hits / (self._l1_hits + self._l1_misses) * 100)
                    if (self._l1_hits + self._l1_misses) > 0 else 0, 2
                ),
                "overall_hit_ratio": round(
                    ((self._l1_hits + self._l2_hits + self._l3_hits) /
                     (self._l1_hits + self._l2_hits + self._l3_hits + self._l3_misses) * 100)
                    if (self._l1_hits + self._l2_hits + self._l3_hits + self._l3_misses) > 0 else 0, 2
                ),
            }


class LRUCache:
    """Thread-safe LRU cache with TTL support."""

    def __init__(self, max_size: int = DEFAULT_L1_MAX_SIZE):
        self._cache: OrderedDict[str, CacheEntry] = OrderedDict()
        self._max_size = max_size
        self._lock = threading.RLock()

    def get(self, key: str) -> Optional[CacheEntry]:
        """Get an entry, returning None if missing or expired."""
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None

            if entry.is_expired:
                del self._cache[key]
                return None

            # Move to end (most recently used)
            self._cache.move_to_end(key)
            return entry

    def set(self, key: str, entry: CacheEntry) -> None:
        """Set an entry, evicting oldest if at capacity."""
        with self._lock:
            if key in self._cache:
                del self._cache[key]

            self._cache[key] = entry
            self._cache.move_to_end(key)

            # Evict oldest entries if over capacity
            while len(self._cache) > self._max_size:
                self._cache.popitem(last=False)

    def delete(self, key: str) -> bool:
        """Delete an entry, returning True if it existed."""
        with self._lock:
            if key in self._cache:
                del self._cache[key]
                return True
            return False

    def delete_prefix(self, prefix: str) -> int:
        """Delete all entries with keys starting with prefix."""
        with self._lock:
            keys_to_delete = [k for k in self._cache.keys() if k.startswith(prefix)]
            for key in keys_to_delete:
                del self._cache[key]
            return len(keys_to_delete)

    def clear(self) -> int:
        """Clear all entries, returning count deleted."""
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
            return count

    def size(self) -> int:
        """Return current number of entries."""
        with self._lock:
            return len(self._cache)

    def keys(self) -> List[str]:
        """Return list of all keys."""
        with self._lock:
            return list(self._cache.keys())


class CredentialCacheManager:
    """
    Three-tier distributed credential cache.

    Provides fast credential lookups with:
    - L1: In-process LRU cache (instant)
    - L2: Redis distributed cache (fast, cross-container)
    - L3: Database (source of truth)

    Usage:
        manager = CredentialCacheManager()

        # Get a credential (checks all tiers)
        value = manager.get_credential(ecosystem_id=1, key="api:openai:api_key")

        # Invalidate after update
        manager.invalidate_credential(ecosystem_id=1, key="api:openai:api_key")

        # Preload all credentials for an ecosystem
        manager.preload_ecosystem(ecosystem_id=1)
    """

    _instance: Optional["CredentialCacheManager"] = None

    def __new__(cls) -> "CredentialCacheManager":
        """Singleton pattern for shared state across the application."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        """Initialize the cache manager (once)."""
        if getattr(self, "_initialized", False):
            return

        # Configuration from environment
        self._enabled = os.getenv("CREDENTIAL_CACHE_ENABLED", "true").lower() == "true"
        self._l1_ttl = int(os.getenv("CREDENTIAL_CACHE_L1_TTL", str(DEFAULT_L1_TTL)))
        self._l2_ttl = int(os.getenv("CREDENTIAL_CACHE_L2_TTL", str(DEFAULT_L2_TTL)))
        self._l1_max_size = int(os.getenv("CREDENTIAL_CACHE_L1_MAX_SIZE", str(DEFAULT_L1_MAX_SIZE)))

        # L1 cache: Per-ecosystem LRU caches
        self._l1_caches: Dict[int, LRUCache] = {}
        self._l1_lock = threading.Lock()

        # Statistics
        self._stats = CacheStats()

        # Redis client (lazy loaded)
        self._redis_client = None
        self._redis_available = None

        # Pub/sub subscriber thread
        self._pubsub_thread = None
        self._pubsub_running = False

        # Key prefix for Redis
        env = (os.getenv("ENVIRONMENT") or "development").strip().lower()
        self._key_prefix = f"lf:{env}:cred"
        self._invalidation_channel = f"{self._key_prefix}:invalidate"

        self._initialized = True
        logger.info(
            f"CredentialCacheManager initialized: enabled={self._enabled}, "
            f"l1_ttl={self._l1_ttl}s, l2_ttl={self._l2_ttl}s"
        )

    # =========================================================================
    # Redis Client Management
    # =========================================================================

    def _get_redis_client(self):
        """Get or create Redis client."""
        if self._redis_client is not None:
            return self._redis_client

        try:
            from modules.cache_manager import get_redis_client
            self._redis_client = get_redis_client()
            self._redis_available = self._redis_client is not None
            return self._redis_client
        except Exception as e:
            logger.warning(f"Redis client unavailable for credential cache: {e}")
            self._redis_available = False
            return None

    def _is_redis_available(self) -> bool:
        """
        Check if Redis is available.

        Re-checks connection if previously unavailable to handle reconnection.
        """
        if self._redis_available is None:
            self._get_redis_client()
            return self._redis_available or False

        # If previously unavailable, try to reconnect
        if not self._redis_available:
            self._redis_client = None  # Reset to force reconnection attempt
            self._redis_available = None
            self._get_redis_client()

        # Verify connection is still alive
        if self._redis_available and self._redis_client:
            try:
                self._redis_client.ping()
            except Exception:
                logger.warning("Redis connection lost, will retry on next request")
                self._redis_available = False
                self._redis_client = None

        return self._redis_available or False

    # =========================================================================
    # Key Building
    # =========================================================================

    def _l2_key(self, ecosystem_id: int, secret_key: str) -> str:
        """Build Redis key for a credential."""
        return f"{self._key_prefix}:eco:{ecosystem_id}:key:{secret_key}"

    def _lock_key(self, ecosystem_id: int) -> str:
        """Build preload lock key."""
        return f"{self._key_prefix}:lock:{ecosystem_id}"

    def _warm_key(self, ecosystem_id: int) -> str:
        """Build warm marker key."""
        return f"{self._key_prefix}:warm:{ecosystem_id}"

    # =========================================================================
    # L1 Cache Operations
    # =========================================================================

    def _get_l1_cache(self, ecosystem_id: int) -> LRUCache:
        """Get or create L1 cache for an ecosystem."""
        with self._l1_lock:
            if ecosystem_id not in self._l1_caches:
                self._l1_caches[ecosystem_id] = LRUCache(self._l1_max_size)
            return self._l1_caches[ecosystem_id]

    def _l1_get(self, ecosystem_id: int, key: str) -> Optional[str]:
        """Get from L1 cache."""
        cache = self._get_l1_cache(ecosystem_id)
        entry = cache.get(key)
        if entry:
            self._stats.incr_l1_hits()
            return entry.value
        self._stats.incr_l1_misses()
        return None

    def _l1_set(
        self,
        ecosystem_id: int,
        key: str,
        value: str,
        source_ecosystem_id: Optional[int] = None
    ) -> None:
        """Set in L1 cache."""
        cache = self._get_l1_cache(ecosystem_id)
        entry = CacheEntry(
            value=value,
            cached_at=time.time(),
            ttl=self._l1_ttl,
            source_ecosystem_id=source_ecosystem_id,
        )
        cache.set(key, entry)

    def _l1_delete(self, ecosystem_id: int, key: str) -> bool:
        """Delete from L1 cache."""
        cache = self._get_l1_cache(ecosystem_id)
        return cache.delete(key)

    def _l1_clear_ecosystem(self, ecosystem_id: int) -> int:
        """Clear all L1 entries for an ecosystem."""
        if ecosystem_id in self._l1_caches:
            count = self._l1_caches[ecosystem_id].clear()
            return count
        return 0

    # =========================================================================
    # L2 Cache Operations (Redis)
    # =========================================================================

    def _l2_get(self, ecosystem_id: int, key: str) -> Optional[str]:
        """Get from L2 cache (Redis)."""
        if not self._is_redis_available():
            return None

        try:
            redis_key = self._l2_key(ecosystem_id, key)
            encrypted_value = self._get_redis_client().get(redis_key)
        except Exception as e:
            # Transient Redis error (connection lost, etc.) — treat as a miss,
            # but do NOT evict: the entry may still be valid once Redis recovers.
            logger.warning(f"L2 cache get failed for {key}: {e}")
            self._stats.incr_errors()
            return None

        if not encrypted_value:
            self._stats.incr_l2_misses()
            return None

        from modules.services.credential_cache_encryption import decrypt_from_cache
        try:
            value = decrypt_from_cache(encrypted_value)
        except Exception as e:
            # The cached blob was encrypted under a previous key — APP_SECRET or
            # CREDENTIAL_CACHE_ENCRYPTION_KEY rotated (e.g. after a reset), so it
            # can NEVER decrypt. Evict it so the next read is a clean miss that
            # re-caches under the current key (via the L3 path in get_credential),
            # instead of every read re-failing decryption and falling through to
            # the slow source path. Cache entries carry no key-version stamp, so
            # this reactive eviction is how a rotated key heals. Observed
            # post-reset as ~80 repeated "key may have changed" failures on the
            # per-call-hot api:openrouter:api_key, flooding warnings and slowing
            # the internal credential endpoint every MCP/LLM call hits.
            logger.warning(f"L2 cache decrypt failed for {key}; evicting stale entry: {e}")
            self._stats.incr_errors()
            self._l2_delete(ecosystem_id, key)
            self._stats.incr_l2_misses()
            return None

        self._stats.incr_l2_hits()
        return value

    def _l2_set(
        self,
        ecosystem_id: int,
        key: str,
        value: str,
        ttl: Optional[int] = None
    ) -> bool:
        """Set in L2 cache (Redis)."""
        if not self._is_redis_available():
            return False

        try:
            from modules.services.credential_cache_encryption import encrypt_for_cache

            redis_key = self._l2_key(ecosystem_id, key)
            encrypted_value = encrypt_for_cache(value)
            cache_ttl = ttl or self._l2_ttl

            self._get_redis_client().setex(redis_key, cache_ttl, encrypted_value)
            return True
        except Exception as e:
            logger.warning(f"L2 cache set failed for {key}: {e}")
            self._stats.incr_errors()
            return False

    def _l2_delete(self, ecosystem_id: int, key: str) -> bool:
        """Delete from L2 cache (Redis)."""
        if not self._is_redis_available():
            return False

        try:
            redis_key = self._l2_key(ecosystem_id, key)
            return bool(self._get_redis_client().delete(redis_key))
        except Exception as e:
            logger.warning(f"L2 cache delete failed for {key}: {e}")
            self._stats.incr_errors()
            return False

    def _l2_delete_pattern(self, pattern: str) -> int:
        """Delete all L2 keys matching pattern."""
        if not self._is_redis_available():
            return 0

        try:
            client = self._get_redis_client()
            count = 0
            cursor = 0
            while True:
                cursor, keys = client.scan(cursor, match=pattern, count=500)
                if keys:
                    count += client.delete(*keys)
                if cursor == 0:
                    break
            return count
        except Exception as e:
            logger.warning(f"L2 cache pattern delete failed for {pattern}: {e}")
            self._stats.incr_errors()
            return 0

    def _l2_set_batch(
        self,
        ecosystem_id: int,
        credentials: Dict[str, str],
        ttl: Optional[int] = None
    ) -> int:
        """Set multiple credentials in L2 cache atomically."""
        if not self._is_redis_available() or not credentials:
            return 0

        try:
            from modules.services.credential_cache_encryption import encrypt_for_cache

            cache_ttl = ttl or self._l2_ttl
            pipe = self._get_redis_client().pipeline()

            for key, value in credentials.items():
                redis_key = self._l2_key(ecosystem_id, key)
                encrypted_value = encrypt_for_cache(value)
                pipe.setex(redis_key, cache_ttl, encrypted_value)

            results = pipe.execute()
            return sum(1 for r in results if r)
        except Exception as e:
            logger.warning(f"L2 batch set failed for ecosystem {ecosystem_id}: {e}")
            self._stats.incr_errors()
            return 0

    # =========================================================================
    # L3 Operations (Database)
    # =========================================================================

    def _l3_get(self, ecosystem_id: int, key: str) -> Optional[str]:
        """Get from L3 (database)."""
        try:
            from modules.providers.secrets.factory import SecretsProviderFactory
            provider = SecretsProviderFactory.get_provider(ecosystem_id)
            value = provider.get_secret(key)

            if value:
                self._stats.incr_l3_hits()
                return value

            self._stats.incr_l3_misses()
            return None
        except Exception as e:
            logger.warning(f"L3 cache get failed for {key}: {e}")
            self._stats.incr_errors()
            return None

    def _l3_batch_load(self, ecosystem_id: int) -> Dict[str, str]:
        """Load all credentials for an ecosystem from database."""
        try:
            from modules.providers.secrets.factory import SecretsProviderFactory
            provider = SecretsProviderFactory.get_provider(ecosystem_id)

            # Use batch_load_all if available
            if hasattr(provider, "batch_load_all"):
                return provider.batch_load_all()

            # Fallback: list and load individually (less efficient)
            secrets = provider.list_secrets()
            result = {}
            for secret in secrets:
                key = secret.get("key")
                if key:
                    value = provider.get_secret(key)
                    if value:
                        result[key] = value
            return result
        except Exception as e:
            logger.warning(f"L3 batch load failed for ecosystem {ecosystem_id}: {e}")
            self._stats.incr_errors()
            return {}

    # =========================================================================
    # Public API
    # =========================================================================

    def get_credential(
        self,
        ecosystem_id: int,
        key: str,
        include_cascade: bool = False
    ) -> Optional[str]:
        """
        Get a credential with three-tier lookup.

        Lookup order:
        1. L1 process cache (instant)
        2. L2 Redis cache (fast)
        3. L3 database (fallback)

        Args:
            ecosystem_id: Ecosystem to look up
            key: Secret key (e.g., "api:openai:api_key")
            include_cascade: If True, also check admin ecosystem (ID 1)

        Returns:
            Decrypted credential value or None
        """
        # Validate inputs
        if not isinstance(ecosystem_id, int) or ecosystem_id < 1:
            logger.warning(f"Invalid ecosystem_id for credential lookup: {ecosystem_id}")
            return None

        if not key or not isinstance(key, str):
            logger.warning(f"Invalid key for credential lookup: {key}")
            return None

        if not self._enabled:
            return self._l3_get(ecosystem_id, key)

        # L1 lookup
        value = self._l1_get(ecosystem_id, key)
        if value is not None:
            return value

        # L2 lookup
        value = self._l2_get(ecosystem_id, key)
        if value is not None:
            # Populate L1 from L2 hit
            self._l1_set(ecosystem_id, key, value, source_ecosystem_id=ecosystem_id)
            return value

        # L3 lookup
        value = self._l3_get(ecosystem_id, key)
        if value is not None:
            # Populate L1 and L2 from L3 hit
            self._l1_set(ecosystem_id, key, value, source_ecosystem_id=ecosystem_id)
            self._l2_set(ecosystem_id, key, value)
            return value

        # Optional cascade to admin ecosystem
        if include_cascade and ecosystem_id != 1:
            value = self.get_credential(ecosystem_id=1, key=key, include_cascade=False)
            if value is not None:
                # Cache in requesting ecosystem's L1 (with cascade tracking)
                self._l1_set(ecosystem_id, key, value, source_ecosystem_id=1)
                return value

        return None

    def invalidate_credential(self, ecosystem_id: int, key: str) -> None:
        """
        Invalidate a credential across all tiers and containers.

        Args:
            ecosystem_id: Ecosystem containing the credential
            key: Secret key to invalidate
        """
        # Validate ecosystem_id
        if not isinstance(ecosystem_id, int) or ecosystem_id < 1:
            logger.warning(f"Invalid ecosystem_id for invalidation: {ecosystem_id}")
            return

        self._stats.incr_invalidations()

        # Clear L1
        self._l1_delete(ecosystem_id, key)

        # Clear L2
        self._l2_delete(ecosystem_id, key)

        # If invalidating admin ecosystem (ID 1), also clear cascaded entries
        # in other ecosystems that may have cached admin credentials
        if ecosystem_id == 1:
            self._invalidate_cascaded_entries(key)

        # Publish invalidation event for other containers
        self._publish_invalidation(ecosystem_id, key)

        logger.debug(f"Invalidated credential: ecosystem={ecosystem_id}, key={key}")

    def _invalidate_cascaded_entries(self, key: str) -> None:
        """
        Invalidate L1 entries in other ecosystems that cascaded from admin.

        When admin ecosystem credentials change, we need to clear any
        entries in other ecosystems that may have cached the admin value.
        """
        with self._l1_lock:
            for eco_id, cache in self._l1_caches.items():
                if eco_id == 1:
                    continue  # Skip admin ecosystem itself
                # Delete the key if it exists (may have been cascaded)
                cache.delete(key)

    def invalidate_ecosystem(self, ecosystem_id: int) -> int:
        """
        Invalidate all credentials for an ecosystem.

        Args:
            ecosystem_id: Ecosystem to invalidate

        Returns:
            Number of entries invalidated
        """
        # Validate ecosystem_id
        if not isinstance(ecosystem_id, int) or ecosystem_id < 1:
            logger.warning(f"Invalid ecosystem_id for ecosystem invalidation: {ecosystem_id}")
            return 0

        self._stats.incr_invalidations()

        # Clear L1
        l1_count = self._l1_clear_ecosystem(ecosystem_id)

        # Clear L2
        pattern = f"{self._key_prefix}:eco:{ecosystem_id}:*"
        l2_count = self._l2_delete_pattern(pattern)

        # If invalidating admin ecosystem, also clear all L1 caches
        # since any ecosystem could have cascaded admin credentials
        if ecosystem_id == 1:
            with self._l1_lock:
                for eco_id, cache in self._l1_caches.items():
                    if eco_id != 1:
                        cache.clear()

        # Publish invalidation event
        self._publish_invalidation(ecosystem_id, "*")

        total = l1_count + l2_count
        logger.info(f"Invalidated ecosystem {ecosystem_id}: {total} entries")
        return total

    def preload_ecosystem(
        self,
        ecosystem_id: int,
        force: bool = False
    ) -> int:
        """
        Preload all credentials for an ecosystem into cache.

        Uses distributed locking to prevent stampede from multiple
        workers trying to preload simultaneously.

        Args:
            ecosystem_id: Ecosystem to preload
            force: Skip lock and warm check if True

        Returns:
            Number of credentials loaded
        """
        # Validate ecosystem_id
        if not isinstance(ecosystem_id, int) or ecosystem_id < 1:
            logger.warning(f"Invalid ecosystem_id for preload: {ecosystem_id}")
            return 0

        self._stats.incr_preloads()

        if not force:
            # Check if already warm
            if self._is_ecosystem_warm(ecosystem_id):
                logger.debug(f"Ecosystem {ecosystem_id} already warm, skipping preload")
                return 0

            # Try to acquire preload lock
            if not self._acquire_preload_lock(ecosystem_id):
                logger.debug(f"Preload lock busy for ecosystem {ecosystem_id}")
                return 0

        try:
            # Load all credentials from database
            credentials = self._l3_batch_load(ecosystem_id)
            if not credentials:
                return 0

            # Populate L1
            for key, value in credentials.items():
                self._l1_set(ecosystem_id, key, value, source_ecosystem_id=ecosystem_id)

            # Populate L2 (batch)
            self._l2_set_batch(ecosystem_id, credentials)

            # Mark as warm
            self._mark_ecosystem_warm(ecosystem_id)

            logger.info(f"Preloaded {len(credentials)} credentials for ecosystem {ecosystem_id}")
            return len(credentials)
        finally:
            if not force:
                self._release_preload_lock(ecosystem_id)

    # =========================================================================
    # Pub/Sub Invalidation
    # =========================================================================

    def _publish_invalidation(self, ecosystem_id: int, key: str) -> None:
        """Publish an invalidation event to other containers."""
        if not self._is_redis_available():
            return

        try:
            message = json.dumps({
                "ecosystem_id": ecosystem_id,
                "key": key,
                "timestamp": time.time(),
            })
            self._get_redis_client().publish(self._invalidation_channel, message)
        except Exception as e:
            logger.warning(f"Failed to publish invalidation: {e}")

    def _handle_invalidation_message(self, message: str) -> None:
        """
        Handle an invalidation message from another container.

        Note: Messages are received via Redis pub/sub within the trusted
        internal network. The message format is validated but not cryptographically
        authenticated since all publishers are trusted platform containers.
        """
        try:
            data = json.loads(message)

            # Validate message structure
            if not isinstance(data, dict):
                logger.warning("Invalid invalidation message: not a dict")
                return

            ecosystem_id = data.get("ecosystem_id")
            key = data.get("key")

            # Strict validation
            if ecosystem_id is None or not isinstance(ecosystem_id, int):
                logger.warning(f"Invalid ecosystem_id in invalidation: {ecosystem_id}")
                return

            if ecosystem_id < 1:
                logger.warning(f"Invalid ecosystem_id range in invalidation: {ecosystem_id}")
                return

            if key is None or not isinstance(key, str):
                logger.warning(f"Invalid key in invalidation: {key}")
                return

            # Limit key length to prevent memory issues
            if len(key) > 1000:
                logger.warning(f"Key too long in invalidation message: {len(key)}")
                return

            if key == "*":
                # Full ecosystem invalidation
                self._l1_clear_ecosystem(ecosystem_id)
                # If admin ecosystem, also clear cascaded entries
                if ecosystem_id == 1:
                    with self._l1_lock:
                        for eco_id, cache in self._l1_caches.items():
                            if eco_id != 1:
                                cache.clear()
            else:
                # Single key invalidation
                self._l1_delete(ecosystem_id, key)
                # If admin ecosystem, also invalidate cascaded entries
                if ecosystem_id == 1:
                    self._invalidate_cascaded_entries(key)

            logger.debug(f"Handled invalidation: ecosystem={ecosystem_id}, key={key}")
        except json.JSONDecodeError:
            logger.warning("Invalid JSON in invalidation message")
        except Exception as e:
            logger.warning(f"Failed to handle invalidation message: {e}")

    def start_invalidation_subscriber(self) -> None:
        """Start background thread to listen for invalidation events.

        The listener is wrapped in a reconnect loop because Redis pubsub
        connections inherit the global client's ``socket_timeout``, and a
        long-idle pubsub will surface that timeout as
        ``ConnectionError("Timeout reading from socket")``. Prior to this
        change, that single timeout terminated the subscriber thread —
        cached credentials were then *never* invalidated, and agents
        silently kept using stale config. Observed live on 2026-05-12: 3
        ``Invalidation subscriber error`` events / 1 h, each killing a
        subscriber permanently for that process.

        The loop reconnects with capped exponential backoff (1 s → 30 s)
        on transient errors. ``stop_invalidation_subscriber`` still works:
        flipping ``_pubsub_running = False`` causes the next listen() call
        to bail out of the inner for-loop and the outer while-loop to exit.
        """
        if self._pubsub_running or not self._is_redis_available():
            return

        def _subscriber_loop():
            import time as _time

            # Import lazily so the module loads cleanly even when redis-py
            # isn't installed (the rest of the credential cache degrades
            # gracefully to L1-only in that case).
            try:
                import redis.exceptions as _redis_exc
            except Exception:
                _redis_exc = None  # type: ignore[assignment]

            backoff_s = 1.0
            max_backoff_s = 30.0
            try:
                while self._pubsub_running:
                    pubsub = None
                    try:
                        pubsub = self._get_redis_client().pubsub()
                        pubsub.subscribe(self._invalidation_channel)
                        logger.info(
                            "Credential cache invalidation subscriber started"
                        )
                        # Connect succeeded — reset backoff for next reconnect.
                        backoff_s = 1.0

                        for message in pubsub.listen():
                            if not self._pubsub_running:
                                break
                            if message["type"] == "message":
                                self._handle_invalidation_message(message["data"])

                        # Inner listen() exited cleanly (likely because
                        # _pubsub_running flipped to False during stop).
                        break

                    except Exception as e:
                        # Classify: timeouts and connection errors are
                        # transient. Anything else exits the loop.
                        transient = isinstance(
                            e, (ConnectionError, TimeoutError, OSError)
                        )
                        if _redis_exc is not None:
                            transient = transient or isinstance(
                                e,
                                (
                                    _redis_exc.TimeoutError,
                                    _redis_exc.ConnectionError,
                                ),
                            )
                        if not transient or not self._pubsub_running:
                            logger.error(
                                "Invalidation subscriber error (terminating): %s",
                                e,
                            )
                            break

                        logger.info(
                            "Invalidation subscriber transient failure, "
                            "reconnecting in %.1fs: %s",
                            backoff_s, e,
                        )
                        _time.sleep(backoff_s)
                        backoff_s = min(backoff_s * 2, max_backoff_s)

                    finally:
                        # Tear down the pubsub before reconnecting so we
                        # don't leak the connection back into the pool.
                        if pubsub is not None:
                            try:
                                pubsub.close()
                            except Exception:
                                pass
            finally:
                self._pubsub_running = False

        self._pubsub_running = True
        self._pubsub_thread = threading.Thread(
            target=_subscriber_loop,
            daemon=True,
            name="credential-cache-invalidation"
        )
        self._pubsub_thread.start()

    def stop_invalidation_subscriber(self) -> None:
        """Stop the invalidation subscriber thread."""
        self._pubsub_running = False
        if self._pubsub_thread and self._pubsub_thread.is_alive():
            self._pubsub_thread.join(timeout=2.0)

    # =========================================================================
    # Preload Lock/Warm Management
    # =========================================================================

    def _acquire_preload_lock(self, ecosystem_id: int, ttl: int = 60) -> bool:
        """Acquire a distributed preload lock."""
        if not self._is_redis_available():
            return True  # Allow if no Redis

        try:
            lock_key = self._lock_key(ecosystem_id)
            # SETNX semantics via SET NX EX
            result = self._get_redis_client().set(
                lock_key, "1", nx=True, ex=ttl
            )
            return result is True
        except Exception as e:
            logger.warning(f"Failed to acquire preload lock: {e}")
            return True  # Allow on error

    def _release_preload_lock(self, ecosystem_id: int) -> None:
        """Release a preload lock."""
        if not self._is_redis_available():
            return

        try:
            lock_key = self._lock_key(ecosystem_id)
            self._get_redis_client().delete(lock_key)
        except Exception as e:
            logger.warning(f"Failed to release preload lock: {e}")

    def _is_ecosystem_warm(self, ecosystem_id: int) -> bool:
        """Check if ecosystem was recently preloaded."""
        if not self._is_redis_available():
            return False

        try:
            warm_key = self._warm_key(ecosystem_id)
            return bool(self._get_redis_client().exists(warm_key))
        except Exception:
            return False

    def _mark_ecosystem_warm(self, ecosystem_id: int, ttl: int = 900) -> None:
        """Mark ecosystem as warm (15min default)."""
        if not self._is_redis_available():
            return

        try:
            warm_key = self._warm_key(ecosystem_id)
            self._get_redis_client().setex(warm_key, ttl, "1")
        except Exception as e:
            logger.warning(f"Failed to mark ecosystem warm: {e}")

    # =========================================================================
    # Health and Stats
    # =========================================================================

    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        l1_size = sum(c.size() for c in self._l1_caches.values())

        return {
            "enabled": self._enabled,
            "l1_ttl": self._l1_ttl,
            "l2_ttl": self._l2_ttl,
            "l1_size": l1_size,
            "l1_ecosystems": len(self._l1_caches),
            "redis_available": self._is_redis_available(),
            "pubsub_running": self._pubsub_running,
            **self._stats.to_dict(),
        }

    def health_check(self) -> Dict[str, Any]:
        """Perform health check."""
        health = {
            "status": "healthy",
            "enabled": self._enabled,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        if not self._enabled:
            health["status"] = "disabled"
            return health

        # Check L1
        health["l1"] = {
            "status": "healthy",
            "ecosystems": len(self._l1_caches),
            "total_entries": sum(c.size() for c in self._l1_caches.values()),
        }

        # Check L2 (Redis)
        if self._is_redis_available():
            try:
                self._get_redis_client().ping()
                health["l2"] = {"status": "healthy", "type": "redis"}
            except Exception as e:
                health["l2"] = {"status": "unhealthy", "error": str(e)}
                health["status"] = "degraded"
        else:
            health["l2"] = {"status": "unavailable"}
            health["status"] = "degraded"

        # Stats summary
        health["stats"] = self._stats.to_dict()

        return health

    _reset_lock = threading.Lock()

    @classmethod
    def reset(cls) -> None:
        """
        Reset the singleton (for testing).

        Thread-safe reset that stops subscribers and clears all state.
        """
        with cls._reset_lock:
            if cls._instance is not None:
                try:
                    cls._instance.stop_invalidation_subscriber()
                except Exception as e:
                    logger.warning(f"Error stopping subscriber during reset: {e}")
                cls._instance._initialized = False
                cls._instance = None


# Convenience function to get the singleton
def get_credential_cache_manager() -> CredentialCacheManager:
    """Get the credential cache manager singleton."""
    return CredentialCacheManager()
