# Vector Database API Module

## Overview

The `modules/api/vector_db.py` module provides comprehensive vector database management functionality for the LaborForge platform. It handles vector provider configuration, collection management, document processing, vector search, and ecosystem-specific vector operations with full access control and provider abstraction.

## Purpose

This module handles:
- Vector provider configuration and management
- Vector collection creation and management
- Document upload and vectorization
- Vector search and similarity queries
- Provider-specific operations and settings
- Ecosystem isolation and access control

## Key Components

### 1. API Router Configuration

```python
router = APIRouter(prefix="/vector-db", tags=["vector-db"])
```

**Base URL**: `/vector-db`
**Tags**: `["vector-db"]`

### 2. Data Models

#### **VectorProviderConfig Model**
```python
class VectorProviderConfig(BaseModel):
    provider_name: str
    connection_config: Dict[str, Any]
    embedding_model: str = None
    chunk_size: int = 1000
    chunk_overlap: int = 200
    is_default: bool = False
    is_public: bool = False
```

#### **VectorSearchRequest Model**
```python
class VectorSearchRequest(BaseModel):
    query: str
    collection_name: Optional[str] = None
    top_k: int = 5
    similarity_threshold: float = 0.7
    filters: Optional[Dict[str, Any]] = None
    agent_id: Optional[int] = None
```

#### **VectorSearchResponse Model**
```python
class VectorSearchResponse(BaseModel):
    results: List[Dict[str, Any]]
    total_results: int
    query_time: float
    collection_name: str
```

### 3. Core API Endpoints

#### **`GET /vector-db/providers/configured` - List Configured Providers**
**Purpose**: List all configured vector providers for the current ecosystem.

**Key Features**:
- **Ecosystem Scoping**: Providers are scoped to specific ecosystems
- **Provider Details**: Complete provider configuration information
- **Status Information**: Provider health and connection status
- **Access Control**: Ecosystem-based access control

**Implementation**:
```python
@router.get("/providers/configured")
async def list_configured_providers(
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)
):
    """List all configured vector providers for the current ecosystem."""
    # Check ecosystem access
    require_ecosystem_membership(current_user, ecosystem_id, db)
    
    # Get configured providers
    providers = db.query(EcosystemVectorProvider).filter(
        EcosystemVectorProvider.ecosystem_id == ecosystem_id
    ).all()
    
    return [
        {
            "id": provider.id,
            "provider_name": provider.provider_name,
            "is_default": provider.is_default,
            "is_public": provider.is_public,
            "is_active": provider.is_active,
            "created_at": provider.created_at.isoformat(),
            "updated_at": provider.updated_at.isoformat()
        }
        for provider in providers
    ]
```

#### **`POST /vector-db/providers` - Configure Provider**
**Purpose**: Configure a new vector provider for the ecosystem.

**Key Features**:
- **Provider Setup**: Configure connection settings and parameters
- **Model Configuration**: Set embedding models and chunking parameters
- **Default Provider**: Set as default provider for the ecosystem
- **Public Sharing**: Allow sharing with other ecosystems (Ecosystem 1 only)

**Implementation**:
```python
@router.post("/providers")
async def configure_provider(
    config: VectorProviderConfig,
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)
):
    """Configure a new vector provider for the ecosystem."""
    # Check ecosystem access
    require_ecosystem_membership(current_user, ecosystem_id, db)
    
    # Validate provider
    factory = VectorProviderFactory()
    if not factory.is_provider_supported(config.provider_name):
        raise HTTPException(status_code=400, detail="Unsupported provider")
    
    # Create provider configuration
    provider = EcosystemVectorProvider(
        ecosystem_id=ecosystem_id,
        provider_name=config.provider_name,
        connection_config=config.connection_config,
        embedding_model=config.embedding_model,
        chunk_size=config.chunk_size,
        chunk_overlap=config.chunk_overlap,
        is_default=config.is_default,
        is_public=config.is_public
    )
    
    db.add(provider)
    db.commit()
    
    return {"provider_id": provider.id, "status": "configured"}
```

#### **`PUT /vector-db/providers/{provider_id}/set-default` - Set Default Provider**
**Purpose**: Set a provider as the default for the ecosystem.

**Key Features**:
- **Default Management**: Set and unset default providers
- **Ecosystem Scoping**: Default providers are ecosystem-specific
- **Validation**: Ensure provider is active and accessible

#### **`PUT /vector-db/providers/{provider_id}/toggle-active` - Toggle Provider Status**
**Purpose**: Enable or disable a vector provider.

**Key Features**:
- **Status Management**: Enable/disable provider operations
- **Safety Checks**: Prevent disabling default providers
- **Access Control**: Ecosystem-based access control

#### **`PUT /vector-db/providers/{provider_id}/toggle-public` - Toggle Public Sharing**
**Purpose**: Toggle public sharing of a provider (Ecosystem 1 only).

