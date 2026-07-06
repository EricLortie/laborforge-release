# OpenAI Provider Module

## Overview

The `modules/providers/openai.py` module provides the OpenAI provider implementation for the LaborForge platform. It handles OpenAI API integration, model discovery, capability detection, and dynamic client creation with comprehensive error handling and logging.

## Purpose

This module handles:
- OpenAI API client initialization and configuration
- Dynamic model discovery and capability detection
- Chat completion and streaming responses
- Embedding generation and vector operations
- Error handling and API key validation
- Model capability inference and metadata extraction

## Key Components

### 1. Client Class

#### **OpenAI Client Implementation**
```python
class Client(BaseLLMClient):
    def __init__(
        self,
        api_key: str,
        endpoint: str = "https://api.openai.com/v1",
        chat_model: str = None,
        embedding_model: str | None = None,
        **kwargs: Any
    ):
```

**Key Features**:
- **API Key Validation**: Ensures OpenAI API key is provided
- **Endpoint Configuration**: Supports custom OpenAI-compatible endpoints
- **Model Configuration**: Configurable chat and embedding models
- **Custom Configuration**: Supports additional provider-specific parameters

### 2. Model Discovery

#### **`list_models()` - Dynamic Model Discovery**
**Purpose**: List available OpenAI models with dynamic capability detection.

**Key Features**:
- **Fast Discovery**: Uses model metadata without individual API calls
- **Capability Detection**: Automatically detects vision, function calling, streaming
- **Model Type Inference**: Infers capabilities from model names and types
- **Metadata Extraction**: Extracts model information, context limits, and pricing
- **Error Handling**: Graceful handling of API errors and rate limits

**Implementation**:
```python
def list_models(self) -> List[Dict[str, Any]]:
    """List available OpenAI models with dynamic capability detection."""
    try:
        models = []
        response = self._client.models.list()
        
        for model in response.data:
            # Extract capabilities from model metadata
            capabilities = []
            if hasattr(model, 'capabilities') and model.capabilities:
                if getattr(model.capabilities, 'vision', False):
                    capabilities.append('vision')
                if getattr(model.capabilities, 'function_calling', False):
                    capabilities.append('function_calling')
                if getattr(model.capabilities, 'streaming', False):
                    capabilities.append('streaming')
            
            # Infer capabilities from model type
            if 'gpt' in model.id.lower():
                capabilities.append('text_generation')
            if 'embedding' in model.id.lower():
                capabilities.append('embeddings')
```

### 3. Chat Completion

#### **`chat_completion()` - Chat Generation**
**Purpose**: Generate chat completions using OpenAI models.

**Key Features**:
- **Streaming Support**: Handles both streaming and non-streaming responses
- **Tool Integration**: Supports function calling and tool use
- **Error Handling**: Comprehensive error handling with retry logic
- **Token Counting**: Automatic token usage tracking
- **Model Selection**: Dynamic model selection with fallbacks

**Implementation**:
```python
def chat_completion(
    self,
    messages: List[Dict[str, str]],
    stream: bool = False,
    tools: List[Dict[str, Any]] = None,
    **kwargs: Any
) -> Dict[str, Any]:
    """Generate chat completion using OpenAI models."""
    try:
        # Prepare request parameters
        request_params = {
            "model": self.chat_model or "gpt-3.5-turbo",
            "messages": messages,
            "stream": stream,
            **kwargs
        }
        
        # Add tools if provided
        if tools:
            request_params["tools"] = tools
            request_params["tool_choice"] = "auto"
        
        # Make API call
        response = self._client.chat.completions.create(**request_params)
        
        # Handle streaming vs non-streaming
        if stream:
            return self._handle_streaming_response(response)
        else:
            return self._handle_completion_response(response)
```

### 4. Embedding Generation

#### **`get_embedding()` - Vector Embeddings**
**Purpose**: Generate embeddings for text using OpenAI embedding models.

**Key Features**:
- **Batch Processing**: Supports multiple text inputs
- **Model Selection**: Configurable embedding model
- **Error Handling**: Robust error handling with fallbacks
- **Vector Normalization**: Optional vector normalization
- **Token Validation**: Input length validation

