# Middleware Module

## Overview

The `modules/middleware.py` module provides FastAPI middleware components for enhanced error handling, request/response logging, and CORS management. It integrates with the logging utilities to provide comprehensive request tracking and error categorization across the LaborForge platform.

## Purpose

This module handles:
- Request/response logging with performance tracking
- Centralized error handling and categorization
- CORS handling with logging for debugging
- Request ID generation and correlation
- User and ecosystem context extraction from headers
- Performance metrics collection for API endpoints

## Key Components

### 1. LoggingMiddleware

#### **Purpose**
Comprehensive request/response logging with performance tracking and user context extraction.

#### **Key Features**
- **Request ID Generation**: Unique UUID for each request
- **User Context Extraction**: Extracts user and ecosystem IDs from headers
- **Performance Tracking**: Measures request duration and success/failure
- **Request/Response Logging**: Detailed logging of request and response information
- **Health Check Filtering**: Skips verbose logging for `/health` endpoints

#### **Implementation**
```python
class LoggingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.logger = StructuredLogger("middleware")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Skip verbose logging for health checks
        if request.url.path == "/health":
            response = await call_next(request)
            return response
        
        # Generate request ID and set context
        request_id = str(uuid.uuid4())
        self.logger.set_request_id(request_id)
        
        # Extract user/ecosystem context from headers
        user_id = request.headers.get("X-User-ID")
        ecosystem_id = request.headers.get("X-Ecosystem-ID")
        self.logger.set_user_context(user_id, ecosystem_id)
        
        # Start performance tracking
        metrics = PerformanceMetrics().start(f"{request.method} {request.url.path}")
        
        # Log request details
        request_info = {
            "method": request.method,
            "url": str(request.url),
            "path": request.url.path,
            "query_params": dict(request.query_params),
            "headers": dict(request.headers),
            "client_ip": request.client.host if request.client else None,
            "user_agent": request.headers.get("user-agent")
        }
        
        self.logger.info("Request started", {
            "request_id": request_id,
            "request_info": request_info
        }, user_id, ecosystem_id)
        
        try:
            # Process request
            response = await call_next(request)
            
            # Log response details
            response_info = {
                "status_code": response.status_code,
                "headers": dict(response.headers),
                "is_success": 200 <= response.status_code < 300,
                "is_client_error": 400 <= response.status_code < 500,
                "is_server_error": 500 <= response.status_code < 600
            }
            
            metrics.end(success=response_info["is_success"])
            self.logger.log_performance(metrics)
            
            self.logger.info("Request completed", {
                "request_id": request_id,
                "response_info": response_info,
                "duration_ms": metrics.duration_ms
            }, user_id, ecosystem_id)
            
            return response
            
        except Exception as e:
            # Log error details
            metrics.end(success=False, error_type=e.__class__.__name__)
            self.logger.log_performance(metrics)
            self.logger.log_error(e, {
                "request_id": request_id,
                "request_info": request_info
            }, user_id, ecosystem_id)
            raise
```

#### **Request Information Logged**
- **Method**: HTTP method (GET, POST, PUT, DELETE, etc.)
- **URL**: Complete request URL
- **Path**: Request path
- **Query Parameters**: URL query parameters
- **Headers**: All request headers
- **Client IP**: Client IP address
- **User Agent**: Client user agent string

#### **Response Information Logged**
- **Status Code**: HTTP response status code
- **Headers**: Response headers
- **Success Classification**: Boolean success indicator
- **Error Classification**: Client error vs server error flags
- **Duration**: Request processing time in milliseconds

### 2. ErrorHandlingMiddleware

#### **Purpose**
Centralized error handling and categorization with structured error responses.

#### **Key Features**
- **HTTP Exception Handling**: Handles FastAPI HTTP exceptions
- **Unexpected Exception Handling**: Catches and handles unexpected exceptions
- **Error Categorization**: Categorizes errors by type and status code
- **Structured Error Responses**: Returns consistent JSON error responses
- **Error Logging**: Logs all errors with context and categorization

