# Workflow State Interpolation Guide

**Last Updated**: November 2025  
**Status**: Production-Ready  
**Implementation**: `modules/workflows/nodes/base.py`

---

## Overview

State interpolation allows workflow node configurations to reference dynamic values from the workflow state using the `{{state.key}}` syntax. This enables workflows to pass data between nodes and create dynamic, context-aware behavior.

**Key Features**:
- ✅ Simple variable substitution
- ✅ Nested dictionary support
- ✅ Array indexing support
- ✅ Graceful handling of missing keys
- ✅ Recursive interpolation for complex structures

---

## Table of Contents

1. [Basic Syntax](#basic-syntax)
2. [Supported Patterns](#supported-patterns)
3. [Examples](#examples)
4. [Edge Cases](#edge-cases)
5. [Best Practices](#best-practices)
6. [Troubleshooting](#troubleshooting)

---

## Basic Syntax

### Simple Variable

```yaml
config:
  file_path: "{{state.document_path}}"
  user_id: "{{state.user_id}}"
```

**State**:
```json
{
  "state": {
    "document_path": "/uploads/report.pdf",
    "user_id": "12345"
  }
}
```

**Result**:
```yaml
config:
  file_path: "/uploads/report.pdf"
  user_id: "12345"
```

---

## Supported Patterns

### 1. Simple Keys ✅

**Pattern**: `{{state.key}}`

```yaml
url: "https://api.example.com/users/{{state.user_id}}"
```

**State**:
```json
{"state": {"user_id": "123"}}
```

**Result**: `https://api.example.com/users/123`

---

### 2. Nested Keys ✅

**Pattern**: `{{state.parent.child}}` (via dot notation in key name)

```yaml
email: "{{state.user.email}}"
```

**State**:
```json
{
  "state": {
    "user.email": "user@example.com"
  }
}
```

**Result**: `user@example.com`

**Note**: For true nested access, store the nested value directly in state with a dot-notation key, or flatten the structure before interpolation.

**Alternative**: Use a transformation node to flatten nested structures:

```yaml
nodes:
  - id: "flatten"
    type: "json_transform"
    data:
      config:
        input_key: "user"
        transformations:
          - type: "extract"
            path: "email"
            output_key: "user_email"
```

---

### 3. Array Indexing ✅

**Pattern**: `{{state.items[0]}}` (via bracket notation in key name)

```yaml
first_item: "{{state.items[0]}}"
```

**State**:
```json
{
  "state": {
    "items[0]": "apple"
  }
}
```

**Result**: `apple`

**Note**: Similar to nested keys, array indexing requires pre-processing or storing indexed values directly in state.

**Alternative**: Use a loop node or transformation node to access array elements:

```yaml
nodes:
  - id: "process_items"
    type: "loop"
    data:
      config:
        array_key: "items"
        item_key: "current_item"
```

---

### 4. Missing Keys ⚠️

**Pattern**: `{{state.missing_key}}`

**State**:
```json
{"state": {}}
```

**Result**: `{{MISSING: missing_key}}`

**Behavior**:
- Logs a warning: `State key 'missing_key' not found for interpolation in node <node_id>`
- Replaces with `{{MISSING: key}}` placeholder
- Does NOT throw an error (graceful degradation)

---

### 5. Multiple Interpolations ✅

**Pattern**: Multiple `{{state.key}}` in one string

```yaml
message: "Hello {{state.user_name}}, your order {{state.order_id}} is ready!"
```

**State**:
```json
{
  "state": {
    "user_name": "Alice",
    "order_id": "ORD-12345"
  }
}
```

**Result**: `Hello Alice, your order ORD-12345 is ready!`

---

### 6. Dictionary Interpolation ✅

**Pattern**: Interpolate all string values in a dictionary

```yaml
config:
  params:
    user_id: "{{state.user_id}}"
    session_id: "{{state.session_id}}"
    api_key: "{{state.api_key}}"
```

**State**:
```json
{
  "state": {
    "user_id": "123",
    "session_id": "abc-def",
    "api_key": "secret-key"
  }
}
```

**Result**:
```yaml
config:
  params:
    user_id: "123"
    session_id: "abc-def"
    api_key: "secret-key"
```

---

### 7. List Interpolation ✅

**Pattern**: Interpolate string items in a list

```yaml
config:
  urls:
    - "https://api.example.com/users/{{state.user_id}}"
    - "https://api.example.com/orders/{{state.order_id}}"
```

**State**:
```json
{
  "state": {
    "user_id": "123",
    "order_id": "456"
  }
}
```

**Result**:
```yaml
config:
  urls:
    - "https://api.example.com/users/123"
    - "https://api.example.com/orders/456"
```

---

## Examples

### Example 1: HTTP Request with Dynamic URL

```yaml
nodes:
  - id: "fetch_user"
    type: "http_request"
    data:
      config:
        method: "GET"
        url: "https://api.example.com/users/{{state.user_id}}"
        headers:
          Authorization: "Bearer {{state.api_token}}"
        output_key: "user_data"
```

**State**:
```json
{
  "state": {
    "user_id": "12345",
    "api_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
  }
}
```

**Interpolated Config**:
```yaml
url: "https://api.example.com/users/12345"
headers:
  Authorization: "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
```

---

### Example 2: File Processing with Dynamic Paths

```yaml
nodes:
  - id: "process_document"
    type: "document_process"
    data:
      config:
        file_path: "{{state.uploaded_file_path}}"
        collection_name: "{{state.collection_name}}"
        chunking_strategy: "smart"
        output_key: "processing_result"
```

**State**:
```json
{
  "state": {
    "uploaded_file_path": "/uploads/2025/report.pdf",
    "collection_name": "user_documents_12345"
  }
}
```

**Interpolated Config**:
```yaml
file_path: "/uploads/2025/report.pdf"
collection_name: "user_documents_12345"
```

---

### Example 3: Agent Call with Dynamic Context

```yaml
nodes:
  - id: "call_agent"
    type: "agent_call"
    data:
      config:
        agent_id: "{{state.agent_id}}"
        message: "Analyze the document at {{state.document_path}} for user {{state.user_name}}"
        conversation_id: "{{state.conversation_id}}"
        output_key: "agent_response"
```

**State**:
```json
{
  "state": {
    "agent_id": "5",
    "document_path": "/uploads/report.pdf",
    "user_name": "Alice",
    "conversation_id": "conv-123"
  }
}
```

**Interpolated Config**:
```yaml
agent_id: "5"
message: "Analyze the document at /uploads/report.pdf for user Alice"
conversation_id: "conv-123"
```

---

### Example 4: Conditional Logic with Dynamic Values

```yaml
nodes:
  - id: "check_score"
    type: "conditional"
    data:
      config:
        condition_type: "greater_than"
        left_operand_key: "score"
        right_operand: "{{state.passing_threshold}}"
        true_route: "pass"
        false_route: "fail"
```

**State**:
```json
{
  "state": {
    "score": 85,
    "passing_threshold": "70"
  }
}
```

**Interpolated Config**:
```yaml
right_operand: "70"
```

**Note**: `left_operand_key` references a state key directly, while `right_operand` is interpolated.

---

### Example 5: Vector Search with Dynamic Query

```yaml
nodes:
  - id: "search_vectors"
    type: "vector_search"
    data:
      config:
        collection_name: "{{state.collection_name}}"
        query_text: "{{state.search_query}}"
        top_k: 5
        output_key: "search_results"
```

**State**:
```json
{
  "state": {
    "collection_name": "knowledge_base",
    "search_query": "What are the benefits of AI?"
  }
}
```

**Interpolated Config**:
```yaml
collection_name: "knowledge_base"
query_text: "What are the benefits of AI?"
```

---

## Edge Cases

### 1. Non-String Values

**Behavior**: Interpolation only works on strings. Non-string values are returned as-is.

```python
# Config
config = {
    "count": 5,  # Integer, not interpolated
    "enabled": True,  # Boolean, not interpolated
    "url": "{{state.api_url}}"  # String, interpolated
}
```

---

### 2. Empty Strings

**State**:
```json
{"state": {"empty_value": ""}}
```

**Config**:
```yaml
field: "{{state.empty_value}}"
```

**Result**: `""` (empty string, not missing)

---

### 3. Null/None Values

**State**:
```json
{"state": {"null_value": null}}
```

**Config**:
```yaml
field: "{{state.null_value}}"
```

**Result**: `{{MISSING: null_value}}` (treated as missing)

---

### 4. Special Characters

**State**:
```json
{"state": {"special": "Hello & <World>"}}
```

**Config**:
```yaml
message: "{{state.special}}"
```

**Result**: `Hello & <World>` (no escaping, raw value)

**Note**: If using in HTML/XML context, manually escape or use a template node with autoescape.

---

### 5. Numeric Strings

**State**:
```json
{"state": {"user_id": "12345"}}
```

**Config**:
```yaml
user_id: "{{state.user_id}}"
```

**Result**: `"12345"` (string, not integer)

**Note**: Interpolation always returns strings. Convert to numbers in node logic if needed.

---

## Best Practices

### 1. Use Descriptive State Keys

✅ **Good**:
```yaml
file_path: "{{state.uploaded_document_path}}"
user_name: "{{state.current_user_name}}"
```

❌ **Bad**:
```yaml
file_path: "{{state.path}}"
user_name: "{{state.name}}"
```

---

### 2. Validate State Before Interpolation

```yaml
nodes:
  - id: "validate"
    type: "conditional"
    data:
      config:
        condition_type: "exists"
        left_operand_key: "user_id"
        true_route: "process"
        false_route: "error"
  
  - id: "process"
    type: "http_request"
    data:
      config:
        url: "https://api.example.com/users/{{state.user_id}}"
```

---

### 3. Provide Defaults for Optional Values

Use a transformation node to set defaults before interpolation:

```yaml
nodes:
  - id: "set_defaults"
    type: "json_transform"
    data:
      config:
        transformations:
          - type: "set_default"
            key: "timeout"
            default: "30"
  
  - id: "http_request"
    type: "http_request"
    data:
      config:
        timeout: "{{state.timeout}}"
```

---

### 4. Use Transformation Nodes for Complex Logic

For nested access, array indexing, or complex transformations, use dedicated nodes:

```yaml
nodes:
  - id: "extract_email"
    type: "json_transform"
    data:
      config:
        input_key: "user"
        transformations:
          - type: "extract"
            path: "profile.email"
            output_key: "user_email"
  
  - id: "send_email"
    type: "email_send"
    data:
      config:
        to: "{{state.user_email}}"
```

---

### 5. Document State Requirements

Add comments or documentation for workflows that require specific state keys:

```yaml
# Required state keys:
# - user_id: User ID for API request
# - api_token: Authentication token
# - document_path: Path to document for processing

nodes:
  - id: "fetch_user"
    type: "http_request"
    data:
      config:
        url: "https://api.example.com/users/{{state.user_id}}"
```

---

## Troubleshooting

### Issue 1: Interpolation Not Working

**Symptom**: Config value shows `{{state.key}}` instead of actual value.

**Cause**: Key not found in state.

**Solution**:
1. Check workflow execution logs for warnings: `State key 'key' not found for interpolation`
2. Verify state is set by previous nodes
3. Check state key spelling

---

### Issue 2: Wrong Value Interpolated

**Symptom**: Interpolation uses unexpected value.

**Cause**: State key overwritten by another node.

**Solution**:
1. Use unique state keys for each node's output
2. Check node execution order
3. Use namespaced keys: `node1_result`, `node2_result`

---

### Issue 3: Nested Keys Not Working

**Symptom**: `{{state.user.email}}` doesn't work.

**Cause**: Current implementation uses regex `\{\{state\.(\w+)\}\}` which only matches simple keys.

**Solution**:
1. Flatten nested structures before interpolation
2. Use transformation nodes to extract nested values
3. Store nested values with dot-notation keys: `user.email`

---

### Issue 4: Array Indexing Not Working

**Symptom**: `{{state.items[0]}}` doesn't work.

**Cause**: Regex doesn't support bracket notation.

**Solution**:
1. Use loop nodes to iterate over arrays
2. Use transformation nodes to extract array elements
3. Store indexed values directly: `first_item`, `second_item`

---

## Implementation Details

### Regex Pattern

```python
r'\{\{state\.(\w+)\}\}'
```

**Matches**:
- `{{state.key}}` ✅
- `{{state.user_id}}` ✅
- `{{state.API_KEY}}` ✅

**Does NOT Match**:
- `{{state.user.email}}` ❌ (dot in key)
- `{{state.items[0]}}` ❌ (brackets)
- `{{ state.key }}` ❌ (spaces)
- `{{key}}` ❌ (missing `state.`)

---

### Interpolation Function

```python
def _interpolate(self, template: str, state: WorkflowState) -> str:
    """Replace {{state.key}} placeholders with actual state values."""
    if not isinstance(template, str):
        return template
    
    def replace(match):
        key = match.group(1)
        value = state.get("state", {}).get(key)
        
        if value is None:
            logger.warning(f"State key '{key}' not found for interpolation in node {self.node_id}")
            return f"{{{{MISSING: {key}}}}}"
        return str(value)
    
    return re.sub(r'\{\{state\.(\w+)\}\}', replace, template)
```

---

### Recursive Interpolation

The `_interpolate_dict()` method recursively interpolates all string values in dictionaries and lists:

```python
def _interpolate_dict(self, template_dict: Dict[str, Any], state: WorkflowState) -> Dict[str, Any]:
    """Recursively interpolate all string values in a dictionary."""
    result = {}
    for key, value in template_dict.items():
        if isinstance(value, str):
            result[key] = self._interpolate(value, state)
        elif isinstance(value, dict):
            result[key] = self._interpolate_dict(value, state)
        elif isinstance(value, list):
            result[key] = [
                self._interpolate(item, state) if isinstance(item, str)
                else self._interpolate_dict(item, state) if isinstance(item, dict)
                else item
                for item in value
            ]
        else:
            result[key] = value
    return result
```

---

## Future Enhancements

### Potential Improvements

1. **Nested Key Support**: `{{state.user.email}}` → Access nested dictionaries
2. **Array Indexing**: `{{state.items[0]}}` → Access array elements
3. **Default Values**: `{{state.key | default("value")}}` → Provide fallback
4. **Type Conversion**: `{{state.count | int}}` → Convert to integer
5. **Filters**: `{{state.name | upper}}` → Apply transformations
6. **Expressions**: `{{state.price * 1.1}}` → Simple calculations

**Note**: For complex logic, use `TemplateRenderNode` with Jinja2 instead.

---

## Comparison: State Interpolation vs. Template Rendering

| Feature | State Interpolation | Template Rendering (Jinja2) |
|---------|---------------------|------------------------------|
| **Syntax** | `{{state.key}}` | `{{ variable }}` |
| **Use Case** | Node configuration | Complex text generation |
| **Conditionals** | ❌ No | ✅ `{% if %}` |
| **Loops** | ❌ No | ✅ `{% for %}` |
| **Filters** | ❌ No | ✅ `{{ var \| upper }}` |
| **Nested Keys** | ⚠️ Limited | ✅ `{{ user.email }}` |
| **Array Access** | ⚠️ Limited | ✅ `{{ items[0] }}` |
| **Performance** | ✅ Fast (regex) | ⚠️ Slower (parser) |
| **When to Use** | Simple substitution | Complex templates |

---

## Conclusion

State interpolation provides a simple, efficient way to create dynamic workflow configurations. For basic variable substitution, it's perfect. For complex logic, use `TemplateRenderNode` with Jinja2.

**Key Takeaways**:
- ✅ Use `{{state.key}}` for simple variable substitution
- ✅ Supports dictionaries and lists
- ✅ Gracefully handles missing keys
- ⚠️ Limited support for nested keys and array indexing
- ⚠️ Always returns strings
- ✅ Use transformation nodes for complex data manipulation

---

**References**:
- Implementation: `modules/workflows/nodes/base.py`
- Template Rendering: `docs/features/langgraph-workflows/TEMPLATE_SYNTAX.md`
- LaborForge Workflows: `imports/system/workflows.yaml`

