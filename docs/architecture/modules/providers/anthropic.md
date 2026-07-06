# Anthropic Provider

## Overview

The Anthropic Provider module implements integration with Anthropic's Claude AI models. This provider supports Anthropic's API for chat completion and provides basic functionality for Claude model interactions, though it has limited features compared to other providers.

## Key Features

- **Claude Model Support**: Integration with Anthropic's Claude models
- **Chat Completion**: Basic chat completion functionality
- **API Key Management**: Secure API key handling
- **Custom Endpoints**: Support for custom API endpoints
- **Error Handling**: Basic error handling for API operations

## Implementation Details

### Client Class

The Anthropic provider implements a simple `Client` class that wraps the official Anthropic Python SDK.

#### Initialization

```python
def __init__(
    self,
    api_key: str,
    endpoint: str = "https://api.anthropic.com/v1",
    chat_model: str = None,
    **kwargs: Any
):
```

**Parameters:**
- `api_key` (str): Anthropic API key (required)
- `endpoint` (str): API endpoint URL (default: "https://api.anthropic.com/v1")
- `chat_model` (str): Default chat model to use
- `**kwargs`: Additional configuration parameters

**Example:**
```python
from modules.providers.anthropic import Client

# Initialize Anthropic client
client = Client(
    api_key="sk-ant-...",
    endpoint="https://api.anthropic.com/v1",
    chat_model="claude-3-sonnet-20240229"
)
```

### Core Methods

#### `chat(messages: List[Dict[str, str]]) -> str`
Generate chat completion from a list of messages.

**Parameters:**
- `messages` (List[Dict[str, str]]): List of message dictionaries with 'role' and 'content' keys

**Returns:**
- `str`: Generated response text

**Message Format:**
```python
messages = [
    {"role": "user", "content": "Hello, how are you?"},
    {"role": "assistant", "content": "I'm doing well, thank you!"},
    {"role": "user", "content": "What can you help me with?"}
]
```

**Example:**
```python
# Generate chat completion
messages = [
    {"role": "user", "content": "Explain quantum computing in simple terms"}
]

response = client.chat(messages)
print(response)  # "Quantum computing is a type of computing that uses..."
```

**Implementation Details:**
- Messages are flattened into a single prompt string
- Uses Anthropic's completions API
- Returns the completion text directly

#### `embeddings(text: str) -> List[float]`
Generate embeddings for text (placeholder implementation).

**Parameters:**
- `text` (str): Text to generate embeddings for

**Returns:**
- `List[float]`: List of 1536 zero values (placeholder)

**Note:** Anthropic does not currently provide a public embeddings endpoint, so this method returns a placeholder vector of zeros.

**Example:**
```python
# Generate embeddings (placeholder)
text = "This is a sample text for embedding"
embeddings = client.embeddings(text)
print(len(embeddings))  # 1536
print(embeddings[:5])   # [0.0, 0.0, 0.0, 0.0, 0.0]
```

#### `get_model_metadata(model_name: str) -> Dict[str, Any]`
Get metadata for a specific Anthropic model.

**Parameters:**
- `model_name` (str): Name of the model

**Returns:**
- `Dict[str, Any]`: Model metadata dictionary

**Example:**
```python
# Get model metadata
metadata = client.get_model_metadata("claude-3-sonnet-20240229")
print(metadata)
# {
#   "name": "claude-3-sonnet-20240229",
#   "capabilities": ["text_generation", "function_calling", "vision"],
#   "input_types": ["text", "image"],
#   "output_types": ["text"]
# }
```

**Metadata Fields:**
- `name`: Model name
- `capabilities`: List of supported capabilities
- `input_types`: Supported input types
- `output_types`: Supported output types

## Supported Models

### Claude 3 Models

#### Claude 3 Sonnet
- **Model ID**: `claude-3-sonnet-20240229`
- **Capabilities**: Text generation, function calling, vision
- **Use Cases**: General-purpose tasks, complex reasoning

#### Claude 3 Haiku
- **Model ID**: `claude-3-haiku-20240307`
- **Capabilities**: Text generation, function calling, vision
- **Use Cases**: Fast responses, simple tasks

