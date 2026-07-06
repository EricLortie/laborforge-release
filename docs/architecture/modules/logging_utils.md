# Logging Utilities Module

## Overview

The `modules/logging_utils.py` module provides comprehensive logging capabilities for the LaborForge platform. It features structured logging with multi-tenant support, error categorization, performance tracking, and ecosystem isolation. This module is essential for monitoring, debugging, and maintaining the platform across multiple ecosystems.

## Purpose

This module handles:
- Structured logging with JSON format and comprehensive context
- Multi-tenant logging with ecosystem isolation
- Error categorization and severity assessment
- Performance metrics tracking and monitoring
- Request/response logging with correlation IDs
- Agent, conversation, and tool-specific event logging
- LLM provider integration and monitoring
- Tenant-specific log file management

## Key Components

### 1. Logging Enums and Categories

#### **Log Levels**
```python
class LogLevel(Enum):
    DEBUG = logging.DEBUG
    INFO = logging.INFO
    WARNING = logging.WARNING
    ERROR = logging.ERROR
    CRITICAL = logging.CRITICAL
```

#### **Error Categories**
```python
class ErrorCategory(Enum):
    CLIENT_ERROR = "client_error"          # 4xx errors
    SERVER_ERROR = "server_error"          # 5xx errors
    NETWORK_ERROR = "network_error"        # Connection issues
    TIMEOUT_ERROR = "timeout_error"        # Request timeouts
    VALIDATION_ERROR = "validation_error"  # Data validation issues
    AUTH_ERROR = "auth_error"              # Authentication issues
    PERMISSION_ERROR = "permission_error"  # Authorization issues
    RESOURCE_ERROR = "resource_error"      # Resource not found
    EXTERNAL_API_ERROR = "external_api_error"  # Third-party API issues
    DATABASE_ERROR = "database_error"      # Database issues
    AGENT_ERROR = "agent_error"            # Agent-related errors
    CONVERSATION_ERROR = "conversation_error"  # Conversation-related errors
    TOOL_ERROR = "tool_error"              # Tool-related errors
    LLM_ERROR = "llm_error"                # LLM-related errors
    PROVIDER_ERROR = "provider_error"      # Provider-specific errors
    RATE_LIMIT_ERROR = "rate_limit_error"  # Rate limiting issues
    QUOTA_ERROR = "quota_error"            # Quota exceeded
    CONFIGURATION_ERROR = "configuration_error"  # Configuration issues
    UNKNOWN_ERROR = "unknown_error"        # Uncategorized errors
```

#### **Event Categories**
```python
class EventCategory(Enum):
    AUTH = "auth"
    CONVERSATION = "conversation"
    AGENT = "agent"
    TOOL = "tool"
    LLM = "llm"
    DATABASE = "database"
    API = "api"
    PERFORMANCE = "performance"
    SYSTEM = "system"
    TENANT = "tenant"  # Tenant-specific events
```

#### **Error Severity Levels**
```python
class ErrorSeverity(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
```

### 2. Performance Metrics Tracking

#### **`PerformanceMetrics` Class**
**Purpose**: Track performance metrics for operations with comprehensive timing and context.

**Key Features**:
- Operation timing with start/end tracking
- Success/failure status tracking
- Error type categorization
- Context preservation
- JSON serialization for logging

**Usage**:
```python
metrics = PerformanceMetrics()
metrics.start("database_query", {"table": "users", "query_type": "select"})
# ... perform operation ...
metrics.end(success=True)
logger.log_performance(metrics)
```

**Methods**:
- `start(operation_name: str, context: Dict[str, Any] = None)`: Start timing operation
- `end(success: bool = True, error_type: Optional[str] = None)`: End timing and set status
- `to_dict() -> Dict[str, Any]`: Convert to dictionary for logging

### 3. Multi-Tenant Logger

#### **`MultiTenantLogger` Class**
**Purpose**: Enhanced logger with multi-tenant support and ecosystem isolation.

**Key Features**:
- **Ecosystem Isolation**: Separate log files per ecosystem
- **Context Tracking**: User, agent, conversation, and LLM context
- **Structured Logging**: JSON format with comprehensive metadata
- **Error Categorization**: Automatic error classification and severity assessment
- **Performance Tracking**: Built-in performance metrics logging
- **Tenant Management**: Ecosystem-specific log handlers and files

