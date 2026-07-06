# MCP Admin System Architecture

## Overview

The MCP (Model Context Protocol) Admin System enables **self-maintaining infrastructure** through agent-driven workflows. System agents use MCP servers to perform administrative tasks like updating model capabilities, validating configurations, and maintaining data quality.

## Design Principles

1. **Self-Maintaining**: The system updates its own knowledge through agent research
2. **Verifiable**: All updates include source citations and verification URLs
3. **Auditable**: All changes are logged with timestamps and reasoning
4. **Modular**: MCP servers are independent, versioned, and composable
5. **Agent-First**: Built for AI agents as primary consumers

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Scheduled Tasks                           │
│  - Model Capability Research (weekly)                        │
│  - Provider Health Checks (daily)                            │
│  - Configuration Validation (on-demand)                      │
└─────────────────┬───────────────────────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────────────────────┐
│                   Admin Agent                                │
│  - Tools: Tavily Search, MCP Admin Tools                    │
│  - Prompt: "Research latest model capabilities"             │
│  - Output: Structured capability data + sources             │
└─────────────────┬───────────────────────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────────────────────┐
│              MCP Admin Server                                │
│                                                              │
│  Tools:                                                      │
│  ├── update_model_capabilities(provider, model, data)       │
│  ├── validate_provider_config(provider)                     │
│  ├── sync_models_from_api(provider)                         │
│  ├── run_health_check(ecosystem_id)                         │
│  └── audit_capability_changes(days=7)                       │
│                                                              │
│  Resources:                                                  │
│  ├── canonical_capabilities://provider/model                │
│  ├── provider_configs://provider                            │
│  └── audit_logs://admin/capabilities                        │
└─────────────────┬───────────────────────────────────────────┘
                  │
                  ▼
┌─────────────────────────────────────────────────────────────┐
│           Data Layer                                         │
│  ├── canonical_capabilities.yaml (curated truth)            │
│  ├── provider_overrides.yaml (pattern rules)                │
│  ├── audit_logs/ (change history)                           │
│  └── Database (models table)                                │
└─────────────────────────────────────────────────────────────┘
```

## Components

### 1. MCP Admin Server

**Location**: `modules/mcp_servers/admin/`

**Purpose**: Provide tools for system agents to maintain infrastructure

**Tools**:

- **`update_model_capabilities`**: Update capability data after research
  - Input: `{provider, model, capabilities, verification_url}`
  - Output: `{success, updated_fields, audit_log_id}`
  - Side effects: Updates YAML, creates audit log

- **`validate_provider_config`**: Check provider configuration health
  - Input: `{provider, ecosystem_id?}`
  - Output: `{valid, issues[], warnings[]}`
  - Side effects: None (read-only)

- **`sync_models_from_api`**: Fetch latest models from provider API
  - Input: `{provider, ecosystem_id}`
  - Output: `{synced_count, new_models[], deprecated_models[]}`
  - Side effects: Updates database models table

- **`run_health_check`**: Comprehensive ecosystem health check
  - Input: `{ecosystem_id}`
  - Output: `{health_score, issues[], recommendations[]}`
  - Side effects: Creates health report

- **`audit_capability_changes`**: Review recent capability updates
  - Input: `{days, provider?}`
  - Output: `{changes[], sources[], verification_status[]}`
  - Side effects: None (read-only)

**Resources** (MCP protocol resources that can be read):

- `canonical_capabilities://gemini/gemini-1.5-flash` → YAML data
- `provider_configs://openai` → Provider configuration
- `audit_logs://admin/capabilities/2025-09` → Change history

### 2. Admin Agent

**Location**: `modules/agents/system/admin_agent.py`

**Configuration**:
```yaml
name: "System Admin Agent"
provider: "openai"  # Or whichever provider is most reliable
model: "gpt-4o"
tools:
  - tavily_search_tool  # For researching docs
  - mcp_admin_server    # For system operations
instructions: |
  You are a system administrator agent responsible for maintaining 
  the LaborForge platform infrastructure. Your primary tasks:
  
  1. Research latest model capabilities from official documentation
  2. Update capability data with verification URLs
  3. Validate provider configurations
  4. Monitor system health
  
  Always cite your sources and include verification URLs.
  Be conservative with capabilities - if unsure, mark as false.
```

### 3. Scheduled Tasks

**Location**: `modules/tasks/capability_research.py`

**Task: Model Capability Research**

```python
@task(schedule="weekly", priority="low")
async def research_model_capabilities(context: TaskContext):
    """
    Research latest model capabilities from official docs.
    
    This task uses the admin agent to:
    1. Search for "[provider] model capabilities function calling"
    2. Parse official documentation
    3. Update canonical_capabilities.yaml via MCP tools
    4. Generate audit report
    """
    admin_agent = get_system_agent("admin")
    
    providers = ["gemini", "openai", "anthropic", "mistral"]
    
    for provider in providers:
        prompt = f"""
        Research the latest model capabilities for {provider}.
        Focus on:
        - Which models support function calling / tool use
        - Context window sizes
        - Vision/audio capabilities
        
        Use official documentation only. Provide verification URLs.
        
        Update the capability data using the MCP admin tools.
        """
        
        result = await admin_agent.invoke(prompt)
        
        # Agent uses MCP tools internally to update data
        context.log_info(f"Updated {provider} capabilities: {result}")
```

