# Tool (MCP Server) Schema

Tools are exposed through MCP (Model Context Protocol) servers. Each server provides one or more tools that agents can call to perform actions.

## File Location

```
system/tools/
├── index.json              # Tool/server manifest (required)
├── {category}/             # Servers organized by category
│   ├── {server-slug}.yaml
│   └── ...
└── ...
```

## Index Schema (index.json)

```json
{
  "description": "MCP server definitions with available tools",
  "server_count": 22,
  "tool_count": 85,
  "servers": [
    {
      "slug": "admin",
      "display_name": "Admin MCP Server",
      "description": "Platform administration tools",
      "transport_type": "sse",
      "scope": "platform",
      "is_official": false,
      "is_internal": true,
      "enabled": true,
      "required_secrets": [],
      "default_capability_tags": ["admin.platform_stats"],
      "config_file": "internal/admin.yaml",
      "tools": [
        {
          "name": "get_platform_stats",
          "description": "Get platform statistics",
          "required_params": [],
          "optional_params": [],
          "returns": "platform_stats_object"
        }
      ]
    }
  ]
}
```

### Index Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `description` | string | No | Description of tool collection |
| `server_count` | integer | No | Total number of servers |
| `tool_count` | integer | No | Total number of tools |
| `servers` | array | Yes | List of MCP server entries |

### Server Entry Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `slug` | string | Yes | Unique server identifier |
| `display_name` | string | Yes | Display name |
| `description` | string | No | Server description |
| `transport_type` | string | No | Transport type (sse, stdio, websocket) |
| `scope` | string | No | Scope (platform, ecosystem, agent) |
| `is_official` | boolean | No | Third-party official server |
| `is_internal` | boolean | No | Internal infrastructure server |
| `enabled` | boolean | No | Whether server is active |
| `required_secrets` | array | No | Required API keys/secrets |
| `default_capability_tags` | array | No | Default capability tags |
| `config_file` | string | No | Path to YAML config |
| `tools` | array | No | List of tools provided |

### Tool Entry Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | Yes | Tool name (as exposed by MCP) |
| `description` | string | No | Tool description |
| `required_params` | array | No | Required parameter names |
| `optional_params` | array | No | Optional parameter names |
| `returns` | string | No | Description of return value |

## Server Config Schema (YAML)

```yaml
display_name: "Admin MCP Server"
description: "Platform administration and model management tools"
transport_type: "sse"
scope: "platform"
is_official: false
is_internal: true
action_cost: 1

required_secrets: []

default_capability_tags:
  - "admin.platform_stats"
  - "admin.logs"
  - "admin.diagnostics"
  - "admin.manage_agents"

config_schema:
  type: "object"
  properties: {}
  required: []

default_permissions:
  permission_level: "admin"
  rate_limit_per_minute: 100

capability_metadata:
  type: "system_management"

  capabilities:
    model_sync: true
    capability_management: true
    platform_stats: true
    provider_validation: true
    job_scheduling: true
    agent_management: true
    health_monitoring: true

  ui_integration:
    enabled: false
    conditional: false

  cost_tracking: null

  mcp_connection:
    url: "http://mcp-admin:8080/mcp/"
    transport: "sse"
    timeout: 60

  mcp_tools:
    - name: "sync_models_from_provider"
      description: "Sync available models from a provider"
      required_params:
        - "provider"
      optional_params: []
      returns: "sync_results_with_counts"

    - name: "get_platform_stats"
      description: "Get comprehensive platform statistics"
      required_params: []
      optional_params: []
      returns: "platform_stats_object"
```

## Required Fields

| Field | Type | Description |
|-------|------|-------------|
| `display_name` | string | Display name |

## Optional Fields

### Identity

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `description` | string | null | Server description |
| `transport_type` | string | "sse" | MCP transport (sse, stdio, websocket) |
| `scope` | string | "platform" | Availability scope |
| `is_official` | boolean | false | Third-party official server |
| `is_internal` | boolean | false | Internal infrastructure |
| `action_cost` | integer | 1 | Cost units per action |

### Security

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `required_secrets` | array | [] | Required API keys |
| `default_capability_tags` | array | [] | Capability tags for tools |
| `default_permissions` | object | null | Default permission settings |

### Configuration

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `config_schema` | object | null | JSON Schema for configuration |
| `capability_metadata` | object | null | Detailed capability metadata |

