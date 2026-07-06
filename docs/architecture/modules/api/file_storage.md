# File Storage API Module

## Overview

The `modules/api/file_storage.py` module provides comprehensive file storage management functionality for the LaborForge platform. It handles file uploads, storage provider management, file processing, and ecosystem-based access control for file operations.

## Purpose

This module handles:
- File storage provider management and configuration
- File upload, download, and deletion operations
- File processing and transformation services
- Storage provider health monitoring and statistics
- File migration between storage providers
- Ecosystem-based file access control

## Key Components

### 1. Storage Provider Management

#### Provider Configuration
**Purpose**: Manage file storage provider configurations across ecosystems.

**Key Features**:
- Multi-provider support (AWS S3, Azure Blob, Google Cloud, etc.)
- Ecosystem-specific provider configurations
- Public/private provider visibility
- Provider health monitoring

#### Provider Types
- **Local Storage**: File system-based storage
- **Cloud Storage**: AWS S3, Azure Blob, Google Cloud Storage
- **Object Storage**: MinIO, Cloudflare R2
- **Hybrid Storage**: Combination of local and cloud storage

### 2. File Operations

#### File Upload
**Purpose**: Handle file uploads with processing and validation.

**Features**:
- Multi-part file uploads
- File type validation
- Size limit enforcement
- Automatic file processing
- Metadata extraction

#### File Management
**Purpose**: Manage file lifecycle and operations.

**Operations**:
- File download and streaming
- File deletion and cleanup
- File metadata management
- File versioning support

### 3. File Processing Service

#### Content Extraction
**Purpose**: Extract content from uploaded files.

**Supported Formats**:
- **Documents**: PDF, DOCX, TXT, RTF
- **Images**: JPEG, PNG, GIF, TIFF
- **Archives**: ZIP, TAR, GZIP
- **Data**: CSV, JSON, XML

#### Content Transformation
**Purpose**: Transform file content for processing.

**Transformations**:
- Text extraction and cleaning
- Image processing and optimization
- Data format conversion
- Content chunking for vectorization

## API Endpoints

### Storage Provider Endpoints

#### `GET /providers`
**Purpose**: List available storage providers.

**Authentication**: Required (JWT token)

**Parameters**:
- `ecosystem_id`: Current ecosystem context

**Response**: List of `FileStorageProviderResponse` objects

**Access Control**:
- **Ecosystem 1 (Admin)**: Shows all providers (active and inactive)
- **Other Ecosystems**: Shows only public providers

**Example Response**:
```json
[
  {
    "id": 1,
    "name": "AWS S3 Production",
    "provider_type": "aws_s3",
    "is_active": true,
    "is_public": true,
    "configuration": {
      "bucket_name": "laborforge-prod",
      "region": "us-east-1"
    },
    "statistics": {
      "total_files": 1250,
      "total_size": "2.5GB",
      "last_health_check": "2025-01-19T10:00:00Z"
    }
  }
]
```

#### `POST /providers`
**Purpose**: Create a new storage provider.

**Authentication**: Required (JWT token, admin role)

**Request Body**: `FileStorageProviderCreate` object

**Response**: Created `FileStorageProviderResponse` object

**Example Request**:
```json
{
  "name": "Azure Blob Storage",
  "provider_type": "azure_blob",
  "configuration": {
    "account_name": "laborforge",
    "container_name": "documents",
    "connection_string": "DefaultEndpointsProtocol=https;..."
  },
  "is_public": true
}
```

#### `GET /providers/{provider_id}`
**Purpose**: Get specific storage provider details.

**Authentication**: Required (JWT token)

**Parameters**:
- `provider_id`: Provider identifier

**Response**: `FileStorageProviderResponse` object

#### `PUT /providers/{provider_id}`
**Purpose**: Update storage provider configuration.

**Authentication**: Required (JWT token, admin role)

**Parameters**:
- `provider_id`: Provider identifier

**Request Body**: `FileStorageProviderUpdate` object

**Response**: Updated `FileStorageProviderResponse` object

