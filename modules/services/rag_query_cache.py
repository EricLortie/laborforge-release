"""
RAG Query Cache Service

Redis-based caching for RAG search queries with TTL support.
Uses the existing cache_manager infrastructure for consistency.
"""

import hashlib
import json
import logging
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional

from modules.cache_manager import cache_manager

logger = logging.getLogger(__name__)


@dataclass
class CachedSearchResult:
    """Represents a cached search result."""
    chunk_id: int
    document_id: int
    content: str
    similarity_score: float
    metadata: Dict[str, Any]
    source_ecosystem_id: Optional[int] = None


@dataclass
class CachedSearchResponse:
    """Represents a cached search response."""
    query: str
    results: List[CachedSearchResult]
    total_results: int
    search_time_ms: float
    collection_name: str
    filters_applied: Dict[str, Any]
    enhancements_applied: Dict[str, bool]
    cache_hit: bool = False


class RAGQueryCache:
    """
    Redis-based cache for RAG search queries.

    Cache key structure:
        lf:{env}:rag_cache:{ecosystem_id}:{query_hash}:{params_hash}

    Cache keys are built from:
    - Query text (hashed)
    - Ecosystem ID
    - Top-K
    - Collection name (if specified)
    - Enhancement flags
    """

    CACHE_NAMESPACE = "rag_cache"
    DEFAULT_TTL = 3600  # 1 hour default

    def __init__(self, ecosystem_id: int, ttl_seconds: Optional[int] = None):
        """
        Initialize the RAG query cache.

        Args:
            ecosystem_id: The ecosystem ID for namespacing
            ttl_seconds: Cache TTL in seconds (default: 3600)
        """
        self.ecosystem_id = ecosystem_id
        self.ttl_seconds = ttl_seconds or self.DEFAULT_TTL

    def _hash_value(self, value: str) -> str:
        """Create a short hash of a value for cache key."""
        return hashlib.sha256(value.encode()).hexdigest()[:16]

    def _build_cache_key(
        self,
        query: str,
        top_k: int,
        collection_name: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        enable_hybrid: bool = False,
        enable_reranking: bool = False,
        enable_expansion: bool = False,
        enable_multi_hop: bool = False,
    ) -> str:
        """
        Build a cache key from search parameters.

        Args:
            query: The search query
            top_k: Number of results requested
            collection_name: Optional collection to search
            filters: Optional search filters
            enable_hybrid: Whether hybrid search is enabled
            enable_reranking: Whether reranking is enabled
            enable_expansion: Whether query expansion is enabled
            enable_multi_hop: Whether multi-hop is enabled

        Returns:
            Cache key string
        """
        # Hash the query
        query_hash = self._hash_value(query.strip().lower())

        # Build params string for hashing
        params = {
            "top_k": top_k,
            "collection": collection_name or "all",
            "filters": json.dumps(filters or {}, sort_keys=True),
            "hybrid": enable_hybrid,
            "rerank": enable_reranking,
            "expansion": enable_expansion,
            "multi_hop": enable_multi_hop,
        }
        params_str = json.dumps(params, sort_keys=True)
        params_hash = self._hash_value(params_str)

        # Build key using cache_manager's build_key method
        return cache_manager.build_key(
            self.CACHE_NAMESPACE,
            str(self.ecosystem_id),
            query_hash,
            params_hash
        )

    def get(
        self,
        query: str,
        top_k: int,
        collection_name: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        enable_hybrid: bool = False,
        enable_reranking: bool = False,
        enable_expansion: bool = False,
        enable_multi_hop: bool = False,
    ) -> Optional[CachedSearchResponse]:
        """
        Get cached search results.

        Args:
            query: The search query
            top_k: Number of results requested
            collection_name: Optional collection to search
            filters: Optional search filters
            enable_hybrid: Whether hybrid search is enabled
            enable_reranking: Whether reranking is enabled
            enable_expansion: Whether query expansion is enabled
            enable_multi_hop: Whether multi-hop is enabled

        Returns:
            CachedSearchResponse if found, None otherwise
        """
        try:
            cache_key = self._build_cache_key(
                query=query,
                top_k=top_k,
                collection_name=collection_name,
                filters=filters,
                enable_hybrid=enable_hybrid,
                enable_reranking=enable_reranking,
                enable_expansion=enable_expansion,
                enable_multi_hop=enable_multi_hop,
            )

            cached_data = cache_manager.get_json(cache_key)

            if cached_data:
                logger.debug(
                    "RAG cache HIT: ecosystem=%s query=%r",
                    self.ecosystem_id,
                    query[:50]
                )

                # Reconstruct the response
                results = [
                    CachedSearchResult(**r)
                    for r in cached_data.get("results", [])
                ]

                return CachedSearchResponse(
                    query=cached_data["query"],
                    results=results,
                    total_results=cached_data["total_results"],
                    search_time_ms=cached_data["search_time_ms"],
                    collection_name=cached_data["collection_name"],
                    filters_applied=cached_data.get("filters_applied", {}),
                    enhancements_applied=cached_data.get("enhancements_applied", {}),
                    cache_hit=True,
                )

            logger.debug(
                "RAG cache MISS: ecosystem=%s query=%r",
                self.ecosystem_id,
                query[:50]
            )
            return None

        except Exception as e:
            logger.warning("RAG cache get failed: %s", e)
            return None

    def set(
        self,
        query: str,
        top_k: int,
        response: CachedSearchResponse,
        collection_name: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        enable_hybrid: bool = False,
        enable_reranking: bool = False,
        enable_expansion: bool = False,
        enable_multi_hop: bool = False,
        ttl: Optional[int] = None,
    ) -> bool:
        """
        Cache search results.

        Args:
            query: The search query
            top_k: Number of results requested
            response: The search response to cache
            collection_name: Optional collection searched
            filters: Optional search filters
            enable_hybrid: Whether hybrid search was enabled
            enable_reranking: Whether reranking was enabled
            enable_expansion: Whether query expansion was enabled
            enable_multi_hop: Whether multi-hop was enabled
            ttl: Optional TTL override (uses instance default if not provided)

        Returns:
            True if cached successfully, False otherwise
        """
        try:
            cache_key = self._build_cache_key(
                query=query,
                top_k=top_k,
                collection_name=collection_name,
                filters=filters,
                enable_hybrid=enable_hybrid,
                enable_reranking=enable_reranking,
                enable_expansion=enable_expansion,
                enable_multi_hop=enable_multi_hop,
            )

            # Serialize the response
            cache_data = {
                "query": response.query,
                "results": [asdict(r) for r in response.results],
                "total_results": response.total_results,
                "search_time_ms": response.search_time_ms,
                "collection_name": response.collection_name,
                "filters_applied": response.filters_applied,
                "enhancements_applied": response.enhancements_applied,
            }

            actual_ttl = ttl or self.ttl_seconds
            success = cache_manager.set_json(cache_key, cache_data, ttl=actual_ttl)

            if success:
                logger.debug(
                    "RAG cache SET: ecosystem=%s query=%r ttl=%s",
                    self.ecosystem_id,
                    query[:50],
                    actual_ttl
                )

            return success

        except Exception as e:
            logger.warning("RAG cache set failed: %s", e)
            return False

    def invalidate(
        self,
        query: Optional[str] = None,
        collection_name: Optional[str] = None,
    ) -> int:
        """
        Invalidate cached entries.

        Args:
            query: Optional specific query to invalidate
            collection_name: Optional collection to invalidate

        Returns:
            Number of entries invalidated
        """
        try:
            # Build pattern for deletion
            prefix = cache_manager.key_prefix

            if query:
                # Invalidate specific query
                query_hash = self._hash_value(query.strip().lower())
                pattern = f"{prefix}:{self.CACHE_NAMESPACE}:{self.ecosystem_id}:{query_hash}:*"
            else:
                # Invalidate all for ecosystem
                pattern = f"{prefix}:{self.CACHE_NAMESPACE}:{self.ecosystem_id}:*"

            deleted = cache_manager.delete_pattern(pattern)

            if deleted:
                logger.info(
                    "RAG cache invalidated: ecosystem=%s deleted=%s",
                    self.ecosystem_id,
                    deleted
                )

            return deleted

        except Exception as e:
            logger.warning("RAG cache invalidation failed: %s", e)
            return 0

    def get_stats(self) -> Dict[str, Any]:
        """
        Get cache statistics for this ecosystem.

        Returns:
            Dict with cache stats
        """
        try:
            prefix = cache_manager.key_prefix
            pattern = f"{prefix}:{self.CACHE_NAMESPACE}:{self.ecosystem_id}:*"

            key_info = cache_manager.count_keys(pattern)

            return {
                "ecosystem_id": self.ecosystem_id,
                "cache_namespace": self.CACHE_NAMESPACE,
                "cached_queries": key_info.get("count", 0),
                "truncated": key_info.get("truncated", False),
                "ttl_seconds": self.ttl_seconds,
            }

        except Exception as e:
            logger.warning("Failed to get RAG cache stats: %s", e)
            return {
                "ecosystem_id": self.ecosystem_id,
                "error": str(e),
            }
