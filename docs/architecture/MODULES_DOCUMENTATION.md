# LaborForge Backend Modules Documentation

## Overview

The LaborForge backend is organized into modular components, each handling specific functionality while maintaining clean separation of concerns. This document covers all major modules and their interactions.

## Core Module Structure

```
modules/
├── __init__.py
├── models.py              # Database models
├── database.py            # Database connection management
├── base.py               # Base classes and utilities
├── api/                  # API endpoints
│   ├── __init__.py
│   ├── auth.py           # Authentication endpoints
│   ├── agents.py         # Agent management
│   ├── conversations.py  # Chat conversations
│   ├── analytics.py      # Analytics and reporting
│   ├── admin.py          # Administrative functions
│   ├── tasks.py          # Task management
│   ├── memory.py         # Memory system
│   ├── settings.py       # Configuration management
│   └── tools.py          # Tool management
├── providers/            # AI provider integrations
│   ├── __init__.py
│   ├── base.py           # Base provider interface
│   ├── openai.py         # OpenAI integration
│   ├── anthropic.py      # Anthropic integration
│   ├── gemini.py         # Google Gemini integration
│   ├── ollama.py         # Ollama local models
│   └── factory.py        # Provider factory pattern
├── analytics_collector.py # Analytics data collection
├── cost_tracker.py       # Cost calculation and tracking
├── system_monitoring.py  # Real-time system monitoring
├── pricing_manager.py    # Dynamic pricing management
├── scheduler.py          # Task scheduling system
├── memory.py             # Memory management
├── context_manager.py    # Conversation context management
├── conversation_logging.py # Chat logging and analytics
├── rlhf_logger.py        # RLHF signal logging
├── rask_manager.py       # Task orchestration
├── middleware.py         # Request/response middleware
├── utils.py              # Utility functions
├── encryption.py         # Data encryption utilities
├── ecosystem_api_keys.py # API key management
├── dynamic_pricing.py    # Dynamic pricing discovery
├── pricing_scraper.py    # Pricing data scraping
├── import_data.py        # Data import utilities
├── import_test_data.py   # Test data import
├── seed_data.py          # Database seeding
├── seed_complete_database.py # Complete database setup
├── seed_ecosystems.py    # Ecosystem seeding
├── seed_settings.py      # Settings seeding
├── seed_users.py         # User seeding
├── llm_cleanup.py        # LLM resource cleanup
├── logging_utils.py      # Logging utilities
├── system_health.py      # System health monitoring
├── tasks.py              # Background task definitions
├── cascading_config.py   # Cascading configuration management
├── settings_manager.py   # Settings access interface
├── tool_registry.py      # Tool registry management
├── langchain_agents.py   # **Adaptive Agent System** - Provider-aware agent creation
├── langchain_tools.py    # LangChain tool integrations
└── vector_search.py      # Vector database integration and RAG capabilities
```

## Core Modules

### 1. Models Module (`models.py`)

**Purpose**: Define all database models and relationships using SQLAlchemy ORM.

**Key Classes**:
- `User`: User accounts and authentication
- `Ecosystem`: Multi-tenant ecosystem isolation
- `Agent`: AI agent configurations with **response_format** field
- `Conversation`: Chat conversation management
- `Message`: Individual chat messages
- `PlatformAnalytics`: Platform-wide analytics
- `EcosystemAnalytics`: Ecosystem-specific analytics
- `ConversationAnalytics`: Conversation analytics
- `AgentAnalytics`: Agent performance analytics
- `SystemTool`: Global tool registry
- `EcosystemToolConfig`: Per-ecosystem tool configurations
- `EcosystemAPIKey`: Ecosystem-specific API key management
- `EcosystemVectorProvider`: Vector database provider configurations
- `EcosystemVectorCollection`: Vector collection management
- `EcosystemDocument`: Document storage and metadata

**Key Features**:
- Multi-ecosystem support with proper isolation
- JSONB fields for flexible data storage
- Comprehensive analytics tracking
- Conversation cloning and lineage tracking
- Tool configuration management
- API key management per ecosystem
- **Adaptive response format configuration**
- **Vector database integration**

### 2. Cascading Configuration System

#### CascadingConfigManager (`cascading_config.py`)
**Purpose**: Manage hierarchical configuration inheritance across system, ecosystem, and agent levels.

**Key Features**:
- **Hierarchical Inheritance**: System defaults → Ecosystem overrides → Agent-specific configs
- **Fallback Logic**: Automatic fallback to parent levels when settings not found
- **Multi-tenant Support**: Ecosystem-specific prompt and tool configurations
- **Settings Persistence**: All configurations stored in database

