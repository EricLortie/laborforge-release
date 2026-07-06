# Converting Admin Server to Real MCP Server

## Current State

### What Exists
```python
# modules/mcp_servers/admin/server.py
class AdminServer:
    async def sync_models_from_api(self, provider: str, ecosystem_id: int):
        # Direct Python method
        pass
```

```python
# modules/tools/mcp_admin_tools.py
@tool
def sync_models_from_provider(provider: str, ecosystem_id: int = 1) -> str:
    from modules.mcp_servers.admin.server import MCPAdminServer
    server = MCPAdminServer()
    result = server.sync_models_from_api(provider, ecosystem_id)  # Direct call
    return result
```

**Problem**: No MCP protocol involved. Just Python function calls.

## Why Convert to Real MCP?

### 1. **Validates MCP Infrastructure**
- Tests entire flow: seeding → discovery → tool execution
- Proves MCP gateway works (or finds bugs)
- Reference implementation for future internal MCP servers

### 2. **Consistent Architecture**
- Admin Server actually becomes an MCP server (not just named that)
- All tool providers use same pattern (native tools, MCP tools)
- Easier to understand for new developers

### 3. **Tests Admin Agent MCP Integration**
- Admin Agent gets MCP tools via discovery (not hardcoded imports)
- Scheduled tasks use MCP client (tests reliability)
- If it works for admin, it'll work for other agents

### 4. **Enables Multi-Agent Access**
- Other agents could use admin tools (if permissions allow)
- Platform-wide tool sharing pattern validated
- Foundation for future system-level MCP servers

### 5. **Dogfooding**
- We use our own MCP infrastructure
- Forces us to make it production-ready
- Exposes pain points early

## What's Involved

### Phase 1: Convert Server to MCP Protocol (2-3 days)

#### 1.1 Make AdminServer an MCP Server
```python
# modules/mcp_servers/admin/mcp_server.py (NEW FILE)
from fastapi import FastAPI
from sse_starlette.sse import EventSourceResponse
import asyncio
import json

app = FastAPI()

class AdminMCPServer:
    """MCP-compliant admin server using HTTP/SSE transport."""
    
    def __init__(self):
        self.tools = self._register_tools()
        self.admin_server = AdminServer()  # Reuse existing implementation
    
    def _register_tools(self):
        """Register tools in MCP format."""
        return [
            {
                "name": "sync_models_from_provider",
                "description": "Discover new models, update pricing for existing models",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "provider": {"type": "string"},
                        "ecosystem_id": {"type": "integer", "default": 1}
                    },
                    "required": ["provider"]
                }
            },
            # ... other 5 tools
        ]
    
    async def list_tools(self):
        """MCP tools/list handler."""
        return {"tools": self.tools}
    
    async def call_tool(self, name: str, arguments: dict):
        """MCP tools/call handler."""
        if name == "sync_models_from_provider":
            result = await self.admin_server.sync_models_from_api(
                provider=arguments["provider"],
                ecosystem_id=arguments.get("ecosystem_id", 1)
            )
            return {"content": [{"type": "text", "text": json.dumps(result)}]}
        # ... other tools
        raise ValueError(f"Unknown tool: {name}")

# FastAPI endpoints
admin_mcp = AdminMCPServer()

@app.get("/health")
async def health():
    return {"status": "healthy", "service": "Admin MCP Server"}

@app.post("/mcp/tools/list")
async def mcp_list_tools():
    return await admin_mcp.list_tools()

@app.post("/mcp/tools/call")
async def mcp_call_tool(request: dict):
    return await admin_mcp.call_tool(
        name=request["name"],
        arguments=request.get("arguments", {})
    )

# SSE endpoint for streaming (optional)
@app.get("/mcp/sse")
async def mcp_sse():
    async def event_generator():
        # MCP SSE protocol implementation
        pass
    return EventSourceResponse(event_generator())
```

