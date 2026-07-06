# LaborForge Logging Architecture Integration

## Overview

This document explains how LaborForge's sophisticated logging system integrates with the architecture refactoring work. The logging system provides comprehensive multi-tenant logging capabilities that are essential for debugging, monitoring, and maintaining the refactored architecture.

## Logging System Architecture

### Core Components

#### 1. Multi-Tenant Logger (`modules/logging_utils.py`)

**Purpose**: Central logging infrastructure with ecosystem isolation and comprehensive context tracking

**Key Classes**:
- `MultiTenantLogger`: Main logger class with tenant context support
- `PerformanceMetrics`: Performance tracking for operations
- `ErrorCategory`: Categorized error types for better analysis
- `EventCategory`: Event categorization for filtering
- `ErrorSeverity`: Severity levels for prioritization

**Multi-Tenant Features**:
```python
class MultiTenantLogger:
    def __init__(self, name: str, level: LogLevel = LogLevel.INFO):
        self.request_id = None
        self.user_id = None
        self.ecosystem_id = None
        self.agent_id = None
        self.conversation_id = None
        self.session_id = None
        self.provider = None
        self.model = None
        self.tenant_id = None
        self.ecosystem_name = None
        
        # Initialize tenant-specific log handlers
        self._setup_tenant_handlers()
    
    def _setup_ecosystem_handler(self, ecosystem_id: str, ecosystem_name: str = None):
        """Setup ecosystem-specific log handler"""
        if ecosystem_id not in self.tenant_handlers:
            # Create ecosystem-specific log file
            ecosystem_log_file = self.ecosystem_log_dir / f"ecosystem_{ecosystem_id}.log"
            
            # Create handler for this ecosystem
            handler = logging.FileHandler(ecosystem_log_file)
            handler.setFormatter(logging.Formatter(
                '%(asctime)s %(levelname)s %(name)s %(message)s'
            ))
            
            self.tenant_handlers[ecosystem_id] = handler
            self.logger.addHandler(handler)
```

**Context Setting Methods**:
```python
def set_tenant_context(self, tenant_id: str = None, ecosystem_id: str = None, ecosystem_name: str = None):
    """Set tenant context for multi-tenant logging"""
    self.tenant_id = tenant_id
    self.ecosystem_id = ecosystem_id
    self.ecosystem_name = ecosystem_name
    
    # Setup ecosystem-specific logging if ecosystem_id is provided
    if ecosystem_id:
        self._setup_ecosystem_handler(ecosystem_id, ecosystem_name)

def set_user_context(self, user_id: str = None, ecosystem_id: str = None):
    self.user_id = user_id
    self.ecosystem_id = ecosystem_id

def set_agent_context(self, agent_id: str = None, conversation_id: str = None, session_id: str = None):
    self.agent_id = agent_id
    self.conversation_id = conversation_id
    self.session_id = session_id

def set_llm_context(self, provider: str = None, model: str = None):
    self.provider = provider
    self.model = model
```

#### 2. Conversation Logging (`modules/conversation_logging.py`)

**Purpose**: Specialized logging for conversation sessions with tool usage and performance tracking

**Key Classes**:
```python
@dataclass
class ConversationSession:
    """Complete conversation session data."""
    session_id: str
    conversation_id: int
    agent_id: int
    user_id: int
    ecosystem_id: int
    provider: str
    model: str
    start_time: datetime
    end_time: Optional[datetime] = None
    messages: List[ConversationMessage] = field(default_factory=list)
    tool_calls: List[ToolCall] = field(default_factory=list)
    token_usage: Optional[TokenUsage] = None
    success: bool = True
    error_message: Optional[str] = None
    total_duration_ms: Optional[float] = None

@dataclass
class ToolCall:
    """Information about a tool call."""
    tool_name: str
    tool_id: str
    arguments: Dict[str, Any]
    status: ToolStatus
    result: Optional[str] = None
    error_message: Optional[str] = None
    execution_time_ms: float = 0.0
    timestamp: datetime = field(default_factory=datetime.utcnow)
```

#### 3. Error Handler (`modules/error_handler.py`)

**Purpose**: Standardized error handling with categorization and retry strategies

