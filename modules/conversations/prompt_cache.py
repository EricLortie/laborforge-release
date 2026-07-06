"""
Prompt Caching for LaborForge

Caches compiled prompts to avoid redundant computation. Prompts are cached by
a hash of their components (ecosystem_id, agent_id, toolset) and invalidated
when any component changes.

Architecture:
- In-memory LRU cache for fast access
- Hash-based cache keys for automatic invalidation
- Optional Redis backend for distributed caching
- Integrates with existing graph_factory.py prompt assembly

Usage:
    from modules.conversations.prompt_cache import PromptCache
    
    cache = PromptCache(max_size=1000)
    
    # Try to get cached prompt
    cached = cache.get(ecosystem_id=1, agent_id=5, toolset_hash="abc123")
    if cached:
        return cached
    
    # Cache miss - compute and store
    compiled_prompt = compile_prompt(...)
    cache.set(
        ecosystem_id=1,
        agent_id=5,
        toolset_hash="abc123",
        prompt=compiled_prompt
    )
"""

from typing import Optional, Dict, Any, Tuple
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import logging
import time
import os

logger = logging.getLogger(__name__)


# ============================================================================
# CACHE ENTRY
# ============================================================================

@dataclass
class CachedPrompt:
    """
    Cached prompt entry.
    
    Includes the compiled prompt and metadata for cache management.
    """
    prompt: str
    ecosystem_id: int
    agent_id: int
    toolset_hash: str
    created_at: float  # Unix timestamp
    hit_count: int = 0
    last_accessed: float = 0.0
    
    def __post_init__(self):
        if self.last_accessed == 0.0:
            self.last_accessed = self.created_at


# ============================================================================
# PROMPT CACHE
# ============================================================================

