# Memory API Module

## Overview

The `modules/api/memory.py` module provides memory management functionality for the LaborForge platform. It handles memory entry storage, retrieval, and management with ecosystem isolation and access control for conversation context and agent memory.

## Purpose

This module handles:
- Memory entry storage and retrieval
- Ecosystem-specific memory isolation
- Memory entry deletion and cleanup
- Access control and user permissions
- Memory context management for agents

## Key Components

### 1. API Router Configuration

```python
router = APIRouter(
    prefix="/memory",
    tags=["memory"],
)
```

**Base URL**: `/memory`
**Tags**: `["memory"]`

### 2. Data Models

#### **MemoryItem Model**
```python
class MemoryItem(BaseModel):
    id: int
    task_id: str
    ecosystem_id: int | None
    output: str
    timestamp: str

    # allow reading directly from ORM attributes
    model_config = ConfigDict(from_attributes=True)
```

**Key Features**:
- **ORM Integration**: Direct mapping from database models
- **Ecosystem Scoping**: Memory entries are scoped to ecosystems
- **Task Association**: Memory entries are associated with specific tasks
- **Timestamp Tracking**: Automatic timestamp management

### 3. Core API Endpoints

#### **`GET /memory` - List Memory Entries**
**Purpose**: Retrieve memory entries for the current ecosystem.

**Key Features**:
- **Ecosystem Scoping**: Returns only memory entries for the current ecosystem
- **Insertion Order**: Returns entries in insertion order (by ID)
- **Access Control**: Ecosystem membership validation
- **Superuser Access**: Superusers can access any ecosystem's memory

**Implementation**:
```python
@router.get("", response_model=List[MemoryItem])
def list_memory(
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user),
):
    """
    Return memory entries for the current ecosystem in insertion order.
    """
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id, db)

    entries = db.query(MemoryEntry).filter(
        MemoryEntry.ecosystem_id == ecosystem_id
    ).order_by(MemoryEntry.id).all()
    
    return entries
```

**Access Control**:
- **Regular Users**: Can only access memory entries for ecosystems they belong to
- **Superusers**: Can access memory entries for any ecosystem
- **Ecosystem Validation**: Validates user membership in the requested ecosystem

#### **`DELETE /memory/{memory_id}` - Delete Memory Entry**
**Purpose**: Delete a specific memory entry.

**Key Features**:
- **Selective Deletion**: Delete specific memory entries by ID
- **Ecosystem Scoping**: Can only delete entries from accessible ecosystems
- **Access Control**: Ecosystem membership validation
- **Superuser Access**: Superusers can delete entries from any ecosystem

**Implementation**:
```python
@router.delete(
    "/{memory_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Memory entry not found"}},
)
def delete_memory(
    memory_id: int,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id_dependency),
    user: User = Depends(current_active_user),
):
    """
    Delete a specific memory entry.
    """
    # Check if user is superuser - they can access any ecosystem
    if not user.is_superuser:
        require_ecosystem_membership(user, ecosystem_id, db)

    # Find the memory entry
    memory_entry = db.query(MemoryEntry).filter(
        MemoryEntry.id == memory_id,
        MemoryEntry.ecosystem_id == ecosystem_id
    ).first()

    if not memory_entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Memory entry not found"
        )

    # Delete the entry
    db.delete(memory_entry)
    db.commit()

    return None  # 204 No Content
```

**Error Handling**:
- **404 Not Found**: When memory entry doesn't exist or user doesn't have access
- **403 Forbidden**: When user doesn't have ecosystem membership
- **Database Errors**: Handled by FastAPI's automatic error handling

## Integration Patterns

### 1. Database Integration
```python
from modules.database import get_db
from modules.models import MemoryEntry

# Query memory entries
entries = db.query(MemoryEntry).filter(
    MemoryEntry.ecosystem_id == ecosystem_id
).order_by(MemoryEntry.id).all()
```

### 2. Authentication Integration
```python
from modules.api.auth import current_active_user
from modules.models import User

# Get current user
user = Depends(current_active_user)
```

