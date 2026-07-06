# HuggingFace Provider

## Overview

The HuggingFace Provider module implements comprehensive integration with HuggingFace's Inference API and Hub. This provider supports a wide range of models including text generation, embeddings, and specialized models, with dynamic model discovery and flexible configuration options.

## Key Features

- **Dynamic Model Discovery**: Automatic discovery of available models from HuggingFace Hub
- **Multiple Model Types**: Support for text generation, embeddings, and specialized models
- **Flexible API Integration**: Works with HuggingFace Inference API and custom endpoints
- **LangChain Integration**: Optional integration with LangChain HuggingFace components
- **Capability Detection**: Automatic capability detection based on model pipeline tags
- **Fallback Support**: Graceful fallback when optional dependencies are missing

## Implementation Details

### Client Class

The HuggingFace provider implements a `Client` class that inherits from `BaseLLMClient` and provides comprehensive API integration.

#### Initialization

```python
def __init__(
    self, 
    api_key: str, 
    endpoint: str = "https://api-inference.huggingface.co",
    chat_model: Optional[str] = None, 
    embedding_model: Optional[str] = None,
    custom_config: Optional[Dict[str, Any]] = None
):
```

**Parameters:**
- `api_key` (str): HuggingFace API key (required)
- `endpoint` (str): API endpoint URL (default: "https://api-inference.huggingface.co")
- `chat_model` (Optional[str]): Default chat model (default: "meta-llama/Llama-2-7b-chat-hf")
- `embedding_model` (Optional[str]): Default embedding model
- `custom_config` (Optional[Dict[str, Any]]): Custom configuration parameters

**Example:**
```python
from modules.providers.huggingface import Client

# Initialize HuggingFace client
client = Client(
    api_key="hf_...",
    endpoint="https://api-inference.huggingface.co",
    chat_model="meta-llama/Llama-2-7b-chat-hf",
    embedding_model="sentence-transformers/all-MiniLM-L6-v2",
    custom_config={
        "max_tokens": 1000,
        "temperature": 0.7
    }
)
```

### Core Methods

#### `list_models() -> List[Dict[str, Any]]`
List available models from HuggingFace Hub with dynamic discovery.

**Returns:**
- `List[Dict[str, Any]]`: List of available models with metadata

**Example:**
```python
# List available models
models = client.list_models()
for model in models:
    print(f"Model: {model['name']}")
    print(f"Capabilities: {model['capabilities']}")
    print(f"Downloads: {model.get('downloads', 0)}")
```

**Model Information:**
- `name`: Model identifier (organization/model-name format)
- `display_name`: Human-readable model name
- `description`: Model description
- `downloads`: Download count
- `likes`: Like count
- `capabilities`: List of supported capabilities
- `input_types`: Supported input types
- `output_types`: Supported output types
- `tags`: Model tags
- `author`: Model author
- `pipeline_tag`: HuggingFace pipeline tag

#### `get_model_metadata(model_name: str) -> Dict[str, Any]`
Get detailed metadata for a specific HuggingFace model.

**Parameters:**
- `model_name` (str): Name of the model (organization/model-name format)

**Returns:**
- `Dict[str, Any]`: Model metadata dictionary

**Example:**
```python
# Get model metadata
metadata = client.get_model_metadata("meta-llama/Llama-2-7b-chat-hf")
print(metadata)
# {
#   "name": "meta-llama/Llama-2-7b-chat-hf",
#   "capabilities": ["chat", "completion"],
#   "input_types": ["text"],
#   "output_types": ["text"],
#   "pipeline_tag": "text-generation"
# }
```

#### `chat(messages: List[Dict[str, str]]) -> str`
Generate chat completion using HuggingFace Inference API.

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
Generate embeddings using HuggingFace embedding models.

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

## Supported Model Types

### Text Generation Models

#### Llama Models
- **Model ID**: `meta-llama/Llama-2-7b-chat-hf`
- **Capabilities**: Chat, completion, instruction following
- **Use Cases**: General conversation, text generation

#### Mistral Models
- **Model ID**: `mistralai/Mistral-7B-Instruct-v0.1`
- **Capabilities**: Chat, completion, instruction following
- **Use Cases**: Fast text generation, instruction following

#### Code Generation Models
- **Model ID**: `codellama/CodeLlama-7b-Instruct-hf`
- **Capabilities**: Code generation, completion
- **Use Cases**: Code writing, programming assistance

### Embedding Models

#### Sentence Transformers
- **Model ID**: `sentence-transformers/all-MiniLM-L6-v2`
- **Capabilities**: Text embeddings, semantic similarity
- **Use Cases**: Semantic search, text similarity

