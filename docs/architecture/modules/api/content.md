# Content API Module

## Overview

The `modules/api/content.py` module provides comprehensive content management functionality for the LaborForge platform. It handles file uploads, content storage, vector processing, RAG (Retrieval-Augmented Generation) task management, and content lifecycle operations with full ecosystem isolation and multi-tenant support.

## Purpose

This module handles:
- Content upload and storage management
- Vector processing and RAG task creation
- Content listing with vector document details
- Content deletion with comprehensive cleanup
- RAG task status monitoring
- Vector processing status tracking
- Ecosystem-level and agent-level content management

## Key Components

### 1. API Router Configuration

#### **Router Setup**
```python
router = APIRouter(
    prefix="/content",
    tags=["content"],
)
```

**Base URL**: `/content`
**Tags**: `["content"]`

### 2. Data Models

#### **ContentItem Model**
**Purpose**: Response model for content listing with comprehensive vector processing information.

```python
class ContentItem(BaseModel):
    id: int
    agent_id: int | None  # Optional for ecosystem-level uploads
    ecosystem_id: int | None
    filename: str
    path: str
    uploaded_at: datetime
    
    # Vector processing fields
    vector_processing_status: str | None = None
    vector_document_id: int | None = None
    vector_collection_id: int | None = None
    vector_processed_at: str | None = None
    vector_processing_error: str | None = None
    
    # Enhanced vector document information
    vector_document_details: Dict[str, Any] | None = None
    
    # Allow reading directly from ORM attributes
    model_config = ConfigDict(from_attributes=True)
```

**Key Features**:
- **Vector Processing Status**: Tracks vector processing state
- **Vector Document Details**: Enhanced information about processed documents
- **Ecosystem Support**: Supports both agent-level and ecosystem-level content
- **Error Tracking**: Tracks vector processing errors

#### **ContentUploadResponse Model**
**Purpose**: Response model for content upload with RAG task information.

```python
class ContentUploadResponse(BaseModel):
    """Response model for content upload with RAG task information."""
    id: int
    agent_id: int | None = None  # Optional for ecosystem-level uploads
    ecosystem_id: int | None
    filename: str
    path: str
    uploaded_at: datetime
    vector_processing_status: str
    vector_processing_error: str | None = None
    rag_task_id: str | None = None
    message: str
    
    # Allow reading directly from ORM attributes
    model_config = ConfigDict(from_attributes=True)
```

**Key Features**:
- **RAG Task Integration**: Includes RAG task ID for tracking
- **Status Information**: Provides processing status and error information
- **User Feedback**: Includes descriptive message for user feedback

### 3. Core API Endpoints

#### **`GET /content` - List Content**
**Purpose**: List all content for the current ecosystem with enhanced vector document details.

**Implementation**:
```python
@router.get("", response_model=list[ContentItem])
def list_content(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(user, ecosystem_id)

    # List content for this ecosystem
    content_items = (db.query(ContentModel)
                     .filter(ContentModel.ecosystem_id == ecosystem_id)
                     .order_by(ContentModel.uploaded_at.desc())
                     .all())

    # Enhance with vector document details
    enhanced_content = []
    for content in content_items:
        content_dict = {
            "id": content.id,
            "agent_id": content.agent_id,
            "ecosystem_id": content.ecosystem_id,
            "filename": content.filename,
            "path": content.path,
            "uploaded_at": content.uploaded_at.isoformat() if content.uploaded_at else None,
            "vector_processing_status": content.vector_processing_status,
            "vector_document_id": content.vector_document_id,
            "vector_collection_id": content.vector_collection_id,
            "vector_processed_at": content.vector_processed_at.isoformat() if content.vector_processed_at else None,
            "vector_processing_error": content.vector_processing_error,
            "vector_document_details": None
        }

        # If content has been processed, fetch vector document details
        if content.vector_document_id and content.vector_processing_status == 'completed':
            try:
                from modules.models import EcosystemDocument, EcosystemVectorCollection

                # Get vector document details
                vector_doc = db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == content.vector_document_id
                ).first()

                if vector_doc:
                    # Get collection details
                    collection = db.query(EcosystemVectorCollection).filter(
                        EcosystemVectorCollection.id == content.vector_collection_id
                    ).first() if content.vector_collection_id else None

                    content_dict["vector_document_details"] = {
                        "chunk_count": vector_doc.chunk_count,
                        "total_tokens": vector_doc.total_tokens,
                        "embedding_model_used": vector_doc.embedding_model_used,
                        "processing_status": vector_doc.processing_status,
                        "collection_name": collection.collection_name if collection else None,
                        "embedding_dimension": collection.embedding_dimension if collection else None,
                        "file_size_bytes": vector_doc.file_size_bytes
                    }
            except Exception as e:
                logger.warning(f"Could not fetch vector details for content {content.id}: {e}")
                content_dict["vector_document_details"] = None

        enhanced_content.append(ContentItem(**content_dict))

    return enhanced_content
```

