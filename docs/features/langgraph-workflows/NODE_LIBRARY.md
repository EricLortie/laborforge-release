# LangGraph Workflow Node Library

## Overview

This document defines all 20+ node types available in LaborForge's visual workflow editor. Each node type maps to a LangGraph node function and includes:

- **Purpose**: What the node does
- **Config Schema**: Required and optional configuration
- **Input State**: What state keys the node reads
- **Output State**: What state keys the node writes
- **Example**: Visual and code representation

## Node Categories

1. **Triggers** (4) - Start workflow execution
2. **Data Sources** (5) - Fetch data from various sources
3. **Agent Actions** (3) - Interact with AI agents
4. **Transformations** (4) - Process and transform data
5. **I/O Operations** (4) - Read/write files and APIs
6. **Control Flow** (4) - Conditional logic and loops
7. **System Operations** (3) - System-level actions

---

## 1. Trigger Nodes

### 1.1 Schedule Trigger

**Purpose**: Start workflow on a cron schedule

**Config Schema**:
```typescript
{
  type: "schedule_trigger",
  config: {
    cron: string,           // Cron expression (e.g., "0 2 * * *")
    timezone: string,       // Timezone (e.g., "UTC", "America/New_York")
    enabled: boolean        // Enable/disable schedule
  }
}
```

**Output State**:
- `triggered_at`: Timestamp of trigger
- `trigger_type`: "scheduled"

**Example**:
```python
class ScheduleTriggerNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        return {
            "state": {
                "triggered_at": datetime.utcnow().isoformat(),
                "trigger_type": "scheduled"
            }
        }
```

---

### 1.2 Manual Trigger

**Purpose**: User-initiated workflow execution

**Config Schema**:
```typescript
{
  type: "manual_trigger",
  config: {
    require_confirmation: boolean,
    confirmation_message: string?
  }
}
```

**Output State**:
- `triggered_by_user_id`: User who triggered
- `trigger_type`: "manual"

---

### 1.3 Webhook Trigger

**Purpose**: Start workflow from external HTTP webhook

**Config Schema**:
```typescript
{
  type: "webhook_trigger",
  config: {
    webhook_url: string,          // Generated webhook URL
    authentication: {
      type: "none" | "api_key" | "hmac",
      secret?: string
    },
    payload_validation: {
      schema?: object               // JSON schema for validation
    }
  }
}
```

**Output State**:
- `webhook_payload`: Parsed webhook data
- `webhook_headers`: Request headers
- `trigger_type`: "webhook"

---

### 1.4 Event Trigger

**Purpose**: React to internal system events

**Config Schema**:
```typescript
{
  type: "event_trigger",
  config: {
    event_type: string,            // e.g., "document.uploaded", "agent.completed"
    filter?: {
      [key: string]: any           // Filter event data
    }
  }
}
```

**Output State**:
- `event_data`: Event payload
- `event_timestamp`: When event occurred
- `trigger_type`: "event"

---

## 2. Data Source Nodes

### 2.1 File Storage Read

**Purpose**: Read file from configured storage provider

**Config Schema**:
```typescript
{
  type: "file_storage_read",
  config: {
    file_path: string,             // Path or {{state.file_path}}
    encoding: "utf-8" | "binary",
    output_key: string             // State key to write content
  }
}
```

**Input State**:
- `file_path` (if template used)

**Output State**:
- `[output_key]`: File content
- `file_metadata`: { size, mime_type, modified_at }

**Example**:
```python
class FileStorageReadNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.services.file_storage_service import FileStorageService
        
        file_path = self.config["file_path"]
        # Interpolate state variables
        if "{{state." in file_path:
            file_path = self._interpolate(file_path, state)
        
        service = FileStorageService()
        content = await service.read_file(
            ecosystem_id=state.ecosystem_id,
            file_path=file_path
        )
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: content,
                "file_metadata": {
                    "path": file_path,
                    "size": len(content)
                }
            }
        }
```

---

### 2.2 Vector Search

**Purpose**: Query vector database for similar content

