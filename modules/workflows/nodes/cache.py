"""
Cache Nodes for LangGraph Workflows

Provides nodes for cache operations: get, set, and invalidate.
"""

import json
import hashlib
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from .base import WorkflowNode
from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class CacheGetNode(WorkflowNode):
    """
    Retrieve a value from the cache.

    Config:
        key: str (required)
            Cache key to retrieve. Supports Jinja2 interpolation.
            Example: "user:{{state.user_id}}:profile"

        output_key: str = "cached_value"
            State key where the cached value will be stored.

        default: Any = None
            Default value if cache miss or key not found.

        include_metadata: bool = False
            If True, also return cache metadata (cached_at, ttl_remaining).

    Output State:
        {output_key}: The cached value or default
        cache_hit: bool - Whether the value was found in cache
        cached_at: str - ISO timestamp when value was cached (if hit and include_metadata)
        ttl_remaining: int - Seconds until expiration (if hit and include_metadata)
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "cache_get", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        key_template = self._get_config_value("key", required=True)
        output_key = self._get_config_value("output_key", "cached_value")
        default_value = self._get_config_value("default", None)
        include_metadata = self._get_config_value("include_metadata", False)

        # Interpolate key
        cache_key = self._interpolate(key_template, state)

        # Get Redis client
        try:
            from modules.redis_client import get_redis_client
            redis = get_redis_client()
        except Exception as e:
            logger.warning(f"CacheGetNode: Redis unavailable: {e}")
            return {
                "state": {
                    output_key: default_value,
                    "cache_hit": False,
                    "cache_error": str(e),
                },
                "logs": [f"Cache unavailable: {e}"],
            }

        try:
            cached_data = redis.get(cache_key)

            if cached_data is None:
                logger.debug(f"CacheGetNode: Cache miss for key '{cache_key}'")
                return {
                    "state": {
                        output_key: default_value,
                        "cache_hit": False,
                    },
                    "logs": [f"Cache miss for key: {cache_key}"],
                }

            # Parse cached data
            data = json.loads(cached_data)
            value = data.get("value", default_value)

            result_state = {
                output_key: value,
                "cache_hit": True,
            }

            if include_metadata:
                result_state["cached_at"] = data.get("cached_at")
                ttl = redis.ttl(cache_key)
                result_state["ttl_remaining"] = ttl if ttl > 0 else 0

            logger.debug(f"CacheGetNode: Cache hit for key '{cache_key}'")

            return {
                "state": result_state,
                "logs": [f"Cache hit for key: {cache_key}"],
            }

        except json.JSONDecodeError as e:
            logger.warning(f"CacheGetNode: Invalid JSON in cache for key '{cache_key}': {e}")
            return {
                "state": {
                    output_key: default_value,
                    "cache_hit": False,
                    "cache_error": f"Invalid cache data: {e}",
                },
                "logs": [f"Invalid cache data for key: {cache_key}"],
            }
        except Exception as e:
            logger.error(f"CacheGetNode: Error getting cache key '{cache_key}': {e}")
            return {
                "state": {
                    output_key: default_value,
                    "cache_hit": False,
                    "cache_error": str(e),
                },
                "logs": [f"Cache get error: {e}"],
            }


class CacheSetNode(WorkflowNode):
    """
    Store a value in the cache.

    Config:
        key: str (required)
            Cache key to store. Supports Jinja2 interpolation.

        value_key: str (required)
            State key containing the value to cache.
            Example: "data_to_cache"

        value: Any = None
            Alternatively, provide the value directly (interpolated).
            If both value_key and value are provided, value_key takes precedence.

        ttl: int = 3600
            Time-to-live in seconds (default 1 hour).

        output_key: str = "cache_result"
            State key where the operation result will be stored.

    Output State:
        {output_key}:
            success: bool
            key: str
            ttl: int
            expires_at: str (ISO timestamp)
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "cache_set", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        key_template = self._get_config_value("key", required=True)
        value_key = self._get_config_value("value_key")
        direct_value = self._get_config_value("value")
        ttl = self._get_config_value("ttl", 3600)
        output_key = self._get_config_value("output_key", "cache_result")

        # Interpolate key
        cache_key = self._interpolate(key_template, state)

        # Get value to cache
        if value_key:
            # Get from state
            if hasattr(state, 'state') and isinstance(state.state, dict):
                value = state.state.get(value_key)
            else:
                value = None
        elif direct_value is not None:
            value = self._interpolate(direct_value, state)
        else:
            return {
                "state": {
                    output_key: {
                        "success": False,
                        "error": "Either value_key or value must be provided",
                    }
                },
                "errors": [{"node_id": self.node_id, "error": "No value to cache"}],
            }

        if value is None:
            return {
                "state": {
                    output_key: {
                        "success": False,
                        "error": f"Value not found at state key '{value_key}'",
                    }
                },
                "logs": [f"No value to cache at key '{value_key}'"],
            }

        # Get Redis client
        try:
            from modules.redis_client import get_redis_client
            redis = get_redis_client()
        except Exception as e:
            logger.warning(f"CacheSetNode: Redis unavailable: {e}")
            return {
                "state": {
                    output_key: {
                        "success": False,
                        "error": str(e),
                    }
                },
                "logs": [f"Cache unavailable: {e}"],
            }

        try:
            now = datetime.now(timezone.utc)
            cache_data = {
                "value": value,
                "cached_at": now.isoformat(),
                "node_id": self.node_id,
                "workflow_id": getattr(state, 'workflow_id', None),
            }

            redis.setex(cache_key, ttl, json.dumps(cache_data, default=str))

            from datetime import timedelta
            expires_at = now + timedelta(seconds=ttl)

            logger.debug(f"CacheSetNode: Cached value at key '{cache_key}' (TTL: {ttl}s)")

            return {
                "state": {
                    output_key: {
                        "success": True,
                        "key": cache_key,
                        "ttl": ttl,
                        "expires_at": expires_at.isoformat(),
                    }
                },
                "logs": [f"Cached value at key: {cache_key} (TTL: {ttl}s)"],
            }

        except Exception as e:
            logger.error(f"CacheSetNode: Error setting cache key '{cache_key}': {e}")
            return {
                "state": {
                    output_key: {
                        "success": False,
                        "error": str(e),
                    }
                },
                "logs": [f"Cache set error: {e}"],
            }


