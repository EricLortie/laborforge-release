# Enhanced Multi-Tenant Logging System

## Overview

The LaborForge logging system has been significantly enhanced to support multi-tenant operations with comprehensive error categorization, tenant isolation, and detailed analytics. This system provides scalable, detailed, robust, and consistent error viewing capabilities for different tenant ecosystems.

## Key Improvements

### 1. **Multi-Tenant Architecture**

#### **Tenant Isolation**
- **Ecosystem-specific log files**: Each ecosystem gets its own log file (`logs/ecosystems/ecosystem_{id}.log`)
- **Context isolation**: Detailed context stored separately per ecosystem (`logs/ecosystems/context_{id}.json`)
- **Access control**: Users can only view logs for ecosystems they have access to

#### **Enhanced Context Tracking**
```python
# New tenant context fields
tenant_id: str = None
ecosystem_name: str = None
tenant_isolated: bool = False  # Flag for tenant-specific logging
```

### 2. **Comprehensive Error Categorization**

#### **Enhanced Error Categories**
```python
class ErrorCategory(Enum):
    CLIENT_ERROR = "client_error"      # 4xx errors
    SERVER_ERROR = "server_error"      # 5xx errors
    NETWORK_ERROR = "network_error"    # Connection issues
    TIMEOUT_ERROR = "timeout_error"    # Request timeouts
    VALIDATION_ERROR = "validation_error"  # Data validation issues
    AUTH_ERROR = "auth_error"          # Authentication issues
    PERMISSION_ERROR = "permission_error"  # Authorization issues
    RESOURCE_ERROR = "resource_error"  # Resource not found
    EXTERNAL_API_ERROR = "external_api_error"  # Third-party API issues
    DATABASE_ERROR = "database_error"  # Database issues
    AGENT_ERROR = "agent_error"        # Agent-related errors
    CONVERSATION_ERROR = "conversation_error"  # Conversation-related errors
    TOOL_ERROR = "tool_error"          # Tool-related errors
    LLM_ERROR = "llm_error"           # LLM-related errors
    PROVIDER_ERROR = "provider_error"  # Provider-specific errors
    RATE_LIMIT_ERROR = "rate_limit_error"  # Rate limiting issues
    QUOTA_ERROR = "quota_error"        # Quota exceeded
    CONFIGURATION_ERROR = "configuration_error"  # Configuration issues
    UNKNOWN_ERROR = "unknown_error"    # Uncategorized errors
```

#### **Error Severity Levels**
```python
class ErrorSeverity(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
```

### 3. **Enhanced Error Analysis**

#### **Automatic Error Classification**
- **Pattern-based detection**: Analyzes error messages for specific keywords
- **HTTP status code mapping**: Automatically categorizes based on status codes
- **Provider-specific detection**: Identifies errors from specific LLM providers

#### **Retry Logic Intelligence**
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
        ErrorCategory.RESOURCE_ERROR: "Check if resource exists",
        ErrorCategory.RATE_LIMIT_ERROR: "Wait before retrying",
        ErrorCategory.QUOTA_ERROR: "Check usage limits",
        ErrorCategory.CONFIGURATION_ERROR: "Review system configuration",
        # ... more actions
    }
    return actions.get(error_category, "Review error details and try again")
```

### 4. **API Endpoints for Tenant-Specific Error Viewing**

#### **Core Endpoints**
```python
# Get tenant-specific error logs with filtering
GET /api/logging/tenant/{ecosystem_id}/errors

# Get error summary with trend analysis
GET /api/logging/tenant/{ecosystem_id}/errors/summary

# Get detailed context for specific error
GET /api/logging/tenant/{ecosystem_id}/errors/{log_id}/details

# Get error trends and patterns
GET /api/logging/tenant/{ecosystem_id}/errors/trends

