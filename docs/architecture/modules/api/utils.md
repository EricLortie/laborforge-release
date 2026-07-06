# API Utils

## Overview

The API Utils module provides shared utility functions and dependencies for common operations across API modules. This module consolidates duplicate functions found across various API endpoints, providing consistent behavior and reducing code duplication.

## Key Features

- **Ecosystem Context Management**: Extract and validate ecosystem IDs from requests
- **User Authentication**: FastAPI dependencies for user authentication
- **Ecosystem Membership Validation**: Verify user membership in ecosystems
- **Request Processing**: Common request processing utilities
- **Error Handling**: Standardized error handling patterns

## Core Functions

### Ecosystem Context Management

#### `get_current_ecosystem_id(request: Request) -> int`
Extract ecosystem ID from request headers.

**Parameters:**
- `request` (Request): FastAPI Request object

**Returns:**
- `int`: Ecosystem ID

**Raises:**
- `HTTPException`: If ecosystem ID is missing or invalid

**Usage:**
```python
from fastapi import Request
from modules.api.utils import get_current_ecosystem_id

@router.get("/endpoint")
def my_endpoint(request: Request):
    ecosystem_id = get_current_ecosystem_id(request)
    # Use ecosystem_id for operations
```

**Error Responses:**
- `400 Bad Request`: "Ecosystem ID required" - Missing X-Ecosystem-ID header
- `400 Bad Request`: "Invalid ecosystem ID format" - Non-integer ecosystem ID

#### `get_current_ecosystem_id_dependency(user: User) -> int`
FastAPI dependency to get current ecosystem ID from user context.

**Parameters:**
- `user` (User): Current authenticated user

**Returns:**
- `int`: Ecosystem ID (currently returns 1 as default)

**Usage:**
```python
from modules.api.utils import get_current_ecosystem_id_dependency

@router.get("/endpoint")
def my_endpoint(ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)):
    # Use ecosystem_id for operations
```

**Note:** Currently returns ecosystem 1 as default. TODO: Implement proper ecosystem context based on user.

### User Authentication and Authorization

#### `require_ecosystem_membership(user: User, ecosystem_id: int, db: Session) -> UserEcosystemMembership`
Verify that a user is a member of the specified ecosystem.

**Parameters:**
- `user` (User): User to verify
- `ecosystem_id` (int): Ecosystem ID to check
- `db` (Session): Database session

**Returns:**
- `UserEcosystemMembership`: User's ecosystem membership

**Raises:**
- `HTTPException`: If user is not a member of the ecosystem

**Usage:**
```python
from modules.api.utils import require_ecosystem_membership

@router.get("/endpoint")
def my_endpoint(
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    db: Session = Depends(get_db)
):
    membership = require_ecosystem_membership(user, ecosystem_id, db)
    # User is verified to be a member of the ecosystem
```

**Error Responses:**
- `403 Forbidden`: "User is not a member of the specified ecosystem"

## FastAPI Dependencies

### Ecosystem Context Dependencies

#### `get_current_ecosystem_id_dependency`
FastAPI dependency for getting current ecosystem ID.

**Usage in Endpoints:**
```python
from fastapi import Depends
from modules.api.utils import get_current_ecosystem_id_dependency

@router.get("/endpoint")
def my_endpoint(ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)):
    # ecosystem_id is automatically injected
    pass
```

#### `require_ecosystem_membership`
FastAPI dependency for verifying ecosystem membership.

**Usage in Endpoints:**
```python
from fastapi import Depends
from modules.api.utils import require_ecosystem_membership

@router.get("/endpoint")
def my_endpoint(
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    db: Session = Depends(get_db)
):
    membership = require_ecosystem_membership(user, ecosystem_id, db)
    # User is verified to be a member
    pass
```

## Request Processing Utilities

### Header Processing
The module provides utilities for processing common request headers:

- **X-Ecosystem-ID**: Extract ecosystem context from requests
- **Authorization**: Handle authentication headers
- **Content-Type**: Validate request content types
- **User-Agent**: Process user agent information

### Validation Utilities
Common validation functions:

- **Ecosystem ID Validation**: Ensure ecosystem ID is valid integer
- **User ID Validation**: Validate user identifiers
- **Permission Validation**: Check user permissions
- **Data Validation**: Validate request data formats

## Error Handling Patterns

### Standardized Error Responses
The module provides consistent error handling:

