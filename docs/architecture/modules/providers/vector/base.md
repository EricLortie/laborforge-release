# Base Vector Provider

## Overview

The Base Vector Provider module defines the abstract interface that all vector database providers must implement in the LaborForge system. This module provides a standardized interface for vector operations including collection management, document storage, similarity search, and metadata handling across different vector database implementations.

## Key Features

- **Abstract Interface**: Defines the contract for all vector database providers
- **Standardized Operations**: Common interface for vector operations across providers
- **Ecosystem Support**: Multi-tenant support with ecosystem-specific collections
- **Similarity Scoring**: Unified similarity score calculation across distance metrics
- **Error Handling**: Comprehensive error handling and logging
- **Connection Management**: Standardized connection and client management

## Core Classes

### BaseVectorProvider

Abstract base class for all vector database providers.

#### Initialization

```python
def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
```

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier for multi-tenant support
- `connection_config` (Dict[str, Any]): Provider-specific connection configuration

**Example:**
```python
from modules.providers.vector.base import BaseVectorProvider

# Provider implementations inherit from BaseVectorProvider
class MyVectorProvider(BaseVectorProvider):
    def _initialize_client(self):
        # Implementation specific to provider
        pass
```

#### Abstract Methods

##### `_initialize_client()`
Initialize the vector database client.

**Implementation Requirements:**
- Set up connection to vector database
- Configure client with connection parameters
- Handle connection errors gracefully
- Log initialization status

**Example:**
```python
def _initialize_client(self):
    """Initialize vector database client."""
    try:
        self.client = VectorDBClient(
            host=self.connection_config["host"],
            port=self.connection_config["port"],
            api_key=self.connection_config["api_key"]
        )
        logger.info(f"Initialized vector client for ecosystem {self.ecosystem_id}")
    except Exception as e:
        logger.error(f"Failed to initialize vector client: {e}")
        raise
```

##### `create_collection(collection_name: str, embedding_dimension: int, distance_metric: str = "cosine") -> bool`
Create a new vector collection.

**Parameters:**
- `collection_name` (str): Name of the collection to create
- `embedding_dimension` (int): Dimension of embedding vectors
- `distance_metric` (str): Distance metric for similarity calculations (default: "cosine")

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
- `cosine`: Cosine similarity
- `euclidean`: Euclidean distance
- `manhattan`: Manhattan distance
- `dot`: Dot product similarity

##### `delete_collection(collection_name: str) -> bool`
Delete a vector collection.

**Parameters:**
- `collection_name` (str): Name of the collection to delete

**Returns:**
- `bool`: True if collection deleted successfully, False otherwise

**Example:**
```python
# Delete a collection
success = provider.delete_collection("old_documents")
```

##### `add_documents(collection_name: str, documents: List[Dict[str, Any]]) -> List[str]`
Add documents to a collection.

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

##### `search(collection_name: str, query: str, top_k: int = 5, filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]`
Search for similar documents.

**Parameters:**
- `collection_name` (str): Name of the collection to search
- `query` (str): Query text (will be embedded)
- `top_k` (int): Number of results to return (default: 5)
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

**Result Format:**
```python
[
    {
        "id": "doc_1",
        "content": "Document content",
        "metadata": {...},
        "score": 0.95,  # Similarity score (0.0 to 1.0)
        "distance": 0.05  # Raw distance score
    }
]
```

##### `delete_documents(collection_name: str, document_ids: List[str]) -> bool`
Delete documents from a collection.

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

