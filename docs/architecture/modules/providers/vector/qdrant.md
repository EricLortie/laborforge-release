# Qdrant Vector Provider

## Overview

The Qdrant Vector Provider module implements integration with Qdrant, a high-performance vector database designed for production use. This provider offers advanced vector search capabilities, filtering, and scalability features for enterprise applications.

## Key Features

- **High Performance**: Optimized for fast vector similarity search
- **Advanced Filtering**: Complex metadata filtering capabilities
- **REST API**: HTTP-based API for easy integration
- **Scalability**: Designed for production-scale applications
- **Ecosystem Support**: Multi-tenant support with ecosystem-specific collections
- **Authentication**: API key-based authentication support

## Implementation Details

### QdrantProvider Class

The Qdrant provider implements the `BaseVectorProvider` interface for Qdrant operations.

#### Initialization

```python
def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
    super().__init__(ecosystem_id, connection_config)
    self.client = None
    self._initialize_client()
```

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier for multi-tenant support
- `connection_config` (Dict[str, Any]): Qdrant connection configuration

**Configuration Options:**
- `host` (str): Qdrant server host (default: "localhost")
- `port` (int): Qdrant server port (default: 6333)
- `api_key` (str, optional): API key for authentication
- `timeout` (int): Request timeout in seconds (default: 60)

**Example:**
```python
from modules.providers.vector.qdrant import QdrantProvider

# Initialize Qdrant provider
provider = QdrantProvider(
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 6333,
        "api_key": "your-api-key",
        "timeout": 60
    }
)
```

### Core Methods

#### `_initialize_client()`
Initialize Qdrant client with connection parameters.

**Implementation:**
```python
def _initialize_client(self):
    """Initialize Qdrant client."""
    try:
        host = self.connection_config.get("host", "localhost")
        port = self.connection_config.get("port", 6333)
        api_key = self.connection_config.get("api_key")
        
        self.client = QdrantClient(
            host=host,
            port=port,
            api_key=api_key,
            timeout=self.connection_config.get("timeout", 60)
        )
        
        logger.info(f"Initialized Qdrant client for ecosystem {self.ecosystem_id}")
    except Exception as e:
        logger.error(f"Failed to initialize Qdrant client: {e}")
        raise
```

#### `create_collection(collection_name: str, embedding_dimension: int, distance_metric: str = "cosine") -> bool`
Create a new Qdrant collection.

**Parameters:**
- `collection_name` (str): Name of the collection to create
- `embedding_dimension` (int): Dimension of embedding vectors
- `distance_metric` (str): Distance metric for similarity calculations

**Returns:**
- `bool`: True if collection created successfully, False otherwise

**Example:**
```python
# Create a new collection
success = provider.create_collection(
    collection_name="documents",
    embedding_dimension=768,
    distance_metric="cosine"
)
```

**Supported Distance Metrics:**
- `cosine`: Cosine similarity (default)
- `euclidean`: Euclidean distance
- `dot`: Dot product similarity

#### `add_documents(collection_name: str, documents: List[Dict[str, Any]]) -> List[str]`
Add documents to a Qdrant collection.

**Parameters:**
- `collection_name` (str): Name of the target collection
- `documents` (List[Dict[str, Any]]): List of documents to add

**Returns:**
- `List[str]`: List of document IDs that were added

**Document Format:**
```python
documents = [
    {
        "id": "doc_1",
        "content": "Document content text",
        "embedding": [0.1, 0.2, 0.3, ...],  # Vector embedding
        "metadata": {
            "title": "Document Title",
            "author": "Author Name",
            "created_at": "2024-01-01T10:00:00Z"
        }
    }
]
```

**Example:**
```python
# Add documents to collection
document_ids = provider.add_documents(
    collection_name="documents",
    documents=documents
)
print(f"Added {len(document_ids)} documents")
```

#### `search(collection_name: str, query: str, top_k: int = 5, filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]`
Search for similar documents in Qdrant.

**Parameters:**
- `collection_name` (str): Name of the collection to search
- `query` (str): Query text (will be embedded)
- `top_k` (int): Number of results to return
- `filters` (Optional[Dict[str, Any]]): Optional metadata filters

