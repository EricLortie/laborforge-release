# Message Processor

## Overview

The Message Processor module provides a centralized message processing system that handles all agent responses through a unified pipeline for consistent metadata and cleanup. This module ensures consistent processing of agent responses across the LaborForge platform.

## Key Features

- **Unified Pipeline**: Centralized processing for all agent responses
- **Metadata Extraction**: Extract and enhance message metadata
- **Content Processing**: Clean and process response content
- **Tool Usage Tracking**: Track tool usage in agent responses
- **Reasoning Extraction**: Extract reasoning from agent responses
- **Response Enhancement**: Add metadata flags and processing information

## Core Classes

### MessageProcessor

Main class for centralized message processing.

#### Initialization

```python
def __init__(self):
    self.processors = []
    self._register_default_processors()
```

**Default Processors:**
- `_extract_tool_usage`: Extract tool usage information
- `_extract_reasoning`: Extract reasoning from responses
- `_extract_raw_response`: Extract raw response content
- `_clean_response_content`: Clean response content
- `_add_metadata_flags`: Add metadata flags

#### Core Methods

##### `process_agent_response(raw_response: str, intermediate_steps: Optional[List] = None, agent_config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]`
Process an agent response through the unified pipeline.

**Parameters:**
- `raw_response` (str): The raw response from the agent
- `intermediate_steps` (Optional[List]): Any intermediate steps from agent execution
- `agent_config` (Optional[Dict[str, Any]]): Agent configuration for context

**Returns:**
- `Dict[str, Any]`: Processed message with enhanced metadata

**Example:**
```python
from modules.message_processor import MessageProcessor

processor = MessageProcessor()

# Process agent response
raw_response = "I'll help you with that. Let me use the calculator tool to solve this problem."
intermediate_steps = [
    {"tool": "calculator", "input": "2 + 2", "output": "4"}
]
agent_config = {
    "name": "Math Assistant",
    "model": "gpt-4",
    "temperature": 0.7
}

processed_message = processor.process_agent_response(
    raw_response=raw_response,
    intermediate_steps=intermediate_steps,
    agent_config=agent_config
)

print(f"Content: {processed_message['content']}")
print(f"Tool Usage: {processed_message['tool_usage']}")
print(f"Reasoning: {processed_message['reasoning']}")
```

**Processed Message Format:**
```python
{
    "content": "I'll help you with that. Let me use the calculator tool to solve this problem.",
    "raw_response": "I'll help you with that. Let me use the calculator tool to solve this problem.",
    "tool_usage": [
        {
            "tool": "calculator",
            "input": "2 + 2",
            "output": "4"
        }
    ],
    "reasoning": "The user needs help with a math problem, so I'll use the calculator tool.",
    "metadata": {
        "processed_at": "2024-01-01T10:00:00Z",
        "agent_name": "Math Assistant",
        "model": "gpt-4",
        "temperature": 0.7,
        "has_tools": True,
        "has_reasoning": True,
        "content_length": 85,
        "word_count": 17
    },
    "flags": {
        "contains_tools": True,
        "contains_reasoning": True,
        "is_clean": True,
        "is_processed": True
    }
}
```

##### `_extract_tool_usage(processed_message: Dict[str, Any], intermediate_steps: Optional[List] = None) -> Dict[str, Any]`
Extract tool usage information from the response.

**Parameters:**
- `processed_message` (Dict[str, Any]): Current processed message
- `intermediate_steps` (Optional[List]): Intermediate steps from agent execution

**Returns:**
- `Dict[str, Any]`: Updated processed message with tool usage

**Example:**
```python
# Extract tool usage
intermediate_steps = [
    {"tool": "calculator", "input": "2 + 2", "output": "4"},
    {"tool": "web_search", "input": "weather today", "output": "Sunny, 72°F"}
]

processed_message = {"content": "I'll help you with that."}
updated_message = processor._extract_tool_usage(processed_message, intermediate_steps)

print(f"Tool Usage: {updated_message['tool_usage']}")
# Output: [{"tool": "calculator", "input": "2 + 2", "output": "4"}, ...]
```

##### `_extract_reasoning(processed_message: Dict[str, Any]) -> Dict[str, Any]`
Extract reasoning from the response content.

**Parameters:**
- `processed_message` (Dict[str, Any]): Current processed message

**Returns:**
- `Dict[str, Any]`: Updated processed message with reasoning

**Example:**
```python
# Extract reasoning
processed_message = {
    "content": "I need to think about this step by step. First, I'll calculate the basic math, then I'll search for additional information."
}

updated_message = processor._extract_reasoning(processed_message)
print(f"Reasoning: {updated_message['reasoning']}")
# Output: "I need to think about this step by step. First, I'll calculate the basic math, then I'll search for additional information."
```

##### `_clean_response_content(processed_message: Dict[str, Any]) -> Dict[str, Any]`
Clean and normalize response content.

