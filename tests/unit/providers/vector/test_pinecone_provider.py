"""
Tests for Pinecone Vector Provider

Tests cover:
- Provider initialization
- Namespace generation
- Document add/search/delete
- Filter translation
- Error handling
"""

import pytest
from unittest.mock import MagicMock, patch


class TestPineconeProvider:
    """Test suite for PineconeProvider."""

    @pytest.fixture
    def provider(self, mock_pinecone_client, mock_embedding_service):
        """Create provider instance with mocked dependencies."""
        with patch("modules.providers.vector.pinecone.Pinecone") as mock_pc:
            mock_pc.return_value = mock_pinecone_client

            from modules.providers.vector.pinecone import PineconeProvider

            config = {
                "api_key": "test-api-key",
                "index_host": "https://test-index.pinecone.io",
                "dimension": 1536,
                "metric": "cosine",
                "embedding_model": "text-embedding-3-small"
            }

            provider = PineconeProvider(ecosystem_id=1, connection_config=config)
            return provider

    def test_namespace_generation(self, provider):
        """Test namespace naming convention."""
        namespace = provider._get_namespace("documents")
        assert namespace == "eco_1__documents"

        namespace = provider._get_namespace("my_collection")
        assert namespace == "eco_1__my_collection"

    def test_filter_translation_simple(self, provider):
        """Test simple filter translation."""
        filters = {"category": "tech"}
        result = provider._build_pinecone_filter(filters)
        assert result == {"category": {"$eq": "tech"}}

    def test_filter_translation_operators(self, provider):
        """Test filter translation with operators."""
        filters = {
            "score": {"$gt": 0.5},
            "count": {"$lte": 100}
        }
        result = provider._build_pinecone_filter(filters)
        assert result == {
            "$and": [
                {"score": {"$gt": 0.5}},
                {"count": {"$lte": 100}}
            ]
        }

    def test_filter_translation_or(self, provider):
        """Test OR filter translation."""
        filters = {
            "$or": [
                {"status": "active"},
                {"status": "pending"}
            ]
        }
        result = provider._build_pinecone_filter(filters)
        assert "$or" in result

    def test_filter_translation_in(self, provider):
        """Test $in filter translation."""
        filters = {"category": {"$in": ["tech", "science"]}}
        result = provider._build_pinecone_filter(filters)
        assert result == {"category": {"$in": ["tech", "science"]}}

    def test_add_documents(self, provider, mock_pinecone_index, sample_documents, sample_embeddings):
        """Test adding documents."""
        with patch.object(provider, "_get_embeddings", return_value=sample_embeddings):
            provider._index = mock_pinecone_index

            result = provider.add_documents("test_collection", sample_documents)

            # Verify upsert was called
            mock_pinecone_index.upsert.assert_called()

    def test_search(self, provider, mock_pinecone_index):
        """Test vector search."""
        provider._index = mock_pinecone_index

        with patch.object(provider, "_get_embedding", return_value=[0.1] * 1536):
            results = provider.search(
                collection_name="test_collection",
                query="test query",
                top_k=5
            )

            # Verify query was called
            mock_pinecone_index.query.assert_called()
            assert len(results) > 0

    def test_search_with_filters(self, provider, mock_pinecone_index):
        """Test search with metadata filters."""
        provider._index = mock_pinecone_index

        with patch.object(provider, "_get_embedding", return_value=[0.1] * 1536):
            results = provider.search(
                collection_name="test_collection",
                query="test query",
                top_k=5,
                filters={"category": "tech"}
            )

            # Verify query was called with filter
            call_args = mock_pinecone_index.query.call_args
            assert "filter" in call_args.kwargs or len(call_args.args) > 0

    def test_delete_documents(self, provider, mock_pinecone_index):
        """Test document deletion."""
        provider._index = mock_pinecone_index

        provider.delete_documents("test_collection", ["doc_1", "doc_2"])

        mock_pinecone_index.delete.assert_called()

    def test_collection_stats(self, provider, mock_pinecone_index):
        """Test collection statistics."""
        provider._index = mock_pinecone_index

        stats = provider.get_collection_stats("test_collection")

        assert "vector_count" in stats or "total_vectors" in stats

    def test_health_check(self, provider, mock_pinecone_index):
        """Test health check."""
        provider._index = mock_pinecone_index

        health = provider.health_check()

        assert "status" in health


class TestPineconeFilterTranslation:
    """Dedicated tests for filter translation logic."""

    @pytest.fixture
    def provider(self):
        """Create minimal provider for filter testing."""
        with patch("modules.providers.vector.pinecone.Pinecone"):
            from modules.providers.vector.pinecone import PineconeProvider

            config = {
                "api_key": "test",
                "index_host": "https://test.pinecone.io",
                "dimension": 1536
            }
            return PineconeProvider(ecosystem_id=1, connection_config=config)

    def test_empty_filter(self, provider):
        """Test empty filter returns None."""
        result = provider._build_pinecone_filter({})
        assert result is None or result == {}

    def test_none_filter(self, provider):
        """Test None filter returns None."""
        result = provider._build_pinecone_filter(None)
        assert result is None

    def test_nested_and_or(self, provider):
        """Test nested AND/OR combinations."""
        filters = {
            "$and": [
                {"type": "document"},
                {
                    "$or": [
                        {"status": "active"},
                        {"priority": {"$gte": 5}}
                    ]
                }
            ]
        }
        result = provider._build_pinecone_filter(filters)
        assert "$and" in result
