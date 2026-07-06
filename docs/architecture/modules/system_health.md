# System Health Module

## Overview

The System Health Module provides comprehensive system health monitoring and diagnostics for the LaborForge platform. This module monitors system performance, error rates, resource usage, and provides health status indicators for proactive system management.

## Key Features

- **Error Rate Monitoring**: Track and analyze system error rates
- **Performance Metrics**: Monitor system performance and response times
- **Resource Monitoring**: Track CPU, memory, and disk usage
- **Health Status**: Provide overall system health indicators
- **Log Analysis**: Analyze application logs for health insights
- **Alerting**: Generate alerts for critical health issues

## Core Functions

### `get_recent_log_entries(limit: int = 1000) -> List[Dict]`
Get recent log entries from the actual log file for error rate calculation.

**Parameters:**
- `limit` (int): Maximum number of log entries to retrieve (default: 1000)

**Returns:**
- `List[Dict]`: List of recent log entries with metadata

**Example:**
```python
from modules.system_health import get_recent_log_entries

# Get recent log entries
log_entries = get_recent_log_entries(limit=500)
print(f"Retrieved {len(log_entries)} log entries")

# Analyze log entries
for entry in log_entries:
    print(f"Time: {entry['timestamp']}")
    print(f"Level: {entry['level']}")
    print(f"Message: {entry['message']}")
```

**Log Entry Format:**
```python
{
    "timestamp": "2024-01-01T10:00:00Z",
    "level": "ERROR",
    "message": "Database connection failed",
    "module": "database",
    "user_id": "user_123",
    "ecosystem_id": 1
}
```

### `calculate_error_rate(log_entries: List[Dict], time_window_hours: int = 24) -> float`
Calculate error rate from log entries.

**Parameters:**
- `log_entries` (List[Dict]): List of log entries to analyze
- `time_window_hours` (int): Time window for error rate calculation (default: 24)

**Returns:**
- `float`: Error rate as a percentage (0.0 to 100.0)

**Example:**
```python
from modules.system_health import calculate_error_rate

# Calculate error rate
error_rate = calculate_error_rate(log_entries, time_window_hours=24)
print(f"Error rate: {error_rate:.2f}%")

# Check if error rate is acceptable
if error_rate > 5.0:
    print("Warning: High error rate detected")
else:
    print("Error rate is within acceptable limits")
```

### `get_system_health_status() -> Dict[str, Any]`
Get comprehensive system health status.

**Returns:**
- `Dict[str, Any]`: System health status with various metrics

**Example:**
```python
from modules.system_health import get_system_health_status

# Get system health status
health_status = get_system_health_status()

print(f"Overall Health: {health_status['overall_health']}")
print(f"Error Rate: {health_status['error_rate']}%")
print(f"Response Time: {health_status['avg_response_time']}ms")
print(f"Active Users: {health_status['active_users']}")
print(f"Database Health: {health_status['database_health']}")
```

**Health Status Format:**
```python
{
    "overall_health": "healthy",  # healthy, warning, critical
    "error_rate": 2.5,
    "avg_response_time": 150.0,
    "active_users": 1250,
    "database_health": "healthy",
    "memory_usage": 75.5,
    "cpu_usage": 45.2,
    "disk_usage": 60.8,
    "timestamp": "2024-01-01T10:00:00Z"
}
```

### `get_database_health() -> Dict[str, Any]`
Get database health status and metrics.

**Returns:**
- `Dict[str, Any]`: Database health information

**Example:**
```python
from modules.system_health import get_database_health

# Get database health
db_health = get_database_health()

print(f"Database Status: {db_health['status']}")
print(f"Connection Count: {db_health['connection_count']}")
print(f"Query Performance: {db_health['avg_query_time']}ms")
print(f"Active Transactions: {db_health['active_transactions']}")
```

**Database Health Format:**
```python
{
    "status": "healthy",
    "connection_count": 25,
    "max_connections": 100,
    "avg_query_time": 45.2,
    "active_transactions": 5,
    "lock_wait_time": 0.0,
    "deadlocks": 0
}
```

## Usage Examples

### Basic Health Monitoring
```python
from modules.system_health import get_system_health_status

# Get current system health
health = get_system_health_status()

# Check overall health
if health['overall_health'] == 'healthy':
    print("✅ System is healthy")
elif health['overall_health'] == 'warning':
    print("⚠️ System has warnings")
else:
    print("❌ System is critical")
```

### Error Rate Analysis
```python
from modules.system_health import get_recent_log_entries, calculate_error_rate

# Get recent log entries
log_entries = get_recent_log_entries(limit=1000)

# Calculate error rate
error_rate = calculate_error_rate(log_entries, time_window_hours=24)

# Analyze error patterns
error_entries = [entry for entry in log_entries if entry['level'] == 'ERROR']
print(f"Total errors in last 24h: {len(error_entries)}")
print(f"Error rate: {error_rate:.2f}%")

# Check for critical errors
critical_errors = [entry for entry in error_entries if 'critical' in entry['message'].lower()]
if critical_errors:
    print(f"Critical errors found: {len(critical_errors)}")
```

