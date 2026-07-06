# MCP Internal Service Authentication

**Last Updated**: 2025-11-15  
**Status**: ✅ Implemented  
**Version**: 1.0.0

---

## Overview

LaborForge implements **JWT-based authentication** for service-to-service communication within the Docker network. This ensures secure, auditable, and scope-based access control for internal API calls made by MCP servers.

---

## Architecture

### **Authentication Flow**

```
┌─────────────┐         ┌──────────────────┐         ┌─────────────┐         ┌──────────┐
│   Agent     │         │ MCPClientManager │         │ MCP Server  │         │   API    │
│  (Chat UI)  │         │    (Backend)     │         │  (Admin)    │         │ (/internal) │
└──────┬──────┘         └────────┬─────────┘         └──────┬──────┘         └─────┬────┘
       │                         │                           │                      │
       │ 1. Call tool           │                           │                      │
       ├────────────────────────>│                           │                      │
       │   (get_system_stats)    │                           │                      │
       │                         │                           │                      │
       │                         │ 2. Generate JWT           │                      │
       │                         │    (5 min expiry)         │                      │
       │                         │    scopes: ["admin:read"] │                      │
       │                         │<───────────┐              │                      │
       │                         │            │              │                      │
       │                         │ 3. Call MCP tool          │                      │
       │                         │    + JWT in headers       │                      │
       │                         ├──────────────────────────>│                      │
       │                         │    Authorization: Bearer  │                      │
       │                         │    X-Ecosystem-ID         │                      │
       │                         │                           │                      │
       │                         │                           │ 4. Forward JWT       │
       │                         │                           │    to internal API   │
       │                         │                           ├─────────────────────>│
       │                         │                           │ GET /internal/admin/ │
       │                         │                           │     system-stats     │
       │                         │                           │                      │
       │                         │                           │                      │ 5. Validate JWT
       │                         │                           │                      │    - Signature
       │                         │                           │                      │    - Expiration
       │                         │                           │                      │    - Audience
       │                         │                           │                      │    - Scopes
       │                         │                           │                      │<────┐
       │                         │                           │                      │     │
       │                         │                           │ 6. Return data       │
       │                         │                           │<─────────────────────┤
       │                         │ 7. Return result         │                      │
       │                         │<──────────────────────────┤                      │
       │ 8. Display to user     │                           │                      │
       │<────────────────────────┤                           │                      │
       │                         │                           │                      │
```

---

## Components

### **1. JWT Generation (`modules/api/internal_auth.py`)**

**Function**: `generate_internal_jwt()`

**Location**: Called by `MCPClientManager` before calling MCP tools

**JWT Payload**:
```json
{
  "iss": "laborforge-mcp",              // Issuer (who created token)
  "sub": "mcp-client-manager",          // Subject (service identity)
  "aud": "laborforge-api",              // Audience (intended recipient)
  "iat": 1700000000,                    // Issued at (timestamp)
  "exp": 1700000300,                    // Expires (5 minutes later)
  "ecosystem_id": 1,                    // Multi-tenant isolation
  "server_id": 1,                       // MCP server instance ID
  "agent_id": 3,                        // Agent that triggered call
  "user_id": 1,                         // User who initiated request
  "conversation_id": 42,                // Conversation context
  "scopes": ["admin:read", "scheduler:trigger"]  // Permissions
}
```

**Key Features**:
- **Short-lived**: 5-minute expiry (security best practice)
- **Scope-based**: Granular permissions per operation
- **Multi-tenant**: Includes `ecosystem_id` for isolation
- **Auditable**: Full context in claims

---

### **2. JWT Validation (`modules/api/internal_auth.py`)**

**Function**: `verify_internal_jwt()` (FastAPI dependency)

**Location**: Internal API endpoints (`/api/internal/admin/*`)

