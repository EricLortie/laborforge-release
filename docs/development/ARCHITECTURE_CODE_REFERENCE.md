# LaborForge Architecture Code Reference

## Overview

This document provides a technical reference for the code modules involved in LaborForge's architecture refactoring. It explains the current implementation, key classes, and how the modules interconnect to support the multi-tenant ecosystem architecture.

## Core Architecture Modules

### 1. Configuration Management

#### `modules/cascading_config.py`
**Purpose**: Manages hierarchical configuration inheritance across ecosystems

**Key Classes**:
- `CascadingConfigManager`: Main configuration manager with cascading fallback logic

**Core Methods**:
```python
def get_provider_config(self, ecosystem_id: int, provider_name: str) -> Dict[str, Any]:
    """Get provider configuration with cascading fallback."""
    # 1. Check ecosystem-specific provider config
    # 2. Check system ecosystem (id=1) for default
    # 3. Fail fast - no hardcoded fallbacks

def get_tool_config(self, ecosystem_id: int, tool_name: str) -> Dict[str, Any]:
    """Get tool configuration with cascading fallback."""
    # Returns tool settings, API keys, usage limits, custom prompts

def get_api_key(self, ecosystem_id: int, provider: str) -> Optional[str]:
    """Get API key for a provider with cascading fallback."""
```

**Configuration Hierarchy**:
1. Ecosystem-specific overrides (ecosystem_tool_configs, ecosystem_api_keys)
2. Ecosystem defaults (ecosystems.system_prompt, ecosystems.ecosystem_prompt, ecosystems.settings)
3. System defaults (ecosystem_id=1)
4. Fail fast - no hardcoded defaults

**Usage Example**:
```python
config_manager = CascadingConfigManager()
ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
provider_config = config_manager.get_provider_config(ecosystem_id, "gemini")
```

### 2. LLM Provider System

#### `modules/providers/factory.py`
**Purpose**: Factory for creating LLM clients with ecosystem-specific configuration

**Key Function**:
```python
def get_llm_client(provider: str, cfg: Dict[str, Any], ecosystem_id: int = 1) -> BaseLLMClient:
    """Dynamically create LLM client using ecosystem API keys and provider registry."""
    
    # Get API key from ecosystem
    api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
    
    # Get custom configuration from ecosystem
    custom_endpoint = api_key_record.custom_endpoint
    custom_config = api_key_record.custom_config
    
    # Create client based on provider (currently hardcoded - needs refactoring)
    if provider == "openai":
        return OpenAIClient(api_key=api_key, endpoint=endpoint, ...)
    elif provider == "gemini":
        return GeminiClient(api_key=api_key)
    # ... other providers
```

**Current Issues**:
- Hardcoded provider creation logic
- Provider-specific import statements
- No dynamic provider discovery

#### `modules/providers/base.py`
**Purpose**: Abstract base class for all LLM clients

**Key Interface**:
```python
class BaseLLMClient(ABC):
    @abstractmethod
    def list_models(self) -> List[Dict[str, Any]]: ...
    
    @abstractmethod
    def chat(self, messages: List[Dict[str, str]]) -> str: ...
    
    @abstractmethod
    def embeddings(self, text: str) -> List[float]: ...
```

**Current State**: Basic interface without LangGraph compatibility

#### `modules/providers/registry.py`
**Purpose**: Registry of available LLM providers with metadata

**Key Methods**:
```python
def get_provider_config(self, provider_name: str) -> Optional[ProviderConfig]:
    """Get provider configuration from registry."""

def get_provider_capabilities(self, provider_name: str) -> Dict[str, Any]:
    """Get provider capabilities."""
```

**Current State**: Static provider registry, needs extension for dynamic LangChain integration

### 3. Vector Database System

#### `modules/providers/vector_factory.py`
**Purpose**: Factory for creating vector database provider instances

**Key Classes**:
```python
class VectorProviderFactory:
    @staticmethod
    def get_provider(provider_name: str, ecosystem_id: int, connection_config: Dict[str, Any]) -> BaseVectorProvider:
        """Get a vector provider instance."""
        
        if provider_name == "chroma":
            return ChromaProvider(ecosystem_id, connection_config)
        elif provider_name == "qdrant":
            return QdrantProvider(ecosystem_id, connection_config)
        elif provider_name == "pgvector":
            return PGVectorProvider(ecosystem_id, connection_config)
```

