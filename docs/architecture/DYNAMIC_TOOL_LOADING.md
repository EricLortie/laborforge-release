# Dynamic Tool Loading Architecture

**Version**: 1.0.0  
**Date**: 2025-10-10  
**Status**: Proposed  
**Related**: MCP Server Integration, Token Optimization

---

## Executive Summary

Implement intelligent, context-aware tool loading to reduce token consumption, improve response times, and decrease cognitive load on LLMs. This system will analyze task context and dynamically load only relevant tools instead of binding all available tools to every agent invocation.

---

## Problem Statement

### Current State
- **All tools loaded for every invocation** (~15-20 tools per agent)
- **High token cost**: Tool schemas consume 500-1000 tokens per invocation
- **Cognitive overhead**: LLMs must parse and consider irrelevant tools
- **Slower responses**: More tools = more processing time
- **No context awareness**: Tools loaded regardless of task type

### Example Inefficiency
```python
# Current: Daily Health Check task
tools = ['tavily_search_tool', 'browser_tool', 'wikipedia_tool',  # Not needed
         'vector_upload_document_tool', 'vector_search_documents_tool',  # Not needed
         'sync_models_from_provider', 'update_model_capabilities',  # Not needed
         'get_system_stats',  # ✅ ONLY THIS IS NEEDED
         'save_agent_memory', 'recall_agent_memory']  # Maybe needed
```

**Result**: 15 tool schemas sent when only 1-3 are relevant.

---

## Solution: Context-Aware Dynamic Tool Loading

### Core Concept
Analyze the task/workflow and load only tools explicitly required or likely to be used.

### Analysis Methods

#### 1. **Workflow Parsing** (Primary)
Parse structured workflow instructions to extract required tools:

```python
# Input workflow:
"""
MODEL SYNC WORKFLOW:
1. Call `get_system_stats` to establish baseline
2. Call `sync_models_from_provider` for each provider
3. Call `save_agent_memory` with results
"""

# Extracted tools:
required_tools = [
    'get_system_stats',
    'sync_models_from_provider',
    'save_agent_memory'
]
```

**Detection Patterns**:
- Direct mentions: `Call \`tool_name\``
- Tool categories: `"use web search"` → `['tavily_search_tool', 'browser_tool']`
- Phase requirements: `"SYNC PHASE"` → sync-related tools
- Historical patterns: Tasks with similar titles used X tools

#### 2. **Task Type Classification** (Secondary)
Map task types to common tool sets:

```python
TASK_TYPE_TOOLS = {
    "health_check": ['get_system_stats', 'recall_agent_memory', 'save_agent_memory'],
    "model_sync": ['sync_models_from_provider', 'get_system_stats', 'save_agent_memory', 
                   'recall_agent_memory', 'tavily_search_tool'],
    "research": ['tavily_search_tool', 'browser_tool', 'wikipedia_tool', 
                 'save_agent_memory'],
    "data_analysis": ['vector_search_documents_tool', 'vector_get_similar_documents_tool',
                      'vector_synthesize_knowledge_tool'],
}
```

#### 3. **Agent Role Analysis** (Tertiary)
Some agent roles naturally require specific tools:

```python
ROLE_BASED_TOOLS = {
    "admin_agent": ['get_system_stats', 'audit_model_changes', 'validate_provider_config'],
    "data_retriever": ['vector_search_documents_tool', 'vector_list_documents_tool'],
    "researcher": ['tavily_search_tool', 'browser_tool', 'wikipedia_tool'],
}
```

#### 4. **Historical Usage** (Learning)
Track which tools are actually used for similar tasks:

```sql
-- Track tool usage per task type
SELECT tool_name, COUNT(*) as usage_count
FROM tool_usage_history
WHERE task_type = 'model_sync'
GROUP BY tool_name
ORDER BY usage_count DESC
LIMIT 10;
```

---

## Architecture Design

### Component Overview

```
┌─────────────────────────────────────────────────────────────┐
│                    Unified Agent                            │
│  ┌───────────────────────────────────────────────────────┐ │
│  │         Dynamic Tool Loader                           │ │
│  │  ┌──────────────┐  ┌──────────────┐  ┌─────────────┐│ │
│  │  │   Workflow   │  │  Task Type   │  │    Agent    ││ │
│  │  │    Parser    │  │  Classifier  │  │Role Analyzer││ │
│  │  └──────┬───────┘  └──────┬───────┘  └──────┬──────┘│ │
│  │         │                 │                  │        │ │
│  │         └─────────────────┴──────────────────┘        │ │
│  │                           │                           │ │
│  │                  ┌────────▼────────┐                  │ │
│  │                  │  Tool Selector  │                  │ │
│  │                  └────────┬────────┘                  │ │
│  │                           │                           │ │
│  │              ┌────────────▼────────────┐              │ │
│  │              │   Tool Registry Query   │              │ │
│  │              │  (Available + MCP)      │              │ │
│  │              └────────────┬────────────┘              │ │
│  │                           │                           │ │
│  │              ┌────────────▼────────────┐              │ │
│  │              │    Bind Selected Tools  │              │ │
│  │              │    to LLM Instance      │              │ │
│  │              └─────────────────────────┘              │ │
│  └───────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
```