#### `DELETE /providers/{provider_id}`
**Purpose**: Delete a storage provider.

**Authentication**: Required (JWT token, admin role)

**Parameters**:
- `provider_id`: Provider identifier

**Response**: Success confirmation

### File Management Endpoints

#### `POST /upload`
**Purpose**: Upload a file to storage.

**Authentication**: Required (JWT token)

**Parameters**:
- `file`: File to upload
- `provider_id`: Target storage provider (optional)
- `process_file`: Whether to process file content (default: true)

**Response**: `FileRecordResponse` object

**Example Request**:
```python
files = {"file": open("document.pdf", "rb")}
data = {"provider_id": 1, "process_file": "true"}

response = requests.post("/upload", files=files, data=data)
```

#### `GET /files`
**Purpose**: List files accessible to the current user.

**Authentication**: Required (JWT token)

**Parameters**:
- `skip`: Number of records to skip (pagination)
- `limit`: Maximum number of records to return
- `provider_id`: Filter by storage provider
- `file_type`: Filter by file type

**Response**: List of `FileRecordResponse` objects

#### `GET /files/{file_id}`
**Purpose**: Get specific file details.

**Authentication**: Required (JWT token)

**Parameters**:
- `file_id`: File identifier

**Response**: `FileRecordResponse` object

#### `GET /files/{file_id}/download`
**Purpose**: Download a file.

**Authentication**: Required (JWT token)

**Parameters**:
- `file_id`: File identifier

**Response**: File content with appropriate headers

#### `DELETE /files/{file_id}`
**Purpose**: Delete a file.

**Authentication**: Required (JWT token)

**Parameters**:
- `file_id`: File identifier

**Response**: Success confirmation

### Provider Health and Statistics Endpoints

#### `GET /providers/{provider_id}/health`
**Purpose**: Get storage provider health status.

**Authentication**: Required (JWT token)

**Parameters**:
- `provider_id`: Provider identifier

**Response**: `ProviderHealth` object

**Example Response**:
```json
{
  "provider_id": 1,
  "status": "healthy",
  "last_check": "2025-01-19T10:00:00Z",
  "response_time_ms": 150,
  "error_rate": 0.01,
  "available_space": "500GB",
  "issues": []
}
```

#### `GET /providers/{provider_id}/statistics`
**Purpose**: Get storage provider statistics.

**Authentication**: Required (JWT token)

**Parameters**:
- `provider_id`: Provider identifier

**Response**: `ProviderStatistics` object

**Example Response**:
```json
{
  "provider_id": 1,
  "total_files": 1250,
  "total_size": "2.5GB",
  "average_file_size": "2MB",
  "files_by_type": {
    "pdf": 500,
    "docx": 300,
    "txt": 200,
    "images": 250
  },
  "upload_rate": "50 files/hour",
  "last_activity": "2025-01-19T10:00:00Z"
}
```

### File Migration Endpoints

#### `POST /migrate`
**Purpose**: Migrate files between storage providers.

**Authentication**: Required (JWT token, admin role)

**Request Body**: `MigrationRequest` object

**Response**: `MigrationStatus` object

**Example Request**:
```json
{
  "source_provider_id": 1,
  "target_provider_id": 2,
  "file_ids": [1, 2, 3],
  "migrate_all": false
}
```

#### `GET /migrate/{migration_id}/status`
**Purpose**: Get migration status.

**Authentication**: Required (JWT token)

**Parameters**:
- `migration_id`: Migration identifier

**Response**: `MigrationStatus` object

## Business Logic

### 1. File Upload Process

```python
async def upload_file(
    file: UploadFile,
    provider_id: Optional[int],
    process_file: bool,
    user: User,
    ecosystem_id: int
):
    # 1. Validate file
    validate_file(file)
    
    # 2. Determine storage provider
    if not provider_id:
        provider_id = get_default_provider(ecosystem_id)
    
    # 3. Upload to storage
    storage_service = FileStorageService(provider_id)
    file_path = await storage_service.upload_file(file)
    
    # 4. Create file record
    file_record = FileRecord(
        filename=file.filename,
        file_path=file_path,
        file_size=file.size,
        file_type=file.content_type,
        provider_id=provider_id,
        ecosystem_id=ecosystem_id,
        uploaded_by=user.id
    )
    
    # 5. Process file if requested
    if process_file:
        processing_service = FileProcessingService()
        await processing_service.process_file(file_record)
    
    # 6. Save to database
    db.add(file_record)
    db.commit()
    
    return file_record
```