**Key Classes**:
```python
class ErrorCategory(Enum):
    """Standard error categories across all providers."""
    NETWORK = "network"
    PARSING = "parsing"
    PROVIDER = "provider"
    VALIDATION = "validation"
    AUTHENTICATION = "authentication"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXCEEDED = "quota_exceeded"
    MODEL_NOT_FOUND = "model_not_found"
    INVALID_REQUEST = "invalid_request"
    TIMEOUT = "timeout"
    UNKNOWN = "unknown"

class ErrorType(Enum):
    """Distinguish between system errors and agent errors."""
    SYSTEM = "system"      # Deterministic code issues (bugs, DB errors, validation failures)
    AGENT = "agent"        # Non-deterministic issues (prompt problems, model responses, LLM errors)
```

## Integration with Architecture Refactoring

### 1. Tool System Integration

#### Current Tool Logging
The logging system already tracks tool usage with detailed context:

```python
def log_tool_event(self, event_type: str, message: str, extra: Dict[str, Any] = None):
    """Log tool-specific events with tenant context"""
    detailed_context = {
        "event_type": event_type,
        "original_message": message,
        "tool_context": {
            "tool_name": extra.get("tool_name"),
            "tool_input": extra.get("input"),
            "tool_output": extra.get("output"),
            "tool_status": extra.get("status")
        },
        "agent_context": {
            "agent_id": self.agent_id,
            "conversation_id": self.conversation_id,
            "session_id": self.session_id,
            "ecosystem_id": self.ecosystem_id
        },
        "llm_context": {
            "provider": self.provider,
            "model": self.model
        }
    }
```

#### Refactoring Integration Points
**Tool Factory Logging**:
```python
# In modules/tools/base_tool_factory.py
class LaborForgeToolFactory:
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.config_manager = CascadingConfigManager()
        self.logger = get_logger("tool_factory")
        self.logger.set_tenant_context(ecosystem_id=str(ecosystem_id))
    
    def create_tool(self, tool_name: str) -> Optional[BaseTool]:
        """Create a BaseTool instance for a specific tool."""
        self.logger.info(f"Creating tool: {tool_name}", {
            "tool_name": tool_name,
            "ecosystem_id": self.ecosystem_id
        }, category=EventCategory.TOOL)
        
        # Get tool configuration from ecosystem
        tool_config = self.config_manager.get_tool_config(self.ecosystem_id, tool_name)
        if not tool_config or not tool_config.get('is_enabled', False):
            self.logger.warning(f"Tool {tool_name} not enabled for ecosystem {self.ecosystem_id}")
            return None
        
        # Create tool based on ecosystem configuration
        try:
            if tool_name.startswith("vector_"):
                tool = self._create_vector_tool(tool_name, tool_config)
            elif tool_name == "tavily_search_tool":
                tool = self._create_tavily_tool(tool_config)
            # ... other tools
            
            if tool:
                self.logger.info(f"Successfully created tool: {tool_name}", {
                    "tool_name": tool_name,
                    "tool_type": type(tool).__name__,
                    "ecosystem_id": self.ecosystem_id
                }, category=EventCategory.TOOL)
            return tool
            
        except Exception as e:
            self.logger.log_error(e, {
                "tool_name": tool_name,
                "ecosystem_id": self.ecosystem_id,
                "operation": "tool_creation"
            }, category=EventCategory.TOOL)
            return None
```

### 2. Agent System Integration

#### Current Agent Logging
The logging system tracks agent events with comprehensive context:

```python
def log_agent_event(self, event_type: str, message: str, extra: Dict[str, Any] = None):
    """Log agent-specific events with tenant context"""
    detailed_context = {
        "event_type": event_type,
        "original_message": message,
        "agent_context": {
            "agent_id": self.agent_id,
            "conversation_id": self.conversation_id,
            "session_id": self.session_id,
            "ecosystem_id": self.ecosystem_id,
            "ecosystem_name": self.ecosystem_name
        },
        "llm_context": {
            "provider": self.provider,
            "model": self.model
        },
        "user_context": {
            "user_id": self.user_id,
            "ecosystem_id": self.ecosystem_id
        }
    }
```