#### **Context Management**
```python
logger = MultiTenantLogger("api")

# Set tenant context
logger.set_tenant_context(
    tenant_id="tenant_123",
    ecosystem_id="1",
    ecosystem_name="LaborForge"
)

# Set user context
logger.set_user_context(user_id="user_456", ecosystem_id="1")

# Set agent context
logger.set_agent_context(
    agent_id="agent_789",
    conversation_id="conv_101",
    session_id="session_202"
)

# Set LLM context
logger.set_llm_context(provider="openai", model="gpt-4")
```

#### **Logging Methods**
```python
# Basic logging
logger.info("Operation completed", {"duration_ms": 150})
logger.warning("Rate limit approaching", {"current_usage": 80})
logger.error("Database connection failed", {"error_code": "DB001"})

# Error logging with categorization
try:
    # ... operation ...
except Exception as e:
    logger.log_error(e, {"operation": "user_creation"}, severity=ErrorSeverity.HIGH)

# Performance logging
metrics = PerformanceMetrics().start("api_call").end(success=True)
logger.log_performance(metrics)
```

### 4. Specialized Event Logging

#### **Conversation Event Logging**
```python
logger.log_conversation_event(
    "message_processed",
    "User message processed successfully",
    {
        "message_count": 5,
        "duration_ms": 1200,
        "memory_message_count": 20,
        "user_message": "Hello, how are you?",
        "agent_response": "I'm doing well, thank you!",
        "tokens_used": 150,
        "confidence": 0.95
    }
)
```

#### **Agent Event Logging**
```python
logger.log_agent_event(
    "agent_initialized",
    "Agent initialized with tools",
    {
        "agent_id": "agent_123",
        "tools": ["web_search", "calculator"],
        "temperature": 0.7,
        "model": "gpt-4"
    }
)
```

#### **Tool Event Logging**
```python
logger.log_tool_event(
    "tool_executed",
    "Web search tool executed",
    {
        "tool_name": "web_search",
        "input": "Python best practices",
        "output": "Search results...",
        "status": "success",
        "duration_ms": 500
    }
)
```

#### **LLM Event Logging**
```python
logger.log_llm_event(
    "llm_response_generated",
    "LLM response generated successfully",
    {
        "provider": "openai",
        "model": "gpt-4",
        "tokens": 150,
        "duration_ms": 800,
        "temperature": 0.7
    }
)
```

### 5. Decorators for Automatic Logging

#### **`@performance_logger` Decorator**
**Purpose**: Automatically log performance metrics for functions.

**Features**:
- Automatic timing of function execution
- Success/failure tracking
- Context extraction from function parameters
- Async and sync function support
- Error logging with context

**Usage**:
```python
@performance_logger("user_creation")
async def create_user(user_data: dict, user_id: str, ecosystem_id: str):
    # Function implementation
    return user

@performance_logger()  # Uses function name automatically
def process_data(data: list):
    # Function implementation
    return processed_data
```

#### **`@request_logger` Decorator**
**Purpose**: Log HTTP request/response details with tenant context.

**Features**:
- Request correlation ID generation
- Request details extraction (method, URL, headers)
- Response status tracking
- Error logging with request context
- Tenant context integration

**Usage**:
```python
@request_logger("api")
def handle_request(request: Request, user_id: str, ecosystem_id: str):
    # Request handling implementation
    return response
```

### 6. Error Categorization and Analysis

#### **Automatic Error Categorization**
The logger automatically categorizes errors based on:
- **HTTP Status Codes**: 4xx client errors, 5xx server errors
- **Error Message Analysis**: Keywords for specific error types
- **Exception Types**: Database, network, validation errors
- **Context Analysis**: Provider, agent, conversation context

#### **Error Severity Assessment**
```python
def _determine_severity(self, error_category: ErrorCategory) -> ErrorSeverity:
    critical_errors = [
        ErrorCategory.DATABASE_ERROR,
        ErrorCategory.EXTERNAL_API_ERROR,
        ErrorCategory.CONFIGURATION_ERROR
    ]
    high_errors = [
        ErrorCategory.SERVER_ERROR,
        ErrorCategory.AUTH_ERROR,
        ErrorCategory.PERMISSION_ERROR
    ]
    # ... severity mapping logic
```

#### **Retryability Assessment**
```python
def _is_retryable_error(self, error_category: ErrorCategory) -> bool:
    retryable_errors = [
        ErrorCategory.NETWORK_ERROR,
        ErrorCategory.TIMEOUT_ERROR,
        ErrorCategory.EXTERNAL_API_ERROR,
        ErrorCategory.RATE_LIMIT_ERROR,
        ErrorCategory.SERVER_ERROR
    ]
    return error_category in retryable_errors
```

