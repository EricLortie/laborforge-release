# LaborForge MVP Architecture Plan (Clean Build)

## Overview

This roadmap outlines the complete rebuild of LaborForge's tool and agent architecture as a **clean, modern MVP** with zero legacy paths, no fallbacks, and no dead code. The system will be **multi-tenant**, **tool-first**, **LangGraph-native**, **observable**, and **easy to extend** while maintaining the sophisticated cascading ecosystem configuration system.

## Core Principles

1. **Zero hardcoding**: All behavior derives from **cascading config** (admin → ecosystem → agent).
2. **LangGraph by default**: Tools are `BaseTool`/`@tool`; workflow is agent → ToolNode → agent with small policy routers.
3. **Tenant isolation everywhere**: Isolation enforced through configuration + `RunnableConfig`.
4. **Freshness-first**: Route time-sensitive queries through search/browse tools before answering.
5. **Observability baked in**: JSON logs + Prometheus metrics + error categories.
6. **Pluginized providers**: Dynamic provider registry + published capabilities per model.
7. **Small, coherent surface**: Only what's needed for MVP; no migration scaffolding.
8. **Security & governance**: Config validation, quotas, redaction, and clear failure modes.

## High-Level Architecture

```
Request → API → Config (CascadingConfigManager) → UnifiedAgentFactory
         → ProviderRegistry (+Capabilities) → ChatModel.bind_tools(tools)
         → LangGraph (Routers + Agent + ToolNode)
         → Tools (BaseTool / @tool; ecosystem-scoped via RunnableConfig)
         → Response Envelope (text + traces + metadata)
         → JSON logging + Prometheus metrics
```

## Current State Analysis

### Existing Architecture Strengths
- **Sophisticated Cascading Configuration**: `CascadingConfigManager` provides hierarchical settings inheritance
- **Dynamic Provider Factory**: `modules/providers/factory.py` handles ecosystem-specific LLM creation
- **Vector Provider System**: Sophisticated base classes and factory pattern for vector operations
- **Ecosystem-Level Configuration**: All settings, API keys, and tool configurations managed at ecosystem level
- **Multi-Tenant Isolation**: Proper separation between ecosystems with inheritance from admin ecosystem

### Current Issues to Eliminate
- **ToolNode Compatibility**: `EcosystemAwareTool` wrapper doesn't properly inherit from `BaseTool`
- **Hardcoded Provider Logic**: Some conversion methods contain provider-specific code
- **Tool Wrapper Complexity**: Multiple layers of tool wrapping create maintenance overhead
- **LangGraph Integration**: Current implementation may cause `__qualname__` errors
- **Legacy Code Paths**: Multiple agent implementations and fallback mechanisms

## Implementation Roadmap

### Milestone 1 — Config & Validation (Days 1–3)

#### 1.1 Implement/Confirm CascadingConfigManager Read Paths
**File**: `modules/cascading_config.py`

- Verify all read paths for provider, tool, and agent configurations
- Ensure ecosystem inheritance works correctly
- Test configuration cascading from admin ecosystem

#### 1.2 Add Pydantic Schema Validation
**File**: `modules/schemas/` (new directory)

```python
from pydantic import BaseModel, Field
from typing import Dict, Any, Optional, List

class ProviderConfig(BaseModel):
    """Provider configuration schema."""
    provider_name: str
    client_class: str
    chat_model: str
    embedding_model: Optional[str] = None
    reasoning_model: Optional[str] = None
    capabilities: Dict[str, Any] = Field(default_factory=dict)
    custom_config: Dict[str, Any] = Field(default_factory=dict)

class ToolConfig(BaseModel):
    """Tool configuration schema."""
    tool_name: str
    is_enabled: bool = True
    usage_limits: Optional[Dict[str, Any]] = None
    ecosystem_specific_config: Dict[str, Any] = Field(default_factory=dict)

class AgentConfig(BaseModel):
    """Agent configuration schema."""
    agent_id: int
    name: str
    provider: Optional[str] = None
    model: Optional[str] = None
    tools: List[str] = Field(default_factory=list)
    temperature: Optional[float] = None
    max_iterations: int = 3
    ecosystem_id: int
```