##### `get_collection_stats(collection_name: str) -> Dict[str, Any]`
Get collection statistics.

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
print(f"Collection size: {stats['size_bytes']}")
```

**Statistics Format:**
```python
{
    "document_count": 1000,
    "vector_dimension": 768,
    "size_bytes": 1024000,
    "created_at": "2024-01-01T10:00:00Z",
    "last_updated": "2024-01-01T12:00:00Z"
}
```

#### Utility Methods

##### `calculate_similarity_score(distance: float, distance_metric: str = "cosine") -> float`
Convert distance score to similarity score.

**Parameters:**
- `distance` (float): Raw distance score from vector database
- `distance_metric` (str): Distance metric used (default: "cosine")

**Returns:**
- `float`: Similarity score between 0.0 and 1.0

**Example:**
```python
# Convert distance to similarity
similarity = provider.calculate_similarity_score(0.2, "cosine")
print(f"Similarity: {similarity}")  # 0.9 (high similarity)
```

**Distance Metric Conversions:**
- **Cosine**: `similarity = 1 - (distance / 2)`
- **Euclidean**: `similarity = 1 / (1 + distance)`
- **Manhattan**: `similarity = 1 / (1 + distance)`
- **Dot**: `similarity = max(0, distance)`

## Usage Examples

### Basic Vector Operations
```python
from modules.providers.vector.base import BaseVectorProvider

# Provider implementations inherit from BaseVectorProvider
class MyVectorProvider(BaseVectorProvider):
    def _initialize_client(self):
        # Initialize your vector database client
        pass
    
    def create_collection(self, collection_name, embedding_dimension, distance_metric="cosine"):
        # Implement collection creation
        pass
    
    # ... implement other abstract methods

# Usage
provider = MyVectorProvider(
    ecosystem_id=1,
    connection_config={"host": "localhost", "port": 8080}
)

# Create collection
provider.create_collection("documents", 768, "cosine")

# Add documents
documents = [
    {
        "id": "doc_1",
        "content": "Sample document",
        "embedding": [0.1, 0.2, 0.3],
        "metadata": {"title": "Sample"}
    }
]
provider.add_documents("documents", documents)

# Search documents
results = provider.search("documents", "sample text", top_k=5)
```

### Multi-Ecosystem Support
```python
# Different ecosystems can have separate collections
provider_1 = MyVectorProvider(ecosystem_id=1, connection_config=config)
provider_2 = MyVectorProvider(ecosystem_id=2, connection_config=config)

# Each ecosystem has its own collections
provider_1.create_collection("ecosystem_1_docs", 768)
provider_2.create_collection("ecosystem_2_docs", 768)
```

### Error Handling
```python
try:
    provider = MyVectorProvider(ecosystem_id=1, connection_config=config)
    success = provider.create_collection("documents", 768)
    if not success:
        print("Failed to create collection")
except Exception as e:
    print(f"Provider initialization failed: {e}")
```

## Integration with LaborForge

### Provider Registration
```python
from modules.providers.vector_factory import VectorProviderFactory

# Get provider instance
provider = VectorProviderFactory.get_provider(
    provider_name="chroma",
    ecosystem_id=1,
    connection_config={
        "persist_directory": "/data/vector_db"
    }
)
```

### Ecosystem Integration
```python
# Vector providers are ecosystem-aware
def get_ecosystem_provider(ecosystem_id: int, provider_name: str):
    """Get vector provider for specific ecosystem."""
    config = get_ecosystem_vector_config(ecosystem_id)
    return VectorProviderFactory.get_provider(provider_name, ecosystem_id, config)
```

## Security Considerations

### Data Isolation
- **Ecosystem Separation**: Each ecosystem has isolated collections
- **Access Control**: Implement proper access controls for collections
- **Data Encryption**: Encrypt sensitive data in vector databases

### Connection Security
- **API Key Management**: Secure storage of API keys and credentials
- **Network Security**: Use secure connections (HTTPS, TLS)
- **Authentication**: Implement proper authentication mechanisms

## Performance Considerations

### Optimization
- **Batch Operations**: Use batch operations for multiple documents
- **Connection Pooling**: Reuse connections for better performance
- **Caching**: Cache frequently accessed collections and documents

### Scalability
- **Collection Management**: Organize collections for optimal performance
- **Indexing**: Ensure proper indexing for search operations
- **Resource Management**: Monitor and manage resource usage

## Dependencies

- `abc.ABC`: Abstract base class functionality
- `abc.abstractmethod`: Abstract method decorator
- `typing`: Type hints and annotations
- `numpy`: Numerical operations for vector calculations
- `logging`: Logging functionality
- `os`: Operating system interface
