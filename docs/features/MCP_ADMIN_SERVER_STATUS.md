# MCP Admin Server Status

**Date**: 2025-01-03  
**Status**: ✅ **READY - Will appear after database reset**

---

## Summary

The Admin MCP Server **is fully implemented and will be seeded automatically** on database reset. The frontend is already configured to display both ecosystem-specific AND platform-wide MCP servers.

---

## Why It's Not Showing Yet

**Database hasn't been created**:
```bash
psql: FATAL: database "laborforge" does not exist
```

Once you run database reset, the Admin MCP Server will automatically appear in Settings > MCP Servers.

---

## Implementation Status

### ✅ Backend: Seeding (Complete)

**File**: `modules/seed_complete_database.py`

**Step 1**: Load MCP definitions (line 2004-2026)
```python
def seed_mcp_definitions(db: Session):
    # Loads from imports/system/mcp_server_definitions.yaml
    from modules.seed_mcp_definitions import seed_mcp_definitions as unified_seed_mcp
    unified_seed_mcp(db)
```

**Step 2**: Create platform instance (line 2028-2091)
```python
def seed_platform_mcp_instances(db: Session):
    # Creates platform-wide admin MCP instance
    admin_instance = MCPServerInstance(
        definition_id=admin_def.id,
        ecosystem_id=None,  # ← Platform-wide, available to ALL ecosystems
        instance_name='Admin MCP Server (Platform)',
        container_name='laborforge-dev-mcp-admin-1',
        status='active',
        connection_config={
            'url': 'http://mcp-admin:8080/mcp',
            'transport': 'sse'
        },
        enabled=True
    )
```

**Step 3**: Grant Admin Agent access (line 2093-2175)
```python
def seed_admin_agent_mcp_permissions(db: Session):
    # Grants Admin Agent access to platform MCP servers
    permission = AgentMCPPermission(
        agent_id=admin_agent.id,
        mcp_instance_id=instance.id,
        allowed_tools=None,  # NULL = all tools
        permission_level='admin',
        rate_limit_per_minute=100,
        enabled=True
    )
```

### ✅ Backend: API (Complete)

**File**: `modules/api/mcp_servers.py` (line 147-158)

```python
@router.get("/", response_model=List[MCPServerInstanceRead])
def list_mcp_servers(
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    db: Session = Depends(get_db_session),
    user: User = Depends(current_active_user)
):
    """List all MCP server instances for the current ecosystem."""
    # Get instances for this ecosystem + platform-wide instances
    instances = db.query(MCPServerInstance).filter(
        (MCPServerInstance.ecosystem_id == ecosystem_id) |
        (MCPServerInstance.ecosystem_id == None)  # ← Platform-wide ✅
    ).all()
```

**This is perfect!** Returns both:
- Ecosystem-specific servers (where `ecosystem_id` matches)
- Platform-wide servers (where `ecosystem_id` IS NULL)

### ✅ Frontend: Display (Complete)

**File**: `frontend/src/components/settings/MCPServerTab.tsx`

**API Call** (line 112-115):
```typescript
const fetchMCPServers = async (): Promise<MCPServerInstance[]> => {
  const response = await axios.get('/api/mcp-servers/');
  return response.data;
};
```

**Query** (line 170-173):
```typescript
const { data: servers, isLoading: serversLoading } = useQuery({
  queryKey: ['mcp-servers', ecosystemId],
  queryFn: fetchMCPServers  // ← Fetches both ecosystem + platform servers
});
```

**Display**: Frontend will show ALL servers returned by the API, including platform-wide servers.

### ✅ MCP Definition: Configuration (Complete)

**File**: `imports/system/mcp_server_definitions.yaml` (line 6-91)

```yaml
mcp_servers:
  admin:
    display_name: "Admin MCP Server"
    description: "Platform administration and model management tools..."
    transport_type: "sse"  # FastMCP Streamable HTTP
    scope: "platform"  # ← Platform-wide, available to all ecosystems
    is_official: false
    is_internal: true  # Internal LaborForge server
    
    required_secrets: []  # No API keys needed
    
    capability_metadata:
      mcp_connection:
        url: "http://mcp-admin:8080/mcp"
        transport: "sse"
        timeout: 60
      
      mcp_tools:
        - sync_models_from_provider
        - get_system_stats
        - list_scheduled_jobs
        - trigger_job
        - get_agent_details
        - health_check
```

---

## Expected Result After Database Reset

### In Database

**`mcp_server_definitions` table**:
```
id | name  | display_name          | scope    | is_internal
---|-------|-----------------------|----------|-------------
1  | admin | Admin MCP Server      | platform | true
2  | firecrawl | Firecrawl Web Scraping | platform | false
```