**Key Features**:
- **Ecosystem Isolation**: Only returns content for current ecosystem
- **Vector Document Details**: Enhances content with vector processing information
- **Error Handling**: Graceful handling of vector detail retrieval errors
- **Ordered Results**: Returns content ordered by upload date (newest first)
- **Comprehensive Information**: Includes chunk count, tokens, embedding model, etc.

#### **`POST /content` - Upload Content**
**Purpose**: Upload content with automatic vector processing task creation.

**Implementation**:
```python
@router.post(
    "",
    response_model=ContentUploadResponse,
    status_code=status.HTTP_200_OK,
)
async def upload_content(
    agent_id: Optional[int] = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user),
):
    require_ecosystem_membership(user, ecosystem_id)

    # Handle agent validation if agent_id is provided
    agent = None
    if agent_id:
        agent = db.query(Agent).filter(Agent.id == agent_id, Agent.ecosystem_id == ecosystem_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found in this ecosystem")

    # Use FileStorageService for storage
    from modules.services.file_storage_service import FileStorageService
    storage_service = FileStorageService(db, ecosystem_id)

    upload_result = await storage_service.upload_file(
        file_data=file.file,
        filename=file.filename,
        content_type=file.content_type,
        agent_id=agent_id,
        user_id=user.id
    )

    if not upload_result.get('success'):
        raise HTTPException(status_code=500, detail=f"File storage failed: {upload_result.get('error_message', 'Unknown error')}")

    # Create content record
    content = ContentModel(
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        filename=file.filename,
        path=upload_result['canonical_key'],
        uploaded_at=datetime.utcnow().isoformat(),
        vector_processing_status="pending"
    )

    db.add(content)
    db.commit()
    db.refresh(content)

    # Create background RAG task for vector processing
    try:
        from modules.services.rag_task_service import RAGTaskService
        rag_service = RAGTaskService(db, ecosystem_id)
        task = rag_service.create_document_processing_task(
            content_id=content.id,
            created_by_user_id=user.id,
            created_by_agent_id=agent_id,
            priority="normal"
        )

        content.vector_processing_status = "queued"
        content.vector_processing_error = None
        db.commit()

        return ContentUploadResponse(
            id=content.id,
            agent_id=content.agent_id,
            ecosystem_id=content.ecosystem_id,
            filename=content.filename,
            path=content.path,
            uploaded_at=content.uploaded_at,
            vector_processing_status="queued",
            vector_processing_error=None,
            rag_task_id=task.task_id,
            message="Content uploaded successfully. Vector processing has been queued."
        )

    except Exception as e:
        content.vector_processing_status = "failed"
        content.vector_processing_error = str(e)
        db.commit()

        return ContentUploadResponse(
            id=content.id,
            agent_id=content.agent_id,
            ecosystem_id=content.ecosystem_id,
            filename=content.filename,
            path=content.path,
            uploaded_at=content.uploaded_at,
            vector_processing_status="failed",
            vector_processing_error=str(e),
            rag_task_id=None,
            message="Content uploaded successfully, but vector processing task creation failed."
        )
```

**Key Features**:
- **Agent Validation**: Validates agent belongs to ecosystem
- **File Storage Integration**: Uses FileStorageService for storage
- **Automatic RAG Task Creation**: Creates vector processing task automatically
- **Error Handling**: Graceful handling of RAG task creation failures
- **Status Tracking**: Tracks vector processing status
- **Ecosystem Support**: Supports both agent-level and ecosystem-level uploads

#### **`DELETE /content/{content_id}` - Delete Content**
**Purpose**: Delete content with comprehensive cleanup of all related data.

