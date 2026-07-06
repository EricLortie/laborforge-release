# Document Processor

## Overview

The Document Processor module handles basic document storage and metadata extraction using storage providers. This module is designed to process documents and store them in the ecosystem's file storage system, with vector processing handled downstream by scheduled tasks.

## Key Features

- **Document Storage**: Store documents using configured storage providers
- **Metadata Extraction**: Extract and store document metadata
- **File Type Support**: Support for multiple document formats
- **Ecosystem Integration**: Multi-tenant document processing
- **Content Processing**: Basic content processing and validation
- **Storage Abstraction**: Use storage service for provider-agnostic storage

## Core Classes

### DocumentMetadata

Pydantic model for document metadata extracted during processing.

#### Fields

- **`title`** (Optional[str]): Document title
- **`author`** (Optional[str]): Document author
- **`source_url`** (Optional[str]): Source URL if applicable
- **`tags`** (List[str]): Document tags
- **`mime_type`** (str): MIME type of the document
- **`file_size_bytes`** (int): File size in bytes
- **`content_length`** (int): Content length

**Example:**
```python
from modules.document_processor import DocumentMetadata

metadata = DocumentMetadata(
    title="Sample Document",
    author="John Doe",
    source_url="https://example.com/doc.pdf",
    tags=["technical", "guide"],
    mime_type="application/pdf",
    file_size_bytes=1024000,
    content_length=5000
)
```

### DocumentProcessor

Main class for document processing and storage.

#### Initialization

```python
def __init__(self, db: Session, ecosystem_id: int):
    self.db = db
    self.ecosystem_id = ecosystem_id
    self.storage_service = FileStorageService(db, ecosystem_id)
    self.supported_extensions = {
        '.txt', '.md', '.pdf', '.docx', '.doc', '.rtf',
        '.html', '.htm', '.json', '.csv', '.xml'
    }
```

**Parameters:**
- `db` (Session): Database session
- `ecosystem_id` (int): Ecosystem identifier

**Supported File Types:**
- Text files: `.txt`, `.md`, `.rtf`
- Documents: `.pdf`, `.docx`, `.doc`
- Web files: `.html`, `.htm`
- Data files: `.json`, `.csv`, `.xml`

#### Core Methods

##### `process_document(file_data: BinaryIO, filename: str, content_type: str = None, metadata: Dict[str, Any] = None) -> Tuple[bool, Optional[str], Optional[DocumentMetadata]]`
Process a document and store it in the ecosystem's storage.

**Parameters:**
- `file_data` (BinaryIO): File data stream
- `filename` (str): Original filename
- `content_type` (str, optional): MIME content type
- `metadata` (Dict[str, Any], optional): Additional metadata

**Returns:**
- `Tuple[bool, Optional[str], Optional[DocumentMetadata]]`: Success status, document ID, and metadata

**Example:**
```python
from modules.document_processor import DocumentProcessor

# Initialize processor
processor = DocumentProcessor(db=session, ecosystem_id=1)

# Process a document
with open("document.pdf", "rb") as file_data:
    success, doc_id, metadata = await processor.process_document(
        file_data=file_data,
        filename="document.pdf",
        content_type="application/pdf",
        metadata={"title": "Sample Document", "author": "John Doe"}
    )

if success:
    print(f"Document processed successfully: {doc_id}")
    print(f"File size: {metadata.file_size_bytes} bytes")
    print(f"MIME type: {metadata.mime_type}")
else:
    print("Failed to process document")
```

##### `extract_metadata(file_data: BinaryIO, filename: str, content_type: str = None) -> DocumentMetadata`
Extract metadata from a document.

**Parameters:**
- `file_data` (BinaryIO): File data stream
- `filename` (str): Original filename
- `content_type` (str, optional): MIME content type

**Returns:**
- `DocumentMetadata`: Extracted document metadata

**Example:**
```python
# Extract metadata from document
with open("document.pdf", "rb") as file_data:
    metadata = processor.extract_metadata(
        file_data=file_data,
        filename="document.pdf",
        content_type="application/pdf"
    )

print(f"Title: {metadata.title}")
print(f"Author: {metadata.author}")
print(f"File size: {metadata.file_size_bytes} bytes")
```

##### `validate_document(file_data: BinaryIO, filename: str) -> bool`
Validate a document before processing.

**Parameters:**
- `file_data` (BinaryIO): File data stream
- `filename` (str): Original filename

**Returns:**
- `bool`: True if document is valid, False otherwise

**Example:**
```python
# Validate document before processing
with open("document.pdf", "rb") as file_data:
    is_valid = processor.validate_document(file_data, "document.pdf")
    
if is_valid:
    print("Document is valid for processing")
else:
    print("Document validation failed")
```

## Usage Examples

