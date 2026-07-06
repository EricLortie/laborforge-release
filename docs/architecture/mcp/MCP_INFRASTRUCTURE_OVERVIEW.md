# MCP Infrastructure Overview

## Current State (January 2025)

### What Works
1. **MCP Server Tab** (`/settings` → MCP Servers tab)
   - UI for managing MCP instances
   - Create/update/delete instances manually
   - View discovered tools
   - Trigger tool discovery

2. **Database Schema**
   - `mcp_server_definitions`: Templates for MCP server types
   - `mcp_server_instances`: Per-ecosystem running instances
   - `mcp_discovered_tools`: Cached tool metadata
   - `agent_mcp_permissions`: Agent access control

3. **MCP Server Definitions** (YAML-seeded)
   - Firecrawl (stdio transport via npx)
   - HeyGen (stdio transport via npx) - **NON-FUNCTIONAL**

4. **MCP Runtime Gateway** (Node.js service on port 8090)
   - Spawns stdio-based MCP servers
   - Exposes HTTP/SSE proxy for Python API
   - Included in docker-compose and launcher.py

### What's Partially Implemented

1. **Admin MCP Server** (Internal Tools)
   - **Code**: Implemented in `modules/mcp_servers/admin/server.py` (Python class)
   - **Definition**: Defined in `imports/mcp_servers/platform/admin.yaml`
   - **Tools**: Wrapped in `modules/tools/mcp_admin_tools.py` for LangChain
   - **Problem**: NOT seeded via MCP infrastructure
   - **How it works**: Python tools directly instantiate `AdminServer` class, bypass MCP protocol entirely
   - **Used by**: Admin Agent (Agent 1, Ecosystem 1) for scheduled model metadata sync tasks

2. **HeyGen MCP Integration** (External Tools)
   - Package location unclear (`@heygen-com/heygen-mcp` vs `github:HeyGen-Official/heygen-mcp`)
   - MCP server crashes immediately with "Connection closed"
   - No stdout/stderr captured due to MCP SDK limitations
   - **Commented out in mcp-runtime config**

3. **Automatic MCP Instance Provisioning**
   - `modules/seed_mcp_instances.py` only runs if `config/api_keys.yaml` exists
   - No default platform-wide instances created
   - Admin MCP server NOT seeded (commented out in `seed_platform_mcp_instances()`)
   - MCP Servers tab shows empty list on fresh install

4. **Provider Integration**
   - HeyGen appears on Provider Configuration tab as MCP-backed provider
   - "Discover Tools" button fails (no working MCP server)
   - Confusing UX: provider exists but has no functional tools

## Critical Flaws

### 1. Two Separate UIs for MCP
**Flaw**: MCP providers appear in TWO places:
- Provider Configuration tab (as "MCP-backed providers")
- MCP Servers tab (as MCP instances)

**Problem**: Duplicated concepts, confusing user experience. Are users configuring providers or MCP servers?

**Path Forward**:
- **Option A**: Remove MCP badge from Provider Configuration. MCP servers are purely backend infrastructure, not "providers."
- **Option B**: Make Provider Configuration the ONLY UI. Auto-create MCP instances when API keys are added. Hide MCP Servers tab from non-superusers.

### 2. stdio Transport via Gateway is Fragile
**Flaw**: Node.js gateway spawns MCP servers as child processes. If they crash, we can't debug (no stdout/stderr).

**Problem**: HeyGen fails silently. We have infrastructure but can't troubleshoot.

**Path Forward**:
- **Option A**: Abandon stdio MCP servers. Only support HTTP-based MCP servers with native endpoints.
- **Option B**: Fix MCP SDK to expose child process for logging. Requires forking `@modelcontextprotocol/sdk`.
- **Option C**: Create test harness: spawn MCP servers outside gateway with full logging, verify they work BEFORE integrating.

### 3. MCP Provider Auto-Provisioning is Half-Baked
**Flaw**: `modules/mcp/instance_manager.py` auto-creates MCP instances when ecosystem adds API keys. But:
- Doesn't validate MCP server actually works
- Sets status to "pending" forever (no health checks)
- Creates instances users can't see (wrong ecosystem filter)

