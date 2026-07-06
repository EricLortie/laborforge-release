# Database Module

## Overview

The `modules/database.py` module provides the core database infrastructure for the LaborForge platform. It handles SQLAlchemy engine configuration, session management, connection pooling, and database initialization for the PostgreSQL-based multi-tenant system.

## Purpose

This module handles:
- Database engine configuration and connection pooling
- Session management for SQLAlchemy ORM
- Database initialization and table creation
- Connection health monitoring and recovery
- Multi-tenant database configuration
- Fallback configuration management

## Key Components

### 1. Database Engine Configuration

#### **Engine Setup**
The database engine is configured with comprehensive connection pooling and health monitoring:

```python
engine = create_engine(
    DATABASE_URL,
    echo=ECHO,
    # Connection pool configuration
    pool_size=10,                    # Number of connections to maintain
    max_overflow=20,                 # Additional connections on demand
    pool_pre_ping=True,              # Validate connections before use
    pool_recycle=3600,               # Recycle connections every hour
    pool_timeout=30,                 # Timeout for getting connection
    connect_args={
        "connect_timeout": 10,       # Connection timeout
        "application_name": "laborforge_api"  # PostgreSQL connection identifier
    }
)
```

#### **Connection Pool Features**
- **Pool Size**: 10 persistent connections maintained
- **Max Overflow**: 20 additional connections created on demand
- **Pre-ping**: Validates connections before use to prevent stale connections
- **Recycle**: Connections are recycled every hour to prevent timeouts
- **Timeout**: 30-second timeout for acquiring connections from pool
- **Application Name**: Identifies connections in PostgreSQL logs

### 2. Session Management

#### **SessionLocal Factory**
```python
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
```

**Configuration**:
- **Autocommit**: Disabled for explicit transaction control
- **Autoflush**: Disabled for manual flush control
- **Bind**: Connected to the configured engine

#### **Session Functions**

##### `get_db()`
**Purpose**: FastAPI dependency for database sessions.

**Usage**: Used as a FastAPI dependency for automatic session management.

**Example**:
```python
from fastapi import Depends
from modules.database import get_db

@app.get("/users")
def get_users(db: Session = Depends(get_db)):
    return db.query(User).all()
```

##### `get_db_session()`
**Purpose**: Generator function for non-FastAPI contexts.

**Usage**: Used in background tasks, scripts, and non-web contexts.

**Example**:
```python
from modules.database import get_db_session

def background_task():
    for db in get_db_session():
        # Use db session
        users = db.query(User).all()
        break  # Exit generator
```

### 3. Database Initialization

#### **`init_db()` Function**
**Purpose**: Creates all database tables from SQLAlchemy models.

**Implementation**:
```python
def init_db() -> None:
    """Create *all* tables (agents, content, memory, rlhf_signals, tasks, etc.)."""
    Base.metadata.create_all(bind=engine)
```

**Features**:
- Creates all tables defined in SQLAlchemy models
- Uses Alembic for migration management in production
- Handles table creation for all entities (users, ecosystems, agents, etc.)

### 4. Configuration Management

#### **Environment Variables**
- **`DATABASE_URL`**: Primary database connection string
- **`DATABASE_ECHO`**: Enable SQL query logging (true/false)
- **`APP_DB_PATH`**: Path to SQLite fallback database
- **`SIGNALS_PATH`**: Path to RLHF signals database

#### **Default Configuration**
```python
DATABASE_URL = os.getenv(
    "DATABASE_URL", 
    "postgresql://postgres:postgres@postgres:5432/app_db"
)
ECHO = os.getenv("DATABASE_ECHO", "false").lower() == "true"
```

#### **Cascading Configuration**
The module integrates with the cascading configuration system:

```python
def get_database_url():
    """Get database URL from configuration."""
    from modules.cascading_config import CascadingConfigManager
    
    try:
        config_manager = CascadingConfigManager()
        system_settings = config_manager.get_all_settings_for_ecosystem(1)
        
        if "error" in system_settings:
            return os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
        
        return system_settings.get("database", {}).get("url") or os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
        
    except Exception as e:
        logger.warning(f"Failed to load database config from database: {e}")
        return os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
```

**Configuration Priority**:
1. Database-stored configuration (ecosystem 1)
2. Environment variable `DATABASE_URL`
3. Default PostgreSQL connection string

### 5. File Path Configuration

#### **Application Database Path**
```python
APP_DB_PATH = os.getenv(
    "APP_DB_PATH",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "app.db")
)
```

