# Cost Tracker

## Overview

The Cost Tracker module provides accurate, real-time cost calculation for LLM usage across the LaborForge platform. This module tracks token usage, calculates costs based on current pricing, and provides comprehensive cost analytics for conversations, agents, and ecosystems.

## Key Features

- **Real-time Cost Calculation**: Calculate costs as they occur during LLM interactions
- **Multi-Provider Support**: Support for OpenAI, Anthropic, Google Gemini, and other providers
- **Token Tracking**: Track input and output tokens for accurate cost calculation
- **Cost Analytics**: Provide cost breakdowns by conversation, agent, and ecosystem
- **Database Integration**: Store cost data in the database for historical analysis
- **Fallback Strategies**: Graceful handling when pricing data is unavailable

## Core Classes

### CostTracker

Main class for cost tracking and calculation.

#### Initialization

```python
def __init__(self):
    self.session = SessionLocal()
    self.pricing_data = {}
    self._load_pricing_data()
```

**Dependencies:**
- `SessionLocal`: Database session for data access
- `Message`, `Conversation`, `ConversationAnalytics`, `Ecosystem`: Database models
- LangChain callbacks for cost tracking

#### Core Methods

##### `track_message_cost(message_id: int, provider: str, model: str, input_tokens: int, output_tokens: int, ecosystem_id: int = None) -> Dict[str, Any]`
Track cost for a specific message.

**Parameters:**
- `message_id` (int): Message identifier
- `provider` (str): LLM provider (openai, anthropic, gemini, etc.)
- `model` (str): Model name
- `input_tokens` (int): Number of input tokens
- `output_tokens` (int): Number of output tokens
- `ecosystem_id` (int, optional): Ecosystem identifier

**Returns:**
- `Dict[str, Any]`: Cost tracking information

**Example:**
```python
from modules.cost_tracker import CostTracker

tracker = CostTracker()

# Track message cost
cost_info = tracker.track_message_cost(
    message_id=123,
    provider="openai",
    model="gpt-4",
    input_tokens=100,
    output_tokens=50,
    ecosystem_id=1
)

print(f"Total cost: ${cost_info['total_cost']:.4f}")
print(f"Input cost: ${cost_info['input_cost']:.4f}")
print(f"Output cost: ${cost_info['output_cost']:.4f}")
```

**Cost Information Format:**
```python
{
    "message_id": 123,
    "provider": "openai",
    "model": "gpt-4",
    "input_tokens": 100,
    "output_tokens": 50,
    "input_cost": 0.003,
    "output_cost": 0.003,
    "total_cost": 0.006,
    "pricing_source": "database",
    "timestamp": "2024-01-01T10:00:00Z"
}
```

##### `calculate_conversation_cost(conversation_id: int) -> Dict[str, Any]`
Calculate total cost for a conversation.

**Parameters:**
- `conversation_id` (int): Conversation identifier

**Returns:**
- `Dict[str, Any]`: Conversation cost summary

**Example:**
```python
# Calculate conversation cost
conversation_cost = tracker.calculate_conversation_cost(conversation_id=456)

print(f"Total conversation cost: ${conversation_cost['total_cost']:.4f}")
print(f"Message count: {conversation_cost['message_count']}")
print(f"Average cost per message: ${conversation_cost['avg_cost_per_message']:.4f}")
```

**Conversation Cost Format:**
```python
{
    "conversation_id": 456,
    "total_cost": 0.125,
    "message_count": 10,
    "avg_cost_per_message": 0.0125,
    "cost_by_provider": {
        "openai": 0.100,
        "anthropic": 0.025
    },
    "cost_by_model": {
        "gpt-4": 0.080,
        "gpt-3.5-turbo": 0.020,
        "claude-3-sonnet": 0.025
    },
    "timestamp": "2024-01-01T10:00:00Z"
}
```

##### `get_ecosystem_cost_summary(ecosystem_id: int, days: int = 30) -> Dict[str, Any]`
Get cost summary for an ecosystem over a specified period.

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier
- `days` (int): Number of days to analyze (default: 30)

**Returns:**
- `Dict[str, Any]`: Ecosystem cost summary