### Performance Monitoring
```python
from modules.system_health import get_system_health_status

# Monitor system performance
health = get_system_health_status()

# Check response time
if health['avg_response_time'] > 1000:
    print("⚠️ High response time detected")
else:
    print("✅ Response time is acceptable")

# Check resource usage
if health['memory_usage'] > 90:
    print("⚠️ High memory usage")
if health['cpu_usage'] > 80:
    print("⚠️ High CPU usage")
if health['disk_usage'] > 85:
    print("⚠️ High disk usage")
```

### Health Status Dashboard
```python
def create_health_dashboard():
    """Create a system health dashboard."""
    health = get_system_health_status()
    
    dashboard = {
        "timestamp": health['timestamp'],
        "overall_status": health['overall_health'],
        "metrics": {
            "error_rate": f"{health['error_rate']:.2f}%",
            "response_time": f"{health['avg_response_time']:.0f}ms",
            "active_users": health['active_users'],
            "memory_usage": f"{health['memory_usage']:.1f}%",
            "cpu_usage": f"{health['cpu_usage']:.1f}%",
            "disk_usage": f"{health['disk_usage']:.1f}%"
        },
        "alerts": []
    }
    
    # Add alerts based on thresholds
    if health['error_rate'] > 5:
        dashboard['alerts'].append("High error rate")
    if health['avg_response_time'] > 1000:
        dashboard['alerts'].append("Slow response time")
    if health['memory_usage'] > 90:
        dashboard['alerts'].append("High memory usage")
    
    return dashboard

# Use dashboard
dashboard = create_health_dashboard()
print(f"System Status: {dashboard['overall_status']}")
print(f"Alerts: {', '.join(dashboard['alerts']) if dashboard['alerts'] else 'None'}")
```

## Integration with LaborForge

### API Integration
```python
# Use with LaborForge API
@app.get("/api/health")
def get_health_status():
    """Get system health status."""
    health = get_system_health_status()
    return health

@app.get("/api/health/database")
def get_database_health():
    """Get database health status."""
    db_health = get_database_health()
    return db_health
```

### Monitoring Integration
```python
# Use with monitoring systems
from modules.system_monitoring import SystemMonitor

# Combine with real-time monitoring
monitor = SystemMonitor()
real_time_metrics = monitor.get_system_metrics()
health_status = get_system_health_status()

# Combine metrics
combined_status = {
    **health_status,
    "real_time_metrics": real_time_metrics
}
```

### Alerting Integration
```python
# Use with alerting systems
def check_health_and_alert():
    """Check health and send alerts if needed."""
    health = get_system_health_status()
    
    if health['overall_health'] == 'critical':
        send_alert("System is in critical state", health)
    elif health['overall_health'] == 'warning':
        send_warning("System has warnings", health)
```

## Performance Considerations

### Log Analysis Optimization
- **Efficient Reading**: Read log files in chunks to avoid memory issues
- **Filtering**: Filter log entries by time window to reduce processing
- **Caching**: Cache frequently accessed health metrics
- **Async Processing**: Use async processing for large log files

### Database Health Monitoring
- **Query Optimization**: Use efficient queries for health checks
- **Connection Pooling**: Monitor connection pool health
- **Index Usage**: Check database index usage and performance

## Error Handling

### Log File Errors
```python
try:
    log_entries = get_recent_log_entries(limit=1000)
except FileNotFoundError:
    logger.error("Log file not found")
    return []
except Exception as e:
    logger.error(f"Failed to read log file: {e}")
    return []
```

### Database Health Errors
```python
try:
    db_health = get_database_health()
except Exception as e:
    logger.error(f"Failed to get database health: {e}")
    return {"status": "unknown", "error": str(e)}
```

## Security Considerations

### Log Access
- **File Permissions**: Ensure proper file permissions for log access
- **Sensitive Data**: Avoid logging sensitive information
- **Access Control**: Implement proper access controls for health data

### Health Data Privacy
- **User Data**: Ensure user privacy in health monitoring
- **System Data**: Handle system metrics securely
- **Audit Logging**: Log health monitoring access

## Dependencies

- `logging`: Logging functionality
- `time`: Time operations
- `json`: JSON data handling
- `os`: Operating system interface
- `datetime`: Date and time operations
- `sqlalchemy`: Database query functions
- `sqlalchemy.orm.Session`: Database session management
- `modules.database.SessionLocal`: Database access
- `modules.models`: Database models