## Transport Types

| Type | Description | Use Case |
|------|-------------|----------|
| `sse` | Server-Sent Events over HTTP | Web services, FastMCP |
| `stdio` | Standard input/output | CLI tools, local processes |
| `websocket` | WebSocket connection | Real-time bidirectional |

## Scope Levels

| Scope | Description |
|-------|-------------|
| `platform` | Available to all ecosystems |
| `ecosystem` | Available within specific ecosystem |
| `agent` | Available to specific agent only |

## Capability Metadata

The `capability_metadata` section provides detailed information:

```yaml
capability_metadata:
  type: "system_management"  # or "external_service", "data_access", etc.

  capabilities:
    feature_1: true
    feature_2: true

  ui_integration:
    enabled: true
    conditional: false
    component: "AdminPanel"

  cost_tracking:
    unit: "request"
    rate: 0.01

  mcp_connection:
    url: "http://service:8080/mcp/"
    transport: "sse"
    timeout: 60

  mcp_tools:
    - name: "tool_name"
      description: "What the tool does"
      required_params: ["param1"]
      optional_params: ["param2"]
      returns: "return_description"
```

## Tool Documentation

Each tool should document:

```yaml
- name: "search_documents"
  description: "Search documents in a vector collection"
  required_params:
    - "query"          # The search query text
    - "collection"     # Collection name to search
  optional_params:
    - "limit"          # Max results (default: 10)
    - "threshold"      # Similarity threshold (default: 0.7)
    - "filters"        # Metadata filters
  returns: "array of {document_id, content, score, metadata}"
```

## Examples

### Internal Platform Server

```yaml
display_name: "Memory MCP Server"
description: "Semantic memory storage and retrieval"
transport_type: "sse"
scope: "platform"
is_internal: true
action_cost: 1

required_secrets: []

default_capability_tags:
  - "memory.store"
  - "memory.retrieve"
  - "memory.search"

capability_metadata:
  type: "data_access"

  capabilities:
    semantic_search: true
    memory_storage: true
    context_retrieval: true

  mcp_connection:
    url: "http://mcp-memory:8080/mcp/"
    transport: "sse"
    timeout: 30

  mcp_tools:
    - name: "store_memory"
      description: "Store a memory with semantic embedding"
      required_params:
        - "content"
        - "category"
      optional_params:
        - "importance"
        - "metadata"
      returns: "memory_id"

    - name: "search_memories"
      description: "Search memories by semantic similarity"
      required_params:
        - "query"
      optional_params:
        - "category"
        - "limit"
        - "time_range"
      returns: "array of memories with scores"

    - name: "get_memory"
      description: "Retrieve a specific memory by ID"
      required_params:
        - "memory_id"
      optional_params: []
      returns: "memory object"
```

### External Service Integration

```yaml
display_name: "GitHub MCP Server"
description: "GitHub repository and issue management"
transport_type: "sse"
scope: "platform"
is_official: true
is_internal: false
action_cost: 2

required_secrets:
  - "GITHUB_TOKEN"

default_capability_tags:
  - "github.repos"
  - "github.issues"
  - "github.prs"

default_permissions:
  permission_level: "user"
  rate_limit_per_minute: 30

capability_metadata:
  type: "external_service"

  capabilities:
    repo_access: true
    issue_management: true
    pr_management: true
    code_search: true

  mcp_connection:
    url: "http://mcp-github:8080/mcp/"
    transport: "sse"
    timeout: 60

  mcp_tools:
    - name: "list_repos"
      description: "List repositories for authenticated user"
      required_params: []
      optional_params:
        - "org"
        - "type"
        - "sort"
      returns: "array of repository objects"

    - name: "create_issue"
      description: "Create a new issue in a repository"
      required_params:
        - "repo"
        - "title"
      optional_params:
        - "body"
        - "labels"
        - "assignees"
      returns: "issue object with number and url"

    - name: "search_code"
      description: "Search code across repositories"
      required_params:
        - "query"
      optional_params:
        - "repo"
        - "language"
        - "path"
      returns: "array of code search results"
```

## Migration

Use the migration script:

```bash
python scripts/migrate_system_to_packages.py --component tools --mode category
```

Categories are inferred from server type (internal, official, etc.).
