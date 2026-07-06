# ChromaDB Vector Provider

## Overview

The ChromaDB Vector Provider module implements integration with ChromaDB, a lightweight vector database designed for local deployment and development. This provider offers persistent storage, easy setup, and seamless integration with the LaborForge ecosystem for vector operations.

## Key Features

- **Local Storage**: File-based persistent storage for vector collections
- **Easy Setup**: Minimal configuration required for local development
- **Persistent Collections**: Collections persist across application restarts
- **Ecosystem Support**: Multi-tenant support with ecosystem-specific directories
- **Telemetry Control**: Configurable telemetry and reset options
- **No External Dependencies**: Self-contained vector database solution

## Implementation Details

### ChromaProvider Class

The ChromaDB provider implements the `BaseVectorProvider` interface for ChromaDB operations.

#### Initialization

```python
def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
    super().__init__(ecosystem_id, connection_config)
    self._initialize_client()
```

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier for multi-tenant support
- `connection_config` (Dict[str, Any]): ChromaDB connection configuration

**Configuration Options:**
- `persist_directory` (str): Directory for persistent storage
- `settings` (Dict[str, Any]): ChromaDB settings configuration

**Example:**
```python
from modules.providers.vector.chroma import ChromaProvider

# Initialize ChromaDB provider
provider = ChromaProvider(
    ecosystem_id=1,
    connection_config={
        "persist_directory": "/data/vector_db/chroma/ecosystem_1",
        "settings": {
            "anonymized_telemetry": False,
            "allow_reset": True
        }
    }
)
```

### Core Methods

#### `_initialize_client()`
Initialize ChromaDB client with persistent storage.

**Implementation:**
```python
def _initialize_client(self):
    """Initialize Chroma client."""
    try:
        persist_directory = self.connection_config.get(
            "persist_directory",
            f"/app/data/vector_db/chroma/ecosystem_{self.ecosystem_id}"
        )
        
        # Ensure directory exists
        os.makedirs(persist_directory, exist_ok=True)
        
        self.client = chromadb.PersistentClient(
            path=persist_directory,
            settings=Settings(
                anonymized_telemetry=False,
                allow_reset=True
            )
        )
        
        logger.info(f"Initialized Chroma client for ecosystem {self.ecosystem_id}")
    except Exception as e:
        logger.error(f"Failed to initialize Chroma client: {e}")
        raise
```

#### `create_collection(collection_name: str, embedding_dimension: int, distance_metric: str = "cosine") -> bool`
Create a new ChromaDB collection.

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
- `l2`: Euclidean distance
- `ip`: Inner product

#### `add_documents(collection_name: str, documents: List[Dict[str, Any]]) -> List[str]`
Add documents to a ChromaDB collection.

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
Search for similar documents in ChromaDB.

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

#### `delete_documents(collection_name: str, document_ids: List[str]) -> bool`
Delete documents from a ChromaDB collection.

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
Get collection statistics from ChromaDB.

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
```

## Usage Examples

### Basic Vector Operations
```python
from modules.providers.vector.chroma import ChromaProvider

