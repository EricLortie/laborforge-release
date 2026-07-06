# Example: Model Metadata Analysis Workflow

## Overview

This workflow automatically fetches model lists from multiple LLM providers, analyzes their capabilities using an AI agent, and updates the system's model metadata configuration file. It replaces the existing hardcoded task with a visual, user-configurable workflow.

## Use Case

**Problem**: Model capabilities (function calling, vision, context windows, pricing) change frequently. Manually updating model metadata is tedious and error-prone.

**Solution**: Automated weekly workflow that:
1. Fetches latest model lists from OpenRouter and OpenAI
2. Uses Admin Agent to analyze capabilities
3. Formats results as YAML
4. Writes to `/app/config/model_metadata.yaml`
5. Triggers system config reload
6. Logs update for audit trail

## Visual Workflow

```
┌─────────────────┐
│ Schedule        │
│ Trigger         │
│ (Weekly Sun 2AM)│
└────────┬────────┘
         │
         ▼
┌─────────────────────────────────────────┐
│        Parallel HTTP Requests           │
│  ┌───────────────┐  ┌────────────────┐  │
│  │ Fetch         │  │ Fetch          │  │
│  │ OpenRouter    │  │ OpenAI         │  │
│  │ Models        │  │ Models         │  │
│  └───────┬───────┘  └────────┬───────┘  │
└──────────┴──────────────────┬───────────┘
                              │
                              ▼
                    ┌─────────────────┐
                    │ Merge Results   │
                    │ (Union)         │
                    └────────┬────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │ Agent Call      │
                    │ (Admin Agent)   │
                    │ Analyze         │
                    │ Capabilities    │
                    └────────┬────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │ Transform       │
                    │ (Format YAML)   │
                    └────────┬────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │ File Write      │
                    │ (config/...)    │
                    └────────┬────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │ System Action   │
                    │ (Reload Config) │
                    └────────┬────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │ Database Query  │
                    │ (Log Update)    │
                    └────────┬────────┘
                             │
                             ▼
                    ┌─────────────────┐
                    │ End             │
                    └─────────────────┘
```

## ReactFlow Definition

