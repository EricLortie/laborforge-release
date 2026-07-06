"""
Graph Cache with TTL and LRU Eviction

Provides efficient caching of LangGraph instances with:
- TTL (time-to-live) automatic expiration
- LRU (least recently used) eviction when max size is reached
- Thread-safe operations for concurrent access
- Cache metrics for monitoring and debugging
"""

import time
import logging
import threading
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, Tuple, List
from collections import OrderedDict

# Import TRACE level support (registered in log_handlers_utils)
from modules.log_handlers_utils import TRACE_LEVEL  # noqa: F401 - registers TRACE level

logger = logging.getLogger(__name__)


@dataclass
class CacheEntry:
    """A cached graph entry with metadata."""
    graph: Any                      # The cached LangGraph instance
    created_at: float               # Timestamp when entry was created
    last_accessed: float            # Timestamp when entry was last accessed
    access_count: int = 0           # Number of times this entry was accessed
    conversation_id: int = 0        # Associated conversation ID
    agent_id: int = 0               # Associated agent ID


@dataclass
class CacheMetrics:
    """Metrics for cache performance monitoring."""
    hits: int = 0                   # Cache hit count
    misses: int = 0                 # Cache miss count
    evictions: int = 0              # Entries evicted due to size limit
    expirations: int = 0            # Entries expired due to TTL
    invalidations: int = 0          # Manual invalidations

    @property
    def hit_rate(self) -> float:
        """Calculate cache hit rate as percentage."""
        total = self.hits + self.misses
        return (self.hits / total * 100) if total > 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        """Convert metrics to dictionary for logging/monitoring."""
        return {
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": f"{self.hit_rate:.1f}%",
            "evictions": self.evictions,
            "expirations": self.expirations,
            "invalidations": self.invalidations,
        }


