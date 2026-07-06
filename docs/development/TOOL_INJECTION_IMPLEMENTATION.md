# Dynamic Tool Injection Implementation

## Overview

This document describes the implementation of dynamic tool name injection into agent prompts, ensuring agents explicitly know which tools are available and removing ambiguity about tool selection.

## Problem Statement

Previously, agents received tools through multiple sources (native tools, MCP tools, ADP tools) with no explicit indication in their prompts about which tools were available. This led to:
- Ambiguity about tool names (legacy `create_summary` vs MCP `mcp_1_create_summary`)
- Agents not knowing which tools they could use
- Workflow extraction functions failing to find tool calls due to name mismatches

## Solution

### 1. Dynamic Tool Injection into Prompts

**File**: `modules/agents/unified_agent.py`

Added `_inject_tool_names_into_instructions()` method that:
- Runs after all tools are loaded (native, MCP, ADP)
- Dynamically appends available tool names to agent instructions
- Creates an "Available Tools" section in the prompt
- Only injects if section doesn't already exist (prevents duplication)

**Implementation**:
```python
def _inject_tool_names_into_instructions(self):
    """Dynamically inject available tool names into agent instructions."""
    if not self.langchain_tools:
        return
    
    instructions = self.agent_config.get("instructions", "")
    
    # Skip if already present
    if "## Available Tools" in instructions:
        return
    
    # Get final list of tool names (after all filtering)
    tool_names = sorted([tool.name for tool in self.langchain_tools])
    
    # Append tool section
    tool_section = f"\n\n## Available Tools\n\nYou have access to these {len(tool_names)} tools: {tool_list_text}\n\n"
    tool_section += "**Important**: Use these tools as needed. Tool names are exact - use them exactly as listed above.\n"
    
    instructions += tool_section
    self.agent_config["instructions"] = instructions
```

### 2. Explicit Tool Filtering in Workflows

**File**: `modules/workflows/nodes/agents.py`

Updated `AgentCallNode` to:
- Accept explicit `tools` list in workflow YAML config
- Filter to only specified tools when provided
- Fall back to agent's default tools when not specified (backward compatible)

**Implementation**:
```python
# Filter tools if explicit list provided
if tools:
    explicit_tools = tools if isinstance(tools, list) else [tools]
    logger.info(f"Using explicit tool list: {explicit_tools}")
else:
    explicit_tools = agent.tools or []
    logger.info(f"Using agent's default tools: {explicit_tools}")

unified_agent = self._create_agent(
    ...,
    tools=explicit_tools
)
```

### 3. MCP Tool Filtering

**File**: `modules/agents/unified_agent.py`

Updated `_load_mcp_tools()` to:
- Filter MCP tools when explicit `tool_ids` list is provided
- Only include MCP tools whose names match the explicit list
- Include all MCP tools when `tool_ids` is empty (backward compatibility)

**Implementation**:
```python
if self.tool_ids:
    # Explicit tool list - filter MCP tools
    mcp_tools = [
        tool for tool in all_mcp_tools 
        if tool.name in self.tool_ids
    ]
else:
    # No explicit list - include all MCP tools
    mcp_tools = all_mcp_tools
```

### 4. Flexible Tool Name Matching

**File**: `modules/workflows/helpers.py`

Updated `extract_summary_data()` to:
- Handle both legacy `create_summary` and MCP tool names (`mcp_*_create_summary`)
- Log available tools when extraction fails for debugging

**Implementation**:
```python
# Find create_summary tool call (legacy or MCP)
for tool_call in tool_calls:
    tool_name = tool_call.get("tool") or tool_call.get("name")
    # Check for both legacy and MCP tool names
    if tool_name == "create_summary" or (tool_name and tool_name.endswith("_create_summary")):
        summary_tool_call = tool_call
        break
```

### 5. Workflow YAML Updates

**Files**: 
- `imports/system/workflows/document-summarization.yaml`
- `imports/system/workflows/conversation-analysis.yaml`

Added explicit `tools` lists to `agent_call` nodes:

```yaml
- id: call_summarizer
  type: agent_call
  data:
    config:
      agent_slug: summarizer
      ecosystem_id: '{{input.ecosystem_id}}'
      tools:  # ✅ EXPLICIT: Only these tools available
        - mcp_1_create_summary
        - mcp_1_get_summary
        - vector_search_documents_tool
      message: "..."
```

## Tool Filtering Behavior

### When Explicit Tools List is Provided

1. **Native Tools**: Only tools in the explicit list that exist in `available_tools` are loaded
2. **MCP Tools**: Only MCP tools whose names match the explicit list are loaded
3. **Tool Injection**: Only the filtered tools appear in the "Available Tools" section
4. **Agent Prompt**: Agent sees exactly which tools are available

### When No Explicit Tools List (Backward Compatibility)

1. **Native Tools**: Agent's default tools from `agent.tools` are used
2. **MCP Tools**: All MCP tools available to the agent are loaded
3. **Tool Injection**: All available tools appear in the "Available Tools" section

## Benefits

1. **No Ambiguity**: Agents explicitly see which tools are available in their prompt
2. **Context-Aware**: Different workflows can specify different tool sets
3. **Dynamic**: Tool list is built at runtime, not hardcoded
4. **Flexible**: Works with or without explicit tool lists
5. **Debuggable**: Logs show exactly which tools were injected

## Testing Checklist

- [ ] Tool names appear in agent prompts
- [ ] Agents use correct tool names (MCP tools when specified)
- [ ] `extract_summary_data()` correctly identifies tool calls (legacy and MCP)
- [ ] Workflow YAML explicit tool lists work correctly
- [ ] Backward compatibility maintained (agents without explicit tools still work)
- [ ] MCP tool filtering works when explicit list provided
- [ ] Tool injection doesn't duplicate existing tool sections

## Files Modified

1. `modules/agents/unified_agent.py` - Added tool injection method, updated MCP tool filtering
2. `modules/workflows/nodes/agents.py` - Added explicit tool filtering logic
3. `modules/workflows/helpers.py` - Updated tool name matching
4. `imports/system/workflows/document-summarization.yaml` - Added explicit tools list
5. `imports/system/workflows/conversation-analysis.yaml` - Added explicit tools list

