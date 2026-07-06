# Analytics Module

## Overview

The Analytics Module provides comprehensive analytics capabilities for conversations, including sentiment analysis, topic extraction, complexity scoring, and preparation for meta-agent analysis. This module enables deep insights into conversation patterns, user behavior, and system performance.

## Key Features

- **Conversation Analysis**: Deep analysis of conversation patterns and content
- **Sentiment Analysis**: Automated sentiment detection and scoring
- **Topic Extraction**: Automatic topic identification and categorization
- **Complexity Scoring**: Assessment of conversation complexity and technical depth
- **Meta-Agent Preparation**: Data preparation for advanced AI analysis
- **Performance Metrics**: Conversation and system performance tracking

## Core Classes

### ConversationAnalyzer

Main class for analyzing conversations and extracting insights.

#### Initialization

```python
def __init__(self):
    self.session = SessionLocal()
```

**Dependencies:**
- `SessionLocal`: Database session for data access
- `Conversation`, `Message`, `ConversationAnalytics`: Database models

#### Core Methods

##### `analyze_conversation(conversation_id: int, user_id: str = None, ecosystem_id: int = None) -> Dict`
Perform comprehensive analysis of a conversation.

**Parameters:**
- `conversation_id` (int): ID of the conversation to analyze
- `user_id` (str, optional): User ID for context
- `ecosystem_id` (int, optional): Ecosystem ID for context

**Returns:**
- `Dict`: Comprehensive analysis results

**Example:**
```python
from modules.analytics import ConversationAnalyzer

analyzer = ConversationAnalyzer()
analysis = analyzer.analyze_conversation(
    conversation_id=123,
    user_id="user_456",
    ecosystem_id=1
)

print(f"Sentiment: {analysis['sentiment']}")
print(f"Topics: {analysis['topics']}")
print(f"Complexity: {analysis['complexity_score']}")
```

**Analysis Results:**
```python
{
    "conversation_id": 123,
    "message_count": 15,
    "duration_minutes": 45,
    "sentiment": "positive",
    "sentiment_score": 0.75,
    "topics": ["machine learning", "python", "data science"],
    "complexity_score": 0.8,
    "technical_depth": "high",
    "user_engagement": 0.9,
    "agent_performance": 0.85,
    "key_insights": [...],
    "meta_agent_data": {...}
}
```

##### `extract_sentiment(messages: List[Message]) -> Dict[str, Any]`
Extract sentiment analysis from conversation messages.

**Parameters:**
- `messages` (List[Message]): List of conversation messages

**Returns:**
- `Dict[str, Any]`: Sentiment analysis results

**Example:**
```python
sentiment = analyzer.extract_sentiment(messages)
print(f"Overall sentiment: {sentiment['overall_sentiment']}")
print(f"Confidence: {sentiment['confidence']}")
```

**Sentiment Analysis:**
- **Overall Sentiment**: positive, negative, neutral
- **Confidence Score**: 0.0 to 1.0
- **Per-Message Sentiment**: Individual message analysis
- **Sentiment Trends**: Changes over time

##### `extract_topics(messages: List[Message]) -> List[str]`
Extract topics from conversation messages.

**Parameters:**
- `messages` (List[Message]): List of conversation messages

**Returns:**
- `List[str]`: List of identified topics

**Example:**
```python
topics = analyzer.extract_topics(messages)
print(f"Identified topics: {topics}")
```

**Topic Extraction:**
- **Keyword Analysis**: Frequency-based topic identification
- **Context Analysis**: Semantic topic understanding
- **Topic Clustering**: Grouping related topics
- **Relevance Scoring**: Topic importance ranking

##### `calculate_complexity_score(messages: List[Message]) -> float`
Calculate conversation complexity score.

**Parameters:**
- `messages` (List[Message]): List of conversation messages

**Returns:**
- `float`: Complexity score (0.0 to 1.0)

**Example:**
```python
complexity = analyzer.calculate_complexity_score(messages)
print(f"Complexity score: {complexity}")
```

**Complexity Factors:**
- **Technical Terms**: Presence of technical vocabulary
- **Message Length**: Average message complexity
- **Question Complexity**: Sophistication of questions
- **Context Depth**: Multi-turn context understanding

## Usage Examples