class PromptCache:
    """
    LRU cache for compiled prompts.
    
    Caches prompts by (ecosystem_id, agent_id, toolset_hash) to avoid
    recompiling the same prompt multiple times.
    
    Cache invalidation:
    - Automatic LRU eviction when max_size is reached
    - Manual invalidation via invalidate_agent() or invalidate_ecosystem()
    - TTL-based expiration (optional)
    """
    
    def __init__(
        self,
        max_size: int = 1000,
        ttl_seconds: Optional[int] = None,
        redis_enabled: Optional[bool] = None,
    ):
        """
        Initialize prompt cache.
        
        Args:
            max_size: Maximum number of prompts to cache (LRU eviction)
            ttl_seconds: Optional TTL for cache entries (None = no expiration)
        """
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self._cache: OrderedDict[str, CachedPrompt] = OrderedDict()

        # Optional Redis backend (shared across API workers)
        if redis_enabled is None:
            redis_enabled = (str(os.getenv("PROMPT_CACHE_REDIS_ENABLED", "false")).strip().lower() == "true")
        self.redis_enabled = bool(redis_enabled)
        self._redis = None
        if self.redis_enabled:
            try:
                from modules.cache_manager import cache_manager
                self._redis = cache_manager
            except Exception:
                self._redis = None
        
        # Statistics
        self._hits = 0
        self._misses = 0
        self._evictions = 0

        # Stable-prefix telemetry (Phase 5): separate signal from the legacy
        # full-prompt cache. A "hit" here means the stable prefix hash
        # (from PromptContract.stable_hash) has been seen before for this
        # (ecosystem, agent, toolset) triple — which maps 1:1 to an Anthropic
        # prompt-cache candidate. This hit rate should track provider cache
        # hit rate much more closely than the legacy full-prompt equality
        # check, which is invalidated by any change in the turn-dynamic tail
        # (scratchpad, memory_context, user message).
        self._stable_prefix_seen: set[str] = set()
        self._stable_prefix_hits = 0
        self._stable_prefix_misses = 0
        
        logger.info(
            f"Initialized PromptCache: max_size={max_size}, "
            f"ttl={ttl_seconds}s" if ttl_seconds else "ttl=None"
        )
    
    def _make_cache_key(
        self,
        ecosystem_id: int,
        agent_id: int,
        toolset_hash: str
    ) -> str:
        """
        Generate cache key from components.
        
        Format: "eco:{ecosystem_id}:agent:{agent_id}:tools:{toolset_hash}"
        """
        return f"eco:{ecosystem_id}:agent:{agent_id}:tools:{toolset_hash}"

    def _make_redis_key(self, ecosystem_id: int, agent_id: int, toolset_hash: str) -> str:
        """
        Namespaced Redis key for compiled prompt caching.
        """
        if self._redis is None:
            return f"lf:prompt:v1:eco:{ecosystem_id}:agent:{agent_id}:tools:{toolset_hash}"
        return self._redis.build_key("prompt", "v1", "eco", str(ecosystem_id), "agent", str(agent_id), "tools", toolset_hash)
    
    def compute_toolset_hash(self, tools: list) -> str:
        """
        Compute hash of toolset for cache key.
        
        Args:
            tools: List of tool objects or tool names
            
        Returns:
            Hash string representing the toolset
        """
        # Extract tool names/identifiers
        tool_ids = []
        for tool in tools:
            if isinstance(tool, str):
                tool_ids.append(tool)
            elif hasattr(tool, 'name'):
                tool_ids.append(tool.name)
            else:
                tool_ids.append(str(tool))
        
        # Sort for consistent hashing
        tool_ids.sort()
        
        # Hash the sorted list
        tools_str = json.dumps(tool_ids)
        return hashlib.sha256(tools_str.encode()).hexdigest()[:12]
    
    def get(
        self,
        ecosystem_id: int,
        agent_id: int,
        toolset_hash: str
    ) -> Optional[str]:
        """
        Get cached prompt.
        
        Args:
            ecosystem_id: Ecosystem ID
            agent_id: Agent ID
            toolset_hash: Hash of tool set
            
        Returns:
            Cached prompt string or None if not found/expired
        """
        cache_key = self._make_cache_key(ecosystem_id, agent_id, toolset_hash)

        # 1) In-memory fast path
        if cache_key in self._cache:
            entry = self._cache[cache_key]
            # Check TTL expiration
            if self.ttl_seconds:
                age = time.time() - entry.created_at
                if age > self.ttl_seconds:
                    logger.debug(f"Cache expired: {cache_key} (age: {age:.1f}s)")
                    del self._cache[cache_key]
                    self._misses += 1
                else:
                    # Move to end (most recently used)
                    self._cache.move_to_end(cache_key)
                    entry.hit_count += 1
                    entry.last_accessed = time.time()
                    self._hits += 1
                    logger.debug(
                        f"Cache HIT: {cache_key} "
                        f"(hits: {entry.hit_count}, age: {time.time() - entry.created_at:.1f}s)"
                    )
                    return entry.prompt
            else:
                self._cache.move_to_end(cache_key)
                entry.hit_count += 1
                entry.last_accessed = time.time()
                self._hits += 1
                logger.debug(
                    f"Cache HIT: {cache_key} "
                    f"(hits: {entry.hit_count}, age: {time.time() - entry.created_at:.1f}s)"
                )
                return entry.prompt

        # 2) Optional Redis fallback (shared across workers)
        if self.redis_enabled and self._redis is not None:
            try:
                redis_key = self._make_redis_key(ecosystem_id, agent_id, toolset_hash)
                cached_prompt = self._redis.get_json(redis_key)
                if isinstance(cached_prompt, str) and cached_prompt:
                    # Populate in-memory cache as write-through
                    self.set(ecosystem_id, agent_id, toolset_hash, cached_prompt)
                    self._hits += 1
                    return cached_prompt
            except Exception as e:
                logger.debug(f"Redis prompt cache read failed: {e}")

        self._misses += 1
        logger.debug(f"Cache MISS: {cache_key}")
        return None
    
    def set(
        self,
        ecosystem_id: int,
        agent_id: int,
        toolset_hash: str,
        prompt: str
    ) -> None:
        """
        Store prompt in cache.
        
        Args:
            ecosystem_id: Ecosystem ID
            agent_id: Agent ID
            toolset_hash: Hash of tool set
            prompt: Compiled prompt to cache
        """
        cache_key = self._make_cache_key(ecosystem_id, agent_id, toolset_hash)
        
        # Evict least recently used if at capacity
        if len(self._cache) >= self.max_size and cache_key not in self._cache:
            evicted_key, evicted_entry = self._cache.popitem(last=False)
            self._evictions += 1
            logger.debug(
                f"Cache eviction: {evicted_key} "
                f"(hits: {evicted_entry.hit_count}, "
                f"age: {time.time() - evicted_entry.created_at:.1f}s)"
            )
        
        # Store new entry
        entry = CachedPrompt(
            prompt=prompt,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
            toolset_hash=toolset_hash,
            created_at=time.time()
        )
        
        self._cache[cache_key] = entry
        # Move to end (most recently used)
        self._cache.move_to_end(cache_key)
        
        logger.debug(f"Cache SET: {cache_key} (size: {len(self._cache)}/{self.max_size})")

        # Best-effort Redis write-through
        if self.redis_enabled and self._redis is not None:
            try:
                redis_key = self._make_redis_key(ecosystem_id, agent_id, toolset_hash)
                ttl = int(self.ttl_seconds or 3600)
                self._redis.set_json(redis_key, prompt, ttl=ttl)
            except Exception as e:
                logger.debug(f"Redis prompt cache write failed: {e}")
    
    # ------------------------------------------------------------------
    # Stable-prefix telemetry (Phase 5 — see audit "Package 5")
    # ------------------------------------------------------------------
    def _stable_prefix_key(
        self,
        ecosystem_id: int,
        agent_id: int,
        toolset_hash: str,
        stable_hash: str,
    ) -> str:
        """Composite key for stable-prefix tracking."""
        return (
            f"stable:eco:{ecosystem_id}:agent:{agent_id}:"
            f"tools:{toolset_hash}:prefix:{stable_hash}"
        )

    def observe_stable_prefix(
        self,
        ecosystem_id: int,
        agent_id: int,
        toolset_hash: str,
        stable_hash: str,
    ) -> bool:
        """
        Record that we saw this stable prefix and report whether it's a hit.

        Unlike `get`/`set` (which compared full compiled prompts and thus
        missed on every turn-dynamic change), this checks only the stable
        prefix's hash. That matches the Anthropic prompt-cache window: any
        turn where the hash is unchanged is a provider cache hit candidate.

        Args:
            ecosystem_id: Ecosystem ID
            agent_id: Agent ID
            toolset_hash: Hash of the tool set
            stable_hash: PromptContract.stable_hash (hash of the stable
                prefix content, deterministic across turns)

        Returns:
            True if this prefix has been observed before (cache HIT),
            False if this is the first time we've seen it (cache MISS).
        """
        if not stable_hash:
            self._stable_prefix_misses += 1
            return False

        key = self._stable_prefix_key(
            ecosystem_id, agent_id, toolset_hash, stable_hash
        )
        if key in self._stable_prefix_seen:
            self._stable_prefix_hits += 1
            return True

        self._stable_prefix_seen.add(key)
        self._stable_prefix_misses += 1
        return False

    def reset_stable_prefix_observations(self) -> int:
        """Clear the stable-prefix observation set (retains hit/miss counts)."""
        n = len(self._stable_prefix_seen)
        self._stable_prefix_seen.clear()
        return n

    def invalidate_agent(self, agent_id: int) -> int:
        """
        Invalidate all cache entries for an agent.
        
        Call this when agent settings change.
        
        Args:
            agent_id: Agent ID to invalidate
            
        Returns:
            Number of entries invalidated
        """
        keys_to_remove = [
            key for key, entry in self._cache.items()
            if entry.agent_id == agent_id
        ]
        
        for key in keys_to_remove:
            del self._cache[key]
        
        logger.info(f"Invalidated {len(keys_to_remove)} cache entries for agent {agent_id}")
        return len(keys_to_remove)
    
    def invalidate_ecosystem(self, ecosystem_id: int) -> int:
        """
        Invalidate all cache entries for an ecosystem.
        
        Call this when ecosystem settings change.
        
        Args:
            ecosystem_id: Ecosystem ID to invalidate
            
        Returns:
            Number of entries invalidated
        """
        keys_to_remove = [
            key for key, entry in self._cache.items()
            if entry.ecosystem_id == ecosystem_id
        ]
        
        for key in keys_to_remove:
            del self._cache[key]
        
        logger.info(f"Invalidated {len(keys_to_remove)} cache entries for ecosystem {ecosystem_id}")
        return len(keys_to_remove)
    
    def clear(self) -> None:
        """Clear all cache entries"""
        size = len(self._cache)
        self._cache.clear()
        logger.info(f"Cleared cache: {size} entries removed")
    
    def get_stats(self) -> Dict[str, Any]:
        """
        Get cache statistics.
        
        Returns:
            Dict with cache performance metrics
        """
        total_requests = self._hits + self._misses
        hit_rate = (self._hits / total_requests * 100) if total_requests > 0 else 0.0

        stable_total = self._stable_prefix_hits + self._stable_prefix_misses
        stable_hit_rate = (
            self._stable_prefix_hits / stable_total * 100
        ) if stable_total > 0 else 0.0

        return {
            # Legacy full-prompt-equality cache (will invalidate on any turn-
            # dynamic change; tracked for backwards compatibility but no longer
            # a meaningful signal of Anthropic provider cache hit rate).
            "size": len(self._cache),
            "max_size": self.max_size,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": hit_rate,
            "evictions": self._evictions,
            "total_requests": total_requests,
            # Stable-prefix telemetry — tracks the cache window that the
            # Anthropic prompt cache actually keys on. This hit rate is the
            # relevant signal for tuning the stable/dynamic split.
            "stable_prefix_observed": len(self._stable_prefix_seen),
            "stable_prefix_hits": self._stable_prefix_hits,
            "stable_prefix_misses": self._stable_prefix_misses,
            "stable_prefix_hit_rate": stable_hit_rate,
            "stable_prefix_total": stable_total,
        }
    
    def get_cache_info(self) -> Dict[str, Any]:
        """
        Get detailed cache information.
        
        Returns:
            Dict with cache entries and their stats
        """
        entries = []
        for key, entry in self._cache.items():
            entries.append({
                "key": key,
                "ecosystem_id": entry.ecosystem_id,
                "agent_id": entry.agent_id,
                "toolset_hash": entry.toolset_hash,
                "hit_count": entry.hit_count,
                "age_seconds": time.time() - entry.created_at,
                "prompt_length": len(entry.prompt)
            })
        
        return {
            "stats": self.get_stats(),
            "entries": entries
        }


# ============================================================================
# GLOBAL CACHE INSTANCE
# ============================================================================

# Singleton cache instance for the application
_global_prompt_cache: Optional[PromptCache] = None


def get_prompt_cache(
    max_size: int = 1000,
    ttl_seconds: Optional[int] = 3600  # 1 hour default TTL
) -> PromptCache:
    """
    Get global prompt cache instance.
    
    Creates singleton on first call.
    
    Args:
        max_size: Maximum cache size (only used on first call)
        ttl_seconds: TTL in seconds (only used on first call)
        
    Returns:
        Global PromptCache instance
    """
    global _global_prompt_cache
    
    if _global_prompt_cache is None:
        _global_prompt_cache = PromptCache(
            max_size=max_size,
            ttl_seconds=ttl_seconds
        )
        logger.info("Created global prompt cache instance")
    
    return _global_prompt_cache


