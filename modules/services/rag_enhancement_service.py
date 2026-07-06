"""
RAG Enhancement Service

Main orchestrator for advanced RAG capabilities with graceful degradation.
Coordinates hybrid search, reranking, query expansion, multi-hop decomposition, and caching.
"""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

from modules.services.rag_query_cache import RAGQueryCache, CachedSearchResult, CachedSearchResponse
from modules.services.bm25_search_service import BM25SearchService, BM25SearchResult
from modules.services.query_expansion_service import QueryExpansionService
from modules.services.query_decomposition_service import (
    QueryDecompositionService,
    QueryDecomposition,
    AggregationStrategy,
)
from modules.services.reranker_service import (
    RerankerService,
    DocumentForReranking,
    RerankedResult,
)

logger = logging.getLogger(__name__)


@dataclass
class EnhancedSearchResult:
    """Result from enhanced RAG search."""
    chunk_id: int
    document_id: int
    content: str
    similarity_score: float
    bm25_score: Optional[float] = None
    rerank_score: Optional[float] = None
    final_score: float = 0.0
    rank: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)
    source_ecosystem_id: Optional[int] = None


@dataclass
class EnhancedSearchResponse:
    """Response from enhanced RAG search."""
    query: str
    results: List[EnhancedSearchResult]
    total_results: int
    search_time_ms: float
    collection_name: str
    filters_applied: Dict[str, Any]
    enhancements_applied: Dict[str, bool]
    cache_hit: bool = False
    sub_queries_executed: List[str] = field(default_factory=list)
    expanded_queries: List[str] = field(default_factory=list)


@dataclass
class RAGCapabilitiesConfig:
    """Configuration for RAG capabilities."""
    enabled: bool = True

    # Hybrid search settings
    hybrid_search_enabled: bool = True
    fusion_method: str = "rrf"  # rrf or weighted
    vector_weight: float = 0.7
    rrf_k: int = 60

    # Reranking settings
    reranking_enabled: bool = True
    reranker_provider: str = "llm"  # "cohere" (~$1/1000, fast) or "llm" (uses ecosystem LLM budget)
    candidate_multiplier: int = 3
    min_rerank_score: float = 0.3

    # Query expansion settings
    expansion_enabled: bool = True
    max_variants: int = 3
    include_original: bool = True

    # Multi-hop settings
    multi_hop_enabled: bool = True
    max_sub_queries: int = 4
    auto_detect_complexity: bool = True

    # Caching settings
    caching_enabled: bool = True
    cache_ttl_seconds: int = 3600
    cache_namespace: str = "rag_cache"