# Get actionable errors requiring attention
GET /api/logging/tenant/{ecosystem_id}/errors/actionable
```

#### **Query Parameters**
- `start_date`: Filter by start date
- `end_date`: Filter by end date
- `error_category`: Filter by error category
- `severity`: Filter by error severity
- `limit`: Number of logs to return
- `offset`: Pagination offset
- `days`: Analysis period for trends

### 5. **Frontend Dashboard**

#### **TenantLoggingDashboard Component**
- **Real-time error monitoring**: Live updates of error counts and trends
- **Advanced filtering**: Filter by category, severity, date range
- **Visual analytics**: Charts for error trends, categories, and patterns
- **Actionable insights**: Highlight errors requiring immediate attention
- **Detailed error viewing**: Modal dialogs with comprehensive error context

#### **Key Features**
- **Summary cards**: Total errors, critical errors, retryable errors, actionable issues
- **Interactive charts**: Line charts for trends, pie charts for categories, bar charts for patterns
- **Filterable tables**: Sortable and filterable error logs
- **Detail dialogs**: Comprehensive error context with expandable sections

### 6. **Log Structure and Context**

#### **Enhanced Log Entry Format**
```json
{
  "timestamp": "2024-01-15T10:30:00Z",
  "level": 40,
  "message": "Error occurred: database_error",
  "logger": "api",
  "category": "system",
  "status_code": 500,
  "severity": "critical",
  "request_id": "req-12345",
  "user_id": 123,
  "ecosystem_id": 1,
  "ecosystem_name": "LaborForge",
  "tenant_id": "tenant-123",
  "agent_id": 456,
  "conversation_id": 789,
  "session_id": "session-abc",
  "provider": "openai",
  "model": "gpt-4",
  "log_id": "log-uuid",
  "has_details": true,
  "tenant_isolated": true,
  "error_type": "database_error",
  "error_message": "Connection failed",
  "error_class": "DatabaseError",
  "traceback": "...",
  "is_client_error": false,
  "is_server_error": true,
  "is_retryable": true,
  "suggested_action": "Check database connection"
}
```

#### **Detailed Context Storage**
```json
{
  "log_id": "log-uuid",
  "timestamp": "2024-01-15T10:30:00Z",
  "ecosystem_id": 1,
  "context": {
    "event_type": "conversation_error",
    "original_message": "Error in streaming conversation",
    "conversation_context": {
      "conversation_id": 789,
      "session_id": "session-abc",
      "agent_id": 456,
      "user_id": 123,
      "ecosystem_id": 1,
      "ecosystem_name": "LaborForge"
    },
    "llm_context": {
      "provider": "openai",
      "model": "gpt-4",
      "temperature": 0.7,
      "max_tokens": 1000,
      "tokens_used": 150,
      "response_time_ms": 2500
    },
    "agent_context": {
      "agent_name": "Research Assistant",
      "agent_persona": "Helpful research assistant",
      "agent_capabilities": ["web_search", "document_analysis"],
      "agent_tools": ["web_search", "file_reader"],
      "agent_confidence": 0.85
    },
    "performance_metrics": {
      "duration_ms": 3000,
      "llm_response_time": 2500,
      "memory_load_time": 200,
      "total_tokens": 150,
      "success": false
    }
  }
}
```

## Best Practices

### 1. **Error Logging Guidelines**

#### **Consistent Error Messages**
```python
# Good: Descriptive and actionable
logger.log_error(e, {
    "context": "user_creation",
    "user_id": user.id,
    "action": "create_user"
})

# Bad: Generic and unhelpful
logger.error("Error occurred")
```

#### **Appropriate Severity Levels**
```python
# Critical: System-breaking issues
logger.log_error(e, severity=ErrorSeverity.CRITICAL)

# High: Important but not system-breaking
logger.log_error(e, severity=ErrorSeverity.HIGH)

# Medium: Expected issues with retry logic
logger.log_error(e, severity=ErrorSeverity.MEDIUM)

# Low: Minor issues, warnings
logger.log_error(e, severity=ErrorSeverity.LOW)
```

### 2. **Tenant Isolation Best Practices**

#### **Always Set Tenant Context**
```python
# Set tenant context early in request processing
logger.set_tenant_context(
    tenant_id=user.tenant_id,
    ecosystem_id=ecosystem.id,
    ecosystem_name=ecosystem.name
)
```

#### **Validate Access Control**
```python
# Always verify user has access to ecosystem
if ecosystem_id not in [e.id for e in user.ecosystems]:
    raise HTTPException(status_code=403, detail="Access denied")
```

### 3. **Performance Considerations**

#### **Efficient Log Processing**
- **Streaming logs**: Process logs in real-time rather than batch processing
- **Indexed queries**: Use database indexes for log queries
- **Compression**: Compress old log files to save space
- **Rotation**: Implement log rotation to prevent file size issues

#### **Memory Management**
```python
# Use generators for large log files
def process_logs_streaming(log_file_path: str):
    with open(log_file_path, 'r') as f:
        for line in f:
            if line.strip().startswith('{'):
                yield json.loads(line.strip())
