# Tool Selection Issue - Agent Calling Wrong Tools

**Date**: 2025-10-10  
**Issue**: Agent calls `tavily_search_tool` instead of `sync_models_from_provider`  
**Status**: Under Investigation  
**Severity**: Medium (Task fails but doesn't crash)

---

## Symptoms

### Test Case: Weekly Model Sync Task
**Expected Behavior**:
1. Call `get_system_stats` to get baseline
2. Call `sync_models_from_provider` for each provider
3. Call `save_agent_memory` to store results

**Actual Behavior**:
1. Call `tavily_search_tool` with query "OpenRouter list of models November 2025"
2. Tool enforcement detects wrong tools
3. Agent retries but again uses wrong tools
4. Task completes with hallucinated response

---

## Evidence from Logs (2025-10-10 01:40)

### 1. Tools Are Available ✅
```
Creating LangGraph agent for Admin Agent with ... tools [
  'tavily_search_tool',
  ...
  'sync_models_from_provider',  # ✅ Present
  'get_system_stats',            # ✅ Present
  ...
]
```

### 2. Agent Chooses Wrong Tool ❌
```
WARNING: Using legacy execution for tool tavily_search_tool
INFO: Tavily search called with query: 'OpenRouter list of models November 2025'
```

### 3. Enforcement Fires Correctly ✅
```
🚨 TOOL ENFORCEMENT: User message requires tools but agent didn't call any!
```

---

## Root Cause Analysis

### Why Agent Chooses tavily_search_tool

#### 1. **Tool Familiarity Bias**
- `tavily_search_tool` is a common, well-known pattern
- LLMs have seen "search tool" in training data extensively
- `sync_models_from_provider` is domain-specific and unfamiliar

#### 2. **Semantic Confusion**
The workflow says:
```
"Synchronize model metadata from all configured providers"
```

The LLM interprets:
- "model metadata" → "information about models"
- "from providers" → "find on the internet"
- "synchronize" → "look up latest information"
- **Conclusion**: "Search the web for model information"

Instead of:
- "Synchronize" → "Call internal API sync function"

#### 3. **Tool Schema Ordering**
Tools are presented alphabetically or by registration order:
```
1. tavily_search_tool     (familiar, simple)
2. browser_tool           (familiar, simple)
3. wikipedia_tool         (familiar, simple)
...
10. sync_models_from_provider  (unfamiliar, complex)
11. get_system_stats           (unfamiliar, complex)
```

LLMs have recency bias - tools listed first are more likely to be chosen.

#### 4. **Model Limitations**
`openai/gpt-oss-120b` is a capable model, but:
- May not excel at complex tool selection
- May default to simpler patterns
- May not fully parse detailed instructions

---

## Solutions

### Option 1: **Switch to Stronger Model** (Recommended)
Use a model with better tool selection capabilities:

```yaml
# For Admin Agent doing complex tool workflows
agent:
  name: "Admin Agent"
  provider: "openrouter"
  model: "anthropic/claude-3.5-sonnet"  # or openai/gpt-4
  # OR
  model: "openrouter/deepseek-v3"
```

**Pros**:
- ✅ Immediate fix
- ✅ Better instruction following
- ✅ More accurate tool selection

**Cons**:
- ❌ Higher cost per request
- ❌ Potentially slower responses

---

### Option 2: **Dynamic Tool Loading** (Medium-term)
Implement the dynamic tool loader (see `DYNAMIC_TOOL_LOADING.md`):

```python
# Only load relevant tools for this workflow
loader.select_tools(workflow_instructions)
# Returns: ['get_system_stats', 'sync_models_from_provider', 'save_agent_memory']
# Does NOT include: ['tavily_search_tool', 'browser_tool', ...]
```

**Pros**:
- ✅ Removes irrelevant tools
- ✅ Forces correct tool selection
- ✅ Reduces token costs

**Cons**:
- ❌ Requires implementation (2 weeks)
- ❌ Adds complexity

---

### Option 3: **Improve Prompts** (Quick Fix)
Make tool names unmistakable in workflow:

**Current**:
```
1. PREPARATION PHASE:
   a. Call `get_system_stats` to establish baseline model counts
```

**Improved**:
```
1. PREPARATION PHASE:
   a. DO NOT use web search tools (tavily_search_tool, browser_tool)
   b. ONLY use the internal admin tool: `get_system_stats`
   c. Call `get_system_stats(include_details=True)` to get baseline counts
```

**Pros**:
- ✅ No code changes
- ✅ Immediate deployment
- ✅ Explicit instructions

**Cons**:
- ❌ Verbose prompts
- ❌ May not work for all cases
- ❌ Requires prompt engineering

---

### Option 4: **Tool Schema Enhancement**
Add examples to tool descriptions:

```python
@tool
def sync_models_from_provider(provider: str, ecosystem_id: int = 1) -> str:
    """
    Discover new models, update pricing for existing models, and mark deprecated ones.
    
    **Use this tool when you need to**:
    - Sync model lists from OpenRouter, OpenAI, Anthropic, Google
    - Update model pricing in the database
    - Discover new models from a provider
    
    **Do NOT use this tool for**:
    - Web research about models (use tavily_search_tool instead)
    - General information lookups
    
    **Example usage**:
    sync_models_from_provider(provider="openrouter", ecosystem_id=1)
    
    Args:
        provider: Provider name (openrouter, openai, anthropic, google, groq)
        ecosystem_id: Ecosystem ID (default: 1)
    """
```

**Pros**:
- ✅ Better tool clarity
- ✅ Prevents confusion
- ✅ Helps model understand when to use tool

**Cons**:
- ❌ Increases token usage
- ❌ Requires updates to all MCP admin tools

---

### Option 5: **Tool Filtering UI** (Long-term)
Allow users to disable irrelevant tools per agent:

```yaml
agent:
  name: "Admin Agent"
  tools:
    enabled:
      - sync_models_from_provider
      - get_system_stats
      - save_agent_memory
    disabled:
      - tavily_search_tool   # Not needed for this agent
      - browser_tool
      - wikipedia_tool
```

**Pros**:
- ✅ User control
- ✅ Prevents wrong tool selection
- ✅ Reduces token costs

**Cons**:
- ❌ Requires UI implementation
- ❌ Requires user configuration

---

## Recommended Action Plan

### Immediate (Today)
**Use Option 1 + Option 3**:

1. **Switch Admin Agent to Claude 3.5 Sonnet**:
   ```sql
   UPDATE agents 
   SET provider = 'openrouter', model = 'anthropic/claude-3.5-sonnet'
   WHERE name = 'Admin Agent' AND ecosystem_id = 1;
   ```

2. **Enhance workflow prompts** with explicit tool exclusions

3. **Test again**

---

### Short-term (This Week)
**Implement Option 4**:
- Enhance MCP admin tool descriptions
- Add examples and use cases
- Add "Do NOT use for" sections

---

### Medium-term (Next Sprint)
**Implement Option 2**:
- Dynamic tool loading (DYNAMIC_TOOL_LOADING.md)
- Context-aware tool selection
- Automatic filtering of irrelevant tools

---

## Testing Strategy

### Test 1: Stronger Model
```bash
# Update agent model
UPDATE agents SET model = 'anthropic/claude-3.5-sonnet' WHERE id = 1;

# Trigger task
POST /api/scheduler/tasks/{task_id}/trigger

# Expected: Agent calls sync_models_from_provider
# Success criteria: See "Processing 4 valid tool calls: ['sync_models_from_provider', ...]" in logs
```

### Test 2: Enhanced Prompts
```python
# Update workflow in seed_complete_database.py
message = """
DO NOT use web search tools (tavily_search_tool, browser_tool, wikipedia_tool).
ONLY use internal admin tools (sync_models_from_provider, get_system_stats).

1. Call `get_system_stats(include_details=True)`
2. Call `sync_models_from_provider(provider="openrouter")`
...
"""
```

### Test 3: Tool Filtering
```python
# In agent config, disable unnecessary tools
agent_config['tools'] = [
    'sync_models_from_provider',
    'get_system_stats',
    'save_agent_memory',
    'recall_agent_memory'
    # Removed: tavily_search_tool, browser_tool, etc.
]
```

---

## Success Criteria

### Must Have
- ✅ Agent calls `sync_models_from_provider` (not `tavily_search_tool`)
- ✅ Agent calls `get_system_stats` for baseline
- ✅ Agent calls `save_agent_memory` for results
- ✅ Task duration 30-60+ seconds (real API calls)
- ✅ Database updated with new/updated models

### Nice to Have
- ✅ No tool enforcement warnings
- ✅ Complete 6-phase analysis
- ✅ Memory saved for future reference

---

## Related Issues
- [v0.9.30] MCP Admin Tools Not Available (RESOLVED)
- [v0.9.28] Tool Usage Enforcement (IMPLEMENTED)
- [v0.9.27] LangGraph Routing Fix (RESOLVED)

---

## References
- [Dynamic Tool Loading Architecture](../architecture/DYNAMIC_TOOL_LOADING.md)
- [Agent Prompt Engineering Report](../features/AGENT_PROMPT_ENGINEERING_REPORT.md)
- [Changelog](../project-management/version-control/CHANGELOG.md)

