# MCP Scaling Architecture - Database vs Configuration

## The Question

**Is registering MCP servers in the database a valid best practice? Does it scale to millions of tenants?**

## TL;DR Answer

**For internal platform servers (admin-mcp)**: ✅ YES - One database row, zero scale concern  
**For per-tenant servers (HeyGen)**: ❌ NO - Use configuration + JWT/tenant context instead

## Current Database Design

```sql
-- One row per MCP server TYPE (e.g., "admin", "heygen")
mcp_server_definitions (
    id, name, display_name, transport_type, scope, ...
)

-- One row per INSTANCE (e.g., "Admin MCP (Platform)", "HeyGen for Ecosystem 123")
mcp_server_instances (
    id, definition_id, ecosystem_id, instance_name, connection_config, ...
)

-- One row per AGENT per MCP SERVER
agent_mcp_permissions (
    id, agent_id, mcp_instance_id, allowed_tools, ...
)
```

### At Scale (1 Million Ecosystems)

**Scenario 1: Internal Admin MCP Server**
- Definitions: 1 row
- Instances: 1 row (ecosystem_id = NULL, platform-wide)
- Permissions: ~10 rows (only Admin Agents need access)
- **Total: ~11 rows** ✅ **SCALES PERFECTLY**

**Scenario 2: Per-Ecosystem HeyGen MCP Server (Current Design)**
- Definitions: 1 row
- Instances: 1,000,000 rows (one per ecosystem)
- Permissions: 5,000,000 rows (5 agents per ecosystem average)
- **Total: ~6 million rows** ⚠️ **DOES NOT SCALE**

## Industry Best Practices

### How Others Do It

**Anthropic Claude Desktop**
```json
// ~/.config/claude/config.json
{
  "mcpServers": {
    "admin": {
      "command": "http://localhost:8080",
      "transport": "sse"
    }
  }
}
```
- **Configuration file, not database**
- Per-user config, not system-wide database

**Zed Editor**
```json
// settings.json
{
  "context_servers": {
    "admin": {
      "command": ["http://localhost:8080"]
    }
  }
}
```
- **Configuration, not database**

**Microsoft Copilot Extensions**
- Extensions registered in **marketplace** (catalog)
- Per-user permissions in **identity system** (Azure AD)
- NOT per-user database rows

### The Pattern

**MCP Server Definitions** = Configuration (YAML, environment variables)  
**MCP Server Instances** = Runtime state (service discovery, not primary storage)  
**Permissions** = Policy engine (evaluated at request time, not stored rows)

## Recommended Architecture

### For Internal Platform Servers (Admin MCP)

```yaml
# config/platform_mcp_servers.yaml (NOT in database)
platform_servers:
  admin:
    url: http://mcp-admin:8080
    transport: sse
    scope: platform
    enabled: true
    
  monitoring:
    url: http://mcp-monitoring:8081
    transport: sse
    scope: platform
    enabled: true
```

**Permissions** (Policy-based, not database rows):
```python
def can_use_admin_mcp(agent: Agent, user: User) -> bool:
    # Evaluate at request time
    return agent.name == "Admin Agent" or user.is_superuser
```

**Benefits**:
- Zero database rows for server registration
- Configuration lives in code (version controlled)
- Permissions evaluated dynamically
- Scales infinitely

### For Per-Tenant External Servers (HeyGen)

**WRONG** (current design):
```python
# One database row per ecosystem
heygen_instance = MCPServerInstance(
    ecosystem_id=123,  # Repeated 1 million times
    instance_name="HeyGen for Ecosystem 123",
    connection_config={"url": "http://heygen:8080"},
    secrets={"api_key": "base64..."}
)
```

**RIGHT** (stateless multi-tenant):
```python
# ONE container, tenant context in requests
class HeyGenMCPGateway:
    async def call_tool(self, tool_name: str, args: dict, tenant_context: dict):
        # Get tenant's API key from database
        api_key = await get_tenant_api_key(tenant_context["ecosystem_id"], "heygen")
        
        # Call HeyGen MCP server with tenant's key
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "http://heygen-mcp:8080/tools/call",
                json={"name": tool_name, "arguments": args},
                headers={"X-API-Key": api_key}  # Tenant-specific key
            )
        return response.json()
```

**Configuration**:
```yaml
# imports/system/mcp_server_definitions.yaml
heygen:
  display_name: "HeyGen Video Generation"
  gateway_url: "http://heygen-mcp-gateway:8080"  # ONE gateway for all tenants
  transport: "sse"
  scope: "ecosystem"  # Means "tenants can enable it", not "one instance per tenant"
  required_secrets: ["api_key"]
```

