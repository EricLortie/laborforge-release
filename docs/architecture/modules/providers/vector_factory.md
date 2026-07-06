# Vector Provider Factory

## Overview

The Vector Provider Factory module provides a centralized factory for creating and managing vector database provider instances in the LaborForge system. This module enables dynamic instantiation of different vector database providers (ChromaDB, Qdrant, PGVector) with proper configuration validation and error handling.

## Key Features

- **Dynamic Provider Creation**: Create vector provider instances at runtime
- **Configuration Validation**: Validate connection configurations before instantiation
- **Provider Abstraction**: Unified interface for different vector database providers
- **Error Handling**: Comprehensive error handling for provider creation
- **Ecosystem Support**: Multi-tenant support with ecosystem-specific configurations
- **Extensibility**: Easy addition of new vector database providers

## Core Classes

### VectorProviderFactory

Factory class for creating vector database provider instances.

#### Static Methods

##### `get_provider(provider_name: str, ecosystem_id: int, connection_config: Dict[str, Any]) -> BaseVectorProvider`
Get a vector provider instance.

**Parameters:**
- `provider_name` (str): Name of the vector provider ("chroma", "qdrant", "pgvector")
- `ecosystem_id` (int): Ecosystem identifier for multi-tenant support
- `connection_config` (Dict[str, Any]): Provider-specific connection configuration

**Returns:**
- `BaseVectorProvider`: Vector provider instance

**Example:**
```python
from modules.providers.vector_factory import VectorProviderFactory

# Get ChromaDB provider
chroma_provider = VectorProviderFactory.get_provider(
    provider_name="chroma",
    ecosystem_id=1,
    connection_config={
        "persist_directory": "/data/vector_db/chroma"
    }
)

# Get Qdrant provider
qdrant_provider = VectorProviderFactory.get_provider(
    provider_name="qdrant",
    ecosystem_id=1,
    connection_config={
        "host": "localhost",
        "port": 6333,
        "api_key": "your-api-key"
    }
)

# Get PGVector provider
pgvector_provider = VectorProviderFactory.get_provider(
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

**Supported Providers:**
- `chroma`: ChromaDB vector database
- `qdrant`: Qdrant vector database
- `pgvector`: PostgreSQL with pgvector extension

**Not Yet Implemented:**
- `pinecone`: Pinecone vector database
- `weaviate`: Weaviate vector database
- `milvus`: Milvus vector database

##### `validate_connection_config(provider_name: str, connection_config: Dict[str, Any]) -> bool`
Validate connection configuration for a provider.

**Parameters:**
- `provider_name` (str): Name of the vector provider
- `connection_config` (Dict[str, Any]): Connection configuration to validate

**Returns:**
- `bool`: True if configuration is valid, False otherwise

**Example:**
```python
# Validate ChromaDB configuration
chroma_config = {
    "persist_directory": "/data/vector_db"
}
is_valid = VectorProviderFactory.validate_connection_config("chroma", chroma_config)

# Validate Qdrant configuration
qdrant_config = {
    "host": "localhost",
    "port": 6333
}
is_valid = VectorProviderFactory.validate_connection_config("qdrant", qdrant_config)
```

**Configuration Requirements:**

**ChromaDB:**
- `persist_directory` (str): Directory for persistent storage

**Qdrant:**
- `host` (str): Qdrant server host
- `port` (int): Qdrant server port
- `api_key` (str, optional): API key for authentication

**PGVector:**
- `host` (str): PostgreSQL server host
- `port` (int): PostgreSQL server port
- `database` (str): Database name
- `user` (str): Database username
- `password` (str): Database password

## Provider Implementations

### ChromaDB Provider
```python
# ChromaDB configuration
chroma_config = {
    "persist_directory": "/data/vector_db/chroma/ecosystem_1",
    "settings": {
        "anonymized_telemetry": False,
        "allow_reset": True
    }
}

