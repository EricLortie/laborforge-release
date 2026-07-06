# Analytics Implementation Guide

## 📊 Overview

This guide outlines the comprehensive analytics system required to capture and generate the data necessary for a sophisticated analytics dashboard in LaborForge. The system transforms basic operational data into actionable business intelligence.

## 🎯 Current State Analysis

### ✅ What's Already Available
- **Basic Conversation Analytics**: `modules/analytics.py` provides comprehensive conversation analysis
- **Token Tracking**: Basic token counting in conversations
- **Performance Logging**: Structured logging with performance metrics
- **Database Models**: `ConversationAnalytics` table exists
- **Cost Estimation**: Rough cost calculation based on tokens

### ❌ What's Missing for Comprehensive Analytics
- **Exact Cost Tracking**: Provider-specific pricing calculations
- **User Behavior Tracking**: Page views, feature usage, session data
- **Real-Time Metrics**: Live performance and usage metrics
- **Advanced Analytics**: Sentiment analysis, topic modeling, clustering
- **Agent Performance**: Response quality and user satisfaction tracking
- **Tool Usage Analytics**: Detailed tool usage patterns

---

## 🚀 New Data Capture Modules Required

### 1. Enhanced Cost & Usage Tracking

#### A. Provider-Specific Cost Tracking
```python
# New module: modules/cost_tracker.py
class CostTracker:
    def __init__(self):
        self.provider_costs = {
            'openai': {
                'gpt-4': {'input': 0.03, 'output': 0.06},
                'gpt-3.5-turbo': {'input': 0.0015, 'output': 0.002}
            },
            'anthropic': {
                'claude-3-opus': {'input': 0.015, 'output': 0.075},
                'claude-3-sonnet': {'input': 0.003, 'output': 0.015}
            }
        }
    
    def calculate_exact_cost(self, provider: str, model: str, 
                           input_tokens: int, output_tokens: int) -> float:
        """Calculate exact cost based on provider pricing."""
        if provider not in self.provider_costs:
            return 0.0
        
        if model not in self.provider_costs[provider]:
            return 0.0
        
        costs = self.provider_costs[provider][model]
        input_cost = (input_tokens / 1000) * costs['input']
        output_cost = (output_tokens / 1000) * costs['output']
        return input_cost + output_cost
    
    def track_usage(self, ecosystem_id: int, provider: str, model: str,
                   input_tokens: int, output_tokens: int, cost: float):
        """Store detailed usage data."""
        # Implementation for storing usage data
        pass
```

#### B. Enhanced Message Model
```python
# Update modules/models.py - Message class
class Message(Base):
    # ... existing fields ...
    
    # Enhanced tracking fields
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    exact_cost = Column(Float, nullable=True)
    provider = Column(String, nullable=True)
    model = Column(String, nullable=True)
    response_time_ms = Column(Integer, nullable=True)
    user_satisfaction_score = Column(Float, nullable=True)  # Future: user ratings
```

### 2. User Behavior Tracking

#### A. User Activity Tracking
```python
# New module: modules/user_analytics.py
class UserActivityTracker:
    def track_page_view(self, user_id: int, ecosystem_id: int, 
                       page: str, duration: int):
        """Track user page views and time spent."""
        # Implementation for tracking page views
        pass
    
    def track_feature_usage(self, user_id: int, ecosystem_id: int,
                          feature: str, action: str):
        """Track which features users interact with."""
        # Implementation for tracking feature usage
        pass
    
    def track_session_data(self, user_id: int, ecosystem_id: int,
                          session_start: datetime, session_end: datetime):
        """Track session duration and activity."""
        # Implementation for tracking session data
        pass
```

#### B. User Analytics Database Model
```python
# New model in modules/models.py
class UserActivity(Base):
    __tablename__ = "user_activity"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    activity_type = Column(String, nullable=False)  # page_view, feature_usage, etc.
    activity_data = Column(JSON, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), server_default=func.now())
```

### 3. Real-Time Metrics Collection

#### A. Metrics Aggregator
```python
# New module: modules/metrics_aggregator.py
class MetricsAggregator:
    def __init__(self):
        self.redis_client = redis.Redis()  # For real-time metrics
    
    def increment_counter(self, metric_name: str, ecosystem_id: int, 
                         value: int = 1):
        """Increment real-time counters."""
        key = f"metrics:{ecosystem_id}:{metric_name}"
        self.redis_client.incr(key, value)
    
    def record_timing(self, metric_name: str, ecosystem_id: int, 
                     duration_ms: int):
        """Record timing metrics."""
        key = f"timing:{ecosystem_id}:{metric_name}"
        self.redis_client.lpush(key, duration_ms)
        self.redis_client.ltrim(key, 0, 999)  # Keep last 1000 values
    
    def get_aggregated_metrics(self, ecosystem_id: int, 
                              time_range: str) -> Dict:
        """Get aggregated metrics for dashboard."""
        # Implementation for retrieving aggregated metrics
        pass
```