```python
class CascadingConfigManager:
    def __init__(self):
        self.db: Session = SessionLocal()
    
    def get_system_prompt(self, ecosystem_id: int) -> str:
        """Get system prompt with cascading fallback."""
        # 1. Check ecosystem-specific prompt
        # 2. Fallback to system ecosystem (id=1)
        # 3. Fallback to hardcoded default
        pass
    
    def get_tool_config(self, ecosystem_id: int, tool_name: str) -> Dict[str, Any]:
        """Get tool configuration with cascading fallback."""
        # 1. Check ecosystem-specific tool config
        # 2. Fallback to system ecosystem
        # 3. Fallback to hardcoded defaults
        pass
    
    def get_api_key(self, ecosystem_id: int, key_name: str) -> Optional[str]:
        """Get API key with cascading fallback."""
        # 1. Check ecosystem-specific API key
        # 2. Fallback to system ecosystem
        # 3. Fallback to environment variables
        pass
```

#### SettingsManager (`settings_manager.py`)
**Purpose**: Provide a simplified interface for other modules to access cascading settings.

**Key Features**:
- **Abstraction Layer**: Simplified access to cascading configuration
- **Prompt Assembly**: Dynamic system prompt assembly
- **Tool Integration**: Tool prompt and configuration management
- **API Key Management**: Ecosystem-specific API key access

```python
class SettingsManager:
    def __init__(self):
        self.config_manager = CascadingConfigManager()
    
    def assemble_system_prompt(self, ecosystem_id: int) -> str:
        """Assemble complete system prompt with all components."""
        system_prompt = self.config_manager.get_system_prompt(ecosystem_id)
        ecosystem_prompt = self.config_manager.get_ecosystem_prompt(ecosystem_id)
        
        if ecosystem_prompt:
            return f"{system_prompt}\n\n{ecosystem_prompt}"
        return system_prompt
    
    def get_tool_prompts(self, ecosystem_id: int, tool_name: str) -> Dict[str, str]:
        """Get all prompts for a specific tool."""
        tool_config = self.config_manager.get_tool_config(ecosystem_id, tool_name)
        return {
            "when_to_use": tool_config.get("when_to_use_prompt", ""),
            "how_to_use": tool_config.get("how_to_use_prompt", ""),
            "system_addition": tool_config.get("system_prompt_addition", "")
        }
```

### 3. Tool Management System

#### ToolRegistry (`tool_registry.py`)
**Purpose**: Manage the global tool registry and provide tool information and configurations.

**Key Features**:
- **Tool Registry**: Centralized tool definitions and metadata
- **Ecosystem Integration**: Per-ecosystem tool configurations
- **System Tools**: Admin-only tools with ecosystem restrictions
- **Configuration Management**: Tool-specific settings and limits

```python
class ToolRegistryManager:
    def __init__(self):
        self.db: Session = SessionLocal()
        self.config_manager = CascadingConfigManager()
    
    def get_ecosystem_tools(self, ecosystem_id: int) -> List[Dict[str, Any]]:
        """Get all tools available to an ecosystem."""
        # Get system tools
        system_tools = self.db.query(SystemTool).all()
        
        # Get ecosystem-specific configurations
        ecosystem_configs = self.db.query(EcosystemToolConfig).filter(
            EcosystemToolConfig.ecosystem_id == ecosystem_id
        ).all()
        
        # Merge and return with cascading config
        return self._merge_tool_configs(system_tools, ecosystem_configs)
    
    def update_tool_registry_settings(self, tool_id: str, settings: Dict[str, Any]) -> Dict[str, Any]:
        """Update tool registry settings (admin only)."""
        # Update system tool settings
        # Handle ecosystem restrictions
        # Validate settings
        pass
```

#### LangChain Integration (`langchain_agents.py`)
**Purpose**: Create agents with dynamic prompt assembly and tool integration.

**Key Features**:
- **Dynamic Prompt Assembly**: System + Ecosystem + Tool-specific prompts
- **Tool Integration**: Automatic tool loading with prompts
- **Cascading Config Integration**: Uses SettingsManager for configuration
- **Agent Creation**: Flexible agent creation with various configurations

