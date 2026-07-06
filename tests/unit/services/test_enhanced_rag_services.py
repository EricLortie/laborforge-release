"""
Unit tests for enhanced RAG services.

Tests the 2026 best-practice RAG capabilities:
1. Contextual Embeddings Service
2. Hierarchical Retrieval Service
3. Adaptive Context Service
4. Hierarchical Summarization Service
5. Enhanced RAG Orchestrator
"""

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from datetime import datetime


class TestContextualEmbeddingService:
    """Tests for the contextual embedding service."""

    def test_create_contextual_chunks(self):
        """Should add context prefix to chunks."""
        from modules.services.contextual_embedding_service import (
            ContextualEmbeddingService,
        )

        mock_db = MagicMock()
        service = ContextualEmbeddingService(mock_db, ecosystem_id=1)

        chunks = [
            {"chunk_id": 0, "chunk_index": 0, "text": "This is chunk one content."},
            {"chunk_id": 1, "chunk_index": 1, "text": "This is chunk two content."},
        ]

        document_metadata = {
            "document_id": 1,
            "title": "Test Document",
            "filename": "test.pdf",
            "summary": "A test document about testing.",
            "section_headings": {0: "Introduction"},
        }

        result = service.create_contextual_chunks(chunks, document_metadata)

        assert len(result) == 2
        assert result[0].original_text == "This is chunk one content."
        assert "Test Document" in result[0].context_prefix
        assert result[0].metadata["has_context_prefix"] is True
        assert "Introduction" in result[0].context_prefix

    def test_get_section_for_chunk(self):
        """Should find correct section for chunk index."""
        from modules.services.contextual_embedding_service import (
            ContextualEmbeddingService,
        )

        mock_db = MagicMock()
        service = ContextualEmbeddingService(mock_db, ecosystem_id=1)

        section_headings = {
            0: "Introduction",
            3: "Methods",
            7: "Results",
        }

        # Chunk 0 should be in Introduction
        assert service._get_section_for_chunk(0, section_headings, 10) == "Introduction"
        # Chunk 2 should still be in Introduction
        assert service._get_section_for_chunk(2, section_headings, 10) == "Introduction"
        # Chunk 4 should be in Methods
        assert service._get_section_for_chunk(4, section_headings, 10) == "Methods"
        # Chunk 8 should be in Results
        assert service._get_section_for_chunk(8, section_headings, 10) == "Results"


class TestHierarchicalRetrievalService:
    """Tests for the hierarchical retrieval service."""

    def test_group_by_document(self):
        """Should group results by document ID."""
        from modules.services.hierarchical_retrieval_service import (
            HierarchicalRetrievalService,
        )

        mock_db = MagicMock()
        service = HierarchicalRetrievalService(mock_db, ecosystem_id=1)

        # Create mock results
        result1 = MagicMock()
        result1.document_id = 1
        result1.source_document = {"title": "Doc 1", "filename": "doc1.pdf"}
        result1.similarity_score = 0.9

        result2 = MagicMock()
        result2.document_id = 1
        result2.source_document = {"title": "Doc 1", "filename": "doc1.pdf"}
        result2.similarity_score = 0.8

        result3 = MagicMock()
        result3.document_id = 2
        result3.source_document = {"title": "Doc 2", "filename": "doc2.pdf"}
        result3.similarity_score = 0.85

        results = [result1, result2, result3]

        grouped = service._group_by_document(results)

        assert len(grouped) == 2
        assert 1 in grouped
        assert 2 in grouped
        assert len(grouped[1]["chunks"]) == 2
        assert len(grouped[2]["chunks"]) == 1

    def test_group_by_section(self):
        """Should group chunks by section heading."""
        from modules.services.hierarchical_retrieval_service import (
            HierarchicalRetrievalService,
        )

        mock_db = MagicMock()
        service = HierarchicalRetrievalService(mock_db, ecosystem_id=1)

        chunk1 = MagicMock()
        chunk1.metadata = {"section_heading": "Introduction"}
        chunk2 = MagicMock()
        chunk2.metadata = {"section_heading": "Introduction"}
        chunk3 = MagicMock()
        chunk3.metadata = {"section_heading": "Methods"}

        chunks = [chunk1, chunk2, chunk3]

        grouped = service._group_by_section(chunks)

        assert len(grouped) == 2
        assert "Introduction" in grouped
        assert "Methods" in grouped
        assert len(grouped["Introduction"]) == 2


