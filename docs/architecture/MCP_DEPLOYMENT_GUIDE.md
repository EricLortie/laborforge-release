# MCP Multi-Server Deployment Guide

**Version**: 1.0.0  
**Date**: 2025-11-14  
**Status**: Ready for Testing

---

## Overview

LaborForge now includes a **multi-tenant MCP server architecture** with 4 production servers:

1. **Admin MCP Server** (Platform-Wide) - System management and model operations
2. **Search MCP Server** (Per-Ecosystem) - Tavily AI + Wikipedia search  
3. **Memory MCP Server** (Per-Ecosystem) - Agent long-term memory management
4. **Collaboration MCP Server** (Per-Ecosystem) - Agent Discovery Protocol (ADP)

All servers implement:
- ✅ Multi-tenant context injection (ecosystem_id, agent_id, user_id)
- ✅ Per-ecosystem rate limiting (Redis)
- ✅ Usage tracking for billing/analytics
- ✅ Proper data isolation
- ✅ Health check endpoints

---

## Quick Start

### 1. Start the Stack

```bash
# Start all services (includes 4 MCP servers)
docker compose -f docker/docker-compose.dev.yml up -d

# Watch logs
docker logs -f laborforge-dev-mcp-admin-1
docker logs -f laborforge-dev-mcp-search-1
docker logs -f laborforge-dev-mcp-memory-1
docker logs -f laborforge-dev-mcp-collaboration-1
```

### 2. Reset Database (Seeds MCP Servers)

```bash
# Optimized reset (includes MCP server seeding)
python scripts/reset/reset_database.py --reset-optimized

# With test data
python scripts/reset/reset_database.py --reset-optimized --include-test-data
```

**Expected Output**:
```
MCP Server Instances:
  - Admin MCP Server (platform-wide): 1 instance
  - Search MCP Server (per-ecosystem): 5 instances  
  - Memory MCP Server (per-ecosystem): 5 instances
  - Collaboration MCP Server (per-ecosystem): 5 instances
  
MCP Tools Discovered:
  - Admin MCP: 6 tools (sync_models_from_provider, get_system_stats, etc.)
  - Search MCP: 4 tools (tavily_search, wikipedia_search, web_search, health_check)
  - Memory MCP: 5 tools (save/recall/list/delete_agent_memory, health_check)
  - Collaboration MCP: 5 tools (discover_agents_by_*, list_ecosystem_agents, etc.)
```

### 3. Verify MCP Servers

Navigate to **Settings > MCP Servers** in the UI:

- ✅ Should see 1 Admin MCP Server (platform-wide)
- ✅ Should see 3 servers per ecosystem (Search, Memory, Collaboration)
- ✅ Click "Sync" to discover tools
- ✅ All tools should show as "Enabled"

---

## Architecture

### Server Ports

| Server | Port | Container Name | Transport |
|--------|------|----------------|-----------|
| Admin | 8080 | laborforge-dev-mcp-admin-1 | SSE (FastMCP) |
| Search | 8081 | laborforge-dev-mcp-search-1 | SSE (FastMCP) |
| Memory | 8082 | laborforge-dev-mcp-memory-1 | SSE (FastMCP) |
| Collaboration | 8083 | laborforge-dev-mcp-collaboration-1 | SSE (FastMCP) |

### Data Flow

```
Agent Execution (LangGraph)
    ↓
MCPToolFactory.create_tools_for_agent(agent_id, ecosystem_id)
    ↓
Discovers enabled MCP servers for ecosystem
    ↓
For each server:
    - Create MCPToolWrapper
    - Inject context (ecosystem_id, agent_id, user_id, conversation_id)
    - Add to agent's tool list
    ↓
Agent calls tool (e.g., "tavily_search")
    ↓
MCPToolWrapper._arun()
    ↓
MCPClientManager.call_tool(server_id, tool_name, args, **context)
    ↓
HTTP POST to MCP server with X-Ecosystem-ID, X-Agent-ID headers
    ↓
MultiTenantContextMiddleware extracts headers
    ↓
Tool implementation (e.g., tavily_search in search_server.py)
    - Checks rate limit (ecosystem_id, tool_name)
    - Fetches ecosystem's Tavily API key from database
    - Performs search
    - Tracks usage (ecosystem_id, agent_id, cost)
    - Returns results
    ↓
Response flows back to agent
```