```json
{
  "name": "Model Metadata Analysis & Update",
  "slug": "model-metadata-weekly",
  "description": "Fetches latest model info from providers, analyzes capabilities, updates YAML config",
  "schedule_cron": "0 2 * * 0",
  "nodes": [
    {
      "id": "start",
      "type": "schedule_trigger",
      "position": { "x": 250, "y": 0 },
      "data": {
        "label": "Weekly Trigger",
        "type": "schedule_trigger",
        "config": {
          "cron": "0 2 * * 0",
          "timezone": "UTC",
          "enabled": true
        }
      }
    },
    {
      "id": "fetch_openrouter",
      "type": "http_request",
      "position": { "x": 100, "y": 120 },
      "data": {
        "label": "Fetch OpenRouter Models",
        "type": "http_request",
        "config": {
          "method": "GET",
          "url": "https://openrouter.ai/api/v1/models",
          "headers": {
            "Authorization": "Bearer {{env.OPENROUTER_API_KEY}}"
          },
          "timeout": 30,
          "output_key": "openrouter_models"
        }
      }
    },
    {
      "id": "fetch_openai",
      "type": "http_request",
      "position": { "x": 400, "y": 120 },
      "data": {
        "label": "Fetch OpenAI Models",
        "type": "http_request",
        "config": {
          "method": "GET",
          "url": "https://api.openai.com/v1/models",
          "headers": {
            "Authorization": "Bearer {{env.OPENAI_API_KEY}}"
          },
          "timeout": 30,
          "output_key": "openai_models"
        }
      }
    },
    {
      "id": "merge_sources",
      "type": "merge",
      "position": { "x": 250, "y": 240 },
      "data": {
        "label": "Combine All Models",
        "type": "merge",
        "config": {
          "strategy": "concat",
          "input_keys": ["openrouter_models", "openai_models"],
          "output_key": "all_models"
        }
      }
    },
    {
      "id": "analyze_agent",
      "type": "agent_call",
      "position": { "x": 250, "y": 360 },
      "data": {
        "label": "Analyze Model Capabilities",
        "type": "agent_call",
        "config": {
          "agent_id": 1,
          "message": "Analyze these models and determine capabilities:\n\nModels: {{state.all_models}}\n\nFor each model, determine:\n1. supports_function_calling (true/false)\n2. supports_vision (true/false)\n3. supports_streaming (true/false)\n4. max_tokens (integer)\n5. context_window (integer)\n6. cost_per_1k_input_tokens (float)\n7. cost_per_1k_output_tokens (float)\n\nUse your knowledge of LLM capabilities and the provider documentation.\n\nReturn as structured JSON array with format:\n[\n  {\n    \"provider\": \"openai\",\n    \"name\": \"gpt-4\",\n    \"supports_function_calling\": true,\n    \"supports_vision\": false,\n    \"supports_streaming\": true,\n    \"max_tokens\": 8192,\n    \"context_window\": 8192,\n    \"cost_per_1k_input_tokens\": 0.03,\n    \"cost_per_1k_output_tokens\": 0.06\n  }\n]",
          "temperature": 0.1,
          "output_key": "analyzed_models"
        }
      }
    },
    {
      "id": "transform_yaml",
      "type": "transform",
      "position": { "x": 250, "y": 480 },
      "data": {
        "label": "Convert to YAML Format",
        "type": "transform",
        "config": {
          "language": "python",
          "script": "import yaml\nimport json\n\nmodels = json.loads(state['analyzed_models'])\n\nyaml_structure = {'models': {}}\n\nfor model in models:\n    provider = model.get('provider', 'unknown')\n    model_name = model.get('name', 'unknown')\n    key = f\"{provider}/{model_name}\"\n    \n    yaml_structure['models'][key] = {\n        'capabilities': {\n            'function_calling': model.get('supports_function_calling', False),\n            'vision': model.get('supports_vision', False),\n            'streaming': model.get('supports_streaming', True)\n        },\n        'limits': {\n            'max_tokens': model.get('max_tokens', 4096),\n            'context_window': model.get('context_window', 8192)\n        },\n        'pricing': {\n            'input': model.get('cost_per_1k_input_tokens', 0),\n            'output': model.get('cost_per_1k_output_tokens', 0)\n        }\n    }\n\nresult = yaml.dump(yaml_structure, default_flow_style=False)",
          "input_keys": ["analyzed_models"],
          "output_key": "yaml_content"
        }
      }
    },
    {
      "id": "write_file",
      "type": "file_write",
      "position": { "x": 250, "y": 600 },
      "data": {
        "label": "Write to Config File",
        "type": "file_write",
        "config": {
          "file_path": "/app/config/model_metadata.yaml",
          "content": "{{state.yaml_content}}",
          "mode": "overwrite",
          "create_vectorization_task": false,
          "output_key": "file_written"
        }
      }
    },
    {
      "id": "reload_config",
      "type": "system_action",
      "position": { "x": 250, "y": 720 },
      "data": {
        "label": "Trigger Config Reload",
        "type": "system_action",
        "config": {
          "action": "reload_config",
          "target": "model_metadata",
          "output_key": "reload_result"
        }
      }
    },
    {
      "id": "log_success",
      "type": "database_query",
      "position": { "x": 250, "y": 840 },
      "data": {
        "label": "Log Update",
        "type": "database_query",
        "config": {
          "query_type": "insert",
          "table": "system_logs",
          "values": {
            "event": "model_metadata_updated",
            "timestamp": "{{now}}",
            "details": "Models analyzed and updated",
            "workflow_execution_id": "{{execution.id}}"
          },
          "output_key": "log_id"
        }
      }
    },
    {
      "id": "end",
      "type": "end",
      "position": { "x": 250, "y": 960 },
      "data": {
        "label": "Complete",
        "output_mapping": {
          "models_updated": "{{state.analyzed_models | length}}",
          "file_path": "/app/config/model_metadata.yaml",
          "success": true
        }
      }
    }
  ],
  "edges": [
    { "id": "e1", "source": "start", "target": "fetch_openrouter" },
    { "id": "e2", "source": "start", "target": "fetch_openai" },
    { "id": "e3", "source": "fetch_openrouter", "target": "merge_sources" },
    { "id": "e4", "source": "fetch_openai", "target": "merge_sources" },
    { "id": "e5", "source": "merge_sources", "target": "analyze_agent" },
    { "id": "e6", "source": "analyze_agent", "target": "transform_yaml" },
    { "id": "e7", "source": "transform_yaml", "target": "write_file" },
    { "id": "e8", "source": "write_file", "target": "reload_config" },
    { "id": "e9", "source": "reload_config", "target": "log_success" },
    { "id": "e10", "source": "log_success", "target": "end" }
  ]
}
```

