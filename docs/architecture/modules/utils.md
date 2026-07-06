# Utils Module

## Overview

The `modules/utils.py` module provides core utility functions for the LaborForge platform. It handles configuration management, provider utilities, embedding generation, vector store initialization, and content ingestion. This module serves as a central utility hub for common operations across the platform.

## Purpose

This module handles:
- Provider name extraction from model strings
- Configuration schema definitions and validation
- Default model selection for different interaction types
- Embedding generation using various providers
- Vector store initialization and management
- Content ingestion and processing
- Environment variable loading and management

## Key Components

### 1. Provider Utilities

#### **`extract_provider_from_model(model_name: str) -> str`**
**Purpose**: Extract provider name from model strings with various naming patterns.

**Supported Patterns**:
- `provider:model_name` (e.g., `huggingface:BAAI/bge-small-en-v1.5`)
- `model_name` (fallback to default provider)

**Supported Providers**:
- `huggingface`: HuggingFace models
- `openai`: OpenAI models
- `anthropic`: Anthropic models
- `gemini`: Google Gemini models
- `ollama`: Ollama local models
- `groq`: Groq models
- `cohere`: Cohere models
- `together`: Together AI models
- `perplexity`: Perplexity models

**Examples**:
```python
# Explicit provider prefix
extract_provider_from_model('huggingface:BAAI/bge-small-en-v1.5')
# Returns: 'huggingface'

# Model name only (fallback to huggingface)
extract_provider_from_model('gpt-4')
# Returns: 'huggingface' (default fallback)

# Unknown model
extract_provider_from_model('unknown')
# Returns: 'unknown'
```

### 2. Configuration Schema (Pydantic Models)

#### **Provider Configuration**
```python
class ProviderConfig(BaseModel):
    api_key_env: str                    # Environment variable for API key
    client_class: str                   # Client class name
    chat_model: Optional[str] = None    # Default chat model
    embedding_model: Optional[str] = None  # Default embedding model
```

#### **Model Information**
```python
class ModelInfo(BaseModel):
    name: str                          # Model identifier
    display_name: str                  # Human-readable name
    capabilities: List[str]            # Model capabilities
    input_types: List[str]             # Supported input types
    output_types: List[str]            # Supported output types
```

#### **Database Configuration**
```python
class DatabaseConfig(BaseModel):
    url: str                           # Database connection URL
    echo: bool = False                 # SQL query logging
```

#### **API Settings**
```python
class APISettings(BaseModel):
    host: str                          # API host
    port: int                          # API port
    reload: bool                       # Auto-reload in development
    timeout_s: int                     # Request timeout
```

#### **Content Settings**
```python
class ContentSettings(BaseModel):
    allowed_extensions: List[str]      # Allowed file extensions
    max_size_mb: int                   # Maximum file size
```

#### **Tasks Configuration**
```python
class TasksConfig(BaseModel):
    default_poll_interval: int         # Default polling interval
    require_approval_by_default: bool  # Default approval requirement
    approval_threshold: float          # Approval threshold
```

#### **Agent Defaults**
```python
class AgentDefaults(BaseModel):
    default_confidence: float          # Default confidence level
    default_memory_scope: str          # Default memory scope
```

#### **UI Configuration**
```python
class UIConfig(BaseModel):
    page_size: int                     # Default page size
    theme: str                         # UI theme
    language: str                      # UI language
```

#### **Logging Configuration**
```python
class LoggingConfig(BaseModel):
    level: str                         # Log level
    langchain_tracing: bool            # Enable LangChain tracing
```

#### **Features Configuration**
```python
class FeaturesConfig(BaseModel):
    enable_debates: bool               # Enable debate system
    enable_rlhf: bool                  # Enable RLHF features
```

#### **Local Development Configuration**
```python
class LocalDevConfig(BaseModel):
    enabled: bool = False              # Enable local development
    provider: str = ""                 # Local provider
    endpoint: str = ""                 # Local endpoint
    models_path: str | None = None     # Local models path
```

#### **Provider Settings**
```python
class ProviderSettings(BaseModel):
    enabled: bool = False              # Provider enabled status
    api_key: Optional[str] = None      # Provider API key
    endpoint: Optional[str] = None     # Provider endpoint
```