**Implementation**:
```python
def get_embedding(
    self,
    text: str | List[str],
    model: str = None,
    normalize: bool = False
) -> List[float] | List[List[float]]:
    """Generate embeddings for text using OpenAI models."""
    try:
        # Use configured model or default
        embedding_model = model or self.embedding_model or "text-embedding-3-small"
        
        # Handle single text or batch
        if isinstance(text, str):
            text = [text]
        
        # Generate embeddings
        response = self._client.embeddings.create(
            model=embedding_model,
            input=text
        )
        
        # Extract embeddings
        embeddings = [data.embedding for data in response.data]
        
        # Normalize if requested
        if normalize:
            embeddings = self._normalize_embeddings(embeddings)
        
        return embeddings[0] if len(embeddings) == 1 else embeddings
```

### 5. Error Handling and Logging

#### **Comprehensive Error Management**
**Key Features**:
- **API Error Handling**: Handles OpenAI API errors gracefully
- **Rate Limit Management**: Implements retry logic for rate limits
- **Authentication Errors**: Clear error messages for API key issues
- **Model Errors**: Handles model-specific errors and fallbacks
- **Logging Integration**: Comprehensive logging for debugging

**Error Categories**:
- **Authentication Errors**: Invalid API keys, expired tokens
- **Rate Limit Errors**: API rate limit exceeded
- **Model Errors**: Model not found, unsupported operations
- **Network Errors**: Connection timeouts, network issues
- **Validation Errors**: Invalid parameters, malformed requests

## Integration Patterns

### 1. Provider Factory Integration
```python
# Used by modules/providers/factory.py
def get_openai_client(api_key: str, **kwargs) -> Client:
    return Client(api_key=api_key, **kwargs)
```

### 2. Settings Integration
```python
# Integrated with cascading configuration
from modules.cascading_config import get_setting

api_key = get_setting("openai_api_key", ecosystem_id=ecosystem_id)
client = Client(api_key=api_key, **provider_config)
```

### 3. Model Discovery Integration
```python
# Used by settings API for model discovery
models = client.list_models()
capabilities = extract_capabilities(models)
```

## Usage Examples

### 1. Initialize OpenAI Client
```python
from modules.providers.openai import Client

# Initialize with API key
client = Client(
    api_key="sk-...",
    chat_model="gpt-4",
    embedding_model="text-embedding-3-small"
)

# List available models
models = client.list_models()
print(f"Found {len(models)} models")
```

### 2. Generate Chat Completion
```python
# Simple chat completion
messages = [
    {"role": "user", "content": "Hello, how are you?"}
]

response = client.chat_completion(messages)
print(f"Response: {response['content']}")
print(f"Tokens used: {response['usage']['total_tokens']}")
```

### 3. Generate Embeddings
```python
# Generate embeddings for text
text = "This is a sample text for embedding"
embedding = client.get_embedding(text)

print(f"Embedding dimension: {len(embedding)}")
print(f"First 5 values: {embedding[:5]}")
```

### 4. Function Calling
```python
# Chat completion with function calling
messages = [{"role": "user", "content": "What's the weather like?"}]
tools = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Get current weather",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {"type": "string"}
                }
            }
        }
    }
]

response = client.chat_completion(messages, tools=tools)
```

## Configuration

### Environment Variables
- `OPENAI_API_KEY`: OpenAI API key
- `OPENAI_BASE_URL`: Custom OpenAI-compatible endpoint

### Provider Settings
- `chat_model`: Default chat model (e.g., "gpt-4", "gpt-3.5-turbo")
- `embedding_model`: Default embedding model (e.g., "text-embedding-3-small")
- `max_tokens`: Maximum tokens per request
- `temperature`: Response randomness (0.0-2.0)
- `top_p`: Nucleus sampling parameter

## Dependencies

- `openai`: Official OpenAI Python client
- `langchain_openai`: LangChain OpenAI integration
- `modules.providers.base`: Base provider interface
- `logging`: Python logging module

## Error Handling

The module implements comprehensive error handling for:
- **API Authentication**: Invalid or missing API keys
- **Rate Limiting**: Automatic retry with exponential backoff
- **Model Errors**: Graceful fallback to alternative models
- **Network Issues**: Connection timeout and retry logic
- **Input Validation**: Parameter validation and sanitization

## Performance Considerations

- **Model Discovery**: Cached model information to reduce API calls
- **Batch Processing**: Efficient batch embedding generation
- **Streaming**: Real-time response streaming for better UX
- **Connection Pooling**: Reused HTTP connections for better performance
- **Error Recovery**: Fast fallback mechanisms for improved reliability
