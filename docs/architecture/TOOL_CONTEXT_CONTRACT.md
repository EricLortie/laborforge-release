# Tool Context Injection Contract

> **Purpose**: Define the contract for how tools receive execution context (agent_id, ecosystem_id, user_id, conversation_id) to prevent signature mismatches between tool definitions and context injection layers.

## Background

This document exists because multiple AI coding agents working on this codebase over time created **incompatible assumptions** about tool context handling:

1. **Schema generation** (decorators.py) explicitly skips context params from schemas
2. **Context injection** (graph_factory.py) was blindly injecting params into all tools
3. **Error handlers** silently caught TypeErrors, masking the conflicts

This led to tools failing with errors like:
```
TypeError: GraphFactory._get_agent_tools.<locals>.<lambda>() got an unexpected keyword argument 'agent_id'
```

## The Contract

### Rule 1: Context Injection Must Be Signature-Aware

The `inject_agent_context` function in `graph_factory.py` MUST check if a function accepts a parameter before injecting it. Use `inspect.signature` to verify:

```python
def _func_accepts_param(func, param_name: str) -> bool:
    """Check if function accepts a specific parameter or **kwargs."""
    try:
        sig = inspect.signature(func)
        for name, param in sig.parameters.items():
            if name == param_name:
                return True
            if param.kind == inspect.Parameter.VAR_KEYWORD:
                return True
        return False
    except (ValueError, TypeError):
        return False
```

### Rule 2: Tools Declare Their Context Needs

Tools that need context have two options:

#### Option A: Accept `**kwargs` (Recommended for MCP Tools)
```python
async def my_tool(query: str, **kwargs) -> str:
    agent_id = kwargs.get("agent_id")
    ecosystem_id = kwargs.get("ecosystem_id")
    # ... use context
```

#### Option B: Explicit Parameters (Recommended for Native Tools)
```python
async def my_tool(
    query: str,
    agent_id: Optional[int] = None,
    ecosystem_id: Optional[int] = None
) -> str:
    # ... use context
```

### Rule 3: No-Argument Tools Are Valid

Tools with no parameters (like `list_available_tools`) are valid and MUST NOT have context injected:

```python
# VALID - no arguments needed
func=lambda: _list_available_tools()

# The injection layer checks the signature and skips injection
```

### Rule 4: Schema Generation Skips Context Params

The `_generate_input_schema` function in `decorators.py` intentionally skips these parameters:
- `self`
- `ctx`, `context`
- `kwargs`
- `ecosystem_id`, `agent_id`, `user_id`

This is correct because:
1. The LLM doesn't provide these values
2. They are injected at runtime by the execution layer
3. Including them in schemas would confuse the LLM

### Rule 5: Never Silently Catch TypeError for Unexpected Arguments

Tool wrappers MUST NOT silently convert `TypeError` to a fallback call. The pattern:

```python
# BAD - masks real bugs
try:
    return func(**kwargs)
except TypeError:
    return func(kwargs)  # Silent fallback
```

Should be:

```python
# GOOD - only fallback for signature mismatches, not unexpected args
try:
    return func(**kwargs)
except TypeError as e:
    if "unexpected keyword argument" in str(e):
        raise  # Real bug - don't mask it
    return func(kwargs)  # Fallback for other TypeErrors
```

## Tool Types and Context Handling

| Tool Type | Context Source | Signature Pattern |
|-----------|---------------|-------------------|
| MCPToolWrapper | Class fields (`self.agent_id`) | `_arun(self, **kwargs)` |
| StructuredTool (native) | Injection layer | `func(**kwargs)` or explicit params |
| StructuredTool (diagnostic) | Closure capture | `lambda: ...` (no injection) |
| TODO_TOOLS | InjectedState | `func(state: Annotated[dict, InjectedState])` |

## Testing Requirements

Any PR that modifies tool execution MUST include tests that verify:

1. Tools with no parameters can be invoked without TypeError
2. Tools with explicit `agent_id` param receive the injected value
3. Tools with `**kwargs` receive all injected context
4. Tools without context params are not broken by injection

## Files Implementing This Contract

- `modules/conversations/graph_factory.py` - `inject_agent_context()` and `_func_accepts_agent_id()`
- `modules/conversations/schema_adapters.py` - `make_wrapper()` with TypeError handling
- `modules/mcp_servers/_framework/decorators.py` - `_generate_input_schema()`
- `modules/mcp/tool_execution.py` - `MCPToolWrapper._arun()`

## Historical Context

This contract was established after discovering that the `list_available_tools` diagnostic tool was broken because:
1. It was defined as a no-argument lambda
2. The `inject_agent_context` function blindly injected `agent_id`
3. Silent TypeError handlers masked the error for months

The fix involved:
1. Adding signature inspection to `inject_agent_context`
2. Removing silent TypeError fallbacks for "unexpected keyword argument" errors
3. Documenting this contract for future development
