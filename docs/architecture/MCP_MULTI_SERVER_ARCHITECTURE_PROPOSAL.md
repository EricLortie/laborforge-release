# MCP Multi-Server Architecture Proposal

**Date**: 2025-11-14  
**Based On**: MCP Specification 2025-06-18, FastMCP 2.x Documentation  
**Status**: Architectural Proposal

---

## Executive Summary

**Feasibility**: ✅ **HIGHLY FEASIBLE** - FastMCP explicitly supports multi-server composition  
**Effort**: **Medium** (2-3 weeks for core migration, 1-2 months for full ecosystem)  
**Value**: **High** - Better separation of concerns, easier third-party integration, reduced maintenance

---

## Current State Analysis

### What We Have Now

```
┌─────────────────────────────────────────────────────────┐
│ Current Architecture (Hybrid)                           │
├─────────────────────────────────────────────────────────┤
│                                                          │
│  [Native LangChain Tools] (50+)                         │
│   • Hardcoded in modules/tools/                         │
│   • Registered in database (tool_registry)              │
│   • Loaded via graph_factory.py                         │
│   • Tightly coupled to codebase                         │
│                                                          │
│  [Admin MCP Server] (6 tools)                           │
│   • mcp_server/admin_server.py                          │
│   • Stateless HTTP, containerized                       │
│   • Dynamically discovered                              │
│   • Platform-wide (ecosystem_id = NULL)                 │
│                                                          │
└─────────────────────────────────────────────────────────┘
```

### Issues with Current Architecture

1. **Tight Coupling**: Native tools are baked into the application
2. **Mixed Patterns**: Two different loading mechanisms (DB registry + MCP discovery)
3. **Limited Modularity**: Can't easily disable/swap tool implementations
4. **Version Management**: No versioning for native tools
5. **Third-Party Integration**: Hard to add external tool servers
6. **Security Boundaries**: All native tools run in same process

---

## Proposed Multi-Server Architecture

### 2025 MCP Best Practice: **Server Composition Pattern**

Based on FastMCP documentation, the recommended pattern is:

```python
# Main MCP Proxy Server
from fastmcp import FastMCP

main = FastMCP(name="LaborForge Platform", stateless_http=True)

# Mount specialized servers
main.mount("admin", admin_server, prefix="admin")
main.mount("collaboration", collaboration_server, prefix="collab")
main.mount("content", content_server, prefix="content")
main.mount("external", external_proxy_server, prefix="external")
```

### Proposed Server Structure