**Validation Steps**:
1. ✅ Extract `Authorization: Bearer <token>` header
2. ✅ Decode JWT using shared secret
3. ✅ Check signature (HS256 algorithm)
4. ✅ Verify expiration (`exp` claim)
5. ✅ Verify audience (`aud` must be "laborforge-api")
6. ✅ Check required claims (`iss`, `exp`, `aud`)
7. ✅ Log authorization decision (audit trail)

**Scope Validation**:
```python
# Require specific scope for sensitive operations
@router.post("/internal/admin/scheduler/jobs/{job_id}/trigger")
async def trigger_job(
    job_id: str,
    claims: dict = Depends(verify_internal_jwt_with_scope("scheduler:trigger"))
):
    # Only services with "scheduler:trigger" scope can call this
    pass
```

---

### **3. Internal API Endpoints (`modules/api/internal_admin.py`)**

**Purpose**: Mirror public admin endpoints with JWT auth instead of user session auth

**Endpoints**:

| Endpoint | Scope Required | Description |
|----------|---------------|-------------|
| `GET /internal/admin/system-stats` | Any | System statistics (read-only) |
| `GET /internal/admin/scheduler/jobs` | `scheduler:read` | List scheduled jobs |
| `POST /internal/admin/scheduler/jobs/{id}/trigger` | `scheduler:trigger` | Trigger job execution |
| `GET /internal/admin/agents/{id}` | Any | Get agent details (ecosystem-scoped) |

**Key Differences from Public Endpoints**:
- ✅ No user session required
- ✅ JWT auth instead of cookie/session
- ✅ Docker-internal only (not exposed via Nginx)
- ✅ Audit logging with service identity
- ✅ Multi-tenant isolation enforced via JWT claims

---

### **4. MCP Server Integration (`mcp_server/admin_server.py`)**

**Pattern**: Extract JWT from context, forward to internal API

**Example**:
```python
@mcp.tool()
async def get_system_stats(ctx: Context) -> dict:
    # Extract JWT from request context (passed from MCPClientManager)
    headers = {}
    auth_header = ctx.request_context.headers.get("authorization")
    if auth_header:
        headers["Authorization"] = auth_header
    
    # Call internal endpoint with JWT
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{api_base}/api/internal/admin/system-stats",
            headers=headers
        )
        return response.json()
```

**Why This Works**:
- MCP server receives JWT in `Authorization` header
- FastMCP automatically passes headers to `ctx.request_context`
- MCP server forwards JWT to internal API
- No credentials stored in MCP server code

---

## Configuration

### **Environment Variables**

**Primary Secret** (recommended):
```bash
INTERNAL_SERVICE_JWT_SECRET=your-secret-key-here
```

**Fallback** (backward compatibility with voice service):
```bash
VOICE_SIDECAR_JWT_SECRET=your-secret-key-here
```

**Priority**:
1. `INTERNAL_SERVICE_JWT_SECRET` (explicit)
2. `VOICE_SIDECAR_JWT_SECRET` (fallback)
3. `dev-secret-change-in-production` (dev only)

### **Docker Compose (`docker/docker-compose.dev.yml`)**

```yaml
api:
  environment:
    - INTERNAL_SERVICE_JWT_SECRET=${INTERNAL_SERVICE_JWT_SECRET:-${VOICE_SIDECAR_JWT_SECRET:-dev-secret}}

worker:
  environment:
    - INTERNAL_SERVICE_JWT_SECRET=${INTERNAL_SERVICE_JWT_SECRET:-${VOICE_SIDECAR_JWT_SECRET:-dev-secret}}

mcp-admin:
  environment:
    - INTERNAL_SERVICE_JWT_SECRET=${INTERNAL_SERVICE_JWT_SECRET:-${VOICE_SIDECAR_JWT_SECRET:-dev-secret}}
```

**Why Double Fallback?**
- Allows gradual migration from `VOICE_SIDECAR_JWT_SECRET`
- No breaking changes to existing deployments
- Single shared secret for all internal services

