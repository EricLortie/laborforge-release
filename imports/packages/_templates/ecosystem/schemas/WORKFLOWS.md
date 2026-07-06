# Workflow Schema

Workflows are multi-step DAG (Directed Acyclic Graph) orchestrations that chain together agents, tools, and operations. They enable complex automation without custom code.

## File Location

```
system/workflows/
├── index.json              # Workflow manifest (required)
├── {category}/             # Workflows organized by category
│   ├── {workflow-slug}.yaml
│   └── ...
└── ...
```

## Index Schema (index.json)

```json
{
  "description": "Platform workflow definitions",
  "workflows": [
    {
      "slug": "document-processing-pipeline",
      "name": "Document Processing Pipeline",
      "description": "Read, chunk, embed, and store documents",
      "is_active": true,
      "is_public": false,
      "schedule_cron": null,
      "tags": ["content", "rag"],
      "config_file": "content/document-processing-pipeline.yaml"
    }
  ]
}
```

### Index Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `description` | string | No | Description of workflow collection |
| `workflows` | array | Yes | List of workflow entries |

### Workflow Entry Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | Unique identifier |
| `name` | string | Yes | Display name |
| `description` | string | No | Brief description |
| `is_active` | boolean | No | Whether workflow is active (default: true) |
| `is_public` | boolean | No | Public accessibility (default: false) |
| `schedule_cron` | string | No | Cron expression for scheduled runs |
| `tags` | array | No | Tags for categorization |
| `config_file` | string | No | Path to YAML config |

## Workflow Config Schema (YAML)

```yaml
name: Document Processing Pipeline
slug: document-processing-pipeline
description: "Read file, chunk, embed, and store in vector DB"

is_active: true
is_public: false
schedule_cron: null
timeout_seconds: 3600
max_retries: 3
version: 1

reactflow_definition:
  nodes:
    - id: trigger_1
      type: manual_trigger
      position: { x: 100, y: 200 }
      data:
        label: Manual Trigger
        config:
          input_schema:
            file_path: string
            agent_id: integer

    - id: process_1
      type: document_process
      position: { x: 400, y: 200 }
      data:
        label: Process Document
        config:
          file_path: "{{state.file_path}}"
          auto_generate_collection: true
          agent_id: "{{state.agent_id}}"
          chunking_strategy: smart
          chunk_size: 1000
          chunk_overlap: 200
          output_key: processing_result

    - id: log_1
      type: log
      position: { x: 700, y: 200 }
      data:
        label: Log Result
        config:
          message_template: "Document processed successfully"
          level: info

  edges:
    - id: e_start
      source: start
      target: trigger_1
    - id: e1
      source: trigger_1
      target: process_1
    - id: e2
      source: process_1
      target: log_1
```

## Required Fields

| Field | Type | Description |
|-------|------|-------------|
| `name` | string | Display name |
| `slug` | string | Unique identifier |
| `reactflow_definition` | object | The workflow graph definition |

## Optional Fields

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `description` | string | null | Workflow description |
| `is_active` | boolean | true | Whether workflow is active |
| `is_public` | boolean | false | Public accessibility |
| `schedule_cron` | string | null | Cron schedule for automatic runs |
| `timeout_seconds` | integer | 3600 | Maximum execution time |
| `max_retries` | integer | 3 | Retry count on failure |
| `version` | integer | 1 | Workflow version number |

## ReactFlow Definition

Workflows use a ReactFlow-compatible graph format with nodes and edges.

### Node Structure

```yaml
nodes:
  - id: unique_node_id
    type: node_type
    position:
      x: 100
      y: 200
    data:
      label: "Display Label"
      config:
        # Node-specific configuration
```

### Edge Structure

```yaml
edges:
  - id: unique_edge_id
    source: source_node_id
    target: target_node_id
    sourceHandle: output_handle  # optional
    targetHandle: input_handle   # optional
```

## Node Types

### Triggers

| Type | Description |
|------|-------------|
| `manual_trigger` | User-initiated trigger with input schema |
| `schedule_trigger` | Time-based trigger (cron) |
| `webhook_trigger` | External HTTP trigger |
| `event_trigger` | Internal event trigger |

```yaml
- id: trigger_1
  type: manual_trigger
  data:
    label: Manual Trigger
    config:
      input_schema:
        query: string
        options:
          type: object
          properties:
            limit: integer
```

### Agent Calls

| Type | Description |
|------|-------------|
| `agent_call` | Send message to agent and get response |

```yaml
- id: agent_1
  type: agent_call
  data:
    label: Research Agent
    config:
      agent_id: "{{state.researcher_agent_id}}"
      message: "Research this topic: {{state.topic}}"
      output_key: research_findings
```

### Data Operations

| Type | Description |
|------|-------------|
| `document_process` | Process and chunk documents |
| `vector_search` | Search vector database |
| `vector_store` | Store embeddings |
| `data_transform` | Transform data with expressions |
| `http_request` | Make external HTTP requests |