#### 1.3 Add Config Audit on Startup
**File**: `modules/config_validator.py`

```python
class ConfigValidator:
    """Validates ecosystem configurations on startup."""
    
    def audit_all_ecosystems(self):
        """Audit all ecosystem configurations."""
        config_manager = CascadingConfigManager()
        ecosystems = config_manager.get_all_ecosystems()
        
        for ecosystem in ecosystems:
            try:
                self._audit_ecosystem(ecosystem.id)
            except Exception as e:
                logger.error(f"Ecosystem {ecosystem.id} audit failed: {e}")
    
    def _audit_ecosystem(self, ecosystem_id: int):
        """Audit single ecosystem configuration."""
        # Dry-instantiate providers
        # Dry-instantiate tools
        # Validate cascading configuration
        pass
```

**Exit Criteria**: `GET /ecosystem/{id}/settings` returns validated config; audit passes (no blockers).

### Milestone 2 — Provider Layer (Days 3–6)

#### 2.1 Implement BaseLLMClient Interface
**File**: `modules/providers/base.py`

```python
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from langchain_core.language_models import BaseLanguageModel
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage

class BaseLLMClient(ABC):
    """Abstract base for all LLM clients with LangGraph compatibility."""
    
    @abstractmethod
    def list_models(self) -> List[Dict[str, Any]]:
        """Discover locally‐installed or remote models."""
        ...
    
    @abstractmethod
    def chat(self, messages: List[Dict[str, str]]) -> str:
        """Chat completion with a list of {role, content} messages."""
        ...
    
    @abstractmethod
    def embeddings(self, text: str) -> List[float]:
        """Return embedding vector for `text`."""
        ...
    
    @abstractmethod
    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Convert this client to a LangChain-compatible model."""
        ...
    
    def invoke_langchain(self, messages: List[BaseMessage], **kwargs) -> AIMessage:
        """Invoke the model with LangChain message format."""
        # Convert LangChain messages to provider format
        provider_messages = self._convert_langchain_messages(messages)
        
        # Use existing chat method
        response = self.chat(provider_messages)
        
        # Convert back to LangChain format
        return AIMessage(content=response)
```

#### 2.2 Build ProviderRegistry and CapabilityCatalog
**File**: `modules/providers/registry.py`

```python
class ProviderRegistry:
    """Dynamic provider registry with ecosystem-driven configuration."""
    
    def __init__(self):
        self._providers = {}
        self._capabilities = {}
    
    def register_provider(self, provider_name: str, provider_class: type, capabilities: Dict[str, Any]):
        """Register a provider with its capabilities."""
        self._providers[provider_name] = provider_class
        self._capabilities[provider_name] = capabilities
    
    def create_client(self, provider_name: str, config: Dict[str, Any], ecosystem_id: int) -> BaseLLMClient:
        """Create provider client dynamically."""
        if provider_name not in self._providers:
            raise ValueError(f"Provider {provider_name} not registered")
        
        provider_class = self._providers[provider_name]
        return provider_class(config, ecosystem_id)
    
    def get_capabilities(self, provider_name: str) -> Dict[str, Any]:
        """Get provider capabilities."""
        return self._capabilities.get(provider_name, {})

class CapabilityCatalog:
    """Per-model capability flags."""
    
    def __init__(self):
        self._model_capabilities = {}
    
    def set_model_capabilities(self, model_name: str, capabilities: Dict[str, Any]):
        """Set capabilities for a specific model."""
        self._model_capabilities[model_name] = capabilities
    
    def get_model_capabilities(self, model_name: str) -> Dict[str, Any]:
        """Get capabilities for a specific model."""
        return self._model_capabilities.get(model_name, {})
```