**Supported Providers**:
- ChromaDB: Local storage, simple setup
- Qdrant: High-performance with advanced filtering
- PGVector: PostgreSQL with ACID compliance

#### `modules/providers/vector/base.py`
**Purpose**: Abstract base class for vector database providers

**Key Interface**:
```python
class BaseVectorProvider(ABC):
    def __init__(self, ecosystem_id: int, connection_config: Dict[str, Any]):
        self.ecosystem_id = ecosystem_id
        self.connection_config = connection_config
    
    @abstractmethod
    def create_collection(self, collection_name: str, embedding_dimension: int) -> bool: ...
    
    @abstractmethod
    def search(self, collection_name: str, query: str, top_k: int = 5) -> List[Dict[str, Any]]: ...
    
    @abstractmethod
    def add_documents(self, collection_name: str, documents: List[Dict[str, Any]]) -> List[str]: ...
```

**Ecosystem Integration**:
- Each provider instance is ecosystem-scoped
- Connection configuration stored per ecosystem
- Embedding models configured at ecosystem level

### 4. Tool Management System

#### `modules/tool_registry_manager.py`
**Purpose**: Manages tool registry with ecosystem inheritance and LangChain integration

**Key Classes**:
```python
class EnhancedToolRegistryManager:
    def get_ecosystem_tools(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Get all tools available for an ecosystem with their configuration."""
        
        # Get ecosystem tool configurations
        ecosystem_configs = self.db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == ecosystem_id
        ).all()
        
        # Merge ecosystem configuration with tool definition
        for config in ecosystem_configs:
            tool_data = tool_def.copy()
            tool_data.update({
                'is_enabled': config.is_enabled,
                'api_key': config.api_key,
                'when_to_use_prompt': config.when_to_use_prompt,
                'how_to_use_prompt': config.how_to_use_prompt,
                'system_prompt_addition': config.system_prompt_addition
            })
```

**Current Issues**:
- Returns dictionaries instead of BaseTool instances
- No LangGraph compatibility
- Complex tool wrapping logic

#### `modules/langchain_tools.py`
**Purpose**: LangChain tool wrappers and ecosystem-aware tool loading

**Key Functions**:
```python
def get_tools_by_names(tool_names: list, ecosystem_id: int = 1) -> list:
    """Get tool instances by their names with alias normalization and de-dup."""
    
    # Define EcosystemAwareTool class at function level
    class EcosystemAwareTool:
        """Wrapper that injects ecosystem_id into tool calls while preserving all original attributes."""
        
        def __init__(self, original_tool, ecosystem_id: int):
            self._original_tool = original_tool
            self._ecosystem_id = ecosystem_id
            
            # Copy all attributes from the original tool
            for attr in dir(original_tool):
                if not attr.startswith('_') and not hasattr(self, attr):
                    setattr(self, attr, getattr(original_tool, attr))
```

**Current Issues**:
- `EcosystemAwareTool` doesn't inherit from `BaseTool`
- Complex attribute copying logic
- May cause `__qualname__` errors with ToolNode

### 5. Agent System

#### `modules/agent_engine.py`
**Purpose**: Basic agent execution engine (legacy)

**Key Function**:
```python
def execute_task(task: dict) -> str:
    """Execute a task using the existing provider factory."""
    
    # Get configuration from database
    config_manager = CascadingConfigManager()
    system_settings = config_manager.get_all_settings_for_ecosystem(1)
    
    # Get provider configuration
    provider_config = config_manager.get_provider_config(1, prov)
    
    # Create client using existing factory
    client = get_llm_client(prov, cfg)
    
    # Execute task
    content = client.chat(messages)
    vector = client.embeddings(content)
```

**Current State**: Basic task execution, needs integration with new agent architecture

#### `modules/langgraph/core/agent.py`
**Purpose**: LangGraph-based agent implementation

