# MCP Runtime Gateway Implementation

## Purpose

The MCP Runtime Gateway is a Node.js service that spawns and manages stdio-based MCP servers (like `npx @mendable/firecrawl-mcp-server`) and exposes them via HTTP/SSE to the Python API.

**Why it exists**: Python doesn't easily spawn npm/npx processes. The MCP SDK is Node.js-native. This gateway acts as a bridge.

## Architecture

```
Python API (FastAPI)
  ↓ HTTP POST
MCP Runtime Gateway (Node.js/Express on port 8090)
  ↓ stdio
MCP Server Process (npx @mendable/firecrawl-mcp-server)
```

## Endpoints

### GET `/health`
Health check endpoint.

**Response**:
```json
{
  "status": "healthy",
  "uptime": 12345,
  "active_servers": 2
}
```

### POST `/mcp/:serverName/tools`
Discover tools from an MCP server.

**Request**:
```json
{
  "secrets": {
    "FIRECRAWL_API_KEY": "fc-xxx"
  }
}
```

**Response**:
```json
{
  "tools": [
    {
      "name": "firecrawl_scrape",
      "description": "Scrape a URL",
      "inputSchema": { ... }
    }
  ]
}
```

### POST `/mcp/:serverName/call`
Execute a tool on an MCP server.

**Request**:
```json
{
  "tool_name": "firecrawl_scrape",
  "arguments": {
    "url": "https://example.com"
  },
  "secrets": {
    "FIRECRAWL_API_KEY": "fc-xxx"
  }
}
```

**Response**:
```json
{
  "result": {
    "markdown": "# Example\n\nPage content..."
  }
}
```

## Configuration

MCP server configurations are hardcoded in `mcp_runtime/src/server.ts`:

```typescript
const MCP_CONFIGS: Record<string, MCPServerConfig> = {
  firecrawl: {
    command: 'npx',
    args: ['-y', '@mendable/firecrawl-mcp-server'],
    env: {}
  }
};
```

**Adding a new MCP server**:
1. Add entry to `MCP_CONFIGS`
2. Ensure `serverName` matches key
3. Restart mcp-runtime container

## Process Management

### Spawning
Gateway spawns MCP servers on-demand using `StdioClientTransport` from `@modelcontextprotocol/sdk`.

### Connection Pooling
Active connections stored in `serverRegistry` Map. Reused across requests.

### Timeout
Servers auto-terminate after 5 minutes of inactivity (TODO: implement).

## Secrets Handling

Secrets (API keys) are:
1. Stored base64-encoded in database (`mcp_server_instances.secrets`)
2. Decoded by Python `client_manager.py`
3. Sent to gateway as plain text in request body
4. Injected as environment variables when spawning MCP server

**Security**: Secrets never logged. Only passed via POST body (HTTPS in production).

## Error Handling

### Common Errors

#### "MCP server configuration not found"
- MCP server not in `MCP_CONFIGS`
- Check `serverName` parameter matches config key

#### "Connection closed"
- MCP server process crashed immediately
- Usually bad API key or missing dependency
- **Cannot debug**: MCP SDK doesn't expose child process stdout/stderr

#### "Failed to spawn MCP server"
- npm/npx not available in container
- Package name incorrect
- Network issue downloading package

### Debugging

**Limited debugging**: MCP SDK wraps child process. Cannot attach stdout/stderr handlers.

**Workaround**: Test MCP server standalone:
```bash
docker-compose -f docker/docker-compose.dev.yml exec mcp-runtime sh
FIRECRAWL_API_KEY=your_key npx -y @mendable/firecrawl-mcp-server
```

## Docker Configuration

### Dockerfile (`mcp_runtime/Dockerfile`)
```dockerfile
FROM node:20-alpine

# Install git (required by npx for GitHub packages)
RUN apk add --no-cache git

WORKDIR /app

COPY package.json ./
RUN npm install --production

COPY tsconfig.json ./
COPY src ./src
RUN npm run build

EXPOSE 8090

CMD ["node", "dist/server.js"]
```

### Docker Compose (`docker/docker-compose.dev.yml`)
```yaml
mcp-runtime:
  build:
    context: ../mcp_runtime
    dockerfile: Dockerfile
  container_name: laborforge-mcp-runtime
  ports:
    - "8090:8090"
  environment:
    - NODE_ENV=development
    - PORT=8090
  healthcheck:
    test: ["CMD", "wget", "--spider", "-q", "http://localhost:8090/health"]
    interval: 30s
    timeout: 10s
    retries: 3
```