#### 2.3 Implement OpenAI and Gemini Clients
**File**: `modules/providers/openai.py`

```python
from langchain_openai import ChatOpenAI

class Client(BaseLLMClient):
    """OpenAI LLM client with LangGraph compatibility."""
    
    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Convert to LangChain model for LangGraph compatibility."""
        model = kwargs.get("model", "gpt-4")
        temperature = kwargs.get("temperature", 0.7)
        
        return ChatOpenAI(
            model=model,
            temperature=temperature,
            openai_api_key=self.api_key,
            base_url=getattr(self, 'endpoint', None)
        )
```

**File**: `modules/providers/gemini_direct.py`

```python
from langchain_google_genai import ChatGoogleGenerativeAI

class Client(BaseLLMClient):
    """Google Gemini LLM client with LangGraph compatibility."""
    
    def to_langchain_model(self, **kwargs) -> BaseLanguageModel:
        """Convert to LangChain model for LangGraph compatibility."""
        model = kwargs.get("model", "gemini-2.0-flash")
        temperature = kwargs.get("temperature", 0.7)
        
        return ChatGoogleGenerativeAI(
            model=model,
            temperature=temperature,
            google_api_key=self.api_key
        )
```

**Exit Criteria**: `ProviderRegistry.create_client()` returns a client that `to_langchain_model()` binds; capabilities accessible.

### Milestone 3 — Tool Layer (Days 6–9)

#### 3.1 Implement LaborForgeToolFactory
**File**: `modules/tools/base_tool_factory.py`

```python
from langchain_core.tools import BaseTool
from langchain_core.runnables import RunnableConfig
from typing import Dict, Any, List, Optional
from modules.cascading_config import CascadingConfigManager

class LaborForgeToolFactory:
    """Creates BaseTool instances from ecosystem configuration."""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
    
    def create_tool(self, tool_name: str) -> Optional[BaseTool]:
        """Create a BaseTool instance for a specific tool."""
        # Get tool configuration from ecosystem
        tool_config = self.config_manager.get_tool_config(self.ecosystem_id, tool_name)
        if not tool_config or not tool_config.get('is_enabled', False):
            return None
        
        # Create tool based on ecosystem configuration
        if tool_name == "tavily_search_tool":
            return self._create_tavily_tool(tool_config)
        elif tool_name.startswith("vector_"):
            return self._create_vector_tool(tool_name, tool_config)
        elif tool_name == "browser_tool":
            return self._create_browser_tool(tool_config)
        elif tool_name == "wikipedia_tool":
            return self._create_wikipedia_tool(tool_config)
        
        return None
    
    def _create_tavily_tool(self, tool_config: Dict[str, Any]) -> BaseTool:
        """Create Tavily tool with ecosystem configuration."""
        from langchain_core.tools import tool
        
        @tool
        def tavily_search_tool(query: str, cfg: RunnableConfig) -> str:
            """Search the web for current information."""
            tool_ecosystem_id = cfg.configurable.get("ecosystem_id", self.ecosystem_id)
            
            # Get ecosystem-specific API key and configuration
            api_key = self.config_manager.get_api_key(tool_ecosystem_id, "tavily")
            if not api_key:
                return "Error: Tavily API key not configured for this ecosystem"
            
            # Apply usage limits from ecosystem configuration
            usage_limits = tool_config.get("usage_limits", {})
            if usage_limits:
                # Check rate limits, quotas, etc. based on ecosystem settings
                pass
            
            # Call actual Tavily implementation
            from tools.tavily_search import search_web
            return search_web(query, tool_ecosystem_id)
        
        tavily_search_tool.name = "tavily_search_tool"
        return tavily_search_tool
```

