# Logging API

## Overview

The Logging API provides comprehensive logging and error tracking functionality with multi-tenant support, detailed error analysis, and system health monitoring. This module enables administrators and developers to monitor system performance, track errors, and analyze application behavior across different ecosystems.

## Key Features

- **Multi-Tenant Logging**: Ecosystem-isolated log access and filtering
- **Error Analysis**: Detailed error categorization and severity tracking
- **System Health Monitoring**: Performance metrics and health indicators
- **Log Context Retrieval**: Detailed log context with system vs agent error distinction
- **Real-time Monitoring**: Live log streaming and alerting capabilities
- **Error Summarization**: Statistical analysis of error patterns and trends

## API Endpoints

### Log Retrieval

#### `GET /logging/logs`
Retrieve logs with advanced filtering and pagination.

**Query Parameters:**
- `ecosystem_id` (int): Target ecosystem ID
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter
- `error_category` (str, optional): Filter by error category
- `severity` (str, optional): Filter by severity level
- `limit` (int, default=100): Number of logs to return
- `offset` (int, default=0): Pagination offset

**Response:**
```json
{
  "logs": [
    {
      "log_id": "log_12345",
      "timestamp": "2024-01-01T10:00:00Z",
      "level": "ERROR",
      "message": "Database connection failed",
      "ecosystem_id": 1,
      "error_category": "DATABASE",
      "severity": "HIGH",
      "context": {
        "user_id": 123,
        "request_id": "req_abc123",
        "component": "database"
      }
    }
  ],
  "total_count": 150,
  "has_more": true
}
```

#### `GET /logging/logs/{log_id}`
Get detailed information for a specific log entry.

**Parameters:**
- `log_id` (path): Unique identifier for the log entry

**Response:**
```json
{
  "log_id": "log_12345",
  "timestamp": "2024-01-01T10:00:00Z",
  "level": "ERROR",
  "message": "Database connection failed",
  "ecosystem_id": 1,
  "error_category": "DATABASE",
  "severity": "HIGH",
  "context": {
    "user_id": 123,
    "request_id": "req_abc123",
    "component": "database",
    "stack_trace": "Traceback (most recent call last)...",
    "request_data": {...},
    "response_data": {...}
  },
  "related_logs": ["log_12346", "log_12347"]
}
```

### Error Analysis

#### `GET /logging/errors/summary`
Get error summary statistics for an ecosystem.

**Query Parameters:**
- `ecosystem_id` (int): Target ecosystem ID
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter

**Response:**
```json
{
  "total_errors": 150,
  "errors_by_category": {
    "DATABASE": 45,
    "AUTHENTICATION": 30,
    "VALIDATION": 25,
    "EXTERNAL_API": 20,
    "SYSTEM": 15,
    "AGENT": 15
  },
  "errors_by_severity": {
    "CRITICAL": 5,
    "HIGH": 25,
    "MEDIUM": 60,
    "LOW": 60
  },
  "errors_by_hour": {
    "00": 5,
    "01": 3,
    "02": 2,
    "10": 15,
    "11": 20
  },
  "most_common_errors": [
    {
      "message": "Database connection timeout",
      "count": 25,
      "last_occurrence": "2024-01-01T10:00:00Z"
    }
  ],
  "retryable_errors": 40,
  "critical_errors": 5
}
```

#### `GET /logging/errors/trends`
Get error trend analysis over time.

**Query Parameters:**
- `ecosystem_id` (int): Target ecosystem ID
- `period` (str): Time period (hour, day, week, month)
- `start_date` (datetime, optional): Start date filter
- `end_date` (datetime, optional): End date filter

**Response:**
```json
{
  "trends": [
    {
      "timestamp": "2024-01-01T00:00:00Z",
      "error_count": 5,
      "critical_errors": 1,
      "categories": {
        "DATABASE": 3,
        "AUTHENTICATION": 2
      }
    }
  ],
  "summary": {
    "total_periods": 24,
    "average_errors": 6.25,
    "trend_direction": "increasing",
    "peak_error_time": "2024-01-01T10:00:00Z"
  }
}
```

### System Health

#### `GET /logging/health`
Get system health indicators and metrics.

**Response:**
```json
{
  "overall_health": "healthy",
  "indicators": {
    "error_rate": 0.02,
    "response_time": 150,
    "uptime": 99.9,
    "active_connections": 45
  },
  "alerts": [
    {
      "type": "warning",
      "message": "High error rate detected",
      "timestamp": "2024-01-01T10:00:00Z"
    }
  ],
  "ecosystem_health": {
    "1": "healthy",
    "2": "warning",
    "3": "healthy"
  }
}
```

#### `GET /logging/metrics`
Get detailed performance metrics.

**Query Parameters:**
- `ecosystem_id` (int, optional): Target ecosystem ID
- `metric_type` (str, optional): Type of metrics (performance, errors, usage)

**Response:**
```json
{
  "performance_metrics": {
    "average_response_time": 150,
    "p95_response_time": 300,
    "p99_response_time": 500,
    "requests_per_second": 100
  },
  "error_metrics": {
    "error_rate": 0.02,
    "critical_error_rate": 0.001,
    "retry_rate": 0.05
  },
  "usage_metrics": {
    "active_users": 45,
    "api_calls": 10000,
    "data_processed": "1.2GB"
  }
}
```

### Log Management