```python
class LangChainAgentManager:
    def __init__(self):
        self.settings_manager = SettingsManager()
    
    def _assemble_system_prompt(self, agent_config: Dict[str, Any], db_session=None) -> str:
        """Dynamically assemble system prompt using cascading configuration."""
        ecosystem_id = self._get_ecosystem_id(agent_config, db_session)
        
        if ecosystem_id:
            # Use SettingsManager for cascading config
            return self.settings_manager.assemble_system_prompt(ecosystem_id)
        else:
            # Fallback to legacy prompt assembly
            return self._assemble_system_prompt_legacy(agent_config, db_session)
    
    def create_agent_with_tools(self, agent_config: Dict[str, Any], tools: List[Any]) -> AgentExecutor:
        """Create agent with tools and dynamic prompts."""
        # Assemble system prompt
        system_prompt = self._assemble_system_prompt(agent_config)
        
        # Add tool-specific prompts
        tool_prompts = self._get_tool_prompts(agent_config, tools)
        
        # Create agent with complete prompt
        return self._create_agent_executor(system_prompt, tools, tool_prompts)
```

### 4. API Modules (`api/`)

#### Tools API (`tools.py`)
**Purpose**: Handle tool management and configuration endpoints.

**Key Endpoints**:
- `GET /api/ecosystems/{slug}/tools`: Get ecosystem tools
- `PUT /api/ecosystems/{slug}/tools/{tool_id}/config`: Update tool configuration
- `PUT /api/tools/registry/{tool_id}/settings`: Update tool registry settings (admin)
- `POST /api/ecosystems/{slug}/tools/{tool_id}/test`: Test tool functionality

**Key Features**:
- **Tool Configuration**: JSON-based tool configuration
- **System Tool Management**: Admin-only tool restrictions
- **Configuration Validation**: JSON validation and formatting
- **Ecosystem Isolation**: Tool configurations per ecosystem

```python
@router.put("/registry/{tool_id}/settings")
async def update_tool_settings(
    tool_id: str,
    settings: Dict[str, Any],
    current_user: User = Depends(current_superuser)
):
    """Update tool registry settings (admin only)."""
    try:
        from modules.tool_registry import tool_registry_manager
        
        with tool_registry_manager as manager:
            result = manager.update_tool_registry_settings(tool_id, settings)
            
            if "error" in result:
                raise HTTPException(status_code=400, detail=result["error"])
            
            return {"message": result["message"]}
            
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error updating tool settings: {str(e)}")
```

### 5. Data Import and Seeding

#### Import System (`import_data.py`)
**Purpose**: Import data from CSV files with support for tool configurations.

**Key Features**:
- **CSV Import**: Import ecosystems, users, agents, and tool configs
- **Tool Configuration**: Import tool prompts and JSON configurations
- **API Key Management**: Import API keys from YAML configuration
- **Data Validation**: Validate imported data before database insertion

```python
class DataImporter:
    def __init__(self, imports_dir: str = "imports"):
        self.imports_dir = imports_dir
        self.db = SessionLocal()
    
    def import_all_data(self) -> Dict[str, List[Dict[str, Any]]]:
        """Import all data from CSV files."""
        results = {
            "ecosystems": self._import_ecosystems(),
            "users": self._import_users(),
            "agents": self._import_agents(),
            "tool_configs": self._import_tool_configs()
        }
        return results
    
    def _import_tool_configs(self) -> List[Dict[str, Any]]:
        """Import tool configurations with prompts and JSON data."""
        # Read tool configurations from CSV
        # Parse JSON fields (config_data, usage_limits)
        # Create EcosystemToolConfig records
        # Handle API key mappings
        pass
```

#### Complete Database Seeding (`seed_complete_database.py`)
**Purpose**: Complete database setup with all components including cascading configuration.

**Key Features**:
- **Comprehensive Seeding**: Import all data from CSV files
- **API Key Import**: Import API keys from configuration
- **Cascading Config Setup**: Initialize cascading configuration defaults
- **Verification**: Self-test seeding process

```python
def seed_complete_database():
    db = SessionLocal()
    try:
        logger.info("🚀 Starting complete database seeding...")
        
        # 1. Import all data from CSV files
        import_results = import_all_data()
        logger.info(f"✅ CSV import completed: {len(import_results.get('ecosystems', []))} ecosystems")
        
        # 2. Seed tool registry
        seed_tool_registry(db)
        
        # 3. Import API keys from config
        import_api_keys_from_config()
        
        # 4. Seed cascading configuration defaults
        seed_cascading_configuration(db)
        
        # 5. Verify seeding
        verify_seeding(db)
        
        logger.info("🎉 Complete database seeding finished successfully!")
    except Exception as e:
        logger.error(f"❌ Error during seeding: {e}")
        db.rollback()
        raise
    finally:
        db.close()
```

## Integration Patterns

