# Base Module

## Overview

The `modules/base.py` module provides the SQLAlchemy declarative base class for all database models in the LaborForge platform. This is a simple but essential module that establishes the foundation for the ORM (Object-Relational Mapping) system.

## Purpose

This module handles:
- SQLAlchemy declarative base class definition
- Foundation for all database models
- ORM system initialization

## Key Components

### 1. SQLAlchemy Declarative Base

#### **`Base`**
**Purpose**: SQLAlchemy declarative base class for all database models.

**Implementation**:
```python
from sqlalchemy.orm import declarative_base
Base = declarative_base()
```

**Key Features**:
- **Declarative Base**: SQLAlchemy declarative base class
- **Model Foundation**: Base class for all database models
- **ORM Integration**: Integrates with SQLAlchemy ORM system
- **Table Creation**: Enables automatic table creation from models

## Usage Examples

### 1. Model Definition
```python
from modules.base import Base
from sqlalchemy import Column, Integer, String

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, nullable=False)
    username = Column(String, unique=True, nullable=False)
```

### 2. Database Initialization
```python
from modules.base import Base
from modules.database import engine

# Create all tables from models
Base.metadata.create_all(bind=engine)
```

### 3. Model Relationships
```python
from modules.base import Base
from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import relationship

class Ecosystem(Base):
    __tablename__ = "ecosystems"
    
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    
    # Relationship to users
    users = relationship("User", back_populates="ecosystem")

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True)
    email = Column(String, nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    
    # Relationship to ecosystem
    ecosystem = relationship("Ecosystem", back_populates="users")
```

## Integration with Other Modules

### 1. Database Module
```python
# modules/database.py
from modules.base import Base

def init_db() -> None:
    """Create all tables from models."""
    Base.metadata.create_all(bind=engine)
```

### 2. Models Module
```python
# modules/models.py
from modules.base import Base
from sqlalchemy import Column, Integer, String, Text, Boolean, TIMESTAMP
from sqlalchemy.sql import func

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String, unique=True, nullable=False, index=True)
    username = Column(String, unique=True, nullable=False, index=True)
    # ... other columns
```

### 3. All Database Models
Every database model in the LaborForge platform inherits from this base class:

```python
# All models inherit from Base
class Ecosystem(Base): ...
class User(Base): ...
class Agent(Base): ...
class Conversation(Base): ...
class Message(Base): ...
class Task(Base): ...
class Content(Base): ...
class Memory(Base): ...
class FileRecord(Base): ...
class EcosystemAPIKey(Base): ...
# ... and many more
```

## Dependencies

### External Libraries
- **`sqlalchemy`**: SQLAlchemy ORM framework
- **`sqlalchemy.orm`**: SQLAlchemy ORM declarative base

### Internal Modules
- **`modules.database`**: Database engine and session management
- **`modules.models`**: All database model definitions

## Testing

### Unit Tests
- Test base class instantiation
- Test model inheritance
- Test table creation
- Test metadata access

### Integration Tests
- Test with database engine
- Test table creation and deletion
- Test model relationships
- Test ORM functionality

## Maintenance

### Regular Tasks
- Monitor SQLAlchemy version compatibility
- Review base class usage across models
- Update SQLAlchemy dependencies
- Review ORM performance

### Monitoring
- Track model creation performance
- Monitor table creation operations
- Alert on ORM errors
- Monitor database connection usage

## Future Enhancements

### Planned Features
- **Custom Base Class**: Enhanced base class with common functionality
- **Audit Fields**: Automatic audit field management
- **Soft Deletes**: Soft delete functionality
- **Timestamps**: Automatic timestamp management
- **Validation**: Model validation integration

### Performance Improvements
- **Connection Pooling**: Enhanced connection pooling
- **Query Optimization**: Query optimization features
- **Caching**: Model caching support
- **Lazy Loading**: Optimized lazy loading