## Expected Execution Flow

### 1. Schedule Trigger (Sunday 2:00 AM UTC)

**Output State**:
```json
{
  "triggered_at": "2025-10-06T02:00:00Z",
  "trigger_type": "scheduled"
}
```

---

### 2. Parallel HTTP Requests

**Node: fetch_openrouter**

Request:
```http
GET https://openrouter.ai/api/v1/models
Authorization: Bearer or_xxx...
```

Output State:
```json
{
  "openrouter_models": [
    {
      "id": "anthropic/claude-3-opus",
      "name": "Claude 3 Opus",
      "context_length": 200000,
      "pricing": {
        "prompt": "0.000015",
        "completion": "0.000075"
      }
    },
    // ... more models
  ],
  "http_status": 200
}
```

**Node: fetch_openai**

Request:
```http
GET https://api.openai.com/v1/models
Authorization: Bearer sk-xxx...
```

Output State:
```json
{
  "openai_models": [
    {
      "id": "gpt-4",
      "object": "model",
      "created": 1687882411,
      "owned_by": "openai"
    },
    // ... more models
  ],
  "http_status": 200
}
```

---

### 3. Merge Results

**Input**:
- `openrouter_models`: 150 models
- `openai_models`: 25 models

**Output State**:
```json
{
  "all_models": [
    // Combined array of 175 models
  ]
}
```

---

### 4. Agent Analysis

**Agent**: Admin Agent (ID: 1)

**Prompt**:
```
Analyze these models and determine capabilities:

Models: [175 models with IDs, names, pricing, context_length]

For each model, determine:
1. supports_function_calling (true/false)
2. supports_vision (true/false)
3. supports_streaming (true/false)
4. max_tokens (integer)
5. context_window (integer)
6. cost_per_1k_input_tokens (float)
7. cost_per_1k_output_tokens (float)

Use your knowledge of LLM capabilities and the provider documentation.

Return as structured JSON array.
```

**Agent Response** (parsed from JSON):
```json
[
  {
    "provider": "openai",
    "name": "gpt-4",
    "supports_function_calling": true,
    "supports_vision": false,
    "supports_streaming": true,
    "max_tokens": 8192,
    "context_window": 8192,
    "cost_per_1k_input_tokens": 0.03,
    "cost_per_1k_output_tokens": 0.06
  },
  {
    "provider": "openai",
    "name": "gpt-4-vision-preview",
    "supports_function_calling": true,
    "supports_vision": true,
    "supports_streaming": true,
    "max_tokens": 4096,
    "context_window": 128000,
    "cost_per_1k_input_tokens": 0.01,
    "cost_per_1k_output_tokens": 0.03
  },
  {
    "provider": "anthropic",
    "name": "claude-3-opus",
    "supports_function_calling": true,
    "supports_vision": true,
    "supports_streaming": true,
    "max_tokens": 4096,
    "context_window": 200000,
    "cost_per_1k_input_tokens": 0.015,
    "cost_per_1k_output_tokens": 0.075
  }
  // ... 172 more models
]
```

**Output State**:
```json
{
  "analyzed_models": "[{...175 models...}]",
  "agent_metadata": {
    "model_used": "gemini-2.0-flash-001",
    "tokens_used": 85420,
    "execution_time": 12400
  }
}
```

---

### 5. Transform to YAML

**Python Script Execution**:

Input: `analyzed_models` (JSON string)

Processing:
```python
models = json.loads(state['analyzed_models'])
yaml_structure = {'models': {}}

for model in models:
    key = f"{model['provider']}/{model['name']}"
    yaml_structure['models'][key] = {
        'capabilities': {...},
        'limits': {...},
        'pricing': {...}
    }

result = yaml.dump(yaml_structure, default_flow_style=False)
```

**Output State**:
```json
{
  "yaml_content": "models:\n  openai/gpt-4:\n    capabilities:\n      function_calling: true\n      vision: false\n      streaming: true\n    limits:\n      max_tokens: 8192\n      context_window: 8192\n    pricing:\n      input: 0.03\n      output: 0.06\n  openai/gpt-4-vision-preview:\n    capabilities:\n      function_calling: true\n      vision: true\n      streaming: true\n    limits:\n      max_tokens: 4096\n      context_window: 128000\n    pricing:\n      input: 0.01\n      output: 0.03\n  # ... 173 more models"
}
```