---

## Testing Checklist

### Basic Functionality

- [ ] All 4 MCP servers start successfully
- [ ] Health checks pass for all servers
- [ ] Database seeding creates MCP instances
- [ ] Tool discovery populates `mcp_discovered_tools` table
- [ ] UI shows MCP servers in Settings > MCP Servers

### Multi-Tenancy

- [ ] **Admin MCP Server**:
  - [ ] Visible to all ecosystems (ecosystem_id = NULL)
  - [ ] `sync_models_from_provider` works
  - [ ] `get_system_stats` returns platform-wide data
  
- [ ] **Search MCP Server**:
  - [ ] Each ecosystem has its own instance
  - [ ] Tavily search uses ecosystem's API key
  - [ ] Wikipedia search works (no API key required)
  - [ ] Rate limiting per ecosystem (10 searches/min)
  - [ ] Usage tracking records ecosystem_id
  
- [ ] **Memory MCP Server**:
  - [ ] Agent memories are isolated per ecosystem + agent
  - [ ] `save_agent_memory` stores with correct namespace
  - [ ] `recall_agent_memory` only returns agent's own memories
  - [ ] Semantic search works across memories
  
- [ ] **Collaboration MCP Server**:
  - [ ] Agent discovery scoped to ecosystem
  - [ ] `discover_agents_by_capability` returns ecosystem agents only
  - [ ] `list_ecosystem_agents` excludes other ecosystems
  - [ ] System agents optionally included

### Rate Limiting

- [ ] Redis keys follow pattern: `rate_limit:ecosystem:{id}:tool:{name}`
- [ ] Limits reset after window expires
- [ ] Rate limit exceeded returns proper error
- [ ] Different limits per tool (search: 10/min, memory: 30-50/min)

### Usage Tracking

- [ ] Usage records created in `usage_tracking` table
- [ ] Records include: ecosystem_id, agent_id, tool_name, cost
- [ ] Search tools track Tavily cost ($0.01 per search)
- [ ] Memory/Collaboration tools track $0 cost
- [ ] Metadata captured (query length, result counts, etc.)

### Agent Integration

- [ ] Agents automatically receive MCP tools (via `MCPToolFactory`)
- [ ] Agent calls MCP tool successfully
- [ ] Context propagates (ecosystem_id, agent_id visible in logs)
- [ ] Errors handled gracefully
- [ ] Native tools still work (backwards compatibility)

---

## Troubleshooting

### MCP Server Won't Start

**Symptom**: Container exits immediately or health check fails

**Check**:
```bash
# View logs
docker logs laborforge-dev-mcp-search-1

# Common issues:
# 1. Missing dependencies (tavily-python, wikipedia-api)
# 2. Database connection failed
# 3. Port already in use
```

**Fix**:
```bash
# Rebuild containers
docker compose -f docker/docker-compose.dev.yml up -d --build mcp-search

# Check dependencies in container
docker exec laborforge-dev-mcp-search-1 pip list | grep -i tavily
```

### Tools Not Showing in UI

**Symptom**: MCP server shows 0 tools after sync

**Check**:
```bash
# Run tool discovery manually
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.mcp.tool_discovery import get_tool_discovery_service
import asyncio

db = SessionLocal()
service = get_tool_discovery_service()

# Discover tools for server instance 2 (example)
result = asyncio.run(service.discover_and_sync_tools(2))
print(result)
"
```

**Common Issues**:
- MCP server not running (check health endpoint)
- Tool discovery failed (check `mcp_discovered_tools` table)
- Server URL incorrect in `connection_config`