**Config Schema**:
```typescript
{
  type: "vector_search",
  config: {
    collection_name: string,       // ChromaDB collection
    query: string,                 // Query text or {{state.query}}
    n_results: number,             // Number of results (default: 5)
    filter?: object,               // Metadata filters
    output_key: string             // State key to write results
  }
}
```

**Input State**:
- `query` (if template used)

**Output State**:
- `[output_key]`: Array of search results with scores

**Example**:
```python
class VectorSearchNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.services.vector_service import VectorService
        
        query = self._interpolate(self.config["query"], state)
        
        service = VectorService()
        results = await service.search(
            ecosystem_id=state.ecosystem_id,
            collection_name=self.config["collection_name"],
            query_text=query,
            n_results=self.config.get("n_results", 5),
            filter_dict=self.config.get("filter")
        )
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: results
            }
        }
```

---

### 2.3 HTTP Request

**Purpose**: Make HTTP API call

**Config Schema**:
```typescript
{
  type: "http_request",
  config: {
    method: "GET" | "POST" | "PUT" | "DELETE" | "PATCH",
    url: string,                   // Can include {{state.var}}
    headers?: {
      [key: string]: string        // Can include {{env.VAR}}
    },
    body?: string | object,        // Request body
    timeout: number,               // Timeout in seconds (default: 30)
    output_key: string             // State key to write response
  }
}
```

**Input State**:
- Any state variables referenced in URL, headers, or body

**Output State**:
- `[output_key]`: Response data
- `http_status`: HTTP status code
- `http_headers`: Response headers

**Example**:
```python
class HTTPRequestNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        import aiohttp
        
        method = self.config["method"]
        url = self._interpolate(self.config["url"], state)
        headers = {
            k: self._interpolate(v, state)
            for k, v in self.config.get("headers", {}).items()
        }
        body = self.config.get("body")
        
        async with aiohttp.ClientSession() as session:
            async with session.request(
                method=method,
                url=url,
                headers=headers,
                json=body if isinstance(body, dict) else None,
                data=body if isinstance(body, str) else None,
                timeout=aiohttp.ClientTimeout(total=self.config.get("timeout", 30))
            ) as response:
                data = await response.json()
                
                output_key = self.config["output_key"]
                
                return {
                    "state": {
                        output_key: data,
                        "http_status": response.status,
                        "http_headers": dict(response.headers)
                    }
                }
```

---

### 2.4 Database Query

**Purpose**: Execute SQL query against PostgreSQL

**Config Schema**:
```typescript
{
  type: "database_query",
  config: {
    query_type: "select" | "insert" | "update" | "delete" | "raw_sql",
    table?: string,                // For select/insert/update/delete
    columns?: string[],            // Columns to select
    conditions?: {
      [column: string]: any        // WHERE conditions
    },
    values?: {
      [column: string]: any        // INSERT/UPDATE values
    },
    raw_query?: string,            // For raw_sql type
    output_key: string             // State key to write results
  }
}
```

**Output State**:
- `[output_key]`: Query results
- `rows_affected`: Number of rows affected (for INSERT/UPDATE/DELETE)

**Example**:
```python
class DatabaseQueryNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from sqlalchemy import text
        
        query_type = self.config["query_type"]
        
        if query_type == "raw_sql":
            sql = self._interpolate(self.config["raw_query"], state)
        else:
            sql = self._build_query(query_type, self.config)
        
        # Execute query
        result = await self.db.execute(text(sql))
        
        if query_type == "select":
            rows = [dict(row) for row in result.fetchall()]
            return {
                "state": {
                    self.config["output_key"]: rows
                }
            }
        else:
            return {
                "state": {
                    self.config["output_key"]: result.rowcount,
                    "rows_affected": result.rowcount
                }
            }
```

---

### 2.5 File System Scan

**Purpose**: List files in a directory

**Config Schema**:
```typescript
{
  type: "file_system_scan",
  config: {
    directory: string,             // Directory path
    pattern?: string,              // Glob pattern (e.g., "*.py")
    recursive: boolean,            // Scan subdirectories
    respect_gitignore: boolean,    // Respect .gitignore rules
    output_key: string             // State key to write file list
  }
}
```

