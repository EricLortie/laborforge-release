# Tool Package Template

Tool packages bundle MCP (Model Context Protocol) server definitions.

## What Are Tool Packages?

Tool packages define MCP servers that:
- Provide tools for agents to call
- Can use various transports (SSE, stdio, WebSocket)
- Support authentication and rate limiting
- Can be scoped to platform, ecosystem, or agent level

## Quick Start

1. Copy this directory:
   ```bash
   cp -r imports/packages/_templates/tool imports/packages/tools/my-tools
   ```

2. Rename template files:
   ```bash
   cd imports/packages/tools/my-tools
   mv manifest.json.template manifest.json
   mv index.json.template index.json
   mv example-server.yaml.template my-server.yaml
   ```

3. Replace placeholders in all files.

## Placeholders

| Placeholder | Description | Examples |
|-------------|-------------|----------|
| `{{PACKAGE_ID}}` | Unique package identifier | `github-tools` |
| `{{PACKAGE_NAME}}` | Display name | `GitHub Tools` |
| `{{PACKAGE_DESCRIPTION}}` | Package description | |
| `{{AUTHOR}}` | Package author | `LaborForge` |
| `{{LICENSE}}` | License | `MIT` |
| `{{CREATED_AT}}` | Creation date | `2026-02-09` |
| `{{SERVER_SLUG}}` | Server identifier | `github-mcp` |
| `{{SERVER_NAME}}` | Server display name | `GitHub MCP Server` |
| `{{SERVER_DESCRIPTION}}` | Server description | |
| `{{SERVER_URL}}` | Server endpoint | `http://localhost:3000/sse` |
| `{{CAPABILITY_TAG}}` | Tool capability tag | `code_repository` |
| `{{TOOL_NAME}}` | Tool name | `list_repos` |
| `{{TOOL_DESCRIPTION}}` | Tool description | |

## Directory Structure

```
my-tools/
├── manifest.json           # Package manifest (required)
├── index.json              # Server/tool index (required)
├── server-one.yaml         # Individual server definitions
├── server-two.yaml
└── README.md               # Package documentation
```

## Transport Types

| Type | Description | Use Case |
|------|-------------|----------|
| `sse` | Server-Sent Events | HTTP-based, most common |
| `stdio` | Standard I/O | NPX packages, local processes |
| `websocket` | WebSocket | Bidirectional, persistent connections |

## Server Scopes

| Scope | Description | Visibility |
|-------|-------------|------------|
| `platform` | Available to all ecosystems | System-wide |
| `ecosystem` | Available within ecosystem | Ecosystem members |
| `agent` | Available to specific agents | Agent-specific |

## Capability Tags

Common capability tags for tool discovery:
- `search` - Search and retrieval
- `content` - Content management
- `communication` - Messaging, notifications
- `code_repository` - Git, GitHub, etc.
- `database` - Database operations
- `file_system` - File operations
- `analytics` - Data analysis
- `calendar` - Scheduling

## Example: GitHub MCP Server

```yaml
slug: "github-mcp"
display_name: "GitHub MCP Server"
description: "GitHub repository and issue management"

transport:
  type: "stdio"
  command: "npx"
  args: ["-y", "@modelcontextprotocol/server-github"]

scope: "platform"
is_official: true

auth:
  type: "api_key"
  secret_key: "github_token"

default_capability_tags:
  - "code_repository"

tools:
  - name: "list_repos"
    description: "List repositories for a user or organization"
    input_schema:
      type: object
      properties:
        owner:
          type: string
          description: "Repository owner"
      required: ["owner"]
```

## Official MCP Servers

Reference official MCP server implementations:
- https://github.com/modelcontextprotocol/servers

## Platform Tools Reference

See existing platform tools:
- `imports/packages/platform/system/tools/`
- `imports/packages/platform/system/mcp_server_definitions.yaml`
