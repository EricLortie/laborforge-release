# MCP Server Integration
## Model Context Protocol for Agent Capabilities

**Version**: 4.0.0
**Audience:** Operators + Admin Agent  
**Status:** Shipped reference  
**Last Updated:** June 2026


---

## Overview

MCP (Model Context Protocol) servers extend agent capabilities with tools, resources, and prompts. This guide covers architecture, security, and operations.

**Key Principle**: Tool availability is runtime-injected based on ecosystem/job policy. Agents use the injected "Available Tools" list—never assume tool names exist.

---

## Architecture

```
Agent Execution (LangGraph)
         │
         ▼
┌─────────────────────────────────┐
│      MCP Client Manager         │
│  modules/mcp/client_manager.py  │
│  - Connection pooling           │
│  - Multi-tenant headers         │
│  - Retry with backoff           │
└──────────────┬──────────────────┘
               │
     ┌─────────┼─────────┐
     ▼         ▼         ▼
┌─────────┐ ┌─────────┐ ┌─────────┐
│Platform │ │External │ │ stdio   │
│ Servers │ │ Servers │ │ Gateway │
│(Python) │ │ (HTTP)  │ │(Node.js)│
└─────────┘ └─────────┘ └─────────┘
```

### Transport Types

| Transport | Use Case |
|-----------|----------|
| `streamable_http` | Platform MCP servers (Python FastMCP) |
| `http_sse` | External third-party servers |
| `stdio` | npx-based servers via Node.js gateway |

---

## Multi-Tenancy Security

### CRITICAL: Header-Based Isolation

All MCP requests carry tenant context via headers:

```
X-Ecosystem-ID: 1          # REQUIRED
X-Agent-ID: 42             # Agent making request
X-User-ID: 123             # User context
X-Conversation-ID: 456     # Conversation context
Authorization: Bearer ...   # JWT for internal API
```

### Security Rules

1. **ecosystem_id from headers only** — user-provided values in arguments are IGNORED (prevents privilege escalation)
2. **Data isolation** — logs, API keys, rate limits all scoped by ecosystem
3. **Platform servers** — use `ecosystem_id = None`, marked with `X-Platform-Scope: true`

---

## Platform MCP Servers

| Server | Tools | Purpose |
|--------|-------|---------|
| admin | 48 | Platform administration |
| analytics | 7 | Usage metrics |
| content | 12 | Document management |
| discovery | 8 | Search and discovery |
| memory | 5 | Agent memory |
| ontology | 28 | Knowledge graph |
| search | 4 | Web/RAG search |
| social | 25 | Posts, reactions |
| workflow | 9 | Workflow execution |
| vector | 17 | Vector DB and RAG |
| communication | 6 | Messaging |
| federation | 10 | Cross-instance |
| human_interaction | 7 | Human-in-the-loop |
| media | 8 | Media processing |

### Key Admin Tools

| Tool | Purpose |
|------|---------|
| `sync_models_from_provider` | Sync models from provider API |
| `get_system_stats` | Platform statistics |
| `get_log_analysis` | Log analysis (ecosystem-filtered) |

### Key Search Tools

| Tool | Purpose |
|------|---------|
| `tavily_search` | AI-powered web search |
| `wikipedia_search` | Wikipedia lookup |
| `rag_search_content` | RAG-based content search |

---

## Server Framework

All platform servers inherit from `BaseMCPServer`:

```python
from modules.mcp_servers._framework.base_server import BaseMCPServer
from modules.mcp_servers._framework.decorators import mcp_tool

class MyServer(BaseMCPServer):
    @mcp_tool(name="my_tool", description="Does something")
    async def _my_tool(self, param: str) -> dict:
        return {"result": param}
```

**Location**: `modules/mcp_servers/_framework/`

---

## Error Handling

### Transient Errors (retry)
- ConnectionError, TimeoutError
- "connection refused/reset"

### Permanent Errors (no retry)
- 4xx HTTP status
- Validation errors
- Auth failures

### Retry Logic
- Max 4 attempts
- Exponential backoff: 0.5s → 1s → 2s → 4s (max 5s)

---

## Rate Limiting

- Sliding window algorithm (Redis + in-memory fallback)
- Per-agent: configurable calls/minute (default 60)
- Per-server: optional daily quota
- Blocked calls return `retry_after_seconds`

---

## Troubleshooting

### Server Unreachable

```bash
# Check container
docker ps | grep mcp

# Check logs
docker logs laborforge-dev-mcp-search-1

# Test health
curl http://localhost:8081/health
```

### Multi-Tenancy Issues

**Symptoms**: Wrong ecosystem data, privilege errors

**Check**: Verify `X-Ecosystem-ID` header in logs
```bash
docker logs laborforge-dev-mcp-search-1 2>&1 | grep "X-Ecosystem-ID"
```

### Quota Blocked

**Symptoms**: "quota_service_unavailable"

Default is fail-closed. For development only: `QUOTA_FAIL_OPEN=true`

---

## Health Monitoring

- Health checks every 5 minutes (Celery Beat)
- Alerts: `SERVER_UNREACHABLE` (3 failures), `SERVER_DEGRADED` (<90% success), `HIGH_LATENCY` (>5s)
- Dashboard: `/mcp-servers/monitoring/dashboard`

---

## Configuration

### Server Definition (Database)

```sql
-- mcp_server_registry
registry_id: "platform:search"
transport_type: "streamable_http"
capability_metadata: {
  "mcp_connection": {
    "url": "http://mcp-search:8080/mcp",
    "timeout": 30
  }
}
```

### Server Instance (Per-Ecosystem)

```sql
-- mcp_server_instances
ecosystem_id: 1  -- NULL for platform servers
enabled: true
config: {"rate_limit": 100}
```

---

## Key Files

| File | Purpose |
|------|---------|
| `modules/mcp/client_manager.py` | Connection pooling |
| `modules/mcp/tool_execution.py` | Tool execution in conversations |
| `modules/mcp/rate_limiter.py` | Rate limiting |
| `modules/mcp/monitoring.py` | Health monitoring |
| `mcp_runtime/src/server.ts` | stdio gateway |
| `imports/packages/platform/system/mcp_server_registry.yaml` | Server registration |

---

## Security Checklist

- [ ] ecosystem_id extracted from `X-Ecosystem-ID` header
- [ ] User-provided ecosystem_id in arguments ignored
- [ ] API keys retrieved per-ecosystem
- [ ] Rate limits enforced per ecosystem
- [ ] Logs filtered by caller's ecosystem
- [ ] Quota enforcement fail-closed

---

**Full implementation details**: `docs/operations/MCP_SERVER_REMEDIATION.md`, `modules/mcp/`
