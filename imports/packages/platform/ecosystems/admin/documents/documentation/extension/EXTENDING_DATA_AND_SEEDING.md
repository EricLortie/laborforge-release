# 5. Adding Data to the Platform

**Audience:** Operator + contributor  
**Status:** Shipped reference (verify paths against IMPORT_PACKAGE_SYSTEM.md)  
**Part of:** [Platform Extension Guide](../PLATFORM_EXTENSION_GUIDE.md) hub  

## 5. Adding Data to the Platform

### 5.1 Via YAML Seeding

Best for: Initial setup, version-controlled configuration, reproducible environments.

**Directory Structure**:
```
imports/
├── system/                          # Platform-wide configs
│   ├── provider_configs.yaml        # Provider definitions
│   ├── tools.yaml                   # Tool definitions
│   ├── mcp_server_registry.yaml  # MCP servers
│   ├── workflows.yaml               # Workflow definitions
│   └── social_rooms.yaml            # Social rooms
│
├── ecosystems/                      # Per-ecosystem data
│   ├── admin/
│   │   ├── ecosystem.yaml           # Ecosystem config
│   │   ├── agents.yaml              # Agent definitions
│   │   ├── users.yaml               # User accounts
│   │   ├── jobs.yaml                # Scheduled jobs
│   │   └── documents/               # Seeded documents
│   │       ├── architecture/
│   │       └── documentation/
│   │
│   └── {your-ecosystem}/
│       ├── ecosystem.yaml
│       ├── agents.yaml
│       └── documents/
│
└── mcp_servers/                     # MCP server configs
    ├── official/
    └── platform/
```

**Seeding an Ecosystem**:

1. Create ecosystem directory: `imports/packages/platform/ecosystems/{slug}/`

2. Define ecosystem config:
```yaml
# imports/packages/platform/ecosystems/myeco/ecosystem.yaml
name: "My Ecosystem"
slug: "myeco"
description: "Custom ecosystem for specific use case"

model_config:
  text_generation:
    provider: openrouter
    model: anthropic/claude-3-sonnet

access_policy:
  access_level: public
  listed: true

default_tools:
  - save_agent_memory
  - recall_agent_memory
```

3. Define agents:
```yaml
# imports/packages/platform/ecosystems/myeco/agents.yaml
- name: Assistant
  slug: assistant
  persona: "Helpful assistant for this ecosystem"
  instructions: |
    You are an assistant specialized in...

  enabled: true
  is_public: true
```

4. Run seeding:
```bash
docker exec laborforge-dev-api-1 python -m modules.seed_complete_database
```

### 5.2 Via REST API

Best for: Runtime data, user-generated content, programmatic access.

**Creating an Ecosystem**:
```http
POST /api/ecosystems
Authorization: Bearer {token}
Content-Type: application/json

{
  "name": "New Ecosystem",
  "slug": "new-eco",
  "description": "Created via API",
  "access_level": "public"
}
```

**Creating an Agent**:
```http
POST /api/agents
Authorization: Bearer {token}
X-Ecosystem-ID: {ecosystem_id}
Content-Type: application/json

{
  "name": "API Agent",
  "slug": "api-agent",
  "persona": "Agent created via API",
  "instructions": "You are...",
  "enabled": true
}
```

**Uploading Documents**:
```http
POST /api/content/upload
Authorization: Bearer {token}
X-Ecosystem-ID: {ecosystem_id}
Content-Type: multipart/form-data

file: {document.pdf}
category: "documentation"
process_for_rag: true
```

### 5.3 Via MCP Tools

Best for: Agent-driven data management, autonomous operations.

Agents can use MCP tools to create and manage data:

```
Agent → MCP Tool Call → Database/Storage Update
```

**Example: Agent creating a document**:
```python
# Agent calls create_document_file tool
await mcp_client.call_tool(
    server="admin",
    tool="create_document_file",
    arguments={
        "filename": "report.md",
        "content": "# Generated Report\n...",
        "category": "reports"
    }
)
```

**Example: Agent saving memory**:
```python
# Agent calls save_agent_memory tool
await mcp_client.call_tool(
    server="memory",
    tool="save_agent_memory",
    arguments={
        "content": "User prefers detailed explanations",
        "category": "user_preferences",
        "importance": 0.8
    }
)
```

### 5.4 Via In-App Forms

Best for: User-facing data entry, guided workflows.

**Key Forms by Feature**:

| Data Type | UI Location | API Endpoint |
|-----------|-------------|--------------|
| Ecosystems | `/admin/ecosystems/new` | `POST /api/ecosystems` |
| Agents | `/ecosystem/{slug}/agents/new` | `POST /api/agents` |
| Documents | `/ecosystem/{slug}/content/upload` | `POST /api/content/upload` |
| API Keys | `/ecosystem/{slug}/settings/providers` | `POST /api/ecosystems/{id}/api-keys` |
| Users | `/admin/users/invite` | `POST /api/users/invite` |
| MCP Permissions | `/ecosystem/{slug}/agents/{id}/tools` | `POST /api/agents/{id}/mcp-permissions` |

---