#### **Implementation**
```python
class ErrorHandlingMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp):
        super().__init__(app)
        self.logger = StructuredLogger("error_handler")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        user_id = request.headers.get("X-User-ID")
        ecosystem_id = request.headers.get("X-Ecosystem-ID")
        self.logger.set_user_context(user_id, ecosystem_id)
        
        try:
            response = await call_next(request)
            return response

        except HTTPException as e:
            # Handle FastAPI HTTP exceptions
            self.logger.log_error(e, {
                "endpoint": request.url.path,
                "method": request.method,
                "status_code": e.status_code
            }, user_id, ecosystem_id)

            return JSONResponse(
                status_code=e.status_code,
                content={
                    "error": e.detail,
                    "error_type": self._categorize_http_error(e.status_code),
                    "status_code": e.status_code,
                    "path": request.url.path
                }
            )

        except Exception as e:
            # Handle unexpected exceptions
            self.logger.log_error(e, {
                "endpoint": request.url.path,
                "method": request.method,
                "unexpected": True
            }, user_id, ecosystem_id)

            return JSONResponse(
                status_code=500,
                content={
                    "error": "Internal server error",
                    "error_type": "server_error",
                    "status_code": 500,
                    "path": request.url.path
                }
            )
```

#### **Error Categorization**
```python
def _categorize_http_error(self, status_code: int) -> str:
    """Categorize HTTP error codes"""
    if 400 <= status_code < 500:
        if status_code == 401:
            return "auth_error"
        elif status_code == 403:
            return "permission_error"
        elif status_code == 404:
            return "resource_error"
        elif status_code == 422:
            return "validation_error"
        else:
            return "client_error"
    elif 500 <= status_code < 600:
        return "server_error"
    else:
        return "unknown_error"
```

#### **Error Response Format**
```json
{
    "error": "Error message",
    "error_type": "auth_error",
    "status_code": 401,
    "path": "/api/users/123"
}
```

### 3. CORSMiddlewareWithLogging

#### **Purpose**
CORS handling with logging for debugging cross-origin issues.

#### **Key Features**
- **CORS Headers**: Adds appropriate CORS headers to responses
- **Origin Validation**: Validates against allowed origins list
- **Preflight Logging**: Logs CORS preflight requests for debugging
- **Configurable Origins**: Supports custom allowed origins list
- **Credential Support**: Enables credentials for cross-origin requests

#### **Implementation**
```python
class CORSMiddlewareWithLogging(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, allow_origins: list = None):
        super().__init__(app)
        self.allow_origins = allow_origins or [
            "http://localhost:3000",
            "http://localhost:8080",
            "http://laborforge.localhost:8080",
            "http://laborforge.localhost:3000"
        ]
        self.logger = StructuredLogger("cors")

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        user_id = request.headers.get("X-User-ID")
        ecosystem_id = request.headers.get("X-Ecosystem-ID")
        self.logger.set_user_context(user_id, ecosystem_id)
        
        # Log CORS preflight requests
        if request.method == "OPTIONS":
            origin = request.headers.get("origin")
            self.logger.info("CORS preflight request", {
                "origin": origin,
                "allowed": origin in self.allow_origins,
                "method": request.method,
                "path": request.url.path
            }, user_id, ecosystem_id)

        response = await call_next(request)

        # Add CORS headers
        origin = request.headers.get("origin")
        if origin in self.allow_origins:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"

        return response
```

#### **Default Allowed Origins**
- `http://localhost:3000` - Frontend development server
- `http://localhost:8080` - Alternative frontend port
- `http://laborforge.localhost:8080` - Local domain with port 8080
- `http://laborforge.localhost:3000` - Local domain with port 3000

#### **CORS Headers Added**
- `Access-Control-Allow-Origin`: Matches the requesting origin
- `Access-Control-Allow-Credentials`: Set to "true" for credential support
- `Access-Control-Allow-Methods`: GET, POST, PUT, DELETE, OPTIONS
- `Access-Control-Allow-Headers`: Content-Type, Authorization

