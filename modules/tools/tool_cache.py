"""
Tool Cache Module

Provides Redis-based caching for tool lists and MCP tool discovery results.
Reduces database queries and improves performance for tool loading.
"""

import logging
import json
from typing import List, Dict, Any, Optional
from datetime import timedelta
import redis
import os
from modules.redis_url import resolve_redis_url

logger = logging.getLogger(__name__)

# Redis connection (reuse existing Redis instance)
_redis_client: Optional[redis.Redis] = None

# Key prefixes
_LEGACY_PREFIX = "tool_cache"
_NEW_PREFIX = None  # initialized lazily from modules.cache_manager


def get_redis_client() -> Optional[redis.Redis]:
    """Get Redis client for caching."""
    global _redis_client
    if _redis_client is None:
        try:
            redis_url = resolve_redis_url()
            _redis_client = redis.from_url(redis_url, decode_responses=True)
            # Test connection
            _redis_client.ping()
            logger.info("Tool cache: Redis connection established")
        except Exception as e:
            logger.warning(f"Tool cache: Failed to connect to Redis: {e}. Caching disabled.")
            _redis_client = None
    return _redis_client


class ToolCache:
    """Cache manager for tool lists and MCP tool discovery results."""
    
    # Cache TTLs - increased for performance optimization
    AGENT_TOOLS_TTL = 900  # 15 minutes (was 5)
    MCP_DISCOVERY_TTL = 300  # 5 minutes (was 1)
    ECOSYSTEM_TOOLS_TTL = 900  # 15 minutes (was 5)
    AGENT_MCP_TOOLS_TTL = 900  # 15 minutes (was 1)
    TOOLBOX_RECOMMENDATION_TTL = 300  # 5 minutes; query-specific semantic recommendations
    
    @staticmethod
    def get_redis_client() -> Optional[redis.Redis]:
        """Get Redis client for cache operations."""
        return get_redis_client()
    
    @staticmethod
    def _get_cache_key(prefix: str, *args) -> str:
        """Generate NEW cache key from prefix and arguments."""
        global _NEW_PREFIX
        if _NEW_PREFIX is None:
            try:
                from modules.cache_manager import cache_manager
                _NEW_PREFIX = cache_manager.build_key("tools", "v1")
            except Exception:
                _NEW_PREFIX = "lf:tools:v1"

        key_parts = [prefix] + [str(arg) for arg in args]
        return f"{_NEW_PREFIX}:{':'.join(key_parts)}"

    @staticmethod
    def _get_legacy_cache_key(prefix: str, *args) -> str:
        """Generate LEGACY cache key from prefix and arguments."""
        key_parts = [prefix] + [str(arg) for arg in args]
        return f"{_LEGACY_PREFIX}:{':'.join(key_parts)}"

    @staticmethod
    def _get_read_keys(prefix: str, *args) -> List[str]:
        """Try new key first, then legacy."""
        return [
            ToolCache._get_cache_key(prefix, *args),
            ToolCache._get_legacy_cache_key(prefix, *args),
        ]
    
    @staticmethod
    def get_agent_tools(agent_id: int, ecosystem_id: int) -> Optional[List[str]]:
        """
        Get cached tool list for an agent.
        
        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID
            
        Returns:
            Cached tool list or None if not cached
        """
        redis_client = get_redis_client()
        if not redis_client:
            return None
        
        try:
            for cache_key in ToolCache._get_read_keys("agent_tools", agent_id, ecosystem_id):
                cached = redis_client.get(cache_key)
                if cached:
                    # Write-through to new key if legacy hit
                    if cache_key.startswith(_LEGACY_PREFIX + ":"):
                        ToolCache.set_agent_tools(agent_id, ecosystem_id, json.loads(cached))
                    return json.loads(cached)
        except Exception as e:
            logger.warning(f"Tool cache: Error reading agent tools cache: {e}")
        
        return None
    
    @staticmethod
    def set_agent_tools(agent_id: int, ecosystem_id: int, tools: List[str]) -> None:
        """
        Cache tool list for an agent.
        
        Args:
            agent_id: Agent ID
            ecosystem_id: Ecosystem ID
            tools: List of tool IDs
        """
        redis_client = get_redis_client()
        if not redis_client:
            return
        
        try:
            cache_key = ToolCache._get_cache_key("agent_tools", agent_id, ecosystem_id)
            redis_client.setex(
                cache_key,
                ToolCache.AGENT_TOOLS_TTL,
                json.dumps(tools)
            )
            logger.debug(f"Tool cache: Cached {len(tools)} tools for agent {agent_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error caching agent tools: {e}")
    
    @staticmethod
    def get_mcp_tools(server_id: int) -> Optional[List[Dict[str, Any]]]:
        """
        Get cached MCP tool discovery results for a server.
        
        Args:
            server_id: MCP server instance ID
            
        Returns:
            Cached tool list or None if not cached
        """
        redis_client = get_redis_client()
        if not redis_client:
            return None
        
        try:
            for cache_key in ToolCache._get_read_keys("mcp_tools", server_id):
                cached = redis_client.get(cache_key)
                if cached:
                    if cache_key.startswith(_LEGACY_PREFIX + ":"):
                        ToolCache.set_mcp_tools(server_id, json.loads(cached))
                    return json.loads(cached)
        except Exception as e:
            logger.warning(f"Tool cache: Error reading MCP tools cache: {e}")
        
        return None
    
    @staticmethod
    def set_mcp_tools(server_id: int, tools: List[Dict[str, Any]]) -> None:
        """
        Cache MCP tool discovery results for a server.
        
        Args:
            server_id: MCP server instance ID
            tools: List of tool definitions
        """
        redis_client = get_redis_client()
        if not redis_client:
            return
        
        try:
            cache_key = ToolCache._get_cache_key("mcp_tools", server_id)
            redis_client.setex(
                cache_key,
                ToolCache.MCP_DISCOVERY_TTL,
                json.dumps(tools)
            )
            logger.debug(f"Tool cache: Cached {len(tools)} MCP tools for server {server_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error caching MCP tools: {e}")

    @staticmethod
    def get_agent_mcp_tools(agent_id: int, ecosystem_id: Optional[int] = None) -> Optional[List[Dict[str, Any]]]:
        """
        Get cached MCP tool discovery results for an agent.

        NOTE: This is separate from get_mcp_tools(server_id) because the agent-visible
        tool list is the result of aggregating tools across multiple accessible MCP servers
        plus permission exceptions.
        """
        redis_client = get_redis_client()
        if not redis_client:
            return None

        try:
            # Prefer ecosystem-scoped keys (prevents cross-ecosystem collisions for the same agent_id)
            eco_key = ecosystem_id if ecosystem_id is not None else "default"

            # Read order:
            # 1) new+legacy ecosystem-scoped keys
            # 2) fallback to older unscoped keys (new+legacy) for backward compatibility
            read_key_sets: List[List[str]] = [
                ToolCache._get_read_keys("agent_mcp_tools", agent_id, eco_key),
                ToolCache._get_read_keys("agent_mcp_tools", agent_id),
            ]

            for key_set in read_key_sets:
                for cache_key in key_set:
                    cached = redis_client.get(cache_key)
                    if not cached:
                        continue

                    parsed = json.loads(cached)

                    # IMPORTANT: Treat empty tool surfaces as a cache miss.
                    # During reset/startup the discovery tables can be briefly empty; caching []
                    # causes strict allowlists (bootstraps) to fail for up to AGENT_MCP_TOOLS_TTL.
                    if isinstance(parsed, list) and len(parsed) == 0:
                        continue

                    # Write-through migration:
                    # - legacy hit -> write into new ecosystem-scoped key
                    # - unscoped hit -> write into ecosystem-scoped key when ecosystem_id is provided (or default)
                    if cache_key.startswith(_LEGACY_PREFIX + ":") or cache_key.endswith(":agent_mcp_tools:" + str(agent_id)):
                        ToolCache.set_agent_mcp_tools(agent_id, parsed, ecosystem_id=ecosystem_id)

                    return parsed
        except Exception as e:
            logger.warning(f"Tool cache: Error reading agent MCP tools cache: {e}")

        return None

    @staticmethod
    def set_agent_mcp_tools(agent_id: int, tools: List[Dict[str, Any]], ecosystem_id: Optional[int] = None) -> None:
        """Cache aggregated MCP tool list for an agent."""
        redis_client = get_redis_client()
        if not redis_client:
            return

        try:
            cache_key = ToolCache._get_cache_key("agent_mcp_tools", agent_id, ecosystem_id or "default")
            redis_client.setex(
                cache_key,
                ToolCache.AGENT_MCP_TOOLS_TTL,
                json.dumps(tools),
            )
            logger.debug(f"Tool cache: Cached {len(tools)} MCP tools for agent {agent_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error caching agent MCP tools: {e}")

    @staticmethod
    def invalidate_agent_mcp_tools(agent_id: int, ecosystem_id: Optional[int] = None) -> None:
        """Invalidate cached aggregated MCP tools for an agent."""
        redis_client = get_redis_client()
        if not redis_client:
            return

        try:
            eco_key = ecosystem_id if ecosystem_id is not None else "default"
            # Delete both ecosystem-scoped and older unscoped keys (new + legacy).
            redis_client.delete(
                ToolCache._get_cache_key("agent_mcp_tools", agent_id, eco_key),
                ToolCache._get_legacy_cache_key("agent_mcp_tools", agent_id, eco_key),
                ToolCache._get_cache_key("agent_mcp_tools", agent_id),
                ToolCache._get_legacy_cache_key("agent_mcp_tools", agent_id),
            )
            logger.debug(f"Tool cache: Invalidated agent MCP tools cache for agent {agent_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error invalidating agent MCP tools cache: {e}")

    @staticmethod
    def get_toolbox_recommendations(
        agent_id: int,
        ecosystem_id: int,
        query_hash: str,
        category: Optional[str],
        limit: int,
        toolset_hash: str,
    ) -> Optional[Dict[str, Any]]:
        """Get cached Toolbox recommendations for a scoped query and tool surface."""
        redis_client = get_redis_client()
        if not redis_client:
            return None

        try:
            category_key = category or "any"
            for cache_key in ToolCache._get_read_keys(
                "toolbox_recommendations",
                agent_id,
                ecosystem_id,
                category_key,
                limit,
                toolset_hash,
                query_hash,
            ):
                cached = redis_client.get(cache_key)
                if cached:
                    return json.loads(cached)
        except Exception as e:
            logger.warning(f"Tool cache: Error reading Toolbox recommendations cache: {e}")

        return None

    @staticmethod
    def set_toolbox_recommendations(
        agent_id: int,
        ecosystem_id: int,
        query_hash: str,
        category: Optional[str],
        limit: int,
        toolset_hash: str,
        recommendations: Dict[str, Any],
    ) -> None:
        """Cache Toolbox recommendations for a scoped query and live tool surface."""
        redis_client = get_redis_client()
        if not redis_client:
            return

        try:
            category_key = category or "any"
            cache_key = ToolCache._get_cache_key(
                "toolbox_recommendations",
                agent_id,
                ecosystem_id,
                category_key,
                limit,
                toolset_hash,
                query_hash,
            )
            redis_client.setex(
                cache_key,
                ToolCache.TOOLBOX_RECOMMENDATION_TTL,
                json.dumps(recommendations),
            )
        except Exception as e:
            logger.warning(f"Tool cache: Error caching Toolbox recommendations: {e}")

    @staticmethod
    def invalidate_toolbox_recommendations(agent_id: Optional[int] = None, ecosystem_id: Optional[int] = None) -> None:
        """Invalidate Toolbox recommendation caches, optionally scoped by agent/ecosystem."""
        redis_client = get_redis_client()
        if not redis_client:
            return

        try:
            agent_key = str(agent_id) if agent_id is not None else "*"
            eco_key = str(ecosystem_id) if ecosystem_id is not None else "*"
            patterns = [
                ToolCache._get_cache_key("toolbox_recommendations", agent_key, eco_key, "*"),
                ToolCache._get_legacy_cache_key("toolbox_recommendations", agent_key, eco_key, "*"),
            ]
            for pattern in patterns:
                for key in redis_client.scan_iter(match=pattern):
                    redis_client.delete(key)
        except Exception as e:
            logger.warning(f"Tool cache: Error invalidating Toolbox recommendations: {e}")
    
    @staticmethod
    def get_ecosystem_tools(ecosystem_id: int) -> Optional[List[Dict[str, Any]]]:
        """
        Get cached ecosystem tool list.
        
        Args:
            ecosystem_id: Ecosystem ID
            
        Returns:
            Cached tool list or None if not cached
        """
        redis_client = get_redis_client()
        if not redis_client:
            return None
        
        try:
            for cache_key in ToolCache._get_read_keys("ecosystem_tools", ecosystem_id):
                cached = redis_client.get(cache_key)
                if cached:
                    if cache_key.startswith(_LEGACY_PREFIX + ":"):
                        ToolCache.set_ecosystem_tools(ecosystem_id, json.loads(cached))
                    return json.loads(cached)
        except Exception as e:
            logger.warning(f"Tool cache: Error reading ecosystem tools cache: {e}")
        
        return None
    
    @staticmethod
    def set_ecosystem_tools(ecosystem_id: int, tools: List[Dict[str, Any]]) -> None:
        """
        Cache ecosystem tool list.
        
        Args:
            ecosystem_id: Ecosystem ID
            tools: List of tool definitions
        """
        redis_client = get_redis_client()
        if not redis_client:
            return
        
        try:
            cache_key = ToolCache._get_cache_key("ecosystem_tools", ecosystem_id)
            redis_client.setex(
                cache_key,
                ToolCache.ECOSYSTEM_TOOLS_TTL,
                json.dumps(tools)
            )
            logger.debug(f"Tool cache: Cached {len(tools)} tools for ecosystem {ecosystem_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error caching ecosystem tools: {e}")
    
    @staticmethod
    def invalidate_agent_tools(agent_id: int, ecosystem_id: int) -> None:
        """Invalidate cached tools for an agent."""
        redis_client = get_redis_client()
        if not redis_client:
            return
        
        try:
            redis_client.delete(
                ToolCache._get_cache_key("agent_tools", agent_id, ecosystem_id),
                ToolCache._get_legacy_cache_key("agent_tools", agent_id, ecosystem_id),
            )
            logger.debug(f"Tool cache: Invalidated cache for agent {agent_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error invalidating agent tools cache: {e}")
    
    @staticmethod
    def invalidate_mcp_tools(server_id: int) -> None:
        """Invalidate cached MCP tools for a server."""
        redis_client = get_redis_client()
        if not redis_client:
            return
        
        try:
            redis_client.delete(
                ToolCache._get_cache_key("mcp_tools", server_id),
                ToolCache._get_legacy_cache_key("mcp_tools", server_id),
            )
            logger.debug(f"Tool cache: Invalidated cache for MCP server {server_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error invalidating MCP tools cache: {e}")
    
    @staticmethod
    def invalidate_ecosystem_tools(ecosystem_id: int) -> None:
        """Invalidate cached tools for an ecosystem."""
        redis_client = get_redis_client()
        if not redis_client:
            return
        
        try:
            redis_client.delete(
                ToolCache._get_cache_key("ecosystem_tools", ecosystem_id),
                ToolCache._get_legacy_cache_key("ecosystem_tools", ecosystem_id),
            )
            # Also invalidate all agent tool caches in this ecosystem
            # (use pattern matching to find all agent tool keys)
            pattern = ToolCache._get_cache_key("agent_tools", "*", ecosystem_id)
            for key in redis_client.scan_iter(match=pattern):
                redis_client.delete(key)
            legacy_pattern = ToolCache._get_legacy_cache_key("agent_tools", "*", ecosystem_id)
            for key in redis_client.scan_iter(match=legacy_pattern):
                redis_client.delete(key)
            logger.debug(f"Tool cache: Invalidated cache for ecosystem {ecosystem_id}")
        except Exception as e:
            logger.warning(f"Tool cache: Error invalidating ecosystem tools cache: {e}")
    
    # Capability index TTL (longer since capabilities are relatively static)
    CAPABILITY_INDEX_TTL = 600  # 10 minutes

    @staticmethod
    def get_tools_by_capability(
        capability: str,
        ecosystem_id: Optional[int] = None
    ) -> Optional[List[Dict[str, Any]]]:
        """
        Get cached tools that provide a specific capability.

        Args:
            capability: Capability string (e.g., "content.summarize")
            ecosystem_id: Optional ecosystem ID to scope the search

        Returns:
            List of tool dicts with name, description, server_id, capabilities
            or None if not cached
        """
        redis_client = get_redis_client()
        if not redis_client:
            return None

        try:
            eco_key = ecosystem_id if ecosystem_id is not None else "platform"
            for cache_key in ToolCache._get_read_keys("capability_index", eco_key, capability):
                cached = redis_client.get(cache_key)
                if cached:
                    if cache_key.startswith(_LEGACY_PREFIX + ":"):
                        parsed = json.loads(cached)
                        ToolCache.set_tools_by_capability(capability, parsed, ecosystem_id)
                    return json.loads(cached)
        except Exception as e:
            logger.warning(f"Tool cache: Error reading capability index: {e}")

        return None

    @staticmethod
    def set_tools_by_capability(
        capability: str,
        tools: List[Dict[str, Any]],
        ecosystem_id: Optional[int] = None
    ) -> None:
        """
        Cache tools that provide a specific capability.

        Args:
            capability: Capability string (e.g., "content.summarize")
            tools: List of tool dicts
            ecosystem_id: Optional ecosystem ID
        """
        redis_client = get_redis_client()
        if not redis_client:
            return

        try:
            eco_key = ecosystem_id if ecosystem_id is not None else "platform"
            cache_key = ToolCache._get_cache_key("capability_index", eco_key, capability)
            redis_client.setex(
                cache_key,
                ToolCache.CAPABILITY_INDEX_TTL,
                json.dumps(tools)
            )
            logger.debug(f"Tool cache: Cached {len(tools)} tools for capability {capability}")
        except Exception as e:
            logger.warning(f"Tool cache: Error caching capability index: {e}")

    @staticmethod
    def invalidate_capability_index(ecosystem_id: Optional[int] = None) -> None:
        """
        Invalidate all capability index entries for an ecosystem.

        Args:
            ecosystem_id: Ecosystem ID or None for platform-wide invalidation
        """
        redis_client = get_redis_client()
        if not redis_client:
            return

        try:
            eco_key = ecosystem_id if ecosystem_id is not None else "platform"
            pattern = ToolCache._get_cache_key("capability_index", eco_key, "*")
            deleted = 0
            for key in redis_client.scan_iter(match=pattern):
                redis_client.delete(key)
                deleted += 1
            # Also try legacy pattern
            legacy_pattern = ToolCache._get_legacy_cache_key("capability_index", eco_key, "*")
            for key in redis_client.scan_iter(match=legacy_pattern):
                redis_client.delete(key)
                deleted += 1
            if deleted > 0:
                logger.debug(f"Tool cache: Invalidated {deleted} capability index entries")
        except Exception as e:
            logger.warning(f"Tool cache: Error invalidating capability index: {e}")

    @staticmethod
    def clear_all() -> None:
        """Clear all tool caches (use with caution)."""
        redis_client = get_redis_client()
        if not redis_client:
            return

        try:
            # Clear both new and legacy namespaces
            pattern = "lf:*:tools:v1:*"
            deleted = 0
            for key in redis_client.scan_iter(match=pattern):
                redis_client.delete(key)
                deleted += 1
            for key in redis_client.scan_iter(match="tool_cache:*"):
                redis_client.delete(key)
                deleted += 1
            logger.info(f"Tool cache: Cleared {deleted} cache entries")
        except Exception as e:
            logger.warning(f"Tool cache: Error clearing cache: {e}")