### Basic Document Processing
```python
from modules.document_processor import DocumentProcessor
from modules.database import SessionLocal

# Initialize processor
db = SessionLocal()
processor = DocumentProcessor(db=db, ecosystem_id=1)

# Process a document
async def process_document_file(file_path: str):
    with open(file_path, "rb") as file_data:
        success, doc_id, metadata = await processor.process_document(
            file_data=file_data,
            filename=file_path,
            metadata={"title": "My Document"}
        )
    
    if success:
        print(f"Document {doc_id} processed successfully")
        return doc_id
    else:
        print("Failed to process document")
        return None

# Process multiple documents
documents = ["doc1.pdf", "doc2.docx", "doc3.txt"]
for doc_path in documents:
    doc_id = await process_document_file(doc_path)
    if doc_id:
        print(f"Processed: {doc_path} -> {doc_id}")
```

### Metadata Extraction
```python
# Extract metadata from various document types
document_types = [
    ("document.pdf", "application/pdf"),
    ("report.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ("data.json", "application/json"),
    ("spreadsheet.csv", "text/csv")
]

for filename, content_type in document_types:
    with open(filename, "rb") as file_data:
        metadata = processor.extract_metadata(file_data, filename, content_type)
        print(f"{filename}: {metadata.mime_type}, {metadata.file_size_bytes} bytes")
```

### Document Validation
```python
# Validate documents before processing
def validate_and_process(file_path: str):
    with open(file_path, "rb") as file_data:
        # Validate first
        if not processor.validate_document(file_data, file_path):
            print(f"Invalid document: {file_path}")
            return False
        
        # Reset file pointer
        file_data.seek(0)
        
        # Process if valid
        success, doc_id, metadata = await processor.process_document(
            file_data=file_data,
            filename=file_path
        )
        
        return success

# Validate and process documents
documents = ["valid.pdf", "invalid.txt", "document.docx"]
for doc_path in documents:
    if validate_and_process(doc_path):
        print(f"Successfully processed: {doc_path}")
    else:
        print(f"Failed to process: {doc_path}")
```

## Integration with LaborForge

### Storage Service Integration
```python
# The processor integrates with LaborForge's storage service
from modules.services.file_storage_service import FileStorageService

# Storage service handles provider-specific storage
storage_service = FileStorageService(db, ecosystem_id)
processor = DocumentProcessor(db, ecosystem_id)
```

### Database Integration
```python
# Documents are stored in the database
from modules.models import EcosystemDocument

# Access processed documents
documents = db.query(EcosystemDocument).filter_by(ecosystem_id=1).all()
for doc in documents:
    print(f"Document: {doc.filename} ({doc.mime_type})")
    print(f"Size: {doc.file_size_bytes} bytes")
    print(f"Created: {doc.created_at}")
```

### Ecosystem Support
```python
# Multi-tenant document processing
def process_document_for_ecosystem(file_data, filename, ecosystem_id):
    db = SessionLocal()
    processor = DocumentProcessor(db=db, ecosystem_id=ecosystem_id)
    
    success, doc_id, metadata = await processor.process_document(
        file_data=file_data,
        filename=filename
    )
    
    return success, doc_id, metadata
```

## Performance Considerations

### File Processing
- **Stream Processing**: Process files as streams to avoid memory issues
- **Chunked Reading**: Read large files in chunks
- **Async Processing**: Use async processing for better performance
- **Validation Caching**: Cache validation results for repeated files

### Storage Optimization
- **Provider Selection**: Choose appropriate storage provider for file type
- **Compression**: Compress files when appropriate
- **Metadata Indexing**: Index metadata for fast retrieval
- **Cleanup**: Implement cleanup for failed processing

## Error Handling

### File Processing Errors
```python
try:
    success, doc_id, metadata = await processor.process_document(
        file_data=file_data,
        filename=filename
    )
except Exception as e:
    logger.error(f"Failed to process document {filename}: {e}")
    return False, None, None
```

### Validation Errors
```python
try:
    is_valid = processor.validate_document(file_data, filename)
    if not is_valid:
        logger.warning(f"Document validation failed: {filename}")
        return False
except Exception as e:
    logger.error(f"Document validation error: {e}")
    return False
```

### Storage Errors
```python
try:
    # Process document
    success, doc_id, metadata = await processor.process_document(...)
    if not success:
        logger.error("Failed to store document")
except Exception as e:
    logger.error(f"Storage error: {e}")
```

## Security Considerations

### File Validation
- **File Type Validation**: Validate file types before processing
- **Size Limits**: Implement file size limits
- **Content Scanning**: Scan content for malicious patterns
- **Access Control**: Implement proper access controls

### Data Privacy
- **Ecosystem Isolation**: Ensure proper data isolation between ecosystems
- **Metadata Privacy**: Handle metadata securely
- **Audit Logging**: Log document processing activities

## Dependencies

- `os`: Operating system interface
- `hashlib`: Hash functions for file identification
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `datetime`: Date and time operations
- `mimetypes`: MIME type detection
- `pathlib.Path`: Path operations
- `sqlalchemy.orm.Session`: Database session management
- `pydantic.BaseModel`: Data validation
- `modules.models.EcosystemDocument`: Database model
- `modules.services.file_storage_service.FileStorageService`: Storage service
