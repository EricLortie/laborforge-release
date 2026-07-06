# Analytics Data Collector

## Overview

The Analytics Data Collector module provides functions to collect and store analytics data that will be used by scheduled jobs to populate the analytics tables. This module aggregates data from various sources to provide comprehensive platform, ecosystem, and agent-level analytics.

## Key Features

- **Platform Analytics**: System-wide analytics and metrics collection
- **Ecosystem Analytics**: Per-ecosystem analytics and performance tracking
- **Agent Analytics**: Individual agent performance and usage metrics
- **Cost Tracking**: Integration with cost tracking for financial analytics
- **Scheduled Collection**: Designed for automated data collection via scheduled jobs
- **Data Aggregation**: Efficient aggregation of large datasets

## Core Classes

### AnalyticsCollector

Main class for collecting and storing analytics data.

#### Initialization

```python
def __init__(self):
    self.db = SessionLocal()
    self.cost_tracker = CostTracker()
```

**Dependencies:**
- `SessionLocal`: Database session for data access
- `CostTracker`: Cost tracking integration
- Various database models for analytics

#### Core Methods

##### `collect_platform_analytics(target_date: date = None, time_period: str = "daily") -> Dict[str, Any]`
Collect platform-wide analytics data.

**Parameters:**
- `target_date` (date, optional): Target date for analytics (default: today)
- `time_period` (str): Time period for analysis (default: "daily")

**Returns:**
- `Dict[str, Any]`: Platform analytics data

**Example:**
```python
from modules.analytics_collector import AnalyticsCollector
from datetime import date

collector = AnalyticsCollector()
analytics = collector.collect_platform_analytics(
    target_date=date.today(),
    time_period="daily"
)

print(f"Total conversations: {analytics['total_conversations']}")
print(f"Active conversations: {analytics['active_conversations']}")
print(f"Total messages: {analytics['total_messages']}")
```

**Platform Metrics:**
- **Conversation Metrics**: Total, active, completed conversations
- **Message Metrics**: Total messages, messages with tokens
- **Agent Metrics**: Total agents, active agents, system agents
- **User Metrics**: Total users, active users, new users
- **Ecosystem Metrics**: Total ecosystems, active ecosystems
- **Performance Metrics**: Response times, success rates
- **Cost Metrics**: Total costs, cost per conversation, cost per message

##### `collect_ecosystem_analytics(ecosystem_id: int, target_date: date = None, time_period: str = "daily") -> Dict[str, Any]`
Collect analytics data for a specific ecosystem.

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier
- `target_date` (date, optional): Target date for analytics
- `time_period` (str): Time period for analysis

**Returns:**
- `Dict[str, Any]`: Ecosystem analytics data

**Example:**
```python
# Collect ecosystem analytics
ecosystem_analytics = collector.collect_ecosystem_analytics(
    ecosystem_id=1,
    target_date=date.today(),
    time_period="daily"
)

print(f"Ecosystem conversations: {ecosystem_analytics['conversations']}")
print(f"Ecosystem messages: {ecosystem_analytics['messages']}")
print(f"Ecosystem users: {ecosystem_analytics['users']}")
```

**Ecosystem Metrics:**
- **Conversation Metrics**: Ecosystem-specific conversation counts
- **User Metrics**: Users in ecosystem, active users
- **Agent Metrics**: Agents in ecosystem, agent usage
- **Performance Metrics**: Ecosystem-specific performance data
- **Cost Metrics**: Ecosystem-specific cost tracking

##### `collect_agent_analytics(agent_id: int, target_date: date = None, time_period: str = "daily") -> Dict[str, Any]`
Collect analytics data for a specific agent.

**Parameters:**
- `agent_id` (int): Agent identifier
- `target_date` (date, optional): Target date for analytics
- `time_period` (str): Time period for analysis

**Returns:**
- `Dict[str, Any]`: Agent analytics data

**Example:**
```python
# Collect agent analytics
agent_analytics = collector.collect_agent_analytics(
    agent_id=123,
    target_date=date.today(),
    time_period="daily"
)

print(f"Agent conversations: {agent_analytics['conversations']}")
print(f"Agent messages: {agent_analytics['messages']}")
print(f"Agent success rate: {agent_analytics['success_rate']}")
```

**Agent Metrics:**
- **Usage Metrics**: Conversations handled, messages processed
- **Performance Metrics**: Response times, success rates, error rates
- **Cost Metrics**: Cost per conversation, total costs
- **Quality Metrics**: User satisfaction, task completion rates

##### `store_analytics_data(analytics_data: Dict[str, Any], analytics_type: str) -> bool`
Store analytics data in the database.

**Parameters:**
- `analytics_data` (Dict[str, Any]): Analytics data to store
- `analytics_type` (str): Type of analytics (platform, ecosystem, agent)

**Returns:**
- `bool`: True if stored successfully, False otherwise