```
┌──────────────────────────────────────────────────────────────┐
│ LaborForge MCP Platform (Main Proxy)                         │
├──────────────────────────────────────────────────────────────┤
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 1. ADMIN SERVER (Platform-Wide, Internal)           │    │
│  │    Scope: ecosystem_id = NULL                        │    │
│  │    Security: Admin-only, internal network           │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Tools (6):                                          │    │
│  │  • admin_get_system_stats                           │    │
│  │  • admin_sync_models_from_provider                  │    │
│  │  • admin_list_scheduled_jobs                        │    │
│  │  • admin_trigger_job                                │    │
│  │  • admin_get_agent_details                          │    │
│  │  • admin_health_check                               │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 2. SEARCH SERVER (Public, Rate-Limited)             │    │
│  │    Scope: Ecosystem-scoped                           │    │
│  │    Security: OAuth 2.1, rate limits                 │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Tools (3):                                          │    │
│  │  • search_tavily_search                             │    │
│  │  • search_wikipedia_lookup                          │    │
│  │  • search_web_browser                               │    │
│  │                                                       │    │
│  │  Resources:                                          │    │
│  │  • search://history/{query_id}                      │    │
│  │  • search://cache/{query_hash}                      │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 3. COLLABORATION SERVER (Ecosystem-Scoped)          │    │
│  │    Scope: Per-ecosystem instances                    │    │
│  │    Security: Ecosystem membership required          │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Tools (10):                                         │    │
│  │  • collab_start_conversation                        │    │
│  │  • collab_continue_conversation                     │    │
│  │  • collab_list_ecosystem_agents_adp                 │    │
│  │  • collab_get_agent_details_adp                     │    │
│  │  • collab_search_agents_adp                         │    │
│  │  • collab_request_peer_assistance                   │    │
│  │  • collab_delegate_subtask                          │    │
│  │  • collab_contact_human                             │    │
│  │  • collab_find_user                                 │    │
│  │  • collab_list_ecosystem_members                    │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 4. CONTENT SERVER (Ecosystem-Scoped, RAG)           │    │
│  │    Scope: Per-ecosystem, per-collection             │    │
│  │    Security: Document-level permissions             │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Tools (10):                                         │    │
│  │  • content_vector_upload_document                   │    │
│  │  • content_vector_search_documents                  │    │
│  │  • content_vector_get_similar_documents             │    │
│  │  • content_vector_list_documents                    │    │
│  │  • content_vector_delete_document                   │    │
│  │  • content_vector_get_collection_stats              │    │
│  │  • content_author_document                          │    │
│  │  • content_update_document                          │    │
│  │  • content_create_report                            │    │
│  │  • content_summarize_conversation                   │    │
│  │                                                       │    │
│  │  Resources:                                          │    │
│  │  • content://documents/{doc_id}                     │    │
│  │  • content://collections/{collection_id}/stats      │    │
│  │  Resource Templates:                                 │    │
│  │  • content://search?q={query}&limit={n}             │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 5. MEMORY SERVER (Agent-Scoped)                     │    │
│  │    Scope: Per-agent memory stores                    │    │
│  │    Security: Agent-only access                      │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Tools (3):                                          │    │
│  │  • memory_save_agent_memory                         │    │
│  │  • memory_recall_agent_memory                       │    │
│  │  • memory_list_agent_memories                       │    │
│  │                                                       │    │
│  │  Resources:                                          │    │
│  │  • memory://agent/{agent_id}/memories               │    │
│  │  • memory://agent/{agent_id}/importance/{level}     │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 6. GENERATION SERVER (Ecosystem-Scoped, Paid)       │    │
│  │    Scope: Ecosystem quotas, usage tracking          │    │
│  │    Security: API key per ecosystem, cost limits     │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Tools (2):                                          │    │
│  │  • gen_generate_image                               │    │
│  │  • gen_generate_video                               │    │
│  │                                                       │    │
│  │  Resources:                                          │    │
│  │  • gen://history/{generation_id}                    │    │
│  │  • gen://usage/ecosystem/{ecosystem_id}/summary     │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 7. ANALYTICS SERVER (Platform-Wide, Internal)       │    │
│  │    Scope: Cross-ecosystem analytics                  │    │
│  │    Security: Admin + ecosystem owner access         │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Tools (5):                                          │    │
│  │  • analytics_collect_platform_analytics             │    │
│  │  • analytics_collect_ecosystem_analytics            │    │
│  │  • analytics_collect_agent_analytics                │    │
│  │  • analytics_collect_all_ecosystem_analytics        │    │
│  │  • analytics_collect_all_agent_analytics            │    │
│  │                                                       │    │
│  │  Resources:                                          │    │
│  │  • analytics://platform/metrics                     │    │
│  │  • analytics://ecosystem/{id}/dashboard             │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
│  ┌─────────────────────────────────────────────────────┐    │
│  │ 8. EXTERNAL PROXY SERVER (Public, Third-Party)      │    │
│  │    Scope: External MCP servers                       │    │
│  │    Security: Per-server OAuth, user consent         │    │
│  ├──────────────────────────────────────────────────────┤    │
│  │  Mounted Servers:                                    │    │
│  │  • external_firecrawl_*                             │    │
│  │  • external_github_*                                │    │
│  │  • external_slack_*                                 │    │
│  │  • external_custom_{name}_*                         │    │
│  └──────────────────────────────────────────────────────┘    │
│                                                               │
└───────────────────────────────────────────────────────────────┘
```

---

## Migration Strategy

### Phase 1: Core Infrastructure (Week 1-2)

**Effort**: Medium  
**Risk**: Low  

#### 1.1 Create Main Proxy Server

```python
# mcp_server/main_proxy.py

from fastmcp import FastMCP
from typing import Dict, Any
import os

# Main proxy that composes all servers
main_proxy = FastMCP(
    name="LaborForge Platform",
    stateless_http=True,
)

# Mount existing admin server
from mcp_server.admin_server import mcp as admin_server
main_proxy.mount("admin", admin_server)

# Mount new servers (one at a time)
# from mcp_server.search_server import mcp as search_server
# main_proxy.mount("search", search_server)

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("MCP_PORT", "8080"))
    app = main_proxy.streamable_http_app()
    uvicorn.run(app, host="0.0.0.0", port=port)
```

#### 1.2 Update Docker Compose

