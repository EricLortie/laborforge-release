# Mistral Provider

## Overview

The Mistral Provider module implements integration with Mistral AI's API for chat completion and embeddings. This provider supports Mistral's various models including Mistral Tiny, Small, Medium, and Large, providing both chat completion and embedding generation capabilities.

## Key Features

- **Mistral Model Support**: Integration with Mistral AI's various models
- **Chat Completion**: Full chat completion with configurable parameters
- **Embeddings**: Text embedding generation using Mistral's embedding models
- **Model Discovery**: Dynamic model listing from Mistral API
- **Custom Configuration**: Support for custom parameters and endpoints
- **Error Handling**: Comprehensive error handling for API operations

## Implementation Details

### Client Class

The Mistral provider implements a `Client` class that inherits from `BaseLLMClient` and provides full API integration.

#### Initialization

```python
def __init__(
    self, 
    api_key: str, 
    endpoint: str = "https://api.mistral.ai/v1",
    chat_model: Optional[str] = None, 
    embedding_model: Optional[str] = None,
    custom_config: Optional[Dict[str, Any]] = None
):
```

**Parameters:**
- `api_key` (str): Mistral AI API key (required)
- `endpoint` (str): API endpoint URL (default: "https://api.mistral.ai/v1")
- `chat_model` (Optional[str]): Default chat model (default: "mistral-tiny")
- `embedding_model` (Optional[str]): Default embedding model (default: "mistral-embed")
- `custom_config` (Optional[Dict[str, Any]]): Custom configuration parameters

**Example:**
```python
from modules.providers.mistral import Client

# Initialize Mistral client
client = Client(
    api_key="your-mistral-api-key",
    endpoint="https://api.mistral.ai/v1",
    chat_model="mistral-large-latest",
    embedding_model="mistral-embed",
    custom_config={
        "max_tokens": 2000,
        "temperature": 0.7,
        "top_p": 1.0
    }
)
```

### Core Methods

#### `list_models() -> List[Dict[str, Any]]`
List available models from Mistral AI API.

**Returns:**
- `List[Dict[str, Any]]`: List of available models with metadata

**Example:**
```python
# List available models
models = client.list_models()
for model in models:
    print(f"Model: {model['name']} (ID: {model['id']})")
```

**Model Information:**
- `id`: Model identifier
- `name`: Model name
- `object`: Object type
- `created`: Creation timestamp
- `owned_by`: Model owner

#### `get_model_metadata(model_name: str) -> Dict[str, Any]`
Get detailed metadata for a specific Mistral model.

**Parameters:**
- `model_name` (str): Name of the model

**Returns:**
- `Dict[str, Any]`: Model metadata dictionary

**Example:**
```python
# Get model metadata
metadata = client.get_model_metadata("mistral-large-latest")
print(metadata)
# {
#   "name": "mistral-large-latest",
#   "capabilities": ["text_generation", "function_calling"],
#   "input_types": ["text"],
#   "output_types": ["text"]
# }
```

#### `chat(messages: List[Dict[str, str]]) -> str`
Generate chat completion using Mistral AI API.

**Parameters:**
- `messages` (List[Dict[str, str]]): List of message dictionaries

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
    {"role": "user", "content": "Explain the concept of machine learning"}
]

response = client.chat(messages)
print(response)  # Detailed explanation of machine learning
```

**Configuration Parameters:**
- `max_tokens`: Maximum tokens in response (default: 1000)
- `temperature`: Response creativity (default: 0.7)
- `top_p`: Nucleus sampling parameter (default: 1.0)
- `stream`: Streaming response (default: False)

#### `embeddings(text: str) -> List[float]`
Generate embeddings using Mistral AI's embedding model.

**Parameters:**
- `text` (str): Text to generate embeddings for

**Returns:**
- `List[float]`: Embedding vector

**Example:**
```python
# Generate embeddings
text = "This is a sample text for embedding generation"
embeddings = client.embeddings(text)
print(f"Embedding dimension: {len(embeddings)}")
print(f"First 5 values: {embeddings[:5]}")
```

## Supported Models

### Chat Models

#### Mistral Tiny
- **Model ID**: `mistral-tiny`
- **Use Cases**: Fast responses, simple tasks
- **Capabilities**: Text generation, basic reasoning

#### Mistral Small
- **Model ID**: `mistral-small-latest`
- **Use Cases**: Balanced performance and speed
- **Capabilities**: Text generation, moderate reasoning

#### Mistral Medium
- **Model ID**: `mistral-medium-latest`
- **Use Cases**: Complex tasks, advanced reasoning
- **Capabilities**: Text generation, advanced reasoning

#### Mistral Large
- **Model ID**: `mistral-large-latest`
- **Use Cases**: Most complex tasks, highest quality
- **Capabilities**: Text generation, function calling, advanced reasoning

### Embedding Models

#### Mistral Embed
- **Model ID**: `mistral-embed`
- **Use Cases**: Text embeddings, semantic search
- **Capabilities**: High-quality text embeddings

## Usage Examples

### Basic Chat Completion
```python
from modules.providers.mistral import Client

