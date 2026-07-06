# {{SERVER_DISPLAY_NAME}}

{{SERVER_DESCRIPTION}}

## Overview

- **Server Name**: {{SERVER_NAME}}
- **Version**: 1.0.0
- **Scope**: {{SCOPE}}
- **Transport**: SSE (Server-Sent Events)

## Provided Capabilities

This MCP server provides the following capabilities:

| Capability | Description |
|------------|-------------|
| `{{CATEGORY}}.{{ACTION_1}}` | {{ACTION_1_DESC}} |
| `{{CATEGORY}}.{{ACTION_2}}` | {{ACTION_2_DESC}} |

## Tools

| Tool | Description | Permission |
|------|-------------|------------|
| `{{TOOL_NAME_1}}` | {{TOOL_1_DESCRIPTION}} | read |
| `{{TOOL_NAME_2}}` | {{TOOL_2_DESCRIPTION}} | read |
| `{{TOOL_NAME_3}}` | {{TOOL_3_DESCRIPTION}} | write |

## Required Secrets

This server requires no secrets for basic operation.

## Optional Secrets

| Secret | Description | Enables |
|--------|-------------|---------|
| - | - | - |

## Configuration

### Ecosystem-Level Configuration

```yaml
mcp_servers:
  {{SERVER_NAME}}:
    enabled: true
    config:
      # Add ecosystem-specific configuration here
```

### Agent Tool Access

Agents can access this server's tools by declaring the required capabilities:

```yaml
# In agent.yaml
capabilities:
  - {{CATEGORY}}.{{ACTION_1}}
  - {{CATEGORY}}.{{ACTION_2}}
```

Or by explicit tool override:

```yaml
# In agent.yaml (use sparingly)
tools:
  - {{TOOL_NAME_1}}
  - {{TOOL_NAME_2}}
```

## File Structure

```
{{SERVER_NAME}}/
├── manifest.json          # Package metadata
├── server.yaml            # Server configuration
├── tools/
│   ├── tool_schemas.json      # Tool JSON schemas
│   └── tool_capabilities.yaml # Capability mappings
└── README.md              # This file
```

## Development

### Local Testing

```bash
# Start the MCP server locally
docker compose -f docker/docker-compose.dev.yml up mcp-{{SERVER_NAME}}

# Test tool invocation
curl -X POST http://localhost:8080/mcp/tools/{{TOOL_NAME_1}} \
  -H "Content-Type: application/json" \
  -d '{"{{PARAM_1}}": "test"}'
```

### Adding New Tools

1. Add tool schema to `tools/tool_schemas.json`
2. Add capability mapping to `tools/tool_capabilities.yaml`
3. Implement tool handler in server code
4. Update manifest.json `provides_capabilities` if new capability

## Related Servers

- {{RELATED_SERVER_1}}
- {{RELATED_SERVER_2}}