**Implementation**:
```python
@router.delete(
    "/{content_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Content not found"}},
)
async def delete_content(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user),
):
    """Delete content and clean up all related data including RAG tasks, vector documents, and chunks."""
    require_ecosystem_membership(user, ecosystem_id)

    content = db.query(ContentModel).filter(
        ContentModel.id == content_id,
        ContentModel.ecosystem_id == ecosystem_id
    ).first()

    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    try:
        # 1. Clean up RAG tasks
        from modules.services.rag_task_service import RAGTaskService
        rag_service = RAGTaskService(db, ecosystem_id)
        rag_tasks = rag_service.get_rag_tasks(content_id=content_id)

        for task in rag_tasks:
            try:
                if task.status in ['scheduled', 'pending', 'processing']:
                    rag_service.cancel_task(task.task_id)
                db.delete(task)
            except Exception as e:
                logger.warning(f"Failed to clean up RAG task {task.task_id}: {e}")

        # 2. Clean up vector documents and chunks
        if content.vector_document_id:
            try:
                from modules.models import EcosystemDocument, EcosystemDocumentChunk, EcosystemVectorCollection

                # Delete all chunks first
                chunks = db.query(EcosystemDocumentChunk).filter(
                    EcosystemDocumentChunk.document_id == content.vector_document_id
                ).all()

                for chunk in chunks:
                    db.delete(chunk)

                # Delete the vector document
                vector_doc = db.query(EcosystemDocument).filter(
                    EcosystemDocument.id == content.vector_document_id
                ).first()

                if vector_doc:
                    collection_id = vector_doc.collection_id
                    remaining_docs = db.query(EcosystemDocument).filter(
                        EcosystemDocument.collection_id == collection_id
                    ).count()

                    db.delete(vector_doc)

                    # If collection is now empty, clean it up too
                    if remaining_docs <= 1:
                        collection = db.query(EcosystemVectorCollection).filter(
                            EcosystemVectorCollection.id == collection_id
                        ).first()

                        if collection:
                            db.delete(collection)

            except Exception as e:
                logger.warning(f"Failed to clean up vector data: {e}")

        # 3. Delete file from storage provider
        try:
            from modules.services.file_storage_service import FileStorageService
            storage_service = FileStorageService(db, ecosystem_id)
            await storage_service.delete_file_by_key(content.path)
        except Exception as e:
            logger.warning(f"Failed to delete file from storage: {e}")

        # 4. Delete the content record
        db.delete(content)
        db.commit()

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to delete content: {str(e)}")
```

**Key Features**:
- **Comprehensive Cleanup**: Cleans up RAG tasks, vector documents, chunks, and collections
- **Storage Cleanup**: Deletes files from storage provider
- **Transaction Safety**: Uses database transactions with rollback
- **Error Handling**: Graceful handling of cleanup failures
- **Collection Management**: Cleans up empty vector collections

#### **`GET /content/{content_id}/rag-task-status` - Get RAG Task Status**
**Purpose**: Get the status of RAG processing task for a content item.

**Implementation**:
```python
@router.get("/{content_id}/rag-task-status")
def get_rag_task_status(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user)
):
    """Get the status of RAG processing task for a content item."""
    require_ecosystem_membership(user, ecosystem_id)

    content = db.query(ContentModel).filter(
        ContentModel.id == content_id,
        ContentModel.ecosystem_id == ecosystem_id
    ).first()

    if not content:
        raise HTTPException(status_code=404, detail="Content not found")

    try:
        from modules.services.rag_task_service import RAGTaskService
        rag_service = RAGTaskService(db, ecosystem_id)
        rag_tasks = rag_service.get_rag_tasks(content_id=content_id, limit=1)

        if not rag_tasks:
            return {
                "content_id": content_id,
                "vector_processing_status": content.vector_processing_status,
                "rag_task": None,
                "message": "No RAG task found for this content"
            }

        latest_task = rag_tasks[0]
        task_status = rag_service.get_task_status(latest_task.task_id)

        return {
            "content_id": content_id,
            "vector_processing_status": content.vector_processing_status,
            "rag_task": task_status,
            "message": "RAG task status retrieved successfully"
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get RAG task status: {str(e)}")
```

**Key Features**:
- **Task Status Retrieval**: Gets current RAG task status
- **Latest Task**: Returns status of most recent task
- **Error Handling**: Handles cases where no RAG task exists
- **Comprehensive Information**: Includes both content and task status

#### **`POST /content/{content_id}/process-vector` - Process Content for Vector**
**Purpose**: Process a content item through the vector pipeline for RAG capabilities.