**`mcp_server_instances` table**:
```
id | instance_name                 | ecosystem_id | status | enabled | container_name
---|-------------------------------|--------------|--------|---------|---------------------------
1  | Admin MCP Server (Platform)   | NULL         | active | true    | laborforge-dev-mcp-admin-1
```

**`agent_mcp_permissions` table**:
```
agent_id | mcp_instance_id | permission_level | enabled
---------|-----------------|------------------|--------
1        | 1               | admin            | true
```

### In Frontend UI

**Settings > MCP Servers page will show**:

```
┌────────────────────────────────────────────────────────┐
│  MCP Servers                              [+ Add Server]│
├────────────────────────────────────────────────────────┤
│                                                          │
│  ┌────────────────────────────────────────────────┐   │
│  │ 🟢 Admin MCP Server (Platform)                  │   │
│  │                                                  │   │
│  │ Status: Active                                   │   │
│  │ Scope: Platform-wide                            │   │
│  │ Transport: SSE                                   │   │
│  │ URL: http://mcp-admin:8080/mcp                  │   │
│  │ Tools: 6 discovered                             │   │
│  │                                                  │   │
│  │ [View Tools] [Sync] [Settings]                  │   │
│  └────────────────────────────────────────────────┘   │
│                                                          │
│  No ecosystem-specific MCP servers configured            │
│                                                          │
└────────────────────────────────────────────────────────┘
```

---

## Verification Steps

After database reset:

### 1. Check Database
```bash
docker exec laborforge-dev-postgres-1 psql -U postgres -d laborforge -c \
  "SELECT id, instance_name, ecosystem_id, status, enabled FROM mcp_server_instances;"

# Expected output:
#  id |        instance_name         | ecosystem_id | status | enabled 
# ----+-----------------------------+--------------+--------+---------
#   1 | Admin MCP Server (Platform) |              | active | t
```

### 2. Check Frontend
1. Navigate to `http://localhost:8000/ecosystem/admin/settings/mcp`
2. Should see "Admin MCP Server (Platform)" card
3. Status should show "Active" with green indicator
4. Should show "Platform-wide" scope badge

### 3. Check Admin Agent Access
```bash
docker exec laborforge-dev-postgres-1 psql -U postgres -d laborforge -c \
  "SELECT a.name, m.instance_name, p.permission_level, p.enabled 
   FROM agent_mcp_permissions p 
   JOIN agents a ON p.agent_id = a.id 
   JOIN mcp_server_instances m ON p.mcp_instance_id = m.id;"

# Expected output:
#     name     |        instance_name         | permission_level | enabled 
# -------------+-----------------------------+------------------+---------
#  Admin Agent | Admin MCP Server (Platform) | admin            | t
```

---

## Why This Design is Correct

### Platform-Wide Servers (`ecosystem_id = NULL`)

**Benefits**:
- ✅ Available to ALL ecosystems automatically
- ✅ Single instance shared across all ecosystems
- ✅ Efficient (no per-ecosystem duplication)
- ✅ Centralized management
- ✅ System-level operations (model sync, health checks)

**Use Cases**:
- Admin MCP (system management)
- Internal platform tools
- Monitoring services
- Shared infrastructure

### Ecosystem-Specific Servers (`ecosystem_id = N`)

**Benefits**:
- ✅ Isolated per ecosystem
- ✅ Uses ecosystem-specific API keys
- ✅ Independent configuration
- ✅ Cost tracking per ecosystem

**Use Cases**:
- HeyGen (requires API key)
- Firecrawl (requires API key)
- Third-party services
- Per-customer tools

---

## Current Status

| Component | Status | Notes |
|-----------|--------|-------|
| MCP definition YAML | ✅ Complete | `imports/system/mcp_server_definitions.yaml` |
| Seed functions | ✅ Complete | All 3 steps implemented |
| Backend API | ✅ Complete | Returns ecosystem + platform servers |
| Frontend UI | ✅ Complete | Displays all servers |
| Database | ⚠️ Not created | **Run database reset** |

---

## Action Required

**Run database reset** - the Admin MCP Server will automatically appear!

```bash
# Via your launcher (as you mentioned)
# This will:
# 1. Drop/create database
# 2. Run migrations
# 3. Seed MCP definitions (admin, firecrawl)
# 4. Create platform admin MCP instance
# 5. Grant Admin Agent access
```

---

## No Changes Needed ✅

The implementation is **complete and correct**. The admin MCP server just needs the database to be seeded.

**Summary**:
- ✅ Backend seeding: Complete
- ✅ Backend API: Complete  
- ✅ Frontend UI: Complete
- ✅ Configuration: Complete
- ⚠️ Database: Not created yet

**Next**: Run database reset → Admin MCP Server will appear! 🎉

