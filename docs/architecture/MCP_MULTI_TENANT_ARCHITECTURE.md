# MCP Multi-Tenant Architecture for LaborForge

**Date**: 2025-11-14  
**Status**: Architectural Design  
**Context**: MVP/First Version (No Legacy Migration Needed)

---

## Critical Consideration: Multi-Tenancy

LaborForge's **ecosystem-based multi-tenancy** fundamentally changes the MCP server architecture. Each ecosystem is an isolated tenant with:

- Separate API keys (per provider, per ecosystem)
- Independent quotas and rate limits
- Isolated data (conversations, documents, agents)
- Custom provider configurations
- Per-ecosystem billing/usage tracking

---

## Multi-Tenancy Patterns for MCP Servers

### Pattern 1: **Shared Server with Context Filtering** ✅ RECOMMENDED

**Use Case**: Stateless operations, read-heavy tools, low cost per call

**Architecture**:
```
┌──────────────────────────────────────────────┐
│ Single Server Instance (Shared)              │
├──────────────────────────────────────────────┤
│                                               │
│  Tool Call → Extract ecosystem_id from       │
│              context → Filter all queries     │
│              by ecosystem_id                  │
│                                               │
│  Examples:                                    │
│  • Search Server (shared Tavily keys)        │
│  • Analytics Server (DB queries filtered)    │
│  • Admin Server (platform-wide)              │
│                                               │
└──────────────────────────────────────────────┘
```

**Implementation**:
```python
# mcp_server/search_server.py

from mcp.server.fastmcp import FastMCP, Context
import httpx

mcp = FastMCP("Search", stateless_http=True)

@mcp.tool()
async def tavily_search(
    query: str,
    ctx: Context = None
) -> dict:
    """Search with ecosystem-scoped API key."""
    
    # Extract multi-tenancy context
    ecosystem_id = ctx.get_metadata("ecosystem_id")
    agent_id = ctx.get_metadata("agent_id")
    
    # Fetch ecosystem-specific API key
    api_key = await get_ecosystem_api_key(ecosystem_id, provider="tavily")
    
    # Rate limit check (per ecosystem)
    if not await check_rate_limit(ecosystem_id, "tavily_search", limit=10):
        return {"error": "Rate limit exceeded for ecosystem"}
    
    # Call Tavily with ecosystem's key
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://api.tavily.com/search",
            json={"query": query},
            headers={"Authorization": f"Bearer {api_key}"}
        )
        result = response.json()
    
    # Track usage (per ecosystem)
    await track_usage(
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        tool="tavily_search",
        cost=0.01  # Example cost
    )
    
    return result
```

**Pros**: 
- ✅ Resource efficient (one container)
- ✅ Easy to deploy
- ✅ Simpler operations

**Cons**:
- ⚠️ No hard isolation (noisy neighbor risk)
- ⚠️ Shared rate limits at server level

---

### Pattern 2: **Per-Ecosystem Server Instances** (Dynamic)

**Use Case**: Heavy compute, strict isolation, per-ecosystem config

**Architecture**:
```
┌──────────────────────────────────────────────┐
│ Main Proxy (Routes by ecosystem_id)          │
├──────────────────────────────────────────────┤
│                                               │
│  Request with ecosystem_id →                 │
│    Route to ecosystem-specific server        │
│                                               │
│  ┌────────────────────────────────────────┐  │
│  │ Ecosystem 1 Content Server             │  │
│  │  • Own vector DB                       │  │
│  │  • Own storage bucket                  │  │
│  │  • Own embedding model                 │  │
│  └────────────────────────────────────────┘  │
│                                               │
│  ┌────────────────────────────────────────┐  │
│  │ Ecosystem 2 Content Server             │  │
│  │  • Own vector DB                       │  │
│  │  • Own storage bucket                  │  │
│  │  • Own embedding model                 │  │
│  └────────────────────────────────────────┘  │
│                                               │
└──────────────────────────────────────────────┘
```

**Implementation**:
```python
# mcp_server/main_proxy.py

from fastmcp import FastMCP
import httpx

main = FastMCP("LaborForge Platform", stateless_http=True)

# Dynamic routing based on ecosystem_id
@main.middleware()
async def route_by_ecosystem(request, call_next):
    """Route requests to ecosystem-specific servers."""
    
    ecosystem_id = request.headers.get("X-Ecosystem-ID")
    
    # For content server, route to ecosystem-specific instance
    if request.path.startswith("/content/"):
        server_url = f"http://content-ecosystem-{ecosystem_id}:8080"
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{server_url}{request.path}",
                json=await request.json(),
                headers=request.headers
            )
            return response
    
    # Default: proceed to shared server
    return await call_next(request)
```