# Initialize provider
provider = ChromaProvider(
    ecosystem_id=1,
    connection_config={
        "persist_directory": "/data/chroma/ecosystem_1"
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

### Multi-Ecosystem Support
```python
# Different ecosystems have separate ChromaDB instances
provider_1 = ChromaProvider(
    ecosystem_id=1,
    connection_config={"persist_directory": "/data/chroma/ecosystem_1"}
)

provider_2 = ChromaProvider(
    ecosystem_id=2,
    connection_config={"persist_directory": "/data/chroma/ecosystem_2"}
)

# Each ecosystem has isolated collections
provider_1.create_collection("ecosystem_1_docs", 768)
provider_2.create_collection("ecosystem_2_docs", 768)
```

### Collection Management
```python
# Create multiple collections
collections = ["documents", "images", "audio"]
for collection in collections:
    provider.create_collection(collection, 768, "cosine")

# Get statistics for all collections
for collection in collections:
    stats = provider.get_collection_stats(collection)
    print(f"{collection}: {stats['document_count']} documents")
```

### Error Handling
```python
try:
    provider = ChromaProvider(ecosystem_id=1, connection_config=config)
    success = provider.create_collection("documents", 768)
    if not success:
        print("Failed to create collection")
except Exception as e:
    print(f"ChromaDB error: {e}")
```

## Configuration

### Basic Configuration
```python
# Minimal configuration
config = {
    "persist_directory": "/data/chroma"
}

provider = ChromaProvider(ecosystem_id=1, connection_config=config)
```

### Advanced Configuration
```python
# Advanced configuration with custom settings
config = {
    "persist_directory": "/data/chroma/ecosystem_1",
    "settings": {
        "anonymized_telemetry": False,
        "allow_reset": True,
        "is_persistent": True
    }
}

provider = ChromaProvider(ecosystem_id=1, connection_config=config)
```

### Environment-Based Configuration
```python
import os

# Configuration from environment variables
config = {
    "persist_directory": os.getenv("CHROMA_PERSIST_DIR", "/data/chroma"),
    "settings": {
        "anonymized_telemetry": os.getenv("CHROMA_TELEMETRY", "false").lower() == "true",
        "allow_reset": os.getenv("CHROMA_ALLOW_RESET", "true").lower() == "true"
    }
}
```

## Integration with LaborForge

### Factory Integration
```python
from modules.providers.vector_factory import VectorProviderFactory

# Create ChromaDB provider through factory
provider = VectorProviderFactory.get_provider(
    provider_name="chroma",
    ecosystem_id=1,
    connection_config={
        "persist_directory": "/data/chroma/ecosystem_1"
    }
)
```

### Settings Integration
```python
def get_chroma_provider_from_settings(ecosystem_id: int):
    """Get ChromaDB provider from LaborForge settings."""
    settings = get_ecosystem_settings(ecosystem_id)
    vector_config = settings.get("vector_database", {})
    
    if vector_config.get("provider") == "chroma":
        return ChromaProvider(ecosystem_id, vector_config.get("connection", {}))
    else:
        raise ValueError("ChromaDB not configured for this ecosystem")
```

## Performance Considerations

### Storage Optimization
- **Directory Structure**: Organize collections in logical directory structures
- **File Management**: Monitor disk usage for persistent storage
- **Backup Strategy**: Implement regular backups of persistent data

### Query Performance
- **Collection Size**: Monitor collection sizes for optimal performance
- **Index Management**: ChromaDB handles indexing automatically
- **Memory Usage**: Consider memory usage for large collections

### Scalability
- **Local Limitations**: ChromaDB is designed for local/single-node deployment
- **Collection Limits**: Monitor number of collections and documents
- **Resource Monitoring**: Track CPU and memory usage

## Security Considerations

### Data Isolation
- **Ecosystem Separation**: Each ecosystem has separate persistent directories
- **Access Control**: Implement proper file system permissions
- **Data Encryption**: Consider encrypting sensitive data at rest

### Configuration Security
- **Directory Permissions**: Secure persistent directories
- **Path Validation**: Validate directory paths to prevent directory traversal
- **Backup Security**: Secure backup storage and access

## Limitations

### Current Limitations
1. **Local Only**: Designed for local deployment, not distributed
2. **Single Node**: No built-in clustering or replication
3. **Memory Usage**: All data loaded into memory
4. **Concurrent Access**: Limited concurrent access capabilities

### Workarounds
- **External Scaling**: Use external load balancers for multiple instances
- **Data Partitioning**: Partition data across multiple ChromaDB instances
- **Caching**: Implement application-level caching for frequently accessed data

## Dependencies

- `chromadb`: ChromaDB Python client
- `chromadb.config.Settings`: ChromaDB configuration settings
- `os`: Operating system interface for directory operations
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `modules.providers.vector.base.BaseVectorProvider`: Base vector provider class
