# Batch Importers API

## Overview

The Batch Importers API provides comprehensive batch import functionality for various data sources and formats. This module handles bulk data import operations with support for multiple importer types, configuration management, and progress tracking.

## Key Features

- **Multiple Importer Types**: Support for CSV, JSON, document, and API-based importers
- **Configuration Management**: Dynamic importer configuration and validation
- **Progress Tracking**: Real-time import progress and status monitoring
- **Error Handling**: Comprehensive error reporting and retry mechanisms
- **Ecosystem Isolation**: Multi-tenant support with ecosystem-specific imports

## API Endpoints

### Importer Management

#### `GET /batch-importers/available`
Get list of available batch importers.

**Response:**
```json
{
  "importers": [
    {
      "name": "csv_importer",
      "display_name": "CSV Importer",
      "description": "Import data from CSV files",
      "type": "file",
      "features": ["validation", "mapping", "chunking"],
      "complexity": "medium",
      "performance": "high",
      "supported_formats": ["csv", "tsv"]
    }
  ]
}
```

#### `GET /batch-importers/{importer_name}/config`
Get configuration schema for a specific importer.

**Parameters:**
- `importer_name` (path): Name of the importer

**Response:**
```json
{
  "importer_name": "csv_importer",
  "config_schema": {
    "type": "object",
    "properties": {
      "delimiter": {"type": "string", "default": ","},
      "encoding": {"type": "string", "default": "utf-8"}
    }
  }
}
```

### Import Operations

#### `POST /batch-importers/import`
Start a new batch import operation.

**Request Body:**
```json
{
  "importer_name": "csv_importer",
  "sources": ["file1.csv", "file2.csv"],
  "collection_name": "documents",
  "config": {
    "delimiter": ",",
    "encoding": "utf-8"
  }
}
```

**Response:**
```json
{
  "batch_id": "batch_12345",
  "importer_name": "csv_importer",
  "collection_name": "documents",
  "total_sources": 2,
  "success_count": 0,
  "error_count": 0,
  "status": "started"
}
```

#### `GET /batch-importers/imports/{batch_id}/status`
Get status of a batch import operation.

**Parameters:**
- `batch_id` (path): Unique identifier for the batch import

**Response:**
```json
{
  "batch_id": "batch_12345",
  "status": "running",
  "progress": {
    "total_sources": 2,
    "processed_sources": 1,
    "success_count": 1,
    "error_count": 0,
    "current_source": "file2.csv"
  },
  "started_at": "2024-01-01T10:00:00Z",
  "estimated_completion": "2024-01-01T10:05:00Z"
}
```

#### `GET /batch-importers/imports/{batch_id}/results`
Get detailed results of a completed batch import.

**Parameters:**
- `batch_id` (path): Unique identifier for the batch import

**Response:**
```json
{
  "batch_id": "batch_12345",
  "status": "completed",
  "summary": {
    "total_sources": 2,
    "success_count": 2,
    "error_count": 0,
    "total_records": 1000,
    "processing_time": "00:02:30"
  },
  "source_results": [
    {
      "source": "file1.csv",
      "status": "success",
      "records_processed": 500,
      "errors": []
    }
  ]
}
```

### Configuration Management

#### `POST /batch-importers/{importer_name}/validate-config`
Validate importer configuration.

**Parameters:**
- `importer_name` (path): Name of the importer

**Request Body:**
```json
{
  "importer_name": "csv_importer",
  "config": {
    "delimiter": ",",
    "encoding": "utf-8"
  }
}
```

**Response:**
```json
{
  "valid": true,
  "errors": [],
  "warnings": []
}
```

## Data Models

### BatchImporterInfo
Information about an available batch importer.

**Fields:**
- `name` (str): Internal name of the importer
- `display_name` (str): Human-readable name
- `description` (str): Detailed description
- `type` (str): Type of importer (file, api, database)
- `features` (List[str]): Supported features
- `complexity` (str): Complexity level (low, medium, high)
- `performance` (str): Performance rating (low, medium, high)
- `supported_formats` (List[str]): Supported file formats

### BatchImportRequest
Request to start a batch import operation.

**Fields:**
- `importer_name` (str): Name of the importer to use
- `sources` (List[str]): List of source files/URLs
- `collection_name` (str): Target collection name
- `config` (Optional[Dict[str, Any]]): Importer-specific configuration

### BatchImportResponse
Response from starting a batch import operation.

**Fields:**
- `batch_id` (str): Unique identifier for the batch
- `importer_name` (str): Name of the importer used
- `collection_name` (str): Target collection name
- `total_sources` (int): Total number of sources
- `success_count` (int): Number of successfully processed sources
- `error_count` (int): Number of sources with errors

## Error Handling

The API provides comprehensive error handling with specific error codes:

- `400 Bad Request`: Invalid request parameters or configuration
- `404 Not Found`: Importer or batch not found
- `422 Unprocessable Entity`: Validation errors
- `500 Internal Server Error`: Server-side processing errors

**Error Response Format:**
```json
{
  "detail": "Error message",
  "error_code": "INVALID_CONFIG",
  "field": "delimiter",
  "suggestion": "Use a valid delimiter character"
}
```

## Usage Examples

### Basic CSV Import
```python
import requests

# Start batch import
response = requests.post("/batch-importers/import", json={
    "importer_name": "csv_importer",
    "sources": ["data.csv"],
    "collection_name": "documents",
    "config": {
        "delimiter": ",",
        "encoding": "utf-8"
    }
})

batch_id = response.json()["batch_id"]

# Check status
status = requests.get(f"/batch-importers/imports/{batch_id}/status")
print(f"Status: {status.json()['status']}")
```

### Advanced Configuration
```python
# Validate configuration first
config_response = requests.post("/batch-importers/csv_importer/validate-config", json={
    "importer_name": "csv_importer",
    "config": {
        "delimiter": "|",
        "encoding": "utf-8",
        "skip_header": True,
        "chunk_size": 1000
    }
})

if config_response.json()["valid"]:
    # Start import with validated config
    import_response = requests.post("/batch-importers/import", json={
        "importer_name": "csv_importer",
        "sources": ["large_file.csv"],
        "collection_name": "bulk_data",
        "config": config_response.json()["config"]
    })
```

## Performance Considerations

- **Chunking**: Large files are processed in chunks to manage memory usage
- **Parallel Processing**: Multiple sources can be processed concurrently
- **Progress Tracking**: Real-time progress updates for long-running imports
- **Error Recovery**: Failed imports can be retried with corrected configuration

## Security

- **Authentication**: All endpoints require valid user authentication
- **Authorization**: Users can only import to their own ecosystem
- **Input Validation**: All configuration and file paths are validated
- **File Type Validation**: Only allowed file types can be imported

## Dependencies

- `modules.batch_importers.factory.BatchImporterFactory`: Factory for creating importers
- `modules.api.auth.get_current_user`: Authentication dependency
- `modules.models.User`: User model for authentication
- `modules.database.get_db`: Database session dependency
