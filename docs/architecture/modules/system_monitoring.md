# System Monitoring Module

## Overview

The System Monitoring Module provides real-time system monitoring using psutil and database metrics. This module monitors system resources, performance, and provides comprehensive monitoring capabilities for the LaborForge platform.

## Key Features

- **Real-time Metrics**: Live system resource monitoring
- **Performance Tracking**: CPU, memory, disk, and network monitoring
- **Database Metrics**: Database performance and health monitoring
- **Historical Data**: Track metrics over time for trend analysis
- **Fallback Support**: Graceful degradation when psutil is unavailable
- **Multi-tenant Support**: Ecosystem-specific monitoring

## Core Classes

### SystemMonitor

Main class for real-time system monitoring.

#### Initialization

```python
def __init__(self):
    self.start_time = time.time()
    self.metrics_history = []
    self.max_history_size = 100  # Keep last 100 measurements
```

**Dependencies:**
- `psutil`: System and process utilities (optional)
- `time`: Time operations
- `datetime`: Date and time operations
- `sqlalchemy`: Database query functions

#### Core Methods

##### `get_system_metrics() -> Dict[str, Any]`
Get comprehensive system metrics using psutil.

**Returns:**
- `Dict[str, Any]`: System metrics including CPU, memory, disk, and network

**Example:**
```python
from modules.system_monitoring import SystemMonitor

monitor = SystemMonitor()
metrics = monitor.get_system_metrics()

print(f"CPU Usage: {metrics['cpu']['usage_percent']}%")
print(f"Memory Usage: {metrics['memory']['usage_percent']}%")
print(f"Disk Usage: {metrics['disk']['usage_percent']}%")
```

**System Metrics Format:**
```python
{
    "cpu": {
        "usage_percent": 45.2,
        "count": 8,
        "frequency_mhz": 2400.0,
        "load_average": [1.2, 1.5, 1.8]
    },
    "memory": {
        "total_gb": 16.0,
        "available_gb": 8.5,
        "used_gb": 7.5,
        "usage_percent": 46.9
    },
    "disk": {
        "total_gb": 500.0,
        "used_gb": 300.0,
        "free_gb": 200.0,
        "usage_percent": 60.0
    },
    "network": {
        "bytes_sent": 1024000,
        "bytes_recv": 2048000,
        "packets_sent": 1500,
        "packets_recv": 2000
    }
}
```

##### `get_database_metrics() -> Dict[str, Any]`
Get database performance metrics.

**Returns:**
- `Dict[str, Any]`: Database metrics including connection count, query performance

**Example:**
```python
# Get database metrics
db_metrics = monitor.get_database_metrics()

print(f"Active Connections: {db_metrics['active_connections']}")
print(f"Query Count: {db_metrics['query_count']}")
print(f"Average Query Time: {db_metrics['avg_query_time']}ms")
```

**Database Metrics Format:**
```python
{
    "active_connections": 25,
    "max_connections": 100,
    "query_count": 1500,
    "avg_query_time": 45.2,
    "slow_queries": 5,
    "lock_wait_time": 0.0,
    "deadlocks": 0
}
```

##### `get_application_metrics() -> Dict[str, Any]`
Get application-specific metrics.

**Returns:**
- `Dict[str, Any]`: Application metrics including conversations, users, agents

**Example:**
```python
# Get application metrics
app_metrics = monitor.get_application_metrics()

print(f"Active Conversations: {app_metrics['active_conversations']}")
print(f"Total Users: {app_metrics['total_users']}")
print(f"Active Agents: {app_metrics['active_agents']}")
```

**Application Metrics Format:**
```python
{
    "active_conversations": 150,
    "total_conversations": 5000,
    "active_users": 250,
    "total_users": 1000,
    "active_agents": 25,
    "total_agents": 100,
    "messages_per_minute": 45.2,
    "response_time_avg": 150.0
}
```

##### `get_ecosystem_metrics(ecosystem_id: int) -> Dict[str, Any]`
Get metrics for a specific ecosystem.

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier

**Returns:**
- `Dict[str, Any]`: Ecosystem-specific metrics

**Example:**
```python
# Get ecosystem metrics
ecosystem_metrics = monitor.get_ecosystem_metrics(ecosystem_id=1)

print(f"Ecosystem Conversations: {ecosystem_metrics['conversations']}")
print(f"Ecosystem Users: {ecosystem_metrics['users']}")
print(f"Ecosystem Agents: {ecosystem_metrics['agents']}")
```

##### `start_monitoring(interval_seconds: int = 60) -> None`
Start continuous monitoring with specified interval.

**Parameters:**
- `interval_seconds` (int): Monitoring interval in seconds (default: 60)

**Example:**
```python
# Start monitoring
monitor.start_monitoring(interval_seconds=30)

# Monitoring runs in background
# Access metrics history
history = monitor.get_metrics_history()
print(f"Collected {len(history)} metric samples")
```

## Usage Examples

### Basic System Monitoring
```python
from modules.system_monitoring import SystemMonitor

# Initialize monitor
monitor = SystemMonitor()

# Get current system metrics
metrics = monitor.get_system_metrics()

# Check system health
if metrics['cpu']['usage_percent'] > 80:
    print("⚠️ High CPU usage")
if metrics['memory']['usage_percent'] > 90:
    print("⚠️ High memory usage")
if metrics['disk']['usage_percent'] > 85:
    print("⚠️ High disk usage")
```

