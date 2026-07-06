"""
Tiered Search Aggregator
Performs parallel search across authorized tiers and merges results intelligently.

Features:
- Parallel tier search with asyncio.gather
- Multiple merge strategies: RRF, weighted, interleave
- Tier diversity enforcement
- Embedding reuse (single embedding for all collections)
- Result deduplication
- Freshness scoring
"""

import asyncio
import logging
import math
from typing import Dict, Any, Optional, List, Tuple
from datetime import datetime, timezone
from dataclasses import dataclass, field
from enum import Enum
from sqlalchemy.orm import Session

from modules.models import (
    EcosystemVectorCollection,
    EcosystemDocument,
    EcosystemDocumentChunk,
    Content,
    Agent,
)
from modules.models.vector_db import SearchTierConfig, AgentSearchPreferences
from modules.services.tiered_collection_manager import (
    TieredCollectionManager,
    SearchTier,
    TIER_WEIGHTS,
    TIER_PRIORITIES,
)
from modules.services.vector_provider_service import VectorProviderService
from modules.cascading_config import CascadingConfigManager
from modules.services.rag_enhancements import (
    QueryRouter,
    QueryClassification,
    QueryIntent,
    CitationQualityBooster,
    ParentDocumentRetriever,
)

logger = logging.getLogger(__name__)


class MergeStrategy(str, Enum):
    """Strategy for merging results from multiple tiers."""
    RRF = "rrf"           # Reciprocal Rank Fusion
    WEIGHTED = "weighted"  # Weight by tier priority + similarity
    INTERLEAVE = "interleave"  # Round-robin from each tier


@dataclass
class SearchResult:
    """A single search result with tier and scoring metadata."""
    chunk_id: str
    document_id: int
    content: str
    similarity: float
    collection_name: str

    # Tier information
    source_tier: Optional[SearchTier] = None
    tier_priority: int = 100
    tier_weight: float = 1.0

    # Scoring
    final_score: float = 0.0
    freshness_score: float = 1.0
    personalization_boost: float = 1.0
    citation_boost: float = 1.0

    # Document metadata
    document_title: Optional[str] = None
    document_category: Optional[str] = None
    author_agent_id: Optional[int] = None
    ecosystem_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    # For deduplication
    content_hash: Optional[str] = None


@dataclass
class SearchContext:
    """Context for a search operation."""
    agent_id: int
    ecosystem_id: int
    conversation_id: Optional[int] = None
    user_id: Optional[int] = None


@dataclass
class TieredSearchConfig:
    """Configuration for tiered search."""
    # Tier selection
    include_tiers: List[SearchTier] = field(default_factory=lambda: [
        SearchTier.PLATFORM,
        SearchTier.ECOSYSTEM,
        SearchTier.AGENT,
    ])

    # Result limits
    top_k_per_tier: int = 5
    total_top_k: int = 10

    # Merge behavior
    merge_strategy: MergeStrategy = MergeStrategy.RRF
    enforce_tier_diversity: bool = True
    max_per_tier: int = 5

    # Similarity threshold
    min_similarity: float = 0.3

    # Enhancements
    apply_freshness: bool = True
    freshness_weight: float = 0.2
    freshness_decay_days: int = 90

    apply_personalization: bool = False

    # Additional enhancements
    apply_citation_boost: bool = True
    use_query_routing: bool = True
    enrich_with_context: bool = False  # Adds overhead, use for detailed results

    # Caching
    skip_cache: bool = False
    use_cached_embeddings: bool = True


@dataclass
class AggregatedSearchResults:
    """Results from a tiered search operation."""
    results: List[SearchResult]
    query: str
    tiers_searched: List[SearchTier]
    tier_result_counts: Dict[SearchTier, int]
    total_results_before_merge: int
    merge_strategy: MergeStrategy
    search_duration_ms: float = 0.0
    # Honesty signal (mirrors RetrievalResult.degraded / the RAG SearchResponse
    # degraded flag from PR #741): True when results are empty or partial because
    # a DEPENDENCY failed — the embedding provider was down, the vector store
    # errored — rather than because nothing matched. Without it, "dependency
    # down" is indistinguishable from "no results found" to the caller. NOT set
    # when embeddings are simply unconfigured: that is a steady state, not an
    # outage, and flagging it would cry wolf.
    degraded: bool = False
    degradation_reason: Optional[str] = None