#### 1.2 Create Dockerfile
```dockerfile
# modules/mcp_servers/admin/Dockerfile
FROM python:3.11-slim

WORKDIR /app

# Copy requirements
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Expose MCP server port
EXPOSE 8081

# Run server
CMD ["uvicorn", "modules.mcp_servers.admin.mcp_server:app", "--host", "0.0.0.0", "--port", "8081"]
```

#### 1.3 Add to Docker Compose
```yaml
# docker/docker-compose.dev.yml
services:
  # ... existing services ...
  
  mcp-admin:
    build:
      context: ../
      dockerfile: modules/mcp_servers/admin/Dockerfile
    container_name: laborforge-mcp-admin
    ports:
      - "8081:8081"
    environment:
      - DATABASE_URL=${DATABASE_URL}
      - REDIS_URL=${REDIS_URL}
    depends_on:
      - postgres
      - redis
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8081/health"]
      interval: 30s
      timeout: 10s
      retries: 3
```

### Phase 2: Update Seeding (1 day)

#### 2.1 Move Definition to Unified YAML
```yaml
# imports/system/mcp_server_definitions.yaml
mcp_servers:
  # ... existing (firecrawl, heygen) ...
  
  admin:
    display_name: "Admin MCP Server"
    description: "Platform administration and model management tools"
    transport_type: "http"  # HTTP/SSE, not stdio
    scope: "platform"  # Available to all ecosystems
    is_official: false
    is_internal: true
    
    required_secrets: []  # Uses database connection from environment
    
    config_schema:
      type: "object"
      properties: {}
    
    default_permissions:
      permission_level: "admin"
      rate_limit_per_minute: 30
    
    capability_metadata:
      type: "system_management"
      capabilities:
        model_sync: true
        capability_management: true
        system_stats: true
        provider_validation: true
```

#### 2.2 Uncomment Seeding Code
```python
# modules/seed_complete_database.py
def seed_platform_mcp_instances(db: Session):
    """Seed platform-wide MCP server instances."""
    logger.info("INFO: Seeding platform-wide MCP instances...")
    
    # Get Admin MCP definition
    admin_def = db.query(MCPServerDefinition).filter_by(name='admin').first()
    
    if not admin_def:
        logger.warning("Admin MCP definition not found - ensure mcp_server_definitions.yaml is loaded")
        return
    
    # Check if platform admin instance already exists
    existing_instance = db.query(MCPServerInstance).filter_by(
        definition_id=admin_def.id,
        ecosystem_id=None  # Platform-wide
    ).first()
    
    if existing_instance:
        logger.info(f"Platform admin MCP instance already exists: {existing_instance.instance_name}")
        return
    
    # Create platform admin instance
    admin_instance = MCPServerInstance(
        definition_id=admin_def.id,
        ecosystem_id=None,  # Platform-wide, accessible to all ecosystems
        instance_name='Admin MCP Server (Platform)',
        container_name='laborforge-mcp-admin',
        status='active',  # Will be verified by health check
        connection_config={
            'url': 'http://mcp-admin:8081',  # Internal Docker network
            'transport': 'http'
        },
        region=None,
        enabled=True
    )
    
    db.add(admin_instance)
    db.commit()
    
    logger.info(f"SUCCESS: Created platform admin MCP instance: {admin_instance.instance_name}")
```

#### 2.3 Grant Admin Agent Access
```python
# modules/seed_complete_database.py
def seed_admin_agent_mcp_permissions(db: Session):
    """Grant Admin Agent access to platform admin MCP server."""
    logger.info("INFO: Seeding Admin Agent MCP permissions...")
    
    # Get Admin Agent
    admin_agent = db.query(Agent).filter_by(name="Admin Agent").first()
    if not admin_agent:
        logger.warning("Admin Agent not found")
        return
    
    # Get platform admin MCP instance
    admin_instance = db.query(MCPServerInstance).filter_by(
        ecosystem_id=None,  # Platform-wide
        instance_name='Admin MCP Server (Platform)'
    ).first()
    
    if not admin_instance:
        logger.warning("Platform admin MCP instance not found")
        return
    
    # Check if permission already exists
    existing_perm = db.query(AgentMCPPermission).filter_by(
        agent_id=admin_agent.id,
        mcp_instance_id=admin_instance.id
    ).first()
    
    if existing_perm:
        logger.info("Admin Agent MCP permission already exists")
        return
    
    # Create permission
    permission = AgentMCPPermission(
        agent_id=admin_agent.id,
        mcp_instance_id=admin_instance.id,
        allowed_tools=None,  # All tools allowed
        denied_tools=[],
        permission_level="admin",
        rate_limit_per_minute=100,
        enabled=True
    )
    
    db.add(permission)
    db.commit()
    
    logger.info("SUCCESS: Granted Admin Agent access to platform admin MCP server")
```