### 4. Middleware Setup Function

#### **`setup_middleware(app: ASGIApp) -> None`**
**Purpose**: Setup all middleware components in the correct order.

**Implementation**:
```python
def setup_middleware(app: ASGIApp) -> None:
    """Setup all middleware components"""
    # Add middleware in order (last added is first executed)
    app.add_middleware(ErrorHandlingMiddleware)
    app.add_middleware(LoggingMiddleware)
    app.add_middleware(CORSMiddlewareWithLogging)
```

**Middleware Order** (last added is first executed):
1. **CORSMiddlewareWithLogging** - Handles CORS headers
2. **LoggingMiddleware** - Logs requests and responses
3. **ErrorHandlingMiddleware** - Handles errors and exceptions

## Integration with Logging System

### **StructuredLogger Integration**
All middleware components use the `StructuredLogger` from `modules.logging_utils`:

```python
from modules.logging_utils import StructuredLogger, PerformanceMetrics, ErrorCategory

# Each middleware creates its own logger instance
self.logger = StructuredLogger("middleware")        # LoggingMiddleware
self.logger = StructuredLogger("error_handler")     # ErrorHandlingMiddleware
self.logger = StructuredLogger("cors")              # CORSMiddlewareWithLogging
```

### **Context Extraction**
Middleware extracts user and ecosystem context from request headers:

```python
user_id = request.headers.get("X-User-ID")
ecosystem_id = request.headers.get("X-Ecosystem-ID")
self.logger.set_user_context(user_id, ecosystem_id)
```

### **Performance Metrics**
Uses `PerformanceMetrics` for request timing:

```python
metrics = PerformanceMetrics().start(f"{request.method} {request.url.path}")
# ... process request ...
metrics.end(success=response_info["is_success"])
self.logger.log_performance(metrics)
```

## Usage Examples

### 1. Basic Middleware Setup
```python
from fastapi import FastAPI
from modules.middleware import setup_middleware

app = FastAPI()

# Setup all middleware components
setup_middleware(app)

@app.get("/api/users")
def get_users():
    return {"users": []}
```

### 2. Custom CORS Origins
```python
from fastapi import FastAPI
from modules.middleware import CORSMiddlewareWithLogging

app = FastAPI()

# Add CORS middleware with custom origins
app.add_middleware(
    CORSMiddlewareWithLogging,
    allow_origins=[
        "https://myapp.com",
        "https://staging.myapp.com",
        "http://localhost:3000"
    ]
)
```

### 3. Request Context Headers
```python
# Frontend sends requests with context headers
fetch('/api/users', {
    headers: {
        'X-User-ID': 'user_123',
        'X-Ecosystem-ID': '1',
        'Content-Type': 'application/json'
    }
})
```

### 4. Error Response Handling
```python
# Client receives structured error responses
{
    "error": "User not found",
    "error_type": "resource_error",
    "status_code": 404,
    "path": "/api/users/999"
}
```

### 5. CORS Preflight Logging
```python
# CORS preflight requests are logged
{
    "origin": "http://localhost:3000",
    "allowed": true,
    "method": "OPTIONS",
    "path": "/api/users"
}
```

## Log Output Examples

### **Request Log Entry**
```json
{
    "timestamp": "2025-01-19T10:30:45.123456",
    "level": 20,
    "message": "Request started",
    "logger": "middleware",
    "category": "system",
    "request_id": "req_123456",
    "user_id": "user_789",
    "ecosystem_id": "1",
    "request_info": {
        "method": "GET",
        "url": "http://localhost:8000/api/users",
        "path": "/api/users",
        "query_params": {"page": "1", "limit": "10"},
        "client_ip": "127.0.0.1",
        "user_agent": "Mozilla/5.0..."
    }
}
```