#### 3.2 Implement MVP Tool Set
**Tools to implement**:
- `tavily_search_tool` (web search)
- `browser_tool` (restricted GET/HEAD with allowlist)
- `wikipedia_tool`
- `vector_search_documents_tool` (+ minimal vector provider integration)

#### 3.3 Add Tool Metadata and Pydantic Schemas
**File**: `modules/tools/metadata.py`

```python
from pydantic import BaseModel
from typing import Dict, Any, List

class ToolMetadata(BaseModel):
    """Tool metadata for configuration and discovery."""
    name: str
    version: str
    description: str
    args_schema: Dict[str, Any]
    when_to_use_prompt: str
    how_to_use_prompt: str
    parallel_safe: bool = False
    ecosystem_required: bool = True
    usage_limits: Optional[Dict[str, Any]] = None
```

**Exit Criteria**: ToolNode accepts the returned tools without adaptation; sample invocations pass.

### Milestone 4 — Agent Graph (Days 9–12)

#### 4.1 Implement UnifiedAgentFactory
**File**: `modules/agents/factory.py`

```python
class UnifiedAgentFactory:
    """Factory that creates agents from ecosystem + agent config."""
    
    @staticmethod
    def create_agent(agent_config: Dict[str, Any], db_session=None):
        """Create agent using existing provider factory and ecosystem configuration."""
        ecosystem_id = agent_config.get("ecosystem_id", 1)
        
        # Get ecosystem configuration using existing cascading system
        config_manager = CascadingConfigManager()
        ecosystem_settings = config_manager.get_all_settings_for_ecosystem(ecosystem_id)
        
        if "error" in ecosystem_settings:
            raise RuntimeError(f"Configuration error: {ecosystem_settings['error']}")
        
        # Get provider configuration from ecosystem
        provider = agent_config.get("provider")
        if not provider:
            provider = ecosystem_settings.get("llm_provider")
            if not provider:
                raise RuntimeError(f"No LLM provider configured for ecosystem {ecosystem_id}")
        
        # Get model configuration from ecosystem
        model = agent_config.get("model")
        if not model:
            default_models = ecosystem_settings.get("default_models", {})
            model = default_models.get("text_generation")
            if not model:
                raise RuntimeError(f"No default text generation model configured for ecosystem {ecosystem_id}")
        
        # Create tools using the new tool factory
        tool_factory = LaborForgeToolFactory(ecosystem_id)
        agent_tool_names = agent_config.get("tools", [])
        
        if agent_tool_names:
            agent_tools = []
            for tool_name in agent_tool_names:
                tool = tool_factory.create_tool(tool_name)
                if tool:
                    agent_tools.append(tool)
        else:
            # Get all available tools from ecosystem configuration
            from modules.tool_registry_manager import EnhancedToolRegistryManager
            tool_registry = EnhancedToolRegistryManager(db_session)
            available_tools = tool_registry.get_ecosystem_tools_as_basetools(ecosystem_id)
            agent_tools = available_tools
        
        # Create unified agent with ecosystem context
        return UnifiedAgent({
            **agent_config,
            "provider": provider,
            "model": model,
            "tools": agent_tools,
            "ecosystem_id": ecosystem_id
        })
```

#### 4.2 Implement UnifiedAgent with LangGraph
**File**: `modules/agents/unified_agent.py`