#### **Suggested Actions**
```python
def _get_suggested_action(self, error_category: ErrorCategory) -> str:
    actions = {
        ErrorCategory.AUTH_ERROR: "Check authentication credentials",
        ErrorCategory.PERMISSION_ERROR: "Verify user permissions",
        ErrorCategory.VALIDATION_ERROR: "Review input data format",
        ErrorCategory.RATE_LIMIT_ERROR: "Wait before retrying",
        # ... more action mappings
    }
    return actions.get(error_category, "Review error details and try again")
```

### 7. Multi-Tenant Log File Management

#### **Ecosystem-Specific Logging**
```python
def _setup_ecosystem_handler(self, ecosystem_id: str, ecosystem_name: str = None):
    """Setup ecosystem-specific log handler"""
    if ecosystem_id not in self.tenant_handlers:
        # Create ecosystem-specific log file
        ecosystem_log_file = self.ecosystem_log_dir / f"ecosystem_{ecosystem_id}.log"
        
        # Create handler for this ecosystem
        handler = logging.FileHandler(ecosystem_log_file)
        handler.setFormatter(logging.Formatter(
            '%(asctime)s %(levelname)s %(name)s %(message)s'
        ))
        
        self.tenant_handlers[ecosystem_id] = handler
        self.logger.addHandler(handler)
```

#### **Directory Structure**
```
logs/
├── app.log                    # Main application log
├── ecosystems/                # Ecosystem-specific logs
│   ├── ecosystem_1.log       # Admin ecosystem logs
│   ├── ecosystem_2.log       # LaborForge ecosystem logs
│   └── context_1.json        # Detailed context for ecosystem 1
└── actions_2025-01-19.json   # Action logs
```

### 8. Global Logger Instances

#### **Pre-configured Loggers**
```python
# Global logger instances with tenant context support
api_logger = MultiTenantLogger("api")
db_logger = MultiTenantLogger("database")
provider_logger = MultiTenantLogger("providers")
chat_logger = MultiTenantLogger("chat")
agent_logger = MultiTenantLogger("agents")
tool_logger = MultiTenantLogger("tools")
llm_logger = MultiTenantLogger("llm")
tenant_logger = MultiTenantLogger("tenant")
```

#### **Logger Factory**
```python
def get_logger(name: str) -> MultiTenantLogger:
    """Get a logger instance by name with tenant context support"""
    return MultiTenantLogger(name)
```

## Log Entry Structure

### **Standard Log Entry**
```json
{
    "timestamp": "2025-01-19T10:30:45.123456",
    "level": 20,
    "message": "User authentication successful",
    "logger": "api",
    "category": "auth",
    "status_code": 200,
    "severity": "low",
    "request_id": "req_123456",
    "user_id": "user_789",
    "ecosystem_id": "1",
    "ecosystem_name": "LaborForge",
    "tenant_id": "tenant_123",
    "agent_id": "agent_456",
    "conversation_id": "conv_789",
    "session_id": "session_101",
    "provider": "openai",
    "model": "gpt-4",
    "log_id": "log_uuid_123",
    "has_details": true,
    "tenant_isolated": true,
    "duration_ms": 150,
    "success": true
}
```

### **Error Log Entry**
```json
{
    "timestamp": "2025-01-19T10:30:45.123456",
    "level": 40,
    "message": "Error occurred: database_error",
    "logger": "database",
    "category": "database",
    "severity": "critical",
    "request_id": "req_123456",
    "user_id": "user_789",
    "ecosystem_id": "1",
    "error_type": "database_error",
    "error_message": "Connection to database failed",
    "error_class": "ConnectionError",
    "traceback": "Traceback (most recent call last)...",
    "status_code": 500,
    "is_client_error": false,
    "is_server_error": true,
    "is_retryable": true,
    "suggested_action": "Check database connection"
}
```

### **Performance Log Entry**
```json
{
    "timestamp": "2025-01-19T10:30:45.123456",
    "level": 20,
    "message": "Performance: database_query",
    "logger": "database",
    "category": "performance",
    "request_id": "req_123456",
    "user_id": "user_789",
    "ecosystem_id": "1",
    "operation_name": "database_query",
    "duration_ms": 45.2,
    "success": true,
    "error_type": null,
    "context": {
        "table": "users",
        "query_type": "select",
        "rows_returned": 10
    }
}
```