#### **Main Settings Schema**
```python
class Settings(BaseModel):
    # General defaults
    default_agent: str
    llm_provider: str
    
    # Default models for different interaction types
    default_model_text_generation: str | None = None
    default_model_embedding: str | None = None
    default_model_image_gen: str | None = None
    default_model_multimodal_input: str | None = None
    default_model_reasoning: str | None = None
    
    # Capability-based default models
    default_model_image_analysis: str | None = None
    default_model_audio_gen: str | None = None
    default_model_audio_transcription: str | None = None
    default_model_video_gen: str | None = None
    default_model_video_analysis: str | None = None
    default_model_code_gen: str | None = None
    
    # Providers and models
    providers: Dict[str, ProviderConfig]
    available_models: Dict[str, List[ModelInfo]]
    
    # Configuration sections
    local_dev: LocalDevConfig = Field(default_factory=LocalDevConfig)
    providers_config: Dict[str, ProviderSettings] = Field(default_factory=dict)
    vector_store: str
    vector_store_config: Dict[str, Any]
    database: DatabaseConfig
    api: APISettings
    content: ContentSettings
    approval_required_actions: List[str]
    tasks: TasksConfig
    agents: AgentDefaults
    ui: UIConfig
    logging: LoggingConfig
    features: FeaturesConfig
```

### 3. Default Model Selection

#### **`get_default_model(interaction_type: str, config: Dict[str, Any]) -> tuple[str, str]`**
**Purpose**: Get the default provider and model for a given interaction type.

**Supported Interaction Types**:
- `text_generation`: Text generation tasks
- `embedding`: Text embedding generation
- `image_gen`: Image generation
- `multimodal_input`: Multimodal input processing
- `reasoning`: Reasoning tasks

**Selection Logic**:
1. **Primary**: Use specific default model for interaction type
2. **Fallback**: Use provider's default model for interaction type
3. **Final Fallback**: Use provider's chat model

**Example**:
```python
config = {
    "llm_provider": "openai",
    "default_model_text_generation": "gpt-4",
    "providers": {
        "openai": {
            "chat_model": "gpt-3.5-turbo",
            "embedding_model": "text-embedding-ada-002"
        }
    }
}

provider, model = get_default_model("text_generation", config)
# Returns: ("openai", "gpt-4")

provider, model = get_default_model("embedding", config)
# Returns: ("openai", "text-embedding-ada-002")
```

### 4. Embedding Generation

#### **`get_embedding(text: str, provider: Optional[str] = None, config: Optional[Dict[str, Any]] = None) -> List[float]`**
**Purpose**: Generate text embeddings using specified or default provider.

**Features**:
- **Dynamic Provider Selection**: Uses cascading configuration
- **Provider Fallback**: Falls back to default provider if none specified
- **Error Handling**: Comprehensive error handling and logging
- **Integration**: Works with provider factory system

**Configuration Flow**:
1. **Provider Specified**: Use specified provider configuration
2. **Default Provider**: Use ecosystem's default LLM provider
3. **Provider Config**: Get provider configuration from database
4. **Client Creation**: Create LLM client using provider factory
5. **Embedding Generation**: Generate embedding using client

**Example**:
```python
# Using default provider
embedding = get_embedding("Hello, world!")
# Returns: [0.1, 0.2, 0.3, ...]

# Using specific provider
embedding = get_embedding("Hello, world!", provider="openai")
# Returns: [0.4, 0.5, 0.6, ...]
```

### 5. Vector Store Initialization

#### **`init_vector_store(persist_dir: str = "data/embeddings") -> Any`**
**Purpose**: Initialize and return a ChromaDB vector store client.

**Features**:
- **ChromaDB Integration**: Uses ChromaDB for vector storage
- **Persistent Storage**: Configurable persistence directory
- **Directory Creation**: Automatically creates storage directories
- **Error Handling**: Handles import errors gracefully

**Configuration**:
```python
# Default initialization
vector_store = init_vector_store()
# Uses: "data/embeddings" directory

# Custom directory
vector_store = init_vector_store("custom/vector/storage")
# Uses: "custom/vector/storage" directory
```

**ChromaDB Settings**:
- **Persist Directory**: Configurable storage location
- **Client Settings**: ChromaDB client configuration
- **Directory Management**: Automatic directory creation

### 6. Content Ingestion

#### **`load_content(path: str = "content/source_content.json") -> List[Dict[str, Any]]`**
**Purpose**: Load structured JSON content for vector ingestion.

**Features**:
- **JSON Loading**: Loads structured content from JSON files
- **Fallback Content**: Provides example content if file not found
- **UTF-8 Encoding**: Proper text encoding handling
- **Error Handling**: Graceful handling of missing files

