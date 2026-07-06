# Provider Registry

## Overview

The Provider Registry module manages dynamic loading and registration of LLM providers in the LaborForge system. This module provides a centralized registry for provider discovery, instantiation, and capability management, enabling dynamic provider loading and configuration.

## Key Features

- **Dynamic Provider Loading**: Load providers at runtime without code changes
- **Provider Registration**: Register providers with entrypoint specifications
- **Capability Management**: Centralized capability catalog and discovery
- **Ecosystem Integration**: Provider capabilities per ecosystem
- **Error Handling**: Robust error handling for provider operations

## Core Functions

### Provider Registration

#### `register_provider(provider_name: str, entrypoint: str)`
Register a provider with its entrypoint.

**Parameters:**
- `provider_name` (str): Unique name for the provider
- `entrypoint` (str): Entrypoint specification (module:class format)

**Example:**
```python
from modules.providers.registry import register_provider

# Register OpenAI provider
register_provider("openai", "modules.providers.openai:Client")

# Register Anthropic provider  
register_provider("anthropic", "modules.providers.anthropic:Client")
```

**Entrypoint Format:**
- Format: `"module.path:ClassName"`
- Example: `"modules.providers.openai:Client"`
- Must point to a class that inherits from `BaseLLMClient`

### Provider Instantiation

#### `get_provider_client(provider: str, **kwargs)`
Get a provider client instance.

**Parameters:**
- `provider` (str): Name of the provider to instantiate
- `**kwargs`: Provider-specific configuration parameters

**Returns:**
- Provider client instance

**Example:**
```python
from modules.providers.registry import get_provider_client

# Get OpenAI client
openai_client = get_provider_client(
    "openai",
    api_key="sk-...",
    chat_model="gpt-4"
)

# Get Anthropic client
anthropic_client = get_provider_client(
    "anthropic", 
    api_key="sk-ant-...",
    chat_model="claude-3-sonnet"
)
```

**Error Handling:**
- `ValueError`: Provider not found in registry
- `ImportError`: Failed to import provider module
- `AttributeError`: Provider class not found
- `Exception`: Provider instantiation failed

### Capability Management

#### `get_capabilities(provider: str, model: str) -> Optional[Dict[str, Any]]`
Get capabilities for a provider/model combination.

**Parameters:**
- `provider` (str): Provider name
- `model` (str): Model name

**Returns:**
- `Optional[Dict[str, Any]]`: Capability information or None if not found

**Example:**
```python
from modules.providers.registry import get_capabilities

# Get GPT-4 capabilities
capabilities = get_capabilities("openai", "gpt-4")
# Returns: {
#   "provider": "openai",
#   "model": "gpt-4", 
#   "tool_calling": True,
#   "function_calling": True,
#   "vision": False,
#   "streaming": True,
#   "temperature_min": 0.0,
#   "temperature_max": 2.0,
#   "max_tokens": 4096,
#   "context_window": 128000
# }
```

#### `get_provider_capabilities(ecosystem_id: int, provider: str) -> Dict[str, Any]`
Get provider capabilities for a specific ecosystem.

**Parameters:**
- `ecosystem_id` (int): Ecosystem identifier
- `provider` (str): Provider name

**Returns:**
- `Dict[str, Any]`: Ecosystem-specific provider capabilities

**Example:**
```python
from modules.providers.registry import get_provider_capabilities

# Get OpenAI capabilities for ecosystem 1
capabilities = get_provider_capabilities(1, "openai")
# Returns ecosystem-specific configuration and capabilities
```

## Global Registry

### Provider Entrypoints

The registry maintains a global dictionary of provider entrypoints:

```python
_ENTRYPOINTS: Dict[str, str] = {
    "openai": "modules.providers.openai:Client",
    "anthropic": "modules.providers.anthropic:Client", 
    "mistral": "modules.providers.mistral:Client",
    "huggingface": "modules.providers.huggingface:Client",
    "ollama": "modules.providers.ollama:Client",
    "gemini": "modules.providers.gemini:Client"
}
```

### Capability Catalog

The registry includes a global capability catalog:

```python
_CATALOG = CapabilityCatalog()
```

## Dynamic Loading Process

### 1. Provider Discovery
```python
# Check if provider is registered
if provider not in _ENTRYPOINTS:
    raise ValueError(f"Provider {provider} not found in registry")
```

### 2. Entrypoint Resolution
```python
# Parse entrypoint specification
entrypoint = _ENTRYPOINTS[provider]
module_name, class_name = entrypoint.rsplit(":", 1)
```

