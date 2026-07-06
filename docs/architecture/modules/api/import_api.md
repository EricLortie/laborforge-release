# Import API

## Overview

The Import API provides endpoints for data import operations, including CSV file uploads, bulk data scanning, and ecosystem-specific data seeding. This module handles the core import functionality for populating the system with initial data.

## Key Features

- **CSV File Upload**: Upload and process CSV files for specific data types
- **Bulk Data Import**: Scan and import all available data from the imports directory
- **Ecosystem-Specific Imports**: Import data for specific ecosystems
- **Data Type Validation**: Support for ecosystem, users, and agents data types
- **File Management**: Automatic directory structure creation and file organization

## API Endpoints

### Bulk Import Operations

#### `POST /import/scan-and-import`
Scan the imports directory and import all available CSV data.

**Authentication:** Requires superuser privileges

**Response:**
```json
{
  "success": true,
  "message": "Import completed successfully",
  "results": {
    "ecosystems": 1,
    "users": 5,
    "agents": 3,
    "total_records": 9
  }
}
```

**Error Response:**
```json
{
  "detail": "Import failed: [error message]"
}
```

### File Upload Operations

#### `POST /import/upload-csv`
Upload a CSV file for a specific ecosystem and data type.

**Authentication:** Requires superuser privileges

**Parameters:**
- `ecosystem` (form): Target ecosystem identifier
- `data_type` (form): Type of data ("ecosystem", "users", "agents")
- `file` (file): CSV file to upload

**Request Body:** Multipart form data
```
ecosystem: "ecosystem_1"
data_type: "users"
file: [CSV file]
```

**Response:**
```json
{
  "success": true,
  "message": "File uploaded and processed successfully",
  "file_path": "imports/ecosystem_1/users.csv",
  "records_processed": 5
}
```

**Validation Errors:**
```json
{
  "detail": "Invalid data type. Must be one of: ecosystem, users, agents"
}
```

### Data Type Management

#### `GET /import/data-types`
Get list of supported data types and their requirements.

**Response:**
```json
{
  "data_types": [
    {
      "name": "ecosystem",
      "description": "Ecosystem configuration data",
      "required_columns": ["name", "description"],
      "optional_columns": ["settings", "metadata"]
    },
    {
      "name": "users",
      "description": "User account data",
      "required_columns": ["username", "email"],
      "optional_columns": ["full_name", "role", "ecosystem_id"]
    },
    {
      "name": "agents",
      "description": "Agent configuration data",
      "required_columns": ["name", "type"],
      "optional_columns": ["description", "config", "ecosystem_id"]
    }
  ]
}
```

### Import Status and History

#### `GET /import/status`
Get current import status and recent import history.

**Response:**
```json
{
  "last_import": {
    "timestamp": "2024-01-01T10:00:00Z",
    "data_types": ["ecosystems", "users"],
    "total_records": 6,
    "status": "completed"
  },
  "pending_imports": 0,
  "import_directory": "imports/",
  "available_files": [
    "ecosystem_1/users.csv",
    "ecosystem_1/agents.csv"
  ]
}
```

## Data Types

### Ecosystem Data
Import ecosystem configuration and settings.

**Required Columns:**
- `name`: Ecosystem name
- `description`: Ecosystem description

**Optional Columns:**
- `settings`: JSON string with ecosystem settings
- `metadata`: Additional metadata as JSON string

**Example CSV:**
```csv
name,description,settings
"Ecosystem 1","Primary ecosystem","{\"theme\":\"dark\"}"
"Ecosystem 2","Secondary ecosystem","{\"theme\":\"light\"}"
```

### Users Data
Import user accounts and profiles.

**Required Columns:**
- `username`: Unique username
- `email`: User email address

**Optional Columns:**
- `full_name`: User's full name
- `role`: User role (admin, user, etc.)
- `ecosystem_id`: Target ecosystem ID

**Example CSV:**
```csv
username,email,full_name,role,ecosystem_id
"admin","admin@example.com","Admin User","admin",1
"user1","user1@example.com","Regular User","user",1
```

### Agents Data
Import agent configurations and settings.

**Required Columns:**
- `name`: Agent name
- `type`: Agent type

**Optional Columns:**
- `description`: Agent description
- `config`: Agent configuration as JSON string
- `ecosystem_id`: Target ecosystem ID

**Example CSV:**
```csv
name,type,description,config,ecosystem_id
"Assistant","chat","General purpose assistant","{\"model\":\"gpt-4\"}",1
"Analyzer","analysis","Data analysis agent","{\"tools\":[\"pandas\"]}",1
```

## File Structure

The import system expects the following directory structure:

```
imports/
├── ecosystem_1/
│   ├── ecosystem.csv
│   ├── users.csv
│   └── agents.csv
├── ecosystem_2/
│   ├── ecosystem.csv
│   ├── users.csv
│   └── agents.csv
└── shared/
    ├── users.csv
    └── agents.csv
```

## Error Handling

### Common Error Codes

- `400 Bad Request`: Invalid data type or malformed request
- `401 Unauthorized`: Authentication required
- `403 Forbidden`: Insufficient permissions (superuser required)
- `422 Unprocessable Entity`: CSV validation errors
- `500 Internal Server Error`: Server-side processing errors

### Validation Errors

**Invalid Data Type:**
```json
{
  "detail": "Invalid data type. Must be one of: ecosystem, users, agents"
}
```

**CSV Processing Errors:**
```json
{
  "detail": "CSV processing failed: Missing required column 'username'"
}
```

**File Upload Errors:**
```json
{
  "detail": "File upload failed: Invalid file format"
}
```

## Usage Examples

### Upload CSV File
```python
import requests

# Upload users CSV
with open('users.csv', 'rb') as f:
    response = requests.post('/import/upload-csv', 
        data={
            'ecosystem': 'ecosystem_1',
            'data_type': 'users'
        },
        files={'file': f}
    )

print(response.json())
```

### Bulk Import All Data
```python
import requests

# Scan and import all available data
response = requests.post('/import/scan-and-import')
results = response.json()

print(f"Imported {results['results']['total_records']} records")
```

### Check Import Status
```python
import requests

# Get current import status
response = requests.get('/import/status')
status = response.json()

print(f"Last import: {status['last_import']['timestamp']}")
print(f"Available files: {len(status['available_files'])}")
```

## Security Considerations

- **Authentication**: All endpoints require valid user authentication
- **Authorization**: Only superusers can perform import operations
- **File Validation**: Uploaded files are validated for type and content
- **Path Security**: File paths are sanitized to prevent directory traversal
- **Data Validation**: All imported data is validated before processing

## Performance Considerations

- **File Size Limits**: Large CSV files are processed in chunks
- **Memory Management**: Streaming processing for large datasets
- **Database Transactions**: Import operations are wrapped in database transactions
- **Error Recovery**: Failed imports can be retried without data corruption

## Dependencies

- `modules.import_data.DataImporter`: Core data import functionality
- `modules.import_data.import_all_data`: Bulk import function
- `modules.api.auth.current_active_user`: Authentication dependency
- `modules.api.auth.get_current_superuser`: Superuser authentication
- `modules.models.User`: User model for authentication
- `modules.database.SessionLocal`: Database session management
