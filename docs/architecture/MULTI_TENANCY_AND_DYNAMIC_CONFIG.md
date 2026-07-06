# Multi-Tenancy and Dynamic Configuration in LaborForge

## Overview

LaborForge is a **multi-tenant application** where **ecosystems** serve as tenant boundaries. Every feature must respect tenant isolation and use dynamic, per-ecosystem configuration instead of hardcoded values.

## Core Principles

### 1. Multi-Tenancy via Ecosystems

**Ecosystems** are the primary tenant isolation mechanism:
- Each ecosystem has its own agents, tools, models, providers, and settings
- Data MUST NOT leak across ecosystem boundaries
- All database queries MUST include `ecosystem_id` filters
- All services MUST be initialized with an `ecosystem_id`

```python
# ✅ CORRECT: Ecosystem-scoped query
tools = db.query(Tool).filter(
    Tool.ecosystem_id == ecosystem_id
).all()

# ❌ WRONG: No ecosystem filter - data leakage!
tools = db.query(Tool).all()
```

### 2. Dynamic Configuration

**NEVER hardcode** provider names, model names, API endpoints, or configuration values:

```python
# ❌ WRONG: Hardcoded model
embedding_model = "openai:text-embedding-3-small"

# ✅ CORRECT: Dynamic from ecosystem settings
def _get_embedding_model(self, ecosystem_id: int) -> str:
    config = self.config_manager.get_all_settings_for_ecosystem(ecosystem_id)
    if config and 'model_config' in config:
        embedding_config = config['model_config'].get('embedding', {})
        if embedding_config.get('provider') and embedding_config.get('model'):
            return f"{embedding_config['provider']}:{embedding_config['model']}"
    
    # Fallback to ecosystem's default
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    return ecosystem.default_embedding_model
```

### 3. Configuration Cascade

Configuration follows a hierarchical cascade:

```
System Ecosystem (id=1)
    ↓ (inherits defaults)
Tenant Ecosystem (id=N)
    ↓ (can override)
Agent Configuration
    ↓ (can override)
Invocation Parameters
    ↓ (highest priority)
```

## Implementation Patterns

### Pattern 1: Service Initialization

All services that touch tenant data must take `ecosystem_id`:

```python
class MyService:
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
        # Load ecosystem-specific config
        self.config = self._load_config()
    
    def _load_config(self) -> Dict[str, Any]:
        """Load configuration dynamically from ecosystem settings."""
        return self.config_manager.get_all_settings_for_ecosystem(
            self.ecosystem_id
        )
```

### Pattern 2: Database Queries

Always filter by `ecosystem_id`:

```python
def get_tools_for_ecosystem(db: Session, ecosystem_id: int) -> List[Tool]:
    """Get tools scoped to ecosystem - TENANT SAFE."""
    return db.query(Tool).filter(
        Tool.ecosystem_id == ecosystem_id
    ).all()

def get_mcp_tools_for_ecosystem(db: Session, ecosystem_id: int) -> List[MCPDiscoveredTool]:
    """Get MCP tools scoped to ecosystem via server instances."""
    return db.query(MCPDiscoveredTool).join(
        MCPServerInstance
    ).filter(
        MCPServerInstance.ecosystem_id == ecosystem_id
    ).all()
```

### Pattern 3: Cross-Ecosystem Validation

When accepting `ecosystem_id` as a parameter, validate it matches the service's context:

```python
def process_tool(self, tool_id: int, ecosystem_id: int):
    """Process a tool - validates tenant isolation."""
    if ecosystem_id != self.ecosystem_id:
        raise ValueError(
            f"Tenant isolation violation: tool ecosystem {ecosystem_id} "
            f"!= service ecosystem {self.ecosystem_id}"
        )
    
    # Safe to proceed
    tool = db.query(Tool).filter(
        Tool.id == tool_id,
        Tool.ecosystem_id == ecosystem_id  # Double-check in DB query too
    ).first()
```