---

## Security Features

### **✅ Adheres to 2025 Best Practices**

Based on research into Model Context Protocol security standards:

1. **✅ JWT Authentication** ([Microsoft Security Blog, Nov 2025](https://techcommunity.microsoft.com/blog/microsoft-security-blog/understanding-and-mitigating-security-risks-in-mcp-implementations/4404667))
   - Stateless authentication between services
   - Signed tokens with short expiration

2. **✅ Scope-Based RBAC** ([TrueFoundry, 2025](https://www.truefoundry.com/blog/mcp-server-security-best-practices))
   - Least privilege principle
   - Granular permissions per operation

3. **✅ Zero Trust Architecture** ([kdpisda.in, 2025](https://kdpisda.in/top-9-microservices-architecture-best-practices-for-2025/))
   - Never trust, always verify
   - Every internal request authenticated

4. **✅ Short-Lived Tokens** ([ProtocolGuard, 2025](https://protocolguard.com/resources/mcp-server-hardening/))
   - 5-minute expiry minimizes breach impact
   - Auto-rotation via expiration

5. **✅ Audit Trail** ([Medium, 2025](https://medium.com/%40Hari100/microservices-authorization-8-best-practices-68ee2bc915cd))
   - Log all authorization decisions
   - Track service identity in logs

6. **✅ Network Segmentation**
   - Internal endpoints not exposed externally
   - Docker bridge network isolation

---

## Scopes Reference

### **Available Scopes**

| Scope | Operations | Sensitivity |
|-------|-----------|-------------|
| `admin:read` | Get system stats, health, agent details | 🟢 Low |
| `scheduler:read` | List scheduled jobs | 🟡 Medium |
| `scheduler:trigger` | Manually trigger job execution | 🔴 High |
| `agent:manage` | Create/update/delete agents | 🔴 High |
| `ecosystem:admin` | Manage ecosystem settings | 🔴 Critical |

### **Default Scopes (MCP Client Manager)**

```python
scopes=["admin:read", "scheduler:read", "scheduler:trigger"]
```

**Why These Defaults?**
- `admin:read`: Required for `get_system_stats` tool
- `scheduler:read`: Required for `list_scheduled_jobs` tool
- `scheduler:trigger`: Required for `trigger_job` tool (workflow automation)

**Future**: Per-server scope configuration in database

---

## Comparison: Public vs Internal Endpoints

### **Public Endpoint** (`/api/admin/system-stats`)
- ✅ User session authentication (cookie/JWT)
- ✅ Requires `current_active_user` (logged-in user)
- ✅ Exposed via Nginx (external access)
- ❌ Not accessible to MCP servers (no session)

### **Internal Endpoint** (`/api/internal/admin/system-stats`)
- ✅ Service JWT authentication
- ✅ No user session required
- ✅ Docker-internal only (not exposed via Nginx)
- ✅ Scope-based authorization
- ✅ Audit logging with service identity

**Why Both?**
- Public endpoint: User-facing admin dashboard
- Internal endpoint: MCP server automation

---

## Migration Notes

### **From Unauthenticated Internal Calls**

**Before** (❌ Insecure):
```python
# MCP server calling API without auth
response = await client.get(f"{api_base}/api/admin/system-stats")
```

**After** (✅ Secure):
```python
# MCP server forwarding JWT from context
headers = {"Authorization": ctx.request_context.headers.get("authorization")}
response = await client.get(f"{api_base}/api/internal/admin/system-stats", headers=headers)
```

### **Key Changes**
1. ✅ New module: `modules/api/internal_auth.py`
2. ✅ New router: `modules/api/internal_admin.py`
3. ✅ JWT generation in `MCPClientManager.call_tool()`
4. ✅ JWT forwarding in all MCP admin tools
5. ✅ Environment variable: `INTERNAL_SERVICE_JWT_SECRET`

---

## Testing

### **Verify JWT Flow**

1. **Check JWT generation** (API logs):
   ```
   Generated internal JWT: issuer=laborforge-mcp, subject=mcp-client-manager, ecosystem=1, expires_in=5m
   ```

2. **Check JWT validation** (API logs):
   ```
   Internal API authenticated: endpoint=/internal/admin/system-stats, issuer=laborforge-mcp, subject=mcp-client-manager, ecosystem=1, scopes=['admin:read']
   ```

3. **Test tool call** (chat UI):
   ```
   User: "Can you tell me about system stats?"
   Agent: [Calls mcp_1_get_system_stats tool]
   Result: {"status": "healthy", "counts": {...}, "requester": {...}}
   ```

### **Expected Errors (Good)**

**Missing JWT**:
```
401 Unauthorized: Missing bearer token
```

**Expired JWT**:
```
401 Unauthorized: Token expired
```

**Insufficient Scope**:
```
403 Forbidden: Insufficient permissions: requires 'scheduler:trigger' scope
```

---

## Future Enhancements

### **Phase 2: Per-Server Scopes**
- Store allowed scopes in `MCPServerInstance` model
- Grant minimum necessary permissions per server type
- Example: Search server only gets `search:execute`, not `admin:read`

### **Phase 3: mTLS (Production)**
- Migrate to mutual TLS for certificate-based identity
- Use service mesh (Istio/Linkerd) for automatic mTLS
- No shared secrets, cryptographic proof of identity

### **Phase 4: Token Rotation**
- Implement automatic JWT secret rotation
- Use key versioning (kid header)
- Zero-downtime rotation strategy

---

## Troubleshooting

### **Problem**: `401 Unauthorized` from internal endpoint

**Check**:
1. Is `INTERNAL_SERVICE_JWT_SECRET` set in environment?
2. Is JWT being generated in `MCPClientManager`?
3. Is MCP server forwarding `Authorization` header?

**Debug**:
```bash
# Check API logs for JWT validation errors
docker logs laborforge-dev-api-1 | grep "Invalid internal JWT"

# Check MCP server logs for missing auth header
docker logs laborforge-dev-mcp-admin-1 | grep "Authorization"
```

### **Problem**: `403 Forbidden: Insufficient permissions`

**Check**:
1. Does JWT contain required scope?
2. Is endpoint using `verify_internal_jwt_with_scope()`?

**Fix**:
- Add required scope to `MCPClientManager.call_tool()` in `modules/mcp/client_manager.py`

### **Problem**: `ModuleNotFoundError: No module named 'modules.api.internal_auth'`

**Cause**: New module not yet loaded

**Fix**:
```bash
# Restart API container
docker restart laborforge-dev-api-1
```

---

## References

- **Microsoft Security Blog**: [MCP Security Risks](https://techcommunity.microsoft.com/blog/microsoft-security-blog/understanding-and-mitigating-security-risks-in-mcp-implementations/4404667)
- **TrueFoundry**: [MCP Server Security](https://www.truefoundry.com/blog/mcp-server-security-best-practices)
- **ProtocolGuard**: [MCP Server Hardening](https://protocolguard.com/resources/mcp-server-hardening/)
- **Industry Best Practices**: [Microservices Security 2025](https://kdpisda.in/top-9-microservices-architecture-best-practices-for-2025/)

---

## Summary

✅ **JWT-based authentication** for internal service communication  
✅ **Short-lived tokens** (5 minutes) for security  
✅ **Scope-based authorization** for least privilege  
✅ **Audit trail** with service identity logging  
✅ **Zero Trust** - every internal request authenticated  
✅ **Docker-internal only** - not exposed externally  
✅ **Backward compatible** - fallback to voice service secret  
✅ **2025 best practices** - aligns with MCP security standards  

**The system now provides secure, auditable, and scope-based access control for all MCP → API communication.**