---

### 6. Write to File

**File**: `/app/config/model_metadata.yaml`

**Content**: YAML from previous step (8.2 KB)

**Output State**:
```json
{
  "file_written": {
    "file_id": 1234,
    "file_path": "/app/config/model_metadata.yaml",
    "size": 8423
  }
}
```

---

### 7. Reload Configuration

**System Action**: Reload model metadata manager

**Code Executed**:
```python
from modules.providers.model_metadata import _metadata_manager
_metadata_manager._load_yaml()
```

**Output State**:
```json
{
  "reload_result": {
    "reloaded": true,
    "target": "model_metadata",
    "models_loaded": 175,
    "timestamp": "2025-10-06T02:00:45Z"
  }
}
```

---

### 8. Log Update

**Database Insert**:
```sql
INSERT INTO system_logs (event, timestamp, details, workflow_execution_id)
VALUES (
  'model_metadata_updated',
  '2025-10-06T02:00:45Z',
  'Models analyzed and updated',
  5678
);
```

**Output State**:
```json
{
  "log_id": 9012
}
```

---

### 9. End

**Final Output**:
```json
{
  "models_updated": 175,
  "file_path": "/app/config/model_metadata.yaml",
  "success": true
}
```

---

## Code Integration

### Reading Model Metadata

```python
# modules/providers/model_metadata.py

from pathlib import Path
import yaml
from typing import Dict, Any


class ModelMetadataManager:
    """Manages model metadata from workflow-generated YAML"""
    
    def __init__(self):
        self.yaml_path = Path("/app/config/model_metadata.yaml")
        self.metadata_cache = None
        self.last_loaded = None
    
    def get_model_capabilities(self, provider: str, model: str) -> Dict[str, Any]:
        """Get capabilities for a specific model"""
        
        # Reload if file changed
        if self._file_changed():
            self._load_yaml()
        
        key = f"{provider}/{model}"
        return self.metadata_cache.get('models', {}).get(key, {
            'capabilities': {
                'function_calling': False,
                'vision': False,
                'streaming': True
            },
            'limits': {
                'max_tokens': 4096,
                'context_window': 8192
            },
            'pricing': {
                'input': 0,
                'output': 0
            }
        })
    
    def _file_changed(self) -> bool:
        """Check if YAML file was modified"""
        if not self.yaml_path.exists():
            return False
        
        current_mtime = self.yaml_path.stat().st_mtime
        
        if self.last_loaded is None or current_mtime > self.last_loaded:
            return True
        
        return False
    
    def _load_yaml(self):
        """Load metadata from YAML file"""
        if not self.yaml_path.exists():
            self.metadata_cache = {'models': {}}
            return
        
        with open(self.yaml_path, 'r') as f:
            self.metadata_cache = yaml.safe_load(f)
        
        self.last_loaded = self.yaml_path.stat().st_mtime
        print(f"Loaded {len(self.metadata_cache.get('models', {}))} models from YAML")


# Singleton instance
_metadata_manager = ModelMetadataManager()


def get_model_metadata(provider: str, model: str) -> Dict[str, Any]:
    """Get model metadata (used throughout codebase)"""
    return _metadata_manager.get_model_capabilities(provider, model)
```

### Using in Agent Code

```python
# modules/agents/unified_agent.py

from modules.providers.model_metadata import get_model_metadata


class UnifiedAgent:
    def __init__(self, agent_id: int, ecosystem_id: int):
        # ... existing init ...
        self.provider = self.agent.provider_model.provider.name.lower()
        self.model = self.agent.provider_model.model_identifier
        
        # Get metadata from workflow-generated file
        self.metadata = get_model_metadata(self.provider, self.model)
        
        # Use metadata
        self.supports_function_calling = self.metadata['capabilities']['function_calling']
        self.supports_vision = self.metadata['capabilities']['vision']
        self.max_tokens = self.metadata['limits']['max_tokens']
        self.context_window = self.metadata['limits']['context_window']
```

---

## Benefits

### For Users
- ✅ **No manual updates** - Automated weekly refresh
- ✅ **Always current** - Latest model capabilities
- ✅ **Visual workflow** - Easy to understand and modify
- ✅ **Execution history** - Audit trail of all updates