### **Response Log Entry**
```json
{
    "timestamp": "2025-01-19T10:30:45.234567",
    "level": 20,
    "message": "Request completed",
    "logger": "middleware",
    "category": "system",
    "request_id": "req_123456",
    "user_id": "user_789",
    "ecosystem_id": "1",
    "response_info": {
        "status_code": 200,
        "is_success": true,
        "is_client_error": false,
        "is_server_error": false
    },
    "duration_ms": 45.2
}
```

### **Error Log Entry**
```json
{
    "timestamp": "2025-01-19T10:30:45.345678",
    "level": 40,
    "message": "Error occurred: resource_error",
    "logger": "error_handler",
    "category": "system",
    "request_id": "req_123456",
    "user_id": "user_789",
    "ecosystem_id": "1",
    "error_type": "resource_error",
    "error_message": "User not found",
    "error_class": "HTTPException",
    "status_code": 404
}
```

## Performance Considerations

### 1. Health Check Filtering
- **Noise Reduction**: Skips verbose logging for `/health` endpoints
- **Performance**: Reduces logging overhead for health checks
- **Clean Logs**: Keeps logs focused on actual application requests

### 2. Request ID Generation
- **UUID Generation**: Uses `uuid.uuid4()` for unique request IDs
- **Correlation**: Enables request correlation across log entries
- **Debugging**: Facilitates debugging by tracking request flow

### 3. Context Extraction
- **Header-Based**: Extracts context from request headers
- **Lightweight**: Minimal overhead for context extraction
- **Flexible**: Supports custom header names for context

### 4. Error Handling
- **Exception Catching**: Catches both HTTP and unexpected exceptions
- **Structured Responses**: Returns consistent JSON error responses
- **Logging Integration**: Integrates with structured logging system

## Security Considerations

### 1. CORS Configuration
- **Origin Validation**: Validates origins against allowed list
- **Credential Support**: Enables credentials for authenticated requests
- **Method Restrictions**: Limits allowed HTTP methods
- **Header Restrictions**: Limits allowed request headers

### 2. Error Information
- **Error Details**: Logs detailed error information for debugging
- **Client Responses**: Returns sanitized error responses to clients
- **Sensitive Data**: Avoids exposing sensitive information in error responses

### 3. Request Logging
- **Header Logging**: Logs all request headers (may contain sensitive data)
- **IP Logging**: Logs client IP addresses
- **User Context**: Logs user and ecosystem context

## Dependencies

### External Libraries
- **`fastapi`**: Web framework and request/response handling
- **`starlette`**: ASGI framework and middleware base classes
- **`uuid`**: Unique identifier generation
- **`time`**: Performance timing

### Internal Modules
- **`modules.logging_utils`**: Structured logging, performance metrics, error categories

## Testing

### Unit Tests
- Test middleware initialization and setup
- Test request/response logging functionality
- Test error handling and categorization
- Test CORS header addition and validation
- Test performance metrics collection

### Integration Tests
- Test middleware integration with FastAPI app
- Test end-to-end request/response flow
- Test error handling across different scenarios
- Test CORS functionality with different origins

### Performance Tests
- Test middleware performance overhead
- Test logging performance under load
- Test error handling performance
- Test CORS processing performance

## Maintenance

### Regular Tasks
- Monitor middleware performance and overhead
- Review error categorization accuracy
- Update CORS allowed origins as needed
- Review and optimize logging verbosity
- Monitor error rates and patterns

### Monitoring
- Track middleware performance metrics
- Monitor error rates by category
- Alert on high error rates
- Monitor CORS preflight request patterns

## Future Enhancements

### Planned Features
- **Rate Limiting**: Add rate limiting middleware
- **Authentication**: Add authentication middleware
- **Request Validation**: Add request validation middleware
- **Response Compression**: Add response compression middleware
- **Caching**: Add response caching middleware

### Performance Improvements
- **Async Optimization**: Optimize async request processing
- **Logging Optimization**: Optimize logging performance
- **Error Handling**: Improve error handling efficiency
- **CORS Optimization**: Optimize CORS processing