**Key Classes**:
```python
class LangGraphAgent:
    def __init__(self, agent_config: Dict[str, Any], tools: List[BaseTool] = None, db_session=None):
        self.agent_config = agent_config
        self.tools = tools or self._get_tools(agent_config.get("tools", []))
        self.ecosystem_id = agent_config.get("ecosystem_id", 1)
        
        # Initialize components
        self.tools = self._get_tools(agent_config.get("tools", []))
        self.llm = self._get_llm(agent_config)
        self.graph = self._create_graph()
    
    def _get_tools(self, tool_names: List[str]) -> List[Any]:
        """Get tools using the existing working tool system."""
        from modules.langchain_tools import get_tools_by_names
        tools = get_tools_by_names(tool_names, self.ecosystem_id)
        
        # Convert to LangGraph-compatible format
        langgraph_tools = []
        for tool in tools:
            langgraph_tool = self._create_langgraph_compatible_tool(tool, self.ecosystem_id)
            langgraph_tools.append(langgraph_tool)
        
        return langgraph_tools
```

**Current Issues**:
- Complex tool compatibility layer
- Custom tool wrapping instead of proper BaseTool inheritance
- Memory management complexity

#### `modules/langgraph/core/agent_factory.py`
**Purpose**: Factory for creating different types of agents

**Key Classes**:
```python
class AgentFactory:
    @staticmethod
    def create_agent(agent_config: Dict[str, Any], tools: List[BaseTool] = None, db_session=None):
        """Create an agent based on configuration."""
        provider = agent_config.get("provider", "gemini")
        
        # For Gemini, use the new direct agent to avoid LangChain issues
        if provider == "gemini":
            from modules.langgraph.core.agent_direct import DirectGeminiAgent
            return DirectGeminiAgent(agent_config, tools)
        
        # For all other providers, use the existing LangGraph agent
        else:
            from modules.langgraph.core.agent import LangGraphAgent
            return LangGraphAgent(agent_config, tools, db_session)
```

**Current Issues**:
- Hardcoded provider logic
- Different agent types for different providers
- No unified interface

### 6. Database Models

#### `modules/models.py`
**Purpose**: SQLAlchemy models for the multi-tenant architecture

**Key Models**:

**Ecosystem**:
```python
class Ecosystem(Base):
    __tablename__ = "ecosystems"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False)
    system_prompt = Column(Text, nullable=True)  # Global system prompt
    ecosystem_prompt = Column(Text, nullable=True)  # Ecosystem-specific prompt
    settings = Column(JSON, default={}, nullable=True)  # Ecosystem-specific settings
    
    # Vector processing defaults
    default_embedding_model = Column(String(100), nullable=True)
    default_chunk_size = Column(Integer, default=1000)
    default_chunk_overlap = Column(Integer, default=200)
    default_vector_collection = Column(String(100), default='default')
```

**EcosystemToolConfig**:
```python
class EcosystemToolConfig(Base):
    __tablename__ = "ecosystem_tool_configs"
    
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    tool_name = Column(String, nullable=False)
    is_enabled = Column(Boolean, default=True)
    api_key = Column(String, nullable=True)
    config_data = Column(JSON, nullable=True)
    usage_limits = Column(JSON, nullable=True)
    when_to_use_prompt = Column(Text, nullable=True)
    how_to_use_prompt = Column(Text, nullable=True)
    system_prompt_addition = Column(Text, nullable=True)
```

**EcosystemAPIKey**:
```python
class EcosystemAPIKey(Base):
    __tablename__ = "ecosystem_api_keys"
    
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"), nullable=False)
    provider = Column(String, nullable=False)
    api_key = Column(String, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    custom_endpoint = Column(String, nullable=True)
    custom_config = Column(JSON, default={}, nullable=True)
```

### 7. API Layer

#### `modules/api/conversations.py`
**Purpose**: FastAPI endpoints for conversation management

**Key Endpoints**:
```python
@router.post("/{conversation_id}/messages", response_model=MessageResponseDTO)
async def add_message(
    conversation_id: int,
    message: MessageCreateDTO,
    db: Session = Depends(get_db),
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    user: User = Depends(current_active_user),
):
    """Add a message to a conversation and generate agent response."""
    
    # Get conversation and verify ecosystem access
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id, 
        Conversation.ecosystem_id == ecosystem_id
    ).first()
    
    # Generate agent response using existing system
    agent_response = await _generate_agent_response(conversation, agent, user_message, db)
```

**Current State**: Uses existing agent system, needs integration with new unified architecture

#### `modules/api/settings.py`
**Purpose**: API endpoints for ecosystem configuration management