### Rate Limit Issues

**Symptom**: All tool calls return "Rate limit exceeded"

**Check**:
```bash
# Check Redis keys
docker exec laborforge-dev-redis-1 redis-cli keys "rate_limit:*"

# View rate limit for ecosystem 2, tool tavily_search
docker exec laborforge-dev-redis-1 redis-cli GET "rate_limit:ecosystem:2:tool:tavily_search"
```

**Fix**:
```bash
# Reset rate limit for testing
docker exec laborforge-dev-redis-1 redis-cli DEL "rate_limit:ecosystem:2:tool:tavily_search"
```

### Multi-Tenancy Leaks

**Symptom**: Agent sees data from other ecosystems

**Check**:
```bash
# Verify agent's ecosystem
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import Agent

db = SessionLocal()
agent = db.query(Agent).filter_by(slug='admin').first()
print(f'Agent: {agent.name}, Ecosystem: {agent.ecosystem_id}')
"

# Check MCP server instances
docker exec laborforge-dev-api-1 python -c "
from modules.database import SessionLocal
from modules.models import MCPServerInstance

db = SessionLocal()
instances = db.query(MCPServerInstance).all()
for inst in instances:
    print(f'{inst.instance_name}: ecosystem_id={inst.ecosystem_id}')
"
```

**Verify**:
- Each ecosystem has its own Search/Memory/Collaboration instances
- Admin MCP has `ecosystem_id = NULL` (platform-wide)
- Tool calls include `X-Ecosystem-ID` header

---

## Performance Tuning

### Recommended Limits

| Server | Memory | CPU | Rate Limit | Notes |
|--------|--------|-----|------------|-------|
| Admin | 128MB | 0.25 | 100/min | Low usage, system ops only |
| Search | 256MB | 0.5 | 10/min | External API calls |
| Memory | 256MB | 0.5 | 30-50/min | Database queries |
| Collaboration | 256MB | 0.5 | 30/min | Database queries |

### Scaling Considerations

**Current Architecture**: Shared servers per type
- 1 Search server handles all ecosystems (context filtering)
- 1 Memory server handles all ecosystems (namespace isolation)
- 1 Collaboration server handles all ecosystems (DB scoping)

**Future**: Per-ecosystem instances (see `MCP_MULTI_TENANT_ARCHITECTURE.md`)
- Dedicated Search server per ecosystem (separate containers)
- Dedicated Memory server per ecosystem (strict isolation)
- Dynamic provisioning based on ecosystem tier

---

## Next Steps

### Phase 2 Servers (Deferred)

1. **Analytics MCP Server**: Conversation analytics, system stats by ecosystem
2. **Generation MCP Server**: Image/video generation with quotas
3. **Content MCP Server**: Per-ecosystem RAG with isolated vector DBs
4. **External Proxy Server**: OAuth-based third-party MCP servers

### Phase 3 Enhancements

1. **Dynamic Provisioning**: Auto-scale Content servers per ecosystem
2. **Advanced Rate Limiting**: Tiered limits based on ecosystem plan
3. **Cost Optimization**: Shared vs dedicated server decisions
4. **Monitoring**: Prometheus/Grafana for MCP server metrics

---

## References

- **Architecture Proposals**: 
  - `docs/architecture/MCP_MULTI_SERVER_ARCHITECTURE_PROPOSAL.md`
  - `docs/architecture/MCP_MULTI_TENANT_ARCHITECTURE.md`
- **Server Definitions**: `imports/system/mcp_server_definitions.yaml`
- **Docker Config**: `docker/docker-compose.dev.yml`
- **Seeding Logic**: `modules/seed_mcp_instances.py`
- **Tool Factory**: `modules/mcp/tool_execution.py`
- **Middleware**: `mcp_server/middleware.py`

---

**Status**: Ready for testing ✅  
**Last Updated**: 2025-11-14