### 1. Cascading Configuration Integration
```python
# In any module that needs configuration
from modules.settings_manager import settings_manager

def some_function(ecosystem_id: int):
    # Get system prompt with cascading fallback
    system_prompt = settings_manager.get_system_prompt(ecosystem_id)
    
    # Get tool configuration
    tool_config = settings_manager.get_tool_config(ecosystem_id, "tavily_search_tool")
    
    # Get API key
    api_key = settings_manager.get_api_key(ecosystem_id, "TAVILY_API_KEY")
```

### 2. Tool Management Integration
```python
# In agent creation
from modules.tool_registry import tool_registry_manager

def create_agent_with_tools(ecosystem_id: int):
    with tool_registry_manager as manager:
        tools = manager.get_ecosystem_tools(ecosystem_id)
        
        # Create agent with tools and their prompts
        agent = create_agent(tools=tools, ecosystem_id=ecosystem_id)
        return agent
```

### 3. Dynamic Prompt Assembly
```python
# In conversation handling
from modules.settings_manager import settings_manager

def process_message(ecosystem_id: int, message: str):
    # Assemble complete system prompt
    system_prompt = settings_manager.assemble_system_prompt(ecosystem_id)
    
    # Get tool prompts for enabled tools
    tool_prompts = settings_manager.get_tool_prompts(ecosystem_id, "tavily_search_tool")
    
    # Process with complete prompt
    response = process_with_prompts(system_prompt, tool_prompts, message)
    return response
```

## Configuration Management

### 1. Settings Hierarchy
- **System Level**: Global defaults in system ecosystem (id=1)
- **Ecosystem Level**: Ecosystem-specific overrides
- **Agent Level**: Agent-specific configurations
- **Tool Level**: Tool-specific prompts and configurations

### 2. Configuration Sources
- **Database**: Primary source for all configurations
- **CSV Files**: Initial data import from `imports/` directory
- **Environment Variables**: API keys and sensitive data
- **Hardcoded Defaults**: Fallback values for missing configurations

### 3. Configuration Types
- **Prompts**: System, ecosystem, and tool-specific prompts
- **API Keys**: Ecosystem-specific API key management
- **Tool Configs**: Tool-specific settings and usage limits
- **General Settings**: Platform-wide configuration options

## Security Considerations

### 1. API Key Management
- **Ecosystem Isolation**: API keys are ecosystem-specific
- **Encryption**: Sensitive data is encrypted at rest
- **Access Control**: Only authorized users can manage API keys
- **Audit Logging**: All API key operations are logged

### 2. Tool Security
- **System Tools**: Admin-only tools with ecosystem restrictions
- **Configuration Validation**: JSON validation for tool configurations
- **Usage Limits**: Rate limiting and usage restrictions
- **Access Control**: Role-based access to tool management

### 3. Configuration Security
- **Input Validation**: All configuration inputs are validated
- **SQL Injection Prevention**: Parameterized queries for all database operations
- **XSS Prevention**: Proper escaping of user inputs
- **Audit Trail**: All configuration changes are logged

## Performance Considerations

### 1. Caching Strategy
- **Configuration Caching**: Cache frequently accessed configurations
- **Tool Registry Caching**: Cache tool definitions and configurations
- **API Key Caching**: Cache API keys with appropriate TTL
- **Database Connection Pooling**: Efficient database connection management

### 2. Query Optimization
- **Indexed Queries**: Proper database indexes for configuration lookups
- **Lazy Loading**: Load configurations only when needed
- **Batch Operations**: Batch configuration updates when possible
- **Connection Reuse**: Reuse database connections for related operations

### 3. Memory Management
- **Configuration Objects**: Efficient memory usage for configuration objects
- **Tool Registry**: Optimized tool registry data structures
- **API Key Storage**: Secure and efficient API key storage
- **Garbage Collection**: Proper cleanup of configuration objects

## Testing Strategy

### 1. Unit Testing
- **Configuration Tests**: Test cascading configuration logic
- **Tool Registry Tests**: Test tool management functionality
- **API Key Tests**: Test API key management and security
- **Import Tests**: Test data import functionality

### 2. Integration Testing
- **End-to-End Tests**: Test complete configuration workflows
- **API Tests**: Test all configuration-related API endpoints
- **Database Tests**: Test database operations and constraints
- **Security Tests**: Test security and access control

### 3. Performance Testing
- **Load Testing**: Test configuration system under load
- **Memory Testing**: Test memory usage patterns
- **Database Testing**: Test database performance with configurations
- **Caching Testing**: Test caching effectiveness