class TestAdaptiveContextService:
    """Tests for the adaptive context service."""

    @pytest.mark.asyncio
    async def test_simple_query_complexity(self):
        """Should detect simple queries correctly."""
        from modules.services.adaptive_context_service import (
            AdaptiveContextService,
            QueryComplexity,
        )

        mock_db = MagicMock()
        service = AdaptiveContextService(mock_db, ecosystem_id=1)

        # Simple queries
        simple_queries = [
            "What is machine learning?",
            "Who is the CEO?",
            "When was the company founded?",
        ]

        for query in simple_queries:
            complexity = await service._analyze_query_complexity(query)
            assert complexity == QueryComplexity.SIMPLE, f"Query '{query}' should be SIMPLE"

    @pytest.mark.asyncio
    async def test_complex_query_complexity(self):
        """Should detect complex queries correctly."""
        from modules.services.adaptive_context_service import (
            AdaptiveContextService,
            QueryComplexity,
        )

        mock_db = MagicMock()
        service = AdaptiveContextService(mock_db, ecosystem_id=1)

        # Complex queries
        complex_queries = [
            "Analyze the relationship between climate change and economic growth",
            "Evaluate the pros and cons of remote work policies",
            "What are the implications of AI on healthcare?",
        ]

        for query in complex_queries:
            complexity = await service._analyze_query_complexity(query)
            assert complexity == QueryComplexity.COMPLEX, f"Query '{query}' should be COMPLEX"

    @pytest.mark.asyncio
    async def test_budget_allocation(self):
        """Should allocate appropriate budget for complexity."""
        from modules.services.adaptive_context_service import (
            AdaptiveContextService,
            QueryComplexity,
        )

        mock_db = MagicMock()
        service = AdaptiveContextService(mock_db, ecosystem_id=1)

        # Simple query should get small budget
        simple_budget = await service.compute_budget_allocation(
            query="What is the price?",
            force_complexity=QueryComplexity.SIMPLE,
        )
        assert simple_budget.rag_content <= 5000

        # Complex query should get larger budget
        complex_budget = await service.compute_budget_allocation(
            query="Analyze the implications",
            force_complexity=QueryComplexity.COMPLEX,
        )
        assert complex_budget.rag_content >= 20000

    def test_rag_content_metrics(self):
        """Should calculate RAG content metrics correctly."""
        from modules.services.adaptive_context_service import AdaptiveContextService

        mock_db = MagicMock()
        service = AdaptiveContextService(mock_db, ecosystem_id=1)

        # Create mock results
        result1 = MagicMock()
        result1.document_id = 1
        result1.content = "This is test content about machine learning."
        result1.similarity_score = 0.9
        result1.metadata = {"tokens_used": 50}

        result2 = MagicMock()
        result2.document_id = 2
        result2.content = "This is more content about AI."
        result2.similarity_score = 0.8
        result2.metadata = {"tokens_used": 40}

        results = [result1, result2]

        metrics = service.get_rag_content_metrics(results, "machine learning AI")

        assert metrics.total_documents == 2
        assert metrics.relevant_chunks == 2
        assert metrics.quality_score == pytest.approx(0.85, rel=1e-6)  # Average of 0.9 and 0.8


class TestHierarchicalSummarizationService:
    """Tests for the hierarchical summarization service."""

    def test_group_chunks_by_section(self):
        """Should group chunks into sections."""
        from modules.services.hierarchical_summarization_service import (
            HierarchicalSummarizationService,
            ChunkSummary,
        )

        mock_db = MagicMock()
        service = HierarchicalSummarizationService(mock_db, ecosystem_id=1)

        # Create chunk summaries
        summaries = [
            ChunkSummary(chunk_id=i, chunk_index=i, original_tokens=100, summary=f"Summary {i}", summary_tokens=20)
            for i in range(12)
        ]

        grouped = service._group_by_section(summaries)

        # Should create 3 sections (12 chunks / 5 per section = 3 sections)
        assert len(grouped) == 3
        assert "Section 1" in grouped
        assert "Section 2" in grouped
        assert "Section 3" in grouped

    def test_extract_simple_insights(self):
        """Should extract key sentences as insights."""
        from modules.services.hierarchical_summarization_service import (
            HierarchicalSummarizationService,
        )

        mock_db = MagicMock()
        service = HierarchicalSummarizationService(mock_db, ecosystem_id=1)

        text = "Machine learning is transforming industries. Deep learning enables complex pattern recognition. Neural networks can process vast amounts of data."

        insights = service._extract_simple_insights(text)

        assert len(insights) == 3
        assert "Machine learning is transforming industries" in insights[0]

    def test_estimate_tokens(self):
        """Should estimate token count correctly."""
        from modules.services.hierarchical_summarization_service import (
            HierarchicalSummarizationService,
        )

        mock_db = MagicMock()
        service = HierarchicalSummarizationService(mock_db, ecosystem_id=1)

        # ~400 characters should be ~100 tokens
        text = "a" * 400
        tokens = service._estimate_tokens(text)
        assert tokens == 100


