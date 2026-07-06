# 1. Adding Providers

**Audience:** Operator + contributor  
**Status:** Shipped reference (verify paths against IMPORT_PACKAGE_SYSTEM.md)  
**Part of:** [Platform Extension Guide](../PLATFORM_EXTENSION_GUIDE.md) hub  

## 1. Adding Providers

Providers are pluggable backends for LLM, vector, storage, search, and secrets functionality. All providers follow the same pattern:

```
1. Create implementation extending base class
2. Register in factory
3. Add to cascading config (optional)
4. Seed default settings (optional)
```

### 1.1 LLM Providers

LLM providers enable chat completion, embeddings, and model discovery.

**Base Class**: `modules/providers/base.py` → `BaseLLMClient`

**Required Methods**:
```python
from abc import ABC, abstractmethod
from typing import List, Dict, Any
from langchain_core.language_models import BaseLanguageModel

class BaseLLMClient(ABC):
    """Abstract base for all LLM clients with LangGraph compatibility."""

    @abstractmethod
    def list_models(self) -> List[Dict[str, Any]]:
        """Discover available models from the provider."""
        pass

    @abstractmethod
    def get_model_metadata(self, model_name: str) -> Dict[str, Any]:
        """Get detailed metadata for a specific model."""
        pass

    @abstractmethod
    def chat(self, messages: List[Dict[str, str]], **kwargs) -> str:
        """Chat completion with a list of {role, content} messages."""
        pass

    @abstractmethod
    def embeddings(self, text: str) -> List[float]:
        """Return embedding vector for text."""
        pass

    @abstractmethod
    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Convert to LangChain-compatible model for LangGraph integration."""
        pass
```

**Step-by-Step: Adding a New LLM Provider**

1. **Create the provider module** at `modules/providers/{provider_name}.py`:

```python
# modules/providers/newprovider.py
from typing import List, Dict, Any, Optional
from modules.providers.base import BaseLLMClient

class Client(BaseLLMClient):
    """NewProvider LLM client."""

    def __init__(
        self,
        api_key: str,
        endpoint: str = "https://api.newprovider.com/v1",
        chat_model: str = None,
        embedding_model: str = None,
        **kwargs
    ):
        self.api_key = api_key
        self.endpoint = endpoint
        self.chat_model = chat_model
        self.embedding_model = embedding_model
        self.custom_config = kwargs

        # Initialize SDK client
        self._client = NewProviderSDK(api_key=api_key, base_url=endpoint)

    def list_models(self) -> List[Dict[str, Any]]:
        """List available models with capability detection."""
        response = self._client.models.list()
        models = []

        for model in response.data:
            capabilities = self._detect_capabilities(model)
            models.append({
                "name": model.id,
                "display_name": model.display_name,
                "capabilities": capabilities,
                "context_window": model.context_length,
                "pricing": {
                    "input_per_1k": model.pricing.input,
                    "output_per_1k": model.pricing.output
                }
            })

        return models

    def chat(self, messages: List[Dict[str, str]], **kwargs) -> str:
        """Execute chat completion."""
        response = self._client.chat.completions.create(
            model=self.chat_model,
            messages=messages,
            **kwargs
        )
        return response.choices[0].message.content

    def embeddings(self, text: str) -> List[float]:
        """Generate embeddings."""
        response = self._client.embeddings.create(
            model=self.embedding_model,
            input=text
        )
        return response.data[0].embedding

    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Convert to LangChain model for LangGraph."""
        from langchain_community.chat_models import ChatLiteLLM

        return ChatLiteLLM(
            model=f"newprovider/{self.chat_model}",
            api_key=self.api_key,
            **kwargs
        )
```

2. **Register in the factory** at `modules/providers/factory.py`:

```python
# Add to get_llm_client() function
elif provider == "newprovider":
    from modules.providers.newprovider import Client as NewProviderClient
    return NewProviderClient(
        api_key=api_key,
        endpoint=endpoint or "https://api.newprovider.com/v1",
        chat_model=chat_model,
        embedding_model=embedding_model,
        **custom_config
    )
```

3. **Add provider configuration** to `imports/packages/platform/system/provider_configs.yaml`:

```yaml
providers:
  newprovider:
    display_name: "New Provider"
    provider_type: "llm"
    supports_streaming: true
    supports_function_calling: true
    requires_api_key: true

    default_models:
      chat: "newprovider-chat-v1"
      embedding: "newprovider-embed-v1"

    capabilities:
      - text_generation
      - embeddings
      - function_calling
```