# Initialize client
client = Client(
    api_key="your-mistral-api-key",
    chat_model="mistral-large-latest"
)

# Simple conversation
messages = [
    {"role": "user", "content": "What is the capital of Japan?"}
]

response = client.chat(messages)
print(response)  # "The capital of Japan is Tokyo."
```

### Multi-Turn Conversation
```python
# Multi-turn conversation
conversation = [
    {"role": "user", "content": "I need help with Python programming"},
    {"role": "assistant", "content": "I'd be happy to help with Python programming! What specific topic would you like to work on?"},
    {"role": "user", "content": "How do I create a dictionary comprehension?"}
]

response = client.chat(conversation)
print(response)  # Detailed explanation of dictionary comprehensions
```

### Custom Configuration
```python
# Custom configuration
client = Client(
    api_key="your-mistral-api-key",
    chat_model="mistral-large-latest",
    custom_config={
        "max_tokens": 2000,
        "temperature": 0.3,  # More deterministic
        "top_p": 0.9
    }
)

messages = [{"role": "user", "content": "Write a short story"}]
response = client.chat(messages)
```

### Embedding Generation
```python
# Generate embeddings
texts = [
    "Machine learning is a subset of artificial intelligence",
    "Deep learning uses neural networks with multiple layers",
    "Natural language processing deals with human language"
]

embeddings = []
for text in texts:
    embedding = client.embeddings(text)
    embeddings.append(embedding)
    print(f"Text: {text[:50]}...")
    print(f"Embedding dimension: {len(embedding)}")
```

### Model Discovery
```python
# List available models
models = client.list_models()
print("Available Mistral models:")
for model in models:
    print(f"  - {model['name']} (ID: {model['id']})")

# Get specific model metadata
metadata = client.get_model_metadata("mistral-large-latest")
print(f"Model capabilities: {metadata['capabilities']}")
```

## Error Handling

### API Key Validation
```python
try:
    client = Client(api_key="")  # Empty API key
    response = client.chat(messages)
except Exception as e:
    print(f"Error: {e}")
```

### API Errors
```python
try:
    response = client.chat(messages)
    if response.startswith("Error:"):
        print(f"API Error: {response}")
    else:
        print(f"Response: {response}")
except Exception as e:
    print(f"Request failed: {e}")
```

### Network Errors
```python
try:
    models = client.list_models()
    if not models:
        print("No models returned - check API key and network connection")
except Exception as e:
    print(f"Network error: {e}")
```

## Configuration Options

### Custom Configuration Parameters

```python
custom_config = {
    "max_tokens": 2000,      # Maximum response length
    "temperature": 0.7,      # Response creativity (0.0-1.0)
    "top_p": 1.0,           # Nucleus sampling (0.0-1.0)
    "stream": False,        # Streaming responses
    "stop": ["\n\n"],       # Stop sequences
    "frequency_penalty": 0.0, # Frequency penalty
    "presence_penalty": 0.0   # Presence penalty
}

client = Client(
    api_key="your-api-key",
    custom_config=custom_config
)
```

### Model Selection
```python
# Use different models for different tasks
fast_client = Client(
    api_key="your-api-key",
    chat_model="mistral-tiny"  # Fast responses
)

quality_client = Client(
    api_key="your-api-key", 
    chat_model="mistral-large-latest"  # High quality
)
```

## Integration with LaborForge

### Provider Registration
```python
from modules.providers.registry import register_provider

# Register Mistral provider
register_provider("mistral", "modules.providers.mistral:Client")
```

### Capability Definition
```python
from modules.providers.capabilities import ProviderCapabilities

# Define Mistral capabilities
mistral_capabilities = ProviderCapabilities(
    provider="mistral",
    model="mistral-large-latest",
    tool_calling=True,
    function_calling=True,
    vision=False,
    streaming=True,
    max_tokens=2000,
    context_window=32000,
    temperature_min=0.0,
    temperature_max=1.0
)
```

## Security Considerations

### API Key Management
- **Secure Storage**: Store API keys in environment variables
- **Key Validation**: Validate API keys before use
- **Access Control**: Restrict access to API key configuration

### Request Security
- **Input Validation**: Validate input messages and parameters
- **Content Filtering**: Filter inappropriate content
- **Rate Limiting**: Implement rate limiting for API calls

## Performance Considerations

### API Optimization
- **Connection Reuse**: Reuse HTTP connections when possible
- **Request Batching**: Batch multiple requests when supported
- **Caching**: Cache responses and embeddings when appropriate

### Error Handling
- **Retry Logic**: Implement retry logic for transient failures
- **Timeout Handling**: Set appropriate timeouts for API calls
- **Circuit Breaker**: Implement circuit breaker pattern for reliability

## Dependencies

- `requests`: HTTP client for API calls
- `json`: JSON data handling
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `modules.providers.base.BaseLLMClient`: Base provider class