```yaml
# docker/docker-compose.dev.yml

services:
  mcp-main:
    build: ./mcp_server
    container_name: laborforge-dev-mcp-main-1
    environment:
      - API_BASE_URL=http://api:8000
      - MCP_PORT=8080
    networks:
      - laborforge_network
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
      interval: 10s
      timeout: 5s
      retries: 3

  # Keep existing servers for backward compatibility during migration
  mcp-admin:
    # ... (existing config)
```

#### 1.3 Update MCP Discovery

```python
# modules/mcp/client_manager.py

# Update to use main proxy endpoint
MCP_MAIN_PROXY_URL = os.getenv("MCP_MAIN_PROXY_URL", "http://mcp-main:8080/mcp")

# Discover all tools from main proxy
tools = await discover_tools_from_server(MCP_MAIN_PROXY_URL)
# Tools will be prefixed: admin_*, search_*, collab_*, etc.
```

### Phase 2: Migrate High-Value Tools (Week 3-4)

**Priority Order** (based on isolation benefit):

1. **Search Tools** → Easiest, external API calls
2. **Memory Tools** → Clear boundaries, agent-scoped
3. **Content/RAG Tools** → Already stateless
4. **Collaboration Tools** → More complex, agent interactions
5. **Generation Tools** → External APIs, cost tracking

#### 2.1 Example: Search Server Migration

```python
# mcp_server/search_server.py

from mcp.server.fastmcp import FastMCP, Context
import httpx
import os

mcp = FastMCP(
    name="LaborForge Search",
    stateless_http=True,
)

@mcp.tool()
async def tavily_search(
    query: str,
    search_depth: str = "basic",
    max_results: int = 5,
    ctx: Context = None
) -> dict:
    """
    Search the web for current information using Tavily API.
    
    Args:
        query: Search query
        search_depth: 'basic' or 'advanced'
        max_results: Number of results (1-10)
        
    Returns:
        Search results with snippets, URLs, and metadata
    """
    try:
        api_base = os.getenv("API_BASE_URL", "http://api:8000")
        
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                f"{api_base}/api/tools/tavily-search",
                json={
                    "query": query,
                    "search_depth": search_depth,
                    "max_results": max_results
                },
                headers={
                    "X-Ecosystem-ID": ctx.get_metadata("ecosystem_id"),
                    "X-Agent-ID": ctx.get_metadata("agent_id")
                }
            )
            response.raise_for_status()
            return response.json()
            
    except Exception as e:
        ctx.error(f"Tavily search failed: {e}")
        return {"error": str(e), "results": []}

@mcp.tool()
async def wikipedia_lookup(
    query: str,
    ctx: Context = None
) -> dict:
    """Look up information on Wikipedia."""
    # ... implementation

@mcp.tool()
async def web_browser(
    url: str,
    ctx: Context = None
) -> dict:
    """Browse and extract content from a URL."""
    # ... implementation

# Resources for search history
@mcp.resource("search://history/{query_id}")
def get_search_history(query_id: str) -> str:
    """Retrieve past search results."""
    # ... implementation
```

#### 2.2 Update Main Proxy

```python
# mcp_server/main_proxy.py

from mcp_server.search_server import mcp as search_server
main_proxy.mount("search", search_server)
```

#### 2.3 Update Native Tool Loader

```python
# modules/conversations/graph_factory.py

def _get_agent_tools(self, agent: Agent) -> List[BaseTool]:
    """Get tools for agent (MCP + legacy native)."""
    
    # Load MCP tools (new, preferred)
    mcp_tools = MCPToolFactory.create_tools_for_agent(
        agent_id=agent.id,
        ecosystem_id=agent.ecosystem_id,
        server_url=os.getenv("MCP_MAIN_PROXY_URL"),
    )
    
    # Load legacy native tools (phase out gradually)
    native_tools = []
    for tool_name in agent.tools:
        # Skip if migrated to MCP
        if tool_name in MIGRATED_TO_MCP_TOOLS:
            logger.info(f"Tool {tool_name} migrated to MCP, using MCP version")
            continue
        
        # Load native tool (legacy)
        native_tool = self._load_native_tool(tool_name)
        if native_tool:
            native_tools.append(native_tool)
    
    return mcp_tools + native_tools

# Track migration progress
MIGRATED_TO_MCP_TOOLS = {
    "tavily_search_tool": "search_tavily_search",
    "wikipedia_tool": "search_wikipedia_lookup",
    "browser_tool": "search_web_browser",
    # Add more as migrated
}
```

### Phase 3: Advanced Features (Week 5-8)

#### 3.1 Tag-Based Tool Filtering

