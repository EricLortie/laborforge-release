# MCP Validation System

**Created**: 2025-12-07  
**Status**: Implemented

---

## Overview

The MCP Validation System ensures that MCP (Model Context Protocol) servers are healthy and have properly discovered their tools before the system is marked as operational. This is critical because agents cannot function without access to their MCP tools.

---

## Problem Statement

Previously, the reset process would complete successfully even if:
- MCP servers were unreachable
- Tool discovery failed silently
- Agents had no tools bound to them

This led to confusing behavior where agents would produce empty responses or claim "no tools available" despite the system appearing functional.

---

## Solution Architecture

### 1. Server Classification

MCP servers are classified by criticality:

| Criticality | Servers | Behavior on Failure |
|-------------|---------|---------------------|
| **CRITICAL** | admin, memory, workflow, content | Reset FAILS |
| **IMPORTANT** | search, collaboration, vector, social | Warning, degraded operation |
| **OPTIONAL** | analytics, communication, human_interaction, media, discovery | Warning only |

### 2. Validation Checks

For each MCP server, the system checks:
1. **Reachability**: HTTP connection to server URL
2. **Tool Discovery**: At least N tools discovered (varies by server type)
3. **Response Time**: How long the health check took

### 3. Minimum Tool Counts

Each server type has expected minimum tools:

| Server | Min Tools | Key Tools |
|--------|-----------|-----------|
| admin | 5 | get_system_stats, sync_models, list_jobs, trigger_job, health_check |
| memory | 4 | save_agent_memory, recall_agent_memory, list_agent_memories, delete_agent_memory |
| workflow | 4 | create_agent_task, start_agent_conversation, get_task_status, list_agent_tasks |
| content | 6 | create_document_file, save_report, author_document_workflow, etc. |
| search | 3 | tavily_search, wikipedia_search, web_search |
| collaboration | 4 | discover_agents_by_capability, discover_agents_by_role, list_ecosystem_agents, get_agent_details |
| vector | 7 | vector_search_documents, vector_list_collections, etc. |
| social | 10 | create_post, build_relationship, set_my_presence, etc. |

---

## Integration Points

### 1. Reset Process (seed_manager.py)

After MCP integration seeding, a validation gate runs:

```python
# In seed_manager.py::run_optimized_seed()
mcp_validation = self._run_validate_mcp_system()

if not mcp_validation.get('success'):
    critical_failures = mcp_validation.get('critical_failures', [])
    if critical_failures:
        raise SeedingError(
            f"MCP validation failed: {len(critical_failures)} critical servers down",
            operation="mcp_validation"
        )
```

If critical servers fail, the reset **aborts immediately** with actionable error messages.

### 2. API Endpoint

`GET /api/mcp-servers/validate`

Returns comprehensive validation results:

```json
{
  "success": true,
  "total_servers": 45,
  "total_tools": 387,
  "healthy_count": 45,
  "critical_failure_count": 0,
  "important_failure_count": 0,
  "optional_failure_count": 0,
  "summary": "OK: 45/45 servers healthy | Tools: 387 total discovered",
  "critical_failures": [],
  "important_failures": [],
  "healthy_servers": [
    {
      "server_id": 1,
      "server_name": "admin",
      "instance_name": "admin-mcp-server",
      "tools_discovered": 12,
      "response_time_ms": 45
    }
  ]
}
```

### 3. Retry Endpoints

`POST /api/mcp-servers/retry-discovery/{server_id}` - Retry single server
`POST /api/mcp-servers/retry-discovery-all` - Retry all servers

---

## CLI Scripts

### Validate MCP System

```bash
# Full validation report
docker exec api-1 python scripts/validate_mcp_system.py

# JSON output
docker exec api-1 python scripts/validate_mcp_system.py --json

# Fail on critical issues (useful for CI)
docker exec api-1 python scripts/validate_mcp_system.py --fail-on-critical
```

### Retry Tool Discovery

```bash
# Retry all servers with 0 tools
docker exec api-1 python scripts/retry_mcp_tool_discovery.py

# Force retry all servers
docker exec api-1 python scripts/retry_mcp_tool_discovery.py --force-all

# Retry specific server
docker exec api-1 python scripts/retry_mcp_tool_discovery.py --server-id 5
```

---

## Error Messages

When critical MCP servers fail, users see:

```
================================================================
CRITICAL: MCP VALIDATION FAILED
================================================================
  2 critical server(s) failed
    - admin: Connection refused
    - memory: Only 0 tools discovered (expected >= 4)

  Agents will NOT be able to call tools!
  The system will be non-functional.

  Recommended actions:
    1. Check if MCP containers are running: docker ps | grep mcp
    2. Check MCP container logs: docker logs laborforge-dev-mcp-admin-1
    3. Restart MCP containers and re-run reset
================================================================
```

---

## Recovery Procedures

### 1. MCP Container Not Running

```bash
# Check container status
docker ps | grep mcp

# Restart specific container
docker restart laborforge-dev-mcp-admin-1

# Restart all MCP containers
docker compose -f docker/docker-compose.dev.yml restart mcp-admin mcp-memory mcp-workflow mcp-content

# Re-run tool discovery
docker exec api-1 python scripts/retry_mcp_tool_discovery.py
```

### 2. Tool Discovery Failed

```bash
# Check if server is reachable manually
docker exec api-1 curl -s http://mcp-admin:8080/mcp

# Force re-discover tools
docker exec api-1 python scripts/retry_mcp_tool_discovery.py --force-all

# Check discovered tools in database
docker exec api-1 python -c "
from modules.database import SessionLocal
from modules.models import MCPDiscoveredTool
db = SessionLocal()
tools = db.query(MCPDiscoveredTool).all()
for t in tools:
    print(f'{t.server_instance_id}: {t.tool_name}')
db.close()
"
```

### 3. Full Reset After Recovery

```bash
# Once containers are healthy, re-run reset
python scripts/reset/reset_database.py --reset-optimized
```

---

## Files

| File | Purpose |
|------|---------|
| `modules/mcp/validation.py` | Core validation logic |
| `scripts/validate_mcp_system.py` | CLI validation script |
| `scripts/retry_mcp_tool_discovery.py` | CLI retry script |
| `modules/api/mcp_servers.py` | API endpoints |
| `scripts/reset/seed_manager.py` | Integration in reset flow |

---

## Testing

```bash
# Run validation and check output
docker exec api-1 python scripts/validate_mcp_system.py --json | jq .

# Test retry endpoint
curl -X POST http://localhost:8000/api/mcp-servers/retry-discovery-all \
  -H "Authorization: Bearer $TOKEN"

# Validate via API
curl http://localhost:8000/api/mcp-servers/validate \
  -H "Authorization: Bearer $TOKEN"
```