### Pattern 4: Configuration Retrieval

Use `CascadingConfigManager` for all configuration access:

```python
from modules.cascading_config import CascadingConfigManager

config_manager = CascadingConfigManager()

# Get ecosystem-level settings
ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)

# Get specific provider config
provider_config = config_manager.get_provider_config(ecosystem_id, provider_name)

# Get vector-related settings
embedding_model = config_manager.get_vector_setting(
    ecosystem_id, 
    'default_embedding_model',
    'openai:text-embedding-3-small'  # fallback only
)
```

### Pattern 5: Model and Provider Selection

Never hardcode - always use ecosystem configuration:

```python
# ❌ WRONG
llm = ChatOpenAI(model="gpt-4")

# ✅ CORRECT
from modules.providers.factory import get_llm_client

# Get provider dynamically from ecosystem settings
config = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
provider = config.get('llm_provider', 'openai')  # Has default fallback
model_config = config.get('model_config', {}).get('chat', {})

llm = get_llm_client(provider, config, ecosystem_id=ecosystem_id)
```

## Semantic Tool Selection: Multi-Tenancy Checklist

For the semantic tool selection feature, ensure:

### Database Schema
- [x] `tools.description_embedding` - embeddings stored per tool
- [x] `tools.ecosystem_id` - existing FK for tenant isolation
- [x] `mcp_discovered_tools.description_embedding` - embeddings for MCP tools
- [x] `mcp_server_instances.ecosystem_id` - MCP tools inherit ecosystem from server

### ToolEmbeddingService
- [x] Takes `ecosystem_id` in `__init__`
- [x] Gets embedding model dynamically from ecosystem config
- [x] Validates `ecosystem_id` matches on all operations
- [x] Filters queries by ecosystem when updating stale embeddings
- [x] Uses `CascadingConfigManager` for configuration

### SemanticToolRetriever
- [x] Takes `ecosystem_id` in `__init__`
- [x] All vector searches include `ecosystem_id` filter
- [x] Validates available tools belong to correct ecosystem
- [x] Uses ecosystem-specific embedding model for query embedding
- [x] Logs ecosystem context in all operations

### UnifiedAgent Integration
- [x] Agent already has `ecosystem_id` via `self.agent.ecosystem_id`
- [x] Passes `ecosystem_id` to `ToolEmbeddingService` and `SemanticToolRetriever`
- [x] Gets semantic configuration from ecosystem settings
- [x] Respects ecosystem-level enable/disable flags

### API Endpoints
- [x] Extract `ecosystem_id` from authenticated user's context
- [x] Never accept `ecosystem_id` as user input (security risk)
- [x] Filter all responses by user's ecosystem access
- [x] Use middleware to enforce ecosystem boundaries

## Common Anti-Patterns to Avoid

### ❌ Hardcoded Models
```python
# BAD
embeddings = OpenAIEmbeddings(model="text-embedding-3-small")
```

### ❌ No Ecosystem Filter
```python
# BAD - Returns tools from ALL ecosystems
tools = db.query(Tool).all()
```

### ❌ Hardcoded Provider Logic
```python
# BAD
if provider == "openai":
    return OpenAIClient()
elif provider == "anthropic":
    return AnthropicClient()
```

### ❌ Static Configuration
```python
# BAD
EMBEDDING_MODEL = "openai:text-embedding-3-small"
```

### ❌ Cross-Ecosystem Operations
```python
# BAD - Agent from ecosystem 1 accessing ecosystem 2's tools
agent_eco1 = Agent(ecosystem_id=1)
tools_eco2 = get_tools(ecosystem_id=2)  # SECURITY VIOLATION
```

## Testing Multi-Tenancy