### 3. Ecosystem Access Control
```python
from modules.api.utils import (
    get_current_ecosystem_id_dependency,
    require_ecosystem_membership
)

# Get ecosystem ID and validate access
ecosystem_id = Depends(get_current_ecosystem_id_dependency)
require_ecosystem_membership(user, ecosystem_id, db)
```

### 4. Memory Context Integration
```python
# Used by modules/memory.py for context building
from modules.memory import ConversationMemory

# Get memory entries for context
memory = ConversationMemory(db, ecosystem_id)
context = memory.get_recent_messages(limit=10)
```

## Usage Examples

### 1. List Memory Entries
```python
import requests

# Get memory entries for current ecosystem
response = requests.get(
    "/memory",
    headers={"Authorization": "Bearer token"}
)

memory_entries = response.json()
print(f"Found {len(memory_entries)} memory entries")

for entry in memory_entries:
    print(f"ID: {entry['id']}, Task: {entry['task_id']}")
    print(f"Output: {entry['output'][:100]}...")
    print(f"Timestamp: {entry['timestamp']}")
```

### 2. Delete Memory Entry
```python
# Delete a specific memory entry
response = requests.delete(
    "/memory/123",
    headers={"Authorization": "Bearer token"}
)

if response.status_code == 204:
    print("Memory entry deleted successfully")
else:
    print(f"Error: {response.status_code}")
```

### 3. Access Control Example
```python
# Superuser can access any ecosystem's memory
superuser_response = requests.get(
    "/memory",
    headers={"Authorization": "Bearer superuser_token"}
)

# Regular user can only access their ecosystem's memory
user_response = requests.get(
    "/memory",
    headers={"Authorization": "Bearer user_token"}
)
```

## Database Schema

### MemoryEntry Model
```python
class MemoryEntry(Base):
    __tablename__ = "memory_entries"
    
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(String, nullable=False, index=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=True)
    output = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    ecosystem = relationship("Ecosystem", back_populates="memory_entries")
```

**Key Fields**:
- **id**: Primary key, auto-incrementing
- **task_id**: Associated task identifier
- **ecosystem_id**: Ecosystem scope (nullable for system-wide entries)
- **output**: Memory content/output
- **timestamp**: Creation timestamp

## Access Control

### User Permissions
- **Regular Users**: Can only access memory entries for ecosystems they belong to
- **Superusers**: Can access memory entries for any ecosystem
- **Ecosystem Members**: Must be members of the ecosystem to access its memory

### Ecosystem Isolation
- **Memory Scoping**: Memory entries are scoped to specific ecosystems
- **Cross-Ecosystem Access**: Prevented by default, allowed for superusers
- **System Memory**: Some memory entries may be system-wide (ecosystem_id = null)

## Error Handling

The module implements comprehensive error handling for:
- **Memory Not Found**: 404 when memory entry doesn't exist
- **Access Denied**: 403 when user doesn't have ecosystem access
- **Database Errors**: Automatic handling of database connection issues
- **Validation Errors**: Input validation and parameter checking

## Performance Considerations

- **Ecosystem Filtering**: Efficient database queries with ecosystem filtering
- **Ordered Retrieval**: Memory entries returned in insertion order
- **Indexing**: Database indexes on task_id and ecosystem_id for fast queries
- **Minimal Data Transfer**: Only necessary fields returned in responses

## Security Considerations

- **Ecosystem Isolation**: Strict ecosystem-based access control
- **User Validation**: Comprehensive user authentication and authorization
- **Data Privacy**: Memory entries are isolated by ecosystem
- **Audit Trail**: Timestamp tracking for memory entry creation

## Dependencies

- `modules.database`: Database session management
- `modules.models`: Database models (MemoryEntry, User)
- `modules.api.auth`: Authentication and authorization
- `modules.api.utils`: Ecosystem access control utilities
- `fastapi`: Web framework
- `pydantic`: Data validation
- `sqlalchemy`: Database ORM

## Future Enhancements

Potential future enhancements for the memory API:
- **Memory Search**: Search functionality for memory entries
- **Memory Filtering**: Filter memory entries by task type or date
- **Memory Aggregation**: Aggregate memory entries by task or time period
- **Memory Export**: Export memory entries for backup or analysis
- **Memory Compression**: Compress old memory entries to save space