**Returns:**
- `List[Dict[str, Any]]`: List of similar documents with scores

**Example:**
```python
# Search for similar documents
results = provider.search(
    collection_name="documents",
    query="machine learning algorithms",
    top_k=10,
    filters={"author": "John Doe"}
)

for result in results:
    print(f"Score: {result['score']}")
    print(f"Content: {result['content']}")
    print(f"Metadata: {result['metadata']}")
```

**Advanced Filtering:**
```python
# Complex metadata filtering
filters = {
    "must": [
        {"key": "author", "match": {"value": "John Doe"}},
        {"key": "category", "match": {"value": "technology"}}
    ],
    "should": [
        {"key": "tags", "match": {"any": ["AI", "ML"]}}
    ]
}

results = provider.search("documents", "query", top_k=10, filters=filters)
```

#### `delete_documents(collection_name: str, document_ids: List[str]) -> bool`
Delete documents from a Qdrant collection.

**Parameters:**
- `collection_name` (str): Name of the collection
- `document_ids` (List[str]): List of document IDs to delete

**Returns:**
- `bool`: True if documents deleted successfully, False otherwise

**Example:**
```python
# Delete specific documents
success = provider.delete_documents(
    collection_name="documents",
    document_ids=["doc_1", "doc_2", "doc_3"]
)
```

#### `get_collection_stats(collection_name: str) -> Dict[str, Any]`
Get collection statistics from Qdrant.

**Parameters:**
- `collection_name` (str): Name of the collection

**Returns:**
- `Dict[str, Any]`: Collection statistics

**Example:**
```python
# Get collection statistics
stats = provider.get_collection_stats("documents")
print(f"Document count: {stats['document_count']}")
print(f"Vector dimension: {stats['vector_dimension']}")
print(f"Indexed vectors: {stats['indexed_vectors']}")
```

## Usage Examples

### Basic Vector Operations
```python
from modules.providers.vector.qdrant import QdrantProvider

# Initialize provider
provider = QdrantProvider(
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 6333,
        "api_key": "your-api-key"
    }
)

# Create collection
provider.create_collection("documents", 768, "cosine")

# Add documents
documents = [
    {
        "id": "doc_1",
        "content": "Machine learning is a subset of AI",
        "embedding": [0.1, 0.2, 0.3, ...],
        "metadata": {"title": "ML Introduction", "author": "John Doe"}
    },
    {
        "id": "doc_2",
        "content": "Deep learning uses neural networks",
        "embedding": [0.4, 0.5, 0.6, ...],
        "metadata": {"title": "Deep Learning", "author": "Jane Smith"}
    }
]

provider.add_documents("documents", documents)

# Search documents
results = provider.search("documents", "neural networks", top_k=5)
for result in results:
    print(f"Score: {result['score']}")
    print(f"Content: {result['content']}")
```

### Advanced Filtering
```python
# Simple metadata filtering
results = provider.search(
    collection_name="documents",
    query="machine learning",
    top_k=10,
    filters={"author": "John Doe"}
)

# Complex filtering with multiple conditions
complex_filters = {
    "must": [
        {"key": "author", "match": {"value": "John Doe"}},
        {"key": "category", "match": {"value": "technology"}}
    ],
    "should": [
        {"key": "tags", "match": {"any": ["AI", "ML", "Deep Learning"]}}
    ],
    "must_not": [
        {"key": "status", "match": {"value": "draft"}}
    ]
}

results = provider.search("documents", "query", top_k=10, filters=complex_filters)
```

### Multi-Ecosystem Support
```python
# Different ecosystems have separate Qdrant collections
provider_1 = QdrantProvider(
    ecosystem_id=1,
    connection_config={
        "host": "qdrant.example.com",
        "port": 6333,
        "api_key": "ecosystem_1_key"
    }
)

provider_2 = QdrantProvider(
    ecosystem_id=2,
    connection_config={
        "host": "qdrant.example.com",
        "port": 6333,
        "api_key": "ecosystem_2_key"
    }
)

# Each ecosystem has isolated collections
provider_1.create_collection("ecosystem_1_docs", 768)
provider_2.create_collection("ecosystem_2_docs", 768)
```