### New Module: `modules/agents/dynamic_tool_loader.py`

```python
class DynamicToolLoader:
    """
    Intelligently loads tools based on task context.
    
    Reduces token consumption by analyzing:
    - Workflow instructions (explicit tool mentions)
    - Task type patterns
    - Agent role requirements
    - Historical usage data
    """
    
    def __init__(self, ecosystem_id: int, agent_id: int):
        self.ecosystem_id = ecosystem_id
        self.agent_id = agent_id
        self.tool_registry = get_tool_registry_manager(SessionLocal())
        
    async def select_tools(
        self,
        workflow_instructions: str,
        task_type: Optional[str] = None,
        agent_role: Optional[str] = None,
        fallback_to_all: bool = True
    ) -> List[str]:
        """
        Select relevant tools based on context.
        
        Args:
            workflow_instructions: The task/workflow description
            task_type: Optional explicit task type (e.g., "health_check")
            agent_role: Optional agent role (e.g., "admin_agent")
            fallback_to_all: If true, return all tools if analysis fails
            
        Returns:
            List of tool IDs to load
        """
        selected_tools = set()
        
        # 1. Parse workflow for explicit tool mentions
        explicit_tools = self._parse_workflow_tools(workflow_instructions)
        selected_tools.update(explicit_tools)
        
        # 2. Add task-type-specific tools
        if task_type:
            type_tools = self._get_task_type_tools(task_type)
            selected_tools.update(type_tools)
        
        # 3. Add role-based tools
        if agent_role:
            role_tools = self._get_role_based_tools(agent_role)
            selected_tools.update(role_tools)
        
        # 4. Always include memory tools for continuity
        memory_tools = ['save_agent_memory', 'recall_agent_memory', 'list_agent_memories']
        selected_tools.update(memory_tools)
        
        # 5. If no tools selected and fallback enabled, return all
        if not selected_tools and fallback_to_all:
            logger.warning(f"No tools selected for agent {self.agent_id}, falling back to all")
            return await self._get_all_available_tools()
        
        # 6. Validate all selected tools are available
        available_tools = await self._get_all_available_tools()
        valid_tools = [t for t in selected_tools if t in available_tools]
        
        logger.info(
            f"Dynamic tool selection: {len(valid_tools)} tools loaded "
            f"(explicit={len(explicit_tools)}, type={len(type_tools if task_type else [])}, "
            f"role={len(role_tools if agent_role else [])})"
        )
        
        return valid_tools
    
    def _parse_workflow_tools(self, workflow: str) -> Set[str]:
        """Extract tool names mentioned in workflow instructions."""
        import re
        
        tools = set()
        
        # Pattern 1: Backtick mentions: `tool_name`
        backtick_pattern = r'`([a-z_]+(?:_tool)?)`'
        tools.update(re.findall(backtick_pattern, workflow))
        
        # Pattern 2: "Call tool_name" or "Use tool_name"
        call_pattern = r'(?:call|use|invoke)\s+([a-z_]+(?:_tool)?)'
        tools.update(re.findall(call_pattern, workflow.lower()))
        
        # Pattern 3: Tool category mentions
        if 'web search' in workflow.lower() or 'research' in workflow.lower():
            tools.update(['tavily_search_tool', 'browser_tool'])
        
        if 'vector' in workflow.lower() or 'document' in workflow.lower():
            tools.update([
                'vector_search_documents_tool',
                'vector_get_similar_documents_tool'
            ])
        
        return tools
    
    def _get_task_type_tools(self, task_type: str) -> Set[str]:
        """Get tools commonly used for a task type."""
        # This would be loaded from config/database in production
        return TASK_TYPE_TOOLS.get(task_type, set())
    
    def _get_role_based_tools(self, role: str) -> Set[str]:
        """Get tools required for an agent role."""
        return ROLE_BASED_TOOLS.get(role, set())
    
    async def _get_all_available_tools(self) -> List[str]:
        """Get all available tools for this ecosystem."""
        # Use existing workflow_nodes logic
        from modules.tools.workflow_nodes import ToolWorkflowNodes
        workflow_nodes = ToolWorkflowNodes(self.ecosystem_id)
        return workflow_nodes.get_available_tools()
```

---

## Integration Points

### 1. **UnifiedAgent Initialization**
Modify `modules/agents/unified_agent.py`:

```python
class UnifiedAgent:
    def __init__(self, agent_config: Dict[str, Any]):
        # ... existing code ...
        
        # NEW: Initialize dynamic tool loader
        self.dynamic_loader = DynamicToolLoader(
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_config.get("agent_id")
        )
        
        # NEW: Enable dynamic loading based on config
        self.use_dynamic_tools = agent_config.get("use_dynamic_tool_loading", True)
```

### 2. **invoke() Method**
Modify tool selection in `invoke()`:

