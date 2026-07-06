# PGVector Provider

## Overview

The PGVector Provider module implements integration with PostgreSQL using the pgvector extension, providing vector operations within an existing PostgreSQL database. This provider offers ACID compliance, SQL-based queries, and seamless integration with existing database infrastructure.

## Key Features

- **PostgreSQL Integration**: Native integration with PostgreSQL database
- **ACID Compliance**: Full ACID compliance for vector operations
- **SQL Queries**: Use SQL for complex queries and analytics
- **Existing Infrastructure**: Leverage existing PostgreSQL infrastructure
- **Ecosystem Support**: Multi-tenant support with ecosystem-specific tables
- **Data Consistency**: Ensure data consistency across vector and relational data

## Implementation Details

### PGVectorProvider Class

The PGVector provider implements the `BaseVectorProvider` interface for PostgreSQL with pgvector operations.

#### Initialization

```python
def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
    super().__init__(ecosystem_id, connection_config)
    self.connection = None
    self._initialize_client()
```

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier for multi-tenant support
- `connection_config` (Dict[str, Any]): PostgreSQL connection configuration

**Configuration Options:**
- `host` (str): PostgreSQL server host (default: "localhost")
- `port` (int): PostgreSQL server port (default: 5432)
- `database` (str): Database name (default: "app_db")
- `user` (str): Database username (default: "postgres")
- `password` (str): Database password (default: "postgres")

**Example:**
```python
from modules.providers.vector.pgvector import PGVectorProvider

# Initialize PGVector provider
provider = PGVectorProvider(
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 5432,
        "database": "app_db",
        "user": "postgres",
        "password": "password"
    }
)
```

### Core Methods

#### `_initialize_client()`
Initialize PostgreSQL connection with pgvector extension.

**Implementation:**
```python
def _initialize_client(self):
    """Initialize PostgreSQL connection with pgvector."""
    try:
        # Extract connection parameters
        host = self.connection_config.get("host", "localhost")
        port = self.connection_config.get("port", 5432)
        database = self.connection_config.get("database", "app_db")
        user = self.connection_config.get("user", "postgres")
        password = self.connection_config.get("password", "postgres")
        
        # Create connection
        self.connection = psycopg2.connect(
            host=host,
            port=port,
            database=database,
            user=user,
            password=password
        )
        
        # Enable pgvector extension
        with self.connection.cursor() as cursor:
            cursor.execute("CREATE EXTENSION IF NOT EXISTS vector")
            self.connection.commit()
        
        logger.info(f"Initialized PGVector connection for ecosystem {self.ecosystem_id}")
    except Exception as e:
        logger.error(f"Failed to initialize PGVector connection: {e}")
        raise
```

#### `create_collection(collection_name: str, embedding_dimension: int, distance_metric: str = "cosine") -> bool`
Create a new PostgreSQL table for vector storage.

**Parameters:**
- `collection_name` (str): Name of the collection (table) to create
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

**Table Structure:**
```sql
CREATE TABLE documents (
    id VARCHAR PRIMARY KEY,
    content TEXT,
    embedding VECTOR(768),
    metadata JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);

-- Create index for vector similarity search
CREATE INDEX ON documents USING ivfflat (embedding vector_cosine_ops);
```

#### `add_documents(collection_name: str, documents: List[Dict[str, Any]]) -> List[str]`
Add documents to a PostgreSQL table.

**Parameters:**
- `collection_name` (str): Name of the target table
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
Search for similar documents using PostgreSQL vector operations.

**Parameters:**
- `collection_name` (str): Name of the table to search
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

**SQL Query Example:**
```sql
SELECT 
    id,
    content,
    metadata,
    1 - (embedding <=> %s) as score
FROM documents
WHERE metadata->>'author' = %s
ORDER BY embedding <=> %s
LIMIT %s;
```

#### `delete_documents(collection_name: str, document_ids: List[str]) -> bool`
Delete documents from a PostgreSQL table.

**Parameters:**
- `collection_name` (str): Name of the table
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
Get collection statistics from PostgreSQL.

**Parameters:**
- `collection_name` (str): Name of the table

**Returns:**
- `Dict[str, Any]`: Collection statistics

**Example:**
```python
# Get collection statistics
stats = provider.get_collection_stats("documents")
print(f"Document count: {stats['document_count']}")
print(f"Table size: {stats['table_size']}")
print(f"Index size: {stats['index_size']}")
```

## Usage Examples

### Basic Vector Operations
```python
from modules.providers.vector.pgvector import PGVectorProvider

# Initialize provider
provider = PGVectorProvider(
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 5432,
        "database": "app_db",
        "user": "postgres",
        "password": "password"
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

### Advanced SQL Queries
```python
# Custom SQL queries for complex operations
def custom_vector_search(provider, collection_name, query_vector, filters=None):
    """Custom vector search with complex SQL."""
    with provider.connection.cursor(cursor_factory=RealDictCursor) as cursor:
        # Build dynamic WHERE clause
        where_clause = ""
        params = [query_vector]
        
        if filters:
            for key, value in filters.items():
                where_clause += f" AND metadata->>'{key}' = %s"
                params.append(value)
        
        query = f"""
        SELECT 
            id,
            content,
            metadata,
            1 - (embedding <=> %s) as score,
            embedding <=> %s as distance
        FROM {collection_name}
        WHERE 1=1 {where_clause}
        ORDER BY embedding <=> %s
        LIMIT 10
        """
        
        # Add query vector multiple times for the query
        params.extend([query_vector, query_vector])
        
        cursor.execute(query, params)
        results = cursor.fetchall()
        
        return [dict(row) for row in results]
