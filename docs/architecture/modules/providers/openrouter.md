# OpenRouter Provider

## Overview

The OpenRouter Provider module implements integration with OpenRouter, a unified API that provides access to multiple LLM providers through a single interface. This provider enables access to various models from different providers with consistent pricing and capabilities, making it easy to switch between models and providers.

## Key Features

- **Multi-Provider Access**: Access to models from multiple providers through a single API
- **Dynamic Model Discovery**: Automatic discovery of available models and their capabilities
- **Unified Pricing**: Consistent pricing model across different providers
- **Capability Detection**: Intelligent capability detection from OpenRouter schema
- **LangChain Integration**: Optional integration with LangChain OpenAI components
- **Flexible Configuration**: Support for custom endpoints and configuration

## Implementation Details

### Client Class

The OpenRouter provider implements a `Client` class that inherits from `BaseLLMClient` and provides comprehensive multi-provider integration.

#### Initialization

```python
def __init__(
    self, 
    api_key: str, 
    endpoint: str = "https://openrouter.ai/api/v1",
    chat_model: Optional[str] = None, 
    embedding_model: Optional[str] = None,
    custom_config: Optional[Dict[str, Any]] = None
):
```

**Parameters:**
- `api_key` (str): OpenRouter API key (required)
- `endpoint` (str): API endpoint URL (default: "https://openrouter.ai/api/v1")
- `chat_model` (Optional[str]): Default chat model (default: "openai/gpt-3.5-turbo")
- `embedding_model` (Optional[str]): Default embedding model
- `custom_config` (Optional[Dict[str, Any]]): Custom configuration parameters

**Example:**
```python
from modules.providers.openrouter import Client

# Initialize OpenRouter client
client = Client(
    api_key="sk-or-...",
    endpoint="https://openrouter.ai/api/v1",
    chat_model="openai/gpt-4",
    custom_config={
        "http_referer": "https://myapp.com",
        "x_title": "My Application",
        "request_timeout": 30
    }
)
```

### Core Methods

#### `list_models() -> List[Dict[str, Any]]`
List available models from OpenRouter with dynamic discovery.

**Returns:**
- `List[Dict[str, Any]]`: List of available models with metadata

**Example:**
```python
# List available models
models = client.list_models()
for model in models:
    print(f"Model: {model['name']}")
    print(f"Provider: {model['underlying_vendor']}")
    print(f"Capabilities: {model['capabilities']}")
    print(f"Pricing: {model['pricing']}")
```

**Model Information:**
- `name`: Model identifier (provider/model format)
- `display_name`: Human-readable model name
- `description`: Model description
- `context_length`: Maximum context length
- `pricing`: Pricing information
- `top_provider`: Top provider for the model
- `model_size`: Model size (e.g., "7B", "13B", "70B")
- `quantization`: Quantization information (e.g., "q4", "8bit")
- `underlying_vendor`: Original provider (e.g., "openai", "anthropic")
- `capabilities`: List of supported capabilities
- `input_types`: Supported input types
- `output_types`: Supported output types
- `supports_function_calling`: Whether model supports function calling
- `supports_streaming`: Whether model supports streaming

#### `get_model_metadata(model_name: str) -> Dict[str, Any]`
Get detailed metadata for a specific OpenRouter model.

**Parameters:**
- `model_name` (str): Name of the model (provider/model format)

**Returns:**
- `Dict[str, Any]`: Model metadata dictionary

**Example:**
```python
# Get model metadata
metadata = client.get_model_metadata("openai/gpt-4")
print(metadata)
# {
#   "name": "openai/gpt-4",
#   "capabilities": ["chat", "function_calling", "tool_calling"],
#   "input_types": ["text"],
#   "output_types": ["text"],
#   "context_length": 128000,
#   "pricing": {...}
# }
```

#### `chat(messages: List[Dict[str, str]]) -> str`
Generate chat completion using OpenRouter API.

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

#### `embeddings(text: str) -> List[float]`
Generate embeddings using OpenRouter embedding models.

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

### OpenAI Models
- **GPT-4**: `openai/gpt-4`
- **GPT-3.5 Turbo**: `openai/gpt-3.5-turbo`
- **GPT-4 Turbo**: `openai/gpt-4-turbo`

### Anthropic Models
- **Claude 3 Sonnet**: `anthropic/claude-3-sonnet`
- **Claude 3 Haiku**: `anthropic/claude-3-haiku`
- **Claude 3 Opus**: `anthropic/claude-3-opus`

### Google Models
- **Gemini Pro**: `google/gemini-pro`
- **Gemini Flash**: `google/gemini-flash`

### Meta Models
- **Llama 2**: `meta-llama/llama-2-7b-chat`
- **Llama 2 70B**: `meta-llama/llama-2-70b-chat`

