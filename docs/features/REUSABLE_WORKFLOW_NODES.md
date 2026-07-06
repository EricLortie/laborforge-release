# Reusable Workflow Nodes for LangGraph

## Overview

This document describes the reusable LangGraph workflow nodes created for the LaborForge system. These nodes enable declarative, composable workflows that can be defined in YAML and executed by the workflow engine.

## Core Philosophy

**Nodes are reusable building blocks** - Each node performs a single, well-defined operation and can be composed into complex workflows. This follows the Unix philosophy: do one thing well.

## New Reusable Nodes

### 1. ImageGenerationNode

**Location**: `modules/workflows/nodes/ai_services.py`

**Purpose**: Generate images using ecosystem's configured image generation model, automatically upload to ecosystem storage, and return URL.

**Type**: `image_generation`

**Configuration**:
```yaml
prompt: "{{state.ecosystem_name}} logo"  # Supports state interpolation
size: "1024x1024"  # Options: "1024x1024", "1792x1024", "1024x1792"
quality: "hd"  # Options: "standard", "hd"
style: "vivid"  # Optional: "vivid", "natural" (provider-specific)
output_key: "image_url"  # Where to store result in state
entity_type: "ecosystem"  # For storage organization
entity_id: "{{state.ecosystem_id}}"  # For storage organization
image_type: "logo"  # Category: "logo", "cover_photo", "ai_generated"
```

**Output State**:
- `<output_key>`: URL of generated and uploaded image
- `image_metadata`: Generation details (prompt, size, quality, file_id, provider, model, execution_time_ms)

**Features**:
- ✅ Uses ecosystem's configured image generation model (OpenAI, Replicate, etc.)
- ✅ Automatically uploads to ecosystem's file storage provider (local/S3/Azure/GCS/MinIO)
- ✅ Handles multiple provider response formats
- ✅ Supports base64 and URL-based image responses
- ✅ Proper error handling and logging
- ✅ Validates image generation is configured

**Reusability**: Can be used for ANY image generation need:
- Ecosystem branding (logos, cover photos)
- Agent avatars
- Document illustrations
- Marketing materials
- User-requested images

**Example Usage**:
```yaml
- id: "generate_logo"
  type: "image_generation"
  data:
    label: "Generate Logo"
    config:
      prompt: "A modern logo for {{state.company_name}}"
      size: "1024x1024"
      quality: "hd"
      output_key: "logo_url"
```

---

### 2. UpdateDatabaseFieldNode

**Location**: `modules/workflows/nodes/system.py`

**Purpose**: Generic node for updating any field in any database model. Highly reusable for database operations.

**Type**: `update_database_field`

**Configuration**:
```yaml
model_name: "Ecosystem"  # Any SQLAlchemy model name
record_id: "{{state.ecosystem_id}}"  # Supports interpolation
field_name: "logo_url"  # Field to update
value_key: "image_url"  # State key containing new value
# OR
value: true  # Literal value (alternative to value_key)
output_key: "update_result"  # Where to store result
```

**Output State**:
- `<output_key>`: Dict with:
  - `success`: Boolean
  - `model`: Model name
  - `record_id`: Record ID
  - `field`: Field name
  - `old_value`: Previous value (as string)
  - `new_value`: New value (as string)

**Features**:
- ✅ Works with ANY SQLAlchemy model
- ✅ Validates model and field exist
- ✅ Logs old and new values
- ✅ Proper transaction handling (commit/rollback)
- ✅ Type-safe field updates
- ✅ Supports state interpolation for dynamic values

**Reusability**: Can update ANY database field:
- Ecosystem settings (logo_url, cover_photo_url, name, description)
- Agent configuration (is_active, system_prompt, temperature)
- User preferences (theme, language, notifications_enabled)
- Conversation metadata (status, priority, tags)
- Task properties (status, assigned_to, due_date)

