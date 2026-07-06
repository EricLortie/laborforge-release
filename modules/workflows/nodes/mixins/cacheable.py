"""
Cacheable Mixin for Workflow Nodes

Provides caching capabilities for workflow node outputs using Redis.
"""

import json
import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Optional, List, TYPE_CHECKING

from .base import NodeMixin

if TYPE_CHECKING:
    from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class CacheableMixin(NodeMixin):
    """
    Mixin that provides caching capabilities for workflow nodes.

    Allows nodes to cache their output with configurable TTL and cache keys.
    Uses Redis for distributed caching across workers.

    Configuration (under 'cache' namespace):
        enabled: bool = False
            Whether caching is enabled for this node

        ttl: int = 3600
            Time-to-live in seconds for cached values

        key_template: str = "{{node_id}}:{{ecosystem_id}}"
            Jinja2 template for cache key generation.
            Available variables: node_id, ecosystem_id, workflow_id, execution_id,
            and any state variables.

        invalidate_on: List[str] = []
            List of event patterns that should invalidate this cache.
            Example: ["agent.updated", "content.deleted"]

        include_input_hash: bool = True
            Whether to include a hash of the input state in the cache key.
            Ensures different inputs produce different cache entries.

    Usage:
        class MyNode(WorkflowNode, CacheableMixin):
            async def execute(self, state):
                # Check cache first
                cached = await self._cache_get(state)
                if cached is not None:
                    return {"state": {"result": cached}, "logs": ["Cache hit"]}

                # Do expensive work
                result = await self._expensive_operation()

                # Cache the result
                await self._cache_set(state, result)

                return {"state": {"result": result}}
    """

    CONFIG_NAMESPACE = "cache"

    def _get_redis_client(self):
        """
        Get Redis client for caching operations.

        Returns:
            Redis client instance or None if unavailable
        """
        try:
            from modules.redis_client import get_redis_client
            return get_redis_client()
        except Exception as e:
            logger.warning(f"Failed to get Redis client: {e}")
            return None

    def _build_cache_key(self, state: "WorkflowState", custom_key: Optional[str] = None) -> str:
        """
        Build a cache key from template and state.

        Args:
            state: Current workflow state
            custom_key: Optional custom key override

        Returns:
            Constructed cache key string
        """
        if custom_key:
            key_template = custom_key
        else:
            key_template = self._get_mixin_config(
                "key_template",
                "workflow:{{workflow_id}}:{{node_id}}:{{ecosystem_id}}"
            )

        # Build context for key interpolation
        context = {
            "node_id": getattr(self, 'node_id', 'unknown'),
            "workflow_id": getattr(state, 'workflow_id', None),
            "execution_id": getattr(state, 'execution_id', None),
            "ecosystem_id": getattr(state, 'ecosystem_id', None),
        }

        # Add state values
        if hasattr(state, 'state') and isinstance(state.state, dict):
            context.update(state.state)

        # Simple template interpolation (no Jinja2 dependency in mixin)
        key = key_template
        for var_name, var_value in context.items():
            placeholder = "{{" + var_name + "}}"
            if placeholder in key:
                key = key.replace(placeholder, str(var_value) if var_value is not None else "none")

        # Optionally add input hash for uniqueness
        if self._get_mixin_config_bool("include_input_hash", True):
            input_hash = self._hash_state_input(state)
            key = f"{key}:{input_hash}"

        return key

    def _hash_state_input(self, state: "WorkflowState") -> str:
        """
        Create a hash of relevant state input for cache key uniqueness.

        Args:
            state: Current workflow state

        Returns:
            Short hash string
        """
        try:
            state_data = {}
            if hasattr(state, 'state') and isinstance(state.state, dict):
                # Only hash serializable values
                for k, v in state.state.items():
                    try:
                        json.dumps(v)
                        state_data[k] = v
                    except (TypeError, ValueError):
                        state_data[k] = str(v)

            content = json.dumps(state_data, sort_keys=True, default=str)
            return hashlib.sha256(content.encode()).hexdigest()[:12]
        except Exception:
            return "nohash"

    async def _cache_get(self, state: "WorkflowState", key: Optional[str] = None) -> Optional[Any]:
        """
        Get a cached value.

        Args:
            state: Current workflow state
            key: Optional custom cache key

        Returns:
            Cached value or None if not found/expired
        """
        if not self._get_mixin_config_bool("enabled", False):
            return None

        redis = self._get_redis_client()
        if not redis:
            return None

        cache_key = self._build_cache_key(state, key)

        try:
            cached_data = redis.get(cache_key)
            if cached_data:
                data = json.loads(cached_data)
                self._log_mixin("debug", f"Cache hit for key: {cache_key}")
                return data.get("value")
            return None
        except Exception as e:
            self._log_mixin("warning", f"Cache get failed: {e}")
            return None

    async def _cache_set(
        self,
        state: "WorkflowState",
        value: Any,
        ttl: Optional[int] = None,
        key: Optional[str] = None
    ) -> bool:
        """
        Set a cached value.

        Args:
            state: Current workflow state
            value: Value to cache (must be JSON serializable)
            ttl: Optional TTL override in seconds
            key: Optional custom cache key

        Returns:
            True if cached successfully, False otherwise
        """
        if not self._get_mixin_config_bool("enabled", False):
            return False

        redis = self._get_redis_client()
        if not redis:
            return False

        cache_key = self._build_cache_key(state, key)
        cache_ttl = ttl if ttl is not None else self._get_mixin_config_int("ttl", 3600)

        try:
            cache_data = {
                "value": value,
                "cached_at": datetime.now(timezone.utc).isoformat(),
                "node_id": getattr(self, 'node_id', 'unknown'),
                "workflow_id": getattr(state, 'workflow_id', None),
            }
            redis.setex(cache_key, cache_ttl, json.dumps(cache_data, default=str))
            self._log_mixin("debug", f"Cached value for key: {cache_key} (TTL: {cache_ttl}s)")
            return True
        except Exception as e:
            self._log_mixin("warning", f"Cache set failed: {e}")
            return False

    async def _cache_invalidate(self, state: "WorkflowState", pattern: str) -> int:
        """
        Invalidate cached values matching a pattern.

        Args:
            state: Current workflow state
            pattern: Glob pattern for keys to invalidate (e.g., "workflow:*:my_node:*")

        Returns:
            Number of keys deleted
        """
        redis = self._get_redis_client()
        if not redis:
            return 0

        try:
            # Find matching keys
            matching_keys = list(redis.scan_iter(match=pattern, count=100))
            if matching_keys:
                deleted = redis.delete(*matching_keys)
                self._log_mixin("info", f"Invalidated {deleted} cache keys matching: {pattern}")
                return deleted
            return 0
        except Exception as e:
            self._log_mixin("warning", f"Cache invalidate failed: {e}")
            return 0

    def _get_cache_metadata(self, state: "WorkflowState", key: Optional[str] = None) -> Optional[dict]:
        """
        Get metadata about a cached value without retrieving the value.

        Args:
            state: Current workflow state
            key: Optional custom cache key

        Returns:
            Dict with cache metadata or None if not cached
        """
        redis = self._get_redis_client()
        if not redis:
            return None

        cache_key = self._build_cache_key(state, key)

        try:
            ttl = redis.ttl(cache_key)
            if ttl > 0:
                cached_data = redis.get(cache_key)
                if cached_data:
                    data = json.loads(cached_data)
                    return {
                        "key": cache_key,
                        "ttl_remaining": ttl,
                        "cached_at": data.get("cached_at"),
                        "node_id": data.get("node_id"),
                    }
            return None
        except Exception as e:
            self._log_mixin("warning", f"Cache metadata check failed: {e}")
            return None