### Mistral Models
- **Mistral 7B**: `mistralai/mistral-7b-instruct`
- **Mistral Large**: `mistralai/mistral-large`

## Capability Detection

### Dynamic Capability Detection

The provider automatically detects capabilities from OpenRouter schema:

```python
def _determine_capabilities(self, supported_params: set, input_modalities: set) -> List[str]:
    """Determine model capabilities from OpenRouter schema."""
    capabilities = ["chat"]  # All OpenRouter models support chat
    
    # Tool and function calling capabilities
    if "tools" in supported_params or "tool_choice" in supported_params:
        capabilities.extend(["function_calling", "tool_calling"])
    
    # Vision capabilities
    if "image" in input_modalities:
        capabilities.append("vision")
    
    # Audio capabilities
    if "audio" in input_modalities:
        capabilities.append("audio")
    
    # File capabilities
    if "file" in input_modalities:
        capabilities.append("file_processing")
    
    return capabilities
```

### Capability Types

- **chat**: Conversational AI capabilities
- **function_calling**: Function execution capabilities
- **tool_calling**: Tool usage capabilities
- **vision**: Image and multimodal input processing
- **audio**: Audio input processing
- **file_processing**: File upload and processing

## Usage Examples

### Basic Model Discovery
```python
from modules.providers.openrouter import Client

# Initialize client
client = Client(api_key="sk-or-...")

# List available models
models = client.list_models()
print("Available OpenRouter models:")
for model in models:
    print(f"  - {model['name']} ({model['underlying_vendor']})")
    print(f"    Capabilities: {', '.join(model['capabilities'])}")
    print(f"    Context: {model['context_length']} tokens")
    print()
```

### Model Selection by Capabilities
```python
# Find models with specific capabilities
vision_models = [m for m in models if "vision" in m["capabilities"]]
function_models = [m for m in models if "function_calling" in m["capabilities"]]

print("Vision-capable models:")
for model in vision_models:
    print(f"  - {model['name']}")

print("Function-calling models:")
for model in function_models:
    print(f"  - {model['name']}")
```

### Chat Completion
```python
# Generate chat completion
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

### Custom Configuration
```python
# Custom configuration
client = Client(
    api_key="sk-or-...",
    chat_model="openai/gpt-4",
    custom_config={
        "http_referer": "https://myapp.com",
        "x_title": "My Application",
        "request_timeout": 60
    }
)
```

## Configuration

### Base URL Configuration

The provider automatically detects the base URL from environment variables:

```python
def _get_base_url(self) -> str:
    """Get the base URL dynamically from environment or configuration."""
    # Check environment variables in order of preference
    if os.getenv("FRONTEND_URL"):
        return os.getenv("FRONTEND_URL")
    if os.getenv("APP_URL"):
        return os.getenv("APP_URL")
    if os.getenv("BASE_URL"):
        return os.getenv("BASE_URL")
    if os.getenv("VITE_APP_URL"):
        return os.getenv("VITE_APP_URL")
    
    # Fallback to local development
    return "http://laborforge.local:8080"
```

### Custom Configuration
```python
custom_config = {
    "http_referer": "https://myapp.com",
    "x_title": "My Application",
    "request_timeout": 30,
    "base_url": "https://custom-endpoint.com"
}

client = Client(
    api_key="sk-or-...",
    custom_config=custom_config
)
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

### Model Errors
```python
try:
    models = client.list_models()
    if not models:
        print("No models returned - check API key and network connection")
except Exception as e:
    print(f"Model listing failed: {e}")
```

## Integration with LaborForge

### Provider Registration
```python
from modules.providers.registry import register_provider

# Register OpenRouter provider
register_provider("openrouter", "modules.providers.openrouter:Client")
```

### Capability Definition
```python
from modules.providers.capabilities import ProviderCapabilities

# Define OpenRouter capabilities
openrouter_capabilities = ProviderCapabilities(
    provider="openrouter",
    model="openai/gpt-4",
    tool_calling=True,
    function_calling=True,
    vision=True,
    streaming=True,
    max_tokens=4096,
    context_window=128000,
    temperature_min=0.0,
    temperature_max=2.0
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

### Model Selection
- **Cost Optimization**: Choose models based on cost and performance requirements
- **Latency**: Consider response time for different models
- **Throughput**: Balance quality vs. speed based on use case

### Optimization
- **Connection Reuse**: Reuse HTTP connections when possible
- **Request Batching**: Batch multiple requests when supported
- **Caching**: Cache responses when appropriate

## Dependencies

- `requests`: HTTP client for API calls
- `json`: JSON data handling
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `modules.providers.base.BaseLLMClient`: Base provider class

### Optional Dependencies
- `langchain_openai`: LangChain OpenAI integration