**Example:**
```python
# Get ecosystem cost summary
ecosystem_cost = tracker.get_ecosystem_cost_summary(ecosystem_id=1, days=30)

print(f"Total ecosystem cost: ${ecosystem_cost['total_cost']:.2f}")
print(f"Daily average: ${ecosystem_cost['daily_average']:.2f}")
print(f"Conversation count: {ecosystem_cost['conversation_count']}")
```

**Ecosystem Cost Format:**
```python
{
    "ecosystem_id": 1,
    "total_cost": 125.50,
    "daily_average": 4.18,
    "conversation_count": 150,
    "message_count": 1250,
    "cost_by_provider": {
        "openai": 100.00,
        "anthropic": 25.50
    },
    "cost_trend": [
        {"date": "2024-01-01", "cost": 5.20},
        {"date": "2024-01-02", "cost": 4.80},
        # ... more daily costs
    ],
    "period_days": 30
}
```

##### `get_pricing_data(provider: str, model: str) -> Dict[str, float]`
Get current pricing data for a specific provider and model.

**Parameters:**
- `provider` (str): Provider name
- `model` (str): Model name

**Returns:**
- `Dict[str, float]`: Pricing data (input and output costs per 1K tokens)

**Example:**
```python
# Get pricing data
pricing = tracker.get_pricing_data("openai", "gpt-4")

print(f"Input cost per 1K tokens: ${pricing['input']:.4f}")
print(f"Output cost per 1K tokens: ${pricing['output']:.4f}")
```

## Usage Examples

### Basic Cost Tracking
```python
from modules.cost_tracker import CostTracker

# Initialize tracker
tracker = CostTracker()

# Track a single message
cost_info = tracker.track_message_cost(
    message_id=123,
    provider="openai",
    model="gpt-4",
    input_tokens=150,
    output_tokens=75,
    ecosystem_id=1
)

print(f"Message cost: ${cost_info['total_cost']:.4f}")
```

### Conversation Cost Analysis
```python
# Analyze conversation costs
conversation_id = 456
conversation_cost = tracker.calculate_conversation_cost(conversation_id)

print(f"Conversation {conversation_id} cost breakdown:")
print(f"  Total: ${conversation_cost['total_cost']:.4f}")
print(f"  Messages: {conversation_cost['message_count']}")
print(f"  Average per message: ${conversation_cost['avg_cost_per_message']:.4f}")

# Cost by provider
for provider, cost in conversation_cost['cost_by_provider'].items():
    print(f"  {provider}: ${cost:.4f}")
```

### Ecosystem Cost Monitoring
```python
# Monitor ecosystem costs
ecosystem_id = 1
ecosystem_cost = tracker.get_ecosystem_cost_summary(ecosystem_id, days=7)

print(f"Ecosystem {ecosystem_id} cost summary (last 7 days):")
print(f"  Total cost: ${ecosystem_cost['total_cost']:.2f}")
print(f"  Daily average: ${ecosystem_cost['daily_average']:.2f}")
print(f"  Conversations: {ecosystem_cost['conversation_count']}")

# Cost trend analysis
print("Daily cost trend:")
for day_data in ecosystem_cost['cost_trend']:
    print(f"  {day_data['date']}: ${day_data['cost']:.2f}")
```

### Batch Cost Tracking
```python
def track_multiple_messages(messages_data: List[Dict[str, Any]]):
    """Track costs for multiple messages."""
    total_cost = 0.0
    
    for message_data in messages_data:
        cost_info = tracker.track_message_cost(
            message_id=message_data['message_id'],
            provider=message_data['provider'],
            model=message_data['model'],
            input_tokens=message_data['input_tokens'],
            output_tokens=message_data['output_tokens'],
            ecosystem_id=message_data.get('ecosystem_id')
        )
        
        total_cost += cost_info['total_cost']
        print(f"Message {message_data['message_id']}: ${cost_info['total_cost']:.4f}")
    
    print(f"Total batch cost: ${total_cost:.4f}")
    return total_cost

# Track multiple messages
messages = [
    {
        "message_id": 123,
        "provider": "openai",
        "model": "gpt-4",
        "input_tokens": 100,
        "output_tokens": 50,
        "ecosystem_id": 1
    },
    {
        "message_id": 124,
        "provider": "anthropic",
        "model": "claude-3-sonnet",
        "input_tokens": 80,
        "output_tokens": 40,
        "ecosystem_id": 1
    }
]

total_cost = track_multiple_messages(messages)
```