### Phase 3: Update Admin Agent (1 day)

#### 3.1 Remove Hardcoded Tool Imports
```python
# modules/seed_complete_database.py
def seed_admin_agent(db: Session):
    """Seed Admin Agent with MCP tool discovery."""
    # ... existing agent creation ...
    
    # OLD WAY (remove this):
    # from modules.tools.mcp_admin_tools import MCP_ADMIN_TOOLS
    # admin_agent.tools = [tool.name for tool in MCP_ADMIN_TOOLS]
    
    # NEW WAY: Tools discovered from MCP server at runtime
    admin_agent.tools = []  # Empty - will be populated by MCP discovery
    admin_agent.settings = {
        "mcp_discovery": {
            "enabled": true,
            "auto_discover_on_start": true
        }
    }
    
    db.add(admin_agent)
    db.commit()
```

#### 3.2 Update Agent Tool Registry
```python
# modules/tools/langchain_adapter.py
def get_available_tools(agent_id: int, db: Session) -> List[Tool]:
    """Get all tools available to an agent, including MCP tools."""
    tools = []
    
    # 1. Get native tools
    native_tools = get_native_tools_for_agent(agent_id, db)
    tools.extend(native_tools)
    
    # 2. Get MCP tools from associated MCP servers
    from modules.mcp.tool_discovery import get_tool_discovery_service
    discovery_service = get_tool_discovery_service()
    mcp_tools = discovery_service.get_tools_for_agent(agent_id)
    
    # Convert MCP tools to LangChain Tool format
    for mcp_tool in mcp_tools:
        langchain_tool = create_langchain_tool_from_mcp(mcp_tool)
        tools.append(langchain_tool)
    
    return tools
```

### Phase 4: Update MCP Client to Support HTTP Transport (1 day)

```python
# modules/mcp/client_manager.py
async def _discover_tools_via_http(self, server, definition):
    """Discover tools from HTTP-based MCP server."""
    url = server.connection_config.get("url")
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{url}/mcp/tools/list",
            json={}
        )
        response.raise_for_status()
        return response.json()

async def _call_tool_via_http(self, server, definition, tool_name, arguments):
    """Execute tool on HTTP-based MCP server."""
    url = server.connection_config.get("url")
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{url}/mcp/tools/call",
            json={
                "name": tool_name,
                "arguments": arguments
            }
        )
        response.raise_for_status()
        return response.json()
```

### Phase 5: Update Launcher (30 min)

```python
# installer/launcher.py
LABORFORGE_SERVICES = [
    "api",
    "frontend",
    "postgres",
    "redis",
    "pgadmin",
    "mcp-runtime",
    "mcp-admin"  # ADD THIS
]
```

## Testing Plan

### 1. Container Startup
```bash
docker-compose -f docker/docker-compose.dev.yml up -d mcp-admin
docker-compose -f docker/docker-compose.dev.yml logs mcp-admin
curl http://localhost:8081/health
```

### 2. MCP Protocol
```bash
# List tools
curl -X POST http://localhost:8081/mcp/tools/list

# Call tool
curl -X POST http://localhost:8081/mcp/tools/call \
  -H "Content-Type: application/json" \
  -d '{
    "name": "sync_models_from_provider",
    "arguments": {"provider": "openai", "ecosystem_id": 1}
  }'
```