**Output State**:
- `[output_key]`: Array of file paths
- `scan_stats`: { total_files, total_size, directories }

---

## 3. Agent Action Nodes

### 3.1 Agent Call

**Purpose**: Send message to an agent and get response

**Config Schema**:
```typescript
{
  type: "agent_call",
  config: {
    agent_id: number | "{{state.agent_id}}",
    message: string,               // Can include {{state.var}}
    temperature?: number,          // Override agent temperature
    tools?: string[],              // Override agent tools
    output_key: string             // State key to write response
  }
}
```

**Input State**:
- Any state variables referenced in message

**Output State**:
- `[output_key]`: Agent response content
- `agent_metadata`: { model_used, tokens_used, execution_time }

**Example**:
```python
class AgentCallNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.agents.service import AgentService
        
        agent_id = self.config["agent_id"]
        if isinstance(agent_id, str) and "{{state." in agent_id:
            agent_id = self._interpolate(agent_id, state)
        
        message = self._interpolate(self.config["message"], state)
        
        service = AgentService()
        response = await service.call_agent(
            agent_id=int(agent_id),
            ecosystem_id=state.ecosystem_id,
            message=message,
            temperature=self.config.get("temperature"),
            override_tools=self.config.get("tools")
        )
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: response["content"],
                "agent_metadata": {
                    "model_used": response.get("model"),
                    "tokens_used": response.get("tokens"),
                    "execution_time": response.get("duration_ms")
                }
            }
        }
```

---

### 3.2 Tool Call

**Purpose**: Execute a registered tool directly

**Config Schema**:
```typescript
{
  type: "tool_call",
  config: {
    tool_name: string,             // Registered tool name
    arguments: {
      [key: string]: any           // Tool arguments (can use {{state.var}})
    },
    output_key: string             // State key to write result
  }
}
```

**Input State**:
- Any state variables referenced in arguments

**Output State**:
- `[output_key]`: Tool execution result

**Example**:
```python
class ToolCallNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.tools.registry import ToolRegistry
        
        tool_name = self.config["tool_name"]
        arguments = {
            k: self._interpolate(v, state) if isinstance(v, str) else v
            for k, v in self.config["arguments"].items()
        }
        
        registry = ToolRegistry()
        tool = registry.get_tool(tool_name)
        
        result = await tool.ainvoke(arguments)
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: result
            }
        }
```

---

### 3.3 Multi-Agent Debate

**Purpose**: Orchestrate debate between multiple agents

**Config Schema**:
```typescript
{
  type: "multi_agent_debate",
  config: {
    topic: string,                 // Debate topic (can use {{state.topic}})
    agents: number[],              // Agent IDs
    moderator_agent_id?: number,   // Optional moderator
    max_rounds: number,            // Maximum debate rounds (default: 3)
    quality_threshold: number,     // Stop if quality > threshold (0-1)
    output_key: string             // State key to write final synthesis
  }
}
```

**Input State**:
- `topic` (if template used)

**Output State**:
- `[output_key]`: Final synthesized conclusion
- `debate_transcript`: Array of all agent responses
- `debate_rounds`: Number of rounds completed

**Example**:
```python
class MultiAgentDebateNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.agents.service import AgentService
        
        topic = self._interpolate(self.config["topic"], state)
        agent_ids = self.config["agents"]
        max_rounds = self.config.get("max_rounds", 3)
        quality_threshold = self.config.get("quality_threshold", 0.8)
        
        service = AgentService()
        transcript = []
        
        for round_num in range(max_rounds):
            # Each agent responds
            for agent_id in agent_ids:
                context = "\n\n".join([
                    f"{msg['agent']}: {msg['content']}"
                    for msg in transcript[-3:]  # Last 3 messages
                ])
                
                response = await service.call_agent(
                    agent_id=agent_id,
                    ecosystem_id=state.ecosystem_id,
                    message=f"Topic: {topic}\n\nPrevious discussion:\n{context}\n\nYour response:"
                )
                
                transcript.append({
                    "round": round_num + 1,
                    "agent": agent_id,
                    "content": response["content"]
                })
            
            # Check quality (if moderator configured)
            if self.config.get("moderator_agent_id"):
                quality = await self._evaluate_quality(
                    service, 
                    self.config["moderator_agent_id"],
                    state.ecosystem_id,
                    transcript
                )
                
                if quality >= quality_threshold:
                    break
        
        # Synthesize conclusion
        conclusion = await self._synthesize(
            service,
            self.config.get("moderator_agent_id", agent_ids[0]),
            state.ecosystem_id,
            transcript
        )
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: conclusion,
                "debate_transcript": transcript,
                "debate_rounds": round_num + 1
            }
        }
```