**Content Format**:
```json
[
    {
        "title": "Document Title",
        "body": "Document content for vectorization"
    },
    {
        "title": "Another Document",
        "body": "More content for processing"
    }
]
```

**Example**:
```python
# Load from default path
content = load_content()
# Returns: [{"title": "Welcome", "body": "This is a test content block."}]

# Load from custom path
content = load_content("custom/content.json")
# Returns: Loaded content or fallback
```

### 7. Environment Management

#### **Environment Variable Loading**
```python
from dotenv import load_dotenv

# Load any .env keys (e.g. OPENAI_API_KEY, ANTHROPIC_API_KEY)
load_dotenv()
```

**Purpose**: Automatically load environment variables from `.env` files.

**Supported Variables**:
- `OPENAI_API_KEY`: OpenAI API key
- `ANTHROPIC_API_KEY`: Anthropic API key
- `DATABASE_URL`: Database connection URL
- `AUTH_SECRET`: JWT signing secret
- Custom provider API keys

## Integration with Other Modules

### 1. Cascading Configuration
The utils module integrates with the cascading configuration system:

```python
from modules.cascading_config import CascadingConfigManager

config_manager = CascadingConfigManager()
ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
provider_config = config_manager.get_provider_config(ecosystem_id, provider)
```

### 2. Provider Factory
Embedding generation uses the provider factory system:

```python
from modules.providers.factory import get_llm_client

client = get_llm_client(provider, cfg, ecosystem_id=ecosystem_id)
if hasattr(client, "embeddings"):
    return client.embeddings(text)
```

### 3. Database Integration
Configuration is loaded from the database rather than static files:

```python
# NO MORE load_config() - Use database only
config_manager = CascadingConfigManager()
ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
```

## Usage Examples

### 1. Provider Name Extraction
```python
from modules.utils import extract_provider_from_model

# Extract provider from model string
provider = extract_provider_from_model('huggingface:BAAI/bge-small-en-v1.5')
print(provider)  # Output: 'huggingface'

# Handle model without provider prefix
provider = extract_provider_from_model('gpt-4')
print(provider)  # Output: 'huggingface' (default fallback)
```

### 2. Default Model Selection
```python
from modules.utils import get_default_model

config = {
    "llm_provider": "openai",
    "default_model_text_generation": "gpt-4",
    "providers": {
        "openai": {
            "chat_model": "gpt-3.5-turbo",
            "embedding_model": "text-embedding-ada-002"
        }
    }
}

# Get default model for text generation
provider, model = get_default_model("text_generation", config)
print(f"Provider: {provider}, Model: {model}")
# Output: Provider: openai, Model: gpt-4

# Get default model for embedding
provider, model = get_default_model("embedding", config)
print(f"Provider: {provider}, Model: {model}")
# Output: Provider: openai, Model: text-embedding-ada-002
```

### 3. Embedding Generation
```python
from modules.utils import get_embedding

# Generate embedding with default provider
embedding = get_embedding("Hello, world!")
print(f"Embedding dimension: {len(embedding)}")
# Output: Embedding dimension: 1536 (example)

# Generate embedding with specific provider
embedding = get_embedding("Hello, world!", provider="openai")
print(f"OpenAI embedding: {embedding[:5]}...")
# Output: OpenAI embedding: [0.1, 0.2, 0.3, 0.4, 0.5]...
```

### 4. Vector Store Initialization
```python
from modules.utils import init_vector_store

# Initialize vector store with default directory
vector_store = init_vector_store()
print(f"Vector store initialized: {type(vector_store)}")
# Output: Vector store initialized: <class 'chromadb.Client'>

# Initialize with custom directory
vector_store = init_vector_store("custom/embeddings")
print("Custom vector store initialized")
```

### 5. Content Loading
```python
from modules.utils import load_content

# Load content from default path
content = load_content()
print(f"Loaded {len(content)} content items")
# Output: Loaded 1 content items

# Load content from custom path
content = load_content("data/custom_content.json")
for item in content:
    print(f"Title: {item['title']}")
    print(f"Body: {item['body'][:50]}...")
```