### 2. Provider Selection Logic

```python
def get_default_provider(ecosystem_id: int):
    # 1. Check for ecosystem-specific provider
    ecosystem_provider = db.query(FileStorageProvider).filter(
        FileStorageProvider.ecosystem_id == ecosystem_id,
        FileStorageProvider.is_active == True
    ).first()
    
    if ecosystem_provider:
        return ecosystem_provider.id
    
    # 2. Fall back to public provider from ecosystem 1
    public_provider = db.query(FileStorageProvider).filter(
        FileStorageProvider.ecosystem_id == 1,
        FileStorageProvider.is_public == True,
        FileStorageProvider.is_active == True
    ).first()
    
    if public_provider:
        return public_provider.id
    
    # 3. Use local storage as fallback
    return get_local_storage_provider()
```

### 3. File Processing Pipeline

```python
async def process_file(file_record: FileRecord):
    processing_service = FileProcessingService()
    
    # 1. Extract content based on file type
    if file_record.file_type.startswith('text/'):
        content = await processing_service.extract_text(file_record)
    elif file_record.file_type.startswith('image/'):
        content = await processing_service.extract_image_metadata(file_record)
    elif file_record.file_type == 'application/pdf':
        content = await processing_service.extract_pdf_content(file_record)
    else:
        content = await processing_service.extract_generic_content(file_record)
    
    # 2. Update file record with extracted content
    file_record.extracted_content = content
    file_record.processed_at = datetime.utcnow()
    
    # 3. Queue for vectorization if applicable
    if content and file_record.file_type in VECTORIZABLE_TYPES:
        await queue_vectorization_task(file_record.id)
    
    # 4. Save updated record
    db.commit()
```

## Data Validation

### 1. File Upload Validation
- **File Size**: Maximum file size limits per provider
- **File Type**: Allowed file types and extensions
- **File Name**: Valid filename characters and length
- **Content**: File content validation and scanning

### 2. Provider Configuration Validation
- **Required Fields**: All required configuration fields present
- **Format Validation**: Configuration format and structure
- **Connectivity**: Provider connectivity and authentication
- **Permissions**: Required permissions and access rights

### 3. Migration Validation
- **Source Provider**: Valid source provider and files
- **Target Provider**: Valid target provider with sufficient space
- **File Integrity**: File integrity checks before migration
- **Dependencies**: Check for file dependencies and references

## Error Handling

### Common Error Responses

#### 400 Bad Request
```json
{
  "detail": "Invalid file upload",
  "errors": {
    "file_size": "File size exceeds limit",
    "file_type": "File type not supported"
  }
}
```

#### 401 Unauthorized
```json
{
  "detail": "Authentication required"
}
```

#### 403 Forbidden
```json
{
  "detail": "Insufficient permissions for file operation"
}
```

#### 404 Not Found
```json
{
  "detail": "File or provider not found"
}
```

#### 413 Payload Too Large
```json
{
  "detail": "File size exceeds maximum allowed size"
}
```

#### 422 Validation Error
```json
{
  "detail": "Validation error",
  "errors": [
    {
      "field": "provider_id",
      "message": "Invalid storage provider"
    }
  ]
}
```

#### 500 Internal Server Error
```json
{
  "detail": "Storage provider error",
  "provider": "aws_s3",
  "error": "Connection timeout"
}
```

## Usage Examples

### 1. Upload a File
```python
import requests

# Upload a PDF document
with open("document.pdf", "rb") as file:
    files = {"file": file}
    data = {"provider_id": 1, "process_file": "true"}
    
    response = requests.post(
        "/upload",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
        data=data
    )

if response.status_code == 201:
    file_record = response.json()
    print(f"Uploaded file: {file_record['filename']} (ID: {file_record['id']})")
```