---

## 4. Transformation Nodes

### 4.1 Transform (Python/JS)

**Purpose**: Execute custom Python or JavaScript code

**Config Schema**:
```typescript
{
  type: "transform",
  config: {
    language: "python" | "javascript",
    script: string,                // Code to execute
    input_keys: string[],          // State keys to pass as input
    output_key: string             // State key to write result
  }
}
```

**Input State**:
- All keys listed in `input_keys`

**Output State**:
- `[output_key]`: Script return value

**Example**:
```python
class TransformNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        script = self.config["script"]
        input_keys = self.config["input_keys"]
        
        # Prepare input context
        context = {
            key: state.state.get(key)
            for key in input_keys
        }
        
        # Execute Python script
        if self.config["language"] == "python":
            result = self._execute_python(script, context)
        else:
            result = self._execute_javascript(script, context)
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: result
            }
        }
    
    def _execute_python(self, script: str, context: dict) -> Any:
        """Safely execute Python code"""
        # Use RestrictedPython or similar for safety
        local_vars = {"state": context}
        exec(script, {"__builtins__": {}}, local_vars)
        return local_vars.get("result")
```

---

### 4.2 Merge

**Purpose**: Combine multiple state values

**Config Schema**:
```typescript
{
  type: "merge",
  config: {
    strategy: "union" | "concat" | "merge",
    input_keys: string[],          // State keys to merge
    output_key: string             // State key to write merged result
  }
}
```

**Example**:
```python
class MergeNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        input_keys = self.config["input_keys"]
        strategy = self.config["strategy"]
        
        values = [state.state.get(key) for key in input_keys]
        
        if strategy == "concat":
            # Concatenate arrays
            result = []
            for v in values:
                if isinstance(v, list):
                    result.extend(v)
        elif strategy == "merge":
            # Merge dicts
            result = {}
            for v in values:
                if isinstance(v, dict):
                    result.update(v)
        else:  # union
            # Union of unique items
            result = list(set(sum(values, [])))
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: result
            }
        }
```

---

### 4.3 Filter

**Purpose**: Filter array based on condition

**Config Schema**:
```typescript
{
  type: "filter",
  config: {
    input_key: string,             // Array to filter
    condition: {
      field: string,               // Field to check
      operator: "==" | "!=" | ">" | "<" | "in" | "contains",
      value: any                   // Comparison value
    },
    output_key: string             // State key to write filtered array
  }
}
```

---

### 4.4 Map

**Purpose**: Transform each item in an array

**Config Schema**:
```typescript
{
  type: "map",
  config: {
    input_key: string,             // Array to map over
    transform: string,             // Python/JS expression
    output_key: string             // State key to write transformed array
  }
}
```

---

## 5. I/O Operation Nodes

### 5.1 File Write

**Purpose**: Write content to file storage

**Config Schema**:
```typescript
{
  type: "file_write",
  config: {
    file_path: string,             // Destination path
    content: string,               // Content to write or {{state.content}}
    mode: "overwrite" | "append",
    create_vectorization_task: boolean,  // Auto-vectorize after write
    output_key: string             // State key to write file info
  }
}
```