#### Refactoring Integration Points
**Unified Agent Logging**:
```python
# In modules/agents/unified_agent.py
class UnifiedAgent:
    def __init__(self, agent_config: Dict[str, Any]):
        self.agent_config = agent_config
        self.ecosystem_id = agent_config.get("ecosystem_id", 1)
        self.tools = agent_config.get("tools", [])
        
        # Setup logging with ecosystem context
        self.logger = get_logger("unified_agent")
        self.logger.set_tenant_context(
            ecosystem_id=str(self.ecosystem_id),
            ecosystem_name=agent_config.get("ecosystem_name")
        )
        self.logger.set_agent_context(
            agent_id=str(agent_config.get("agent_id")),
            conversation_id=str(agent_config.get("conversation_id"))
        )
        
        self.logger.info("Initializing unified agent", {
            "agent_id": agent_config.get("agent_id"),
            "provider": agent_config.get("provider"),
            "model": agent_config.get("model"),
            "tool_count": len(self.tools),
            "ecosystem_id": self.ecosystem_id
        }, category=EventCategory.AGENT)
        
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
        
        self.logger.info("Unified agent initialization completed", {
            "agent_id": agent_config.get("agent_id"),
            "llm_type": type(self.llm).__name__,
            "graph_created": True
        }, category=EventCategory.AGENT)
    
    def invoke(self, input_text: str, **kwargs) -> str:
        """Invoke agent with ecosystem context."""
        self.logger.info("Agent invocation started", {
            "input_length": len(input_text),
            "ecosystem_id": self.ecosystem_id
        }, category=EventCategory.AGENT)
        
        initial_state = {
            "messages": [HumanMessage(content=input_text)],
            "ecosystem_id": self.ecosystem_id,
            "iteration_count": 0,
            "max_iterations": self.agent_config.get("max_iterations", 3)
        }
        
        # Pass ecosystem context via config
        config = {"configurable": {"ecosystem_id": self.ecosystem_id}}
        
        try:
            result = self.graph.invoke(initial_state, config=config)
            
            final_message = result["messages"][-1]
            
            self.logger.info("Agent invocation completed", {
                "output_length": len(final_message.content),
                "iteration_count": result.get("iteration_count", 0),
                "ecosystem_id": self.ecosystem_id
            }, category=EventCategory.AGENT)
            
            return final_message.content
            
        except Exception as e:
            self.logger.log_error(e, {
                "input_text": input_text[:100],  # Truncate for privacy
                "ecosystem_id": self.ecosystem_id,
                "operation": "agent_invocation"
            }, category=EventCategory.AGENT)
            raise
```

### 3. Provider System Integration

#### Current Provider Logging
The logging system tracks LLM events with provider context:

```python
def log_llm_event(self, event_type: str, message: str, extra: Dict[str, Any] = None):
    """Log LLM-specific events with tenant context"""
    detailed_context = {
        "event_type": event_type,
        "original_message": message,
        "llm_context": {
            "provider": self.provider or extra.get("provider"),
            "model": self.model or extra.get("model"),
            "temperature": extra.get("temperature"),
            "max_tokens": extra.get("max_tokens"),
            "tokens_used": extra.get("tokens_used"),
            "response_time_ms": extra.get("response_time_ms")
        },
        "agent_context": {
            "agent_id": self.agent_id,
            "conversation_id": self.conversation_id,
            "session_id": self.session_id,
            "ecosystem_id": self.ecosystem_id
        }
    }
```