### 3. Seeding
```bash
# Reset database
python scripts/reset_complete_database.py

# Check database
psql -U laborforge -d laborforge_db -c "SELECT * FROM mcp_server_instances WHERE ecosystem_id IS NULL;"
# Should show: Admin MCP Server (Platform)

psql -U laborforge -d laborforge_db -c "
  SELECT a.name, mcp.instance_name, amp.permission_level 
  FROM agent_mcp_permissions amp
  JOIN agents a ON amp.agent_id = a.id
  JOIN mcp_server_instances mcp ON amp.mcp_instance_id = mcp.id
  WHERE a.name = 'Admin Agent';
"
# Should show: Admin Agent → Admin MCP Server (Platform)
```

### 4. Tool Discovery
```bash
# Via API
curl http://localhost:3000/api/mcp-servers/1/tools
# Should show: sync_models_from_provider, update_model_capabilities, etc.

# Via Admin Agent
# Create conversation with Admin Agent
# Send: "What tools do you have available?"
# Should mention: sync_models_from_provider (discovered via MCP)
```

### 5. Tool Execution
```bash
# Via Admin Agent
# Send: "Sync models from OpenAI provider"
# Agent should:
# 1. Identify tool: sync_models_from_provider
# 2. Call tool via MCP client
# 3. MCP client routes to http://mcp-admin:8081/mcp/tools/call
# 4. Admin MCP server executes tool
# 5. Results returned to agent
```

### 6. Scheduled Tasks
```python
# Check that scheduled tasks still work
# runtime/main.py should use MCP client, not direct Python imports
```

## Benefits After Conversion

### Immediate
- ✅ MCP infrastructure validated with real use case
- ✅ Admin Server actually is an MCP server
- ✅ Reference implementation for future internal MCP servers
- ✅ Tests entire MCP flow (seeding → discovery → execution)

### Medium-term
- ✅ Other agents can use admin tools (if permissions granted)
- ✅ Admin tools exposed via standardized protocol
- ✅ Could add more admin tools without changing agent code
- ✅ Foundation for system-level tool sharing

### Long-term
- ✅ Pattern for all internal MCP servers
- ✅ Consistent architecture (all tools via MCP or native)
- ✅ Easier to add external MCP servers (proven pattern)
- ✅ Could containerize and scale admin MCP server independently

## Risks

### 1. Complexity
- **Risk**: More moving parts (container, network, protocol)
- **Mitigation**: Good logging, health checks, comprehensive tests

### 2. Latency
- **Risk**: Network call overhead vs. direct Python
- **Mitigation**: Minimal (localhost container network ~1ms), acceptable for scheduled tasks

### 3. Debugging
- **Risk**: Harder to debug across container boundary
- **Mitigation**: Structured logging, error messages, MCP protocol is simple HTTP/JSON

### 4. Maintenance
- **Risk**: Another container to manage
- **Mitigation**: Already managing mcp-runtime, similar pattern

## Recommendation

**YES, convert it.** Here's why:

1. **Forces MCP Infrastructure to Work** - If it doesn't work for admin server, it won't work for external servers
2. **Low Risk** - Admin tools already work, just changing how they're called
3. **High Value** - Validates entire MCP system end-to-end
4. **Good Test** - Admin Agent is perfect test case (scheduled tasks, critical functionality)
5. **Time Investment Reasonable** - ~5 days total, lots of reusable code

### Suggested Approach

1. **Week 1**: Convert admin server to MCP protocol (Phase 1-2)
2. **Week 2**: Update seeding and agent integration (Phase 3-5)
3. **Week 3**: Test thoroughly, fix bugs, document

If it works for admin server, you have:
- Proven MCP infrastructure
- Reference implementation
- Foundation for Firecrawl, HeyGen, and future MCP integrations

If it doesn't work, you discover MCP issues early with a controlled test case instead of fighting with external servers you don't control.

## Next Steps

1. **Create branch**: `feature/admin-mcp-conversion`
2. **Start with Phase 1**: Get admin MCP server running standalone
3. **Test protocol manually**: curl commands to verify tools work
4. **Then Phase 2**: Update seeding
5. **Finally Phase 3**: Update Admin Agent to use MCP discovery

Want me to start implementing this?