```python
def invoke(self, input_text: str, **kwargs) -> str:
    """Invoke agent with dynamic tool loading."""
    
    # NEW: Dynamically select tools based on input
    if self.use_dynamic_tools:
        selected_tools = await self.dynamic_loader.select_tools(
            workflow_instructions=input_text,
            task_type=kwargs.get("task_type"),
            agent_role=self.agent_config.get("role")
        )
        
        # Create a temporary LLM instance with only selected tools
        langchain_tools = self.tool_adapter.create_langchain_tools(selected_tools)
        temp_llm_with_tools = self.llm.bind_tools(langchain_tools)
        
        # Use temp LLM for this invocation
        # ... rest of invoke logic ...
    else:
        # Use all tools (current behavior)
        temp_llm_with_tools = self.llm_with_tools
```

### 3. **Scheduled Tasks**
Update `modules/scheduler/__init__.py` to pass task metadata:

```python
async def _execute_agent_task(self, task: Task):
    """Execute agent task with dynamic tool selection."""
    # ... existing code ...
    
    # NEW: Pass task type for tool selection
    response = await _generate_agent_response(
        conversation=conversation,
        agent=agent,
        user_message=user_message,
        db=db,
        task_type=task.task_type,  # NEW
        task_category=task.task_category  # NEW
    )
```

---

## Configuration

### Agent-Level Configuration
Add to agent settings (database and YAML):

```yaml
agents:
  - name: "Admin Agent"
    use_dynamic_tool_loading: true  # Enable dynamic loading
    dynamic_tool_config:
      fallback_to_all: true  # If no tools selected, use all
      always_include:  # Always include these tools
        - save_agent_memory
        - recall_agent_memory
      max_tools: 10  # Never load more than N tools
```

### Ecosystem-Level Configuration
Add to `ecosystem_settings`:

```json
{
  "dynamic_tools": {
    "enabled": true,
    "default_fallback": true,
    "task_type_mappings": {
      "health_check": ["get_system_stats", "save_agent_memory"],
      "model_sync": ["sync_models_from_provider", "get_system_stats"]
    }
  }
}
```

---

## Performance Impact

### Token Savings
**Before** (All tools):
- 15 tools × 60 tokens/schema = **900 tokens** per invocation
- 1000 invocations/day = **900,000 tokens/day**

**After** (3-5 relevant tools):
- 5 tools × 60 tokens/schema = **300 tokens** per invocation
- 1000 invocations/day = **300,000 tokens/day**

**Savings**: **67% reduction** in tool-related tokens

### Response Time Improvement
- Fewer tools → Less parsing → Faster decision-making
- **Estimated improvement**: 10-20% faster responses

### Cognitive Load Reduction
- LLM only considers relevant tools
- **Fewer hallucinations** of unavailable tools
- **Better tool selection accuracy**

---

## Implementation Phases

### Phase 1: Core Dynamic Loader (1 week)
- [ ] Create `DynamicToolLoader` class
- [ ] Implement workflow parsing
- [ ] Implement task type mappings
- [ ] Add configuration schema
- [ ] Unit tests

### Phase 2: Integration (1 week)
- [ ] Integrate with `UnifiedAgent`
- [ ] Update scheduled task execution
- [ ] Add agent-level config
- [ ] Add ecosystem-level config
- [ ] Integration tests

### Phase 3: Learning & Optimization (2 weeks)
- [ ] Add usage tracking
- [ ] Implement historical analysis
- [ ] Create tool usage dashboard
- [ ] Optimize tool selection algorithms
- [ ] A/B testing framework

### Phase 4: Advanced Features (2 weeks)
- [ ] MCP server integration (see MCP_SERVER_INTEGRATION.md)
- [ ] Multi-agent tool sharing patterns
- [ ] Tool recommendation engine
- [ ] Performance analytics

---

## Success Metrics

### Quantitative
- **Token reduction**: Target 50-70% for tool schemas
- **Response time**: Target 15% improvement
- **Tool selection accuracy**: Target 95% (correct tools loaded)

### Qualitative
- **Fewer tool hallucinations**
- **More focused agent responses**
- **Reduced "tool confusion" errors**

---

## Risks & Mitigation

### Risk 1: Under-Loading Tools
**Scenario**: Required tool not loaded, agent cannot complete task

**Mitigation**:
- `fallback_to_all=true` by default
- Whitelist of "always include" tools (memory tools)
- Monitoring and alerting on task failures

### Risk 2: Over-Complex Analysis
**Scenario**: Tool selection logic becomes expensive

**Mitigation**:
- Cache tool selections for similar workflows
- Simple regex-based parsing (no ML initially)
- Performance budget: <50ms for tool selection

### Risk 3: Breaking Existing Workflows
**Scenario**: Dynamic loading changes agent behavior

**Mitigation**:
- Feature flag: `use_dynamic_tool_loading` (default: false initially)
- Gradual rollout per agent
- Comprehensive testing suite

---

## Related Documents
- [MCP Server Integration](./MCP_SERVER_INTEGRATION.md) - External tool providers
- [Cascading Configuration](./CASCADING_CONFIG.md) - Configuration hierarchy
- [Agent Architecture](./AGENT_ARCHITECTURE.md) - Overall agent design

---

## Changelog
- **2025-10-10**: Initial design document