### 2. List Files
```python
response = requests.get(
    "/files",
    headers={"Authorization": f"Bearer {token}"},
    params={"limit": 10, "file_type": "pdf"}
)

if response.status_code == 200:
    files = response.json()
    for file in files:
        print(f"- {file['filename']} ({file['file_size']} bytes)")
```

### 3. Download a File
```python
response = requests.get(
    f"/files/{file_id}/download",
    headers={"Authorization": f"Bearer {token}"}
)

if response.status_code == 200:
    with open("downloaded_file.pdf", "wb") as f:
        f.write(response.content)
    print("File downloaded successfully")
```

### 4. Check Provider Health
```python
response = requests.get(
    f"/providers/{provider_id}/health",
    headers={"Authorization": f"Bearer {token}"}
)

if response.status_code == 200:
    health = response.json()
    print(f"Provider status: {health['status']}")
    print(f"Response time: {health['response_time_ms']}ms")
```

### 5. Migrate Files
```python
migration_data = {
    "source_provider_id": 1,
    "target_provider_id": 2,
    "file_ids": [1, 2, 3],
    "migrate_all": False
}

response = requests.post(
    "/migrate",
    headers={"Authorization": f"Bearer {token}"},
    json=migration_data
)

if response.status_code == 202:
    migration = response.json()
    print(f"Migration started: {migration['migration_id']}")
```

## Dependencies

### External Libraries
- `fastapi`: Web framework
- `sqlalchemy`: Database ORM
- `python-multipart`: File upload handling
- `boto3`: AWS S3 integration
- `azure-storage-blob`: Azure Blob Storage integration
- `google-cloud-storage`: Google Cloud Storage integration

### Internal Modules
- `modules.database`: Database connection
- `modules.models`: Database models
- `modules.schemas.file_storage`: Pydantic schemas
- `modules.api.auth`: Authentication
- `modules.api.utils`: Utility functions
- `modules.services.file_storage_service`: Storage service
- `modules.services.file_processing_service`: Processing service

## Performance Considerations

### 1. File Upload Optimization
- Implement chunked uploads for large files
- Use async file processing for better performance
- Implement upload progress tracking
- Cache file metadata for faster access

### 2. Storage Provider Management
- Implement provider health monitoring
- Use connection pooling for cloud providers
- Implement retry logic for failed operations
- Cache provider configurations

### 3. File Processing
- Use background tasks for file processing
- Implement content extraction caching
- Optimize file type detection
- Use streaming for large file operations

## Security Considerations

### 1. File Upload Security
- Validate file types and content
- Scan files for malware and viruses
- Implement file size limits
- Sanitize file names and paths

### 2. Access Control
- Enforce ecosystem-based access control
- Validate user permissions for file operations
- Implement file access logging
- Use signed URLs for secure downloads

### 3. Data Protection
- Encrypt files at rest
- Use secure transmission protocols
- Implement data retention policies
- Regular security audits

## Testing

### Unit Tests
- Test file upload and download operations
- Test storage provider management
- Test file processing functionality
- Test migration operations

### Integration Tests
- Test complete file lifecycle
- Test multi-provider scenarios
- Test file processing pipeline
- Test error handling and recovery

### Security Tests
- Test file upload security
- Test access control enforcement
- Test data encryption
- Test vulnerability scanning

## Maintenance

### Regular Tasks
- Monitor storage provider health
- Clean up orphaned files
- Update file processing rules
- Review and update security policies

### Monitoring
- Track file upload/download rates
- Monitor storage usage and costs
- Alert on provider health issues
- Monitor processing performance

## Future Enhancements

### Planned Features
- Advanced file versioning
- File deduplication
- Content-based file organization
- Advanced search and indexing
- File sharing and collaboration

### Performance Improvements
- CDN integration for file delivery
- Advanced caching strategies
- Parallel file processing
- Real-time file synchronization