```

### 4. **Security Considerations**

#### **Sensitive Data Handling**
```python
# Sanitize sensitive data before logging
def sanitize_for_logging(data: Dict[str, Any]) -> Dict[str, Any]:
    sensitive_fields = ['password', 'api_key', 'token', 'secret']
    sanitized = data.copy()
    for field in sensitive_fields:
        if field in sanitized:
            sanitized[field] = '***REDACTED***'
    return sanitized
```

#### **Access Control**
- **Tenant isolation**: Ensure users can only access their ecosystem logs
- **Audit trails**: Log all access attempts to log viewing endpoints
- **Rate limiting**: Implement rate limiting on log viewing endpoints

## Implementation Examples

### 1. **Basic Error Logging**
```python
from modules.logging_utils import get_logger

logger = get_logger("my_module")

try:
    # Some operation
    result = perform_operation()
except Exception as e:
    logger.log_error(e, {
        "context": "operation_name",
        "user_id": user.id,
        "ecosystem_id": ecosystem.id
    }, user_id=user.id, ecosystem_id=ecosystem.id)
```

### 2. **Performance Logging**
```python
from modules.logging_utils import performance_logger

@performance_logger("database_query")
def query_database(user_id: int, ecosystem_id: int):
    # Database operation
    pass
```

### 3. **Conversation Event Logging**
```python
logger.log_conversation_event(
    "message_sent",
    "User message processed successfully",
    {
        "message_count": 5,
        "duration_ms": 1500,
        "tokens_used": 250,
        "agent_response": "I understand your request..."
    }
)
```

### 4. **Frontend Integration**
```typescript
import { TenantLoggingDashboard } from '../components/TenantLoggingDashboard';

// In your ecosystem management component
<TenantLoggingDashboard 
  ecosystemId={ecosystem.id}
  ecosystemName={ecosystem.name}
/>
```

## Monitoring and Alerting

### 1. **Error Rate Monitoring**
```python
# Monitor error rates by ecosystem
def get_error_rate(ecosystem_id: int, time_window: timedelta) -> float:
    end_time = datetime.now()
    start_time = end_time - time_window
    
    error_count = 0
    total_requests = 0
    
    # Count errors and total requests in time window
    # Return error rate as percentage
    return (error_count / total_requests) * 100 if total_requests > 0 else 0
```

### 2. **Critical Error Alerts**
```python
# Alert on critical errors
def check_critical_errors(ecosystem_id: int):
    critical_errors = get_critical_errors(ecosystem_id, hours=1)
    if len(critical_errors) > 5:
        send_alert(f"High critical error rate for ecosystem {ecosystem_id}")
```

### 3. **Trend Analysis**
```python
# Analyze error trends
def analyze_error_trends(ecosystem_id: int, days: int = 7):
    trends = get_error_trends(ecosystem_id, days)
    
    # Check for increasing error rates
    if trends['error_rate_increasing']:
        send_alert(f"Increasing error rate detected for ecosystem {ecosystem_id}")
    
    # Check for new error types
    if trends['new_error_types']:
        send_alert(f"New error types detected for ecosystem {ecosystem_id}")
```

## Future Enhancements

### 1. **Machine Learning Integration**
- **Anomaly detection**: Use ML to detect unusual error patterns
- **Predictive analytics**: Predict potential issues before they occur
- **Automated categorization**: Improve error categorization with ML

### 2. **Advanced Analytics**
- **Error correlation**: Find relationships between different error types
- **Impact analysis**: Measure business impact of different errors
- **Root cause analysis**: Automated root cause identification

### 3. **Integration Capabilities**
- **External monitoring**: Integration with external monitoring tools
- **Alert systems**: Integration with PagerDuty, Slack, etc.
- **Metrics export**: Export to Prometheus, Grafana, etc.

### 4. **Enhanced UI Features**
- **Real-time updates**: WebSocket-based real-time log updates
- **Advanced filtering**: More sophisticated filtering options
- **Export capabilities**: Export logs in various formats
- **Custom dashboards**: User-configurable dashboard layouts

## Conclusion

The enhanced multi-tenant logging system provides a robust foundation for error monitoring and analysis in the LaborForge platform. With comprehensive error categorization, tenant isolation, and detailed analytics, tenants can effectively monitor and troubleshoot issues specific to their ecosystems while maintaining security and performance.

The system is designed to be scalable, maintainable, and extensible, allowing for future enhancements as the platform grows and evolves. 