```python
# Ecosystem ID missing
raise HTTPException(status_code=400, detail="Ecosystem ID required")

# Invalid ecosystem ID format
raise HTTPException(status_code=400, detail="Invalid ecosystem ID format")

# Access denied
raise HTTPException(status_code=403, detail="User is not a member of the specified ecosystem")
```

### Error Response Format
All errors follow a consistent format:

```json
{
  "detail": "Error message",
  "error_code": "ERROR_CODE",
  "timestamp": "2024-01-01T10:00:00Z"
}
```

## Usage Examples

### Basic Ecosystem Context
```python
from fastapi import APIRouter, Depends
from modules.api.utils import get_current_ecosystem_id_dependency

router = APIRouter()

@router.get("/my-endpoint")
def my_endpoint(ecosystem_id: int = Depends(get_current_ecosystem_id_dependency)):
    # Use ecosystem_id for ecosystem-specific operations
    return {"ecosystem_id": ecosystem_id, "message": "Success"}
```

### Ecosystem Membership Validation
```python
from fastapi import APIRouter, Depends
from modules.api.utils import (
    get_current_ecosystem_id_dependency,
    require_ecosystem_membership
)
from modules.api.auth import current_active_user
from modules.database import get_db

router = APIRouter()

@router.get("/protected-endpoint")
def protected_endpoint(
    user: User = Depends(current_active_user),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    db: Session = Depends(get_db)
):
    # Verify user is a member of the ecosystem
    membership = require_ecosystem_membership(user, ecosystem_id, db)
    
    # User is verified to be a member
    return {
        "user_id": user.id,
        "ecosystem_id": ecosystem_id,
        "membership": membership.id
    }
```

### Manual Ecosystem ID Extraction
```python
from fastapi import APIRouter, Request
from modules.api.utils import get_current_ecosystem_id

router = APIRouter()

@router.get("/manual-endpoint")
def manual_endpoint(request: Request):
    # Manually extract ecosystem ID from request
    ecosystem_id = get_current_ecosystem_id(request)
    
    # Use ecosystem_id for operations
    return {"ecosystem_id": ecosystem_id}
```

### Error Handling
```python
from fastapi import APIRouter, HTTPException
from modules.api.utils import get_current_ecosystem_id

router = APIRouter()

@router.get("/error-handling-endpoint")
def error_handling_endpoint(request: Request):
    try:
        ecosystem_id = get_current_ecosystem_id(request)
        return {"ecosystem_id": ecosystem_id}
    except HTTPException as e:
        # Handle specific error cases
        if e.status_code == 400:
            return {"error": "Invalid request", "details": e.detail}
        raise
```

## Integration with Other Modules

### Authentication Integration
The utils module integrates with the authentication system:

- **current_active_user**: Uses authentication dependency
- **User Model**: Works with User model for validation
- **Session Management**: Integrates with database sessions

### Database Integration
Database operations are supported:

- **Session Management**: Uses database sessions for queries
- **UserEcosystemMembership**: Queries membership relationships
- **Transaction Support**: Supports database transactions

### API Integration
The module is designed for use across API modules:

- **FastAPI Dependencies**: Provides reusable dependencies
- **Request Processing**: Handles common request patterns
- **Error Handling**: Provides consistent error responses

## Security Considerations

### Access Control
- **Ecosystem Isolation**: Ensures users can only access their ecosystem
- **Membership Validation**: Verifies user membership before operations
- **Permission Checking**: Validates user permissions

### Data Validation
- **Input Validation**: Validates all input parameters
- **Type Checking**: Ensures correct data types
- **Range Validation**: Validates numeric ranges

### Error Information
- **Error Sanitization**: Prevents information leakage in errors
- **Consistent Responses**: Provides consistent error formats
- **Logging**: Logs security-related events

## Performance Considerations

### Caching
- **Ecosystem Context**: Caches ecosystem context when possible
- **Membership Queries**: Optimizes membership validation queries
- **Session Management**: Efficient database session handling

### Optimization
- **Lazy Loading**: Loads data only when needed
- **Query Optimization**: Optimizes database queries
- **Memory Management**: Efficient memory usage

## Dependencies

- `fastapi.HTTPException`: HTTP exception handling
- `fastapi.Request`: Request object handling
- `fastapi.Depends`: FastAPI dependency injection
- `sqlalchemy.orm.Session`: Database session management
- `modules.database.SessionLocal`: Database connection
- `modules.models.User`: User model
- `modules.models.UserEcosystemMembership`: Ecosystem membership model
- `modules.api.auth.current_active_user`: Authentication dependency