### 6. Configuration Validation
```python
from modules.utils import Settings, ProviderConfig

# Validate configuration
config_data = {
    "default_agent": "assistant",
    "llm_provider": "openai",
    "providers": {
        "openai": {
            "api_key_env": "OPENAI_API_KEY",
            "client_class": "OpenAIClient",
            "chat_model": "gpt-4"
        }
    },
    "vector_store": "chroma",
    "vector_store_config": {},
    "database": {"url": "postgresql://...", "echo": False},
    "api": {"host": "0.0.0.0", "port": 8000, "reload": True, "timeout_s": 30},
    "content": {"allowed_extensions": [".txt", ".md"], "max_size_mb": 10},
    "approval_required_actions": ["delete", "modify"],
    "tasks": {"default_poll_interval": 60, "require_approval_by_default": False, "approval_threshold": 0.8},
    "agents": {"default_confidence": 0.85, "default_memory_scope": "conversation"},
    "ui": {"page_size": 20, "theme": "light", "language": "en"},
    "logging": {"level": "INFO", "langchain_tracing": False},
    "features": {"enable_debates": True, "enable_rlhf": False}
}

try:
    settings = Settings.model_validate(config_data)
    print("Configuration is valid")
except ValidationError as e:
    print(f"Configuration error: {e}")
```

## Error Handling

### 1. Provider Extraction Errors
```python
# Handle unknown models
provider = extract_provider_from_model('unknown')
# Returns: 'unknown'

# Handle empty model names
provider = extract_provider_from_model('')
# Returns: 'unknown'
```

### 2. Model Selection Errors
```python
try:
    provider, model = get_default_model("unknown_type", config)
except ValueError as e:
    print(f"Error: {e}")
    # Output: Error: Unknown interaction type: unknown_type

try:
    provider, model = get_default_model("text_generation", invalid_config)
except RuntimeError as e:
    print(f"Error: {e}")
    # Output: Error: No default model configured for text_generation with provider openai
```

### 3. Embedding Generation Errors
```python
try:
    embedding = get_embedding("text", provider="nonexistent")
except RuntimeError as e:
    print(f"Error: {e}")
    # Output: Error: Provider nonexistent does not support embeddings
```

### 4. Vector Store Errors
```python
try:
    vector_store = init_vector_store()
except RuntimeError as e:
    print(f"Error: {e}")
    # Output: Error: `chromadb` is required for vector store init
```

## Performance Considerations

### 1. Configuration Loading
- **Database Integration**: Configuration loaded from database for real-time updates
- **Caching**: Consider implementing configuration caching for frequently accessed settings
- **Validation**: Pydantic validation ensures configuration integrity

### 2. Embedding Generation
- **Provider Selection**: Efficient provider selection and client creation
- **Error Handling**: Comprehensive error handling prevents system failures
- **Integration**: Seamless integration with provider factory system

### 3. Vector Store Management
- **Lazy Loading**: ChromaDB imported only when needed
- **Directory Management**: Automatic directory creation and management
- **Persistence**: Configurable persistence for vector storage

## Dependencies

### External Libraries
- **`pydantic`**: Data validation and settings management
- **`python-dotenv`**: Environment variable loading
- **`pyyaml`**: YAML configuration parsing
- **`chromadb`**: Vector store client (optional)

### Internal Modules
- **`modules.cascading_config`**: Configuration management
- **`modules.providers.factory`**: Provider client creation
- **`modules.logging_utils`**: Logging utilities

## Testing

### Unit Tests
- Test provider name extraction with various patterns
- Test configuration schema validation
- Test default model selection logic
- Test embedding generation with different providers
- Test vector store initialization
- Test content loading and fallback

### Integration Tests
- Test configuration loading from database
- Test provider integration for embeddings
- Test vector store persistence
- Test error handling and fallback mechanisms

## Maintenance

### Regular Tasks
- Monitor configuration validation errors
- Review and update provider patterns
- Update default model configurations
- Monitor embedding generation performance
- Review vector store initialization

### Monitoring
- Track configuration loading performance
- Monitor embedding generation success rates
- Track vector store initialization errors
- Monitor provider selection patterns

## Future Enhancements

### Planned Features
- **Configuration Caching**: Implement configuration caching for performance
- **Advanced Provider Detection**: Enhanced provider detection algorithms
- **Vector Store Abstraction**: Support for multiple vector store backends
- **Content Processing**: Enhanced content ingestion and processing
- **Configuration Validation**: Real-time configuration validation

### Performance Improvements
- **Lazy Loading**: Implement lazy loading for heavy dependencies
- **Connection Pooling**: Optimize database connections for configuration
- **Caching**: Implement intelligent caching for frequently accessed data
- **Async Support**: Add async support for embedding generation