**Implementation**:
```python
@router.post("/{content_id}/process-vector")
async def process_content_for_vector(
    content_id: int,
    chunking_strategy: str = Form("smart"),
    chunk_size: int = Form(1000),
    chunk_overlap: int = Form(200),
    agent_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user)
):
    """Process a content item through the vector pipeline for RAG capabilities using background processing."""
    try:
        content = db.query(ContentModel).filter(
            ContentModel.id == content_id,
            ContentModel.ecosystem_id == ecosystem_id
        ).first()

        if not content:
            raise HTTPException(status_code=404, detail="Content not found")

        # Check if content is already being processed
        if content.vector_processing_status in ['queued', 'processing']:
            raise HTTPException(
                status_code=400,
                detail="Content is already being processed for vector search"
            )

        # Update content status
        content.vector_processing_status = "pending"
        content.vector_processing_error = None
        db.commit()

        # Create RAG task for background processing
        from modules.services.rag_task_service import RAGTaskService
        rag_service = RAGTaskService(db, ecosystem_id)

        task = rag_service.create_document_processing_task(
            content_id=content_id,
            chunking_strategy=chunking_strategy,
            chunk_size=chunk_size if chunking_strategy == "fixed_size" else None,
            chunk_overlap=chunk_overlap if chunking_strategy == "fixed_size" else None,
            created_by_user_id=user.id,
            created_by_agent_id=agent_id
        )

        # Update content with task reference and status
        content.vector_processing_status = "queued"
        content.vector_processing_error = None
        db.commit()

        return {
            "success": True,
            "message": "Vector processing has been queued as a background task",
            "rag_task_id": task.task_id,
            "vector_processing_status": "queued",
            "chunk_size": chunk_size,
            "chunk_overlap": chunk_overlap,
            "agent_id": agent_id
        }

    except Exception as e:
        content.vector_processing_status = "failed"
        content.vector_processing_error = str(e)
        db.commit()

        raise HTTPException(status_code=500, detail=f"Failed to queue vector processing task: {str(e)}")
```

**Key Features**:
- **Chunking Strategy Support**: Supports different chunking strategies
- **Configurable Parameters**: Allows customization of chunk size and overlap
- **Background Processing**: Uses background tasks for processing
- **Status Validation**: Prevents duplicate processing
- **Error Handling**: Comprehensive error handling and status updates

#### **`GET /content/{content_id}/vector-status` - Get Vector Status**
**Purpose**: Get the vector processing status of a content item.

**Implementation**:
```python
@router.get("/{content_id}/vector-status")
async def get_content_vector_status(
    content_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user)
):
    """Get the vector processing status of a content item."""
    try:
        content = db.query(ContentModel).filter(
            ContentModel.id == content_id,
            ContentModel.ecosystem_id == ecosystem_id
        ).first()

        if not content:
            raise HTTPException(status_code=404, detail="Content not found")

        # Get vector status
        service = ContentVectorService(db, ecosystem_id)
        status = service.get_vector_status(content_id)

        if 'error' in status:
            raise HTTPException(status_code=500, detail=status['error'])

        return status

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error getting vector status: {str(e)}")
```

**Key Features**:
- **Vector Status Retrieval**: Gets comprehensive vector processing status
- **Service Integration**: Uses ContentVectorService for status retrieval
- **Error Handling**: Handles service errors gracefully

## Integration with Other Modules

### 1. Authentication and Authorization
```python
from modules.api.auth import current_active_user
from modules.api.utils import get_current_ecosystem_id_dependency, require_ecosystem_membership

# All endpoints require authentication and ecosystem membership
user: User = Depends(current_active_user)
ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)
require_ecosystem_membership(user, ecosystem_id)
```

### 2. Database Models
```python
from modules.models import Content as ContentModel, Agent, User
from modules.models import EcosystemDocument, EcosystemDocumentChunk, EcosystemVectorCollection

# Content model with vector processing fields
class Content(Base):
    __tablename__ = "content"
    
    id = Column(Integer, primary_key=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    filename = Column(String, nullable=False)
    path = Column(String, nullable=False)
    uploaded_at = Column(TIMESTAMP, nullable=False)
    vector_processing_status = Column(String, default="pending")
    vector_document_id = Column(Integer, ForeignKey("ecosystem_documents.id"), nullable=True)
    vector_collection_id = Column(Integer, ForeignKey("ecosystem_vector_collections.id"), nullable=True)
    vector_processed_at = Column(TIMESTAMP, nullable=True)
    vector_processing_error = Column(Text, nullable=True)
```

### 3. Service Integration
```python
# File storage service
from modules.services.file_storage_service import FileStorageService

# RAG task service
from modules.services.rag_task_service import RAGTaskService

# Content vector service
from modules.services.content_vector_service import ContentVectorService
```

## Usage Examples

### 1. List Content
```python
import requests

# List all content for ecosystem
response = requests.get("/content", headers={"Authorization": "Bearer token"})
content_items = response.json()

for item in content_items:
    print(f"File: {item['filename']}")
    print(f"Status: {item['vector_processing_status']}")
    if item['vector_document_details']:
        print(f"Chunks: {item['vector_document_details']['chunk_count']}")
        print(f"Tokens: {item['vector_document_details']['total_tokens']}")
```