```

### Multi-Ecosystem Support
```python
# Different ecosystems have separate PostgreSQL schemas
provider_1 = PGVectorProvider(
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 5432,
        "database": "app_db",
        "user": "postgres",
        "password": "password"
    }
)

provider_2 = PGVectorProvider(
    ecosystem_id=2,
    connection_config={
        "host": "localhost",
        "port": 5432,
        "database": "app_db",
        "user": "postgres",
        "password": "password"
    }
)

# Each ecosystem has isolated tables
provider_1.create_collection("ecosystem_1_documents", 768)
provider_2.create_collection("ecosystem_2_documents", 768)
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
    "port": 5432,
    "database": "app_db",
    "user": "postgres",
    "password": "password"
}

provider = PGVectorProvider(ecosystem_id=1, connection_config=config)
```

### Production Configuration
```python
# Production configuration with connection pooling
config = {
    "host": "postgres.example.com",
    "port": 5432,
    "database": "production_db",
    "user": "app_user",
    "password": "secure_password",
    "sslmode": "require"
}

provider = PGVectorProvider(ecosystem_id=1, connection_config=config)
```

### Environment-Based Configuration
```python
import os

# Configuration from environment variables
config = {
    "host": os.getenv("PGVECTOR_HOST", "localhost"),
    "port": int(os.getenv("PGVECTOR_PORT", "5432")),
    "database": os.getenv("PGVECTOR_DATABASE", "app_db"),
    "user": os.getenv("PGVECTOR_USER", "postgres"),
    "password": os.getenv("PGVECTOR_PASSWORD", "password")
}
```

## Integration with LaborForge

### Factory Integration
```python
from modules.providers.vector_factory import VectorProviderFactory

# Create PGVector provider through factory
provider = VectorProviderFactory.get_provider(
    provider_name="pgvector",
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 5432,
        "database": "app_db",
        "user": "postgres",
        "password": "password"
    }
)
```

### Database Integration
```python
def get_pgvector_provider_from_db_config(ecosystem_id: int):
    """Get PGVector provider from existing database configuration."""
    db_config = get_database_config(ecosystem_id)
    
    # Use existing database connection parameters
    vector_config = {
        "host": db_config["host"],
        "port": db_config["port"],
        "database": db_config["database"],
        "user": db_config["user"],
        "password": db_config["password"]
    }
    
    return PGVectorProvider(ecosystem_id, vector_config)
```

## Performance Considerations

### Database Optimization
- **Index Management**: Create appropriate indexes for vector operations
- **Connection Pooling**: Use connection pooling for better performance
- **Query Optimization**: Optimize SQL queries for vector operations
- **Memory Management**: Monitor memory usage for large vector operations

### Scalability
- **Horizontal Scaling**: Use read replicas for read-heavy workloads
- **Partitioning**: Consider table partitioning for large datasets
- **Resource Monitoring**: Monitor CPU, memory, and disk usage

### Vector Operations
- **Batch Operations**: Use batch operations for multiple documents
- **Index Types**: Choose appropriate index types (ivfflat, hnsw)
- **Distance Metrics**: Select optimal distance metrics for your use case

## Security Considerations

### Database Security
- **Connection Security**: Use SSL/TLS for database connections
- **Access Control**: Implement proper database user permissions
- **Data Encryption**: Encrypt sensitive data at rest and in transit

### Data Isolation
- **Schema Separation**: Use separate schemas for different ecosystems
- **Row-Level Security**: Implement row-level security for data isolation
- **Audit Logging**: Enable database audit logging

## Error Handling

### Connection Errors
```python
try:
    provider = PGVectorProvider(ecosystem_id=1, connection_config=config)
except Exception as e:
    print(f"Database connection failed: {e}")
```

### SQL Errors
```python
try:
    success = provider.create_collection("documents", 768)
    if not success:
        print("Failed to create collection")
except Exception as e:
    print(f"SQL error: {e}")
```

### Transaction Management
```python
try:
    with provider.connection.cursor() as cursor:
        # Perform multiple operations in a transaction
        cursor.execute("INSERT INTO documents ...")
        cursor.execute("UPDATE metadata ...")
        provider.connection.commit()
except Exception as e:
    provider.connection.rollback()
    print(f"Transaction failed: {e}")
```

## Dependencies

- `psycopg2`: PostgreSQL adapter for Python
- `psycopg2.extras.RealDictCursor`: Dictionary cursor for PostgreSQL
- `numpy`: Numerical operations for vector calculations
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `modules.providers.vector.base.BaseVectorProvider`: Base vector provider class