## Data Flow

### Agent Research Flow

```
1. Scheduled Task Triggers
   └─> "Research gemini model capabilities"

2. Admin Agent Receives Task
   ├─> Uses Tavily Search: "gemini 1.5 flash function calling support site:cloud.google.com"
   ├─> Parses results
   └─> Determines: gemini-1.5-flash supports function calling

3. Agent Calls MCP Tool
   └─> update_model_capabilities(
         provider="gemini",
         model="gemini-1.5-flash",
         capabilities={function_calling: true, ...},
         verification_url="https://cloud.google.com/..."
       )

4. MCP Server Processes
   ├─> Validates input
   ├─> Updates canonical_capabilities.yaml
   ├─> Creates audit log
   └─> Returns success

5. Runtime Usage
   └─> Application queries get_capability_manager()
       ├─> Reads canonical_capabilities.yaml
       └─> Returns reliable capability data
```

### Fallback Hierarchy

```
Runtime Capability Query
├─> 1. Check canonical_capabilities.yaml (curated truth)
├─> 2. Check provider_overrides.yaml (pattern matching)
├─> 3. Check provider API response (dynamic)
└─> 4. Conservative defaults (assume no function calling)
```

## Implementation Phases

### Phase 1: Foundation ✅ (Current)
- [x] Create `CapabilityDataManager`
- [x] Seed `canonical_capabilities.yaml`
- [x] Create `provider_overrides.yaml`
- [ ] Integrate into conversation routing

### Phase 2: MCP Server
- [ ] Scaffold MCP admin server
- [ ] Implement `update_model_capabilities` tool
- [ ] Implement `validate_provider_config` tool
- [ ] Implement `audit_capability_changes` tool
- [ ] Add MCP resource endpoints

### Phase 3: Admin Agent
- [ ] Create system admin agent configuration
- [ ] Configure with Tavily + MCP tools
- [ ] Test manual invocations
- [ ] Refine prompts for accuracy

### Phase 4: Scheduled Tasks
- [ ] Create `capability_research` task
- [ ] Create `provider_health_check` task
- [ ] Add task monitoring/logging
- [ ] Configure schedules

### Phase 5: Expansion
- [ ] Add more MCP admin tools
- [ ] Create MCP servers for other domains (document management, user management)
- [ ] Allow agents to configure their own MCP servers
- [ ] Build MCP server marketplace/registry

## Security Considerations

1. **MCP Server Authorization**: Only system agents can access admin MCP tools
2. **Audit Logging**: All capability updates are logged with reasoning
3. **Manual Review**: Critical updates can require human approval
4. **Rollback**: Audit logs enable reverting bad updates
5. **Rate Limiting**: Prevent agent from making too many updates

## Integration with Existing Systems

### Conversation Routing

```python
# In modules/api/conversations.py
from modules.providers.capability_data import get_capability_manager

def should_use_native_streaming(enabled_tools, provider, model, db):
    if not enabled_tools:
        return True
    
    # Use capability manager instead of database query
    cap_mgr = get_capability_manager()
    capabilities = cap_mgr.get_model_capabilities(provider, model)
    
    if not capabilities.supports_function_calling:
        logger.info(
            f"Model {provider}/{model} does not support function calling "
            f"(source: {capabilities.source}); using native streaming"
        )
        return True
    
    # Model supports function calling, use agent pipeline
    return False
```

### Model Discovery

```python
# In modules/providers/gemini_direct.py
from modules.providers.capability_data import get_capability_manager

def list_models(self):
    models = []
    cap_mgr = get_capability_manager()
    
    for model in self._client.models.list():
        # Get curated capabilities (more reliable than heuristics)
        capabilities_info = cap_mgr.get_model_capabilities(
            provider="gemini",
            model_name=model.name,
            provider_api_data=self._extract_capabilities(model)
        )
        
        model_info = {
            "name": model.name,
            "capabilities": [
                cap for cap, supported in {
                    "function_calling": capabilities_info.supports_function_calling,
                    "streaming": capabilities_info.supports_streaming,
                    "vision": capabilities_info.supports_vision,
                }.items() if supported
            ],
            "metadata": {
                "source": capabilities_info.source,
                "verification_url": capabilities_info.verification_url
            }
        }
        models.append(model_info)
    
    return models
```

## Future Enhancements

1. **Multi-Agent Collaboration**: Admin agent delegates to specialist agents
2. **Continuous Learning**: Agent improves prompts based on update success rate
3. **Provider-Specific Agents**: Dedicated agents for each provider
4. **Community Contributions**: Users can suggest capability updates
5. **A/B Testing**: Test capability assumptions in production

## Success Metrics

- **Accuracy**: % of capability data verified by official docs
- **Freshness**: Days since last update per provider
- **Coverage**: % of models with complete capability data
- **Automation**: % of updates made by agent vs manual
- **Error Reduction**: Decrease in "function calling not supported" errors

---

**Next Steps**: Implement Phase 2 (MCP Server scaffolding)
