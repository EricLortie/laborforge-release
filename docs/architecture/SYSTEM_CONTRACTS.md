# LaborForge System Contracts

> **Purpose**: Define explicit contracts between subsystems to prevent bugs caused by incompatible assumptions. This is the authoritative reference for cross-cutting concerns.

## Why This Document Exists

Multiple AI coding agents working on this codebase over months created **incompatible assumptions** between subsystems:

- Schema generation skipped params that context injection expected to inject
- Permission validation failed open (allowed access) on exceptions
- Silent error handlers masked real bugs for months
- Context (ecosystem_id, agent_id) was passed inconsistently

This document establishes **explicit contracts** that all code must follow.

---

## Contract 1: Security Fail-Closed

**Principle**: Security checks MUST fail closed (deny access) on system errors.

### Implementation

```python
# CORRECT: Fail-closed with explicit exception
def validate_permission(...) -> tuple[bool, str]:
    try:
        # ... validation logic ...
        return True/False, reason
    except Exception as e:
        logger.critical(f"Permission check failed: {e}")
        raise PermissionCheckError(f"System error: {e}") from e
        # Caller must handle exception - cannot silently continue

# WRONG: Fail-open on exceptions
def validate_permission(...) -> tuple[bool, str]:
    try:
        # ... validation logic ...
    except Exception as e:
        logger.error(f"Error: {e}")
        return True, None  # SECURITY VIOLATION - allows access on error
```

### Files Implementing This Contract

| File | Function | Status |
|------|----------|--------|
| `modules/mcp/tool_execution.py` | `validate_mcp_tool_permission()` | ✅ Implemented |
| `modules/mcp/tool_execution.py` | `validate_context_invariants()` | ✅ Implemented |
| `modules/api/dependencies.py` | `get_current_user()` | ⚠️ Needs review |
| `modules/activity_control/gates.py` | `check_activity_allowed()` | ⚠️ Needs review |

---

## Contract 2: Context Injection Must Be Signature-Aware

**Principle**: Never inject parameters into functions that can't accept them.

### Implementation

```python
import inspect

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

# CORRECT: Check signature before injection
if _func_accepts_param(original_func, "agent_id"):
    kwargs["agent_id"] = agent_id
return original_func(**kwargs)

# WRONG: Blind injection
kwargs["agent_id"] = agent_id  # May cause TypeError
return original_func(**kwargs)
```

### Files Implementing This Contract

| File | Function | Status |
|------|----------|--------|
| `modules/conversations/graph_factory.py` | `inject_agent_context()` | ✅ Implemented |
| `modules/conversations/graph_factory.py` | `_func_accepts_agent_id()` | ✅ Implemented |

---

## Contract 3: Ecosystem Context Invariants

**Principle**: Execution context must be validated for consistency before use.

### Invariants

1. **Agent-Ecosystem Match**: `ecosystem_id` must match `agent.ecosystem_id` (unless agent is system agent)
2. **User Membership**: If `user_id` provided, user must be member of `ecosystem_id`
3. **Conversation Ownership**: If `conversation_id` provided, conversation must belong to `ecosystem_id`

### Implementation

```python
# modules/mcp/tool_execution.py
def validate_context_invariants(
    agent_id: int,
    ecosystem_id: int,
    user_id: Optional[int] = None,
    conversation_id: Optional[int] = None
) -> tuple[bool, Optional[str]]:
    """Validate context is internally consistent."""

    agent = db.query(Agent).filter(Agent.id == agent_id).first()

    # System agents can operate in any ecosystem
    if not agent.is_platform_agent:
        if agent.ecosystem_id != ecosystem_id:
            return False, "Ecosystem mismatch"

    # ... additional validations ...
    return True, None
```

### Where Validation Must Occur

| Entry Point | Validation Required | Status |
|-------------|---------------------|--------|
| MCP tool execution (`_arun`) | Yes | ✅ Implemented |
| API endpoint handlers | Yes | ⚠️ Partial |
| Workflow node execution | Yes | ⚠️ Needs review |
| Background task execution | Yes | ⚠️ Needs review |

---

## Contract 4: Never Silently Catch Unexpected Arguments

**Principle**: TypeError for "unexpected keyword argument" indicates a real bug - don't mask it.

### Implementation

```python
# CORRECT: Re-raise unexpected argument errors
try:
    return func(**kwargs)
except TypeError as e:
    if "unexpected keyword argument" in str(e):
        logger.error(f"Bug detected: {e}")
        raise  # Propagate real bug
    # Fall back only for other TypeErrors
    return func(kwargs)

# WRONG: Silent fallback masks bugs
try:
    return func(**kwargs)
except TypeError:
    return func(kwargs)  # Hides "unexpected keyword argument" bugs
```

### Files Implementing This Contract

| File | Function | Status |
|------|----------|--------|
| `modules/conversations/graph_factory.py` | `make_wrapper()` (Gemini) | ✅ Implemented |
| `modules/conversations/graph_factory.py` | `make_wrapper()` (strict) | ✅ Implemented |
| `modules/conversations/schema_adapters.py` | `make_wrapper()` | ✅ Implemented |

---

## Contract 5: Tool Signature Patterns