## Integration with LaborForge

### LangChain Integration
```python
# The tracker integrates with LangChain callbacks
from langchain_community.callbacks.manager import get_openai_callback

# Use with LangChain callbacks
with get_openai_callback() as cb:
    # Your LLM call here
    response = llm.invoke("Hello, world!")
    
    # Track the cost
    cost_info = tracker.track_message_cost(
        message_id=message_id,
        provider="openai",
        model="gpt-4",
        input_tokens=cb.total_tokens,
        output_tokens=cb.completion_tokens,
        ecosystem_id=ecosystem_id
    )
```

### Database Integration
```python
# Cost data is stored in the database
from modules.models import Message, ConversationAnalytics

# Access cost data
def get_message_costs(conversation_id: int):
    """Get all message costs for a conversation."""
    messages = session.query(Message).filter_by(conversation_id=conversation_id).all()
    
    total_cost = 0.0
    for message in messages:
        if hasattr(message, 'cost_data') and message.cost_data:
            total_cost += message.cost_data.get('total_cost', 0.0)
    
    return total_cost
```

### Analytics Integration
```python
# The tracker integrates with analytics
from modules.analytics_collector import AnalyticsCollector

# Include cost data in analytics
analytics_collector = AnalyticsCollector()
platform_analytics = analytics_collector.collect_platform_analytics()

# Cost data is automatically included in analytics
print(f"Total platform cost: ${platform_analytics['total_costs']:.2f}")
print(f"Cost per conversation: ${platform_analytics['cost_per_conversation']:.4f}")
```

## Performance Considerations

### Cost Calculation Efficiency
- **Pricing Cache**: Cache pricing data to avoid repeated database queries
- **Batch Processing**: Process multiple messages efficiently
- **Database Optimization**: Use efficient database queries for cost calculations
- **Memory Management**: Handle large datasets efficiently

### Real-time Tracking
- **Async Processing**: Use async processing for real-time cost tracking
- **Queue System**: Implement queue-based cost tracking for high volume
- **Resource Monitoring**: Monitor database and memory usage during tracking

## Error Handling

### Pricing Data Errors
```python
try:
    cost_info = tracker.track_message_cost(...)
except Exception as e:
    logger.error(f"Cost tracking failed: {e}")
    # Return fallback cost information
    return {
        "total_cost": 0.0,
        "error": str(e),
        "fallback": True
    }
```

### Database Errors
```python
try:
    conversation_cost = tracker.calculate_conversation_cost(conversation_id)
except Exception as e:
    logger.error(f"Failed to calculate conversation cost: {e}")
    return {"error": str(e), "total_cost": 0.0}
```

## Security Considerations

### Cost Data Privacy
- **Ecosystem Isolation**: Ensure cost data is properly isolated between ecosystems
- **Access Control**: Implement proper access controls for cost data
- **Audit Logging**: Log cost tracking activities for audit purposes

### Data Integrity
- **Validation**: Validate cost calculations and pricing data
- **Error Handling**: Handle pricing data errors gracefully
- **Fallback Strategies**: Implement fallback strategies when pricing data is unavailable

## Dependencies

- `os`: Operating system interface
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `datetime`: Date and time operations
- `dataclasses.dataclass`: Data class definitions
- `sqlalchemy.orm.Session`: Database session management
- `sqlalchemy.func`: Database functions
- `modules.models`: Database models
- `modules.database.SessionLocal`: Database access

### Optional Dependencies
- `langchain_community.callbacks.manager`: LangChain callbacks (optional)
- `langchain_openai.ChatOpenAI`: OpenAI integration (optional)
- `langchain_anthropic.ChatAnthropic`: Anthropic integration (optional)
- `langchain_google_genai.ChatGoogleGenerativeAI`: Gemini integration (optional)
