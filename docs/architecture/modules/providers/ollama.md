# Ollama Provider

## Overview

The Ollama Provider module implements integration with Ollama, a local LLM server that allows running large language models locally. This provider supports local model inference, embeddings, and provides comprehensive model discovery and capability detection for locally hosted models.

## Key Features

- **Local Model Support**: Integration with locally hosted Ollama models
- **Dynamic Model Discovery**: Automatic discovery of available local models
- **Capability Detection**: Intelligent capability detection from model details
- **LangChain Integration**: Optional integration with LangChain Ollama components
- **Health Monitoring**: Connection testing and health checks
- **Flexible Configuration**: Support for custom endpoints and timeouts

## Implementation Details

### Client Class

The Ollama provider implements a `Client` class that inherits from `BaseLLMClient` and provides comprehensive local model integration.

#### Initialization

```python
def __init__(
    self, 
    endpoint: str = "http://localhost:11434", 
    models_path: str = None, 
    timeout: float = 300.0
):
```

**Parameters:**
- `endpoint` (str): Ollama server endpoint (default: "http://localhost:11434")
- `models_path` (str): Path to models directory (optional)
- `timeout` (float): Request timeout in seconds (default: 300.0)

**Example:**
```python
from modules.providers.ollama import Client

# Initialize Ollama client
client = Client(
    endpoint="http://localhost:11434",
    timeout=300.0
)

# Test connection
health = client.test_connection()
print(f"Connection status: {health['ok']}")
print(f"Available models: {health['models_count']}")
```

### Core Methods

#### `test_connection() -> Dict[str, Any]`
Test connection to Ollama server with health check.

**Returns:**
- `Dict[str, Any]`: Connection status and server information

**Example:**
```python
# Test connection
health = client.test_connection()
print(health)
# {
#   "provider": "ollama",
#   "ok": True,
#   "models_count": 3,
#   "version": "0.1.0"
# }
```

**Health Check Information:**
- `provider`: Provider name ("ollama")
- `ok`: Connection status (boolean)
- `models_count`: Number of available models
- `version`: Ollama server version
- `error`: Error message if connection failed

#### `list_models() -> List[Dict[str, Any]]`
List available models from Ollama with dynamic capability detection.

**Returns:**
- `List[Dict[str, Any]]`: List of available models with metadata

**Example:**
```python
# List available models
models = client.list_models()
for model in models:
    print(f"Model: {model['name']}")
    print(f"Capabilities: {model['capabilities']}")
    print(f"Size: {model['metadata'].get('size', 'Unknown')}")
```

**Model Information:**
- `name`: Model name
- `display_name`: Human-readable model name
- `capabilities`: List of supported capabilities
- `metadata`: Model metadata including size, modification date, digest

#### `get_model_metadata(model_name: str) -> Dict[str, Any]`
Get detailed metadata for a specific Ollama model.

**Parameters:**
- `model_name` (str): Name of the model

**Returns:**
- `Dict[str, Any]`: Model metadata dictionary

**Example:**
```python
# Get model metadata
metadata = client.get_model_metadata("llama2")
print(metadata)
# {
#   "name": "llama2",
#   "size": 3825819519,
#   "modified_at": "2024-01-01T10:00:00Z",
#   "digest": "sha256:...",
#   "details": {...}
# }
```

#### `to_langchain_model(purpose: str, model_id: Optional[str], **overrides)`
Return a LangChain model instance for integration.

**Parameters:**
- `purpose` (str): Model purpose ("chat" or "embeddings")
- `model_id` (Optional[str]): Model identifier
- `**overrides`: Additional configuration parameters

**Returns:**
- LangChain model instance

**Example:**
```python
# Get LangChain chat model
chat_model = client.to_langchain_model(
    purpose="chat",
    model_id="llama2",
    temperature=0.7
)

# Get LangChain embeddings model
embeddings_model = client.to_langchain_model(
    purpose="embeddings",
    model_id="llama2"
)
```

## Supported Models

### Popular Local Models

#### Llama 2
- **Model ID**: `llama2`
- **Capabilities**: Chat, completion, instruction following
- **Use Cases**: General conversation, text generation

#### Code Llama
- **Model ID**: `codellama`
- **Capabilities**: Code generation, completion
- **Use Cases**: Programming assistance, code writing

#### Mistral
- **Model ID**: `mistral`
- **Capabilities**: Chat, completion, instruction following
- **Use Cases**: Fast text generation, instruction following

#### Gemma
- **Model ID**: `gemma`
- **Capabilities**: Chat, completion
- **Use Cases**: General conversation, text generation

### Model Installation

Models can be installed using the Ollama CLI:

```bash
# Install Llama 2
ollama pull llama2

# Install Code Llama
ollama pull codellama

# Install Mistral
ollama pull mistral

# Install Gemma
ollama pull gemma
```

## Capability Detection

### Dynamic Capability Detection

The provider automatically detects capabilities from model details:

