# Gemini Provider

## Overview

The Gemini Provider module implements integration with Google's Gemini AI models. This provider supports both legacy wrapper functionality and direct API integration using Google's GenAI SDK, providing access to Gemini's advanced language models with comprehensive capability detection and LangChain integration.

## Key Features

- **Gemini Model Support**: Integration with Google's Gemini Pro, Flash, and Ultra models
- **Direct API Integration**: Uses Google's GenAI SDK for optimal performance
- **Legacy Compatibility**: Maintains backward compatibility with existing implementations
- **Dynamic Model Discovery**: Automatic discovery of available Gemini models
- **LangChain Integration**: Optional integration with LangChain Google GenAI components
- **Capability Detection**: Intelligent capability detection for different model variants

## Implementation Details

### Client Classes

The Gemini provider implements two client classes:

1. **Legacy Client** (`modules/providers/gemini.py`): Wrapper for backward compatibility
2. **Direct Client** (`modules/providers/gemini_direct.py`): Direct API integration

#### Legacy Client Initialization

```python
def __init__(self, api_key: str = None, models_path: str = None, timeout: float = 300.0):
```

**Parameters:**
- `api_key` (str): Google API key (required)
- `models_path` (str): Path to models directory (optional)
- `timeout` (float): Request timeout in seconds (default: 300.0)

**Example:**
```python
from modules.providers.gemini import Client

# Initialize Gemini client
client = Client(
    api_key="your-google-api-key",
    timeout=300.0
)
```

#### Direct Client Initialization

```python
def __init__(self, api_key: str = None, timeout: float = 300.0):
```

**Parameters:**
- `api_key` (str): Google API key (required)
- `timeout` (float): Request timeout in seconds (default: 300.0)

**Example:**
```python
from modules.providers.gemini_direct import Client

# Initialize direct Gemini client
client = Client(
    api_key="your-google-api-key",
    timeout=300.0
)
```

### Core Methods

#### `list_models() -> List[Dict[str, Any]]`
List available Gemini models dynamically from Google API.

**Returns:**
- `List[Dict[str, Any]]`: List of available models with metadata

**Example:**
```python
# List available models
models = client.list_models()
for model in models:
    print(f"Model: {model['name']}")
    print(f"Capabilities: {model['capabilities']}")
    print(f"Display Name: {model['display_name']}")
```

**Model Information:**
- `name`: Model identifier
- `display_name`: Human-readable model name
- `capabilities`: List of supported capabilities
- `input_types`: Supported input types
- `output_types`: Supported output types
- `metadata`: Additional model metadata

#### `get_model_metadata(model_name: str) -> Dict[str, Any]`
Get detailed metadata for a specific Gemini model.

**Parameters:**
- `model_name` (str): Name of the model

**Returns:**
- `Dict[str, Any]`: Model metadata dictionary

**Example:**
```python
# Get model metadata
metadata = client.get_model_metadata("gemini-pro")
print(metadata)
# {
#   "name": "gemini-pro",
#   "capabilities": ["text_generation", "function_calling"],
#   "input_types": ["text"],
#   "output_types": ["text"],
#   "metadata": {...}
# }
```

#### `to_langchain_model(**kwargs)`
Convert to LangChain model for LangGraph compatibility.

**Parameters:**
- `**kwargs`: Additional configuration parameters

**Returns:**
- LangChain model instance

**Example:**
```python
# Get LangChain model
langchain_model = client.to_langchain_model(
    model="gemini-pro",
    temperature=0.7,
    max_tokens=1000
)
```

## Supported Models

### Gemini Pro
- **Model ID**: `gemini-pro`
- **Capabilities**: Text generation, function calling, reasoning
- **Use Cases**: General conversation, complex reasoning, code generation
- **Context Window**: Large context window for long conversations

### Gemini Flash
- **Model ID**: `gemini-flash`
- **Capabilities**: Fast text generation, basic reasoning
- **Use Cases**: Quick responses, simple tasks, high-throughput applications
- **Performance**: Optimized for speed and efficiency

### Gemini Ultra
- **Model ID**: `gemini-ultra`
- **Capabilities**: Advanced reasoning, complex problem solving
- **Use Cases**: Complex analysis, advanced reasoning, research tasks
- **Performance**: Highest quality but slower response times

### Gemini Pro 1.5
- **Model ID**: `gemini-pro-1.5`
- **Capabilities**: Enhanced text generation, improved reasoning
- **Use Cases**: Advanced conversation, complex analysis
- **Features**: Improved performance and capabilities over Pro

## Usage Examples