#### **RLHF Signals Path**
```python
SIGNALS_PATH = os.getenv(
    "SIGNALS_PATH",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "rlhf_signals.db")
)
```

## Database Schema

### **Core Tables**
The database includes comprehensive tables for the multi-tenant AI ecosystem:

- **`ecosystems`**: Multi-tenant ecosystem containers
- **`users`**: User accounts and profiles
- **`user_ecosystem_memberships`**: User-ecosystem relationships
- **`agents`**: AI agents with configurations
- **`conversations`**: Chat sessions and history
- **`messages`**: Individual messages with metadata
- **`tasks`**: Scheduled and executed tasks
- **`content`**: File uploads and management
- **`memory`**: Persistent memory storage
- **`file_records`**: File storage metadata
- **`ecosystem_api_keys`**: API key management per ecosystem

### **Relationships**
- Users belong to ecosystems via memberships
- Agents belong to ecosystems
- Conversations are scoped to agents and ecosystems
- Tasks can be ecosystem-scoped
- Content is associated with agents and ecosystems

## Connection Management

### **Connection Pooling**
The database uses SQLAlchemy's connection pooling for optimal performance:

#### **Pool Configuration**
- **Pool Size**: 10 persistent connections
- **Max Overflow**: 20 additional connections
- **Pre-ping**: Validates connections before use
- **Recycle**: 1-hour connection recycling
- **Timeout**: 30-second connection acquisition timeout

#### **Health Monitoring**
- **Pre-ping**: Prevents stale connection errors
- **Recycle**: Prevents long-running connection issues
- **Timeout**: Prevents indefinite blocking
- **Application Name**: Enables connection tracking in PostgreSQL

### **Error Handling**
The module includes comprehensive error handling:

```python
try:
    config_manager = CascadingConfigManager()
    system_settings = config_manager.get_all_settings_for_ecosystem(1)
    # Use database configuration
except Exception as e:
    logger.warning(f"Failed to load database config from database: {e}")
    # Fallback to environment variable
    return os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
```

## Usage Examples

### 1. FastAPI Dependency Usage
```python
from fastapi import Depends
from sqlalchemy.orm import Session
from modules.database import get_db
from modules.models import User

@app.get("/users")
def get_users(db: Session = Depends(get_db)):
    """Get all users using FastAPI dependency injection."""
    return db.query(User).all()

@app.post("/users")
def create_user(user_data: dict, db: Session = Depends(get_db)):
    """Create a new user with automatic session management."""
    user = User(**user_data)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
```

### 2. Background Task Usage
```python
from modules.database import get_db_session
from modules.models import Task

def process_background_tasks():
    """Process background tasks with manual session management."""
    for db in get_db_session():
        try:
            # Get pending tasks
            pending_tasks = db.query(Task).filter(Task.status == "pending").all()
            
            for task in pending_tasks:
                # Process task
                task.status = "processing"
                db.commit()
                
                # Execute task logic
                result = execute_task(task)
                
                # Update task status
                task.status = "completed"
                task.result = result
                db.commit()
                
        except Exception as e:
            db.rollback()
            logger.error(f"Error processing tasks: {e}")
        finally:
            break  # Exit generator
```

### 3. Database Initialization
```bash
# Production: Use Alembic migrations with frozen baseline
docker exec laborforge-dev-api-1 alembic upgrade head

# Tests: Base conftest.py handles schema creation via
# Base.metadata.create_all() in an isolated test schema
```

### 4. Configuration Management
```python
from modules.database import get_database_url

def get_current_database_config():
    """Get current database configuration."""
    db_url = get_database_url()
    print(f"Current database URL: {db_url}")
    
    # Parse connection details
    from sqlalchemy.engine import make_url
    parsed_url = make_url(db_url)
    
    return {
        "host": parsed_url.host,
        "port": parsed_url.port,
        "database": parsed_url.database,
        "username": parsed_url.username
    }
```

## Performance Considerations

### 1. Connection Pooling
- **Optimal Pool Size**: 10 connections for typical workloads
- **Overflow Handling**: 20 additional connections for peak loads
- **Connection Validation**: Pre-ping prevents stale connections
- **Automatic Recycling**: 1-hour recycling prevents long-running issues

### 2. Session Management
- **FastAPI Integration**: Automatic session lifecycle management
- **Manual Control**: Explicit session management for background tasks
- **Transaction Control**: Manual commit/rollback for complex operations
- **Resource Cleanup**: Automatic session cleanup in finally blocks