provider = VectorProviderFactory.get_provider("chroma", 1, chroma_config)
```

**Features:**
- Local file-based storage
- Persistent collections
- No external dependencies
- Easy setup and configuration

### Qdrant Provider
```python
# Qdrant configuration
qdrant_config = {
    "host": "localhost",
    "port": 6333,
    "api_key": "your-api-key",
    "timeout": 60
}

provider = VectorProviderFactory.get_provider("qdrant", 1, qdrant_config)
```

**Features:**
- High-performance vector search
- REST API interface
- Advanced filtering capabilities
- Scalable architecture

### PGVector Provider
```python
# PGVector configuration
pgvector_config = {
    "host": "localhost",
    "port": 5432,
    "database": "app_db",
    "user": "postgres",
    "password": "password"
}

provider = VectorProviderFactory.get_provider("pgvector", 1, pgvector_config)
```

**Features:**
- PostgreSQL integration
- ACID compliance
- SQL-based queries
- Existing database infrastructure

## Usage Examples

### Basic Provider Creation
```python
from modules.providers.vector_factory import VectorProviderFactory

# Create different providers
providers = {}

# ChromaDB for local development
providers["chroma"] = VectorProviderFactory.get_provider(
    "chroma",
    ecosystem_id=1,
    connection_config={"persist_directory": "/data/chroma"}
)

# Qdrant for production
providers["qdrant"] = VectorProviderFactory.get_provider(
    "qdrant",
    ecosystem_id=1,
    connection_config={
        "host": "qdrant.example.com",
        "port": 6333,
        "api_key": "prod-api-key"
    }
)
```

### Ecosystem-Specific Providers
```python
def get_ecosystem_vector_provider(ecosystem_id: int, provider_name: str):
    """Get vector provider for specific ecosystem."""
    # Get ecosystem-specific configuration
    config = get_ecosystem_vector_config(ecosystem_id)
    
    # Create provider instance
    return VectorProviderFactory.get_provider(provider_name, ecosystem_id, config)

# Usage
provider_1 = get_ecosystem_vector_provider(1, "chroma")
provider_2 = get_ecosystem_vector_provider(2, "qdrant")
```

### Provider Selection Based on Environment
```python
def get_vector_provider_for_environment(ecosystem_id: int):
    """Select appropriate vector provider based on environment."""
    environment = os.getenv("ENVIRONMENT", "development")
    
    if environment == "development":
        return VectorProviderFactory.get_provider(
            "chroma",
            ecosystem_id,
            {"persist_directory": f"/data/chroma/ecosystem_{ecosystem_id}"}
        )
    elif environment == "production":
        return VectorProviderFactory.get_provider(
            "qdrant",
            ecosystem_id,
            {
                "host": os.getenv("QDRANT_HOST", "qdrant.example.com"),
                "port": int(os.getenv("QDRANT_PORT", "6333")),
                "api_key": os.getenv("QDRANT_API_KEY")
            }
        )
    else:
        raise ValueError(f"Unknown environment: {environment}")
```

### Error Handling
```python
try:
    provider = VectorProviderFactory.get_provider(
        "chroma",
        ecosystem_id=1,
        connection_config={"persist_directory": "/data/chroma"}
    )
    print("Provider created successfully")
except ValueError as e:
    print(f"Configuration error: {e}")
except NotImplementedError as e:
    print(f"Provider not implemented: {e}")
except Exception as e:
    print(f"Unexpected error: {e}")