**Example**:
```python
class FileWriteNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        from modules.services.file_storage_service import FileStorageService
        
        file_path = self.config["file_path"]
        content = self._interpolate(self.config["content"], state)
        mode = self.config.get("mode", "overwrite")
        
        service = FileStorageService()
        result = await service.write_file(
            ecosystem_id=state.ecosystem_id,
            file_path=file_path,
            content=content,
            mode=mode
        )
        
        # Create vectorization task if requested
        if self.config.get("create_vectorization_task"):
            await service.create_vectorization_task(
                ecosystem_id=state.ecosystem_id,
                file_id=result["file_id"]
            )
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: {
                    "file_id": result["file_id"],
                    "file_path": file_path,
                    "size": len(content)
                }
            }
        }
```

---

### 5.2 Email Send

**Purpose**: Send email via configured provider

**Config Schema**:
```typescript
{
  type: "email_send",
  config: {
    to: string[],                  // Recipient emails
    subject: string,               // Email subject (can use {{state.var}})
    body: string,                  // Email body (supports markdown)
    attachments?: string[],        // File paths from storage
    output_key: string             // State key to write send result
  }
}
```

---

### 5.3 API Response

**Purpose**: Return response to API caller (for webhook workflows)

**Config Schema**:
```typescript
{
  type: "api_response",
  config: {
    status_code: number,           // HTTP status code
    body: object | string,         // Response body (can use {{state.var}})
    headers?: {
      [key: string]: string
    }
  }
}
```

---

### 5.4 Log Event

**Purpose**: Write to system logs

**Config Schema**:
```typescript
{
  type: "log_event",
  config: {
    level: "debug" | "info" | "warning" | "error",
    message: string,               // Log message (can use {{state.var}})
    metadata?: object              // Additional structured data
  }
}
```

---

## 6. Control Flow Nodes

### 6.1 Conditional

**Purpose**: Branch execution based on condition

**Config Schema**:
```typescript
{
  type: "conditional",
  config: {
    condition: {
      field: string,               // State key to check (e.g., "state.quality")
      operator: "==" | "!=" | ">" | "<" | ">=" | "<=",
      value: any                   // Comparison value
    },
    routes: {
      true: string,                // Node ID if condition is true
      false: string                // Node ID if condition is false
    }
  }
}
```

**Note**: This node uses LangGraph's `add_conditional_edges()` functionality.

---

### 6.2 Loop

**Purpose**: Repeat nodes for each item in array

**Config Schema**:
```typescript
{
  type: "loop",
  config: {
    input_key: string,             // Array to iterate
    loop_nodes: string[],          // Node IDs to execute for each item
    item_key: string,              // State key to store current item
    output_key: string             // State key to accumulate results
  }
}
```

---

### 6.3 Parallel

**Purpose**: Execute multiple branches simultaneously

**Config Schema**:
```typescript
{
  type: "parallel",
  config: {
    branches: string[],            // Node IDs to execute in parallel
    wait_for_all: boolean,         // Wait for all or return on first
    merge_results: boolean,        // Merge all outputs into single state key
    output_key?: string            // State key if merge_results is true
  }
}
```

**Note**: Uses LangGraph's `Send` API for fan-out pattern.

---

### 6.4 Wait

**Purpose**: Pause execution for specified duration

**Config Schema**:
```typescript
{
  type: "wait",
  config: {
    duration_seconds: number | string,  // Seconds or {{state.wait_time}}
    reason?: string                     // Optional reason for waiting
  }
}
```

---

## 7. System Operation Nodes

### 7.1 System Action

**Purpose**: Execute system-level operations

**Config Schema**:
```typescript
{
  type: "system_action",
  config: {
    action: "reload_config" | "clear_cache" | "trigger_task",
    target: string,                // Specific target (e.g., "model_metadata")
    params?: object,               // Additional parameters
    output_key: string             // State key to write action result
  }
}
```

**Example**:
```python
class SystemActionNode(WorkflowNode):
    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        action = self.config["action"]
        target = self.config["target"]
        
        if action == "reload_config":
            result = await self._reload_config(target)
        elif action == "clear_cache":
            result = await self._clear_cache(target)
        elif action == "trigger_task":
            result = await self._trigger_task(target, self.config.get("params", {}))
        else:
            raise ValueError(f"Unknown system action: {action}")
        
        output_key = self.config["output_key"]
        
        return {
            "state": {
                output_key: result
            }
        }
    
    async def _reload_config(self, target: str) -> dict:
        """Reload configuration file"""
        if target == "model_metadata":
            from modules.providers.model_metadata import _metadata_manager
            _metadata_manager._load_yaml()
            return {"reloaded": True, "target": target}
        # Add other reload targets...
```