```yaml
- id: search_1
  type: vector_search
  data:
    label: Vector Search
    config:
      query_text: "{{state.query}}"
      collection_name: "{{state.collection_name}}"
      top_k: 5
      output_key: search_results
```

### Control Flow

| Type | Description |
|------|-------------|
| `conditional` | Branch based on condition |
| `loop` | Iterate over items |
| `parallel` | Execute branches in parallel |
| `wait` | Wait for duration or condition |

```yaml
- id: condition_1
  type: conditional
  data:
    label: Check Result
    config:
      conditions:
        - condition: "{{state.result.score > 0.8}}"
          target: success_path
          label: High score
        - condition: "true"
          target: retry_path
          label: Retry
```

### Utility

| Type | Description |
|------|-------------|
| `log` | Log message for debugging |
| `set_variable` | Set workflow variable |
| `function_call` | Call Python function |

```yaml
- id: log_1
  type: log
  data:
    label: Log Result
    config:
      message_template: "Processed {{state.count}} items"
      level: info  # debug, info, warning, error
```

## State Management

Workflows maintain state that flows between nodes:

### Accessing State
```yaml
config:
  message: "{{state.previous_result}}"
  query: "{{state.input.query}}"
```

### Setting Output
```yaml
config:
  output_key: my_result  # Sets state.my_result
```

### State Expressions
```yaml
config:
  expression: "{{state.count}} + 1"
  condition: "{{state.status}} == 'complete'"
```

## Scheduling

Workflows can run on schedules using cron expressions:

```yaml
schedule_cron: "0 8 * * *"  # Every day at 8 AM
```

Common patterns:
- `0 * * * *` - Every hour
- `0 8 * * *` - Daily at 8 AM
- `0 8 * * 1` - Mondays at 8 AM
- `0 0 1 * *` - First of month at midnight

## Examples

### Multi-Agent Research Pipeline

```yaml
name: Multi-Agent Research Pipeline
slug: research-pipeline
description: "Sequential agent processing for research synthesis"
is_active: true
timeout_seconds: 1800
max_retries: 3
version: 1

reactflow_definition:
  nodes:
    - id: trigger_1
      type: manual_trigger
      position: { x: 100, y: 200 }
      data:
        label: Manual Trigger
        config:
          input_schema:
            research_topic: string
            researcher_agent_id: integer
            analyst_agent_id: integer
            writer_agent_id: integer

    - id: researcher_1
      type: agent_call
      position: { x: 400, y: 200 }
      data:
        label: Research Agent
        config:
          agent_id: "{{state.researcher_agent_id}}"
          message: "Research: {{state.research_topic}}"
          output_key: research_findings

    - id: analyst_1
      type: agent_call
      position: { x: 700, y: 200 }
      data:
        label: Analysis Agent
        config:
          agent_id: "{{state.analyst_agent_id}}"
          message: "Analyze: {{state.research_findings}}"
          output_key: analysis

    - id: writer_1
      type: agent_call
      position: { x: 1000, y: 200 }
      data:
        label: Writer Agent
        config:
          agent_id: "{{state.writer_agent_id}}"
          message: "Write report: {{state.analysis}}"
          output_key: final_report

  edges:
    - { id: e1, source: trigger_1, target: researcher_1 }
    - { id: e2, source: researcher_1, target: analyst_1 }
    - { id: e3, source: analyst_1, target: writer_1 }
```

### Scheduled Health Check

```yaml
name: Admin System Health Check
slug: admin-system-health-check
description: "Periodic system health monitoring"
is_active: true
schedule_cron: "0 */4 * * *"  # Every 4 hours
timeout_seconds: 300
version: 1

reactflow_definition:
  nodes:
    - id: trigger_1
      type: schedule_trigger
      data:
        label: Schedule Trigger
        config: {}

    - id: health_1
      type: function_call
      data:
        label: Check Health
        config:
          function: "modules.system_health.check_all"
          output_key: health_status

    - id: condition_1
      type: conditional
      data:
        label: Status Check
        config:
          conditions:
            - condition: "{{state.health_status.status == 'healthy'}}"
              target: log_success
              label: Healthy
            - condition: "true"
              target: alert_admin
              label: Needs alert

    - id: log_success
      type: log
      data:
        label: Log Success
        config:
          message_template: "System healthy"
          level: info

    - id: alert_admin
      type: agent_call
      data:
        label: Alert Admin
        config:
          agent_id: 1  # Admin agent
          message: "Health check failed: {{state.health_status}}"
          output_key: alert_response

  edges:
    - { id: e1, source: trigger_1, target: health_1 }
    - { id: e2, source: health_1, target: condition_1 }
    - { id: e3, source: condition_1, target: log_success, condition: { next_route: log_success } }
    - { id: e4, source: condition_1, target: alert_admin, condition: { next_route: alert_admin } }
```

## Migration

Use the migration script:

```bash
python scripts/migrate_system_to_packages.py --component workflows --mode category
```

Categories are inferred from workflow characteristics (content, research, etc.).