```python
from langchain_core.language_models import BaseLanguageModel
from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
from typing import TypedDict, Annotated
from langchain_core.messages import AnyMessage
from langchain_core.runnables.graph import add_messages

class AgentState(TypedDict):
    """State for the agent graph."""
    messages: Annotated[list[AnyMessage], add_messages]
    ecosystem_id: int
    iteration_count: int
    max_iterations: int

class UnifiedAgent:
    """Unified agent that builds LangGraph with ecosystem context."""
    
    def __init__(self, agent_config: Dict[str, Any]):
        self.agent_config = agent_config
        self.ecosystem_id = agent_config.get("ecosystem_id", 1)
        self.tools = agent_config.get("tools", [])
        
        # Use existing provider factory to create LLM client
        self.llm_client = self._create_llm_client_from_existing_factory()
        
        # Convert to LangChain model for LangGraph compatibility
        self.llm = self.llm_client.to_langchain_model(
            model=agent_config.get("model"),
            temperature=agent_config.get("temperature")
        )
        
        # Bind tools to LLM
        self.llm_with_tools = self.llm.bind_tools(self.tools)
        
        # Create LangGraph
        self.graph = self._create_graph()
    
    def _create_llm_client_from_existing_factory(self):
        """Use existing provider factory to create LLM client."""
        provider = self.agent_config.get("provider")
        model = self.agent_config.get("model")
        
        # Use existing provider factory with ecosystem context
        cfg = {
            "providers": {
                provider: {
                    "client_class": "default",
                    "chat_model": model,
                    "embedding_model": None,
                    "reasoning_model": None
                }
            }
        }
        
        # Get LLM client using existing factory - this handles all ecosystem configuration
        from modules.providers.factory import get_llm_client
        return get_llm_client(provider, cfg, self.ecosystem_id)
    
    def _create_graph(self):
        """Create LangGraph with freshness routing and ecosystem-aware state."""
        graph = StateGraph(AgentState)
        
        # Add nodes
        graph.add_node("agent", self._agent_node)
        graph.add_node("tools", ToolNode(self.tools))
        
        # Add edges with routing
        graph.add_edge("agent", "tools", condition=self._should_use_tools)
        graph.add_edge("tools", "agent")
        
        # Add freshness router
        graph.add_node("freshness_router", self._freshness_router)
        graph.add_edge("freshness_router", "agent")
        
        # Set entry point
        graph.set_entry_point("freshness_router")
        
        return graph
    
    def _freshness_router(self, state: AgentState) -> str:
        """Route based on freshness requirements."""
        last_message = state["messages"][-1]
        content = last_message.content.lower()
        
        # Check for time-sensitive terms
        time_sensitive_terms = [
            "today", "yesterday", "tomorrow", "this week", "this month",
            "recent", "latest", "current", "now", "2024", "2025"
        ]
        
        if any(term in content for term in time_sensitive_terms):
            return "tools"  # Force tool usage for freshness
        else:
            return "agent"  # Direct answer
    
    def _should_use_tools(self, state: AgentState) -> bool:
        """Determine if tools should be used."""
        last_message = state["messages"][-1]
        
        # Check if agent wants to use tools
        if hasattr(last_message, 'tool_calls') and last_message.tool_calls:
            return True
        
        # Check iteration limit
        if state["iteration_count"] >= state["max_iterations"]:
            return False
        
        return False
    
    def _agent_node(self, state: AgentState) -> AgentState:
        """Agent node that processes messages."""
        # Increment iteration count
        state["iteration_count"] += 1
        
        # Get response from LLM
        response = self.llm_with_tools.invoke(state["messages"])
        
        # Add response to state
        state["messages"].append(response)
        
        return state
    
    def invoke(self, input_text: str, **kwargs) -> str:
        """Invoke agent with ecosystem context."""
        initial_state = {
            "messages": [HumanMessage(content=input_text)],
            "ecosystem_id": self.ecosystem_id,
            "iteration_count": 0,
            "max_iterations": self.agent_config.get("max_iterations", 3)
        }
        
        # Pass ecosystem context via config
        config = {"configurable": {"ecosystem_id": self.ecosystem_id}}
        
        result = self.graph.invoke(initial_state, config=config)
        
        final_message = result["messages"][-1]
        return final_message.content
```

**Exit Criteria**: Deterministic flow verified on sample prompts (fresh vs static); max loops enforced.

### Milestone 5 — API + Streaming + Envelope (Days 12–14)

#### 5.1 Implement Conversations Endpoint with Streaming
**File**: `modules/api/conversations.py`