#### Refactoring Integration Points
**Provider Factory Logging**:
```python
# In modules/providers/factory.py
def get_llm_client(provider: str, cfg: Dict[str, Any], ecosystem_id: int = 1) -> BaseLLMClient:
    """Dynamically create LLM client using ecosystem API keys and provider registry."""
    
    # Setup logging with ecosystem context
    logger = get_logger("provider_factory")
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))
    
    logger.info(f"Creating LLM client for provider: {provider}", {
        "provider": provider,
        "ecosystem_id": ecosystem_id,
        "config_keys": list(cfg.keys())
    }, category=EventCategory.LLM)
    
    # Get provider configuration from registry
    provider_config = provider_registry.get_provider_config(provider)
    if not provider_config:
        logger.log_error(ValueError(f"Provider {provider} not supported"), {
            "provider": provider,
            "ecosystem_id": ecosystem_id
        }, category=EventCategory.PROVIDER)
        raise ValueError(f"Provider {provider} is not supported")
    
    # Get API key from ecosystem
    from modules.database import SessionLocal, EcosystemAPIKey
    db = SessionLocal()
    try:
        api_key = ecosystem_api_key_manager.get_api_key(db, ecosystem_id, provider)
        
        if not api_key:
            logger.log_error(ValueError(f"No API key found for provider {provider}"), {
                "provider": provider,
                "ecosystem_id": ecosystem_id
            }, category=EventCategory.PROVIDER)
            raise ValueError(f"No API key found for provider {provider} in ecosystem {ecosystem_id}")
        
        # Get custom configuration if available
        api_key_record = db.query(EcosystemAPIKey).filter(
            EcosystemAPIKey.ecosystem_id == ecosystem_id,
            EcosystemAPIKey.provider == provider,
            EcosystemAPIKey.is_active == True
        ).first()
        
        custom_endpoint = api_key_record.custom_endpoint if api_key_record else None
        custom_config = api_key_record.custom_config if api_key_record else {}
        
        logger.info(f"Retrieved API key and configuration for provider: {provider}", {
            "provider": provider,
            "ecosystem_id": ecosystem_id,
            "has_custom_endpoint": bool(custom_endpoint),
            "has_custom_config": bool(custom_config)
        }, category=EventCategory.LLM)
        
    finally:
        db.close()
    
    # Create client based on provider (refactored to be dynamic)
    try:
        client = _create_provider_client(provider, api_key, custom_endpoint, custom_config, cfg)
        
        logger.info(f"Successfully created LLM client for provider: {provider}", {
            "provider": provider,
            "ecosystem_id": ecosystem_id,
            "client_type": type(client).__name__
        }, category=EventCategory.LLM)
        
        return client
        
    except Exception as e:
        logger.log_error(e, {
            "provider": provider,
            "ecosystem_id": ecosystem_id,
            "operation": "client_creation"
        }, category=EventCategory.PROVIDER)
        raise

def _create_provider_client(provider: str, api_key: str, custom_endpoint: str, custom_config: Dict, cfg: Dict) -> BaseLLMClient:
    """Dynamic provider client creation without hardcoding."""
    # This would use reflection or a registry to create clients dynamically
    # Implementation details would depend on the refactoring approach
    pass
```

### 4. Performance Monitoring Integration

#### Current Performance Logging
The logging system includes performance tracking decorators:

```python
def performance_logger(operation_name: Optional[str] = None):
    """Decorator to log performance metrics for functions with tenant context"""
    def decorator(func):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            op_name = operation_name or f"{func.__module__}.{func.__name__}"
            metrics = PerformanceMetrics().start(op_name)
            logger = MultiTenantLogger(func.__module__)
            
            # Extract context from kwargs
            user_id = kwargs.get("user_id") or getattr(kwargs.get("user", None), "id", None)
            ecosystem_id = kwargs.get("ecosystem_id")
            agent_id = kwargs.get("agent_id")
            conversation_id = kwargs.get("conversation_id")
            
            logger.set_user_context(user_id, ecosystem_id)
            logger.set_agent_context(agent_id, conversation_id)
            
            try:
                result = await func(*args, **kwargs)
                metrics.end(success=True)
                logger.log_performance(metrics)
                return result
            except Exception as e:
                metrics.end(success=False, error_type=e.__class__.__name__)
                logger.log_performance(metrics)
                logger.log_error(e, {"function": op_name}, user_id, ecosystem_id)
                raise
```

#### Refactoring Integration Points
**Agent Performance Monitoring**:
```python
# In modules/agents/unified_agent.py
@performance_logger("unified_agent_invoke")
def invoke(self, input_text: str, **kwargs) -> str:
    """Invoke agent with ecosystem context and performance monitoring."""
    # ... implementation
```

**Tool Performance Monitoring**:
```python
# In modules/tools/base_tool_factory.py
@performance_logger("tool_creation")
def create_tool(self, tool_name: str) -> Optional[BaseTool]:
    """Create a BaseTool instance with performance monitoring."""
    # ... implementation
```

## Logging Configuration for Refactoring

### 1. Ecosystem-Specific Log Files
The logging system automatically creates ecosystem-specific log files:

```
logs/
├── ecosystems/
│   ├── ecosystem_1.log          # Admin ecosystem
│   ├── ecosystem_2.log          # Tenant ecosystem
│   └── ecosystem_3.log          # Another tenant
├── context_1.json               # Detailed context for admin ecosystem
├── context_2.json               # Detailed context for tenant ecosystem
└── context_3.json               # Detailed context for another tenant
```