**Key Features**:
- **Public Sharing**: Allow other ecosystems to use the provider
- **Admin Only**: Restricted to Ecosystem 1 (admin ecosystem)
- **Access Control**: Superuser privileges required

#### **`GET /vector-db/collections` - List Collections**
**Purpose**: List vector collections for the current ecosystem.

**Key Features**:
- **Ecosystem Scoping**: Collections are scoped to ecosystems
- **Provider Information**: Include provider details for each collection
- **Statistics**: Collection size and document counts
- **Access Control**: Ecosystem-based access control

**Implementation**:
```python
@router.get("/collections")
async def list_collections(
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)
):
    """List vector collections for the current ecosystem."""
    # Check ecosystem access
    require_ecosystem_membership(current_user, ecosystem_id, db)
    
    # Get collections
    collections = db.query(EcosystemVectorCollection).filter(
        EcosystemVectorCollection.ecosystem_id == ecosystem_id
    ).all()
    
    return [
        {
            "id": collection.id,
            "name": collection.name,
            "provider_name": collection.provider_name,
            "document_count": collection.document_count,
            "vector_count": collection.vector_count,
            "created_at": collection.created_at.isoformat(),
            "updated_at": collection.updated_at.isoformat()
        }
        for collection in collections
    ]
```

#### **`POST /vector-db/collections` - Create Collection**
**Purpose**: Create a new vector collection.

**Key Features**:
- **Collection Creation**: Create new vector collections
- **Provider Selection**: Choose provider for the collection
- **Ecosystem Scoping**: Collections are scoped to ecosystems
- **Validation**: Ensure provider is available and active

**Implementation**:
```python
@router.post("/collections")
async def create_collection(
    name: str,
    provider_id: int,
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)
):
    """Create a new vector collection."""
    # Check ecosystem access
    require_ecosystem_membership(current_user, ecosystem_id, db)
    
    # Get provider
    provider = db.query(EcosystemVectorProvider).filter(
        EcosystemVectorProvider.id == provider_id,
        EcosystemVectorProvider.ecosystem_id == ecosystem_id
    ).first()
    
    if not provider:
        raise HTTPException(status_code=404, detail="Provider not found")
    
    # Create collection
    collection = EcosystemVectorCollection(
        ecosystem_id=ecosystem_id,
        name=name,
        provider_name=provider.provider_name,
        provider_config=provider.connection_config
    )
    
    db.add(collection)
    db.commit()
    
    return {"collection_id": collection.id, "status": "created"}
```

#### **`POST /vector-db/collections/{collection_id}/refresh-statistics` - Refresh Collection Statistics**
**Purpose**: Refresh collection statistics and metadata.

**Key Features**:
- **Statistics Update**: Update document and vector counts
- **Metadata Refresh**: Refresh collection metadata
- **Provider Integration**: Use provider-specific statistics

#### **`POST /vector-db/documents/upload` - Upload Documents**
**Purpose**: Upload and process documents for vectorization.

**Key Features**:
- **File Upload**: Support for multiple file formats
- **Automatic Processing**: Automatic document processing and vectorization
- **Collection Assignment**: Assign documents to specific collections
- **Progress Tracking**: Track processing progress and status

**Implementation**:
```python
@router.post("/documents/upload")
async def upload_documents(
    files: List[UploadFile] = File(...),
    collection_id: int = Form(...),
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)
):
    """Upload and process documents for vectorization."""
    # Check ecosystem access
    require_ecosystem_membership(current_user, ecosystem_id, db)
    
    # Get collection
    collection = db.query(EcosystemVectorCollection).filter(
        EcosystemVectorCollection.id == collection_id,
        EcosystemVectorCollection.ecosystem_id == ecosystem_id
    ).first()
    
    if not collection:
        raise HTTPException(status_code=404, detail="Collection not found")
    
    # Process files
    processor = DocumentProcessor()
    results = []
    
    for file in files:
        # Save file
        file_path = os.path.join(UPLOAD_DIR, file.filename)
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        # Process document
        result = processor.process_document(
            file_path=file_path,
            collection_name=collection.name,
            ecosystem_id=ecosystem_id
        )
        
        results.append({
            "filename": file.filename,
            "status": "processed",
            "document_id": result.document_id
        })
    
    return {"results": results, "status": "completed"}
```

#### **`POST /vector-db/search/multi-collection` - Multi-Collection Search**
**Purpose**: Search across multiple vector collections.

**Key Features**:
- **Multi-Collection**: Search across multiple collections simultaneously
- **Ecosystem Scoping**: Results are scoped to the current ecosystem
- **Agent Filtering**: Filter collections by agent access
- **Advanced Filtering**: Support for metadata filters