### 3. Dynamic Import
```python
# Import provider module
module = importlib.import_module(module_name, fromlist=[class_name])
client_class = getattr(module, class_name)
```

### 4. Client Instantiation
```python
# Create client instance
client = client_class(**kwargs)
return client
```

## Error Handling

### Provider Not Found
```python
try:
    client = get_provider_client("unknown_provider")
except ValueError as e:
    print(f"Error: {e}")  # "Provider unknown_provider not found in registry"
```

### Import Errors
```python
try:
    client = get_provider_client("openai")
except ImportError as e:
    print(f"Import failed: {e}")
except AttributeError as e:
    print(f"Class not found: {e}")
```

### Instantiation Errors
```python
try:
    client = get_provider_client("openai", invalid_param="value")
except Exception as e:
    logger.error(f"Failed to create client for provider openai: {e}")
    raise
```

## Usage Examples

### Basic Provider Registration and Usage
```python
from modules.providers.registry import register_provider, get_provider_client

# Register a custom provider
register_provider("my_provider", "my_module.providers:MyClient")

# Get provider client
client = get_provider_client(
    "my_provider",
    api_key="my-api-key",
    endpoint="https://api.myprovider.com"
)

# Use the client
models = client.list_models()
```

### Ecosystem-Specific Provider Configuration
```python
from modules.providers.registry import get_provider_capabilities

# Get capabilities for specific ecosystem
ecosystem_capabilities = get_provider_capabilities(ecosystem_id=1, provider="openai")

# Check if provider supports specific features
if ecosystem_capabilities.get("tool_calling"):
    # Use tool calling features
    result = client.call_tool(tool_name, parameters)
```

### Provider Discovery
```python
from modules.providers.registry import _ENTRYPOINTS

# List all registered providers
available_providers = list(_ENTRYPOINTS.keys())
print(f"Available providers: {available_providers}")

# Check if provider is available
if "openai" in _ENTRYPOINTS:
    print("OpenAI provider is available")
```

### Capability-Based Provider Selection
```python
from modules.providers.registry import get_capabilities

def select_provider_for_task(task_requirements):
    """Select best provider based on task requirements."""
    providers = ["openai", "anthropic", "mistral"]
    
    for provider in providers:
        for model in get_available_models(provider):
            capabilities = get_capabilities(provider, model)
            
            if meets_requirements(capabilities, task_requirements):
                return provider, model
    
    return None, None

# Usage
provider, model = select_provider_for_task({
    "tool_calling": True,
    "vision": False,
    "max_tokens": 4000
})
```

## Integration with Capability System

### Capability Catalog Integration
The registry integrates with the capability catalog system:

```python
from modules.providers.capabilities import CapabilityCatalog

# Global capability catalog
_CATALOG = CapabilityCatalog()

# Add capabilities
_CATALOG.add(ProviderCapabilities(
    provider="openai",
    model="gpt-4",
    tool_calling=True,
    function_calling=True,
    streaming=True,
    max_tokens=4096
))
```

### Dynamic Capability Discovery
```python
def discover_provider_capabilities(provider: str):
    """Discover capabilities for a provider dynamically."""
    try:
        client = get_provider_client(provider)
        models = client.list_models()
        
        for model_info in models:
            capabilities = client.get_model_metadata(model_info["name"])
            _CATALOG.add(ProviderCapabilities(**capabilities))
            
    except Exception as e:
        logger.error(f"Failed to discover capabilities for {provider}: {e}")
```

## Security Considerations

### Provider Validation
- **Entrypoint Validation**: Validate entrypoint specifications
- **Class Validation**: Ensure provider classes inherit from BaseLLMClient
- **Parameter Validation**: Validate provider configuration parameters
- **Access Control**: Restrict provider registration to authorized users

### Dynamic Loading Security
- **Import Restrictions**: Limit dynamic imports to trusted modules
- **Sandboxing**: Run providers in isolated environments when possible
- **Audit Logging**: Log all provider operations for security auditing
- **Error Sanitization**: Prevent information leakage in error messages

## Performance Considerations

### Caching
- **Provider Instance Caching**: Cache provider instances to avoid repeated instantiation
- **Capability Caching**: Cache capability lookups for better performance
- **Import Caching**: Leverage Python's import caching for module loading

### Optimization
- **Lazy Loading**: Load providers only when needed
- **Connection Pooling**: Reuse connections for better performance
- **Batch Operations**: Support batch capability lookups
- **Async Support**: Support asynchronous provider operations

## Dependencies

- `logging`: Logging functionality
- `importlib`: Dynamic module importing
- `typing`: Type hints and annotations
- `modules.providers.capabilities.CapabilityCatalog`: Capability management system