---

### 7.2 Cache Operation

**Purpose**: Read/write to workflow cache

**Config Schema**:
```typescript
{
  type: "cache_operation",
  config: {
    operation: "get" | "set" | "delete",
    cache_key: string,             // Cache key (can use {{state.var}})
    value?: any,                   // Value to set (for "set" operation)
    ttl?: number,                  // TTL in seconds (for "set" operation)
    output_key: string             // State key to write cached value (for "get")
  }
}
```

---

### 7.3 Database Transaction

**Purpose**: Execute multiple DB operations atomically

**Config Schema**:
```typescript
{
  type: "database_transaction",
  config: {
    operations: Array<{
      type: "insert" | "update" | "delete",
      table: string,
      values?: object,
      conditions?: object
    }>,
    output_key: string             // State key to write transaction result
  }
}
```

---

## Node Registry

All nodes are registered in a central registry:

```python
# modules/workflows/nodes/__init__.py

from modules.workflows.nodes.triggers import (
    ScheduleTriggerNode,
    ManualTriggerNode,
    WebhookTriggerNode,
    EventTriggerNode
)
from modules.workflows.nodes.data_sources import (
    FileStorageReadNode,
    VectorSearchNode,
    HTTPRequestNode,
    DatabaseQueryNode,
    FileSystemScanNode
)
from modules.workflows.nodes.agents import (
    AgentCallNode,
    ToolCallNode,
    MultiAgentDebateNode
)
from modules.workflows.nodes.transformations import (
    TransformNode,
    MergeNode,
    FilterNode,
    MapNode
)
from modules.workflows.nodes.io import (
    FileWriteNode,
    EmailSendNode,
    APIResponseNode,
    LogEventNode
)
from modules.workflows.nodes.control import (
    ConditionalNode,
    LoopNode,
    ParallelNode,
    WaitNode
)
from modules.workflows.nodes.system import (
    SystemActionNode,
    CacheOperationNode,
    DatabaseTransactionNode
)


NODE_REGISTRY = {
    # Triggers
    "schedule_trigger": ScheduleTriggerNode,
    "manual_trigger": ManualTriggerNode,
    "webhook_trigger": WebhookTriggerNode,
    "event_trigger": EventTriggerNode,
    
    # Data Sources
    "file_storage_read": FileStorageReadNode,
    "vector_search": VectorSearchNode,
    "http_request": HTTPRequestNode,
    "database_query": DatabaseQueryNode,
    "file_system_scan": FileSystemScanNode,
    
    # Agent Actions
    "agent_call": AgentCallNode,
    "tool_call": ToolCallNode,
    "multi_agent_debate": MultiAgentDebateNode,
    
    # Transformations
    "transform": TransformNode,
    "merge": MergeNode,
    "filter": FilterNode,
    "map": MapNode,
    
    # I/O
    "file_write": FileWriteNode,
    "email_send": EmailSendNode,
    "api_response": APIResponseNode,
    "log_event": LogEventNode,
    
    # Control Flow
    "conditional": ConditionalNode,
    "loop": LoopNode,
    "parallel": ParallelNode,
    "wait": WaitNode,
    
    # System
    "system_action": SystemActionNode,
    "cache_operation": CacheOperationNode,
    "database_transaction": DatabaseTransactionNode,
}
```

## Usage in Workflow Compiler

```python
from modules.workflows.nodes import NODE_REGISTRY

# In compiler
node_class = NODE_REGISTRY[node_type]
node = node_class(node_id, node_config)
graph.add_node(node_id, node.to_langgraph_node())
```

## Next Steps

1. Implement each node class in `modules/workflows/nodes/`
2. Add unit tests for each node type
3. Create ReactFlow components for visual editor
4. Document example workflows using these nodes