4. **Add API key handling** - Users add keys via:
   - Settings UI: `/ecosystem/{slug}/settings/providers`
   - API: `POST /api/ecosystems/{id}/api-keys`
   - YAML seeding: `config/api_keys.yaml`

### 1.2 Vector Providers

Vector providers handle document embedding storage and similarity search.

**Base Class**: `modules/providers/vector/base.py` → `BaseVectorProvider`

**Required Methods**:
```python
class BaseVectorProvider(ABC):
    """Base class for vector DB providers."""

    @abstractmethod
    def create_collection(self, collection_name: str, embedding_dimension: int,
                         distance_metric: str = "cosine") -> bool:
        """Create a new collection."""
        pass

    @abstractmethod
    def delete_collection(self, collection_name: str) -> bool:
        """Delete a collection."""
        pass

    @abstractmethod
    def add_documents(self, collection_name: str, documents: List[Dict],
                     embeddings: List[List[float]]) -> bool:
        """Add documents with embeddings to collection."""
        pass

    @abstractmethod
    def search(self, collection_name: str, query_embedding: List[float],
              top_k: int = 10, filters: Dict = None) -> List[Dict]:
        """Search for similar documents."""
        pass

    @abstractmethod
    def delete_documents(self, collection_name: str, document_ids: List[str]) -> bool:
        """Delete documents by ID."""
        pass
```

**Step-by-Step: Adding a New Vector Provider**

1. **Create provider** at `modules/providers/vector/{provider}.py`:

```python
# modules/providers/vector/newvector.py
from modules.providers.vector.base import BaseVectorProvider

class NewVectorProvider(BaseVectorProvider):
    """NewVector database provider."""

    def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
        super().__init__(ecosystem_id, connection_config)
        self._initialize_client()

    def _initialize_client(self):
        """Initialize the vector DB client."""
        self.client = NewVectorClient(
            host=self.connection_config.get("host", "localhost"),
            port=self.connection_config.get("port", 6333),
            api_key=self.connection_config.get("api_key")
        )

    def create_collection(self, collection_name: str, embedding_dimension: int,
                         distance_metric: str = "cosine") -> bool:
        # Namespace by ecosystem for multi-tenancy
        namespaced_name = f"eco_{self.ecosystem_id}_{collection_name}"

        self.client.create_collection(
            name=namespaced_name,
            vectors_config={
                "size": embedding_dimension,
                "distance": distance_metric.upper()
            }
        )
        return True
```

2. **Register in factory** at `modules/providers/vector_factory.py`:

```python
@staticmethod
def get_provider(provider_name: str, ecosystem_id: int,
                connection_config: Dict[str, Any]) -> BaseVectorProvider:

    if provider_name == "newvector":
        from modules.providers.vector.newvector import NewVectorProvider
        return NewVectorProvider(ecosystem_id, connection_config)
    # ... existing providers
```

3. **Add to available providers**:

```python
@staticmethod
def get_available_providers() -> Dict[str, Dict[str, Any]]:
    return {
        # ... existing
        "newvector": {
            "name": "newvector",
            "display_name": "NewVector DB",
            "type": "cloud",  # or "local"
            "features": ["filtering", "hybrid_search"],
            "status": "implemented"
        }
    }
```

### 1.3 Storage Providers

Storage providers handle file uploads and retrieval.

**Base Class**: `modules/storage/base.py` → `BaseStorageProvider`

**Location**: `modules/storage/{provider}.py`

**Key Methods**: `upload_file()`, `download_file()`, `delete_file()`, `get_url()`, `list_files()`

The pattern is identical to vector providers - extend base class, implement methods, register in factory.

### 1.4 Search Providers

Search providers enable web search and content extraction.

**Base Class**: `modules/providers/search/base.py` → `BaseSearchProvider`

```python
class BaseSearchProvider(ABC):
    """Abstract base for search providers."""

    @abstractmethod
    def search(self, query: str, max_results: int = 10, **kwargs) -> SearchResponse:
        """Perform web search."""
        pass

    @abstractmethod
    def extract_content(self, url: str, **kwargs) -> ExtractionResult:
        """Extract content from URL."""
        pass
```

### 1.5 Secrets Providers

Secrets providers handle secure credential storage.

**Base Class**: `modules/providers/secrets/base.py` → `BaseSecretsProvider`

**Cascading Resolution**:
1. Ecosystem-specific secrets config
2. Admin ecosystem config (cascade)
3. System default (DatabaseSecretsProvider)

---
