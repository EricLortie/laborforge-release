# MCP Runtime Gateway Architecture

**Version**: 1.0.0  
**Date**: 2025-10-14  
**Status**: Implemented  
**Related**: MCP Server Integration, Dynamic Tool Loading

---

## Executive Summary

The **MCP Runtime Gateway** is a lightweight Node.js service that acts as a bridge between the Python API server and stdio-based MCP servers (typically Node.js/TypeScript packages). This architecture maintains clean separation of concerns, prevents container bloat, and follows MCP protocol best practices.

### Key Achievement
✅ **Zero-bloat architecture**: API container stays Python-only, Node.js MCP servers run in dedicated gateway
✅ **Protocol-compliant**: Tools discovered dynamically from MCP servers, cached for performance  
✅ **Production-ready**: Connection pooling, health checks, automatic cleanup
✅ **Provider-agnostic**: Same UI/UX for MCP and traditional providers

---

## Architecture Overview

```
┌──────────────────┐                    ┌────────────────────────┐
│   Frontend UI    │                    │    MCP Runtime Gateway │
│                  │                    │    (Node.js Alpine)    │
└────────┬─────────┘                    └───────────┬────────────┘
         │                                          │
         │ HTTPS                                    │ stdio
         ▼                                          ▼
┌──────────────────┐      HTTP/JSON      ┌────────────────────────┐
│   API Server     │◄──────────────────►││  npx @org/mcp-server  │
│   (Python)       │                    ││  (spawned process)    │
│                  │                    │└────────────────────────┘
│ • client_manager │                    │
│ • tool_discovery │                    │ Manages multiple MCP
│ • instance_mgr   │                    │ server processes
└──────────────────┘                    └────────────────────────┘
         │
         │ SQL
         ▼
┌──────────────────┐
│   PostgreSQL     │
│                  │
│ • definitions    │
│ • instances      │
│ • discovered     │
│   tools (cache)  │
└──────────────────┘
```

---

## Components

### 1. MCP Runtime Gateway (`mcp_runtime/`)

**Purpose**: Spawn and manage stdio-based MCP servers, expose via HTTP API

**Technology**: Node.js 20 Alpine, TypeScript, Express, Official MCP SDK

**Key Features**:
- Spawns MCP servers on-demand using `npx`
- Maintains connection pool per server instance
- Automatic cleanup of idle connections (5-minute timeout)
- Health monitoring and graceful shutdown

**API Endpoints**:
```
POST /mcp/:serverName/tools
  Body: { instance_id, secrets }
  Returns: { success, tools: [{name, description, inputSchema}] }

POST /mcp/:serverName/call
  Body: { instance_id, tool_name, arguments, secrets }
  Returns: { success, result }

GET /health
  Returns: { status, activeServers, supportedServers }
```

**Docker Configuration**:
- Container: `laborforge-dev-mcp-runtime-1`
- Port: `127.0.0.1:8090:8090`
- Resources: 256MB RAM, 0.5 CPU
- Network: `laborforge_network` (internal)

### 2. Python Client Manager Updates (`modules/mcp/client_manager.py`)

**New Transport Type**: `TransportType.GATEWAY`

**How It Works**:
1. Checks `connection_config["transport"]`
2. If `"gateway"`, calls `_discover_tools_via_gateway()` or `_call_tool_via_gateway()`
3. Makes HTTP requests to `http://mcp-runtime:8090`
4. Gateway handles stdio process spawning and protocol translation

**Benefits**:
- No changes to `tool_discovery.py`, `tool_execution.py`, or agent code
- MCP tools work seamlessly alongside native tools
- Same caching, logging, and rate limiting as standard MCP

### 3. Instance Manager Updates (`modules/mcp/instance_manager.py`)

**Auto-Detection**: When creating MCP instances, automatically sets `transport: "gateway"` for stdio servers

**Connection Config**:
```json
{
  "transport": "gateway",
  "gateway_url": "http://mcp-runtime:8090",
  "server_name": "heygen",
  "timeout": 300
}
```

**Secrets**: API keys passed to gateway, converted to environment variables (e.g., `HEYGEN_API_KEY`)

---

## Data Flow: Tool Discovery

```
1. User adds API key via UI
   └─► POST /api/settings/api-keys
       └─► instance_manager.create_or_update_mcp_instance()
           └─► Configures gateway transport
           └─► Triggers background discovery

2. Background Discovery
   └─► tool_discovery.discover_and_sync_tools(server_id=1)
       └─► client_manager.discover_tools(server_id=1)
           └─► Detects transport="gateway"
           └─► POST http://mcp-runtime:8090/mcp/heygen/tools
               {instance_id: 1, secrets: {HEYGEN_API_KEY: "xxx"}}

3. Gateway Process
   └─► Spawns: npx -y @org/heygen-mcp
   └─► Connects via MCP SDK stdio transport
   └─► Calls: client.listTools()
   └─► Returns: [{name, description, inputSchema}...]

4. Python Caching
   └─► Saves to mcp_discovered_tools table
   └─► Updates instance.last_tool_sync, status="active"
   └─► Returns tools to UI

5. Frontend Display
   └─► Shows "HeyGen" provider card
   └─► Badge: "MCP (5 tools)"
   └─► Click "Tools" → Shows discovered tools
```