### Collection Management
```python
# Create multiple collections with different configurations
collections = [
    {"name": "documents", "dimension": 768, "metric": "cosine"},
    {"name": "images", "dimension": 512, "metric": "euclidean"},
    {"name": "audio", "dimension": 256, "metric": "dot"}
]

for collection in collections:
    provider.create_collection(
        collection["name"],
        collection["dimension"],
        collection["metric"]
    )

# Get statistics for all collections
for collection in collections:
    stats = provider.get_collection_stats(collection["name"])
    print(f"{collection['name']}: {stats['document_count']} documents")
```

## Configuration

### Basic Configuration
```python
# Minimal configuration
config = {
    "host": "localhost",
    "port": 6333
}

provider = QdrantProvider(ecosystem_id=1, connection_config=config)
```

### Production Configuration
```python
# Production configuration with authentication
config = {
    "host": "qdrant.example.com",
    "port": 6333,
    "api_key": "your-production-api-key",
    "timeout": 120
}

provider = QdrantProvider(ecosystem_id=1, connection_config=config)
```

### Environment-Based Configuration
```python
import os

# Configuration from environment variables
config = {
    "host": os.getenv("QDRANT_HOST", "localhost"),
    "port": int(os.getenv("QDRANT_PORT", "6333")),
    "api_key": os.getenv("QDRANT_API_KEY"),
    "timeout": int(os.getenv("QDRANT_TIMEOUT", "60"))
}
```

## Integration with LaborForge

### Factory Integration
```python
from modules.providers.vector_factory import VectorProviderFactory

# Create Qdrant provider through factory
provider = VectorProviderFactory.get_provider(
    provider_name="qdrant",
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 6333,
        "api_key": "your-api-key"
    }
)
```

### Settings Integration
```python
def get_qdrant_provider_from_settings(ecosystem_id: int):
    """Get Qdrant provider from LaborForge settings."""
    settings = get_ecosystem_settings(ecosystem_id)
    vector_config = settings.get("vector_database", {})
    
    if vector_config.get("provider") == "qdrant":
        return QdrantProvider(ecosystem_id, vector_config.get("connection", {}))
    else:
        raise ValueError("Qdrant not configured for this ecosystem")
```

## Performance Considerations

### Query Optimization
- **Index Management**: Qdrant handles indexing automatically
- **Collection Size**: Monitor collection sizes for optimal performance
- **Filter Complexity**: Simple filters perform better than complex ones
- **Batch Operations**: Use batch operations for multiple documents

### Scalability
- **Horizontal Scaling**: Qdrant supports horizontal scaling
- **Load Balancing**: Use load balancers for multiple Qdrant instances
- **Resource Monitoring**: Monitor CPU, memory, and disk usage

### Caching
- **Query Caching**: Implement application-level query caching
- **Connection Pooling**: Reuse connections for better performance
- **Result Caching**: Cache frequently accessed results

## Security Considerations

### Authentication
- **API Key Management**: Secure storage and rotation of API keys
- **Access Control**: Implement proper access control for collections
- **Network Security**: Use HTTPS for production deployments

### Data Security
- **Data Encryption**: Encrypt sensitive data in transit and at rest
- **Ecosystem Isolation**: Ensure proper data isolation between ecosystems
- **Audit Logging**: Implement comprehensive audit logging

## Error Handling

### Connection Errors
```python
try:
    provider = QdrantProvider(ecosystem_id=1, connection_config=config)
except Exception as e:
    print(f"Connection failed: {e}")
```

### API Errors
```python
try:
    success = provider.create_collection("documents", 768)
    if not success:
        print("Failed to create collection")
except Exception as e:
    print(f"API error: {e}")
```

### Authentication Errors
```python
try:
    provider = QdrantProvider(
        ecosystem_id=1,
        connection_config={"host": "localhost", "port": 6333, "api_key": "invalid"}
    )
except Exception as e:
    print(f"Authentication failed: {e}")
```

## Dependencies

- `qdrant_client.QdrantClient`: Qdrant Python client
- `qdrant_client.models`: Qdrant data models
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `modules.providers.vector.base.BaseVectorProvider`: Base vector provider class
