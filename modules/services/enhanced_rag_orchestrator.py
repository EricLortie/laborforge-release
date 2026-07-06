"""
Enhanced RAG Orchestrator

Integrates all 2026 best-practice RAG capabilities:
1. Contextual Embeddings (late-chunking pattern)
2. Hierarchical Retrieval (document → section → chunk)
3. Adaptive Context Management (query-based budget allocation)
4. Hierarchical Summarization (chunk → section → document)

This orchestrator coordinates these services and provides a unified
interface for agent RAG operations.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class EnhancedRAGResult:
    """Result from enhanced RAG pipeline."""
    query: str
    results: List[Dict[str, Any]]
    total_results: int
    context_budget: int
    context_used: int

    # Enhancement details
    enhancements_applied: Dict[str, bool] = field(default_factory=dict)
    hierarchical_structure: Optional[Dict[str, Any]] = None
    document_summaries: List[Dict[str, Any]] = field(default_factory=list)
    query_complexity: str = "moderate"

    # Performance metrics
    search_time_ms: float = 0.0
    total_time_ms: float = 0.0


@dataclass
class EnhancedRAGConfig:
    """Configuration for enhanced RAG pipeline."""
    # Feature toggles
    enable_contextual_embeddings: bool = True
    enable_hierarchical_retrieval: bool = True
    enable_adaptive_context: bool = True
    enable_hierarchical_summarization: bool = True

    # Limits
    max_documents: int = 5
    max_chunks_per_document: int = 3
    max_context_tokens: int = 40000

    # Thresholds
    similarity_threshold: float = 0.5
    summarization_threshold_tokens: int = 10000  # Summarize if exceeds this


class EnhancedRAGOrchestrator:
    """
    Orchestrates enhanced RAG pipeline with all 2026 best practices.

    Pipeline:
    1. Analyze query complexity
    2. Compute adaptive context budget
    3. Perform hierarchical retrieval
    4. Apply summarization for large documents
    5. Assemble context within budget
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        config: Optional[EnhancedRAGConfig] = None,
    ):
        """
        Initialize the enhanced RAG orchestrator.

        Args:
            db: Database session
            ecosystem_id: Ecosystem ID
            config: Optional explicit configuration
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.config = config or self._load_config_from_ecosystem()

    def _load_config_from_ecosystem(self) -> EnhancedRAGConfig:
        """Load configuration from ecosystem settings."""
        try:
            from modules.cascading_config import CascadingConfigManager

            config_manager = CascadingConfigManager(self.db)
            rag_config, _, _ = config_manager.get_rag_capabilities_config(
                self.ecosystem_id
            )

            return EnhancedRAGConfig(
                enable_contextual_embeddings=rag_config.get(
                    "contextual_embeddings", {}
                ).get("enabled", True),
                enable_hierarchical_retrieval=rag_config.get(
                    "hierarchical_retrieval", {}
                ).get("enabled", True),
                enable_adaptive_context=rag_config.get(
                    "adaptive_context", {}
                ).get("enabled", True),
                enable_hierarchical_summarization=rag_config.get(
                    "hierarchical_summarization", {}
                ).get("enabled", True),
                max_documents=rag_config.get("max_documents", 5),
                max_chunks_per_document=rag_config.get("max_chunks_per_document", 3),
                max_context_tokens=rag_config.get("max_context_tokens", 40000),
                similarity_threshold=rag_config.get("similarity_threshold", 0.5),
                summarization_threshold_tokens=rag_config.get(
                    "summarization_threshold", 10000
                ),
            )

        except Exception as e:
            logger.warning("Failed to load RAG config, using defaults: %s", e)
            return EnhancedRAGConfig()

    async def search(
        self,
        query: str,
        top_k: int = 10,
        collection_name: Optional[str] = None,
        agent_id: Optional[int] = None,
        conversation_message_count: int = 0,
        force_features: Optional[Dict[str, bool]] = None,
    ) -> EnhancedRAGResult:
        """
        Perform enhanced RAG search with all capabilities.

        Args:
            query: Search query
            top_k: Number of results
            collection_name: Optional collection filter
            agent_id: Optional agent context
            conversation_message_count: For adaptive context
            force_features: Override feature toggles

        Returns:
            EnhancedRAGResult with context-optimized results
        """
        import time
        start_time = time.perf_counter()

        # Merge forced features with config
        features = {
            "contextual_embeddings": self.config.enable_contextual_embeddings,
            "hierarchical_retrieval": self.config.enable_hierarchical_retrieval,
            "adaptive_context": self.config.enable_adaptive_context,
            "hierarchical_summarization": self.config.enable_hierarchical_summarization,
        }
        if force_features:
            features.update(force_features)

        # Step 1: Adaptive Context Management
        context_budget = self.config.max_context_tokens
        query_complexity = "moderate"

        if features["adaptive_context"]:
            try:
                from modules.services.adaptive_context_service import (
                    AdaptiveContextService,
                    RAGContentMetrics,
                )

                adaptive_service = AdaptiveContextService(
                    self.db, self.ecosystem_id
                )
                budget_allocation = await adaptive_service.compute_budget_allocation(
                    query=query,
                    conversation_message_count=conversation_message_count,
                )

                context_budget = budget_allocation.rag_content
                query_complexity = budget_allocation.complexity.value

                logger.info(
                    "Adaptive context: complexity=%s budget=%d",
                    query_complexity,
                    context_budget,
                )

            except Exception as e:
                logger.warning("Adaptive context failed, using default: %s", e)

        # Step 2: Hierarchical Retrieval
        hierarchical_results = None
        search_results = []
        search_time = 0.0

        if features["hierarchical_retrieval"]:
            try:
                from modules.services.hierarchical_retrieval_service import (
                    HierarchicalRetrievalService,
                )

                hierarchical_service = HierarchicalRetrievalService(
                    self.db,
                    self.ecosystem_id,
                    max_documents=self.config.max_documents,
                    max_chunks_per_section=self.config.max_chunks_per_document,
                )

                search_start = time.perf_counter()
                hierarchical_results = await hierarchical_service.hierarchical_search(
                    query=query,
                    top_k=top_k,
                    collection_name=collection_name,
                    agent_id=agent_id,
                    include_parent_context=True,
                )
                search_time = (time.perf_counter() - search_start) * 1000

                # Flatten hierarchical results to standard format
                for doc_result in hierarchical_results:
                    for chunk in doc_result.chunks[:self.config.max_chunks_per_document]:
                        search_results.append({
                            "document_id": doc_result.document_id,
                            "document_title": doc_result.document_title,
                            "chunk_id": chunk.chunk_id,
                            "content": chunk.content,
                            "score": chunk.score,
                            "section": chunk.section_heading,
                            "metadata": chunk.metadata,
                        })

                logger.info(
                    "Hierarchical search: %d documents, %d chunks",
                    len(hierarchical_results),
                    len(search_results),
                )

            except Exception as e:
                logger.warning("Hierarchical retrieval failed: %s", e)
                features["hierarchical_retrieval"] = False

        # Fallback to standard search if hierarchical didn't work
        if not search_results:
            try:
                from modules.vector_search import VectorSearchService

                vector_service = VectorSearchService(self.db, self.ecosystem_id)
                search_start = time.perf_counter()

                response = vector_service.search(
                    query=query,
                    collection_name=collection_name,
                    top_k=top_k,
                    similarity_threshold=self.config.similarity_threshold,
                    agent_id=agent_id,
                )
                search_time = (time.perf_counter() - search_start) * 1000

                for r in response.results:
                    search_results.append({
                        "document_id": r.document_id,
                        "document_title": r.source_document.get("title") if r.source_document else None,
                        "chunk_id": r.chunk_id,
                        "content": r.content,
                        "score": r.similarity_score,
                        "section": None,
                        "metadata": r.metadata,
                    })

            except Exception as e:
                logger.error("Standard search failed: %s", e)

        # Step 3: Hierarchical Summarization (for large documents)
        document_summaries = []
        total_tokens = sum(
            len(r["content"]) // 4 for r in search_results
        )

        if (
            features["hierarchical_summarization"]
            and total_tokens > self.config.summarization_threshold_tokens
        ):
            try:
                from modules.services.hierarchical_summarization_service import (
                    HierarchicalSummarizationService,
                )

                summarization_service = HierarchicalSummarizationService(
                    self.db, self.ecosystem_id
                )

                # Get unique document IDs
                doc_ids = list(set(r["document_id"] for r in search_results))

                for doc_id in doc_ids[:3]:  # Limit to top 3 documents
                    try:
                        summary = await summarization_service.get_summary_for_retrieval(
                            document_id=doc_id,
                            max_tokens=context_budget // len(doc_ids),
                        )
                        document_summaries.append({
                            "document_id": doc_id,
                            "summary": summary,
                        })
                    except Exception as e:
                        logger.warning("Failed to summarize doc %d: %s", doc_id, e)

                logger.info(
                    "Summarized %d documents for context",
                    len(document_summaries),
                )

            except Exception as e:
                logger.warning("Summarization failed: %s", e)
                features["hierarchical_summarization"] = False

        # Step 4: Assemble within budget
        final_results, context_used = self._assemble_within_budget(
            search_results,
            document_summaries,
            context_budget,
        )

        total_time = (time.perf_counter() - start_time) * 1000

        # Build hierarchical structure for response.
        #
        # `s` is a `SectionResult` (defined in `hierarchical_retrieval_service.py`),
        # whose section-name field is `section_heading` — NOT `section_name`.
        # The latter belongs to `SectionSummary` (a different dataclass in
        # `hierarchical_summarization_service.py`) and the attribute names
        # were crossed here. Every call to `rag_search_enhanced` from any
        # agent was raising `'SectionResult' object has no attribute
        # 'section_name'` and tripping the tool circuit breaker on the
        # content MCP server.
        hierarchical_structure = None
        if hierarchical_results:
            hierarchical_structure = {
                "documents": [
                    {
                        "id": r.document_id,
                        "title": r.document_title,
                        "score": r.document_score,
                        "sections": [
                            {"name": s.section_heading, "score": s.section_score}
                            for s in r.sections
                        ],
                    }
                    for r in hierarchical_results
                ]
            }

        return EnhancedRAGResult(
            query=query,
            results=final_results,
            total_results=len(final_results),
            context_budget=context_budget,
            context_used=context_used,
            enhancements_applied=features,
            hierarchical_structure=hierarchical_structure,
            document_summaries=document_summaries,
            query_complexity=query_complexity,
            search_time_ms=search_time,
            total_time_ms=total_time,
        )

    def _assemble_within_budget(
        self,
        results: List[Dict[str, Any]],
        summaries: List[Dict[str, Any]],
        budget_tokens: int,
    ) -> tuple[List[Dict[str, Any]], int]:
        """
        Assemble results within context budget.

        Priority:
        1. Document summaries (if available)
        2. Highest-scoring chunks
        3. Fill remaining budget

        Args:
            results: Search results
            summaries: Document summaries
            budget_tokens: Token budget

        Returns:
            Tuple of (assembled_results, tokens_used)
        """
        assembled = []
        tokens_used = 0

        # Add summaries first (they provide document context)
        for summary in summaries:
            summary_tokens = len(summary["summary"]) // 4
            if tokens_used + summary_tokens <= budget_tokens:
                assembled.append({
                    "type": "summary",
                    "document_id": summary["document_id"],
                    "content": summary["summary"],
                    "tokens": summary_tokens,
                })
                tokens_used += summary_tokens

        # Sort results by score
        sorted_results = sorted(results, key=lambda x: x["score"], reverse=True)

        # Add chunks within budget
        for result in sorted_results:
            chunk_tokens = len(result["content"]) // 4

            if tokens_used + chunk_tokens <= budget_tokens:
                assembled.append({
                    "type": "chunk",
                    "document_id": result["document_id"],
                    "document_title": result.get("document_title"),
                    "chunk_id": result["chunk_id"],
                    "content": result["content"],
                    "score": result["score"],
                    "section": result.get("section"),
                    "tokens": chunk_tokens,
                })
                tokens_used += chunk_tokens
            elif chunk_tokens > budget_tokens - tokens_used > 100:
                # Truncate if we have some budget left
                remaining = budget_tokens - tokens_used
                truncated_content = result["content"][:remaining * 4]
                assembled.append({
                    "type": "chunk",
                    "document_id": result["document_id"],
                    "chunk_id": result["chunk_id"],
                    "content": truncated_content + "...",
                    "score": result["score"],
                    "truncated": True,
                    "tokens": remaining,
                })
                tokens_used += remaining
                break

        logger.info(
            "Assembled %d items using %d/%d tokens",
            len(assembled),
            tokens_used,
            budget_tokens,
        )

        return assembled, tokens_used

    async def process_document_with_enhancements(
        self,
        document_id: int,
        enable_contextual: bool = True,
        enable_summarization: bool = True,
    ) -> Dict[str, Any]:
        """
        Process a document with enhanced capabilities.

        Creates:
        - Contextual embeddings (context-enriched chunks)
        - Document/section summaries
        - Section headings for hierarchical retrieval

        Args:
            document_id: Document to process
            enable_contextual: Create contextual embeddings
            enable_summarization: Create hierarchical summaries

        Returns:
            Processing result
        """
        from modules.models import EcosystemDocument, EcosystemDocumentChunk

        doc = self.db.query(EcosystemDocument).filter(
            EcosystemDocument.id == document_id,
            EcosystemDocument.ecosystem_id == self.ecosystem_id,
        ).first()

        if not doc:
            return {"success": False, "error": "Document not found"}

        result = {"success": True, "document_id": document_id}

        # Get existing chunks
        chunks = self.db.query(EcosystemDocumentChunk).filter(
            EcosystemDocumentChunk.document_id == document_id,
        ).order_by(EcosystemDocumentChunk.chunk_index).all()

        if not chunks:
            return {"success": False, "error": "No chunks found"}

        # Step 1: Generate document context for contextual embeddings
        if enable_contextual:
            try:
                from modules.services.contextual_embedding_service import (
                    ContextualEmbeddingService,
                )

                # Reconstruct full text
                full_text = "\n".join(c.content for c in chunks)

                context_service = ContextualEmbeddingService(
                    self.db, self.ecosystem_id
                )
                doc_context = await context_service.generate_document_context(
                    document_id=document_id,
                    document_text=full_text,
                    filename=doc.filename,
                    mime_type=doc.mime_type or "text/plain",
                )

                # Store context in rag_metadata
                rag_metadata = doc.rag_metadata or {}
                rag_metadata["document_context"] = {
                    "title": doc_context.get("title"),
                    "summary": doc_context.get("summary"),
                    "section_headings": doc_context.get("section_headings", {}),
                }
                doc.rag_metadata = rag_metadata
                self.db.commit()

                result["contextual_embeddings"] = True
                logger.info("Generated document context for doc %d", document_id)

            except Exception as e:
                logger.warning("Contextual embedding failed: %s", e)
                result["contextual_embeddings"] = False
                result["contextual_error"] = str(e)

        # Step 2: Generate hierarchical summaries
        if enable_summarization:
            try:
                from modules.services.hierarchical_summarization_service import (
                    HierarchicalSummarizationService,
                )

                summary_service = HierarchicalSummarizationService(
                    self.db, self.ecosystem_id
                )

                chunk_data = [
                    {
                        "chunk_id": c.id,
                        "chunk_index": c.chunk_index,
                        "content": c.content,
                        "tokens": c.tokens_used or len(c.content) // 4,
                    }
                    for c in chunks
                ]

                summary = await summary_service.create_document_summary(
                    document_id=document_id,
                    chunks=chunk_data,
                )

                result["hierarchical_summarization"] = True
                result["compression_ratio"] = summary.compression_ratio
                logger.info(
                    "Generated hierarchical summary for doc %d (%.1fx compression)",
                    document_id,
                    summary.compression_ratio,
                )

            except Exception as e:
                logger.warning("Summarization failed: %s", e)
                result["hierarchical_summarization"] = False
                result["summarization_error"] = str(e)

        return result


async def enhanced_rag_search(
    db: Session,
    ecosystem_id: int,
    query: str,
    top_k: int = 10,
    agent_id: Optional[int] = None,
) -> EnhancedRAGResult:
    """
    Convenience function for enhanced RAG search.

    Args:
        db: Database session
        ecosystem_id: Ecosystem ID
        query: Search query
        top_k: Number of results
        agent_id: Optional agent context

    Returns:
        EnhancedRAGResult
    """
    orchestrator = EnhancedRAGOrchestrator(db, ecosystem_id)
    return await orchestrator.search(
        query=query,
        top_k=top_k,
        agent_id=agent_id,
    )
