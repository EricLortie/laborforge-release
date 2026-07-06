# MCP Runtime Gateway - CLAUDE.md

Node.js HTTP-to-stdio gateway for MCP (Model Context Protocol) servers.

## Quick Reference

```bash
# Development
npm install
npm run dev             # Watch mode with auto-reload

# Build
npm run build           # Compile TypeScript → dist/
npm start               # Run compiled JS

# Docker (preferred)
docker compose -f docker/docker-compose.dev.yml build mcp-runtime
docker compose -f docker/docker-compose.dev.yml up -d mcp-runtime

# Production compose
docker compose -f docker/docker-compose.yml build mcp-runtime
docker compose -f docker/docker-compose.yml up -d mcp-runtime
```

## Purpose

Bridge between Python backend and stdio-based MCP servers:
- Python can't run npx/npm directly
- Most MCP servers use stdio transport
- Gateway spawns processes and proxies requests via HTTP

## Architecture

```
Python API (httpx POST)
    ↓
Express Server (:8090)
    ↓
getOrCreateServer() - Connection pooling
    ↓
StdioClientTransport - Spawn npx process
    ↓
@modelcontextprotocol/sdk Client
    ↓
Child Process (MCP server)
```

## Endpoints

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `/health` | GET | Health check |
| `/mcp/:serverName/tools` | POST | Discover available tools |
| `/mcp/:serverName/call` | POST | Execute a tool |
| `/mcp/:serverName/resources` | POST | List available resources |
| `/mcp/:serverName/resources/read` | POST | Read a specific resource |
| `/mcp/:serverName/prompts` | POST | List available prompts |
| `/mcp/:serverName/prompts/get` | POST | Get a specific prompt |

**Request body (tools/call):**
```json
{
  "instance_id": 42,
  "tool_name": "firecrawl_scrape",
  "arguments": { "url": "https://example.com" },
  "secrets": { "FIRECRAWL_API_KEY": "..." },
  "install_command": "npx -y @mendable/firecrawl-mcp-server"
}
```

**Dynamic Server Configuration:**
- `install_command` (optional) enables registry-sourced MCP servers
- If provided, the gateway parses it and spawns the server dynamically
- If not provided, falls back to static `MCP_CONFIGS`
- Example: `"npx -y @modelcontextprotocol/server-github"` → spawns GitHub MCP server

## Key Files

| File | Purpose |
|------|---------|
| `src/server.ts` | Express server, all endpoints (288 lines) |
| `package.json` | Dependencies and scripts |
| `Dockerfile` | Multi-stage build |

## Adding an MCP Server

1. Add to `MCP_CONFIGS` in `src/server.ts`:
   ```typescript
   const MCP_CONFIGS: Record<string, MCPServerConfig> = {
     firecrawl: {
       command: 'npx',
       args: ['-y', '@mendable/firecrawl-mcp-server'],
       env: {}
     },
     // Add new server:
     myserver: {
       command: 'npx',
       args: ['-y', 'my-mcp-package'],
       env: {}
     }
   };
   ```

2. Rebuild container:
   ```bash
   docker compose -f docker/docker-compose.dev.yml build mcp-runtime
   docker compose -f docker/docker-compose.dev.yml up -d mcp-runtime
   ```

## Connection Pooling

- **Map-based**: `serverRegistry` indexed by `{instanceId}-{serverName}`
- **Lazy spawn**: Servers created on first request
- **Idle cleanup**: 5-minute timeout, checked every minute
- **Graceful shutdown**: SIGTERM closes all connections

## Multi-Tenant Context

Headers from Python are passed as environment variables to spawned processes:

| Header | Environment Variable |
|--------|---------------------|
| `X-Ecosystem-ID` | `LABORFORGE_ECOSYSTEM_ID` |
| `X-Agent-ID` | `LABORFORGE_AGENT_ID` |
| `X-User-ID` | `LABORFORGE_USER_ID` |
| `X-Conversation-ID` | `LABORFORGE_CONVERSATION_ID` |

## Deployment Contract

- Dev and prod both run the same `mcp-runtime` gateway service on the internal Docker network.
- Python services should resolve the gateway through `MCP_RUNTIME_GATEWAY_URL` (default `http://mcp-runtime:8090`).
- Treat this service as required infrastructure for stdio/runtime-installed MCP servers, not a local-only convenience.

## Port Binding

- Container: 8090
- Host (dev): 127.0.0.1:17090
- Docker internal: mcp-runtime:8090 (used by Python API and workers)

## Dependencies

- `@modelcontextprotocol/sdk` - MCP protocol implementation
- `express` - HTTP server
- `uuid` - Unique identifiers

## Gotchas

1. **No process output capture**: If spawned MCP server crashes, no stderr visible
2. **Secrets in request body**: API keys sent as plain text (HTTPS only in prod)
3. **No clustering**: Single Node.js process, no horizontal scaling
4. **No auth**: Relies on Docker network isolation

## Integration with Python

Python uses httpx to call gateway:

```python
# modules/mcp/client_manager.py
response = await client.post(
    f"http://mcp-runtime:8090/mcp/{server_name}/tools",
    json={"instance_id": server.id, "secrets": secrets},
    headers=context_headers
)
```

## Debugging

```bash
# View logs
docker compose -f docker/docker-compose.dev.yml logs -f mcp-runtime

# Check health
curl http://localhost:17090/health

# Test tool discovery
curl -X POST http://localhost:17090/mcp/firecrawl/tools \
  -H "Content-Type: application/json" \
  -d '{"instance_id": 1, "secrets": {"FIRECRAWL_API_KEY": "..."}}'
```