## Python Integration

### Client Manager (`modules/mcp/client_manager.py`)

Routes MCP requests to appropriate transport:

```python
async def _discover_tools_via_gateway(self, server, definition):
    gateway_url = server.connection_config.get("gateway_url", "http://mcp-runtime:8090")
    server_name = definition.name
    
    # Decode base64 API key
    secrets = {}
    if server.secrets:
        for key, value in server.secrets.items():
            if key == "api_key":
                decoded_value = base64.b64decode(value).decode('utf-8')
                env_key = f"{server_name.upper()}_API_KEY"
                secrets[env_key] = decoded_value
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{gateway_url}/mcp/{server_name}/tools",
            json={"secrets": secrets}
        )
        return response.json()
```

### Instance Manager (`modules/mcp/instance_manager.py`)

Auto-creates MCP instances with gateway transport:

```python
connection_config = {
    "transport": "gateway",
    "gateway_url": "http://mcp-runtime:8090",
    "server_name": "firecrawl"
}
```

## Launcher Integration

`installer/launcher.py` includes mcp-runtime in all operations:

- Container listing
- Health checks
- Start/stop/restart
- Rebuild

## Known Issues

### 1. Cannot Capture Process Output
MCP SDK's `StdioClientTransport` doesn't expose child process. Cannot attach stdout/stderr handlers.

**Impact**: Silent failures. No way to see why MCP server crashed.

**Workaround**: Test MCP servers manually in container before integrating.

### 2. No Process Lifecycle Management
Spawned processes never killed. Accumulate over time.

**Impact**: Memory leak. Container restarts required.

**Solution**: Implement timeout + cleanup (TODO).

### 3. No Connection Pooling Limits
Unlimited MCP server spawns per request.

**Impact**: DOS risk. Malicious requests could spawn 1000 processes.

**Solution**: Add max concurrent connections limit (TODO).

### 4. Secrets in Request Body
API keys sent as plain text in POST body.

**Impact**: Logged if debug enabled. Visible in network traces.

**Solution**: Use request headers or JWT tokens instead (TODO).

## Testing

### Health Check
```bash
curl http://localhost:8090/health
```

### Tool Discovery (Firecrawl)
```bash
curl -X POST http://localhost:8090/mcp/firecrawl/tools \
  -H "Content-Type: application/json" \
  -d '{"secrets": {"FIRECRAWL_API_KEY": "your_key"}}'
```

### Tool Execution (Firecrawl)
```bash
curl -X POST http://localhost:8090/mcp/firecrawl/call \
  -H "Content-Type: application/json" \
  -d '{
    "tool_name": "firecrawl_scrape",
    "arguments": {"url": "https://example.com"},
    "secrets": {"FIRECRAWL_API_KEY": "your_key"}
  }'
```

## Future Enhancements

1. **Process Lifecycle**
   - Auto-kill idle servers after 5 min
   - Restart crashed servers
   - Health checks per MCP server

2. **Connection Pooling**
   - Max N connections per MCP type
   - LRU eviction
   - Warmup on gateway startup

3. **Security**
   - Move secrets to headers or JWT
   - Rate limiting per ecosystem
   - Audit logging

4. **Monitoring**
   - Prometheus metrics
   - Tool execution latency
   - Error rates per MCP server

5. **Debug Mode**
   - Optional verbose logging
   - Capture spawned process output
   - Store last N error messages

## Alternatives Considered

### Option A: Python Spawns MCP Servers Directly
**Pros**: No gateway needed, simpler architecture
**Cons**: Python doesn't have good npm/npx support, MCP SDK is Node.js-native

### Option B: HTTP-Only MCP Servers
**Pros**: No stdio complexity, easier debugging
**Cons**: Most MCP servers use stdio (Firecrawl, HeyGen, etc.)

### Option C: Docker-in-Docker MCP Servers
**Pros**: Complete isolation, resource limits
**Cons**: Heavyweight, slow startup, complex orchestration

**Decision**: Gateway chosen for balance of simplicity and compatibility with stdio-based MCP ecosystem.