class TieredSearchAggregator:
    """Aggregates search results from multiple collection tiers."""

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize the search aggregator.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem ID
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self._collection_manager = TieredCollectionManager(db, ecosystem_id)
        self._provider_service = VectorProviderService(db, ecosystem_id)
        self._config_manager = CascadingConfigManager(db)
        self._embedding_cache: Dict[str, List[float]] = {}
        # Set by _get_query_embedding: the reason the LAST embedding attempt
        # genuinely failed (provider down / exception), or None when it
        # succeeded or embeddings are intentionally unconfigured. Lets search()
        # tell "embedding provider is down" (degraded) apart from "no embedding
        # model configured" (steady state).
        self._last_embedding_error: Optional[str] = None
        self._result_cache = None  # Lazy init
        self._query_router = None  # Lazy init
        self._citation_booster = None  # Lazy init
        self._parent_retriever = None  # Lazy init

    @property
    def result_cache(self):
        """Lazy initialization of result cache."""
        if self._result_cache is None:
            try:
                from modules.services.rag_tiered_cache import TieredRagCache
                self._result_cache = TieredRagCache(self.ecosystem_id)
            except Exception as e:
                logger.warning(f"Could not initialize result cache: {e}")
                self._result_cache = False  # Mark as unavailable
        return self._result_cache if self._result_cache else None

    @property
    def query_router(self) -> QueryRouter:
        """Lazy initialization of query router."""
        if self._query_router is None:
            self._query_router = QueryRouter(self.db, self.ecosystem_id)
        return self._query_router

    @property
    def citation_booster(self) -> CitationQualityBooster:
        """Lazy initialization of citation quality booster."""
        if self._citation_booster is None:
            self._citation_booster = CitationQualityBooster(self.db, self.ecosystem_id)
        return self._citation_booster

    @property
    def parent_retriever(self) -> ParentDocumentRetriever:
        """Lazy initialization of parent document retriever."""
        if self._parent_retriever is None:
            self._parent_retriever = ParentDocumentRetriever(self.db, self.ecosystem_id)
        return self._parent_retriever

    async def search(
        self,
        query: str,
        context: SearchContext,
        config: Optional[TieredSearchConfig] = None,
    ) -> AggregatedSearchResults:
        """
        Search across authorized tiers and aggregate results.

        Args:
            query: Search query string
            context: Search context (agent, ecosystem, conversation)
            config: Search configuration

        Returns:
            Aggregated search results
        """
        start_time = datetime.now(timezone.utc)
        config = config or TieredSearchConfig()

        # Check cache first (unless skip_cache is True)
        if not config.skip_cache and self.result_cache:
            tier_names = [t.value for t in config.include_tiers]
            cached = self.result_cache.get_search_results(
                query, tier_names, context.agent_id, config.total_top_k
            )
            if cached:
                logger.debug(f"Returning cached results for query: {query[:50]}...")
                # Reconstruct AggregatedSearchResults from cached data
                cached_results = []
                for r in cached.get("results", []):
                    cached_results.append(SearchResult(
                        chunk_id=r.get("chunk_id", ""),
                        document_id=r.get("document_id", 0),
                        content=r.get("content", ""),
                        similarity=r.get("similarity", 0.0),
                        collection_name=r.get("collection_name", ""),
                        source_tier=SearchTier(r.get("source_tier")) if r.get("source_tier") else None,
                        tier_priority=r.get("tier_priority", 100),
                        tier_weight=r.get("tier_weight", 1.0),
                        final_score=r.get("final_score", 0.0),
                        freshness_score=r.get("freshness_score", 1.0),
                        personalization_boost=r.get("personalization_boost", 1.0),
                        citation_boost=r.get("citation_boost", 1.0),
                        document_title=r.get("document_title"),
                        document_category=r.get("document_category"),
                        author_agent_id=r.get("author_agent_id"),
                        ecosystem_id=r.get("ecosystem_id"),
                    ))
                return AggregatedSearchResults(
                    results=cached_results,
                    query=query,
                    tiers_searched=[SearchTier(t) for t in cached.get("tiers_searched", [])],
                    tier_result_counts={SearchTier(k): v for k, v in cached.get("tier_result_counts", {}).items()},
                    total_results_before_merge=cached.get("total_results_before_merge", 0),
                    merge_strategy=MergeStrategy(cached.get("merge_strategy", "rrf")),
                    search_duration_ms=0.0,  # Cached results are instant
                )

        try:
            # 0. Apply query routing if enabled
            query_classification = None
            if config.use_query_routing:
                query_classification = self.query_router.classify_query(query)
                logger.debug(
                    f"Query classified as {query_classification.intent.value} "
                    f"(confidence: {query_classification.confidence:.2f})"
                )
                # Override config with routing suggestions if confidence is high
                if query_classification.confidence >= 0.7:
                    config.apply_freshness = query_classification.apply_freshness
                    config.freshness_weight = query_classification.freshness_weight

            # 1. Determine authorized tiers
            authorized_tiers = self._collection_manager.get_authorized_tiers(
                context.agent_id,
                include_conversation=context.conversation_id is not None,
                conversation_id=context.conversation_id,
            )

            # Use optimized tier order from query router if enabled
            if config.use_query_routing and query_classification:
                tiers_to_search = self.query_router.get_optimized_tiers(
                    query, authorized_tiers
                )
                # Only keep tiers that were originally requested
                tiers_to_search = [t for t in tiers_to_search if t in config.include_tiers]
            else:
                # Filter to requested tiers
                tiers_to_search = [
                    t for t in config.include_tiers
                    if t in authorized_tiers
                ]

            if not tiers_to_search:
                logger.warning(f"No authorized tiers to search for agent {context.agent_id}")
                return AggregatedSearchResults(
                    results=[],
                    query=query,
                    tiers_searched=[],
                    tier_result_counts={},
                    total_results_before_merge=0,
                    merge_strategy=config.merge_strategy,
                )

            # 2. Get collections for each tier
            tier_collections = self._collection_manager.get_collections_for_search(
                context.agent_id,
                tiers_to_search,
                conversation_id=context.conversation_id,
            )

            # 3. Generate query embedding once (reuse across all collections)
            query_embedding = await self._get_query_embedding(query)
            if query_embedding is None:
                # Distinguish a real outage from intentionally-unconfigured
                # embeddings: only the former is "degraded". Either way, do NOT
                # let an empty result masquerade as "nothing matched".
                reason = self._last_embedding_error
                if reason:
                    logger.error(f"Tiered search degraded: query embedding failed: {reason}")
                else:
                    logger.warning("Tiered search: query embedding unavailable (embeddings not configured)")
                return AggregatedSearchResults(
                    results=[],
                    query=query,
                    tiers_searched=tiers_to_search,
                    tier_result_counts={},
                    total_results_before_merge=0,
                    merge_strategy=config.merge_strategy,
                    degraded=bool(reason),
                    degradation_reason=reason,
                )

            # 4. Search tiers in parallel
            tier_results = await self._search_tiers_parallel(
                query_embedding,
                tier_collections,
                config.top_k_per_tier,
                config.min_similarity,
            )

            # 5. Flatten results with tier metadata
            all_results = []
            tier_counts: Dict[SearchTier, int] = {}

            for tier, results in tier_results.items():
                tier_counts[tier] = len(results)
                for result in results:
                    result.source_tier = tier
                    result.tier_priority = TIER_PRIORITIES.get(tier, 100)
                    result.tier_weight = TIER_WEIGHTS.get(tier, 1.0)
                    all_results.append(result)

            total_before_merge = len(all_results)

            # 6. Apply freshness scoring
            if config.apply_freshness:
                all_results = self._apply_freshness_scoring(
                    all_results,
                    config.freshness_weight,
                    config.freshness_decay_days,
                )

            # 6.5. Apply citation quality boost
            if config.apply_citation_boost:
                all_results = self._apply_citation_boost(all_results)

            # 7. Apply personalization
            if config.apply_personalization:
                all_results = await self._apply_personalization(
                    all_results,
                    context.agent_id,
                )

            # 8. Merge and re-rank
            merged = self._merge_results(all_results, config)

            # 9. Enforce tier diversity
            if config.enforce_tier_diversity:
                merged = self._enforce_diversity(merged, config.max_per_tier)

            # 10. Deduplicate
            merged = self._deduplicate_results(merged)

            # 11. Limit to top_k
            final_results = merged[:config.total_top_k]

            # Calculate duration
            end_time = datetime.now(timezone.utc)
            duration_ms = (end_time - start_time).total_seconds() * 1000

            aggregated_results = AggregatedSearchResults(
                results=final_results,
                query=query,
                tiers_searched=list(tier_results.keys()),
                tier_result_counts=tier_counts,
                total_results_before_merge=total_before_merge,
                merge_strategy=config.merge_strategy,
                search_duration_ms=duration_ms,
            )

            # Store in cache for future queries
            if not config.skip_cache and self.result_cache:
                tier_names = [t.value for t in config.include_tiers]
                # Prepare cacheable data
                cache_data = {
                    "results": [
                        {
                            "chunk_id": r.chunk_id,
                            "document_id": r.document_id,
                            "content": r.content,
                            "similarity": r.similarity,
                            "collection_name": r.collection_name,
                            "source_tier": r.source_tier.value if r.source_tier else None,
                            "tier_priority": r.tier_priority,
                            "tier_weight": r.tier_weight,
                            "final_score": r.final_score,
                            "freshness_score": r.freshness_score,
                            "personalization_boost": r.personalization_boost,
                            "citation_boost": r.citation_boost,
                            "document_title": r.document_title,
                            "document_category": r.document_category,
                            "author_agent_id": r.author_agent_id,
                            "ecosystem_id": r.ecosystem_id,
                        }
                        for r in final_results
                    ],
                    "tiers_searched": [t.value for t in aggregated_results.tiers_searched],
                    "tier_result_counts": {t.value: c for t, c in tier_counts.items()},
                    "total_results_before_merge": total_before_merge,
                    "merge_strategy": config.merge_strategy.value,
                }
                self.result_cache.set_search_results(
                    query, tier_names, context.agent_id, config.total_top_k, cache_data
                )

            return aggregated_results

        except Exception as e:
            logger.error(f"Error in tiered search: {e}", exc_info=True)
            return AggregatedSearchResults(
                results=[],
                query=query,
                tiers_searched=[],
                tier_result_counts={},
                total_results_before_merge=0,
                merge_strategy=config.merge_strategy,
                degraded=True,
                degradation_reason=f"tiered search failed: {e}",
            )

    async def _get_query_embedding(self, query: str) -> Optional[List[float]]:
        """Generate or retrieve cached query embedding."""
        # Check cache
        if query in self._embedding_cache:
            return self._embedding_cache[query]

        try:
            self._last_embedding_error = None
            # Get embedding model from config
            embedding_model = self._config_manager.get_vector_setting(
                self.ecosystem_id,
                "default_embedding_model",
                None,
            )

            if not embedding_model:
                logger.error("No embedding model configured")
                return None

            # Use provider to generate embedding
            provider = self._provider_service.get_active_provider()
            if not provider:
                logger.error("No active vector provider")
                return None

            vector_provider = self._provider_service.get_provider_instance(provider)
            if not vector_provider:
                logger.error("Could not get vector provider instance")
                return None

            # Generate embedding
            if hasattr(vector_provider, "generate_embedding"):
                embedding = await self._run_sync(
                    vector_provider.generate_embedding,
                    query,
                )
            elif hasattr(vector_provider, "embed"):
                embedding = await self._run_sync(
                    vector_provider.embed,
                    [query],
                )
                if embedding:
                    embedding = embedding[0]
            else:
                logger.error("Vector provider does not support embedding generation")
                return None

            if embedding:
                self._embedding_cache[query] = embedding

            return embedding

        except Exception as e:
            # Genuine failure (provider down / network / timeout), NOT an
            # intentional unconfigured state — record it so search() can mark
            # the result degraded instead of silently returning empty.
            self._last_embedding_error = str(e)
            logger.error(f"Error generating query embedding: {e}")
            return None

    async def _run_sync(self, func, *args):
        """Run a synchronous function in the thread pool."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, func, *args)

    async def _search_tiers_parallel(
        self,
        query_embedding: List[float],
        tier_collections: Dict[SearchTier, List[str]],
        top_k: int,
        min_similarity: float,
    ) -> Dict[SearchTier, List[SearchResult]]:
        """Search all tiers in parallel."""
        tasks = []
        tier_keys = []

        for tier, collection_names in tier_collections.items():
            for collection_name in collection_names:
                tasks.append(
                    self._search_collection(
                        query_embedding,
                        collection_name,
                        tier,
                        top_k,
                        min_similarity,
                    )
                )
                tier_keys.append(tier)

        # Execute all searches in parallel
        results_list = await asyncio.gather(*tasks, return_exceptions=True)

        # Aggregate by tier
        tier_results: Dict[SearchTier, List[SearchResult]] = {}
        for tier, results in zip(tier_keys, results_list):
            if isinstance(results, Exception):
                logger.warning(f"Search failed for tier {tier}: {results}")
                continue

            if tier not in tier_results:
                tier_results[tier] = []
            tier_results[tier].extend(results)

        return tier_results

    async def _search_collection(
        self,
        query_embedding: List[float],
        collection_name: str,
        tier: SearchTier,
        top_k: int,
        min_similarity: float,
    ) -> List[SearchResult]:
        """Search a single collection."""
        try:
            provider = self._provider_service.get_active_provider()
            if not provider:
                return []

            vector_provider = self._provider_service.get_provider_instance(provider)
            if not vector_provider:
                return []

            # Search the collection
            if hasattr(vector_provider, "search_by_embedding"):
                raw_results = await self._run_sync(
                    vector_provider.search_by_embedding,
                    collection_name,
                    query_embedding,
                    top_k,
                )
            elif hasattr(vector_provider, "search"):
                raw_results = await self._run_sync(
                    vector_provider.search,
                    collection_name,
                    query_embedding,
                    top_k,
                )
            else:
                logger.warning(f"Vector provider does not support search")
                return []

            # Convert to SearchResult objects
            results = []
            for item in raw_results or []:
                similarity = item.get("score", item.get("similarity", 0.0))

                # Apply threshold
                if similarity < min_similarity:
                    continue

                result = SearchResult(
                    chunk_id=item.get("id", ""),
                    document_id=item.get("document_id", 0),
                    content=item.get("content", item.get("text", "")),
                    similarity=similarity,
                    collection_name=collection_name,
                    source_tier=tier,
                    document_title=item.get("metadata", {}).get("title"),
                    document_category=item.get("metadata", {}).get("category"),
                    content_hash=item.get("metadata", {}).get("content_hash"),
                )

                # Load additional metadata from database if available
                if result.document_id:
                    doc = self.db.query(EcosystemDocument).filter(
                        EcosystemDocument.id == result.document_id
                    ).first()
                    if doc:
                        result.document_title = result.document_title or doc.filename
                        result.ecosystem_id = doc.ecosystem_id
                        result.created_at = doc.created_at
                        result.updated_at = doc.updated_at
                        result.author_agent_id = doc.author_agent_id

                results.append(result)

            return results

        except Exception as e:
            logger.error(f"Error searching collection {collection_name}: {e}")
            return []

    def _merge_results(
        self,
        results: List[SearchResult],
        config: TieredSearchConfig,
    ) -> List[SearchResult]:
        """Merge results using the configured strategy."""
        if config.merge_strategy == MergeStrategy.RRF:
            return self._rrf_merge(results, k=60)

        elif config.merge_strategy == MergeStrategy.WEIGHTED:
            return self._weighted_merge(results)

        elif config.merge_strategy == MergeStrategy.INTERLEAVE:
            return self._interleave_merge(results)

        else:
            # Default to weighted
            return self._weighted_merge(results)

    def _rrf_merge(
        self,
        results: List[SearchResult],
        k: int = 60,
    ) -> List[SearchResult]:
        """
        Merge using Reciprocal Rank Fusion.

        RRF score = sum(1 / (k + rank)) across all rankings
        """
        # Group results by tier
        tier_rankings: Dict[SearchTier, List[SearchResult]] = {}
        for result in results:
            tier = result.source_tier or SearchTier.ECOSYSTEM
            if tier not in tier_rankings:
                tier_rankings[tier] = []
            tier_rankings[tier].append(result)

        # Sort each tier by similarity
        for tier in tier_rankings:
            tier_rankings[tier].sort(key=lambda r: r.similarity, reverse=True)

        # Calculate RRF scores
        rrf_scores: Dict[str, float] = {}
        chunk_results: Dict[str, SearchResult] = {}

        for tier, ranked_results in tier_rankings.items():
            for rank, result in enumerate(ranked_results):
                chunk_key = f"{result.collection_name}:{result.chunk_id}"

                if chunk_key not in rrf_scores:
                    rrf_scores[chunk_key] = 0.0
                    chunk_results[chunk_key] = result

                # RRF formula: 1 / (k + rank + 1)
                rrf_scores[chunk_key] += 1.0 / (k + rank + 1)

                # Apply tier weight
                rrf_scores[chunk_key] *= result.tier_weight

        # Update final scores and sort
        for chunk_key, score in rrf_scores.items():
            chunk_results[chunk_key].final_score = score

        sorted_results = sorted(
            chunk_results.values(),
            key=lambda r: r.final_score,
            reverse=True,
        )

        return sorted_results

    def _weighted_merge(self, results: List[SearchResult]) -> List[SearchResult]:
        """Merge using weighted scoring (similarity * tier_weight * boosts)."""
        for result in results:
            result.final_score = (
                result.similarity *
                result.tier_weight *
                result.freshness_score *
                result.personalization_boost *
                result.citation_boost
            )

        return sorted(results, key=lambda r: r.final_score, reverse=True)

    def _interleave_merge(self, results: List[SearchResult]) -> List[SearchResult]:
        """Merge using round-robin interleaving from each tier."""
        # Group by tier and sort each group
        tier_results: Dict[SearchTier, List[SearchResult]] = {}
        for result in results:
            tier = result.source_tier or SearchTier.ECOSYSTEM
            if tier not in tier_results:
                tier_results[tier] = []
            tier_results[tier].append(result)

        for tier in tier_results:
            tier_results[tier].sort(key=lambda r: r.similarity, reverse=True)

        # Interleave by tier priority
        sorted_tiers = sorted(
            tier_results.keys(),
            key=lambda t: TIER_PRIORITIES.get(t, 100)
        )

        merged = []
        indices = {tier: 0 for tier in sorted_tiers}

        while any(indices[t] < len(tier_results[t]) for t in sorted_tiers):
            for tier in sorted_tiers:
                if indices[tier] < len(tier_results[tier]):
                    result = tier_results[tier][indices[tier]]
                    result.final_score = len(merged) + 1  # Position-based score
                    merged.append(result)
                    indices[tier] += 1

        return merged

    def _enforce_diversity(
        self,
        results: List[SearchResult],
        max_per_tier: int,
    ) -> List[SearchResult]:
        """Ensure no single tier dominates results."""
        tier_counts: Dict[SearchTier, int] = {}
        diverse_results = []

        for result in results:
            tier = result.source_tier or SearchTier.ECOSYSTEM
            count = tier_counts.get(tier, 0)

            if count < max_per_tier:
                diverse_results.append(result)
                tier_counts[tier] = count + 1

        return diverse_results

    def _deduplicate_results(self, results: List[SearchResult]) -> List[SearchResult]:
        """Remove duplicate results based on content similarity."""
        seen_content = set()
        unique_results = []

        for result in results:
            # Use content hash if available, otherwise use truncated content
            key = result.content_hash or result.content[:200]

            if key not in seen_content:
                seen_content.add(key)
                unique_results.append(result)

        return unique_results

    def _apply_freshness_scoring(
        self,
        results: List[SearchResult],
        freshness_weight: float,
        decay_days: int,
    ) -> List[SearchResult]:
        """Apply freshness scoring to results."""
        now = datetime.now(timezone.utc)

        for result in results:
            if result.updated_at or result.created_at:
                ref_date = result.updated_at or result.created_at
                if ref_date.tzinfo is None:
                    ref_date = ref_date.replace(tzinfo=timezone.utc)

                age_days = (now - ref_date).days

                # Exponential decay
                freshness = math.exp(-age_days / decay_days)
                result.freshness_score = max(0.1, min(1.0, freshness))
            else:
                result.freshness_score = 0.5  # Default for unknown age

        return results

    def _apply_citation_boost(
        self,
        results: List[SearchResult],
    ) -> List[SearchResult]:
        """Apply citation-based quality boost to results."""
        if not results:
            return results

        try:
            # Get document IDs and chunk IDs
            document_ids = [r.document_id for r in results if r.document_id]
            chunk_ids = [r.chunk_id for r in results if r.chunk_id]

            # Get quality scores
            doc_scores = self.citation_booster.get_document_quality_scores(document_ids)
            chunk_scores = self.citation_booster.get_chunk_quality_scores(chunk_ids)

            # Apply boosts
            for result in results:
                quality_boost = 1.0

                # Document-level boost
                if result.document_id and result.document_id in doc_scores:
                    quality_boost *= doc_scores[result.document_id]

                # Chunk-level boost (additive with document)
                if result.chunk_id and result.chunk_id in chunk_scores:
                    # Average with document boost to avoid compounding too much
                    chunk_boost = chunk_scores[result.chunk_id]
                    quality_boost = (quality_boost + chunk_boost) / 2

                # Store the boost (will be applied in merge)
                if not hasattr(result, "citation_boost"):
                    result.citation_boost = quality_boost
                else:
                    result.citation_boost = quality_boost

            return results

        except Exception as e:
            logger.warning(f"Error applying citation boost: {e}")
            return results

    async def _apply_personalization(
        self,
        results: List[SearchResult],
        agent_id: int,
    ) -> List[SearchResult]:
        """Apply personalization based on agent preferences."""
        try:
            # Get agent preferences
            prefs = self.db.query(AgentSearchPreferences).filter(
                AgentSearchPreferences.agent_id == agent_id
            ).first()

            if not prefs:
                return results

            # Apply category preferences
            category_weights = prefs.category_weights or {}
            author_weights = prefs.author_weights or {}

            for result in results:
                boost = 1.0

                if result.document_category and result.document_category in category_weights:
                    boost *= 1.0 + (category_weights[result.document_category] / 100)

                if result.author_agent_id and str(result.author_agent_id) in author_weights:
                    boost *= 1.1

                result.personalization_boost = boost

            return results

        except Exception as e:
            logger.warning(f"Error applying personalization: {e}")
            return results

    async def enrich_results_with_context(
        self,
        results: List[SearchResult],
    ) -> List[SearchResult]:
        """
        Enrich search results with parent document context.

        Args:
            results: Results to enrich

        Returns:
            Enriched results with parent_section and document_summary
        """
        if not results:
            return results

        try:
            chunk_ids = [r.chunk_id for r in results if r.chunk_id]
            enriched = self.parent_retriever.enrich_chunks(chunk_ids)

            # Map back to results
            enriched_map = {e.chunk_id: e for e in enriched}

            for result in results:
                if result.chunk_id in enriched_map:
                    enriched_chunk = enriched_map[result.chunk_id]
                    # Add parent context to result (store in a way that's accessible)
                    if not hasattr(result, "parent_section"):
                        result.parent_section = enriched_chunk.parent_section
                    if not hasattr(result, "document_summary"):
                        result.document_summary = enriched_chunk.document_summary

            return results

        except Exception as e:
            logger.warning(f"Error enriching results with context: {e}")
            return results

    def classify_query(self, query: str) -> QueryClassification:
        """
        Classify a query to get search recommendations.

        Args:
            query: The search query

        Returns:
            QueryClassification with tier and config recommendations
        """
        return self.query_router.classify_query(query)

    def get_tier_config(self, tier: SearchTier) -> Optional[SearchTierConfig]:
        """Get configuration for a tier."""
        return self.db.query(SearchTierConfig).filter(
            SearchTierConfig.tier_name == tier.value
        ).first()

    def update_search_preferences(
        self,
        agent_id: int,
        preferences: Dict[str, Any],
    ) -> bool:
        """Update search preferences for an agent."""
        try:
            prefs = self.db.query(AgentSearchPreferences).filter(
                AgentSearchPreferences.agent_id == agent_id
            ).first()

            if not prefs:
                prefs = AgentSearchPreferences(
                    agent_id=agent_id,
                    ecosystem_id=self.ecosystem_id,
                )
                self.db.add(prefs)

            # Update fields
            if "default_tiers" in preferences:
                prefs.default_tiers = preferences["default_tiers"]
            if "default_top_k" in preferences:
                prefs.default_top_k = preferences["default_top_k"]
            if "include_public" in preferences:
                prefs.include_public = preferences["include_public"]
            if "personalization_enabled" in preferences:
                prefs.personalization_enabled = preferences["personalization_enabled"]
            if "freshness_weight" in preferences:
                prefs.freshness_weight = preferences["freshness_weight"]
            if "category_weights" in preferences:
                prefs.category_weights = preferences["category_weights"]
            if "author_weights" in preferences:
                prefs.author_weights = preferences["author_weights"]

            self.db.commit()
            return True

        except Exception as e:
            logger.error(f"Error updating search preferences: {e}")
            self.db.rollback()
            return False