#### B. Performance Monitoring
```python
# Enhanced modules/logging_utils.py
class PerformanceMonitor:
    def track_api_call(self, endpoint: str, duration_ms: int, 
                      status_code: int, ecosystem_id: int):
        """Track API performance."""
        # Implementation for tracking API calls
        pass
    
    def track_llm_call(self, provider: str, model: str, 
                      duration_ms: int, tokens_used: int):
        """Track LLM performance."""
        # Implementation for tracking LLM calls
        pass
```

### 4. Advanced Analytics Processing

#### A. Conversation Sentiment Analysis
```python
# Enhanced modules/analytics.py
class SentimentAnalyzer:
    def analyze_message_sentiment(self, content: str) -> Dict:
        """Use NLP libraries for sentiment analysis."""
        # Implementation using libraries like TextBlob or VADER
        pass
    
    def analyze_conversation_tone(self, messages: List[Message]) -> Dict:
        """Analyze overall conversation tone."""
        # Implementation for conversation-level sentiment
        pass
```

#### B. Topic Modeling & Clustering
```python
# New module: modules/topic_analyzer.py
class TopicAnalyzer:
    def extract_topics(self, messages: List[Message]) -> List[str]:
        """Extract conversation topics."""
        # Implementation using NLP libraries
        pass
    
    def cluster_conversations(self, conversations: List[Conversation]) -> Dict:
        """Group similar conversations."""
        # Implementation for conversation clustering
        pass
```

### 5. Agent Performance Analytics

#### A. Agent Performance Tracker
```python
# New module: modules/agent_analytics.py
class AgentPerformanceTracker:
    def track_agent_response(self, agent_id: int, conversation_id: int,
                           response_quality: float, user_satisfaction: float):
        """Track agent performance metrics."""
        # Implementation for tracking agent performance
        pass
    
    def calculate_agent_metrics(self, agent_id: int, 
                              time_range: str) -> Dict:
        """Calculate agent performance over time."""
        # Implementation for agent metrics calculation
        pass
```

#### B. Tool Usage Analytics
```python
# Enhanced modules/api/tools.py
class ToolUsageTracker:
    def track_tool_usage(self, tool_name: str, ecosystem_id: int,
                        success: bool, duration_ms: int):
        """Track tool usage patterns."""
        # Implementation for tracking tool usage
        pass
    
    def get_tool_analytics(self, ecosystem_id: int) -> Dict:
        """Get tool usage analytics."""
        # Implementation for tool analytics
        pass
```

---

## 🔗 Integration Points Required

### 1. Conversation Flow Integration
```python
# Update modules/api/conversations.py
async def add_message(conversation_id: int, message: MessageCreateDTO, ...):
    # ... existing code ...
    
    # NEW: Enhanced tracking
    start_time = time.time()
    
    # Track user message
    user_activity_tracker.track_feature_usage(
        user.id, ecosystem_id, "chat", "send_message"
    )
    
    # Generate agent response
    agent_message = await _generate_agent_response(...)
    
    # Track response metrics
    response_time = (time.time() - start_time) * 1000
    cost_tracker.track_usage(
        ecosystem_id, agent.provider, agent.model,
        input_tokens, output_tokens, exact_cost
    )
    
    # Update analytics
    conversation_analyzer.analyze_conversation(conversation_id)
```

### 2. Frontend Integration
```typescript
// Enhanced frontend/src/api/index.ts
export const trackUserActivity = (activity: {
  type: string;
  data?: any;
  duration?: number;
}) => api.post('/analytics/user-activity', activity);

export const trackFeatureUsage = (feature: string, action: string) =>
  trackUserActivity({ type: 'feature_usage', data: { feature, action } });

export const trackPageView = (page: string, duration: number) =>
  trackUserActivity({ type: 'page_view', data: { page }, duration });
```

### 3. Real-Time Dashboard Updates
```typescript
// New frontend/src/hooks/useAnalytics.ts
export const useRealTimeMetrics = (ecosystemId: number) => {
  return useQuery({
    queryKey: ['analytics', 'realtime', ecosystemId],
    queryFn: () => getRealTimeMetrics(ecosystemId),
    refetchInterval: 30000, // Update every 30 seconds
  });
};
```

---

## 📊 Database Schema Updates

### 1. New Analytics Tables
```sql
-- User activity tracking
CREATE TABLE user_activity (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users(id),
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    activity_type VARCHAR(50) NOT NULL,
    activity_data JSONB,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Real-time metrics
CREATE TABLE realtime_metrics (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    metric_name VARCHAR(100) NOT NULL,
    metric_value FLOAT NOT NULL,
    timestamp TIMESTAMP DEFAULT NOW()
);

-- Cost tracking
CREATE TABLE cost_tracking (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER REFERENCES ecosystems(id),
    provider VARCHAR(50) NOT NULL,
    model VARCHAR(100) NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cost FLOAT NOT NULL,
    created_at TIMESTAMP DEFAULT NOW()
);

-- Agent performance
CREATE TABLE agent_performance (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER REFERENCES agents(id),
    conversation_id INTEGER REFERENCES conversations(id),
    response_quality FLOAT,
    user_satisfaction FLOAT,
    response_time_ms INTEGER,
    created_at TIMESTAMP DEFAULT NOW()
);
```