#### Claude 3 Opus
- **Model ID**: `claude-3-opus-20240229`
- **Capabilities**: Text generation, function calling, vision
- **Use Cases**: Complex tasks, advanced reasoning

## Usage Examples

### Basic Chat Completion
```python
from modules.providers.anthropic import Client

# Initialize client
client = Client(
    api_key="sk-ant-...",
    chat_model="claude-3-sonnet-20240229"
)

# Simple conversation
messages = [
    {"role": "user", "content": "What is the capital of France?"}
]

response = client.chat(messages)
print(response)  # "The capital of France is Paris."
```

### Multi-Turn Conversation
```python
# Multi-turn conversation
conversation = [
    {"role": "user", "content": "I need help with Python programming"},
    {"role": "assistant", "content": "I'd be happy to help with Python programming! What specific topic would you like to work on?"},
    {"role": "user", "content": "How do I create a list comprehension?"}
]

response = client.chat(conversation)
print(response)  # Detailed explanation of list comprehensions
```

### Custom Endpoint
```python
# Use custom endpoint (e.g., for proxy or local deployment)
client = Client(
    api_key="sk-ant-...",
    endpoint="https://custom-anthropic-proxy.com/v1",
    chat_model="claude-3-sonnet-20240229"
)
```

## Error Handling

### API Key Validation
```python
try:
    client = Client(api_key="")  # Empty API key
except RuntimeError as e:
    print(f"Error: {e}")  # "Anthropic API key not set"
```

### API Errors
The provider handles API errors through the underlying Anthropic SDK:

```python
try:
    response = client.chat(messages)
except Exception as e:
    print(f"API Error: {e}")
    # Handle specific error types
```

## Limitations

### Current Limitations

1. **No Embeddings Support**: Anthropic doesn't provide public embeddings API
2. **Limited Metadata**: No detailed model metadata from API
3. **Basic Implementation**: Minimal feature set compared to other providers
4. **No Streaming**: No streaming response support
5. **No Tool Calling**: No explicit tool calling implementation

### Missing Features

- **Streaming Responses**: Real-time response streaming
- **Function Calling**: Tool and function execution
- **Vision Support**: Image and multimodal input processing
- **Advanced Configuration**: Temperature, max tokens, etc.
- **Error Recovery**: Retry logic and error recovery

## Integration with LaborForge

### Provider Registration
```python
from modules.providers.registry import register_provider

# Register Anthropic provider
register_provider("anthropic", "modules.providers.anthropic:Client")
```

### Capability Definition
```python
from modules.providers.capabilities import ProviderCapabilities

# Define Anthropic capabilities
anthropic_capabilities = ProviderCapabilities(
    provider="anthropic",
    model="claude-3-sonnet-20240229",
    tool_calling=False,  # Not implemented
    function_calling=False,  # Not implemented
    vision=False,  # Not implemented
    streaming=False,  # Not implemented
    max_tokens=None,  # Not configured
    context_window=None  # Not configured
)
```

## Security Considerations

### API Key Management
- **Secure Storage**: Store API keys in environment variables
- **Key Validation**: Validate API keys before use
- **Access Control**: Restrict access to API key configuration

### Request Security
- **Input Validation**: Validate input messages
- **Content Filtering**: Filter inappropriate content
- **Rate Limiting**: Implement rate limiting for API calls

## Performance Considerations

### API Optimization
- **Connection Reuse**: Reuse HTTP connections when possible
- **Request Batching**: Batch multiple requests when supported
- **Caching**: Cache responses when appropriate

### Error Handling
- **Retry Logic**: Implement retry logic for transient failures
- **Timeout Handling**: Set appropriate timeouts for API calls
- **Circuit Breaker**: Implement circuit breaker pattern for reliability

## Dependencies

- `anthropic.Anthropic`: Official Anthropic Python SDK
- `typing`: Type hints and annotations
- `os`: Environment variable access

## Future Enhancements

### Planned Features
1. **Streaming Support**: Implement streaming responses
2. **Function Calling**: Add tool and function calling support
3. **Vision Support**: Add image and multimodal input support
4. **Advanced Configuration**: Support for temperature, max tokens, etc.
5. **Better Error Handling**: Comprehensive error handling and recovery
6. **Metadata Enhancement**: Detailed model metadata and capabilities