### 2. Log Format with Tenant Context
Each log entry includes comprehensive tenant context:

```json
{
  "timestamp": "2025-01-15T10:30:00",
  "level": 20,
  "message": "Successfully created tool: vector_search_documents_tool",
  "logger": "tool_factory",
  "category": "tool",
  "request_id": "uuid-1234",
  "user_id": "user-456",
  "ecosystem_id": "2",
  "ecosystem_name": "Tenant Corp",
  "tenant_id": "tenant-789",
  "agent_id": "agent-101",
  "conversation_id": "conv-202",
  "provider": "gemini",
  "model": "gemini-2.0-flash",
  "log_id": "log-uuid-5678",
  "has_details": true,
  "tenant_isolated": true,
  "tool_name": "vector_search_documents_tool",
  "tool_type": "EcosystemTool",
  "ecosystem_id": 2
}
```

### 3. Error Categorization for Refactoring
The logging system categorizes errors to help with refactoring:

- **`AGENT_ERROR`**: Issues with agent creation or execution
- **`TOOL_ERROR`**: Problems with tool creation or usage
- **`LLM_ERROR`**: LLM provider or model issues
- **`PROVIDER_ERROR`**: Provider-specific problems
- **`CONFIGURATION_ERROR`**: Configuration issues
- **`DATABASE_ERROR`**: Database-related problems

## Monitoring and Debugging During Refactoring

### 1. Real-Time Monitoring
The logging system provides real-time visibility into:

- **Tool Creation**: Track which tools are being created for each ecosystem
- **Agent Initialization**: Monitor agent creation and configuration
- **Provider Integration**: Track LLM client creation and configuration
- **Performance Metrics**: Monitor response times and success rates
- **Error Patterns**: Identify common issues during refactoring

### 2. Ecosystem Isolation Verification
Use the logging system to verify that:

- **Tenant Isolation**: Each ecosystem's logs are properly separated
- **Configuration Inheritance**: Cascading configuration is working correctly
- **API Key Management**: Proper API key usage per ecosystem
- **Tool Availability**: Tools are correctly configured per ecosystem

### 3. Performance Impact Assessment
Monitor performance during refactoring:

- **Tool Creation Time**: Compare tool creation performance
- **Agent Initialization**: Track agent setup time
- **LLM Response Time**: Monitor LLM performance changes
- **Memory Usage**: Track memory consumption patterns

## Best Practices for Refactoring

### 1. Comprehensive Logging
Ensure all refactored components log:

- **Initialization**: Component creation and configuration
- **Configuration Loading**: Ecosystem settings and inheritance
- **Tool Creation**: Tool instantiation and configuration
- **Agent Setup**: Agent creation and tool binding
- **Provider Integration**: LLM client creation and configuration

### 2. Error Context Preservation
Maintain detailed error context:

- **Ecosystem Context**: Always include ecosystem_id in error logs
- **Configuration Context**: Log relevant configuration values
- **Operation Context**: Include operation type and parameters
- **User Context**: Preserve user and agent context

### 3. Performance Tracking
Track performance metrics for:

- **Tool Creation**: Time to create tools from configuration
- **Agent Initialization**: Time to set up agents
- **Provider Setup**: Time to create LLM clients
- **Configuration Loading**: Time to load ecosystem settings

## Conclusion

The logging system provides essential infrastructure for the architecture refactoring by:

1. **Ensuring Visibility**: Comprehensive logging of all refactoring changes
2. **Maintaining Isolation**: Multi-tenant logging with ecosystem separation
3. **Tracking Performance**: Performance monitoring during refactoring
4. **Error Diagnosis**: Detailed error categorization and context
5. **Verification**: Log-based verification of refactoring success

By integrating the logging system throughout the refactoring process, developers can:

- **Monitor Progress**: Track refactoring implementation step by step
- **Debug Issues**: Quickly identify and resolve problems
- **Verify Correctness**: Ensure ecosystem isolation and configuration inheritance
- **Assess Impact**: Measure performance and stability improvements
- **Maintain Quality**: Continuous monitoring of the refactored system

The logging system is not just a debugging tool—it's an essential component that ensures the refactored architecture maintains the same level of reliability, observability, and multi-tenant isolation as the current system. 