class TestEnhancedRAGOrchestrator:
    """Tests for the enhanced RAG orchestrator."""

    def test_assemble_within_budget(self):
        """Should assemble results within token budget."""
        from modules.services.enhanced_rag_orchestrator import EnhancedRAGOrchestrator

        mock_db = MagicMock()
        orchestrator = EnhancedRAGOrchestrator(mock_db, ecosystem_id=1)

        # Create test results
        results = [
            {"document_id": 1, "chunk_id": 1, "content": "a" * 400, "score": 0.9},
            {"document_id": 1, "chunk_id": 2, "content": "b" * 400, "score": 0.8},
            {"document_id": 2, "chunk_id": 3, "content": "c" * 400, "score": 0.7},
        ]

        summaries = [
            {"document_id": 1, "summary": "Summary of doc 1"},
        ]

        # Budget of 200 tokens should fit summary + 1 result
        assembled, tokens_used = orchestrator._assemble_within_budget(
            results, summaries, budget_tokens=200
        )

        assert tokens_used <= 200
        assert len(assembled) >= 1

    def test_config_loading_defaults(self):
        """Should use default config when ecosystem config not available."""
        from modules.services.enhanced_rag_orchestrator import (
            EnhancedRAGOrchestrator,
            EnhancedRAGConfig,
        )

        mock_db = MagicMock()

        # Mock cascading config to raise exception
        with patch("modules.services.enhanced_rag_orchestrator.logger"):
            orchestrator = EnhancedRAGOrchestrator(mock_db, ecosystem_id=1)

            # Should have default config
            assert orchestrator.config.enable_contextual_embeddings is True
            assert orchestrator.config.enable_hierarchical_retrieval is True

    @pytest.mark.asyncio
    async def test_search_returns_result(self):
        """Should return EnhancedRAGResult from search."""
        from modules.services.enhanced_rag_orchestrator import (
            EnhancedRAGOrchestrator,
            EnhancedRAGConfig,
        )

        mock_db = MagicMock()

        # Disable all enhancements for simple test
        config = EnhancedRAGConfig(
            enable_contextual_embeddings=False,
            enable_hierarchical_retrieval=False,
            enable_adaptive_context=False,
            enable_hierarchical_summarization=False,
        )

        orchestrator = EnhancedRAGOrchestrator(mock_db, ecosystem_id=1, config=config)

        # Mock vector search service at the module level
        with patch("modules.vector_search.VectorSearchService") as MockVS:
            mock_service = MagicMock()
            mock_response = MagicMock()
            mock_response.results = []
            mock_service.search.return_value = mock_response
            MockVS.return_value = mock_service

            result = await orchestrator.search(
                query="test query",
                top_k=5,
            )

            assert result.query == "test query"
            assert result.results is not None
            assert isinstance(result.enhancements_applied, dict)


class TestIntegration:
    """Integration tests for enhanced RAG pipeline."""

    @pytest.mark.asyncio
    async def test_full_pipeline_with_mocks(self):
        """Should run full pipeline with mocked dependencies."""
        from modules.services.enhanced_rag_orchestrator import (
            EnhancedRAGOrchestrator,
            EnhancedRAGConfig,
        )

        mock_db = MagicMock()

        # Enable all features
        config = EnhancedRAGConfig(
            enable_contextual_embeddings=True,
            enable_hierarchical_retrieval=True,
            enable_adaptive_context=True,
            enable_hierarchical_summarization=True,
        )

        orchestrator = EnhancedRAGOrchestrator(mock_db, ecosystem_id=1, config=config)

        # Mock all the dependent services at the modules level where they're imported
        with patch("modules.services.adaptive_context_service.AdaptiveContextService") as MockAdaptive:
            with patch("modules.services.hierarchical_retrieval_service.HierarchicalRetrievalService") as MockHR:
                with patch("modules.vector_search.VectorSearchService") as MockVS:
                    # Setup adaptive context mock
                    mock_adaptive = MagicMock()
                    mock_budget = MagicMock()
                    mock_budget.rag_content = 10000
                    mock_budget.complexity = MagicMock()
                    mock_budget.complexity.value = "moderate"
                    mock_adaptive.compute_budget_allocation = AsyncMock(return_value=mock_budget)
                    MockAdaptive.return_value = mock_adaptive

                    # Setup hierarchical retrieval mock
                    mock_hr = MagicMock()
                    mock_hr.hierarchical_search = AsyncMock(return_value=[])
                    MockHR.return_value = mock_hr

                    # Setup vector search mock
                    mock_vs = MagicMock()
                    mock_response = MagicMock()
                    mock_response.results = []
                    mock_vs.search.return_value = mock_response
                    MockVS.return_value = mock_vs

                    result = await orchestrator.search(
                        query="complex analysis query",
                        top_k=10,
                        conversation_message_count=5,
                    )

                    # Verify pipeline executed
                    assert result is not None
                    assert result.query == "complex analysis query"
