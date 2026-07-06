# Base Provider

## Overview

The Base Provider module defines the abstract base class for all LLM (Large Language Model) clients in the LaborForge system. This module provides the foundation for LangGraph compatibility and standardizes the interface that all provider implementations must follow.

## Key Features

- **Abstract Base Class**: Defines the contract for all LLM providers
- **LangGraph Compatibility**: Integrates with LangChain and LangGraph ecosystems
- **Model Discovery**: Standardized model listing and metadata retrieval
- **Capability Detection**: Dynamic capability detection and standardization
- **Provider Agnostic**: Common interface across all provider implementations

## Core Classes

### BaseLLMClient

Abstract base class for all LLM clients with LangGraph compatibility.

#### Abstract Methods

##### `list_models() -> List[Dict[str, Any]]`
Discover locally-installed or remote models.

**Returns:**
- `List[Dict[str, Any]]`: List of available models with metadata

**Example:**
```python
models = client.list_models()
# Returns: [{"name": "gpt-4", "display_name": "GPT-4", "provider": "openai", ...}]
```

##### `get_model_metadata(model_name: str) -> Dict[str, Any]`
Get detailed metadata for a specific model.

**Parameters:**
- `model_name` (str): Name of the model to get metadata for

**Returns:**
- `Dict[str, Any]`: Model metadata including capabilities, input/output types

**Example:**
```python
metadata = client.get_model_metadata("gpt-4")
# Returns: {"name": "gpt-4", "capabilities": ["chat", "function_calling"], ...}
```

#### Standardization Methods

##### `_standardize_model_info(model_data: Dict[str, Any]) -> Dict[str, Any]`
Standardize model information across all providers.

**Parameters:**
- `model_data` (Dict[str, Any]): Raw model data from provider

**Returns:**
- `Dict[str, Any]`: Standardized model information

**Standardized Fields:**
- `name`: Model identifier
- `display_name`: Human-readable model name
- `provider`: Provider name (auto-detected from class name)
- `capabilities`: List of model capabilities
- `input_types`: Supported input types
- `output_types`: Supported output types
- `metadata`: Additional model metadata

**Example:**
```python
raw_data = {"id": "gpt-4", "name": "GPT-4"}
standardized = client._standardize_model_info(raw_data)
# Returns: {
#   "name": "gpt-4",
#   "display_name": "GPT-4", 
#   "provider": "openai",
#   "capabilities": ["chat", "function_calling"],
#   "input_types": ["text"],
#   "output_types": ["text"],
#   "metadata": {}
# }
```

## LangChain Integration

### Required Dependencies

The base provider requires LangChain core components:

```python
from langchain_core.language_models import BaseLanguageModel
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
```

### Import Error Handling

If LangChain dependencies are missing, the module raises a descriptive error:

```python
try:
    from langchain_core.language_models import BaseLanguageModel
    from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage
except ImportError as e:
    raise ImportError(
        f"langchain_core is required for LangGraph integration: {e}\n"
        "Please install: pip install langchain-core langchain-openai langchain-google-genai langgraph"
    ) from e
```

### Message Types

The base provider supports standard LangChain message types:

- **HumanMessage**: User input messages
- **AIMessage**: AI assistant responses
- **SystemMessage**: System instructions and context

## Capability Detection

### Dynamic Capability Detection

The base provider integrates with the capability detection system:

```python
from .capability_detector import CapabilityDetector
```

### Capability Standardization

Capabilities are standardized across providers:

- **Chat**: Conversational AI capabilities
- **Function Calling**: Tool and function execution
- **Vision**: Image and multimodal input processing
- **Streaming**: Real-time response streaming
- **Embeddings**: Text embedding generation

### Input/Output Types

Standardized input and output type definitions:

- **Input Types**: `["text", "image", "audio", "structured_data"]`
- **Output Types**: `["text", "structured_data", "embeddings"]`

## Provider Implementation Pattern

### Required Implementation

All provider implementations must:

1. **Inherit from BaseLLMClient**
2. **Implement abstract methods**
3. **Provide LangChain compatibility**
4. **Support capability detection**
5. **Handle error cases gracefully**

### Example Implementation

```python
from modules.providers.base import BaseLLMClient

class MyProviderClient(BaseLLMClient):
    def __init__(self, api_key: str, **kwargs):
        self.api_key = api_key
        # Initialize provider-specific client
    
    def list_models(self) -> List[Dict[str, Any]]:
        # Implement model discovery
        models = self._provider_client.list_models()
        return [self._standardize_model_info(model) for model in models]
    
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        # Implement metadata retrieval
        raw_metadata = self._provider_client.get_model_info(model_name)
        return self._standardize_model_info(raw_metadata)
```

## Error Handling

### Provider Errors

The base provider handles common error scenarios:

- **Import Errors**: Missing LangChain dependencies
- **Provider Errors**: Provider-specific failures
- **Validation Errors**: Invalid model data
- **Network Errors**: Connection and timeout issues

### Error Standardization

Errors are standardized across providers:

```python
try:
    # Provider operation
    result = provider_operation()
except ProviderError as e:
    logger.error(f"Provider operation failed: {e}")
    raise StandardizedError(f"Provider operation failed: {e.detail}")
```

## Usage Examples

### Basic Provider Usage

```python
from modules.providers.base import BaseLLMClient

# Provider implementations inherit from BaseLLMClient
class OpenAIClient(BaseLLMClient):
    def list_models(self):
        # Implementation specific to OpenAI
        pass
    
    def get_model_metadata(self, model_name):
        # Implementation specific to OpenAI
        pass

# Usage
client = OpenAIClient(api_key="sk-...")
models = client.list_models()
metadata = client.get_model_metadata("gpt-4")
```

### LangChain Integration

```python
from langchain_core.messages import HumanMessage, AIMessage

# Messages are compatible with LangChain
messages = [
    HumanMessage(content="Hello, how are you?"),
    AIMessage(content="I'm doing well, thank you!")
]

# Provider can process LangChain messages
response = client.process_messages(messages)
```

### Capability Detection

```python
# Get model capabilities
metadata = client.get_model_metadata("gpt-4")
capabilities = metadata.get("capabilities", [])

if "function_calling" in capabilities:
    # Model supports function calling
    result = client.call_function(function_name, parameters)
```

## Dependencies

- `abc.ABC`: Abstract base class functionality
- `abc.abstractmethod`: Abstract method decorator
- `typing`: Type hints and annotations
- `langchain_core.language_models.BaseLanguageModel`: LangChain base model
- `langchain_core.messages`: LangChain message types
- `modules.providers.capability_detector.CapabilityDetector`: Capability detection system

## Security Considerations

### API Key Management

- **Secure Storage**: API keys should be stored securely
- **Environment Variables**: Use environment variables for sensitive data
- **Key Rotation**: Support for API key rotation
- **Access Control**: Restrict access to provider configurations

### Input Validation

- **Model Name Validation**: Validate model names before use
- **Parameter Validation**: Validate all input parameters
- **Content Filtering**: Filter inappropriate content
- **Rate Limiting**: Implement rate limiting for API calls

## Performance Considerations

### Caching

- **Model Metadata Caching**: Cache model metadata to reduce API calls
- **Capability Caching**: Cache capability detection results
- **Response Caching**: Cache responses when appropriate

### Optimization

- **Connection Pooling**: Reuse connections for better performance
- **Async Support**: Support asynchronous operations
- **Batch Processing**: Support batch operations when possible
- **Streaming**: Support streaming responses for real-time applications