---

## 🎯 Implementation Priority

### Phase 1: Core Data Capture (2-3 weeks)
1. **Enhanced Cost Tracking**: Implement exact cost calculation
2. **User Activity Tracking**: Basic page views and feature usage
3. **Performance Monitoring**: API and LLM response times
4. **Database Schema Updates**: Add new analytics tables

### Phase 2: Advanced Analytics (3-4 weeks)
1. **Sentiment Analysis**: Implement NLP-based sentiment analysis
2. **Topic Modeling**: Add conversation topic extraction
3. **Agent Performance**: Track agent response quality
4. **Real-Time Metrics**: Implement Redis-based real-time tracking

### Phase 3: Dashboard Integration (2-3 weeks)
1. **Chart.js Integration**: Add visualization components
2. **Real-Time Updates**: Implement WebSocket connections
3. **Custom Reports**: Build report generation system
4. **Export Functionality**: Add data export capabilities

---

## 📈 Analytics Dashboard Features

### Real-Time Metrics
- **Active Users**: Current users in the system
- **Conversation Volume**: Messages per minute/hour
- **System Performance**: Response times and error rates
- **Cost Tracking**: Real-time cost per ecosystem

### Historical Analytics
- **Usage Trends**: Daily/weekly/monthly usage patterns
- **Cost Analysis**: Cost breakdown by provider and model
- **User Behavior**: Feature adoption and engagement
- **Performance Trends**: System performance over time

### Advanced Insights
- **Conversation Quality**: Sentiment and satisfaction scores
- **Topic Analysis**: Most discussed topics and trends
- **Agent Performance**: Response quality and user satisfaction
- **Tool Usage**: Most/least used tools and patterns

### Business Intelligence
- **ROI Analysis**: Return on investment metrics
- **User Segmentation**: Different user types and behaviors
- **Predictive Analytics**: Usage forecasting
- **Custom Reports**: User-defined analytics

---

## 🔧 Technical Requirements

### Dependencies
```python
# Additional Python packages needed
redis>=4.0.0
textblob>=0.17.1
vaderSentiment>=3.3.2
scikit-learn>=1.0.0
numpy>=1.21.0
pandas>=1.3.0
```

### Infrastructure
- **Redis**: For real-time metrics storage
- **PostgreSQL**: Enhanced with analytics tables
- **WebSocket**: For real-time dashboard updates
- **Background Workers**: For analytics processing

### Performance Considerations
- **Caching**: Redis-based caching for frequently accessed metrics
- **Batch Processing**: Background jobs for heavy analytics
- **Data Retention**: Policies for analytics data retention
- **Scalability**: Horizontal scaling for analytics processing

---

## 📝 Monitoring & Maintenance

### Health Checks
- **Data Pipeline Health**: Monitor analytics data flow
- **Performance Alerts**: Alert on slow analytics processing
- **Storage Monitoring**: Monitor analytics data storage
- **Cost Monitoring**: Track analytics infrastructure costs

### Maintenance Tasks
- **Data Cleanup**: Regular cleanup of old analytics data
- **Performance Optimization**: Optimize slow queries
- **Schema Updates**: Update analytics schema as needed
- **Backup & Recovery**: Backup analytics data

---

## 🚀 Getting Started

### 1. Setup Analytics Infrastructure
```bash
# Install Redis
docker run -d --name redis-analytics -p 6379:6379 redis:alpine

# Install additional Python packages
pip install redis textblob vaderSentiment scikit-learn
```

### 2. Initialize Analytics Database
```bash
# Run database migrations for analytics tables
alembic revision --autogenerate -m "Add analytics tables"
alembic upgrade head
```

### 3. Configure Analytics Settings
```yaml
# config/settings.yaml
analytics:
  enabled: true
  redis_url: redis://localhost:6379
  retention_days: 90
  batch_size: 1000
  real_time_enabled: true
```

### 4. Start Analytics Collection
```python
# Initialize analytics in your application
from modules.analytics import ConversationAnalyzer
from modules.cost_tracker import CostTracker
from modules.user_analytics import UserActivityTracker

# Start collecting analytics data
```

---

## 📚 Related Documentation

- [Conversation Memory Guide](../tutorials/CONVERSATION_MEMORY_GUIDE.md)
- [Logging Guide](../tutorials/LOGGING_GUIDE.md)
- [LangChain Integration Guide](../tutorials/LANGCHAIN_INTEGRATION_GUIDE.md)
- [Multi-Ecosystem Setup Guide](../tutorials/MULTI_ECOSYSTEM_SETUP.md)

---

*Last Updated: [Current Date]*
*Next Review: [Next Review Date]* 