**Key Endpoints**:
```python
@router.get("/ecosystem/{ecosystem_id}/settings")
async def get_ecosystem_settings(
    ecosystem_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(current_active_user)
):
    """Get ecosystem settings with cascading inheritance."""
    
    # Get ecosystem settings using cascading config
    config_manager = CascadingConfigManager()
    settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
    
    return {"ecosystem_id": ecosystem_id, "settings": settings}
```

## Module Interconnections

### Configuration Flow
```
User Request → API Layer → CascadingConfigManager → Database Models
                                    ↓
                            Provider Factory → LLM Client
                                    ↓
                            Agent Factory → Agent Instance
                                    ↓
                            Tool Factory → Tool Instances
```

### Ecosystem Inheritance Flow
```
Ecosystem N Settings → Check for override
        ↓
Ecosystem 1 (Admin) → Check for system default
        ↓
Fail Fast → No hardcoded fallbacks
```

### Tool Loading Flow
```
Agent Request → Tool Factory → Ecosystem Tool Config → BaseTool Instance
                                    ↓
                            LangGraph ToolNode → Tool Execution
```

## Current Architecture Strengths

1. **Sophisticated Configuration Management**: Cascading configuration system provides flexible inheritance
2. **Multi-Tenant Isolation**: Proper separation between ecosystems with inheritance
3. **Dynamic Provider System**: Factory pattern for LLM client creation
4. **Vector Provider Architecture**: Sophisticated base classes for vector operations
5. **Ecosystem-Level Customization**: All settings configurable per ecosystem

## Current Architecture Issues

1. **Tool Compatibility**: `EcosystemAwareTool` doesn't inherit from `BaseTool`
2. **Provider Hardcoding**: Factory contains hardcoded provider logic
3. **Agent Fragmentation**: Different agent types for different providers
4. **Tool Wrapper Complexity**: Multiple layers of tool wrapping
5. **LangGraph Integration**: Current implementation may cause compatibility issues

## Refactoring Impact

### Modules Requiring Changes
1. **`modules/providers/base.py`**: Extend interface for LangGraph compatibility
2. **`modules/providers/factory.py`**: Remove hardcoded provider logic
3. **`modules/tool_registry_manager.py`**: Return BaseTool instances
4. **`modules/langchain_tools.py`**: Replace wrapper with proper inheritance
5. **`modules/langgraph/core/agent.py`**: Simplify tool integration
6. **`modules/agents/factory.py`**: Unify agent creation

### Modules Requiring No Changes
1. **`modules/cascading_config.py`**: Already well-designed
2. **`modules/models.py`**: Database models are correct
3. **`modules/providers/vector/*`**: Vector system is well-architected
4. **`modules/api/*`**: API layer just needs integration updates

## Integration Points

### 1. Provider Integration
```python
# Current: Hardcoded in factory
if provider == "openai":
    return OpenAIClient(...)

# Target: Dynamic provider creation
provider_class = self._get_provider_class(provider)
return provider_class(ecosystem_config)
```

### 2. Tool Integration
```python
# Current: Complex wrapper
tool = EcosystemAwareTool(original_tool, ecosystem_id)

# Target: Proper inheritance
tool = EcosystemTool(original_tool, ecosystem_id)
```

### 3. Agent Integration
```python
# Current: Different agent types
if provider == "gemini":
    return DirectGeminiAgent(...)
else:
    return LangGraphAgent(...)

# Target: Unified agent interface
return UnifiedAgent(agent_config, tools)
```

## Testing Strategy

### Unit Tests
- Test each module's ecosystem configuration handling
- Test provider factory with different ecosystem settings
- Test tool factory with various tool configurations

### Integration Tests
- Test complete agent creation flow
- Test tool loading with ecosystem inheritance
- Test provider integration with ecosystem API keys

### Ecosystem Tests
- Test multi-ecosystem isolation
- Test configuration inheritance from admin ecosystem
- Test tool availability per ecosystem

## Conclusion

The current architecture provides a solid foundation with sophisticated configuration management and multi-tenant capabilities. The refactoring focuses on:

1. **Eliminating hardcoding** by extending existing interfaces
2. **Simplifying tool management** with proper BaseTool inheritance
3. **Unifying agent creation** while preserving ecosystem configuration
4. **Maintaining all existing functionality** while adding LangGraph compatibility

The key insight is that most of the architecture is already correct - we just need to extend it with proper interfaces rather than replacing it with hardcoded alternatives. 