```python
# Use FastMCP tags for environment-specific tools
from fastmcp import FastMCP

search_server = FastMCP("Search")

@search_server.tool(tags={"production", "rate-limited"})
def tavily_search(query: str) -> dict:
    """Production search with rate limiting."""
    pass

@search_server.tool(tags={"development", "debug"})
def mock_search(query: str) -> dict:
    """Mock search for testing."""
    return {"results": [{"title": "Mock", "url": "http://example.com"}]}

# Mount with tag filtering
main_proxy.mount(
    "search",
    search_server,
    include_tags={"production"} if IS_PRODUCTION else None
)
```

#### 3.2 Resource Templates (Dynamic URIs)

```python
# mcp_server/content_server.py

from fastmcp import FastMCP

mcp = FastMCP("Content")

# Resource template for dynamic document access
@mcp.resource_template("content://documents/{doc_id}")
def get_document(doc_id: str, ctx: Context) -> dict:
    """Get document by ID with ecosystem scoping."""
    ecosystem_id = ctx.get_metadata("ecosystem_id")
    # Fetch document with permission check
    return fetch_document(doc_id, ecosystem_id)

@mcp.resource_template("content://search?q={query}&limit={limit}")
def search_documents(query: str, limit: int = 10, ctx: Context = None) -> dict:
    """Search documents with parameters."""
    # ... implementation
```

#### 3.3 Server Capabilities Declaration

```python
# Each server declares its capabilities

from fastmcp import FastMCP

mcp = FastMCP(
    name="Content Server",
    capabilities={
        "tools": {"listChanged": True},
        "resources": {
            "subscribe": True,  # Support resource subscriptions
            "listChanged": True  # Notify when resources change
        },
        "prompts": {"listChanged": False},
        "experimental": {
            "multimodal": True,  # Support image/video content
            "streaming": True     # Support streaming responses
        }
    }
)
```

---

## Security Architecture

### Per-Server Security Model

```
┌────────────────────────────────────────────────────┐
│ Security Layers (MCP 2025 Best Practices)          │
├────────────────────────────────────────────────────┤
│                                                     │
│  1. OAuth 2.1 + PKCE (Required)                    │
│     • User consent for external servers            │
│     • Token rotation                               │
│     • Short-lived access tokens                    │
│                                                     │
│  2. Ecosystem-Scoped Access                        │
│     • Each server validates ecosystem_id           │
│     • Tools check ecosystem membership             │
│     • Resources enforce document permissions       │
│                                                     │
│  3. Rate Limiting (Per-Server)                     │
│     • Search: 10 req/min per agent                 │
│     • Generation: 5 req/hour per ecosystem         │
│     • Memory: 100 writes/hour per agent            │
│                                                     │
│  4. Network Isolation                              │
│     • Admin server: Internal network only          │
│     • External proxy: DMZ with strict firewall     │
│     • Content server: VPN-only for sensitive data  │
│                                                     │
│  5. Audit Logging (All Tool Calls)                 │
│     • Tool name, arguments, result                 │
│     • Agent ID, ecosystem ID, user ID              │
│     • Timestamp, duration, success/failure         │
│                                                     │
└────────────────────────────────────────────────────┘
```

### Context Injection (Security Critical)

```python
# Each tool receives context automatically

from fastmcp import Context

@mcp.tool()
async def sensitive_operation(data: dict, ctx: Context) -> dict:
    """Tool with automatic security context."""
    
    # Context is injected by FastMCP
    ecosystem_id = ctx.get_metadata("ecosystem_id")
    agent_id = ctx.get_metadata("agent_id")
    user_id = ctx.get_metadata("user_id")
    
    # Validate permissions
    if not await has_permission(user_id, ecosystem_id, "sensitive_op"):
        ctx.error("Permission denied")
        raise PermissionError("Insufficient permissions")
    
    # Log the operation
    ctx.info(f"User {user_id} executing sensitive_op in ecosystem {ecosystem_id}")
    
    # Perform operation with scoping
    result = await perform_operation(data, ecosystem_id=ecosystem_id)
    
    # Audit log
    await log_tool_call(
        tool_name="sensitive_operation",
        agent_id=agent_id,
        ecosystem_id=ecosystem_id,
        user_id=user_id,
        success=True
    )
    
    return result
```

---

## Benefits of Multi-Server Architecture

### 1. **Modularity & Maintainability**
- Each server is independently deployable
- Clear separation of concerns
- Easier testing (mock individual servers)
- Versioning per server (e.g., search v1.2, content v2.0)

