# Enhanced Logging and Error Handling Guide

## Overview

This guide covers the comprehensive logging and error handling system implemented for the LaborForge autonomous AI ecosystem. The system provides structured logging, error categorization, performance tracking, and user-friendly error reporting.

## Features

### Backend Logging (`modules/logging_utils.py`)

#### Structured Logging
- **JSON-formatted logs** with timestamps, levels, and context
- **Request ID correlation** across all log entries
- **Error categorization** (500 vs 200 vs other status codes)
- **Performance metrics** tracking

#### Error Categories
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
    UNKNOWN_ERROR = "unknown_error"    # Uncategorized errors
```

#### Usage Examples

```python
from modules.logging_utils import get_logger, performance_logger

# Get a logger
logger = get_logger("my_module")

# Basic logging
logger.info("Operation started", {"user_id": 123, "action": "create"})
logger.error("Database connection failed", {"retry_count": 3})

# Error logging with categorization
try:
    # Some operation
    pass
except Exception as e:
    logger.log_error(e, {"context": "user_creation", "user_id": 123})

# Performance logging
@performance_logger("database_query")
def query_database():
    # Database operation
    pass
```

### Frontend Error Handling (`frontend/src/utils/errorHandling.ts`)

#### Error Categorization
```typescript
export enum ErrorCategory {
  NETWORK_ERROR = 'network_error',
  TIMEOUT_ERROR = 'timeout_error',
  CLIENT_ERROR = 'client_error',
  SERVER_ERROR = 'server_error',
  AUTH_ERROR = 'auth_error',
  PERMISSION_ERROR = 'permission_error',
  VALIDATION_ERROR = 'validation_error',
  RESOURCE_ERROR = 'resource_error',
  UNKNOWN_ERROR = 'unknown_error'
}
```

#### Usage Examples

```typescript
import { extractErrorInfo, logError, handleAsyncError } from '../utils/errorHandling'

// Extract error information
const errorInfo = extractErrorInfo(error)
console.log('Error category:', errorInfo.category)
console.log('User message:', errorInfo.userFriendlyMessage)

// Log errors with context
logError(error, { component: 'ChatWindow', action: 'send_message' })

// Handle async operations
const { data, error } = await handleAsyncError(
  () => api.sendMessage(message),
  { component: 'ChatWindow' }
)
```

### Middleware (`modules/middleware.py`)

#### Request/Response Logging
- **Automatic request ID generation**
- **Performance tracking** for all requests
- **Error categorization** and logging
- **CORS logging** for debugging cross-origin issues

#### Usage
```python
from modules.middleware import setup_middleware

# In your FastAPI app
app = FastAPI()
setup_middleware(app)
```

## Log Analysis

### Differentiating 500 vs 200 vs Other Status Codes

#### 500 (Server Errors)
- **Category**: `SERVER_ERROR`
- **Retryable**: Yes (with exponential backoff)
- **User Message**: "Server error occurred. Please try again later."
- **Log Level**: ERROR
- **Examples**: Database connection failures, external API errors

#### 200 (Success)
- **Category**: Success (no error)
- **Log Level**: INFO
- **Performance**: Tracked for monitoring

#### 4xx (Client Errors)
- **Category**: `CLIENT_ERROR`, `VALIDATION_ERROR`, `AUTH_ERROR`, etc.
- **Retryable**: No (client should fix the request)
- **User Message**: Specific to error type
- **Log Level**: WARNING

### Error Response Format

```json
{
  "error": "Database connection failed",
  "error_type": "server_error",
  "status_code": 500,
  "path": "/api/agents",
  "request_id": "req-12345",
  "timestamp": "2024-01-15T10:30:00Z"
}
```

## Logging Dashboard

### Features
- **Real-time log viewing** with filtering
- **Error statistics** by category and status code
- **Performance metrics** (response times, success rates)
- **Search and filter** capabilities
- **Export logs** for analysis

### Access
Navigate to `/logs` in the application to view the logging dashboard.

## Best Practices

### Backend Logging

1. **Use structured logging**
   ```python
   logger.info("User action", {
       "user_id": user.id,
       "action": "login",
       "ip_address": request.client.host
   })
   ```

2. **Categorize errors properly**
   ```python
   try:
       # Operation
       pass
   except DatabaseError as e:
       logger.log_error(e, {"context": "user_creation"})
   except ValidationError as e:
       logger.log_error(e, {"context": "form_validation"})
   ```

3. **Track performance for slow operations**
   ```python
   @performance_logger("llm_request")
   def call_llm(prompt):
       # LLM call
       pass
   ```

### Frontend Error Handling

1. **Use error categorization**
   ```typescript
   const errorInfo = extractErrorInfo(error)
   if (errorInfo.category === ErrorCategory.SERVER_ERROR) {
     // Show retry option
   }
   ```

2. **Provide user-friendly messages**
   ```typescript
   const userMessage = getUserFriendlyMessage(error)
   setError(userMessage)
   ```

3. **Log errors with context**
   ```typescript
   logError(error, {
     component: 'ChatWindow',
     action: 'send_message',
     message_length: message.length
   })
   ```

## Configuration

### Log Levels
- **DEBUG**: Detailed information for debugging
- **INFO**: General information about application flow
- **WARNING**: Something unexpected happened but the application can continue
- **ERROR**: Something failed and needs attention
- **CRITICAL**: Application cannot continue

### Log Rotation
- **Max file size**: 10MB
- **Backup count**: 5 files
- **Location**: `logs/app.log`

## Monitoring and Alerting

### Key Metrics to Monitor
1. **Error rate** by category
2. **Response time** percentiles
3. **Success rate** by endpoint
4. **Database connection** failures
5. **External API** failures

### Alerting Rules
- **Error rate > 5%** for 5 minutes
- **Response time > 10s** for 50% of requests
- **Database errors > 10** in 1 minute
- **External API failures > 20** in 5 minutes

## Troubleshooting

### Common Issues

1. **High 500 error rate**
   - Check database connectivity
   - Monitor external API health
   - Review application logs for stack traces

2. **Slow response times**
   - Check database query performance
   - Monitor LLM provider response times
   - Review network connectivity

3. **Authentication errors**
   - Verify API keys are valid
   - Check token expiration
   - Review CORS configuration

### Debug Commands

```bash
# View recent logs
tail -f logs/app.log

# Search for errors
grep "ERROR" logs/app.log

# Search for specific request ID
grep "req-12345" logs/app.log

# Count errors by category
grep "error_type" logs/app.log | jq '.error_type' | sort | uniq -c
```

## Integration with External Services

### Error Reporting Services
The logging system can be easily integrated with:
- **Sentry** for error tracking
- **LogRocket** for session replay
- **DataDog** for monitoring
- **New Relic** for performance monitoring

### Example Sentry Integration
```python
import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration

sentry_sdk.init(
    dsn="your-sentry-dsn",
    integrations=[FastApiIntegration()],
    traces_sample_rate=1.0,
)
```

## Performance Considerations

1. **Async logging** for high-throughput applications
2. **Log batching** to reduce I/O overhead
3. **Structured logging** for easier parsing
4. **Request ID correlation** for distributed tracing

## Security Considerations

1. **Sanitize sensitive data** before logging
2. **Rotate log files** regularly
3. **Limit log retention** based on compliance requirements
4. **Encrypt log files** in transit and at rest

## Future Enhancements

1. **Distributed tracing** with OpenTelemetry
2. **Real-time log streaming** to external services
3. **Machine learning** for anomaly detection
4. **Automated error resolution** suggestions
5. **Integration with monitoring** platforms 