class RAGEnhancementService:
    """
    Orchestrates advanced RAG capabilities with graceful degradation.

    Architecture:
    1. Check cache for query
    2. Decompose query if multi-hop enabled
    3. Expand query if expansion enabled
    4. For each query variant:
       a. Vector search
       b. BM25 search (if hybrid enabled)
       c. Fuse results (RRF or weighted)
    5. Rerank combined results
    6. Cache and return results
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        config: Optional[RAGCapabilitiesConfig] = None,
    ):
        """
        Initialize the RAG enhancement service.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID for configuration
            config: Optional explicit configuration (otherwise loaded from ecosystem)
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.config = config or self._load_config()

        # Initialize sub-services lazily
        self._cache: Optional[RAGQueryCache] = None
        self._bm25_service: Optional[BM25SearchService] = None
        self._expansion_service: Optional[QueryExpansionService] = None
        self._decomposition_service: Optional[QueryDecompositionService] = None
        self._reranker_service: Optional[RerankerService] = None

    def _load_config(self) -> RAGCapabilitiesConfig:
        """Load RAG configuration from ecosystem settings."""
        try:
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(self.db)
            rag_config, source, inherited = config_manager.get_rag_capabilities_config(
                self.ecosystem_id
            )

            return RAGCapabilitiesConfig(
                enabled=rag_config.get("enabled", True),
                # Hybrid search
                hybrid_search_enabled=rag_config.get("hybrid_search", {}).get("enabled", True),
                fusion_method=rag_config.get("hybrid_search", {}).get("fusion_method", "rrf"),
                vector_weight=rag_config.get("hybrid_search", {}).get("vector_weight", 0.7),
                rrf_k=rag_config.get("hybrid_search", {}).get("rrf_k", 60),
                # Reranking
                reranking_enabled=rag_config.get("reranking", {}).get("enabled", True),
                reranker_provider=rag_config.get("reranking", {}).get("provider", "llm"),
                candidate_multiplier=rag_config.get("reranking", {}).get("candidate_multiplier", 3),
                min_rerank_score=rag_config.get("reranking", {}).get("min_rerank_score", 0.3),
                # Query expansion
                expansion_enabled=rag_config.get("query_expansion", {}).get("enabled", True),
                max_variants=rag_config.get("query_expansion", {}).get("max_variants", 3),
                include_original=rag_config.get("query_expansion", {}).get("include_original", True),
                # Multi-hop
                multi_hop_enabled=rag_config.get("multi_hop", {}).get("enabled", True),
                max_sub_queries=rag_config.get("multi_hop", {}).get("max_sub_queries", 4),
                auto_detect_complexity=rag_config.get("multi_hop", {}).get("auto_detect_complexity", True),
                # Caching
                caching_enabled=rag_config.get("caching", {}).get("enabled", True),
                cache_ttl_seconds=rag_config.get("caching", {}).get("ttl_seconds", 3600),
                cache_namespace=rag_config.get("caching", {}).get("namespace", "rag_cache"),
            )

        except Exception as e:
            logger.warning("Failed to load RAG config, using defaults: %s", e)
            return RAGCapabilitiesConfig()

    @property
    def cache(self) -> RAGQueryCache:
        """Get or create cache service."""
        if self._cache is None:
            self._cache = RAGQueryCache(
                ecosystem_id=self.ecosystem_id,
                ttl_seconds=self.config.cache_ttl_seconds,
            )
        return self._cache

    @property
    def bm25_service(self) -> BM25SearchService:
        """Get or create BM25 service."""
        if self._bm25_service is None:
            self._bm25_service = BM25SearchService(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
            )
        return self._bm25_service

    @property
    def expansion_service(self) -> QueryExpansionService:
        """Get or create expansion service."""
        if self._expansion_service is None:
            self._expansion_service = QueryExpansionService(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                max_variants=self.config.max_variants,
                include_original=self.config.include_original,
            )
        return self._expansion_service

    @property
    def decomposition_service(self) -> QueryDecompositionService:
        """Get or create decomposition service."""
        if self._decomposition_service is None:
            self._decomposition_service = QueryDecompositionService(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                max_sub_queries=self.config.max_sub_queries,
                auto_detect_complexity=self.config.auto_detect_complexity,
            )
        return self._decomposition_service

    @property
    def reranker_service(self) -> RerankerService:
        """Get or create reranker service."""
        if self._reranker_service is None:
            self._reranker_service = RerankerService(
                db=self.db,
                ecosystem_id=self.ecosystem_id,
                provider=self.config.reranker_provider,
                candidate_multiplier=self.config.candidate_multiplier,
                min_rerank_score=self.config.min_rerank_score,
            )
        return self._reranker_service

    async def enhanced_search(
        self,
        query: str,
        top_k: int = 10,
        collection_name: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None,
        # Enhancement toggles (None = use config default)
        enable_hybrid: Optional[bool] = None,
        enable_reranking: Optional[bool] = None,
        enable_expansion: Optional[bool] = None,
        enable_multi_hop: Optional[bool] = None,
        skip_cache: bool = False,
        # Standard search function
        vector_search_func=None,
    ) -> EnhancedSearchResponse:
        """
        Perform enhanced RAG search with all configured enhancements.

        Args:
            query: Search query
            top_k: Number of results to return
            collection_name: Optional collection to search
            filters: Optional filters
            agent_id: Optional agent ID for context
            enable_hybrid: Override for hybrid search
            enable_reranking: Override for reranking
            enable_expansion: Override for query expansion
            enable_multi_hop: Override for multi-hop
            skip_cache: Skip cache lookup
            vector_search_func: Function for vector search (injected from VectorSearchService)

        Returns:
            EnhancedSearchResponse
        """
        start_time = time.perf_counter()

        if not query or not query.strip():
            return EnhancedSearchResponse(
                query=query,
                results=[],
                total_results=0,
                search_time_ms=0,
                collection_name=collection_name or "unknown",
                filters_applied=filters or {},
                enhancements_applied={},
            )

        # Resolve feature flags
        use_hybrid = enable_hybrid if enable_hybrid is not None else self.config.hybrid_search_enabled
        use_reranking = enable_reranking if enable_reranking is not None else self.config.reranking_enabled
        use_expansion = enable_expansion if enable_expansion is not None else self.config.expansion_enabled
        use_multi_hop = enable_multi_hop if enable_multi_hop is not None else self.config.multi_hop_enabled
        use_cache = self.config.caching_enabled and not skip_cache

        enhancements = {
            "hybrid_search": use_hybrid,
            "reranking": use_reranking,
            "query_expansion": use_expansion,
            "multi_hop": use_multi_hop,
            "caching": use_cache,
        }

        # Check cache first
        if use_cache:
            cached = self.cache.get(
                query=query,
                top_k=top_k,
                collection_name=collection_name,
                filters=filters,
                enable_hybrid=use_hybrid,
                enable_reranking=use_reranking,
                enable_expansion=use_expansion,
                enable_multi_hop=use_multi_hop,
            )
            if cached:
                # Convert cached results to enhanced results
                results = [
                    EnhancedSearchResult(
                        chunk_id=r.chunk_id,
                        document_id=r.document_id,
                        content=r.content,
                        similarity_score=r.similarity_score,
                        final_score=r.similarity_score,
                        metadata=r.metadata,
                        source_ecosystem_id=r.source_ecosystem_id,
                    )
                    for r in cached.results
                ]
                return EnhancedSearchResponse(
                    query=query,
                    results=results,
                    total_results=cached.total_results,
                    search_time_ms=(time.perf_counter() - start_time) * 1000,
                    collection_name=cached.collection_name,
                    filters_applied=cached.filters_applied,
                    enhancements_applied=cached.enhancements_applied,
                    cache_hit=True,
                )

        # Multi-hop decomposition
        sub_queries_executed: List[str] = []
        queries_to_search: List[str] = [query.strip()]

        if use_multi_hop:
            try:
                decomposition = await self.decomposition_service.decompose(query)
                if decomposition.is_complex and decomposition.sub_queries:
                    queries_to_search = decomposition.sub_queries
                    sub_queries_executed = decomposition.sub_queries
                    logger.debug("Query decomposed into %s sub-queries", len(queries_to_search))
            except Exception as e:
                logger.warning("Multi-hop decomposition failed: %s", e)

        # Query expansion
        expanded_queries: List[str] = []
        final_queries: List[str] = []

        for q in queries_to_search:
            if use_expansion:
                try:
                    expansion = await self.expansion_service.expand(q)
                    final_queries.extend(expansion.all_queries())
                    expanded_queries.extend(expansion.variants)
                except Exception as e:
                    logger.warning("Query expansion failed: %s", e)
                    final_queries.append(q)
            else:
                final_queries.append(q)

        # Remove duplicates while preserving order
        seen: Set[str] = set()
        unique_queries = []
        for q in final_queries:
            q_lower = q.lower()
            if q_lower not in seen:
                seen.add(q_lower)
                unique_queries.append(q)

        logger.debug(
            "Searching with %s queries (original + expanded)",
            len(unique_queries)
        )

        # Calculate candidate pool size for reranking
        candidate_k = top_k
        if use_reranking:
            candidate_k = top_k * self.config.candidate_multiplier

        # Search with each query
        all_results: Dict[int, EnhancedSearchResult] = {}  # chunk_id -> result

        for search_query in unique_queries:
            # Vector search
            vector_results = []
            if vector_search_func:
                try:
                    response = vector_search_func(
                        query=search_query,
                        collection_name=collection_name,
                        top_k=candidate_k,
                        similarity_threshold=0.0,  # Don't filter yet
                        filters=filters,
                        agent_id=agent_id,
                    )
                    for r in response.results:
                        vector_results.append({
                            "chunk_id": r.chunk_id,
                            "document_id": r.document_id,
                            "content": r.content,
                            "score": r.similarity_score,
                            "metadata": r.metadata,
                        })
                except Exception as e:
                    logger.warning("Vector search failed for query: %s", e)

            # BM25 search (if hybrid enabled)
            bm25_results = []
            if use_hybrid:
                try:
                    bm25_raw = self.bm25_service.search(
                        query=search_query,
                        collection_name=collection_name,
                        top_k=candidate_k,
                    )
                    for r in bm25_raw:
                        bm25_results.append({
                            "chunk_id": r.chunk_id,
                            "document_id": r.document_id,
                            "content": r.content,
                            "score": r.bm25_score,
                            "metadata": r.metadata,
                        })
                except Exception as e:
                    logger.warning("BM25 search failed: %s", e)

            # Fuse results
            fused = self._fuse_results(
                vector_results,
                bm25_results,
                use_hybrid,
            )

            # Merge into all_results
            for chunk_id, result_data in fused.items():
                if chunk_id in all_results:
                    # Keep higher score
                    if result_data["final_score"] > all_results[chunk_id].final_score:
                        all_results[chunk_id] = self._create_enhanced_result(result_data)
                else:
                    all_results[chunk_id] = self._create_enhanced_result(result_data)

        # Convert to list and sort by final score
        results_list = sorted(
            all_results.values(),
            key=lambda x: x.final_score,
            reverse=True,
        )

        # Reranking
        if use_reranking and results_list:
            try:
                # Convert to reranking format
                docs_for_reranking = [
                    DocumentForReranking(
                        chunk_id=r.chunk_id,
                        document_id=r.document_id,
                        content=r.content,
                        original_score=r.final_score,
                        metadata=r.metadata,
                    )
                    for r in results_list[:candidate_k]
                ]

                reranked = await self.reranker_service.rerank(
                    query=query,  # Use original query for reranking
                    documents=docs_for_reranking,
                    top_k=top_k,
                )

                # Convert back to enhanced results
                results_list = [
                    EnhancedSearchResult(
                        chunk_id=r.chunk_id,
                        document_id=r.document_id,
                        content=r.content,
                        similarity_score=r.original_score,
                        rerank_score=r.rerank_score,
                        final_score=r.final_score,
                        rank=r.rank,
                        metadata=r.metadata,
                    )
                    for r in reranked
                ]
                enhancements["reranking"] = True
            except Exception as e:
                logger.warning("Reranking failed: %s", e)
                enhancements["reranking"] = False

        # Limit to top_k
        final_results = results_list[:top_k]

        # Assign ranks
        for i, result in enumerate(final_results):
            result.rank = i + 1

        search_time_ms = (time.perf_counter() - start_time) * 1000

        # Build response
        response = EnhancedSearchResponse(
            query=query,
            results=final_results,
            total_results=len(final_results),
            search_time_ms=search_time_ms,
            collection_name=collection_name or "all",
            filters_applied=filters or {},
            enhancements_applied=enhancements,
            cache_hit=False,
            sub_queries_executed=sub_queries_executed,
            expanded_queries=expanded_queries,
        )

        # Cache results
        if use_cache:
            try:
                cached_results = [
                    CachedSearchResult(
                        chunk_id=r.chunk_id,
                        document_id=r.document_id,
                        content=r.content,
                        similarity_score=r.final_score,
                        metadata=r.metadata,
                        source_ecosystem_id=r.source_ecosystem_id,
                    )
                    for r in final_results
                ]
                cached_response = CachedSearchResponse(
                    query=query,
                    results=cached_results,
                    total_results=len(final_results),
                    search_time_ms=search_time_ms,
                    collection_name=collection_name or "all",
                    filters_applied=filters or {},
                    enhancements_applied=enhancements,
                )
                self.cache.set(
                    query=query,
                    top_k=top_k,
                    response=cached_response,
                    collection_name=collection_name,
                    filters=filters,
                    enable_hybrid=use_hybrid,
                    enable_reranking=use_reranking,
                    enable_expansion=use_expansion,
                    enable_multi_hop=use_multi_hop,
                )
            except Exception as e:
                logger.warning("Failed to cache results: %s", e)

        logger.info(
            "Enhanced search complete: query=%r results=%s time_ms=%.1f enhancements=%s",
            query[:50],
            len(final_results),
            search_time_ms,
            enhancements,
        )

        return response

    def _fuse_results(
        self,
        vector_results: List[Dict[str, Any]],
        bm25_results: List[Dict[str, Any]],
        hybrid_enabled: bool,
    ) -> Dict[int, Dict[str, Any]]:
        """
        Fuse vector and BM25 results using configured method.

        Returns dict of chunk_id -> result_data
        """
        fused: Dict[int, Dict[str, Any]] = {}

        if self.config.fusion_method == "rrf":
            # Reciprocal Rank Fusion
            fused = self._fuse_rrf(vector_results, bm25_results, hybrid_enabled)
        else:
            # Weighted fusion
            fused = self._fuse_weighted(vector_results, bm25_results, hybrid_enabled)

        return fused

    def _fuse_rrf(
        self,
        vector_results: List[Dict[str, Any]],
        bm25_results: List[Dict[str, Any]],
        hybrid_enabled: bool,
    ) -> Dict[int, Dict[str, Any]]:
        """
        Reciprocal Rank Fusion algorithm.

        RRF(d) = sum(1 / (k + rank(d)))

        where k is a constant (typically 60) that prevents high rankings
        from dominating the score.
        """
        k = self.config.rrf_k
        scores: Dict[int, Dict[str, Any]] = {}

        # Process vector results
        for rank, result in enumerate(vector_results):
            chunk_id = result["chunk_id"]
            rrf_score = 1.0 / (k + rank + 1)

            if chunk_id not in scores:
                scores[chunk_id] = {
                    "chunk_id": chunk_id,
                    "document_id": result["document_id"],
                    "content": result["content"],
                    "metadata": result.get("metadata", {}),
                    "vector_score": result["score"],
                    "bm25_score": None,
                    "rrf_score": rrf_score,
                }
            else:
                scores[chunk_id]["rrf_score"] += rrf_score
                scores[chunk_id]["vector_score"] = result["score"]

        # Process BM25 results (if hybrid enabled)
        if hybrid_enabled:
            for rank, result in enumerate(bm25_results):
                chunk_id = result["chunk_id"]
                rrf_score = 1.0 / (k + rank + 1)

                if chunk_id not in scores:
                    scores[chunk_id] = {
                        "chunk_id": chunk_id,
                        "document_id": result["document_id"],
                        "content": result["content"],
                        "metadata": result.get("metadata", {}),
                        "vector_score": None,
                        "bm25_score": result["score"],
                        "rrf_score": rrf_score,
                    }
                else:
                    scores[chunk_id]["rrf_score"] += rrf_score
                    scores[chunk_id]["bm25_score"] = result["score"]

        # Set final score to RRF score
        for chunk_id in scores:
            scores[chunk_id]["final_score"] = scores[chunk_id]["rrf_score"]

        return scores

    def _fuse_weighted(
        self,
        vector_results: List[Dict[str, Any]],
        bm25_results: List[Dict[str, Any]],
        hybrid_enabled: bool,
    ) -> Dict[int, Dict[str, Any]]:
        """
        Weighted fusion of vector and BM25 scores.

        final_score = vector_weight * vector_score + (1 - vector_weight) * bm25_score
        """
        vector_weight = self.config.vector_weight
        bm25_weight = 1.0 - vector_weight

        scores: Dict[int, Dict[str, Any]] = {}

        # Process vector results
        for result in vector_results:
            chunk_id = result["chunk_id"]
            scores[chunk_id] = {
                "chunk_id": chunk_id,
                "document_id": result["document_id"],
                "content": result["content"],
                "metadata": result.get("metadata", {}),
                "vector_score": result["score"],
                "bm25_score": 0.0,
            }

        # Process BM25 results (if hybrid enabled)
        if hybrid_enabled:
            # Normalize BM25 scores to 0-1 range
            max_bm25 = max((r["score"] for r in bm25_results), default=1.0)
            if max_bm25 <= 0:
                max_bm25 = 1.0

            for result in bm25_results:
                chunk_id = result["chunk_id"]
                normalized_bm25 = result["score"] / max_bm25

                if chunk_id in scores:
                    scores[chunk_id]["bm25_score"] = normalized_bm25
                else:
                    scores[chunk_id] = {
                        "chunk_id": chunk_id,
                        "document_id": result["document_id"],
                        "content": result["content"],
                        "metadata": result.get("metadata", {}),
                        "vector_score": 0.0,
                        "bm25_score": normalized_bm25,
                    }

        # Calculate weighted final score
        for chunk_id in scores:
            vector_score = scores[chunk_id].get("vector_score", 0.0) or 0.0
            bm25_score = scores[chunk_id].get("bm25_score", 0.0) or 0.0

            if hybrid_enabled:
                final = (vector_weight * vector_score) + (bm25_weight * bm25_score)
            else:
                final = vector_score

            scores[chunk_id]["final_score"] = final

        return scores

    def _create_enhanced_result(self, data: Dict[str, Any]) -> EnhancedSearchResult:
        """Create EnhancedSearchResult from fused data."""
        return EnhancedSearchResult(
            chunk_id=data["chunk_id"],
            document_id=data["document_id"],
            content=data["content"],
            similarity_score=data.get("vector_score") or 0.0,
            bm25_score=data.get("bm25_score"),
            final_score=data.get("final_score", 0.0),
            metadata=data.get("metadata", {}),
        )

    def enhanced_search_sync(
        self,
        query: str,
        top_k: int = 10,
        collection_name: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
        agent_id: Optional[int] = None,
        enable_hybrid: Optional[bool] = None,
        enable_reranking: Optional[bool] = None,
        enable_expansion: Optional[bool] = None,
        enable_multi_hop: Optional[bool] = None,
        skip_cache: bool = False,
        vector_search_func=None,
    ) -> EnhancedSearchResponse:
        """Synchronous wrapper for enhanced_search()."""
        import asyncio

        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # In async context, create a simple fallback
                return self._simple_search(
                    query=query,
                    top_k=top_k,
                    collection_name=collection_name,
                    filters=filters,
                    agent_id=agent_id,
                    vector_search_func=vector_search_func,
                )
            return loop.run_until_complete(
                self.enhanced_search(
                    query=query,
                    top_k=top_k,
                    collection_name=collection_name,
                    filters=filters,
                    agent_id=agent_id,
                    enable_hybrid=enable_hybrid,
                    enable_reranking=enable_reranking,
                    enable_expansion=enable_expansion,
                    enable_multi_hop=enable_multi_hop,
                    skip_cache=skip_cache,
                    vector_search_func=vector_search_func,
                )
            )
        except RuntimeError:
            return asyncio.run(
                self.enhanced_search(
                    query=query,
                    top_k=top_k,
                    collection_name=collection_name,
                    filters=filters,
                    agent_id=agent_id,
                    enable_hybrid=enable_hybrid,
                    enable_reranking=enable_reranking,
                    enable_expansion=enable_expansion,
                    enable_multi_hop=enable_multi_hop,
                    skip_cache=skip_cache,
                    vector_search_func=vector_search_func,
                )
            )

    def _simple_search(
        self,
        query: str,
        top_k: int,
        collection_name: Optional[str],
        filters: Optional[Dict[str, Any]],
        agent_id: Optional[int],
        vector_search_func,
    ) -> EnhancedSearchResponse:
        """Simple synchronous search fallback (no enhancements)."""
        start_time = time.perf_counter()

        results = []
        if vector_search_func:
            try:
                response = vector_search_func(
                    query=query,
                    collection_name=collection_name,
                    top_k=top_k,
                    similarity_threshold=0.0,
                    filters=filters,
                    agent_id=agent_id,
                )
                for i, r in enumerate(response.results):
                    results.append(EnhancedSearchResult(
                        chunk_id=r.chunk_id,
                        document_id=r.document_id,
                        content=r.content,
                        similarity_score=r.similarity_score,
                        final_score=r.similarity_score,
                        rank=i + 1,
                        metadata=r.metadata,
                    ))
            except Exception as e:
                logger.warning("Simple search failed: %s", e)

        return EnhancedSearchResponse(
            query=query,
            results=results,
            total_results=len(results),
            search_time_ms=(time.perf_counter() - start_time) * 1000,
            collection_name=collection_name or "all",
            filters_applied=filters or {},
            enhancements_applied={
                "hybrid_search": False,
                "reranking": False,
                "query_expansion": False,
                "multi_hop": False,
                "caching": False,
            },
        )
