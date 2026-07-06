"""
Vector Provider Test Fixtures

Provides mocked clients for testing vector providers without external services.
"""

import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from typing import List, Dict, Any


# ============================================================================
# Pinecone Fixtures
# ============================================================================

@pytest.fixture
def mock_pinecone_index():
    """Mock Pinecone index for testing."""
    index = MagicMock()

    # Mock upsert
    index.upsert = MagicMock(return_value={"upserted_count": 1})

    # Mock query
    mock_match = MagicMock()
    mock_match.id = "doc_1"
    mock_match.score = 0.95
    mock_match.metadata = {"content": "test content", "source": "test"}

    query_response = MagicMock()
    query_response.matches = [mock_match]
    index.query = MagicMock(return_value=query_response)

    # Mock delete
    index.delete = MagicMock(return_value={})

    # Mock describe_index_stats
    stats = MagicMock()
    stats.total_vector_count = 100
    stats.namespaces = {"eco_1__test": MagicMock(vector_count=50)}
    index.describe_index_stats = MagicMock(return_value=stats)

    return index


@pytest.fixture
def mock_pinecone_client(mock_pinecone_index):
    """Mock Pinecone client."""
    with patch("modules.providers.vector.pinecone.Pinecone") as mock_class:
        mock_client = MagicMock()
        mock_client.Index = MagicMock(return_value=mock_pinecone_index)
        mock_class.return_value = mock_client
        yield mock_client


# ============================================================================
# Milvus Fixtures
# ============================================================================

@pytest.fixture
def mock_milvus_connections():
    """Mock Milvus connections."""
    with patch("modules.providers.vector.milvus.connections") as mock_conn:
        mock_conn.connect = MagicMock()
        mock_conn.disconnect = MagicMock()
        yield mock_conn


@pytest.fixture
def mock_milvus_collection():
    """Mock Milvus Collection."""
    collection = MagicMock()

    # Mock insert
    collection.insert = MagicMock(return_value=MagicMock(primary_keys=["id_1"]))

    # Mock search
    mock_hit = MagicMock()
    mock_hit.id = "doc_1"
    mock_hit.distance = 0.05
    mock_hit.entity.get = MagicMock(side_effect=lambda k: {"content": "test", "metadata": "{}"}.get(k))
    collection.search = MagicMock(return_value=[[mock_hit]])

    # Mock delete
    collection.delete = MagicMock()

    # Mock load/release
    collection.load = MagicMock()
    collection.release = MagicMock()

    # Mock num_entities
    collection.num_entities = 100

    # Mock partition methods
    collection.has_partition = MagicMock(return_value=True)
    collection.create_partition = MagicMock()

    return collection


@pytest.fixture
def mock_milvus_utility():
    """Mock Milvus utility module."""
    with patch("modules.providers.vector.milvus.utility") as mock_util:
        mock_util.has_collection = MagicMock(return_value=True)
        mock_util.list_collections = MagicMock(return_value=["test_collection"])
        yield mock_util


# ============================================================================
# Weaviate Fixtures
# ============================================================================

@pytest.fixture
def mock_weaviate_collection():
    """Mock Weaviate collection."""
    collection = MagicMock()

    # Mock data operations
    collection.data.insert = MagicMock(return_value="uuid_1")
    collection.data.insert_many = MagicMock(return_value=MagicMock(
        uuids=["uuid_1", "uuid_2"],
        errors={}
    ))
    collection.data.delete_by_id = MagicMock()

    # Mock query
    mock_object = MagicMock()
    mock_object.uuid = "uuid_1"
    mock_object.properties = {"content": "test content", "doc_id": "doc_1"}
    mock_object.metadata = MagicMock(distance=0.05)

    mock_response = MagicMock()
    mock_response.objects = [mock_object]
    collection.query.near_vector = MagicMock(return_value=mock_response)

    # Mock aggregate
    mock_aggregate = MagicMock()
    mock_aggregate.total_count = 100
    collection.aggregate.over_all = MagicMock(return_value=mock_aggregate)

    return collection


@pytest.fixture
def mock_weaviate_client(mock_weaviate_collection):
    """Mock Weaviate client."""
    with patch("modules.providers.vector.weaviate.weaviate") as mock_weaviate:
        mock_client = MagicMock()

        # Mock collections
        mock_client.collections.exists = MagicMock(return_value=True)
        mock_client.collections.get = MagicMock(return_value=mock_weaviate_collection)
        mock_client.collections.create = MagicMock(return_value=mock_weaviate_collection)
        mock_client.collections.delete = MagicMock()

        # Mock is_ready
        mock_client.is_ready = MagicMock(return_value=True)

        # Mock close
        mock_client.close = MagicMock()

        mock_weaviate.connect_to_local = MagicMock(return_value=mock_client)
        mock_weaviate.connect_to_weaviate_cloud = MagicMock(return_value=mock_client)

        yield mock_client


# ============================================================================
# Shared Fixtures
# ============================================================================

@pytest.fixture
def sample_documents():
    """Sample documents for testing."""
    return [
        {
            "id": "doc_1",
            "content": "The quick brown fox jumps over the lazy dog.",
            "metadata": {"source": "test", "category": "animals"}
        },
        {
            "id": "doc_2",
            "content": "Machine learning is a subset of artificial intelligence.",
            "metadata": {"source": "test", "category": "tech"}
        },
        {
            "id": "doc_3",
            "content": "Python is a popular programming language.",
            "metadata": {"source": "test", "category": "tech"}
        }
    ]


@pytest.fixture
def sample_embeddings():
    """Sample embeddings (dimension 1536) for testing."""
    import random
    return [[random.random() for _ in range(1536)] for _ in range(3)]


@pytest.fixture
def mock_embedding_service():
    """Mock embedding service."""
    with patch("modules.providers.vector.base.EmbeddingService") as mock_service:
        mock_instance = MagicMock()
        mock_instance.embed_text = MagicMock(return_value=[0.1] * 1536)
        mock_instance.embed_texts = MagicMock(return_value=[[0.1] * 1536, [0.2] * 1536])
        mock_service.return_value = mock_instance
        yield mock_instance