### Unit Tests
```python
def test_tool_embedding_respects_ecosystem():
    """Ensure embeddings are scoped to ecosystem."""
    service_eco1 = ToolEmbeddingService(ecosystem_id=1)
    service_eco2 = ToolEmbeddingService(ecosystem_id=2)
    
    # Create tool in ecosystem 1
    tool_eco1 = create_tool(ecosystem_id=1)
    
    # Service from ecosystem 2 should reject it
    with pytest.raises(ValueError, match="Tenant isolation violation"):
        await service_eco2.embed_tool(
            tool_id=tool_eco1.id,
            tool_description="test",
            ecosystem_id=1  # Mismatch!
        )
```

### Integration Tests
```python
def test_semantic_retrieval_no_cross_ecosystem_leakage():
    """Ensure semantic search never returns tools from other ecosystems."""
    # Create tools in ecosystem 1
    tools_eco1 = [create_tool(ecosystem_id=1, name=f"eco1_tool_{i}") for i in range(5)]
    
    # Create tools in ecosystem 2
    tools_eco2 = [create_tool(ecosystem_id=2, name=f"eco2_tool_{i}") for i in range(5)]
    
    # Search from ecosystem 1
    retriever_eco1 = SemanticToolRetriever(db, ecosystem_id=1)
    results = await retriever_eco1.retrieve_tools("test query", limit=100)
    
    # Assert NO ecosystem 2 tools are returned
    result_eco_ids = [db.query(Tool).filter(Tool.id == rid).first().ecosystem_id for rid in results]
    assert all(eco_id == 1 for eco_id in result_eco_ids), "Cross-ecosystem leakage detected!"
```

## Configuration Examples

### Ecosystem Settings (JSON in `ecosystems.settings`)

```json
{
  "model_config": {
    "chat": {
      "provider": "openai",
      "model": "gpt-4o-mini"
    },
    "embedding": {
      "provider": "openai",
      "model": "text-embedding-3-small"
    },
    "reasoning": {
      "provider": "anthropic",
      "model": "claude-3-5-sonnet-20241022"
    }
  },
  "semantic_tool_selection": {
    "enabled": true,
    "threshold": 50,
    "max_retrieved": 15,
    "similarity_threshold": 0.7,
    "fallback_on_error": true
  },
  "provider_configs": {
    "openai": {
      "api_key": "from_vault",
      "base_url": null,
      "timeout": 30
    },
    "anthropic": {
      "api_key": "from_vault",
      "timeout": 60
    }
  }
}
```

### Agent Settings (JSON in `agents.settings`)

```json
{
  "tool_selection_mode": "hybrid",
  "max_tools": 20,
  "semantic_config": {
    "max_retrieved_tools": 12,
    "similarity_threshold": 0.75
  },
  "tool_preferences": {
    "required_tools": ["admin_tool_1", "memory_search"],
    "excluded_tools": ["web_search_brave", "web_search_google"],
    "max_tools": 15
  }
}
```

## Migration Notes

When adding new features:

1. **Check existing patterns**: Look at `ContentVectorService`, `RAGTaskService`, etc.
2. **Use `ecosystem_id` everywhere**: All services, all queries
3. **Use `CascadingConfigManager`**: For all configuration access
4. **No hardcoded values**: Models, providers, endpoints - all dynamic
5. **Test tenant isolation**: Unit tests must validate cross-ecosystem protection

## References

- Existing multi-tenant services: `modules/services/content_vector_service.py`
- Configuration system: `modules/cascading_config.py`
- Provider factory: `modules/providers/factory.py`
- Ecosystem model: `modules/models.py` (Ecosystem class)

## Summary

**Multi-tenancy** and **dynamic configuration** are NOT optional - they are CORE to LaborForge's architecture. Every new feature must:

1. ✅ Accept `ecosystem_id` parameter
2. ✅ Filter all DB queries by `ecosystem_id`
3. ✅ Use `CascadingConfigManager` for configuration
4. ✅ Never hardcode models, providers, or settings
5. ✅ Validate tenant boundaries in cross-ecosystem operations
6. ✅ Test for tenant isolation

Failure to follow these patterns creates **security vulnerabilities** and **breaks the multi-tenant architecture**.



