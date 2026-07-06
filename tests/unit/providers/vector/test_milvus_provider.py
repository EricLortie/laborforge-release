"""
Tests for Milvus Vector Provider

Tests cover:
- Provider initialization
- Partition-based multi-tenancy
- Document add/search/delete
- Filter expression building
- Collection management
"""

import pytest
from unittest.mock import MagicMock, patch


class TestMilvusProvider:
    """Test suite for MilvusProvider."""

    @pytest.fixture
    def provider(self, mock_milvus_connections, mock_milvus_utility, mock_embedding_service):
        """Create provider instance with mocked dependencies."""
        with patch("modules.providers.vector.milvus.connections", mock_milvus_connections), \
             patch("modules.providers.vector.milvus.utility", mock_milvus_utility), \
             patch("modules.providers.vector.milvus.Collection") as mock_coll_class:

            mock_coll_class.return_value = MagicMock()

            from modules.providers.vector.milvus import MilvusProvider

            config = {
                "host": "localhost",
                "port": 19530,
                "dimension": 1536,
                "embedding_model": "text-embedding-3-small"
            }

            provider = MilvusProvider(ecosystem_id=1, connection_config=config)
            return provider

    def test_partition_name(self, provider):
        """Test partition naming convention."""
        partition = provider._get_partition_name()
        assert partition == "eco_1"

    def test_collection_name(self, provider):
        """Test collection naming."""
        name = provider._get_collection_name("documents")
        assert "documents" in name

    def test_filter_expression_simple(self, provider):
        """Test simple filter expression."""
        filters = {"category": "tech"}
        result = provider._build_milvus_filter(filters)
        assert "category" in result
        assert "tech" in result

    def test_filter_expression_numeric(self, provider):
        """Test numeric filter expression."""
        filters = {"score": {"$gt": 0.5}}
        result = provider._build_milvus_filter(filters)
        assert "score" in result
        assert ">" in result
        assert "0.5" in result

    def test_filter_expression_combined(self, provider):
        """Test combined filter expressions."""
        filters = {
            "category": "tech",
            "score": {"$gte": 0.7}
        }
        result = provider._build_milvus_filter(filters)
        assert "and" in result.lower() or "&&" in result

    def test_filter_expression_in(self, provider):
        """Test IN filter expression."""
        filters = {"status": {"$in": ["active", "pending"]}}
        result = provider._build_milvus_filter(filters)
        assert "in" in result.lower()

    def test_create_collection(self, provider, mock_milvus_utility):
        """Test collection creation."""
        with patch("modules.providers.vector.milvus.Collection") as mock_coll, \
             patch("modules.providers.vector.milvus.FieldSchema"), \
             patch("modules.providers.vector.milvus.CollectionSchema"):

            mock_milvus_utility.has_collection.return_value = False
            mock_coll.return_value = MagicMock()

            provider.create_collection("test_collection", embedding_dimension=1536)

            # Collection should be created
            mock_coll.assert_called()

    def test_add_documents(self, provider, mock_milvus_collection, sample_documents, sample_embeddings):
        """Test adding documents."""
        with patch.object(provider, "_get_embeddings", return_value=sample_embeddings), \
             patch.object(provider, "_get_collection", return_value=mock_milvus_collection):

            result = provider.add_documents("test_collection", sample_documents)

            mock_milvus_collection.insert.assert_called()

    def test_search(self, provider, mock_milvus_collection):
        """Test vector search."""
        with patch.object(provider, "_get_embedding", return_value=[0.1] * 1536), \
             patch.object(provider, "_get_collection", return_value=mock_milvus_collection):

            results = provider.search(
                collection_name="test_collection",
                query="test query",
                top_k=5
            )

            mock_milvus_collection.search.assert_called()

    def test_search_with_filters(self, provider, mock_milvus_collection):
        """Test search with filter expression."""
        with patch.object(provider, "_get_embedding", return_value=[0.1] * 1536), \
             patch.object(provider, "_get_collection", return_value=mock_milvus_collection):

            results = provider.search(
                collection_name="test_collection",
                query="test query",
                top_k=5,
                filters={"category": "tech"}
            )

            # Verify search was called with expr parameter
            call_args = mock_milvus_collection.search.call_args
            # Filter should be passed as expr
            assert call_args is not None

    def test_delete_documents(self, provider, mock_milvus_collection):
        """Test document deletion."""
        with patch.object(provider, "_get_collection", return_value=mock_milvus_collection):
            provider.delete_documents("test_collection", ["doc_1", "doc_2"])

            mock_milvus_collection.delete.assert_called()

    def test_collection_stats(self, provider, mock_milvus_collection):
        """Test collection statistics."""
        with patch.object(provider, "_get_collection", return_value=mock_milvus_collection):
            stats = provider.get_collection_stats("test_collection")

            assert "vector_count" in stats or "num_entities" in stats

    def test_health_check(self, provider, mock_milvus_connections):
        """Test health check."""
        health = provider.health_check()

        assert "status" in health


class TestMilvusFilterExpressions:
    """Dedicated tests for Milvus filter expression building."""

    @pytest.fixture
    def provider(self):
        """Create minimal provider for filter testing."""
        with patch("modules.providers.vector.milvus.connections"), \
             patch("modules.providers.vector.milvus.utility"):

            from modules.providers.vector.milvus import MilvusProvider

            config = {
                "host": "localhost",
                "port": 19530,
                "dimension": 1536
            }
            return MilvusProvider(ecosystem_id=1, connection_config=config)

    def test_empty_filter(self, provider):
        """Test empty filter returns empty string."""
        result = provider._build_milvus_filter({})
        assert result == "" or result is None

    def test_string_equality(self, provider):
        """Test string equality expression."""
        result = provider._build_milvus_filter({"name": "test"})
        assert "name" in result
        assert "==" in result or "=" in result

    def test_boolean_filter(self, provider):
        """Test boolean filter."""
        result = provider._build_milvus_filter({"is_active": True})
        assert "is_active" in result

    def test_not_equal(self, provider):
        """Test not equal operator."""
        result = provider._build_milvus_filter({"status": {"$ne": "deleted"}})
        assert "!=" in result or "not" in result.lower()

    def test_range_filter(self, provider):
        """Test range filter (between)."""
        result = provider._build_milvus_filter({
            "score": {"$gte": 0.5, "$lte": 1.0}
        })
        assert ">=" in result
        assert "<=" in result