## Usage Examples

### 1. Basic Logging Setup
```python
from modules.logging_utils import MultiTenantLogger, EventCategory, ErrorSeverity

# Create logger instance
logger = MultiTenantLogger("my_module")

# Set tenant context
logger.set_tenant_context(
    tenant_id="tenant_123",
    ecosystem_id="1",
    ecosystem_name="LaborForge"
)

# Basic logging
logger.info("Module initialized successfully")
logger.warning("Configuration value missing, using default")
logger.error("Failed to connect to external service")
```

### 2. Error Logging with Categorization
```python
try:
    # Database operation
    result = db.query(User).filter(User.id == user_id).first()
    if not result:
        raise ValueError("User not found")
except Exception as e:
    logger.log_error(
        e,
        context={"user_id": user_id, "operation": "user_lookup"},
        user_id=user_id,
        ecosystem_id="1",
        category=EventCategory.DATABASE,
        severity=ErrorSeverity.HIGH
    )
```

### 3. Performance Monitoring
```python
from modules.logging_utils import PerformanceMetrics

# Manual performance tracking
metrics = PerformanceMetrics()
metrics.start("user_creation", {"user_type": "admin"})

try:
    # Create user operation
    user = create_user(user_data)
    metrics.end(success=True)
    logger.log_performance(metrics)
except Exception as e:
    metrics.end(success=False, error_type=e.__class__.__name__)
    logger.log_performance(metrics)
    raise
```

### 4. Decorator Usage
```python
from modules.logging_utils import performance_logger, request_logger

@performance_logger("user_authentication")
async def authenticate_user(user_id: str, ecosystem_id: str, credentials: dict):
    """Authenticate user with performance logging"""
    # Authentication logic
    return auth_result

@request_logger("api")
def handle_api_request(request: Request, user_id: str, ecosystem_id: str):
    """Handle API request with request logging"""
    # Request handling logic
    return response
```

### 5. Conversation Event Logging
```python
# Log conversation events
logger.log_conversation_event(
    "message_processed",
    "User message processed with agent response",
    {
        "message_count": 5,
        "duration_ms": 1200,
        "memory_message_count": 20,
        "user_message": "What's the weather like?",
        "agent_response": "I can help you check the weather...",
        "tokens_used": 150,
        "confidence": 0.95,
        "agent_name": "Weather Assistant",
        "tools_used": ["web_search"]
    }
)
```

### 6. Agent Event Logging
```python
# Log agent initialization
logger.log_agent_event(
    "agent_initialized",
    "Agent initialized with configuration",
    {
        "agent_id": "agent_123",
        "agent_name": "Customer Support Agent",
        "tools": ["knowledge_base", "ticket_system"],
        "temperature": 0.7,
        "model": "gpt-4",
        "confidence_threshold": 0.85
    }
)
```

### 7. Tool Event Logging
```python
# Log tool execution
logger.log_tool_event(
    "tool_executed",
    "Web search tool executed successfully",
    {
        "tool_name": "web_search",
        "input": "Python best practices 2025",
        "output": "Search results with 10 articles...",
        "status": "success",
        "duration_ms": 500,
        "results_count": 10
    }
)
```

### 8. LLM Event Logging
```python
# Log LLM interactions
logger.log_llm_event(
    "llm_response_generated",
    "LLM response generated successfully",
    {
        "provider": "openai",
        "model": "gpt-4",
        "tokens_used": 150,
        "duration_ms": 800,
        "temperature": 0.7,
        "max_tokens": 1000,
        "response_length": 500
    }
)
```

## Integration with Other Modules

### 1. Database Integration
```python
# Database operations with logging
from modules.database import get_db
from modules.logging_utils import db_logger

def get_user_by_id(user_id: str, ecosystem_id: str):
    db_logger.set_tenant_context(ecosystem_id=ecosystem_id)
    
    try:
        for db in get_db():
            user = db.query(User).filter(User.id == user_id).first()
            db_logger.info("User retrieved successfully", {"user_id": user_id})
            return user
    except Exception as e:
        db_logger.log_error(e, {"user_id": user_id}, ecosystem_id=ecosystem_id)
        raise
```

### 2. API Integration
```python
# API endpoints with logging
from fastapi import APIRouter, Depends
from modules.logging_utils import api_logger

router = APIRouter()

@router.get("/users/{user_id}")
def get_user(user_id: str, current_user: User = Depends(get_current_user)):
    api_logger.set_tenant_context(
        ecosystem_id=current_user.ecosystem_id,
        ecosystem_name=current_user.ecosystem.name
    )
    
    api_logger.info("User retrieval requested", {"user_id": user_id})
    # ... implementation
```