**Implementation**:
```python
@router.post("/search/multi-collection")
async def multi_collection_search(
    request: VectorSearchRequest,
    current_user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)
):
    """Search across multiple vector collections."""
    # Check ecosystem access
    require_ecosystem_membership(current_user, ecosystem_id, db)
    
    # Get collections to search
    query = db.query(EcosystemVectorCollection).filter(
        EcosystemVectorCollection.ecosystem_id == ecosystem_id
    )
    
    if request.collection_name:
        query = query.filter(EcosystemVectorCollection.name == request.collection_name)
    
    collections = query.all()
    
    if not collections:
        return {"results": [], "total_results": 0, "query_time": 0.0}
    
    # Perform search
    search_service = VectorSearchService()
    results = search_service.search_multi_collection(
        query=request.query,
        collections=[c.name for c in collections],
        top_k=request.top_k,
        similarity_threshold=request.similarity_threshold,
        filters=request.filters,
        ecosystem_id=ecosystem_id
    )
    
    return {
        "results": results.results,
        "total_results": results.total_results,
        "query_time": results.query_time,
        "collections_searched": [c.name for c in collections]
    }
```

#### **`GET /vector-db/processing/status` - Get Processing Status**
**Purpose**: Get the status of document processing and vectorization.

**Key Features**:
- **Processing Status**: Track document processing progress
- **Queue Information**: View processing queue status
- **Error Reporting**: Report processing errors and issues
- **Ecosystem Scoping**: Status is scoped to ecosystems

## Integration Patterns

### 1. Vector Provider Factory Integration
```python
from modules.providers.vector_factory import VectorProviderFactory

# Create provider
factory = VectorProviderFactory()
provider = factory.create_provider(provider_name, config)
```

### 2. Document Processor Integration
```python
from modules.document_processor import DocumentProcessor

# Process document
processor = DocumentProcessor()
result = processor.process_document(file_path, collection_name, ecosystem_id)
```

### 3. Vector Search Service Integration
```python
from modules.vector_search import VectorSearchService

# Perform search
search_service = VectorSearchService()
results = search_service.search_multi_collection(query, collections, top_k)
```

## Usage Examples

### 1. Configure Vector Provider
```python
import requests

# Configure ChromaDB provider
provider_config = {
    "provider_name": "chromadb",
    "connection_config": {
        "host": "localhost",
        "port": 8000,
        "collection_name": "documents"
    },
    "embedding_model": "text-embedding-3-small",
    "chunk_size": 1000,
    "chunk_overlap": 200,
    "is_default": True,
    "is_public": False
}

response = requests.post(
    "/vector-db/providers",
    json=provider_config,
    headers={"Authorization": "Bearer token"}
)
```

### 2. Create Vector Collection
```python
# Create a new collection
collection_data = {
    "name": "research_documents",
    "provider_id": 1
}

response = requests.post(
    "/vector-db/collections",
    json=collection_data,
    headers={"Authorization": "Bearer token"}
)
```

### 3. Upload Documents
```python
# Upload documents for vectorization
files = [
    ("files", open("document1.pdf", "rb")),
    ("files", open("document2.txt", "rb"))
]

response = requests.post(
    "/vector-db/documents/upload",
    files=files,
    data={"collection_id": 1},
    headers={"Authorization": "Bearer token"}
)
```

### 4. Search Vectors
```python
# Search across collections
search_request = {
    "query": "machine learning algorithms",
    "collection_name": "research_documents",
    "top_k": 10,
    "similarity_threshold": 0.7,
    "filters": {"category": "research"}
}

response = requests.post(
    "/vector-db/search/multi-collection",
    json=search_request,
    headers={"Authorization": "Bearer token"}
)

results = response.json()
print(f"Found {results['total_results']} results")
```

## Configuration

### Supported Providers
- **ChromaDB**: Local ChromaDB instance
- **Qdrant**: Qdrant vector database
- **Milvus**: Milvus vector database
- **Pinecone**: Pinecone cloud service
- **Weaviate**: Weaviate vector database

### Provider Settings
- **Connection Config**: Provider-specific connection parameters
- **Embedding Model**: Model for generating embeddings
- **Chunk Size**: Size of text chunks for vectorization
- **Chunk Overlap**: Overlap between chunks
- **Default Provider**: Primary provider for the ecosystem
- **Public Sharing**: Allow sharing with other ecosystems

## Dependencies

- `modules.providers.vector_factory`: Vector provider factory
- `modules.document_processor`: Document processing service
- `modules.vector_search`: Vector search service
- `modules.api.auth`: Authentication and authorization
- `modules.models`: Database models
- `fastapi`: Web framework
- `pydantic`: Data validation

## Error Handling

The module implements comprehensive error handling for:
- **Provider Configuration**: Invalid provider settings, connection errors
- **Collection Management**: Collection not found, duplicate names
- **Document Processing**: File format errors, processing failures
- **Vector Search**: Search errors, provider unavailability
- **Access Control**: Ecosystem membership validation

## Performance Considerations

- **Provider Abstraction**: Efficient provider switching and management
- **Batch Processing**: Efficient document batch processing
- **Search Optimization**: Optimized vector search across collections
- **Caching**: Provider and collection metadata caching
- **Async Operations**: Non-blocking document processing