**Storage**:
```sql
-- ONLY store tenant API keys, not MCP instances
ecosystem_api_keys (
    ecosystem_id, provider, api_key_encrypted, enabled
)

-- Example: 1 row per ecosystem that enables HeyGen
(123, 'heygen', 'base64...', true)
(456, 'heygen', 'base64...', true)
```

**Benefits**:
- ONE MCP container serves all tenants
- Database stores only API keys (already have this table)
- Scales to billions of tenants
- Stateless architecture

## Comparison

| Approach | Admin MCP | HeyGen (Per-Tenant) |
|----------|-----------|---------------------|
| **Current (DB rows)** | ✅ 11 rows | ❌ 6M rows |
| **Configuration** | ✅ 1 YAML entry | ✅ 1 YAML entry |
| **Multi-tenant Gateway** | N/A | ✅ 1 container |

## Decision Matrix

### Register in Database IF:
- ✅ Platform-wide server (one instance total)
- ✅ Need to manage via UI
- ✅ Need permission auditing
- ✅ Fewer than 100 instances

**Examples**: admin-mcp, monitoring-mcp, internal-tools-mcp

### Use Configuration + Gateway IF:
- ✅ Per-tenant server (millions of instances)
- ✅ External service (HeyGen, Firecrawl)
- ✅ Requires tenant-specific secrets
- ✅ Needs to scale horizontally

**Examples**: HeyGen, Firecrawl, any external MCP server

## Recommended Refactoring

### Phase 1: Admin MCP Server (Keep Current Approach)

**YES, register in database** because:
1. It's platform-wide (ONE instance)
2. Provides UI visibility
3. Zero scale concerns
4. Enables audit logging

```python
# modules/seed_complete_database.py
def seed_platform_mcp_instances(db: Session):
    """Seed platform-wide MCP servers (one instance total)."""
    
    # Admin MCP server
    admin_instance = MCPServerInstance(
        definition_id=get_definition_id("admin"),
        ecosystem_id=None,  # Platform-wide
        instance_name='Admin MCP Server (Platform)',
        container_name='laborforge-dev-mcp-admin-1',
        status='active',
        connection_config={'url': 'http://mcp-admin:8080', 'transport': 'sse'},
        enabled=True
    )
    db.add(admin_instance)
```

### Phase 2: External MCP Servers (Refactor to Gateway Pattern)

**STOP creating per-ecosystem instances**. Instead:

1. **One gateway definition** (configuration, not database):
```yaml
# imports/system/mcp_gateways.yaml
gateways:
  heygen:
    gateway_url: http://mcp-external-gateway:8090/heygen
    transport: sse
    required_secrets: [api_key]
    scope: ecosystem
```

2. **Tenant API keys** (already have this):
```sql
ecosystem_api_keys (ecosystem_id, provider, api_key_encrypted)
```

3. **Gateway routes requests**:
```python
# mcp_runtime/src/external_gateway.ts
app.post('/heygen/tools/call', async (req, res) => {
    const { ecosystem_id, tool_name, arguments } = req.body;
    
    // Get tenant's API key
    const apiKey = await getTenantAPIKey(ecosystem_id, 'heygen');
    
    // Call HeyGen MCP with tenant context
    const result = await callHeyGenMCP(tool_name, arguments, apiKey);
    
    res.json(result);
});
```

## Implementation Plan

### Immediate (v0.9.70)
1. ✅ Register admin-mcp in database (one row)
2. ✅ Keep current implementation (works, scales)
3. ✅ Document as reference for platform-wide servers

### Short-term (v0.9.71-72)
1. ⏳ Remove HeyGen from `mcp_server_instances` seeding
2. ⏳ Create multi-tenant MCP gateway pattern
3. ⏳ Document gateway pattern for external servers

### Long-term (v1.0)
1. ⏳ Migrate all external MCP servers to gateway pattern
2. ⏳ Keep `mcp_server_instances` only for internal platform servers
3. ⏳ Add service discovery (Consul/k8s) for dynamic routing

## Conclusion

**For admin-mcp specifically**: 

✅ **YES, register it in the database**

Why:
- It's the ONLY instance (platform-wide)
- One row total
- Provides UI management
- Enables permission auditing
- **Zero scale concerns**

**For external MCP servers (HeyGen, etc.)**:

❌ **NO, use gateway pattern instead**

Why:
- Per-tenant instances don't scale
- Gateway pattern is industry standard
- Stateless architecture scales infinitely
- Database only stores API keys (already have this)

**Best Practice Summary**:

```
Internal Platform MCP Servers
├─ Database: YES (one row per server)
├─ Pattern: Direct connection
└─ Example: admin-mcp, monitoring-mcp

External Per-Tenant MCP Servers  
├─ Database: NO (use API keys table only)
├─ Pattern: Multi-tenant gateway
└─ Example: HeyGen, Firecrawl
```

The admin MCP server is the perfect case for database registration. External servers need a different pattern.