**Docker Compose** (Dynamic Scaling):
```yaml
# docker/docker-compose.dev.yml

services:
  # Content server template (scale per ecosystem)
  content-server:
    image: laborforge/content-server:latest
    environment:
      - ECOSYSTEM_ID=${ECOSYSTEM_ID}
      - CHROMA_URL=http://chroma-${ECOSYSTEM_ID}:8000
      - STORAGE_BUCKET=ecosystem-${ECOSYSTEM_ID}-storage
    deploy:
      replicas: 0  # Start at 0, scale dynamically
```

**Pros**:
- ✅ Hard isolation (crash in ecosystem 1 doesn't affect ecosystem 2)
- ✅ Per-ecosystem scaling
- ✅ Per-ecosystem resource allocation

**Cons**:
- ⚠️ Higher resource usage (N containers for N ecosystems)
- ⚠️ Complex orchestration
- ⚠️ Higher operational cost

---

### Pattern 3: **Hybrid: Shared + Per-Ecosystem** ✅ RECOMMENDED FOR LABORFORGE

**Use Case**: Balance cost and isolation

**Architecture**:
```
┌──────────────────────────────────────────────────────────┐
│ LaborForge MCP Platform                                  │
├──────────────────────────────────────────────────────────┤
│                                                           │
│  SHARED SERVERS (Context Filtering)                      │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Admin Server (Platform-Wide)                       │  │
│  │  • System tools                                    │  │
│  │  • No ecosystem scoping                            │  │
│  └────────────────────────────────────────────────────┘  │
│                                                           │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Search Server (Shared, Context Filtered)           │  │
│  │  • Per-ecosystem API keys                          │  │
│  │  • Per-ecosystem rate limits                       │  │
│  │  • Shared container                                │  │
│  └────────────────────────────────────────────────────┘  │
│                                                           │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Memory Server (Shared, Context Filtered)           │  │
│  │  • DB queries filtered by ecosystem_id             │  │
│  │  • Shared container                                │  │
│  └────────────────────────────────────────────────────┘  │
│                                                           │
│  PER-ECOSYSTEM SERVERS (Heavy/Isolated)                  │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Content Server (Per-Ecosystem Instances)           │  │
│  │  • content-ecosystem-1:8080                        │  │
│  │  • content-ecosystem-2:8080                        │  │
│  │  • Own vector DB per instance                      │  │
│  │  • Own storage bucket                              │  │
│  └────────────────────────────────────────────────────┘  │
│                                                           │
│  ┌────────────────────────────────────────────────────┐  │
│  │ Generation Server (Shared w/ Quotas)               │  │
│  │  • Per-ecosystem quotas                            │  │
│  │  • Cost tracking per ecosystem                     │  │
│  │  • Queue with priority by plan tier               │  │
│  └────────────────────────────────────────────────────┘  │
│                                                           │
└──────────────────────────────────────────────────────────┘
```

---

## LaborForge-Specific Multi-Tenancy Decisions

### Decision Matrix: Which Pattern for Each Server?

| Server | Pattern | Reasoning |
|--------|---------|-----------|
| **Admin** | Platform-Wide | No ecosystem scoping needed |
| **Search** | Shared + Filtered | Lightweight, per-ecosystem keys/limits |
| **Memory** | Shared + Filtered | DB queries naturally filtered by ecosystem_id |
| **Collaboration** | Shared + Filtered | Agent IDs are ecosystem-scoped |
| **Analytics** | Shared + Filtered | DB queries filtered by ecosystem_id |
| **Content/RAG** | **Per-Ecosystem** ⭐ | Heavy (vector DB), strict isolation needed |
| **Generation** | Shared + Quotas | Expensive, need central queue for fairness |
| **External Proxy** | Shared + OAuth | User consent per ecosystem |

---

## Context Injection Architecture

### How Context Flows Through Multi-Tenant MCP

```
┌─────────────────────────────────────────────────────┐
│ 1. Agent Execution Starts                           │
├─────────────────────────────────────────────────────┤
│                                                      │
│  User request → Agent → LangGraph execution         │
│                                                      │
│  State contains:                                     │
│  • ecosystem_id: 2                                   │
│  • agent_id: 15                                      │
│  • user_id: 42                                       │
│  • conversation_id: 123                              │
│                                                      │
└─────────────────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────────────────┐
│ 2. Tool Call Preparation (graph_factory.py)         │
├─────────────────────────────────────────────────────┤
│                                                      │
│  Tool invocation → Wrap with context                │
│                                                      │
│  Headers injected:                                   │
│  • X-Ecosystem-ID: 2                                │
│  • X-Agent-ID: 15                                    │
│  • X-User-ID: 42                                     │
│  • X-Conversation-ID: 123                            │
│  • Authorization: Bearer <token>                     │
│                                                      │
└─────────────────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────────────────┐
│ 3. MCP Server Receives Request                      │
├─────────────────────────────────────────────────────┤
│                                                      │
│  FastMCP extracts context from headers              │
│                                                      │
│  ctx.get_metadata("ecosystem_id") → 2               │
│  ctx.get_metadata("agent_id") → 15                  │
│                                                      │
└─────────────────────────────────────────────────────┘
              ↓
┌─────────────────────────────────────────────────────┐
│ 4. Tool Execution with Multi-Tenant Logic           │
├─────────────────────────────────────────────────────┤
│                                                      │
│  @mcp.tool()                                         │
│  async def search(query, ctx):                      │
│      ecosystem_id = ctx.get_metadata("ecosystem_id")│
│                                                      │
│      # Get ecosystem's API key                       │
│      api_key = get_ecosystem_key(ecosystem_id)      │
│                                                      │
│      # Check ecosystem's rate limit                  │
│      check_rate_limit(ecosystem_id, "search")       │
│                                                      │
│      # Perform operation                             │
│      result = call_api(api_key, query)              │
│                                                      │
│      # Track usage for ecosystem                     │
│      track_usage(ecosystem_id, "search", 0.01)      │
│                                                      │
│      return result                                   │
│                                                      │
└─────────────────────────────────────────────────────┘
```

---

## Implementation: Context Injection Layer

### 1. Update MCPToolFactory

```python
# modules/mcp/tool_execution.py

class MCPToolFactory:
    """Factory for creating MCP tools with context injection."""
    
    @staticmethod
    async def create_tools_for_agent(
        agent_id: int,
        ecosystem_id: int,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None
    ) -> List[BaseTool]:
        """Create MCP tools with injected context."""
        
        # Connect to main MCP proxy
        client = MCPClient(url="http://mcp-main:8080/mcp")
        
        # Discover tools from all mounted servers
        tools = await client.list_tools()
        
        # Wrap each tool with context injection
        langchain_tools = []
        for tool_def in tools:
            # Create context-injecting wrapper
            langchain_tool = create_context_injecting_tool(
                tool_def=tool_def,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                conversation_id=conversation_id,
                user_id=user_id
            )
            langchain_tools.append(langchain_tool)
        
        return langchain_tools


def create_context_injecting_tool(
    tool_def: dict,
    ecosystem_id: int,
    agent_id: int,
    conversation_id: Optional[int],
    user_id: Optional[int]
) -> BaseTool:
    """Create LangChain tool that injects multi-tenant context."""
    
    async def wrapped_tool(**kwargs):
        """Tool wrapper that adds context headers."""
        
        # Prepare MCP request with context
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"http://mcp-main:8080/mcp/tools/{tool_def['name']}",
                json=kwargs,
                headers={
                    "X-Ecosystem-ID": str(ecosystem_id),
                    "X-Agent-ID": str(agent_id),
                    "X-Conversation-ID": str(conversation_id) if conversation_id else "",
                    "X-User-ID": str(user_id) if user_id else "",
                    "Content-Type": "application/json"
                }
            )
            return response.json()
    
    # Create LangChain tool from wrapper
    return StructuredTool.from_function(
        func=wrapped_tool,
        name=tool_def["name"],
        description=tool_def["description"],
        args_schema=tool_def.get("input_schema")
    )
```

### 2. FastMCP Context Middleware

```python
# mcp_server/middleware.py

from fastmcp import FastMCP
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

class MultiTenantContextMiddleware(BaseHTTPMiddleware):
    """Middleware to extract and validate multi-tenant context."""
    
    async def dispatch(self, request: Request, call_next):
        # Extract multi-tenancy headers
        ecosystem_id = request.headers.get("X-Ecosystem-ID")
        agent_id = request.headers.get("X-Agent-ID")
        user_id = request.headers.get("X-User-ID")
        
        # Validate required context
        if not ecosystem_id:
            return JSONResponse(
                {"error": "X-Ecosystem-ID header required"},
                status_code=400
            )
        
        # Inject into FastMCP context (accessible via ctx.get_metadata())
        request.state.mcp_context = {
            "ecosystem_id": int(ecosystem_id),
            "agent_id": int(agent_id) if agent_id else None,
            "user_id": int(user_id) if user_id else None,
            "conversation_id": request.headers.get("X-Conversation-ID")
        }
        
        response = await call_next(request)
        return response


# Apply to all servers
def create_multi_tenant_server(name: str) -> FastMCP:
    """Create MCP server with multi-tenancy middleware."""
    
    mcp = FastMCP(name=name, stateless_http=True)
    
    # Add middleware for context extraction
    app = mcp.streamable_http_app()
    app.add_middleware(MultiTenantContextMiddleware)
    
    return mcp
```

### 3. Per-Server Context Usage

```python
# mcp_server/search_server.py

from mcp.server.fastmcp import FastMCP, Context
from middleware import create_multi_tenant_server

mcp = create_multi_tenant_server("Search")

@mcp.tool()
async def tavily_search(query: str, ctx: Context) -> dict:
    """Search with ecosystem context."""
    
    # Context automatically available
    ecosystem_id = ctx.get_metadata("ecosystem_id")
    agent_id = ctx.get_metadata("agent_id")
    
    # Fetch ecosystem-specific API key from database
    from modules.database import SessionLocal
    from modules.models import EcosystemToolConfig
    
    db = SessionLocal()
    try:
        config = db.query(EcosystemToolConfig).filter_by(
            ecosystem_id=ecosystem_id,
            tool_name="tavily_search_tool"
        ).first()
        
        if not config or not config.is_enabled:
            return {"error": "Tavily not enabled for this ecosystem"}
        
        api_key = config.api_key  # Already decrypted by SQLAlchemy
        
    finally:
        db.close()
    
    # Rate limit check (per ecosystem)
    from modules.rate_limiter import check_rate_limit
    
    if not await check_rate_limit(
        ecosystem_id=ecosystem_id,
        tool="tavily_search",
        limit=10,  # 10 per minute per ecosystem
        window=60
    ):
        return {"error": "Rate limit exceeded for ecosystem"}
    
    # Call Tavily API
    async with httpx.AsyncClient() as client:
        response = await client.post(
            "https://api.tavily.com/search",
            json={"query": query, "search_depth": "basic"},
            headers={"Authorization": f"Bearer {api_key}"}
        )
        result = response.json()
    
    # Track usage for billing/analytics
    from modules.analytics import track_tool_usage
    
    await track_tool_usage(
        ecosystem_id=ecosystem_id,
        agent_id=agent_id,
        tool_name="tavily_search",
        cost=0.01,  # Cost per search
        metadata={"query_length": len(query)}
    )
    
    return result
```

---

## Per-Ecosystem Configuration Management

### Ecosystem API Keys Table (Already Exists)

```python
# modules/models.py

class EcosystemToolConfig(Base):
    """Per-ecosystem tool configuration."""
    __tablename__ = "ecosystem_tool_config"
    
    id = Column(Integer, primary_key=True)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
    tool_name = Column(String)  # e.g., "tavily_search_tool"
    is_enabled = Column(Boolean, default=True)
    api_key = Column(String, nullable=True)  # Encrypted
    config_data = Column(JSON, nullable=True)  # Tool-specific config
    usage_limits = Column(JSON, nullable=True)  # {"requests_per_minute": 10}
```

### Helper Functions for Context-Based Config

```python
# mcp_server/utils/config.py

from typing import Optional
from modules.database import SessionLocal
from modules.models import EcosystemToolConfig

async def get_ecosystem_api_key(
    ecosystem_id: int,
    provider: str
) -> Optional[str]:
    """Get ecosystem's API key for a provider."""
    
    db = SessionLocal()
    try:
        config = db.query(EcosystemToolConfig).filter_by(
            ecosystem_id=ecosystem_id,
            tool_name=f"{provider}_tool"
        ).first()
        
        if config and config.is_enabled:
            return config.api_key  # Decrypted by SQLAlchemy
        
        return None
    finally:
        db.close()


async def check_ecosystem_quota(
    ecosystem_id: int,
    resource: str,
    amount: float
) -> bool:
    """Check if ecosystem has quota remaining."""
    
    db = SessionLocal()
    try:
        # Check current usage
        from modules.models import UsageTracking
        
        usage = db.query(UsageTracking).filter_by(
            ecosystem_id=ecosystem_id,
            resource=resource
        ).first()
        
        # Get ecosystem's quota
        from modules.models import Ecosystem
        ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
        
        quota_config = ecosystem.settings.get("quotas", {})
        quota_limit = quota_config.get(resource, float('inf'))
        
        current_usage = usage.amount if usage else 0
        
        return current_usage + amount <= quota_limit
        
    finally:
        db.close()
```

---

## Rate Limiting (Per-Ecosystem)

### Shared Rate Limiter Service

```python
# modules/rate_limiter.py

import redis.asyncio as redis
from typing import Optional

# Connect to Redis
redis_client = redis.from_url("redis://redis:6379")


async def check_rate_limit(
    ecosystem_id: int,
    tool: str,
    limit: int,
    window: int = 60  # seconds
) -> bool:
    """Check if ecosystem is within rate limit."""
    
    key = f"rate_limit:ecosystem:{ecosystem_id}:tool:{tool}"
    
    # Increment counter
    count = await redis_client.incr(key)
    
    # Set expiry on first request
    if count == 1:
        await redis_client.expire(key, window)
    
    # Check if over limit
    return count <= limit


async def get_rate_limit_status(
    ecosystem_id: int,
    tool: str
) -> dict:
    """Get current rate limit status."""
    
    key = f"rate_limit:ecosystem:{ecosystem_id}:tool:{tool}"
    
    count = await redis_client.get(key)
    ttl = await redis_client.ttl(key)
    
    return {
        "current_usage": int(count) if count else 0,
        "reset_in_seconds": ttl if ttl > 0 else 0
    }
```

---

## Content Server: Per-Ecosystem Instances

### Dynamic Provisioning

```python
# modules/mcp/ecosystem_provisioner.py

import docker
from typing import Optional

client = docker.from_env()

async def provision_content_server_for_ecosystem(
    ecosystem_id: int
) -> str:
    """Provision dedicated content server for ecosystem."""
    
    container_name = f"content-ecosystem-{ecosystem_id}"
    
    # Check if already exists
    try:
        container = client.containers.get(container_name)
        if container.status == "running":
            return f"http://{container_name}:8080"
    except docker.errors.NotFound:
        pass
    
    # Create ecosystem-specific vector DB
    chroma_container = client.containers.run(
        image="chromadb/chroma:latest",
        name=f"chroma-ecosystem-{ecosystem_id}",
        environment={
            "CHROMA_SERVER_HOST": "0.0.0.0",
            "CHROMA_SERVER_HTTP_PORT": "8000"
        },
        network="laborforge_network",
        detach=True
    )
    
    # Create content server
    content_container = client.containers.run(
        image="laborforge/content-server:latest",
        name=container_name,
        environment={
            "ECOSYSTEM_ID": str(ecosystem_id),
            "CHROMA_URL": f"http://chroma-ecosystem-{ecosystem_id}:8000",
            "STORAGE_BUCKET": f"ecosystem-{ecosystem_id}-storage",
            "API_BASE_URL": "http://api:8000"
        },
        network="laborforge_network",
        ports={"8080/tcp": None},  # Random host port
        detach=True
    )
    
    return f"http://{container_name}:8080"
```

---

## Cascading Configuration (System → Ecosystem → Agent)

### Already Supported!

LaborForge already has cascading config. MCP servers can leverage it:

```python
# mcp_server/utils/config.py

from modules.cascading_config import CascadingConfigManager

async def get_tool_config(
    ecosystem_id: int,
    agent_id: Optional[int],
    tool_name: str
) -> dict:
    """Get tool config with cascading (system → ecosystem → agent)."""
    
    from modules.database import SessionLocal
    db = SessionLocal()
    
    try:
        manager = CascadingConfigManager(db)
        
        # Get cascading config
        config = manager.get_agent_config(
            agent_id=agent_id,
            ecosystem_id=ecosystem_id
        )
        
        # Extract tool-specific config
        tool_config = config.get("tools", {}).get(tool_name, {})
        
        return tool_config
        
    finally:
        db.close()
```

---

## Multi-Tenancy Security Checklist

### ✅ Required for Each MCP Server

1. **Context Validation**
   - [ ] Extract ecosystem_id from headers
   - [ ] Validate ecosystem exists
   - [ ] Validate agent belongs to ecosystem
   - [ ] Validate user has access to ecosystem

2. **Data Isolation**
   - [ ] All DB queries filtered by ecosystem_id
   - [ ] Vector DB collections scoped to ecosystem
   - [ ] File storage paths include ecosystem prefix
   - [ ] Cache keys include ecosystem_id

3. **Resource Limits**
   - [ ] Rate limiting per ecosystem
   - [ ] Quota checking per ecosystem
   - [ ] Cost tracking per ecosystem
   - [ ] Queue priority by ecosystem plan tier

4. **Configuration**
   - [ ] Per-ecosystem API keys
   - [ ] Per-ecosystem provider settings
   - [ ] Cascading config (system → ecosystem → agent)
   - [ ] Per-ecosystem feature flags

5. **Audit Logging**
   - [ ] Log ecosystem_id in all tool calls
   - [ ] Track usage per ecosystem
   - [ ] Security events per ecosystem
   - [ ] Performance metrics per ecosystem

---

## Revised Architecture Decision

### ✅ FINAL RECOMMENDATION

```
┌──────────────────────────────────────────────────────────┐
│ LaborForge MCP Multi-Tenant Architecture                 │
├──────────────────────────────────────────────────────────┤
│                                                           │
│  PLATFORM-WIDE (No Tenancy)                              │
│  • Admin Server                                          │
│                                                           │
│  SHARED SERVERS (Context Filtered)                       │
│  • Search Server (per-ecosystem keys, rate limits)       │
│  • Memory Server (DB filtered by ecosystem_id)           │
│  • Collaboration Server (agent_id scoped to ecosystem)   │
│  • Analytics Server (queries filtered by ecosystem_id)   │
│  • Generation Server (per-ecosystem quotas + queue)      │
│                                                           │
│  PER-ECOSYSTEM SERVERS (Isolated Instances)              │
│  • Content/RAG Server (own vector DB, storage bucket)    │
│    → Provisioned on-demand                               │
│    → Heavy resources, strict isolation                   │
│                                                           │
│  EXTERNAL PROXY (User Consent + OAuth)                   │
│  • Third-party MCP servers                               │
│  • Per-user OAuth tokens                                 │
│  • Per-ecosystem allowed servers list                    │
│                                                           │
└──────────────────────────────────────────────────────────┘
```

---

## Next Steps (MVP-Focused)

Since this is the **first version** (no migration needed):

### Week 1: Core Infrastructure
1. ✅ Create `MultiTenantContextMiddleware`
2. ✅ Update `MCPToolFactory` with context injection
3. ✅ Create main proxy with multi-tenant routing

### Week 2: First Server (Search)
1. ✅ Migrate search tools to MCP server
2. ✅ Implement per-ecosystem API key lookup
3. ✅ Add per-ecosystem rate limiting
4. ✅ Test with multiple ecosystems

### Week 3-4: Remaining Shared Servers
1. ✅ Memory Server (context filtered)
2. ✅ Collaboration Server (context filtered)
3. ✅ Generation Server (with quotas)

### Week 5-6: Per-Ecosystem Content Server
1. ✅ Create content server template
2. ✅ Implement dynamic provisioning
3. ✅ Test with 2-3 ecosystem instances

### Week 7-8: External Proxy + Testing
1. ✅ External server proxy with OAuth
2. ✅ Multi-ecosystem load testing
3. ✅ Security audit
4. ✅ Documentation

---

## Conclusion

**YES**, the multi-server architecture **fully supports multi-tenancy** with the right patterns:

1. ✅ **Shared servers** use context filtering (ecosystem_id)
2. ✅ **Per-ecosystem servers** for heavy/isolated workloads
3. ✅ **Per-ecosystem API keys** from existing config tables
4. ✅ **Rate limiting** per ecosystem via Redis
5. ✅ **Cost tracking** per ecosystem for billing
6. ✅ **Cascading config** already implemented
7. ✅ **Context injection** via middleware + headers

**Timeline**: 6-8 weeks for full implementation  
**Risk**: Low (MVP, no production users)  
**Value**: High (proper multi-tenancy from day 1)

---

**Author**: AI Architecture Review  
**Last Updated**: 2025-11-14  
**Based On**: LaborForge Multi-Tenancy Model + MCP 2025 Spec