**Parameters:**
- `processed_message` (Dict[str, Any]): Current processed message

**Returns:**
- `Dict[str, Any]`: Updated processed message with cleaned content

**Example:**
```python
# Clean response content
processed_message = {
    "content": "  I'll help you with that.  \n\n  Let me use the calculator tool.  "
}

updated_message = processor._clean_response_content(processed_message)
print(f"Cleaned Content: '{updated_message['content']}'")
# Output: "I'll help you with that. Let me use the calculator tool."
```

##### `_add_metadata_flags(processed_message: Dict[str, Any]) -> Dict[str, Any]`
Add metadata flags to the processed message.

**Parameters:**
- `processed_message` (Dict[str, Any]): Current processed message

**Returns:**
- `Dict[str, Any]`: Updated processed message with metadata flags

**Example:**
```python
# Add metadata flags
processed_message = {
    "content": "I'll help you with that.",
    "tool_usage": [{"tool": "calculator", "input": "2 + 2", "output": "4"}],
    "reasoning": "The user needs help with math."
}

updated_message = processor._add_metadata_flags(processed_message)
print(f"Flags: {updated_message['flags']}")
# Output: {"contains_tools": True, "contains_reasoning": True, "is_clean": True, "is_processed": True}
```

## Usage Examples

### Basic Message Processing
```python
from modules.message_processor import MessageProcessor

# Initialize processor
processor = MessageProcessor()

# Process a simple response
raw_response = "Hello! How can I help you today?"
processed_message = processor.process_agent_response(raw_response)

print(f"Content: {processed_message['content']}")
print(f"Metadata: {processed_message['metadata']}")
print(f"Flags: {processed_message['flags']}")
```

### Advanced Message Processing
```python
# Process response with tools and reasoning
raw_response = """
I need to help you with this math problem. Let me break it down:

1. First, I'll calculate the basic arithmetic
2. Then I'll verify the result
3. Finally, I'll explain the process

Let me use the calculator tool to solve this.
"""

intermediate_steps = [
    {"tool": "calculator", "input": "15 * 3 + 7", "output": "52"},
    {"tool": "calculator", "input": "52 / 4", "output": "13"}
]

agent_config = {
    "name": "Math Tutor",
    "model": "gpt-4",
    "temperature": 0.3,
    "max_tokens": 1000
}

processed_message = processor.process_agent_response(
    raw_response=raw_response,
    intermediate_steps=intermediate_steps,
    agent_config=agent_config
)

# Access processed data
print(f"Content: {processed_message['content']}")
print(f"Tool Usage: {len(processed_message['tool_usage'])} tools used")
print(f"Reasoning: {processed_message['reasoning']}")
print(f"Word Count: {processed_message['metadata']['word_count']}")
print(f"Has Tools: {processed_message['flags']['contains_tools']}")
```

### Batch Message Processing
```python
def process_multiple_responses(responses: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Process multiple agent responses."""
    processed_responses = []
    
    for i, response_data in enumerate(responses):
        print(f"Processing response {i+1}/{len(responses)}")
        
        processed_message = processor.process_agent_response(
            raw_response=response_data['raw_response'],
            intermediate_steps=response_data.get('intermediate_steps'),
            agent_config=response_data.get('agent_config')
        )
        
        processed_responses.append(processed_message)
    
    return processed_responses

# Process multiple responses
responses = [
    {
        "raw_response": "I'll help you with that.",
        "intermediate_steps": [{"tool": "calculator", "input": "2 + 2", "output": "4"}],
        "agent_config": {"name": "Assistant", "model": "gpt-4"}
    },
    {
        "raw_response": "Let me search for that information.",
        "intermediate_steps": [{"tool": "web_search", "input": "weather", "output": "Sunny"}],
        "agent_config": {"name": "Research Assistant", "model": "gpt-4"}
    }
]

processed_responses = process_multiple_responses(responses)
print(f"Processed {len(processed_responses)} responses")
```