```

## Configuration Management

### Environment-Based Configuration
```python
def get_vector_config_from_env(provider_name: str) -> Dict[str, Any]:
    """Get vector provider configuration from environment variables."""
    if provider_name == "chroma":
        return {
            "persist_directory": os.getenv("CHROMA_PERSIST_DIR", "/data/chroma")
        }
    elif provider_name == "qdrant":
        return {
            "host": os.getenv("QDRANT_HOST", "localhost"),
            "port": int(os.getenv("QDRANT_PORT", "6333")),
            "api_key": os.getenv("QDRANT_API_KEY")
        }
    elif provider_name == "pgvector":
        return {
            "host": os.getenv("PGVECTOR_HOST", "localhost"),
            "port": int(os.getenv("PGVECTOR_PORT", "5432")),
            "database": os.getenv("PGVECTOR_DATABASE", "app_db"),
            "user": os.getenv("PGVECTOR_USER", "postgres"),
            "password": os.getenv("PGVECTOR_PASSWORD", "password")
        }
    else:
        raise ValueError(f"Unknown provider: {provider_name}")
```

### Configuration Validation
```python
def validate_all_provider_configs():
    """Validate configurations for all supported providers."""
    providers = ["chroma", "qdrant", "pgvector"]
    
    for provider_name in providers:
        try:
            config = get_vector_config_from_env(provider_name)
            is_valid = VectorProviderFactory.validate_connection_config(provider_name, config)
            print(f"{provider_name}: {'✓' if is_valid else '✗'}")
        except Exception as e:
            print(f"{provider_name}: ✗ ({e})")
```

## Error Handling

### Provider Not Found
```python
try:
    provider = VectorProviderFactory.get_provider("unknown_provider", 1, {})
except ValueError as e:
    print(f"Provider not found: {e}")
```

### Configuration Validation Errors
```python
try:
    provider = VectorProviderFactory.get_provider(
        "qdrant",
        ecosystem_id=1,
        connection_config={"invalid": "config"}
    )
except ValueError as e:
    print(f"Configuration error: {e}")
```

### Provider Not Implemented
```python
try:
    provider = VectorProviderFactory.get_provider("pinecone", 1, {})
except NotImplementedError as e:
    print(f"Provider not implemented: {e}")
```

## Integration with LaborForge

### Settings Integration
```python
def get_vector_provider_from_settings(ecosystem_id: int):
    """Get vector provider from LaborForge settings."""
    settings = get_ecosystem_settings(ecosystem_id)
    vector_config = settings.get("vector_database", {})
    
    provider_name = vector_config.get("provider", "chroma")
    connection_config = vector_config.get("connection", {})
    
    return VectorProviderFactory.get_provider(provider_name, ecosystem_id, connection_config)
```

### API Integration
```python
# In API endpoints
@app.post("/api/vector/collections")
def create_collection(collection_data: dict, ecosystem_id: int = Depends(get_ecosystem_id)):
    """Create a new vector collection."""
    provider = VectorProviderFactory.get_provider(
        provider_name=collection_data["provider"],
        ecosystem_id=ecosystem_id,
        connection_config=collection_data["connection_config"]
    )
    
    success = provider.create_collection(
        collection_name=collection_data["name"],
        embedding_dimension=collection_data["embedding_dimension"],
        distance_metric=collection_data.get("distance_metric", "cosine")
    )
    
    return {"success": success}
```

## Security Considerations

### Configuration Security
- **Credential Management**: Store sensitive credentials securely
- **Environment Variables**: Use environment variables for sensitive data
- **Access Control**: Restrict access to vector provider configurations

### Data Isolation
- **Ecosystem Separation**: Ensure proper data isolation between ecosystems
- **Collection Naming**: Use ecosystem-specific collection naming
- **Access Permissions**: Implement proper access control for collections

## Performance Considerations

### Provider Selection
- **ChromaDB**: Good for development and small-scale applications
- **Qdrant**: High-performance for production applications
- **PGVector**: Good for applications already using PostgreSQL

### Optimization
- **Connection Pooling**: Reuse connections when possible
- **Batch Operations**: Use batch operations for multiple documents
- **Caching**: Cache provider instances to avoid repeated creation

## Dependencies

- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `os`: Operating system interface
- `modules.providers.vector.base.BaseVectorProvider`: Base vector provider class