## Future Enhancements

### 1. Advanced Configuration Features
- **Configuration Templates**: Predefined configuration templates
- **Configuration Versioning**: Version control for configurations
- **Configuration Validation**: Advanced validation rules
- **Configuration Migration**: Automated configuration migration

### 2. Enhanced Tool Management
- **Tool Marketplace**: External tool integration
- **Tool Analytics**: Tool usage analytics and insights
- **Tool Performance**: Tool performance monitoring
- **Tool Security**: Enhanced tool security features

### 3. Improved User Experience
- **Configuration UI**: Advanced configuration interface
- **Configuration Wizards**: Guided configuration setup
- **Configuration Backup**: Configuration backup and restore
- **Configuration Sharing**: Share configurations between ecosystems 

### 4. Adaptive Agent System

**Purpose**: Provider-aware, model-specific agent creation with automatic configuration optimization.

#### Key Components

##### AgentCapabilityManager
```python
class AgentCapabilityManager:
    """Manages agent capabilities based on provider and model."""
    
    @staticmethod
    def get_provider_capabilities(provider: str, model: str) -> Dict[str, Any]:
        """Get capabilities for a specific provider and model."""
```

**Features**:
- **Provider Detection**: Automatically detects capabilities for different LLM providers
- **Model-Specific Configuration**: Tailors settings based on specific model capabilities
- **Tool Integration**: Determines optimal agent type based on tool availability
- **Context Length Awareness**: Configures based on model context limits
- **Streaming Support**: Detects streaming capabilities

##### AdaptiveResponseParser
```python
class AdaptiveResponseParser(AgentOutputParser):
    """Adaptive parser that handles different response formats based on provider and model capabilities."""
```

**Features**:
- **Format Detection**: Auto-detects response format (ReAct, natural, function calling)
- **Provider-Specific Parsing**: Handles different response formats gracefully
- **Graceful Fallbacks**: Falls back to natural responses when parsing fails
- **Malformed Response Handling**: Cleans up common formatting issues

##### AdaptiveAgentFactory
```python
class AdaptiveAgentFactory:
    """Factory for creating agents that adapt to provider and model capabilities."""
```

**Features**:
- **Optimal Configuration**: Automatically selects best agent type and response format
- **Provider Compatibility**: Ensures agents work with their specific provider's capabilities
- **Tool-Aware Decisions**: Creates appropriate agent type based on tool availability

#### Supported Provider Configurations

| Provider | Model Examples | Agent Type | Response Format | Tool Support | Context Length |
|----------|----------------|------------|-----------------|--------------|----------------|
| OpenAI | GPT-4, GPT-3.5 | Function Calling | Function Calling/ReAct | ✅ Full | 128K/16K |
| Anthropic | Claude-3 | ReAct | ReAct | ✅ Full | 200K |
| Gemini | Gemini-1.5 | ReAct | ReAct | ✅ Full | 1M |
| Ollama | Llama3.2, Mistral | ReAct/Conversational | ReAct/Natural | ✅ Limited | 8K/4K |
| HuggingFace | Various | Conversational | Natural | ❌ None | 4K |
| DeepSeek | DeepSeek-Coder | ReAct | ReAct | ✅ Full | 32K |
| Mistral | Mistral-Large | ReAct | ReAct | ✅ Full | 32K |
| Groq | Llama3-8b | Conversational | Natural | ❌ None | 8K |

#### Configuration Options

**Response Formats**:
- **`auto`**: Automatically detects optimal format based on provider/model
- **`react`**: ReAct format with Thought/Action/Action Input/Final Answer
- **`natural`**: Natural conversation responses
- **`function_calling`**: Native function calling (OpenAI-style)

**Agent Types**:
- **`function_calling`**: Uses native function calling capabilities
- **`react`**: Traditional ReAct agent with tool usage
- **`conversational`**: Simple conversational agent without tools

#### Usage Example
```python
# Create agent with automatic configuration
agent_config = {
    "provider": "openai",
    "model": "gpt-4o",
    "tools": ["web_search", "calculator"],
    "response_format": "auto"  # Will auto-detect function_calling
}

agent = AdaptiveAgentFactory.create_agent(agent_config, db_session)
```

#### Benefits
- **Scalable**: Works across all providers without hardcoded assumptions
- **Model-Aware**: Automatically configures based on model capabilities
- **Tool-Aware**: Gracefully handles agents with or without tools
- **User-Configurable**: Allows manual override of auto-detection
- **Graceful Degradation**: Falls back to simpler modes when needed 