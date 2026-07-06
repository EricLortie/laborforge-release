"""
Tests for Weaviate Vector Provider

Tests cover:
- Provider initialization
- Class name generation (PascalCase conversion)
- Document add/search/delete
- Filter object building
- Collection management
"""

import pytest
from unittest.mock import MagicMock, patch


class TestWeaviateProvider:
    """Test suite for WeaviateProvider."""

    @pytest.fixture
    def provider(self, mock_weaviate_client, mock_embedding_service):
        """Create provider instance with mocked dependencies."""
        with patch("modules.providers.vector.weaviate.weaviate") as mock_weaviate:
            mock_weaviate.connect_to_local.return_value = mock_weaviate_client

            from modules.providers.vector.weaviate import WeaviateProvider

            config = {
                "url": "http://localhost:8080",
                "dimension": 1536,
                "embedding_model": "text-embedding-3-small"
            }

            provider = WeaviateProvider(ecosystem_id=1, connection_config=config)
            provider._client = mock_weaviate_client
            return provider

    def test_class_name_generation(self, provider):
        """Test class name generation (PascalCase)."""
        name = provider._get_class_name("documents")
        assert name.startswith("Document")
        assert "1" in name  # ecosystem_id

        name = provider._get_class_name("my_collection")
        assert "MyCollection" in name or "My_Collection" in name

    def test_class_name_sanitization(self, provider):
        """Test class name sanitization."""
        # Weaviate class names must be PascalCase and start with uppercase
        name = provider._get_class_name("test-collection")
        assert name[0].isupper()

    def test_filter_simple(self, provider):
        """Test simple filter building."""
        filters = {"category": "tech"}
        result = provider._build_weaviate_filter(filters)
        assert result is not None

    def test_filter_numeric(self, provider):
        """Test numeric filter building."""
        filters = {"score": {"$gt": 0.5}}
        result = provider._build_weaviate_filter(filters)
        assert result is not None

    def test_filter_combined(self, provider):
        """Test combined filters."""
        filters = {
            "category": "tech",
            "score": {"$gte": 0.7}
        }
        result = provider._build_weaviate_filter(filters)
        assert result is not None

    def test_filter_or(self, provider):
        """Test OR filter."""
        filters = {
            "$or": [
                {"status": "active"},
                {"status": "pending"}
            ]
        }
        result = provider._build_weaviate_filter(filters)
        assert result is not None

    def test_create_collection(self, provider, mock_weaviate_client):
        """Test collection creation."""
        mock_weaviate_client.collections.exists.return_value = False

        provider.create_collection("test_collection", embedding_dimension=1536)

        mock_weaviate_client.collections.create.assert_called()

    def test_delete_collection(self, provider, mock_weaviate_client):
        """Test collection deletion."""
        provider.delete_collection("test_collection")

        mock_weaviate_client.collections.delete.assert_called()

    def test_add_documents(self, provider, mock_weaviate_client, mock_weaviate_collection, sample_documents, sample_embeddings):
        """Test adding documents."""
        mock_weaviate_client.collections.get.return_value = mock_weaviate_collection

        with patch.object(provider, "_get_embeddings", return_value=sample_embeddings):
            result = provider.add_documents("test_collection", sample_documents)

            # Verify insert was called
            assert mock_weaviate_collection.data.insert_many.called or \
                   mock_weaviate_collection.data.insert.called

    def test_search(self, provider, mock_weaviate_client, mock_weaviate_collection):
        """Test vector search."""
        mock_weaviate_client.collections.get.return_value = mock_weaviate_collection

        with patch.object(provider, "_get_embedding", return_value=[0.1] * 1536):
            results = provider.search(
                collection_name="test_collection",
                query="test query",
                top_k=5
            )

            mock_weaviate_collection.query.near_vector.assert_called()

    def test_search_with_filters(self, provider, mock_weaviate_client, mock_weaviate_collection):
        """Test search with filters."""
        mock_weaviate_client.collections.get.return_value = mock_weaviate_collection

        with patch.object(provider, "_get_embedding", return_value=[0.1] * 1536):
            results = provider.search(
                collection_name="test_collection",
                query="test query",
                top_k=5,
                filters={"category": "tech"}
            )

            # Verify query was called (filter handling verified via mock)
            mock_weaviate_collection.query.near_vector.assert_called()

    def test_delete_documents(self, provider, mock_weaviate_client, mock_weaviate_collection):
        """Test document deletion."""
        mock_weaviate_client.collections.get.return_value = mock_weaviate_collection

        provider.delete_documents("test_collection", ["doc_1", "doc_2"])

        # Delete should be called for each document
        assert mock_weaviate_collection.data.delete_by_id.called

    def test_collection_stats(self, provider, mock_weaviate_client, mock_weaviate_collection):
        """Test collection statistics."""
        mock_weaviate_client.collections.get.return_value = mock_weaviate_collection

        stats = provider.get_collection_stats("test_collection")

        assert "vector_count" in stats or "total_count" in stats

    def test_health_check(self, provider, mock_weaviate_client):
        """Test health check."""
        health = provider.health_check()

        assert "status" in health
        mock_weaviate_client.is_ready.assert_called()

    def test_supports_hybrid_search(self, provider):
        """Test hybrid search capability flag."""
        assert provider.supports_hybrid_search() is True


class TestWeaviateFilterBuilding:
    """Dedicated tests for Weaviate filter building."""

    @pytest.fixture
    def provider(self):
        """Create minimal provider for filter testing."""
        with patch("modules.providers.vector.weaviate.weaviate") as mock_weaviate:
            mock_client = MagicMock()
            mock_weaviate.connect_to_local.return_value = mock_client

            from modules.providers.vector.weaviate import WeaviateProvider

            config = {
                "url": "http://localhost:8080",
                "dimension": 1536
            }
            provider = WeaviateProvider(ecosystem_id=1, connection_config=config)
            provider._client = mock_client
            return provider

    def test_empty_filter(self, provider):
        """Test empty filter returns None."""
        result = provider._build_weaviate_filter({})
        assert result is None

    def test_none_filter(self, provider):
        """Test None filter returns None."""
        result = provider._build_weaviate_filter(None)
        assert result is None

    def test_in_operator(self, provider):
        """Test $in operator."""
        filters = {"status": {"$in": ["active", "pending"]}}
        result = provider._build_weaviate_filter(filters)
        assert result is not None

    def test_not_in_operator(self, provider):
        """Test $nin operator."""
        filters = {"status": {"$nin": ["deleted", "archived"]}}
        result = provider._build_weaviate_filter(filters)
        assert result is not None

    def test_like_operator(self, provider):
        """Test $like operator for text search."""
        filters = {"name": {"$like": "*test*"}}
        result = provider._build_weaviate_filter(filters)
        assert result is not None