### 3. Configuration Optimization
- **Cascading Config**: Database configuration from ecosystem settings
- **Environment Fallback**: Environment variables as fallback
- **Default Values**: Sensible defaults for development
- **Error Handling**: Graceful fallback on configuration errors

## Security Considerations

### 1. Connection Security
- **SSL/TLS**: Configured via DATABASE_URL
- **Authentication**: Username/password authentication
- **Connection Timeout**: 10-second connection timeout
- **Application Identification**: Unique application name for tracking

### 2. Session Security
- **No Autocommit**: Explicit transaction control
- **Manual Flush**: Controlled data persistence
- **Session Isolation**: Each request gets its own session
- **Resource Cleanup**: Automatic session cleanup

### 3. Configuration Security
- **Environment Variables**: Secure configuration storage
- **Database Storage**: Encrypted configuration in database
- **Fallback Handling**: Secure fallback mechanisms
- **Error Logging**: Comprehensive error logging without sensitive data

## Monitoring and Logging

### 1. Connection Monitoring
- **Application Name**: Identifies connections in PostgreSQL logs
- **Connection Pooling**: Monitors pool usage and overflow
- **Health Checks**: Pre-ping validates connection health
- **Recycling**: Tracks connection recycling events

### 2. Error Logging
```python
logger = logging.getLogger(__name__)

# Configuration errors
logger.warning(f"Failed to load database config from database: {e}")

# Connection errors (handled by SQLAlchemy)
# Session errors (handled by application code)
```

### 3. Performance Monitoring
- **Connection Pool Metrics**: Pool size, overflow, timeouts
- **Query Performance**: SQL query logging (when enabled)
- **Session Lifecycle**: Session creation and cleanup tracking
- **Transaction Metrics**: Commit/rollback frequency

## Dependencies

### External Libraries
- **`sqlalchemy`**: Database ORM and engine management
- **`psycopg2`**: PostgreSQL database adapter
- **`os`**: Environment variable access
- **`logging`**: Error and debug logging

### Internal Modules
- **`modules.models`**: SQLAlchemy model definitions
- **`modules.base`**: Base class for all models
- **`modules.cascading_config`**: Configuration management

## Testing

### Unit Tests
- Test database engine configuration
- Test session management functions
- Test configuration loading and fallback
- Test database initialization

### Integration Tests
- Test FastAPI dependency injection
- Test background task session management
- Test connection pooling behavior
- Test error handling and recovery

### Performance Tests
- Test connection pool performance
- Test session creation overhead
- Test configuration loading performance
- Test database initialization time

## Maintenance

### Regular Tasks
- Monitor connection pool usage
- Review and optimize pool configuration
- Update database configuration as needed
- Monitor connection health and errors

### Monitoring
- Track connection pool metrics
- Monitor session lifecycle patterns
- Alert on connection errors
- Monitor configuration loading performance

## Future Enhancements

### Planned Features
- **Read Replicas**: Support for read-only database replicas
- **Connection Pooling**: Advanced pool configuration options
- **Health Checks**: Comprehensive database health monitoring
- **Migration Management**: Enhanced Alembic integration

### Performance Improvements
- **Connection Pooling**: Dynamic pool size adjustment
- **Query Optimization**: Query performance monitoring
- **Caching**: Database query result caching
- **Connection Multiplexing**: Advanced connection management

## Troubleshooting

### Common Issues

#### Connection Pool Exhaustion
```python
# Symptoms: "QueuePool limit of size X overflow Y reached"
# Solution: Increase pool_size or max_overflow
engine = create_engine(
    DATABASE_URL,
    pool_size=20,        # Increase pool size
    max_overflow=30      # Increase overflow
)
```

#### Stale Connections
```python
# Symptoms: "server closed the connection unexpectedly"
# Solution: Enable pre-ping (already enabled)
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True   # Validate connections
)
```

#### Configuration Errors
```python
# Symptoms: Database connection failures
# Solution: Check environment variables and fallback
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@postgres:5432/app_db")
```

### Debug Configuration
```python
# Enable SQL query logging
ECHO = True

# Check current configuration
print(f"Database URL: {DATABASE_URL}")
print(f"Echo mode: {ECHO}")
print(f"Pool size: {engine.pool.size()}")
print(f"Pool overflow: {engine.pool.overflow()}")
```