#### `POST /logging/logs/cleanup`
Clean up old log entries based on retention policy.

**Authentication:** Requires superuser privileges

**Request Body:**
```json
{
  "retention_days": 30,
  "ecosystem_id": 1,
  "dry_run": false
}
```

**Response:**
```json
{
  "success": true,
  "deleted_logs": 1500,
  "freed_space": "500MB",
  "retention_days": 30
}
```

#### `POST /logging/logs/export`
Export logs to a file for analysis.

**Request Body:**
```json
{
  "ecosystem_id": 1,
  "start_date": "2024-01-01T00:00:00Z",
  "end_date": "2024-01-31T23:59:59Z",
  "format": "json",
  "filters": {
    "level": "ERROR",
    "category": "DATABASE"
  }
}
```

**Response:**
```json
{
  "success": true,
  "export_id": "export_12345",
  "file_path": "/exports/logs_export_12345.json",
  "record_count": 500,
  "file_size": "2.5MB"
}
```

## Data Models

### LogDetailRequest
Request to get detailed log information.

**Fields:**
- `log_id` (str): Unique identifier for the log entry

### TenantLogRequest
Request to get logs for a specific tenant/ecosystem.

**Fields:**
- `ecosystem_id` (int): Target ecosystem ID
- `start_date` (Optional[datetime]): Start date filter
- `end_date` (Optional[datetime]): End date filter
- `error_category` (Optional[str]): Error category filter
- `severity` (Optional[str]): Severity level filter
- `limit` (int): Number of logs to return
- `offset` (int): Pagination offset

### ErrorSummary
Summary statistics for errors.

**Fields:**
- `total_errors` (int): Total number of errors
- `errors_by_category` (Dict[str, int]): Error count by category
- `errors_by_severity` (Dict[str, int]): Error count by severity
- `errors_by_hour` (Dict[str, int]): Error count by hour
- `most_common_errors` (List[Dict[str, Any]]): Most frequent errors
- `retryable_errors` (int): Number of retryable errors
- `critical_errors` (int): Number of critical errors

### TenantLogResponse
Response containing logs for a specific tenant.

**Fields:**
- `logs` (List[Dict[str, Any]]): List of log entries
- `summary` (ErrorSummary): Error summary statistics
- `ecosystem_name` (str): Name of the ecosystem
- `total_count` (int): Total number of logs

## Error Categories

The logging system categorizes errors into the following types:

- **DATABASE**: Database connection and query errors
- **AUTHENTICATION**: Authentication and authorization errors
- **VALIDATION**: Input validation and data format errors
- **EXTERNAL_API**: Third-party API integration errors
- **SYSTEM**: System-level errors and resource issues
- **AGENT**: Agent-specific errors and failures

## Severity Levels

Errors are classified by severity:

- **CRITICAL**: System-breaking errors requiring immediate attention
- **HIGH**: Significant errors affecting functionality
- **MEDIUM**: Moderate errors with limited impact
- **LOW**: Minor errors with minimal impact

## Usage Examples

### Get Recent Errors
```python
import requests
from datetime import datetime, timedelta

# Get errors from the last 24 hours
end_date = datetime.now()
start_date = end_date - timedelta(days=1)

response = requests.get('/logging/logs', params={
    'ecosystem_id': 1,
    'start_date': start_date.isoformat(),
    'end_date': end_date.isoformat(),
    'severity': 'HIGH',
    'limit': 50
})

logs = response.json()['logs']
for log in logs:
    print(f"{log['timestamp']}: {log['message']}")
```

### Analyze Error Trends
```python
import requests

# Get error trends for the last week
response = requests.get('/logging/errors/trends', params={
    'ecosystem_id': 1,
    'period': 'day',
    'start_date': '2024-01-01T00:00:00Z',
    'end_date': '2024-01-07T23:59:59Z'
})

trends = response.json()['trends']
for trend in trends:
    print(f"{trend['timestamp']}: {trend['error_count']} errors")
```

### Export Logs for Analysis
```python
import requests

# Export critical errors for analysis
response = requests.post('/logging/logs/export', json={
    'ecosystem_id': 1,
    'start_date': '2024-01-01T00:00:00Z',
    'end_date': '2024-01-31T23:59:59Z',
    'format': 'json',
    'filters': {
        'level': 'ERROR',
        'severity': 'CRITICAL'
    }
})

export_info = response.json()
print(f"Export created: {export_info['file_path']}")
```

## Security Considerations

- **Access Control**: Log access is restricted by ecosystem and user permissions
- **Data Privacy**: Sensitive information is masked in log entries
- **Audit Trail**: All log access is logged for security auditing
- **Retention Policy**: Logs are automatically cleaned up based on retention rules

## Performance Considerations

- **Indexing**: Logs are indexed for fast querying by common filters
- **Pagination**: Large result sets are paginated to prevent memory issues
- **Caching**: Frequently accessed data is cached for improved performance
- **Compression**: Old logs are compressed to save storage space

## Dependencies

- `modules.error_handler.ErrorHandler`: Error handling and categorization
- `modules.logging_utils.ErrorCategory`: Error category definitions
- `modules.logging_utils.ErrorSeverity`: Error severity levels
- `modules.logging_utils.EventCategory`: Event categorization
- `modules.api.auth.current_active_user`: Authentication dependency
- `modules.models.User`: User model for authentication
- `modules.database.get_db`: Database session dependency