**Problem**: Silent failures. Users add API key, nothing happens.

**Path Forward**:
- **Option A**: Remove auto-provisioning. Make users explicitly create MCP instances via MCP Servers tab.
- **Option B**: Add synchronous validation: spawn MCP server, test tools endpoint, fail API key save if MCP server doesn't respond.
- **Option C**: Add async health checks: background task pings MCP servers, updates status.

### 4. No System-Level MCP Servers
**Flaw**: All MCP instances are ecosystem-scoped. No platform-wide shared instances.

**Problem**: If 100 ecosystems all use Firecrawl, we spawn 100 separate Firecrawl MCP servers (100 npx processes).

**Path Forward**:
- **Option A**: Implement system-level MCP servers (ecosystem_id = NULL). One Firecrawl instance shared by all ecosystems. Secrets passed per-request via JWT.
- **Option B**: Keep per-ecosystem model but add resource limits (max N instances per MCP type).

### 5. MCP Definitions vs Provider Configs Duplication
**Flaw**: MCP metadata stored in TWO places:
- `imports/system/mcp_server_definitions.yaml`
- `imports/system/provider_configs.yaml` (for MCP-backed providers)

**Problem**: Inconsistencies. HeyGen is defined in both files with different metadata.

**Path Forward**:
- **Option A**: Single source of truth. Define MCP servers ONLY in `mcp_server_definitions.yaml`. Generate provider configs dynamically from MCP definitions.
- **Option B**: Separate concerns. `provider_configs.yaml` is for frontend (UI display). `mcp_server_definitions.yaml` is for backend (runtime config). Keep both but link via `mcp_backed: true` flag.

### 6. Admin MCP Server Architecture Inconsistency
**Flaw**: Admin MCP server exists in THREE incomplete pieces:
- **Implementation**: `modules/mcp_servers/admin/server.py` (Python class, not MCP protocol)
- **Definition**: `imports/mcp_servers/platform/admin.yaml` (NOT loaded by seeder)
- **Wrappers**: `modules/tools/mcp_admin_tools.py` (directly instantiates Python class, bypasses MCP)

**Problem**: 
- Admin tools work fine for Admin Agent BUT don't use MCP infrastructure
- Admin MCP server definition not in unified YAML file
- Seeding code commented out (`seed_platform_mcp_instances()` lines 1969-2005)
- Won't appear on MCP Servers tab even though it's the ONLY working "MCP" server

**Detailed Analysis**: See **[Admin Tools Architecture Map](../../analysis/ADMIN_TOOLS_ARCHITECTURE_MAP.md)** for complete breakdown of the three-layer architecture and migration plan.

**Path Forward**:
- **Option A**: Keep as-is. Admin tools are native Python, not real MCP. Remove `imports/mcp_servers/platform/admin.yaml`.
- **Option B**: Convert to real MCP server. Run as separate process/container, communicate via MCP protocol. ✅ **RECOMMENDED** - See architecture map for details.
- **Option C**: Seed admin MCP definition/instance so it appears on MCP Servers tab for visibility (even if implementation is direct Python calls).

## What's Needed to Finish HeyGen Integration

### Immediate Blockers
1. **Verify HeyGen MCP Package**
   - Search npmjs.com for official HeyGen MCP package
   - Test standalone: `npx @heygen-com/heygen-mcp` (or whatever package name)
   - Confirm it actually works before integrating

2. **Test Firecrawl First**
   - Firecrawl MCP is well-documented: `npx @mendable/firecrawl-mcp-server`
   - Get Firecrawl API key
   - Test end-to-end: spawn → discover tools → call tool
   - Use Firecrawl as reference implementation

3. **Fix Debugging**
   - Modify `mcp_runtime/src/server.ts` to spawn test process FIRST with full logging
   - Capture stdout/stderr/exit codes
   - Only proceed to MCP SDK connection if test succeeds

