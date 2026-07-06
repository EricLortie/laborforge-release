# Analytics API Module

## Overview

The `modules/api/analytics.py` module provides comprehensive analytics functionality for the LaborForge platform. It handles conversation statistics, agent performance, ecosystem comparisons, cost tracking, and growth trends using efficient snapshot-based analytics data.

## Purpose

This module handles:
- Conversation statistics and analytics
- Agent performance metrics
- Ecosystem comparison data
- Platform cost tracking and breakdown
- Growth trends and time-series data
- Efficient snapshot-based analytics
- Real-time analytics data processing

## Key Components

### 1. API Router Configuration

```python
router = APIRouter(prefix="/analytics", tags=["analytics"])
```

### 2. Core Analytics Endpoints

#### **`GET /analytics/conversations/stats` - Conversation Statistics**
**Purpose**: Get conversation statistics from latest analytics snapshot data.

**Key Features**:
- Uses latest analytics snapshot for performance
- Provides ecosystem breakdown
- Includes total and active conversation counts
- Returns message statistics with token counts

#### **`GET /analytics/agents/performance` - Agent Performance**
**Purpose**: Get agent performance statistics from latest analytics snapshot data.

**Key Features**:
- Agent performance metrics
- Ecosystem agent breakdown
- Popular agents ranking
- Performance statistics and trends

#### **`GET /analytics/ecosystems/comparison` - Ecosystem Comparison**
**Purpose**: Get cross-ecosystem comparison data from latest analytics snapshot.

**Key Features**:
- Cross-ecosystem comparison metrics
- User, agent, and conversation counts
- Cost comparison data
- Activity scoring and ranking

#### **`GET /analytics/costs/platform` - Platform Costs**
**Purpose**: Get platform-wide cost breakdown from analytics snapshot data.

**Key Features**:
- Total platform cost calculation
- Cost breakdown by provider
- Cost breakdown by ecosystem
- Time-range filtering support

#### **`GET /analytics/growth-trends` - Growth Trends**
**Purpose**: Get platform growth trends from analytics snapshot data.

**Key Features**:
- Time-series growth data
- Multiple time range support (1w, 1m, 3m)
- Growth rate calculations
- User, agent, conversation, and message trends

#### **`GET /analytics/platform-stats` - Platform Statistics**
**Purpose**: Get platform statistics from latest analytics snapshot data.

**Key Features**:
- Comprehensive platform metrics
- Ecosystem comparison data
- Cost and usage statistics
- System performance metrics

### 3. Ecosystem-Specific Analytics

#### **`GET /analytics/ecosystems/{ecosystem_id}/agent-performance` - Ecosystem Agent Performance**
**Purpose**: Get agent performance data for a specific ecosystem.

#### **`GET /analytics/ecosystems/{ecosystem_id}/user-engagement` - User Engagement**
**Purpose**: Get user engagement data for a specific ecosystem.

#### **`GET /analytics/ecosystems/{ecosystem_id}/costs` - Ecosystem Costs**
**Purpose**: Get cost data for a specific ecosystem (placeholder implementation).

#### **`GET /analytics/ecosystems/{ecosystem_id}/workflow-analytics` - Workflow Analytics**
**Purpose**: Get workflow analytics for a specific ecosystem (placeholder implementation).

### 4. Specialized Analytics

#### **`GET /analytics/ecosystems/{ecosystem_id}/debates/recent` - Recent Debates**
**Purpose**: Get recent debate conversations for an ecosystem.

#### **`GET /analytics/debates/{conversation_id}/summary` - Debate Summary**
**Purpose**: Get detailed summary of a specific debate conversation.

## Integration with Other Modules

### 1. Database Models
```python
from modules.models import (
    Conversation, Message, Agent, Ecosystem, User, Task, 
    PlatformAnalytics, EcosystemAnalytics, UserEcosystemMembership
)
```

### 2. Database Session
```python
from modules.database import get_db
```

## Usage Examples

### 1. Get Conversation Statistics
```python
import requests

response = requests.get("/analytics/conversations/stats?time_range=30d")
stats = response.json()

print(f"Total Conversations: {stats['total_conversations']}")
print(f"Active Conversations: {stats['active_conversations']}")
print(f"Total Messages: {stats['total_messages']}")
```

### 2. Get Agent Performance
```python
import requests

response = requests.get("/analytics/agents/performance")
performance = response.json()

print(f"Total Agents: {performance['total_agents']}")
print(f"Active Agents: {performance['active_agents']}")
print(f"System Agents: {performance['system_agents']}")
```

### 3. Get Platform Costs
```python
import requests

response = requests.get("/analytics/costs/platform?time_range=30d")
costs = response.json()

print(f"Total Cost: ${costs['total_cost']}")
print(f"Cost by Provider: {costs['cost_by_provider']}")
print(f"Cost by Ecosystem: {costs['cost_by_ecosystem']}")
```

### 4. Get Growth Trends
```python
import requests

response = requests.get("/analytics/growth-trends?time_range=30d")
trends = response.json()

print(f"User Growth Rate: {trends['growth_data']['users']['growth_rate']}%")
print(f"Conversation Growth Rate: {trends['growth_data']['conversations']['growth_rate']}%")
```

## Performance Considerations

### 1. Snapshot-Based Analytics
- Uses pre-calculated analytics snapshots for performance
- Avoids complex real-time calculations
- Efficient data retrieval from analytics tables

### 2. Error Handling
- Graceful fallback to empty data on errors
- Comprehensive error logging
- Robust exception handling

### 3. Data Processing
- Efficient JSON parsing and processing
- Optimized database queries
- Minimal data transformation overhead

## Security Considerations

### 1. Access Control
- No authentication required for public analytics
- Ecosystem-specific data isolation
- Proper data sanitization

### 2. Data Privacy
- No sensitive user data exposure
- Aggregated statistics only
- Proper data anonymization

## Dependencies

### External Libraries
- **`fastapi`**: Web framework and API routing
- **`sqlalchemy`**: Database ORM
- **`datetime`**: Date and time handling

### Internal Modules
- **`modules.models`**: Database models
- **`modules.database`**: Database session management

## Future Enhancements

### Planned Features
- **Real-time Analytics**: Real-time analytics data processing
- **Advanced Filtering**: More sophisticated filtering options
- **Custom Dashboards**: Customizable analytics dashboards
- **Export Functionality**: Data export capabilities
- **Advanced Visualizations**: Enhanced data visualization support