### Basic Conversation Analysis
```python
from modules.analytics import ConversationAnalyzer

# Initialize analyzer
analyzer = ConversationAnalyzer()

# Analyze a conversation
analysis = analyzer.analyze_conversation(conversation_id=123)

# Access analysis results
print(f"Conversation ID: {analysis['conversation_id']}")
print(f"Message Count: {analysis['message_count']}")
print(f"Duration: {analysis['duration_minutes']} minutes")
print(f"Sentiment: {analysis['sentiment']} ({analysis['sentiment_score']})")
print(f"Topics: {', '.join(analysis['topics'])}")
print(f"Complexity: {analysis['complexity_score']}")
```

### Advanced Analysis
```python
# Get detailed sentiment analysis
sentiment_details = analyzer.extract_sentiment(messages)
print(f"Overall: {sentiment_details['overall_sentiment']}")
print(f"Confidence: {sentiment_details['confidence']}")

# Get topic analysis
topics = analyzer.extract_topics(messages)
print(f"Primary topics: {topics[:3]}")
print(f"All topics: {topics}")

# Get complexity analysis
complexity = analyzer.calculate_complexity_score(messages)
print(f"Technical depth: {complexity}")
```

### Batch Analysis
```python
# Analyze multiple conversations
conversation_ids = [123, 124, 125, 126]
analyses = []

for conv_id in conversation_ids:
    try:
        analysis = analyzer.analyze_conversation(conv_id)
        analyses.append(analysis)
    except Exception as e:
        print(f"Failed to analyze conversation {conv_id}: {e}")

# Aggregate results
total_messages = sum(a['message_count'] for a in analyses)
avg_sentiment = sum(a['sentiment_score'] for a in analyses) / len(analyses)
all_topics = set()
for analysis in analyses:
    all_topics.update(analysis['topics'])

print(f"Total messages analyzed: {total_messages}")
print(f"Average sentiment: {avg_sentiment}")
print(f"All topics found: {sorted(all_topics)}")
```

## Integration with LaborForge

### Database Integration
```python
# The analyzer integrates with LaborForge's database models
from modules.models import Conversation, Message, ConversationAnalytics

# Access conversation data
conversation = session.query(Conversation).filter_by(id=123).first()
messages = session.query(Message).filter_by(conversation_id=123).all()

# Perform analysis
analyzer = ConversationAnalyzer()
analysis = analyzer.analyze_conversation(123)
```

### Ecosystem Support
```python
# Multi-tenant analytics
analysis = analyzer.analyze_conversation(
    conversation_id=123,
    ecosystem_id=1  # Specific ecosystem context
)
```

### API Integration
```python
# Use with LaborForge API
@app.get("/api/analytics/conversation/{conversation_id}")
def get_conversation_analysis(conversation_id: int):
    analyzer = ConversationAnalyzer()
    analysis = analyzer.analyze_conversation(conversation_id)
    return analysis
```

## Performance Considerations

### Optimization
- **Batch Processing**: Analyze multiple conversations efficiently
- **Caching**: Cache analysis results for frequently accessed conversations
- **Database Queries**: Optimize database queries for large datasets
- **Memory Management**: Handle large conversation datasets efficiently

### Scalability
- **Async Processing**: Use async processing for large-scale analysis
- **Queue System**: Implement queue-based analysis for high volume
- **Resource Monitoring**: Monitor CPU and memory usage during analysis

## Error Handling

### Common Errors
```python
try:
    analysis = analyzer.analyze_conversation(conversation_id=999)
except ValueError as e:
    print(f"Conversation not found: {e}")
except Exception as e:
    print(f"Analysis failed: {e}")
```

### Graceful Degradation
```python
# Handle missing data gracefully
if not messages:
    logger.warning("No messages found in conversation")
    return {"error": "No messages found in conversation"}
```

## Security Considerations

### Data Privacy
- **User Data**: Ensure user privacy in analysis
- **Sensitive Content**: Handle sensitive conversation content appropriately
- **Access Control**: Implement proper access controls for analytics data

### Data Retention
- **Analysis Storage**: Store analysis results securely
- **Data Cleanup**: Implement data retention policies
- **Audit Logging**: Log analytics access and usage

## Dependencies

- `re`: Regular expressions for text processing
- `json`: JSON data handling
- `datetime`: Date and time operations
- `collections.Counter`: Frequency counting
- `statistics`: Statistical calculations
- `modules.database.SessionLocal`: Database access
- `modules.models`: Database models
- `modules.logging_utils`: Logging functionality