```python
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from modules.agents.factory import UnifiedAgentFactory
from modules.logging_utils import get_logger, EventCategory
import json

router = APIRouter()
logger = get_logger("conversations")

@router.post("/conversations/{conversation_id}/messages")
async def add_message_with_streaming(
    conversation_id: int,
    message_data: MessageCreate,
    db: Session = Depends(get_db)
):
    """Add message and stream agent response with tool traces."""
    
    # Get conversation and agent
    conversation = get_conversation(conversation_id, db)
    agent = get_agent(conversation.agent_id, db)
    
    # Create agent configuration
    agent_config = {
        "agent_id": agent.id,
        "name": agent.name,
        "provider": agent.provider,
        "model": agent.model,
        "instructions": agent.instructions or agent.persona,
        "temperature": agent.confidence,
        "tools": agent.tools or [],
        "ecosystem_id": conversation.ecosystem_id,
        "max_iterations": 3
    }
    
    # Create unified agent
    agent_instance = UnifiedAgentFactory.create_agent(agent_config, db)
    
    # Generate request ID and trace ID
    request_id = str(uuid.uuid4())
    trace_id = str(uuid.uuid4())
    
    # Setup logging context
    logger.set_request_id(request_id)
    logger.set_tenant_context(
        ecosystem_id=str(conversation.ecosystem_id),
        ecosystem_name=conversation.ecosystem.name
    )
    
    def generate_stream():
        """Generate streaming response with tool traces."""
        try:
            # Stream agent response
            response_content = ""
            for chunk in agent_instance.stream_invoke(message_data.content):
                if isinstance(chunk, dict) and "messages" in chunk:
                    # Tool usage event
                    tool_event = {
                        "type": "tool_usage",
                        "request_id": request_id,
                        "trace_id": trace_id,
                        "ecosystem_id": conversation.ecosystem_id,
                        "data": chunk
                    }
                    yield f"data: {json.dumps(tool_event)}\n\n"
                else:
                    # Text chunk
                    response_content += chunk
                    text_chunk = {
                        "type": "text_chunk",
                        "request_id": request_id,
                        "trace_id": trace_id,
                        "ecosystem_id": conversation.ecosystem_id,
                        "data": chunk
                    }
                    yield f"data: {json.dumps(text_chunk)}\n\n"
            
            # Final metadata
            metadata = {
                "type": "metadata",
                "request_id": request_id,
                "trace_id": trace_id,
                "ecosystem_id": conversation.ecosystem_id,
                "provider": agent_instance.agent_config.get("provider"),
                "model": agent_instance.agent_config.get("model"),
                "total_tokens": 0,  # TODO: implement token counting
                "duration_ms": 0    # TODO: implement timing
            }
            yield f"data: {json.dumps(metadata)}\n\n"
            
        except Exception as e:
            logger.log_error(e, {
                "conversation_id": conversation_id,
                "request_id": request_id,
                "trace_id": trace_id
            }, category=EventCategory.CONVERSATION)
            
            error_event = {
                "type": "error",
                "request_id": request_id,
                "trace_id": trace_id,
                "ecosystem_id": conversation.ecosystem_id,
                "error": str(e)
            }
            yield f"data: {json.dumps(error_event)}\n\n"
    
    return StreamingResponse(
        generate_stream(),
        media_type="text/plain",
        headers={
            "X-Request-ID": request_id,
            "X-Trace-ID": trace_id
        }
    )
```

#### 5.2 Implement Error Mapping to HTTP
**File**: `modules/error_handler.py`

```python
def map_error_to_http(error: Exception) -> Tuple[int, str]:
    """Map internal errors to HTTP status codes."""
    if isinstance(error, ValueError):
        return 400, "CONFIG"
    elif isinstance(error, RuntimeError):
        return 500, "AGENT"
    elif isinstance(error, ConnectionError):
        return 502, "PROVIDER"
    elif isinstance(error, TimeoutError):
        return 408, "TIMEOUT"
    else:
        return 500, "UNKNOWN"
```