### Custom Processing Pipeline
```python
class CustomMessageProcessor(MessageProcessor):
    """Custom message processor with additional processing steps."""
    
    def __init__(self):
        super().__init__()
        # Add custom processors
        self.processors.extend([
            self._extract_sentiment,
            self._extract_entities,
            self._add_custom_metadata
        ])
    
    def _extract_sentiment(self, processed_message: Dict[str, Any]) -> Dict[str, Any]:
        """Extract sentiment from the response."""
        content = processed_message.get('content', '')
        # Simple sentiment analysis (in practice, use a proper sentiment analysis library)
        positive_words = ['good', 'great', 'excellent', 'wonderful', 'amazing']
        negative_words = ['bad', 'terrible', 'awful', 'horrible', 'disappointing']
        
        positive_count = sum(1 for word in positive_words if word in content.lower())
        negative_count = sum(1 for word in negative_words if word in content.lower())
        
        if positive_count > negative_count:
            sentiment = 'positive'
        elif negative_count > positive_count:
            sentiment = 'negative'
        else:
            sentiment = 'neutral'
        
        processed_message['sentiment'] = sentiment
        return processed_message
    
    def _extract_entities(self, processed_message: Dict[str, Any]) -> Dict[str, Any]:
        """Extract entities from the response."""
        content = processed_message.get('content', '')
        # Simple entity extraction (in practice, use a proper NER library)
        entities = []
        words = content.split()
        for word in words:
            if word.istitle() and len(word) > 2:
                entities.append(word)
        
        processed_message['entities'] = entities
        return processed_message
    
    def _add_custom_metadata(self, processed_message: Dict[str, Any]) -> Dict[str, Any]:
        """Add custom metadata to the response."""
        metadata = processed_message.get('metadata', {})
        metadata['custom_processed'] = True
        metadata['processing_version'] = '2.0'
        processed_message['metadata'] = metadata
        return processed_message

# Use custom processor
custom_processor = CustomMessageProcessor()
processed_message = custom_processor.process_agent_response(
    raw_response="This is a great solution! Let me implement it.",
    agent_config={"name": "Developer", "model": "gpt-4"}
)

print(f"Sentiment: {processed_message['sentiment']}")
print(f"Entities: {processed_message['entities']}")
print(f"Custom Metadata: {processed_message['metadata']['custom_processed']}")
```

## Integration with LaborForge

### Agent Integration
```python
# The processor integrates with LaborForge's agent system
from modules.agents.unified_agent import UnifiedAgent

# Use processor with agent responses
agent = UnifiedAgent(agent_config)
response = agent.generate_response(user_input)

# Process the response
processor = MessageProcessor()
processed_response = processor.process_agent_response(
    raw_response=response,
    agent_config=agent_config
)
```

### Database Integration
```python
# Store processed messages in database
from modules.models import Message
from modules.database import SessionLocal

def store_processed_message(processed_message: Dict[str, Any], conversation_id: int):
    """Store processed message in database."""
    db = SessionLocal()
    try:
        message = Message(
            conversation_id=conversation_id,
            content=processed_message['content'],
            metadata=processed_message['metadata'],
            tool_usage=processed_message.get('tool_usage', []),
            reasoning=processed_message.get('reasoning'),
            flags=processed_message.get('flags', {})
        )
        db.add(message)
        db.commit()
        return message
    except Exception as e:
        print(f"Error storing message: {e}")
        db.rollback()
        return None
    finally:
        db.close()
```

### API Integration
```python
# Use processor in API endpoints
from fastapi import APIRouter

router = APIRouter()

@router.post("/api/process-message")
def process_message_endpoint(request: Dict[str, Any]):
    """Process agent response through API."""
    processor = MessageProcessor()
    processed_message = processor.process_agent_response(
        raw_response=request['raw_response'],
        intermediate_steps=request.get('intermediate_steps'),
        agent_config=request.get('agent_config')
    )
    return processed_message
```

## Performance Considerations

### Processing Efficiency
- **Pipeline Optimization**: Optimize processing pipeline for performance
- **Memory Management**: Handle large responses efficiently
- **Caching**: Cache processing results when appropriate
- **Async Processing**: Use async processing for better performance

### Scalability
- **Batch Processing**: Process multiple messages efficiently
- **Resource Management**: Manage resources during processing
- **Error Handling**: Handle processing errors gracefully

## Error Handling

### Processing Errors
```python
try:
    processed_message = processor.process_agent_response(raw_response)
except Exception as e:
    logger.error(f"Message processing failed: {e}")
    # Return fallback processed message
    return {
        "content": raw_response,
        "raw_response": raw_response,
        "metadata": {"error": str(e)},
        "flags": {"is_processed": False, "has_error": True}
    }
```

### Validation Errors
```python
def safe_process_agent_response(raw_response: str, **kwargs) -> Dict[str, Any]:
    """Safely process agent response with error handling."""
    try:
        # Validate input
        if not raw_response or not isinstance(raw_response, str):
            raise ValueError("Invalid raw_response")
        
        # Process response
        return processor.process_agent_response(raw_response, **kwargs)
    
    except ValueError as e:
        logger.error(f"Validation error: {e}")
        return {"error": str(e), "is_processed": False}
    except Exception as e:
        logger.error(f"Processing error: {e}")
        return {"error": str(e), "is_processed": False}
```

## Security Considerations

### Content Security
- **Input Validation**: Validate input content before processing
- **Content Sanitization**: Sanitize content during processing
- **Sensitive Data**: Handle sensitive data appropriately

### Processing Security
- **Access Control**: Implement proper access controls for processing
- **Audit Logging**: Log processing activities for audit purposes
- **Data Privacy**: Ensure data privacy during processing

## Dependencies

- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `datetime`: Date and time operations