**Example:**
```python
# Store platform analytics
success = collector.store_analytics_data(
    analytics_data=platform_analytics,
    analytics_type="platform"
)

if success:
    print("Analytics data stored successfully")
else:
    print("Failed to store analytics data")
```

## Usage Examples

### Basic Analytics Collection
```python
from modules.analytics_collector import AnalyticsCollector
from datetime import date, timedelta

# Initialize collector
collector = AnalyticsCollector()

# Collect platform analytics
platform_data = collector.collect_platform_analytics(
    target_date=date.today(),
    time_period="daily"
)

# Store the data
collector.store_analytics_data(platform_data, "platform")
```

### Ecosystem-Specific Analytics
```python
# Collect analytics for specific ecosystem
ecosystem_data = collector.collect_ecosystem_analytics(
    ecosystem_id=1,
    target_date=date.today(),
    time_period="daily"
)

# Store ecosystem analytics
collector.store_analytics_data(ecosystem_data, "ecosystem")
```

### Agent Performance Analytics
```python
# Collect analytics for specific agent
agent_data = collector.collect_agent_analytics(
    agent_id=123,
    target_date=date.today(),
    time_period="daily"
)

# Store agent analytics
collector.store_analytics_data(agent_data, "agent")
```

### Batch Analytics Collection
```python
# Collect analytics for multiple time periods
time_periods = ["daily", "weekly", "monthly"]
target_date = date.today()

for period in time_periods:
    # Platform analytics
    platform_data = collector.collect_platform_analytics(
        target_date=target_date,
        time_period=period
    )
    collector.store_analytics_data(platform_data, "platform")
    
    # Ecosystem analytics for all ecosystems
    ecosystems = collector.get_active_ecosystems()
    for ecosystem_id in ecosystems:
        ecosystem_data = collector.collect_ecosystem_analytics(
            ecosystem_id=ecosystem_id,
            target_date=target_date,
            time_period=period
        )
        collector.store_analytics_data(ecosystem_data, "ecosystem")
```

## Integration with LaborForge

### Scheduled Jobs Integration
```python
# Use with LaborForge scheduler
from modules.scheduler import schedule_job

# Schedule daily analytics collection
schedule_job(
    func=collector.collect_platform_analytics,
    schedule="0 0 * * *",  # Daily at midnight
    args=(date.today(), "daily")
)
```

### Cost Tracking Integration
```python
# The collector integrates with cost tracking
from modules.cost_tracker import CostTracker

# Cost data is automatically included in analytics
platform_data = collector.collect_platform_analytics()
print(f"Total costs: {platform_data['total_costs']}")
print(f"Cost per conversation: {platform_data['cost_per_conversation']}")
```

### Database Integration
```python
# Analytics data is stored in dedicated tables
from modules.models import PlatformAnalytics, EcosystemAnalytics, AgentAnalytics

# Access stored analytics
platform_analytics = session.query(PlatformAnalytics).all()
ecosystem_analytics = session.query(EcosystemAnalytics).filter_by(ecosystem_id=1).all()
agent_analytics = session.query(AgentAnalytics).filter_by(agent_id=123).all()
```

## Performance Considerations

### Data Aggregation
- **Efficient Queries**: Use optimized database queries for large datasets
- **Batch Processing**: Process data in batches to avoid memory issues
- **Indexing**: Ensure proper database indexing for analytics queries
- **Caching**: Cache frequently accessed analytics data

### Scalability
- **Async Processing**: Use async processing for large-scale data collection
- **Queue System**: Implement queue-based analytics collection
- **Resource Monitoring**: Monitor database and memory usage during collection

## Error Handling

### Database Errors
```python
try:
    analytics = collector.collect_platform_analytics()
except Exception as e:
    logger.error(f"Failed to collect platform analytics: {e}")
    # Handle error appropriately
```

### Data Validation
```python
# Validate analytics data before storing
if not analytics_data or not isinstance(analytics_data, dict):
    logger.error("Invalid analytics data")
    return False

# Check required fields
required_fields = ["total_conversations", "total_messages", "total_users"]
if not all(field in analytics_data for field in required_fields):
    logger.error("Missing required analytics fields")
    return False
```

## Security Considerations

### Data Privacy
- **User Data**: Ensure user privacy in analytics collection
- **Sensitive Metrics**: Handle sensitive analytics data appropriately
- **Access Control**: Implement proper access controls for analytics data

### Data Retention
- **Analytics Storage**: Store analytics data securely
- **Data Cleanup**: Implement data retention policies for analytics
- **Audit Logging**: Log analytics collection and access

## Dependencies

- `logging`: Logging functionality
- `datetime`: Date and time operations
- `sqlalchemy.orm.Session`: Database session management
- `sqlalchemy`: Database query functions
- `collections.Counter`: Frequency counting
- `modules.database.SessionLocal`: Database access
- `modules.models`: Database models for analytics
- `modules.cost_tracker.CostTracker`: Cost tracking integration