#### BGE Models
- **Model ID**: `BAAI/bge-large-en-v1.5`
- **Capabilities**: High-quality embeddings, multilingual support
- **Use Cases**: Advanced semantic search, multilingual applications

## Capability Detection

### Pipeline Tag Mapping

The provider automatically detects capabilities based on HuggingFace pipeline tags:

```python
HF_TASK_TO_CAPS = {
    "text-generation": {"chat", "completion"},
    "text2text-generation": {"chat", "completion"},
    "conversational": {"chat"},
    "text-embedding": {"embeddings"},
    "feature-extraction": {"embeddings"},
    "sentence-similarity": {"embeddings"}
}
```

### Dynamic Capability Detection

```python
def _determine_capabilities_from_pipeline_tag(self, pipeline_tag: str, tags: List[str]) -> List[str]:
    """Determine capabilities from pipeline tag and model tags."""
    capabilities = []
    
    if pipeline_tag in HF_TASK_TO_CAPS:
        capabilities.extend(HF_TASK_TO_CAPS[pipeline_tag])
    
    # Additional capability detection based on tags
    if "chat" in tags or "instruct" in tags:
        capabilities.append("chat")
    
    return list(set(capabilities))  # Remove duplicates
```

## Usage Examples

### Basic Chat Completion
```python
from modules.providers.huggingface import Client

# Initialize client
client = Client(
    api_key="hf_...",
    chat_model="meta-llama/Llama-2-7b-chat-hf"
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

### Embedding Generation
```python
# Generate embeddings
client = Client(
    api_key="hf_...",
    embedding_model="sentence-transformers/all-MiniLM-L6-v2"
)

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
print("Available HuggingFace models:")
for model in models:
    print(f"  - {model['name']}")
    print(f"    Capabilities: {model['capabilities']}")
    print(f"    Downloads: {model.get('downloads', 0)}")
    print()

# Get specific model metadata
metadata = client.get_model_metadata("meta-llama/Llama-2-7b-chat-hf")
print(f"Model capabilities: {metadata['capabilities']}")
```

### Custom Configuration
```python
# Custom configuration
client = Client(
    api_key="hf_...",
    chat_model="meta-llama/Llama-2-7b-chat-hf",
    custom_config={
        "max_tokens": 1000,
        "temperature": 0.7,
        "top_p": 0.9,
        "repetition_penalty": 1.1
    }
)

messages = [{"role": "user", "content": "Write a short story"}]
response = client.chat(messages)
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

### Model Name Validation
```python
try:
    # Invalid model name format
    client = Client(
        api_key="hf_...",
        chat_model="invalid-model-name"  # Missing organization/
    )
except ValueError as e:
    print(f"Error: {e}")  # "Model name must include organization"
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

## Dependencies

### Required Dependencies
- `requests`: HTTP client for API calls
- `json`: JSON data handling
- `logging`: Logging functionality
- `typing`: Type hints and annotations

### Optional Dependencies
- `huggingface_hub`: Official HuggingFace Hub API
- `langchain_huggingface`: LangChain HuggingFace integration
- `langchain_community.embeddings`: Community embeddings support

### Dependency Handling
```python
# Graceful handling of missing dependencies
try:
    from huggingface_hub import HfApi, HfHubHTTPError
    _HAS_HF_HUB = True
except ImportError:
    _HAS_HF_HUB = False
    logger.warning("huggingface_hub not available - using fallback API calls")
```

## Integration with LaborForge

### Provider Registration
```python
from modules.providers.registry import register_provider

# Register HuggingFace provider
register_provider("huggingface", "modules.providers.huggingface:Client")
```

### Capability Definition
```python
from modules.providers.capabilities import ProviderCapabilities

# Define HuggingFace capabilities
huggingface_capabilities = ProviderCapabilities(
    provider="huggingface",
    model="meta-llama/Llama-2-7b-chat-hf",
    tool_calling=False,
    function_calling=False,
    vision=False,
    streaming=False,
    max_tokens=1000,
    context_window=4096,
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

### API Optimization
- **Connection Reuse**: Reuse HTTP connections when possible
- **Request Batching**: Batch multiple requests when supported
- **Caching**: Cache responses and embeddings when appropriate

### Model Selection
- **Model Size**: Choose appropriate model size for task requirements
- **Inference Speed**: Balance quality vs. speed based on use case
- **Resource Usage**: Monitor memory and compute usage

## Limitations

### Current Limitations
1. **No Streaming**: No streaming response support
2. **Limited Tool Calling**: No explicit tool calling implementation
3. **API Rate Limits**: Subject to HuggingFace API rate limits
4. **Model Availability**: Models may be temporarily unavailable

### Workarounds
- **Fallback Models**: Use multiple models for redundancy
- **Caching**: Cache responses to reduce API calls
- **Error Recovery**: Implement retry logic for transient failures