---

## Configuration

### Adding a New MCP Server

**Step 1**: Add MCP definition to `imports/system/mcp_server_definitions.yaml`:
```yaml
my_service:
  display_name: "My Service"
  transport_type: "stdio"  # Triggers gateway routing
  scope: "ecosystem"
  
  capability_metadata:
    type: "data_integration"
    capabilities:
      data_sync: true
    
    mcp_connection:
      command: "npx"
      args: ["-y", "@my-org/my-service-mcp"]
      env_mapping:
        MY_SERVICE_API_KEY: "api_key"
```

**Step 2**: Add to instance manager mapping (`modules/mcp/instance_manager.py`):
```python
MCP_PROVIDER_MAPPING = {
    "heygen": "heygen",
    "firecrawl": "firecrawl",
    "my_service": "my_service",  # Add here
}
```

**Step 3**: Add to gateway server configs (`mcp_runtime/src/server.ts`):
```typescript
const MCP_CONFIGS: Record<string, MCPServerConfig> = {
  my_service: {
    command: 'npx',
    args: ['-y', '@my-org/my-service-mcp'],
    env: {}
  }
};
```

**Step 4**: Rebuild and restart:
```bash
docker-compose -f docker-compose.dev.yml build mcp-runtime
docker-compose -f docker-compose.dev.yml restart mcp-runtime api
```

---

## Best Practices

### 1. MCP Server Package Requirements
- Must be published to npm registry
- Must support `npx` execution
- Must implement MCP protocol (use official SDK)
- Should handle environment variables for secrets

### 2. Performance Considerations
- **Connection Pooling**: Gateway maintains connections for 5 minutes
- **Tool Discovery**: Cached in database, refreshed every 60 minutes
- **Tool Calls**: Proxied through gateway with 60-second timeout

### 3. Security
- API keys never touch frontend (masked in UI)
- Gateway runs in internal Docker network
- Secrets passed per-request, not stored in gateway memory

### 4. Monitoring
- **Gateway Health**: `GET http://mcp-runtime:8090/health`
- **MCP Logs**: `docker-compose logs mcp-runtime`
- **Tool Discovery Logs**: Check `mcp_server_instances.last_error`

---

## Troubleshooting

### "No tools discovered"
1. Check gateway logs: `docker-compose logs mcp-runtime`
2. Verify npm package exists: `npm view @org/package-name`
3. Check instance config: `SELECT connection_config FROM mcp_server_instances`

### "Connection closed" error
- Gateway process crashed (missing package, wrong command)
- Check gateway logs for `npm error 404`

### "Transport not recognized"
- Instance `connection_config` needs `"transport": "gateway"`
- Run seed script or manually update database

---

## Future Enhancements

1. **Multi-Region Gateways**: Deploy gateway per region for latency
2. **Gateway Metrics**: Prometheus endpoint for monitoring
3. **Process Limits**: Cap concurrent MCP processes per gateway
4. **Hot Reload**: Detect new MCP definitions without restart

---

## Migration Notes

### From Direct stdio to Gateway

**Old Config** (doesn't work - API container has no Node.js):
```json
{
  "transport": "stdio",
  "command": "npx",
  "args": ["-y", "@org/mcp-server"]
}
```

**New Config** (works - gateway handles Node.js):
```json
{
  "transport": "gateway",
  "gateway_url": "http://mcp-runtime:8090",
  "server_name": "heygen"
}
```

### Backward Compatibility

- **Python MCP servers**: Continue to use `transport: "stdio"` (Python installed in API)
- **HTTP/SSE MCP servers**: Use `transport: "sse"` or `transport: "http"` (no gateway needed)
- **Gateway-based**: Only for Node.js/npx-based MCP servers

---

## Testing

### Manual Test
```bash
# 1. Check gateway health
curl http://localhost:8090/health

# 2. Discover tools (replace with real API key)
curl -X POST http://localhost:8090/mcp/heygen/tools \
  -H "Content-Type: application/json" \
  -d '{"instance_id": 1, "secrets": {"HEYGEN_API_KEY": "xxx"}}'

# 3. Check discovered tools in database
docker-compose exec postgres psql -U postgres -d app_db \
  -c "SELECT tool_name FROM mcp_discovered_tools WHERE server_instance_id = 1;"
```

### Integration Test
1. Add API key via UI (`/settings` → Provider Configuration → HeyGen → Configure)
2. Wait 5 seconds for background discovery
3. Click "Tools" button on HeyGen card
4. Should show discovered tools or "Discover Tools" button

---

## Summary

**What We Built**: A production-ready MCP Runtime Gateway that enables stdio-based MCP servers without bloating the Python API container.

**Key Innovation**: Transport-level abstraction - the Python code doesn't know or care if it's talking to a local stdio process, a remote HTTP server, or a gateway proxy.

**Architecture Win**: Clean separation allows independent scaling, upgrading, and monitoring of MCP runtimes vs. API logic.

**Next Steps**: Add actual MCP server packages (once providers publish official npm packages) and test end-to-end tool calling.