**Example Usage**:
```yaml
# Update ecosystem logo
- id: "update_logo"
  type: "update_database_field"
  config:
    model_name: "Ecosystem"
    record_id: "{{state.ecosystem_id}}"
    field_name: "logo_url"
    value_key: "image_url"

# Activate an agent
- id: "activate_agent"
  type: "update_database_field"
  config:
    model_name: "Agent"
    record_id: "{{state.agent_id}}"
    field_name: "is_active"
    value: true
```

---

## Existing Reusable Nodes (Already Available)

### Agent Nodes
- **AgentCallNode**: Call an agent and get response
- **AgentStreamNode**: Stream agent responses
- **MultiAgentDebateNode**: Multi-agent debate format

### Data Source Nodes
- **FileReadNode**: Read files from storage
- **VectorSearchNode**: Search vector database
- **DatabaseQueryNode**: Execute SQL queries
- **HTTPRequestNode**: Make HTTP requests
- **MCPToolCallNode**: Call MCP tools

### I/O Nodes
- **FileWriteNode**: Write files to storage
- **EmailSendNode**: Send emails
- **NotificationNode**: Send notifications
- **HTTPResponseNode**: Return HTTP responses

### AI Service Nodes
- **WebSearchNode**: Search web with Tavily
- **TextToSpeechNode**: Generate speech
- **SpeechToTextNode**: Transcribe audio
- **CodeExecutionNode**: Execute Python code
- **ImageGenerationNode**: Generate images (NEW)

### System Nodes
- **TaskCreateNode**: Create scheduled tasks
- **LogNode**: Write structured logs
- **MetricsNode**: Track performance metrics
- **UpdateDatabaseFieldNode**: Update database fields (NEW)

### Control Flow Nodes
- **ConditionalNode**: Branching logic
- **LoopNode**: Iteration
- **ParallelNode**: Parallel execution
- **WaitNode**: Delays

### Transformation Nodes
- **JSONTransformNode**: Transform JSON data
- **TextProcessNode**: Process text
- **DataMergeNode**: Merge data
- **TemplateRenderNode**: Render templates

---

## Example Workflow: Generate Ecosystem Branding

**File**: `imports/system/workflows.yaml` → `generate-ecosystem-branding`

**Flow**:
1. **Trigger**: Receive request (ecosystem_id, ecosystem_name, ecosystem_description, image_type)
2. **Generate**: Use ImageGenerationNode to create image
3. **Update**: Use UpdateDatabaseFieldNode to set logo_url or cover_photo_url
4. **Log**: Log success

**YAML Definition**:
```yaml
generate-ecosystem-branding:
  name: "Generate Ecosystem Branding"
  slug: "generate-ecosystem-branding"
  description: "AI-powered workflow that generates ecosystem logos and cover photos"
  is_active: true
  is_public: true
  can_be_called_as_subworkflow: true
  reactflow_definition:
    nodes:
      - id: "trigger_1"
        type: "manual_trigger"
        data:
          label: "Receive Request"
      - id: "generate_1"
        type: "image_generation"
        data:
          label: "Generate Image"
          config:
            prompt: "A professional logo for {{state.ecosystem_name}}"
            size: "1024x1024"
            quality: "hd"
            output_key: "image_url"
      - id: "update_1"
        type: "update_database_field"
        data:
          label: "Update Database"
          config:
            model_name: "Ecosystem"
            record_id: "{{state.ecosystem_id}}"
            field_name: "logo_url"
            value_key: "image_url"
      - id: "log_1"
        type: "log"
        data:
          label: "Log Success"
    edges:
      - ["trigger_1", "generate_1"]
      - ["generate_1", "update_1"]
      - ["update_1", "log_1"]
```

---

## Benefits of This Architecture

### 1. **Declarative Workflows**
- Define workflows in YAML, not code
- Visual workflow builder support
- Version control for workflows
- Easy to understand and modify

### 2. **Reusability**
- Nodes can be used in multiple workflows
- No code duplication
- Consistent behavior across workflows
- Easy to test individual nodes

### 3. **Composability**
- Complex workflows from simple nodes
- Mix and match nodes as needed
- Easy to add new capabilities
- Supports subworkflows