### Database Performance Monitoring
```python
# Monitor database performance
db_metrics = monitor.get_database_metrics()

# Check connection health
if db_metrics['active_connections'] > db_metrics['max_connections'] * 0.8:
    print("⚠️ High database connection usage")

# Check query performance
if db_metrics['avg_query_time'] > 1000:
    print("⚠️ Slow database queries detected")

# Check for slow queries
if db_metrics['slow_queries'] > 10:
    print("⚠️ Multiple slow queries detected")
```

### Application Metrics Monitoring
```python
# Monitor application metrics
app_metrics = monitor.get_application_metrics()

# Check conversation load
if app_metrics['active_conversations'] > 1000:
    print("⚠️ High conversation load")

# Check response time
if app_metrics['response_time_avg'] > 2000:
    print("⚠️ Slow response times")

# Check message rate
if app_metrics['messages_per_minute'] > 100:
    print("⚠️ High message rate")
```

### Continuous Monitoring
```python
# Start continuous monitoring
monitor.start_monitoring(interval_seconds=30)

# Monitor for a period
import time
time.sleep(300)  # Monitor for 5 minutes

# Get metrics history
history = monitor.get_metrics_history()

# Analyze trends
cpu_usage = [m['cpu']['usage_percent'] for m in history]
avg_cpu = sum(cpu_usage) / len(cpu_usage)
print(f"Average CPU usage: {avg_cpu:.2f}%")

# Check for spikes
max_cpu = max(cpu_usage)
if max_cpu > 90:
    print("⚠️ CPU spike detected")
```

### Ecosystem-Specific Monitoring
```python
# Monitor specific ecosystem
ecosystem_metrics = monitor.get_ecosystem_metrics(ecosystem_id=1)

# Check ecosystem health
if ecosystem_metrics['conversations'] > 500:
    print("⚠️ High conversation load in ecosystem 1")

if ecosystem_metrics['users'] > 100:
    print("⚠️ High user load in ecosystem 1")
```

## Integration with LaborForge

### API Integration
```python
# Use with LaborForge API
@app.get("/api/monitoring/system")
def get_system_monitoring():
    """Get system monitoring data."""
    monitor = SystemMonitor()
    return monitor.get_system_metrics()

@app.get("/api/monitoring/database")
def get_database_monitoring():
    """Get database monitoring data."""
    monitor = SystemMonitor()
    return monitor.get_database_metrics()

@app.get("/api/monitoring/application")
def get_application_monitoring():
    """Get application monitoring data."""
    monitor = SystemMonitor()
    return monitor.get_application_metrics()
```

### Health Check Integration
```python
# Use with health check systems
from modules.system_health import get_system_health_status

def comprehensive_health_check():
    """Perform comprehensive health check."""
    # Get system metrics
    monitor = SystemMonitor()
    system_metrics = monitor.get_system_metrics()
    
    # Get health status
    health_status = get_system_health_status()
    
    # Combine metrics
    return {
        "system_metrics": system_metrics,
        "health_status": health_status,
        "timestamp": datetime.utcnow().isoformat()
    }
```

### Alerting Integration
```python
# Use with alerting systems
def check_metrics_and_alert():
    """Check metrics and send alerts if needed."""
    monitor = SystemMonitor()
    metrics = monitor.get_system_metrics()
    
    # Check CPU usage
    if metrics['cpu']['usage_percent'] > 90:
        send_alert("High CPU usage", metrics['cpu'])
    
    # Check memory usage
    if metrics['memory']['usage_percent'] > 95:
        send_alert("High memory usage", metrics['memory'])
    
    # Check disk usage
    if metrics['disk']['usage_percent'] > 90:
        send_alert("High disk usage", metrics['disk'])
```

## Performance Considerations

### Monitoring Overhead
- **Interval Tuning**: Adjust monitoring interval based on system load
- **Resource Usage**: Monitor the monitoring system itself
- **Data Retention**: Implement data retention policies for metrics history
- **Efficient Queries**: Use efficient database queries for metrics collection

### Scalability
- **Async Monitoring**: Use async monitoring for high-frequency collection
- **Data Aggregation**: Aggregate metrics to reduce storage requirements
- **Distributed Monitoring**: Consider distributed monitoring for large deployments

## Error Handling

### psutil Availability
```python
# Handle psutil unavailability gracefully
if not PSUTIL_AVAILABLE:
    logger.warning("psutil not available - using fallback system metrics")
    # Use fallback metrics
    return fallback_metrics
```

### Database Connection Errors
```python
try:
    db_metrics = monitor.get_database_metrics()
except Exception as e:
    logger.error(f"Failed to get database metrics: {e}")
    return {"error": "Database metrics unavailable"}
```

### Monitoring Errors
```python
try:
    monitor.start_monitoring(interval_seconds=60)
except Exception as e:
    logger.error(f"Failed to start monitoring: {e}")
    # Handle monitoring startup failure
```

## Security Considerations

### System Access
- **Permissions**: Ensure proper permissions for system monitoring
- **Sensitive Data**: Avoid monitoring sensitive system data
- **Access Control**: Implement proper access controls for monitoring data

### Data Privacy
- **User Data**: Ensure user privacy in monitoring data
- **System Data**: Handle system metrics securely
- **Audit Logging**: Log monitoring access and usage

## Dependencies

- `logging`: Logging functionality
- `time`: Time operations
- `os`: Operating system interface
- `datetime`: Date and time operations
- `sqlalchemy`: Database query functions
- `sqlalchemy.orm.Session`: Database session management
- `modules.database.SessionLocal`: Database access
- `modules.models`: Database models

### Optional Dependencies
- `psutil`: System and process utilities (recommended for full functionality)