```python
def _extract_ollama_capabilities(self, model_details: Dict[str, Any]) -> List[str]:
    """Extract capabilities from Ollama model details."""
    capabilities = ["text_generation"]  # Base capability
    
    details = model_details.get("details", {})
    modelfile = model_details.get("modelfile", "")
    params_txt = model_details.get("parameters", "")
    
    # Check for vision support
    if "vision" in modelfile.lower() or "image" in modelfile.lower():
        capabilities.append("vision")
    
    # Check for function calling
    if "function" in modelfile.lower() or "tool" in modelfile.lower():
        capabilities.append("function_calling")
    
    # Check for chat capabilities
    if "chat" in modelfile.lower() or "conversation" in modelfile.lower():
        capabilities.append("chat")
    
    return capabilities
```

### Capability Types

- **text_generation**: Basic text generation capability
- **chat**: Conversational AI capabilities
- **vision**: Image and multimodal input processing
- **function_calling**: Tool and function execution
- **embeddings**: Text embedding generation

## Usage Examples

### Basic Model Discovery
```python
from modules.providers.ollama import Client

# Initialize client
client = Client(endpoint="http://localhost:11434")

# Test connection
health = client.test_connection()
if health["ok"]:
    print(f"Connected to Ollama server")
    print(f"Available models: {health['models_count']}")
else:
    print(f"Connection failed: {health.get('error', 'Unknown error')}")
```

### Model Listing
```python
# List available models
models = client.list_models()
print("Available Ollama models:")
for model in models:
    print(f"  - {model['name']}")
    print(f"    Capabilities: {', '.join(model['capabilities'])}")
    print(f"    Size: {model['metadata'].get('size', 'Unknown')} bytes")
    print()
```

### LangChain Integration
```python
# Get LangChain chat model
chat_model = client.to_langchain_model(
    purpose="chat",
    model_id="llama2",
    temperature=0.7,
    top_p=0.9
)

# Use with LangChain
from langchain_core.messages import HumanMessage

messages = [HumanMessage(content="Hello, how are you?")]
response = chat_model.invoke(messages)
print(response.content)
```

### Embeddings Integration
```python
# Get LangChain embeddings model
embeddings_model = client.to_langchain_model(
    purpose="embeddings",
    model_id="llama2"
)

# Generate embeddings
text = "This is a sample text for embedding"
embeddings = embeddings_model.embed_query(text)
print(f"Embedding dimension: {len(embeddings)}")
```

## Error Handling

### Connection Errors
```python
try:
    health = client.test_connection()
    if not health["ok"]:
        print(f"Connection failed: {health.get('error', 'Unknown error')}")
except Exception as e:
    print(f"Connection test failed: {e}")
```

### Model Errors
```python
try:
    models = client.list_models()
    if not models:
        print("No models found - check Ollama installation")
except Exception as e:
    print(f"Model listing failed: {e}")
```

### LangChain Integration Errors
```python
try:
    chat_model = client.to_langchain_model("chat", "llama2")
except ImportError as e:
    print(f"LangChain integration failed: {e}")
    print("Install with: pip install langchain-ollama")
```

## Configuration

### Endpoint Configuration
```python
# Local development
client = Client(endpoint="http://localhost:11434")

# Remote server
client = Client(endpoint="http://ollama-server:11434")

# Custom port
client = Client(endpoint="http://localhost:8080")
```

### Timeout Configuration
```python
# Short timeout for quick operations
client = Client(timeout=30.0)

# Long timeout for large models
client = Client(timeout=600.0)
```

## Integration with LaborForge

### Provider Registration
```python
from modules.providers.registry import register_provider

# Register Ollama provider
register_provider("ollama", "modules.providers.ollama:Client")
```

### Capability Definition
```python
from modules.providers.capabilities import ProviderCapabilities

# Define Ollama capabilities
ollama_capabilities = ProviderCapabilities(
    provider="ollama",
    model="llama2",
    tool_calling=False,
    function_calling=False,
    vision=False,
    streaming=True,
    max_tokens=None,  # Model-dependent
    context_window=None  # Model-dependent
)
```

## Security Considerations

### Local Security
- **Network Access**: Restrict network access to Ollama server
- **Model Validation**: Validate model sources and integrity
- **Access Control**: Implement proper access controls for local models

### Data Privacy
- **Local Processing**: All processing happens locally
- **No External Calls**: No data sent to external services
- **Model Isolation**: Isolate models from system resources

## Performance Considerations

### Local Performance
- **Hardware Requirements**: Ensure adequate hardware for model inference
- **Memory Management**: Monitor memory usage for large models
- **GPU Acceleration**: Use GPU acceleration when available

### Optimization
- **Model Selection**: Choose appropriate model size for hardware
- **Batch Processing**: Process multiple requests when possible
- **Caching**: Cache model responses when appropriate

## Dependencies

- `requests`: HTTP client for API calls
- `json`: JSON data handling
- `logging`: Logging functionality
- `typing`: Type hints and annotations
- `modules.providers.base.BaseLLMClient`: Base provider class

### Optional Dependencies
- `langchain_ollama`: LangChain Ollama integration
- `socket`: Network connectivity testing
- `urllib.parse`: URL parsing for endpoint validation