### 4. **Maintainability**
- Single source of truth for each operation
- Bug fixes benefit all workflows
- Clear separation of concerns
- Easy to add new nodes

### 5. **Scalability**
- Workflows execute asynchronously
- Can be scheduled or triggered
- Supports parallel execution
- Handles long-running operations

---

## How to Create New Reusable Nodes

### 1. **Choose the Right Category**
- **ai_services.py**: AI-powered operations (LLM, image gen, TTS, etc.)
- **system.py**: System operations (tasks, logs, database, metrics)
- **io.py**: Input/output operations (files, emails, HTTP)
- **data_sources.py**: Data retrieval (databases, APIs, files)
- **transformations.py**: Data transformation
- **control_flow.py**: Flow control (conditionals, loops)

### 2. **Extend WorkflowNode Base Class**
```python
from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError

class MyCustomNode(WorkflowNode):
    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None, db = None):
        super().__init__(node_id, "my_custom_node", config, label)
        self.db = db
    
    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        # Get configuration
        my_param = self._get_config_value("my_param", required=True)
        my_param = self._interpolate(my_param, state)  # Support {{state.key}}
        
        # Do work
        result = await do_something(my_param)
        
        # Return state updates and logs
        return {
            "state": {
                "my_output": result
            },
            "logs": [f"Did something with {my_param}"]
        }
```

### 3. **Register in `__init__.py`**
```python
from modules.workflows.nodes.ai_services import MyCustomNode

__all__ = [
    # ... other nodes ...
    "MyCustomNode",
]
```

### 4. **Document in This File**
- Add to appropriate section
- Provide configuration examples
- Explain reusability scenarios
- Show example usage

---

## Integration with Existing Systems

### File Storage
- `ImageGenerationNode` uses `ImageUploadService`
- `ImageUploadService` uses ecosystem's configured storage provider
- Supports: local, S3, Azure Blob, GCS, MinIO
- Multi-tenant: Each ecosystem has its own storage

### Image Generation
- Uses ecosystem's configured image generation model
- Configured in Settings → Model Configuration
- Supports: OpenAI DALL-E, Replicate, etc. (via LiteLLM)
- Falls back gracefully if not configured

### Database
- `UpdateDatabaseFieldNode` works with all SQLAlchemy models
- Proper transaction handling
- Validates model and field existence
- Logs old and new values for audit trail

### Workflow Execution
- Workflows seeded from `imports/system/workflows.yaml`
- Executed by `modules/workflows/executor.py`
- Supports manual triggers, schedules, webhooks
- Can be called as subworkflows

---

## Future Enhancements

### Planned Nodes
- **AgentTaskNode**: Create tasks for agents (for agential workflows)
- **ConversationCreateNode**: Start conversations programmatically
- **MemorySaveNode**: Save to agent memory
- **MemoryRecallNode**: Retrieve from agent memory
- **VectorUpsertNode**: Add documents to vector DB
- **EmailReceiveNode**: Process inbound emails

### Planned Features
- Visual workflow builder UI
- Workflow versioning and rollback
- Workflow templates marketplace
- Real-time workflow monitoring
- Workflow analytics and metrics
- A/B testing for workflows

---

## Related Documentation

- **Workflow System**: `docs/features/LANGGRAPH_IMPLEMENTATION.md`
- **Image Upload Service**: `docs/features/IMAGE_UPLOAD_SERVICE.md`
- **File Storage**: `modules/services/file_storage_service.py`
- **Workflow Nodes**: `modules/workflows/nodes/`
- **Workflow YAML**: `imports/system/workflows.yaml`

---

## Summary

The new **ImageGenerationNode** and **UpdateDatabaseFieldNode** are fully reusable, production-ready workflow nodes that follow LaborForge's architecture patterns. They can be composed into complex workflows, used across multiple use cases, and extended for future needs.

**Key Takeaway**: These nodes demonstrate the power of declarative workflows - complex operations like "generate an image and update the database" can be defined in YAML without writing any code.