### 2. Upload Content
```python
import requests

# Upload file to specific agent
files = {"file": open("document.pdf", "rb")}
data = {"agent_id": "123"}
response = requests.post("/content", files=files, data=data, headers={"Authorization": "Bearer token"})

upload_result = response.json()
print(f"Upload successful: {upload_result['message']}")
print(f"RAG Task ID: {upload_result['rag_task_id']}")
print(f"Processing Status: {upload_result['vector_processing_status']}")
```

### 3. Check RAG Task Status
```python
import requests

# Check RAG task status
response = requests.get("/content/456/rag-task-status", headers={"Authorization": "Bearer token"})
status = response.json()

print(f"Content ID: {status['content_id']}")
print(f"Vector Status: {status['vector_processing_status']}")
if status['rag_task']:
    print(f"Task Status: {status['rag_task']['status']}")
    print(f"Progress: {status['rag_task']['progress']}")
```

### 4. Process Content for Vector
```python
import requests

# Process content for vector search
data = {
    "chunking_strategy": "smart",
    "chunk_size": 1000,
    "chunk_overlap": 200,
    "agent_id": "123"
}
response = requests.post("/content/456/process-vector", data=data, headers={"Authorization": "Bearer token"})

result = response.json()
print(f"Success: {result['success']}")
print(f"Message: {result['message']}")
print(f"RAG Task ID: {result['rag_task_id']}")
```

### 5. Delete Content
```python
import requests

# Delete content and all related data
response = requests.delete("/content/456", headers={"Authorization": "Bearer token"})

if response.status_code == 204:
    print("Content deleted successfully")
else:
    print(f"Error: {response.json()['detail']}")
```

## Performance Considerations

### 1. File Upload
- **Storage Service Integration**: Uses configured storage providers
- **Background Processing**: Vector processing happens in background
- **Immediate Response**: Returns immediately with task information

### 2. Content Listing
- **Efficient Queries**: Uses indexed queries on ecosystem_id
- **Vector Detail Enhancement**: Enhances content with vector information
- **Error Handling**: Graceful handling of vector detail retrieval

### 3. Vector Processing
- **Background Tasks**: Uses background task processing
- **Status Tracking**: Comprehensive status tracking
- **Error Recovery**: Handles processing failures gracefully

## Security Considerations

### 1. Authentication
- **User Authentication**: All endpoints require authentication
- **Ecosystem Membership**: Validates ecosystem membership
- **Agent Validation**: Validates agent belongs to ecosystem

### 2. File Security
- **Storage Provider Security**: Uses configured storage providers
- **Path Validation**: Validates file paths and keys
- **Access Control**: Ecosystem-level access control

### 3. Data Cleanup
- **Comprehensive Cleanup**: Cleans up all related data
- **Transaction Safety**: Uses database transactions
- **Error Handling**: Graceful error handling

## Dependencies

### External Libraries
- **`fastapi`**: Web framework and API routing
- **`pydantic`**: Data validation and serialization
- **`sqlalchemy`**: Database ORM

### Internal Modules
- **`modules.database`**: Database session management
- **`modules.models`**: Database models
- **`modules.api.auth`**: Authentication and authorization
- **`modules.api.utils`**: API utilities
- **`modules.services.file_storage_service`**: File storage service
- **`modules.services.rag_task_service`**: RAG task service
- **`modules.services.content_vector_service`**: Content vector service

## Testing

### Unit Tests
- Test content listing with vector details
- Test content upload with RAG task creation
- Test content deletion with cleanup
- Test RAG task status retrieval
- Test vector processing initiation
- Test error handling scenarios

### Integration Tests
- Test with file storage service
- Test with RAG task service
- Test with content vector service
- Test end-to-end content workflow

## Maintenance

### Regular Tasks
- Monitor content upload performance
- Review vector processing success rates
- Monitor RAG task completion rates
- Review error handling and recovery

### Monitoring
- Track content upload success rates
- Monitor vector processing performance
- Alert on RAG task failures
- Monitor storage provider performance

## Future Enhancements

### Planned Features
- **Batch Upload**: Batch content upload support
- **Content Versioning**: Content version management
- **Advanced Chunking**: More sophisticated chunking strategies
- **Content Search**: Content search capabilities
- **Content Analytics**: Content usage analytics

### Performance Improvements
- **Async Processing**: Enhanced async processing
- **Caching**: Content and vector caching
- **Optimization**: Query and processing optimization
- **Scalability**: Enhanced scalability features