### For Developers
- ✅ **No hardcoded logic** - Metadata driven
- ✅ **Easy to extend** - Add new providers by adding HTTP node
- ✅ **File-based config** - Can inspect/edit manually
- ✅ **Hot reload** - Code detects file changes automatically

### For the System
- ✅ **Accurate pricing** - Up-to-date cost information
- ✅ **Correct tool binding** - Knows which models support functions
- ✅ **Better UX** - Only show relevant features per model
- ✅ **Reduced errors** - No stale metadata

---

## Manual Execution

Users can trigger the workflow manually from the UI:

```typescript
// Frontend: Execute workflow
const response = await api.post(`/api/workflows/${workflowId}/execute`, {
  input_state: {},
  trigger_type: 'manual'
});

// Stream execution progress
const eventSource = new EventSource(`/api/workflows/executions/${response.execution_id}/stream`);

eventSource.onmessage = (event) => {
  const data = JSON.parse(event.data);
  console.log(`Node ${data.node_id}: ${data.status}`);
};
```

---

## Monitoring & Debugging

### Execution History

View past executions:
```sql
SELECT 
  id,
  status,
  started_at,
  completed_at,
  (completed_at - started_at) as duration,
  nodes_executed,
  CAST(input_state->>'models_fetched' AS INTEGER) as models_analyzed
FROM workflow_executions
WHERE workflow_id = 1
ORDER BY started_at DESC
LIMIT 10;
```

### Node-Level Debugging

See which node failed:
```sql
SELECT 
  node_id,
  node_label,
  status,
  error_message,
  duration_ms
FROM workflow_node_executions
WHERE execution_id = 5678
ORDER BY execution_order;
```

### Visual Execution Trace

UI shows execution flow with timing:
```
✓ Schedule Trigger (0ms)
  ├─ ✓ Fetch OpenRouter (1250ms)
  └─ ✓ Fetch OpenAI (980ms)
✓ Merge Sources (5ms)
✓ Agent Analysis (12400ms) ← Slowest
✓ Transform YAML (150ms)
✓ Write File (45ms)
✓ Reload Config (8ms)
✓ Log Success (12ms)

Total: 14.85 seconds
```

---

## Future Enhancements

1. **Incremental Updates** - Only analyze new/changed models
2. **Validation** - Add validation node to check YAML structure
3. **Notifications** - Email admin on significant changes
4. **Diff Reports** - Show what changed since last run
5. **Multi-Provider** - Add Anthropic, Cohere, etc. via HTTP nodes
6. **Fallback Logic** - If API fails, use cached data
7. **A/B Testing** - Compare agent's analysis vs. provider docs

---

## Related Workflows

- **Document Processing Pipeline** - Similar file write + vectorization pattern
- **Codebase Analysis** - Similar agent analysis + file output pattern
- **Research Pipeline** - Similar multi-source fetch + synthesis pattern

---

## Seeding

This workflow is seeded as part of the Admin ecosystem:

```yaml
# imports/ecosystems/admin/workflows/model-metadata-analysis.yaml
name: "Model Metadata Analysis & Update"
slug: "model-metadata-weekly"
description: "Fetches latest model info from providers, analyzes capabilities, updates YAML config"
is_active: true
schedule_cron: "0 2 * * 0"
timeout_seconds: 3600
reactflow_definition: { ... } # Full ReactFlow JSON
```

Seeding script:
```python
# modules/seed_admin_ecosystem.py

async def seed_admin_workflows(db: AsyncSession):
    """Seed admin ecosystem workflows"""
    workflow_files = Path("imports/ecosystems/admin/workflows").glob("*.yaml")
    
    for file_path in workflow_files:
        with open(file_path) as f:
            data = yaml.safe_load(f)
        
        # Compile ReactFlow to LangGraph
        compiler = WorkflowCompiler(data["reactflow_definition"])
        langgraph_def = compiler.compile()
        
        workflow = LangGraphWorkflow(
            ecosystem_id=1,  # Admin ecosystem
            name=data["name"],
            slug=data["slug"],
            description=data["description"],
            reactflow_definition=data["reactflow_definition"],
            langgraph_definition=langgraph_def,
            is_active=data["is_active"],
            schedule_cron=data.get("schedule_cron"),
            timeout_seconds=data.get("timeout_seconds", 3600)
        )
        
        db.add(workflow)
    
    await db.commit()
```