**Exit Criteria**: Happy-path E2E demo from HTTP → response stream with traces.

### Milestone 6 — Observability & Governance (Days 14–17)

#### 6.1 Install JSON Log Formatter
**File**: `modules/logging/json_formatter.py`

```python
import json
from logging import Formatter
from typing import Any, Dict

class JSONFormatter(Formatter):
    """JSON formatter for structured logging."""
    
    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": record.created,
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "ecosystem_id": getattr(record, 'ecosystem_id', None),
            "tenant_id": getattr(record, 'tenant_id', None),
            "agent_id": getattr(record, 'agent_id', None),
            "conversation_id": getattr(record, 'conversation_id', None),
            "provider": getattr(record, 'provider', None),
            "model": getattr(record, 'model', None),
            "request_id": getattr(record, 'request_id', None),
            "category": getattr(record, 'category', 'system'),
            "duration_ms": getattr(record, 'duration_ms', None),
            "tokens_used": getattr(record, 'tokens_used', None)
        }
        
        # Add extra fields
        if hasattr(record, 'extra'):
            log_entry.update(record.extra)
        
        return json.dumps(log_entry)
```

#### 6.2 Add Metrics Endpoint
**File**: `modules/metrics/prometheus.py`

```python
from prometheus_client import Counter, Histogram, Gauge
from typing import Dict

# Agent metrics
lf_agent_runs_total = Counter(
    'lf_agent_runs_total',
    'Total agent runs',
    ['ecosystem_id', 'status']
)

lf_agent_latency_seconds = Histogram(
    'lf_agent_latency_seconds',
    'Agent latency in seconds',
    ['ecosystem_id']
)

# Tool metrics
lf_tool_calls_total = Counter(
    'lf_tool_calls_total',
    'Total tool calls',
    ['ecosystem_id', 'tool_name', 'status']
)

lf_tool_latency_seconds = Histogram(
    'lf_tool_latency_seconds',
    'Tool latency in seconds',
    ['ecosystem_id', 'tool_name']
)

# LLM metrics
lf_llm_requests_total = Counter(
    'lf_llm_requests_total',
    'Total LLM requests',
    ['ecosystem_id', 'provider', 'model', 'status']
)

lf_llm_latency_seconds = Histogram(
    'lf_llm_latency_seconds',
    'LLM latency in seconds',
    ['ecosystem_id', 'provider', 'model']
)

lf_llm_tokens_used = Counter(
    'lf_llm_tokens_used',
    'Total tokens used',
    ['ecosystem_id', 'provider', 'model', 'kind']
)
```

#### 6.3 Implement Quotas and Governance
**File**: `modules/governance/quotas.py`

```python
class QuotaManager:
    """Manages quotas per ecosystem."""
    
    def __init__(self):
        self.quotas = {}
    
    def check_quota(self, ecosystem_id: int, resource_type: str, amount: int = 1) -> bool:
        """Check if quota allows operation."""
        quota = self.quotas.get(f"{ecosystem_id}_{resource_type}")
        if not quota:
            return True  # No quota set
        
        current_usage = self._get_current_usage(ecosystem_id, resource_type)
        return current_usage + amount <= quota
    
    def enforce_quota(self, ecosystem_id: int, resource_type: str, amount: int = 1):
        """Enforce quota and increment usage."""
        if not self.check_quota(ecosystem_id, resource_type, amount):
            raise QuotaExceededError(f"Quota exceeded for {resource_type}")
        
        self._increment_usage(ecosystem_id, resource_type, amount)
```

**Exit Criteria**: Dashboards show p50/p95 latencies; errors broken down by category; quotas observable.

### Milestone 7 — Testing & Hardening (Days 17–20)

#### 7.1 Unit Tests
**File**: `tests/unit/test_tool_factory.py`