class GraphCache:
    """
    Thread-safe LRU cache for LangGraph instances with TTL support.

    Usage:
        cache = GraphCache(max_size=100, ttl_seconds=300)

        # Get or create graph
        graph = cache.get(conversation_id, agent_id)
        if graph is None:
            graph = build_graph(...)
            cache.set(conversation_id, agent_id, graph)

        # Invalidate when configuration changes
        cache.invalidate(conversation_id, agent_id)

        # Get cache statistics
        metrics = cache.get_metrics()
    """

    def __init__(
        self,
        max_size: int = 100,
        ttl_seconds: float = 300,  # 5 minutes default
        cleanup_interval: float = 60,  # Check for expired entries every minute
    ):
        """
        Initialize GraphCache.

        Args:
            max_size: Maximum number of entries to cache (LRU eviction when exceeded)
            ttl_seconds: Time-to-live for cache entries in seconds
            cleanup_interval: How often to check for expired entries (seconds)
        """
        self._max_size = max_size
        self._ttl_seconds = ttl_seconds
        self._cleanup_interval = cleanup_interval

        # Use OrderedDict for LRU ordering
        self._cache: OrderedDict[Tuple[int, int], CacheEntry] = OrderedDict()
        self._lock = threading.RLock()
        self._metrics = CacheMetrics()
        self._last_cleanup = time.time()

        logger.info(
            "[GRAPH_CACHE] Initialized with max_size=%d, ttl=%ds",
            max_size, ttl_seconds
        )

    def get(self, conversation_id: int, agent_id: int) -> Optional[Any]:
        """
        Get a cached graph if it exists and hasn't expired.

        Args:
            conversation_id: Conversation ID
            agent_id: Agent ID

        Returns:
            Cached graph or None if not found/expired
        """
        key = (conversation_id, agent_id)
        current_time = time.time()

        with self._lock:
            # Trigger periodic cleanup
            self._maybe_cleanup(current_time)

            entry = self._cache.get(key)

            if entry is None:
                self._metrics.misses += 1
                logger.log(
                    TRACE_LEVEL,
                    "[GRAPH_CACHE] MISS for conversation=%d, agent=%d",
                    conversation_id, agent_id
                )
                return None

            # Check if entry has expired
            if current_time - entry.created_at > self._ttl_seconds:
                # Entry expired - remove it
                del self._cache[key]
                self._metrics.expirations += 1
                self._metrics.misses += 1
                logger.log(
                    TRACE_LEVEL,
                    "[GRAPH_CACHE] EXPIRED entry for conversation=%d, agent=%d (age=%.1fs)",
                    conversation_id, agent_id, current_time - entry.created_at
                )
                return None

            # Cache hit - update access metadata and move to end (most recent)
            entry.last_accessed = current_time
            entry.access_count += 1
            self._cache.move_to_end(key)
            self._metrics.hits += 1

            logger.log(
                TRACE_LEVEL,
                "[GRAPH_CACHE] HIT for conversation=%d, agent=%d (age=%.1fs, accesses=%d)",
                conversation_id, agent_id,
                current_time - entry.created_at, entry.access_count
            )

            return entry.graph

    def set(
        self,
        conversation_id: int,
        agent_id: int,
        graph: Any
    ) -> None:
        """
        Cache a graph instance.

        Args:
            conversation_id: Conversation ID
            agent_id: Agent ID
            graph: LangGraph instance to cache
        """
        key = (conversation_id, agent_id)
        current_time = time.time()

        with self._lock:
            # If key exists, update it
            if key in self._cache:
                del self._cache[key]

            # Evict oldest entries if at capacity
            while len(self._cache) >= self._max_size:
                evicted_key, evicted_entry = self._cache.popitem(last=False)
                self._metrics.evictions += 1
                logger.log(
                    TRACE_LEVEL,
                    "[GRAPH_CACHE] EVICTED oldest entry: conversation=%d, agent=%d (age=%.1fs)",
                    evicted_key[0], evicted_key[1],
                    current_time - evicted_entry.created_at
                )

            # Add new entry
            self._cache[key] = CacheEntry(
                graph=graph,
                created_at=current_time,
                last_accessed=current_time,
                access_count=0,
                conversation_id=conversation_id,
                agent_id=agent_id,
            )

            logger.log(
                TRACE_LEVEL,
                "[GRAPH_CACHE] STORED graph for conversation=%d, agent=%d (cache_size=%d)",
                conversation_id, agent_id, len(self._cache)
            )

    def invalidate(
        self,
        conversation_id: int,
        agent_id: Optional[int] = None
    ) -> int:
        """
        Invalidate cached graph(s).

        Args:
            conversation_id: Conversation ID
            agent_id: Optional agent ID. If None, invalidates ALL graphs for conversation.

        Returns:
            Number of entries invalidated
        """
        invalidated_count = 0

        with self._lock:
            if agent_id is not None:
                # Invalidate specific entry
                key = (conversation_id, agent_id)
                if key in self._cache:
                    del self._cache[key]
                    invalidated_count = 1
                    self._metrics.invalidations += 1
                    logger.info(
                        "[GRAPH_CACHE] INVALIDATED entry for conversation=%d, agent=%d",
                        conversation_id, agent_id
                    )
            else:
                # Invalidate all entries for conversation
                keys_to_remove = [
                    k for k in self._cache if k[0] == conversation_id
                ]
                for key in keys_to_remove:
                    del self._cache[key]
                    invalidated_count += 1
                    self._metrics.invalidations += 1

                if invalidated_count > 0:
                    logger.info(
                        "[GRAPH_CACHE] INVALIDATED %d entries for conversation=%d",
                        invalidated_count, conversation_id
                    )

        return invalidated_count

    def clear(self) -> int:
        """
        Clear all cached entries.

        Returns:
            Number of entries cleared
        """
        with self._lock:
            count = len(self._cache)
            self._cache.clear()
            logger.info("[GRAPH_CACHE] CLEARED all %d entries", count)
            return count

    def get_metrics(self) -> CacheMetrics:
        """Get current cache metrics."""
        with self._lock:
            return CacheMetrics(
                hits=self._metrics.hits,
                misses=self._metrics.misses,
                evictions=self._metrics.evictions,
                expirations=self._metrics.expirations,
                invalidations=self._metrics.invalidations,
            )

    def get_stats(self) -> Dict[str, Any]:
        """
        Get detailed cache statistics.

        Returns:
            Dictionary with cache statistics
        """
        with self._lock:
            current_time = time.time()

            # Calculate age statistics
            ages = [
                current_time - entry.created_at
                for entry in self._cache.values()
            ]

            return {
                "size": len(self._cache),
                "max_size": self._max_size,
                "ttl_seconds": self._ttl_seconds,
                "metrics": self._metrics.to_dict(),
                "age_stats": {
                    "min": min(ages) if ages else 0,
                    "max": max(ages) if ages else 0,
                    "avg": sum(ages) / len(ages) if ages else 0,
                },
                "entries": [
                    {
                        "conversation_id": entry.conversation_id,
                        "agent_id": entry.agent_id,
                        "age_seconds": current_time - entry.created_at,
                        "access_count": entry.access_count,
                    }
                    for entry in self._cache.values()
                ],
            }

    def _maybe_cleanup(self, current_time: float) -> None:
        """
        Run cleanup if enough time has passed since last cleanup.

        This removes expired entries proactively to prevent memory growth.
        Called internally, expects lock to already be held.
        """
        if current_time - self._last_cleanup < self._cleanup_interval:
            return

        self._last_cleanup = current_time
        expired_count = 0

        keys_to_remove = [
            key for key, entry in self._cache.items()
            if current_time - entry.created_at > self._ttl_seconds
        ]

        for key in keys_to_remove:
            del self._cache[key]
            expired_count += 1
            self._metrics.expirations += 1

        if expired_count > 0:
            logger.info(
                "[GRAPH_CACHE] CLEANUP removed %d expired entries (remaining=%d)",
                expired_count, len(self._cache)
            )


# Singleton instance for global use
_default_cache: Optional[GraphCache] = None
_cache_lock = threading.Lock()


def get_graph_cache(
    max_size: int = 100,
    ttl_seconds: float = 300
) -> GraphCache:
    """
    Get the global GraphCache instance (creates one if needed).

    Args:
        max_size: Maximum cache size (only used on first call)
        ttl_seconds: TTL in seconds (only used on first call)

    Returns:
        GraphCache singleton instance
    """
    global _default_cache

    if _default_cache is None:
        with _cache_lock:
            if _default_cache is None:
                _default_cache = GraphCache(
                    max_size=max_size,
                    ttl_seconds=ttl_seconds
                )

    return _default_cache


def reset_graph_cache() -> None:
    """Reset the global GraphCache instance. Primarily for testing."""
    global _default_cache

    with _cache_lock:
        if _default_cache is not None:
            _default_cache.clear()
            _default_cache = None