### Basic Model Discovery
```python
from modules.providers.gemini import Client

# Initialize client
client = Client(api_key="your-google-api-key")

# List available models
models = client.list_models()
print("Available Gemini models:")
for model in models:
    print(f"  - {model['name']}: {model['display_name']}")
    print(f"    Capabilities: {', '.join(model['capabilities'])}")
```

### LangChain Integration
```python
# Get LangChain model
langchain_model = client.to_langchain_model(
    model="gemini-pro",
    temperature=0.7,
    max_tokens=1000
)

# Use with LangChain
from langchain_core.messages import HumanMessage

messages = [HumanMessage(content="Explain quantum computing")]
response = langchain_model.invoke(messages)
print(response.content)
```

### Model Metadata Retrieval
```python
# Get specific model metadata
metadata = client.get_model_metadata("gemini-pro")
print(f"Model: {metadata['name']}")
print(f"Capabilities: {metadata['capabilities']}")
print(f"Input Types: {metadata['input_types']}")
print(f"Output Types: {metadata['output_types']}")
```

## Timeout Configuration

### Dynamic Timeout Selection

The provider automatically selects appropriate timeouts based on model complexity:

```python
def _get_timeout_for_model(self, model: str) -> float:
    """Get appropriate timeout based on model size and complexity."""
    if any(large_model in model.lower() for large_model in ['ultra', 'pro-1.5']):
        return 120.0  # 2 minutes for large models
    elif any(medium_model in model.lower() for medium_model in ['pro', 'flash']):
        return 60.0   # 1 minute for medium models
    else:
        return 30.0   # 30 seconds for smaller models
```

### Custom Timeout Configuration
```python
# Custom timeout for specific use cases
client = Client(
    api_key="your-google-api-key",
    timeout=600.0  # 10 minutes for complex tasks
)
```

## Error Handling

### API Key Validation
```python
try:
    client = Client(api_key="")  # Empty API key
except ValueError as e:
    print(f"Error: {e}")  # "Google API key is required"
```

### Import Errors
```python
try:
    from modules.providers.gemini_direct import Client
    client = Client(api_key="your-api-key")
except ImportError as e:
    print(f"Import failed: {e}")
    print("Install with: pip install google-genai")
```

### API Errors
```python
try:
    models = client.list_models()
    if not models:
        print("No models returned - check API key and network connection")
except Exception as e:
    print(f"API error: {e}")
```

## Dependencies

### Required Dependencies
- `google.genai`: Google GenAI SDK
- `os`: Environment variable access
- `logging`: Logging functionality
- `typing`: Type hints and annotations

### Optional Dependencies
- `langchain_google_genai`: LangChain Google GenAI integration
- `langchain_core.language_models`: LangChain base models

### Dependency Handling
```python
# Graceful handling of missing dependencies
try:
    from langchain_google_genai import ChatGoogleGenerativeAI
    LANGCHAIN_AVAILABLE = True
except ImportError:
    LANGCHAIN_AVAILABLE = False
    ChatGoogleGenerativeAI = None
```

## Integration with LaborForge

### Provider Registration
```python
from modules.providers.registry import register_provider

# Register Gemini provider
register_provider("gemini", "modules.providers.gemini:Client")
```

### Capability Definition
```python
from modules.providers.capabilities import ProviderCapabilities

# Define Gemini capabilities
gemini_capabilities = ProviderCapabilities(
    provider="gemini",
    model="gemini-pro",
    tool_calling=True,
    function_calling=True,
    vision=False,
    streaming=True,
    max_tokens=1000,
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

### Model Selection
- **Gemini Flash**: Fast responses for simple tasks
- **Gemini Pro**: Balanced performance and quality
- **Gemini Ultra**: Highest quality for complex tasks

### Optimization
- **Connection Reuse**: Reuse HTTP connections when possible
- **Request Batching**: Batch multiple requests when supported
- **Caching**: Cache responses when appropriate

## Limitations

### Current Limitations
1. **API Rate Limits**: Subject to Google API rate limits
2. **Model Availability**: Models may be temporarily unavailable
3. **Regional Restrictions**: Some models may not be available in all regions

### Workarounds
- **Fallback Models**: Use multiple models for redundancy
- **Caching**: Cache responses to reduce API calls
- **Error Recovery**: Implement retry logic for transient failures

## Migration from Legacy

### Legacy to Direct Migration
```python
# Legacy usage
from modules.providers.gemini import Client
client = Client(api_key="your-api-key")

# Direct usage (recommended)
from modules.providers.gemini_direct import Client
client = Client(api_key="your-api-key")
```

### Backward Compatibility
The legacy client automatically delegates to the direct client, ensuring backward compatibility while providing access to new features.