### Architecture Decisions Needed
1. **Decide on MCP UI Strategy** (Flaw #1)
2. **Decide on Transport Strategy** (Flaw #2)
3. **Decide on Provisioning Strategy** (Flaw #3)
4. **Decide on System vs Ecosystem Scope** (Flaw #4)
5. **Decide on Metadata Source of Truth** (Flaw #5)

## Recommended Approach (Pragmatic)

### Phase 1: Validate Concept (1-2 days)
1. Get Firecrawl API key
2. Test Firecrawl MCP server standalone
3. Integrate Firecrawl end-to-end (Provider Config → MCP Instance → Tool Discovery → Tool Execution)
4. Document exact steps

### Phase 2: Fix UX (1 day)
1. Remove MCP providers from Provider Configuration tab
2. Make MCP Servers tab the ONLY place to manage MCP integrations
3. Add "Test Connection" button that validates MCP server before saving

### Phase 3: Production Hardening (2-3 days)
1. Add health checks (background task pings MCP servers every 5 min)
2. Add resource limits (max 10 MCP instances per ecosystem)
3. Add proper error messaging (show actual MCP server errors in UI)

### Phase 4: HeyGen (if feasible)
1. Research HeyGen MCP package (may not exist)
2. If exists and works: integrate following Firecrawl pattern
3. If doesn't exist: remove HeyGen from MCP definitions, document as "not available via MCP"

## Files to Review

### Core MCP Backend
- `modules/mcp/client_manager.py` - Connection pooling, tool discovery/execution
- `modules/mcp/instance_manager.py` - Auto-provisioning MCP instances
- `modules/mcp/tool_discovery.py` - Tool sync service
- `modules/api/mcp_servers.py` - REST API for MCP management

### MCP Runtime Gateway
- `mcp_runtime/src/server.ts` - Node.js gateway for stdio MCP servers
- `mcp_runtime/Dockerfile` - Container definition
- `docker/docker-compose.dev.yml` - Service definition

### Configuration
- `imports/system/mcp_server_definitions.yaml` - MCP server templates
- `imports/system/provider_configs.yaml` - Provider metadata (includes MCP-backed)
- `modules/seed_mcp_instances.py` - Auto-provisioning logic

### Frontend
- `frontend/src/components/settings/MCPServerTab.tsx` - MCP Servers tab
- `frontend/src/components/settings/ProviderConfigurationTab.tsx` - Provider Config (includes MCP)

## Critical Questions

1. **What is the actual use case?**
   - Do ecosystems need HeyGen for video generation?
   - Is this a "nice to have" or revenue-critical?

2. **Should MCP be hidden from users?**
   - Power users only?
   - Or should it be as easy as adding an API key?

3. **What's the priority?**
   - Get ONE MCP server working (Firecrawl)?
   - Or abandon MCP entirely if too complex?

4. **What's the maintenance burden?**
   - Who updates MCP server definitions when upstream packages change?
   - Who debugs when MCP servers break?

## Conclusion

The MCP infrastructure is **80% complete, 5% functional**:

### What Actually Works
- **Admin MCP Server**: Python class (`modules/mcp_servers/admin/server.py`) with 6 tools used by Admin Agent for model metadata sync. Works perfectly but doesn't use MCP protocol - just direct Python calls.

### What Doesn't Work
- **External MCP Servers**: HeyGen, Firecrawl (not tested)
- **MCP Runtime Gateway**: Built but no working integrations
- **MCP Discovery UI**: Works but shows empty list (nothing seeded)
- **MCP Protocol**: Admin server bypasses it entirely

The architecture is sound (database schema, API endpoints, gateway service, frontend UI) but lacks:
- Working external MCP integration (Firecrawl not tested, HeyGen broken)
- Proper error handling (silent failures)
- Clear user experience (two tabs showing same data)
- Production readiness (no health checks, no resource limits)
- Architectural consistency (admin server should either be real MCP or not called "MCP")

**Recommendation**: 
1. **Decide on Admin Server**: Is it MCP or not? If not, rename/reorganize to avoid confusion.
2. **Get ONE external MCP working**: Test Firecrawl end-to-end before adding more.
3. **Then decide**: Either commit to finishing properly (Phase 1-4 above) OR remove external MCP infrastructure and wait for native REST APIs.