```python
def test_tool_factory_creates_basetools():
    """Test that tool factory creates BaseTool instances."""
    factory = LaborForgeToolFactory(ecosystem_id=1)
    
    tool = factory.create_tool("tavily_search_tool")
    assert isinstance(tool, BaseTool)
    assert tool.name == "tavily_search_tool"
```

#### 7.2 Integration Tests
**File**: `tests/integration/test_agent_invocation.py`

```python
def test_end_to_end_agent_invocation():
    """Test complete agent invocation with tools."""
    agent_config = {
        "agent_id": 1,
        "ecosystem_id": 1,
        "tools": ["tavily_search_tool"],
        "max_iterations": 3
    }
    
    agent = UnifiedAgentFactory.create_agent(agent_config)
    response = agent.invoke("What's the latest news about AI?")
    
    assert response is not None
    assert len(response) > 0
```

#### 7.3 Chaos Tests
**File**: `tests/chaos/test_error_handling.py`

```python
def test_provider_timeout_handling():
    """Test handling of provider timeouts."""
    # Mock provider to simulate timeout
    # Verify proper error categorization
    # Check HTTP status code mapping
    pass
```

**Exit Criteria**: Test suite green + documentation for operators/devs.

## Workflows & Policies (MVP defaults)

- **Freshness Router**: On prompts containing dates/time-sensitive terms → force a search tool call before answer.
- **Ground-or-Ask**: If uncertain and no tool used, reply with "insufficient current sources" suggestion (config-gated).
- **Parallel Tool Calls**: Allow only for tools marked **parallel-safe**.
- **Citations Required** (optional): If the answer mentions recent dates/numbers and no tool was used this turn → run a quick search or tag the answer as "no current sources."

## Security & Governance

- **Config validation** on write + boot; fail fast with error category `CONFIGURATION_ERROR`.
- **Quotas**: per-ecosystem limits for tool/provider; soft warn → throttle → deny.
- **Allowlists**: for `browser_tool` target domains.
- **Timeouts & retries**: standard across providers/tools; backoff for retryable categories.
- **Audit logs**: who changed ecosystem config and when.

## Acceptance Criteria

1. **All tools** are `BaseTool`/`@tool` and run inside ToolNode without shims.
2. **Providers** created via registry, not `if/elif`; capabilities loaded and respected.
3. **Freshness routing** demonstrably forces search on time-sensitive prompts.
4. **Streaming API** returns assistant text + tool traces + provider metadata.
5. **Logs** are JSON with tenant context; **metrics** exposed at `/metrics`.
6. **No dead code**: no legacy wrappers, no migration branches, no direct SDK agent paths.
7. **Tests** cover config validation, tool creation, provider binding, routing, quotas, error mapping.

## Non-Goals (for MVP)

- Long-term memory persistence (can be added later; short-term in state is enough).
- Non-core tools (stick to a minimal, high-value set).
- Complex admin UI (basic APIs and JSON configs suffice).

## Post-MVP Hooks

- **Memory providers** (KV/vector) behind config flags.
- **Advanced routers** (safety, cost-budgeting, RAG-first domain flows).
- **Admin UI** for tool catalogs, quotas, live metrics.
- **Additional providers** via the same registry/capabilities pattern.

## Conclusion

This MVP plan delivers a **clean, modern architecture** that eliminates all hardcoding while preserving LaborForge's sophisticated multi-tenant ecosystem configuration system. By building on LangGraph-native patterns and maintaining ecosystem isolation through `RunnableConfig`, we achieve true dynamic behavior without sacrificing the ecosystem-level customization that makes the system powerful.

The key insight is that we can achieve a clean, modern architecture by extending the existing cascading configuration system rather than replacing it, ensuring that all functionality derives from ecosystem-level configuration while maintaining the sophisticated multi-tenant capabilities that make LaborForge unique. 