### 2. **Security & Isolation**
- Process isolation (search crash doesn't affect admin)
- Network segmentation (admin internal-only)
- Separate rate limits per server
- Fine-grained permission models

### 3. **Scalability**
- Scale search server independently (high load)
- Generation server can use GPU instances
- Content server can scale horizontally
- Admin server remains small, single instance

### 4. **Third-Party Integration**
- External MCP servers mount seamlessly
- No code changes to integrate new servers
- User consent flow for external tools
- Sandboxed execution for untrusted code

### 5. **Tool Organization**
- Tools grouped by domain (search, content, collab)
- Prefixed naming prevents conflicts
- Discovery by category
- Tag-based filtering (prod vs dev)

### 6. **Cost Management**
- Track usage per server
- Rate limit expensive operations
- Quota enforcement at server level
- Per-ecosystem billing

---

## Migration Complexity Assessment

### Easy Migrations (1-2 days each)

✅ **Search Tools** (tavily_search, wikipedia, browser)
- Pure API calls
- No state
- Clear input/output

✅ **Memory Tools** (save/recall/list)
- Already scoped to agent
- Database operations
- No complex dependencies

✅ **Analytics Tools** (collect_platform_analytics, etc.)
- Read-only database queries
- No side effects
- Clear boundaries

### Medium Migrations (3-5 days each)

⚠️ **Content/RAG Tools** (vector_search, upload, etc.)
- Requires vector DB connection
- File storage integration
- Permission checking

⚠️ **Generation Tools** (image/video)
- External API integration
- Cost tracking
- Quota management

### Complex Migrations (1-2 weeks each)

🔴 **Collaboration Tools** (start_conversation, agent discovery)
- Agent-to-agent communication
- State management
- Complex workflows

🔴 **Workflow Tools** (execute_workflow)
- LangGraph integration
- Stateful execution
- Checkpoint management

---

## Recommended Approach

### Option A: **Incremental Migration** (Recommended)

**Timeline**: 8-12 weeks  
**Risk**: Low  
**Backwards Compatibility**: Full

1. **Week 1-2**: Set up main proxy, migrate admin server
2. **Week 3-4**: Migrate search + memory tools
3. **Week 5-6**: Migrate content/RAG tools
4. **Week 7-8**: Migrate generation tools
5. **Week 9-10**: Migrate collaboration tools
6. **Week 11-12**: Deprecate native tool loading, full cutover

### Option B: **Hybrid Approach** (Pragmatic)

**Timeline**: Ongoing  
**Risk**: Lowest  
**Backwards Compatibility**: Permanent

- Keep native tools for complex/tightly-coupled functionality
- Migrate only high-value tools (search, memory, generation)
- Use MCP for new tools and external integrations
- Best of both worlds: flexibility + simplicity

### Option C: **Big Bang Migration** (Not Recommended)

**Timeline**: 4-6 weeks  
**Risk**: High  
**Backwards Compatibility**: None

- Migrate all tools at once
- High coordination overhead
- Testing complexity
- Risk of breaking existing agents

---

## Conclusion

**Recommended Path**: **Option A (Incremental Migration)**

### Why This Makes Sense

1. ✅ **MCP is Designed for This** - FastMCP explicitly supports multi-server composition
2. ✅ **Clear Migration Path** - Start with admin, add servers incrementally
3. ✅ **Better Architecture** - Separation of concerns, security boundaries
4. ✅ **Future-Proof** - Easy to add external servers (Firecrawl, GitHub, etc.)
5. ✅ **Backwards Compatible** - Keep native tools during migration

### Effort vs. Value

| Component | Effort | Value | Priority |
|-----------|--------|-------|----------|
| Main Proxy Setup | Low | High | 1 |
| Search Server | Low | High | 2 |
| Memory Server | Low | Medium | 3 |
| Content Server | Medium | High | 4 |
| Generation Server | Medium | High | 5 |
| Collaboration Server | High | Medium | 6 |
| External Proxy | Low | High | 7 |

### Next Steps

1. ✅ Review and approve this architecture
2. ⏳ Create `mcp_server/main_proxy.py` (1 day)
3. ⏳ Migrate search server (2-3 days)
4. ⏳ Test with existing agents (1 day)
5. ⏳ Roll out incrementally per timeline

---

**Author**: AI Architecture Review  
**Last Updated**: 2025-11-14  
**Based On**: MCP Specification 2025-06-18, FastMCP 2.x, Current LaborForge Implementation