**Principle**: Tools must declare their context needs through their signature.

### Valid Patterns

| Pattern | When to Use | Example |
|---------|-------------|---------|
| `**kwargs` | MCP tools that receive context | `async def tool(query: str, **kwargs)` |
| Explicit params | Native tools with specific needs | `def tool(query: str, agent_id: int = None)` |
| No params | Diagnostic/info tools | `lambda: get_status()` |
| InjectedState | LangGraph state tools | `def tool(state: Annotated[dict, InjectedState])` |

### Schema Generation Skips

The following parameters are intentionally skipped in schema generation (decorators.py):
- `self`
- `ctx`, `context`
- `kwargs`
- `ecosystem_id`, `agent_id`, `user_id`

These are injected at runtime, not provided by the LLM.

---

## Contract 6: Database Session Lifecycle

**Principle**: Sessions must have explicit lifecycle management with transaction boundaries.

### Implementation

```python
# CORRECT: Context manager with explicit scope
def execute_with_db():
    db = SessionLocal()
    try:
        result = db.query(...).first()
        db.commit()  # Explicit commit
        return result
    except Exception:
        db.rollback()  # Explicit rollback
        raise
    finally:
        db.close()  # Always close

# WRONG: Session leaks on early return
def execute_with_db():
    db = SessionLocal()
    if some_condition:
        return None  # SESSION LEAK - never closed
    result = db.query(...).first()
    db.close()
    return result
```

### Critical Sections Requiring Atomic Transactions

| Operation | Isolation Required | Files |
|-----------|-------------------|-------|
| Permission check + tool execution | Read Committed | `tool_execution.py` |
| Cascading config resolution | Read Committed | `cascading_config.py` |
| Tool discovery + cache update | Serializable | `tool_discovery.py` |

---

## Contract 7: MCP Client Manager Lifecycle

**Principle**: Singleton state must be visible and transitions must be safe.

### States

```
UNINITIALIZED → INITIALIZING → READY ⇄ SHUTTING_DOWN → SHUTDOWN
```

### Rules

1. `get_mcp_client_manager()` raises if state is SHUTTING_DOWN or SHUTDOWN
2. Initialization is thread-safe (single lock)
3. Shutdown waits for in-flight requests
4. State is queryable via `get_manager_state()`

### Files

- `modules/mcp/client_manager.py` - ⚠️ Needs implementation

---

## Contract 8: Tool Schema Validation

**Principle**: Tool schemas must be validated before storage and before execution.

### Validation Points

| Point | What to Validate | Action on Failure |
|-------|-----------------|-------------------|
| Discovery | Schema has required structure | Log warning, skip tool |
| Storage | Schema is JSON-serializable | Raise, don't store |
| Execution | Schema matches current server | Refresh schema, retry |

### Required Schema Properties

```json
{
  "type": "object",  // Required
  "properties": {},  // Required (may be empty)
  "required": []     // Optional
}
```

### Files

- `modules/mcp/tool_discovery.py` - ⚠️ Needs implementation
- `modules/mcp/tool_execution.py` - ⚠️ Needs implementation

---

## Contract 9: Async/Sync Boundaries

**Principle**: Thread creation for async/sync bridging must be controlled and context-preserving.

### Rules

1. **One thread per tool instance max** - Use semaphore to serialize
2. **Context must be copied before thread** - Don't rely on shared state
3. **Event loops are isolated** - Context vars don't cross loop boundaries
4. **Timeouts must coordinate** - Inner timeout < outer timeout

### Implementation

```python
class MCPToolWrapper:
    def __init__(self):
        self._execution_lock = threading.Lock()  # Serialize executions

    def _run(self, **kwargs):
        with self._execution_lock:  # Only one execution at a time
            # Copy context before thread
            context = {
                'ecosystem_id': self.ecosystem_id,
                'agent_id': self.agent_id
            }
            # ... execute in thread with context ...
```

### Files

- `modules/mcp/tool_execution.py` - ⚠️ Needs implementation

---

## Verification Checklist

Before merging code that touches these systems, verify:

- [ ] Security checks fail closed on exceptions
- [ ] Context injection checks function signatures
- [ ] No silent TypeError fallbacks for unexpected arguments
- [ ] Ecosystem context validated before tool execution
- [ ] Database sessions have explicit lifecycle
- [ ] Async/sync boundaries preserve context

---

## Historical Context

These contracts were established after discovering that:

1. **Tool context injection bug** - `list_available_tools` lambda couldn't accept injected `agent_id`
2. **Permission fail-open bug** - Any database error silently allowed tool access
3. **Silent error handlers** - Multiple layers caught and swallowed TypeErrors
4. **Ecosystem context leakage** - Mismatched ecosystem_id wasn't detected

The root cause was multiple AI agents building subsystems over months with incompatible assumptions.

---

## Related Documents

- `docs/architecture/TOOL_CONTEXT_CONTRACT.md` - Detailed tool context injection rules
- `docs/architecture/MCP_SERVER_AUDIT.md` - MCP server standardization plan
- `docs/troubleshooting/MCP_TOOL_DISCOVERY_FIX.md` - Tool discovery issues