class CacheInvalidateNode(WorkflowNode):
    """
    Invalidate (delete) cache entries matching a pattern.

    Config:
        pattern: str (required)
            Glob pattern for keys to invalidate. Supports Jinja2 interpolation.
            Example: "user:{{state.user_id}}:*"

        output_key: str = "invalidate_result"
            State key where the operation result will be stored.

    Output State:
        {output_key}:
            keys_deleted: int
            pattern: str
    """

    def __init__(
        self,
        node_id: str,
        config: Dict[str, Any],
        label: Optional[str] = None
    ):
        super().__init__(node_id, "cache_invalidate", config, label)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        pattern_template = self._get_config_value("pattern", required=True)
        output_key = self._get_config_value("output_key", "invalidate_result")

        # Interpolate pattern
        pattern = self._interpolate(pattern_template, state)

        # Get Redis client
        try:
            from modules.redis_client import get_redis_client
            redis = get_redis_client()
        except Exception as e:
            logger.warning(f"CacheInvalidateNode: Redis unavailable: {e}")
            return {
                "state": {
                    output_key: {
                        "keys_deleted": 0,
                        "pattern": pattern,
                        "error": str(e),
                    }
                },
                "logs": [f"Cache unavailable: {e}"],
            }

        try:
            # Find matching keys
            matching_keys = list(redis.scan_iter(match=pattern, count=100))

            if not matching_keys:
                logger.debug(f"CacheInvalidateNode: No keys match pattern '{pattern}'")
                return {
                    "state": {
                        output_key: {
                            "keys_deleted": 0,
                            "pattern": pattern,
                        }
                    },
                    "logs": [f"No cache keys match pattern: {pattern}"],
                }

            # Delete matching keys
            deleted = redis.delete(*matching_keys)

            logger.info(f"CacheInvalidateNode: Deleted {deleted} keys matching '{pattern}'")

            return {
                "state": {
                    output_key: {
                        "keys_deleted": deleted,
                        "pattern": pattern,
                    }
                },
                "logs": [f"Invalidated {deleted} cache keys matching: {pattern}"],
            }

        except Exception as e:
            logger.error(f"CacheInvalidateNode: Error invalidating pattern '{pattern}': {e}")
            return {
                "state": {
                    output_key: {
                        "keys_deleted": 0,
                        "pattern": pattern,
                        "error": str(e),
                    }
                },
                "logs": [f"Cache invalidate error: {e}"],
            }