### 3. Agent Integration
```python
# Agent operations with logging
from modules.logging_utils import agent_logger

class Agent:
    def __init__(self, agent_id: str, ecosystem_id: str):
        self.agent_id = agent_id
        self.ecosystem_id = ecosystem_id
        agent_logger.set_tenant_context(ecosystem_id=ecosystem_id)
    
    def process_message(self, message: str):
        agent_logger.log_agent_event(
            "message_processing_started",
            "Agent started processing user message",
            {"message_length": len(message)}
        )
        # ... processing logic
```

## Performance Considerations

### 1. Log File Management
- **Ecosystem Isolation**: Separate log files prevent cross-tenant data leakage
- **Log Rotation**: Implement log rotation to prevent disk space issues
- **Compression**: Compress old log files to save space
- **Cleanup**: Regular cleanup of old log files

### 2. Memory Usage
- **Context Storage**: Detailed context stored separately to reduce memory usage
- **Lazy Loading**: Context loaded only when needed
- **JSON Serialization**: Efficient JSON serialization for log entries

### 3. I/O Optimization
- **Async Logging**: Consider async logging for high-throughput scenarios
- **Batch Logging**: Batch multiple log entries for efficiency
- **Buffering**: Use log buffering to reduce I/O operations

## Security Considerations

### 1. Data Privacy
- **Sensitive Data**: Avoid logging sensitive information (passwords, API keys)
- **PII Protection**: Mask or exclude personally identifiable information
- **Tenant Isolation**: Ensure ecosystem-specific logs don't leak data

### 2. Access Control
- **Log File Permissions**: Restrict access to log files
- **Ecosystem Access**: Users can only access their ecosystem's logs
- **Audit Trail**: Log access to log files for security monitoring

### 3. Data Retention
- **Retention Policies**: Implement log retention policies
- **Secure Deletion**: Securely delete old log files
- **Compliance**: Ensure logging meets compliance requirements

## Monitoring and Alerting

### 1. Error Monitoring
- **Error Rates**: Monitor error rates by category and ecosystem
- **Severity Alerts**: Alert on critical and high-severity errors
- **Trend Analysis**: Track error trends over time

### 2. Performance Monitoring
- **Response Times**: Monitor operation response times
- **Throughput**: Track operations per second
- **Resource Usage**: Monitor logging resource usage

### 3. Health Checks
- **Log File Health**: Monitor log file sizes and rotation
- **Logger Health**: Check logger initialization and configuration
- **Storage Health**: Monitor log storage capacity

## Dependencies

### External Libraries
- **`logging`**: Python standard logging library
- **`json`**: JSON serialization
- **`uuid`**: Unique identifier generation
- **`pathlib`**: File path management
- **`datetime`**: Timestamp handling
- **`traceback`**: Exception traceback formatting
- **`asyncio`**: Async function support
- **`functools`**: Decorator utilities

### Internal Modules
- **`modules.models`**: Database models for context
- **`modules.database`**: Database operations
- **`modules.cascading_config`**: Configuration management

## Testing

### Unit Tests
- Test error categorization logic
- Test performance metrics tracking
- Test log entry formatting
- Test tenant context management
- Test decorator functionality

### Integration Tests
- Test ecosystem-specific logging
- Test error logging with context
- Test performance logging integration
- Test decorator integration with functions

### Performance Tests
- Test logging performance under load
- Test memory usage with large contexts
- Test I/O performance with high log volume

## Maintenance

### Regular Tasks
- Monitor log file sizes and rotation
- Review error categorization accuracy
- Update error severity mappings
- Clean up old log files and contexts
- Review and update suggested actions

### Monitoring
- Track logging performance metrics
- Monitor error rates and patterns
- Alert on critical errors
- Monitor log storage usage

## Future Enhancements

### Planned Features
- **Real-time Log Streaming**: Stream logs to external systems
- **Advanced Analytics**: Log analysis and insights
- **Custom Dashboards**: Log visualization dashboards
- **Machine Learning**: Anomaly detection in logs
- **Distributed Logging**: Support for distributed systems

### Performance Improvements
- **Async Logging**: Full async logging support
- **Log Compression**: Real-time log compression
- **Batch Processing**: Batch log processing
- **Caching**: Log entry caching for performance
