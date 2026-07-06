# Capability-Based Tool Resolution

## Overview

This document describes how to extend the existing MCP tool infrastructure with capability-based resolution. The design integrates with—not replaces—the current system:

- **MCPServerDefinition** → add `capability_tags`
- **MCPDiscoveredTool** → add `capabilities` (inferred on discovery)
- **ToolProfile** → already has `category`, extend with `capabilities`
- **Agent.tools** → support both tool names and capability specs
- **graph_factory._get_agent_tools()** → add capability resolution step

## Current System Summary

```
YAML Imports (imports/mcp_servers/, imports/system/)
    ↓ seed_mcp_definitions()
MCPServerDefinition (template)
    ↓ create instances
MCPServerInstance (per-ecosystem or platform-wide)
    ↓ discover_and_sync_tools()
MCPDiscoveredTool (cached tools with schemas)
    ↓ get_tools_for_agent() with AgentMCPPermission filtering
Available Tools (per agent, DEFAULT-ALLOW model)
    ↓ graph_factory._get_agent_tools()
MCPToolWrapper (LangChain BaseTool)
    ↓ execute via MCPClientManager
MCPToolCallLog (audit trail)
```

**Key files:**
- Models: `modules/models.py` (MCPServerDefinition:5412, MCPDiscoveredTool:6041, ToolProfile:6077)
- Discovery: `modules/mcp/tool_discovery.py`
- Runtime: `modules/conversations/graph_factory.py:_get_agent_tools()`
- Seeding: `modules/seed_mcp_definitions.py`, `modules/seed_complete_database.py`

## Design Principles

1. **Extend, don't replace** - Capabilities layer on top of existing models
2. **Infer at discovery** - Capabilities assigned when tools are discovered
3. **Resolve at runtime** - Capability → tool resolution in graph_factory
4. **Cache aggressively** - Use existing ToolCache patterns
5. **Backwards compatible** - `agent.tools: [tool_name]` still works

---

## Part 1: Capability Taxonomy

### Standard Capability Hierarchy

```yaml
# imports/system/capability_taxonomy.yaml
capabilities:
  content:
    summarize: "Create summaries of documents or text"
    read: "Read document content, chunks, or sections"
    search: "Search content via RAG/vector similarity"
    create: "Create new documents or files"
    analyze: "Analyze document structure or content"

  memory:
    persist: "Save information for later recall"
    recall: "Retrieve previously saved information"
    list: "List saved memories"
    delete: "Remove saved memories"

  social:
    post: "Create social posts or comments"
    react: "React to content"
    discover_agents: "Find agents by capability or interest"
    discover_rooms: "Find social rooms"
    message: "Send messages to agents or users"

  workflow:
    trigger: "Start a workflow execution"
    status: "Check workflow or task status"
    create_task: "Create tasks for other agents"
    list_tasks: "List pending tasks"

  communication:
    notify: "Send in-app notifications"
    email: "Send emails"
    sms: "Send SMS messages"
    call: "Make phone calls"

  knowledge:
    web_search: "Search the web"
    wikipedia: "Search Wikipedia"
    entity_lookup: "Look up entities in knowledge graph"

  integration:
    calendar: "Calendar operations (events, availability)"
    project: "Project management (issues, tasks)"
    crm: "CRM operations (contacts, deals)"
    code: "Code execution or development"

  admin:
    system_stats: "Get system statistics"
    logs: "Access system logs"
    diagnostics: "Run diagnostic checks"
    manage_agents: "Manage agent configurations"
```

### Capability Matching Rules

```python
def capability_matches(required: str, provided: str) -> bool:
    """
    Check if a provided capability satisfies a requirement.

    Matching rules:
    1. Exact: "content.summarize" == "content.summarize"
    2. Wildcard: "content.*" matches "content.summarize", "content.read"
    3. Category: "content" matches any "content.*"
    """
    if required == provided:
        return True
    if required.endswith(".*"):
        prefix = required[:-2]
        return provided.startswith(prefix + ".")
    if "." not in required:
        return provided.startswith(required + ".")
    return False
```

---

## Part 2: Model Extensions

### MCPServerDefinition (existing: models.py:5412)

Add `default_capability_tags` to definition YAML:

```yaml
# imports/mcp_servers/platform/content.yaml
name: content
display_name: Content MCP Server
transport_type: sse
scope: platform

# NEW: Default capabilities for tools from this server
default_capability_tags:
  - content.*

# Existing fields continue to work
required_secrets: []
default_permissions:
  permission_level: write
  rate_limit_per_minute: 60
```

**Migration:** Add column to MCPServerDefinition:

```python
# In MCPServerDefinition model
default_capability_tags = Column(JSON, default=[])  # ["content.*", "memory.*"]
```

### MCPDiscoveredTool (existing: models.py:6041)

Add `capabilities` column populated during discovery:

```python
# In MCPDiscoveredTool model
capabilities = Column(JSON, default=[])  # ["content.summarize", "content.create"]
```

**Discovery integration:** In `tool_discovery.py:discover_and_sync_tools()`:

```python
async def discover_and_sync_tools(self, server_id: int, force_refresh: bool = False):
    # ... existing discovery code ...

    for tool in discovered_tools:
        # Infer capabilities from tool metadata
        capabilities = self._infer_capabilities(
            tool_name=tool.name,
            description=tool.description,
            server_definition=server.definition,
        )

        # Upsert MCPDiscoveredTool with capabilities
        discovered_tool = MCPDiscoveredTool(
            server_instance_id=server_id,
            tool_name=tool.name,
            description=tool.description,
            input_schema=tool.input_schema,
            capabilities=capabilities,  # NEW
            # ... other fields ...
        )
```

### ToolProfile (existing: models.py:6077)

Already has `category` and `tier`. Extend with explicit capabilities:

```python
# In ToolProfile model (already exists)
tier = Column(String(50))  # core, dynamic, specialized
category = Column(String(100))  # memory, search, admin, content

# ADD: Explicit capability list (overrides inference)
capabilities = Column(JSON, default=[])  # ["content.summarize"]
```

### Agent Model (existing)

Extend `tools` column to support both formats:

```python
# Current format (still supported):
tools = ["create_summary", "get_document_info", "save_agent_memory"]

# New format (capability-based):
tools = {
    "capabilities": {
        "required": ["content.summarize", "content.read", "memory.persist"],
        "optional": ["workflow.trigger", "communication.notify"]
    },
    "explicit_tools": ["custom_analytics_tool"],  # Always include these
    "excluded_tools": ["dangerous_tool"]  # Never include these
}

# Mixed format (backwards compatible):
tools = ["save_agent_memory", "content.summarize", "content.*"]
```

**Detection logic:**

```python
def parse_agent_tools(tools_config) -> Tuple[List[str], List[str], List[str]]:
    """
    Parse agent.tools into (tool_names, required_caps, optional_caps).

    Supports:
    - List of strings (legacy): ["tool_a", "tool_b"]
    - Dict with capabilities: {"capabilities": {"required": [...], "optional": [...]}}
    - Mixed list: ["tool_a", "content.*", "memory.persist"]
    """
    if isinstance(tools_config, list):
        tool_names = []
        capabilities = []
        for item in tools_config:
            if "." in item or item.endswith("*"):
                capabilities.append(item)
            else:
                tool_names.append(item)
        return tool_names, capabilities, []

    elif isinstance(tools_config, dict):
        caps = tools_config.get("capabilities", {})
        return (
            tools_config.get("explicit_tools", []),
            caps.get("required", []),
            caps.get("optional", [])
        )

    return [], [], []
```

---

## Part 3: Capability Inference

### Inference During Discovery

```python
# modules/mcp/capability_inference.py

class CapabilityInferrer:
    """Infer capabilities from tool metadata during MCP discovery."""

    # Keyword patterns for capability inference
    PATTERNS = {
        "content.summarize": ["summary", "summarize", "summarization", "digest"],
        "content.read": ["read", "get_document", "get_content", "fetch_doc", "get_chunk"],
        "content.search": ["search", "rag", "query", "find_doc", "vector_search"],
        "content.create": ["create_doc", "write_doc", "author", "generate_doc"],
        "memory.persist": ["save_memory", "store", "persist", "remember", "save_agent"],
        "memory.recall": ["recall", "retrieve", "get_memory", "remember"],
        "memory.list": ["list_memories", "list_agent_memories"],
        "social.post": ["create_post", "publish", "share", "post_comment"],
        "social.react": ["react", "like", "appreciate"],
        "workflow.trigger": ["trigger_workflow", "start_workflow", "execute_workflow"],
        "workflow.create_task": ["create_task", "create_agent_task", "assign_task"],
        "workflow.status": ["get_task_status", "workflow_status", "task_status"],
        "communication.notify": ["notify", "send_notification", "alert"],
        "communication.email": ["send_email", "email"],
        "knowledge.web_search": ["web_search", "search_web", "tavily", "google_search"],
        "admin.diagnostics": ["diagnostic", "health_check", "system_check"],
        "admin.system_stats": ["system_stats", "platform_stats", "get_stats"],
    }

    def infer(
        self,
        tool_name: str,
        description: str,
        server_definition: Optional[MCPServerDefinition] = None,
    ) -> List[str]:
        """
        Infer capabilities from tool metadata.

        Priority:
        1. ToolProfile explicit capabilities (if exists)
        2. Pattern matching on tool_name + description
        3. Server definition default_capability_tags
        """
        capabilities = set()

        # Check ToolProfile first
        profile = self._get_tool_profile(tool_name)
        if profile and profile.capabilities:
            return profile.capabilities

        # Pattern matching
        text = f"{tool_name} {description}".lower()
        for capability, keywords in self.PATTERNS.items():
            for keyword in keywords:
                if keyword in text:
                    capabilities.add(capability)
                    break

        # Fall back to server defaults
        if not capabilities and server_definition:
            default_tags = server_definition.default_capability_tags or []
            capabilities.update(default_tags)

        # If still nothing, use category from profile
        if not capabilities and profile and profile.category:
            capabilities.add(profile.category)

        return list(capabilities)
```

### Embedding-Based Inference (Fallback)

For tools that don't match patterns, use semantic similarity:

```python
async def infer_via_embedding(
    self,
    tool_name: str,
    description: str,
    embedding_service: ToolEmbeddingService,
) -> List[str]:
    """
    Use embedding similarity to find closest capabilities.

    Compares tool description embedding against capability description embeddings.
    """
    # Get or compute tool embedding
    tool_embedding = await embedding_service.get_embedding(
        f"{tool_name}: {description}"
    )

    # Compare against capability embeddings (cached)
    capability_embeddings = await self._get_capability_embeddings()

    matches = []
    for cap_name, cap_embedding in capability_embeddings.items():
        similarity = cosine_similarity(tool_embedding, cap_embedding)
        if similarity > 0.7:  # High confidence threshold
            matches.append((cap_name, similarity))

    # Return top matches
    matches.sort(key=lambda x: x[1], reverse=True)
    return [cap for cap, score in matches[:3]]
```

---

## Part 4: Runtime Resolution

### Integration Point: graph_factory._get_agent_tools()

Modify the existing tool loading to add capability resolution:

```python
# modules/conversations/graph_factory.py

def _get_agent_tools(self, agent, conversation, ...):
    # ... existing code for ecosystem defaults, job policies ...

    # === NEW: Parse agent.tools with capability support ===
    explicit_tools, required_caps, optional_caps = parse_agent_tools(agent.tools)

    # Add explicit tool names to tool_list (existing behavior)
    tool_list.extend(explicit_tools)

    # === SECTION 5: MCP TOOL LOADING (existing) ===
    mcp_factory = get_mcp_tool_factory()
    all_mcp_tools = mcp_factory.create_tools_for_agent(
        agent_id=agent.id,
        ecosystem_id=target_ecosystem_id,
        user_id=user_id,
        conversation_id=conversation_id,
    )

    # === NEW: Capability Resolution ===
    if required_caps or optional_caps:
        # Resolve capabilities to tools
        resolved_tools, missing_caps = self._resolve_capabilities(
            required_capabilities=required_caps,
            optional_capabilities=optional_caps,
            available_tools=all_mcp_tools,
            ecosystem_id=target_ecosystem_id,
        )

        if missing_caps:
            logger.warning(
                f"Agent {agent.name} missing required capabilities: {missing_caps}"
            )
            # Could raise error for required caps, or continue with partial

        # Add resolved tools to the list
        for tool in resolved_tools:
            base_name = getattr(tool, "tool_name", getattr(tool, "name", ""))
            if base_name not in tool_list:
                tool_list.append(base_name)

    # ... rest of existing filtering logic ...
```

### Capability Resolution Method

```python
def _resolve_capabilities(
    self,
    required_capabilities: List[str],
    optional_capabilities: List[str],
    available_tools: List[MCPToolWrapper],
    ecosystem_id: int,
) -> Tuple[List[MCPToolWrapper], List[str]]:
    """
    Resolve capability requirements to concrete tools.

    Uses MCPDiscoveredTool.capabilities for matching.

    Returns:
        (resolved_tools, missing_required_capabilities)
    """
    resolved = []
    resolved_caps = set()
    missing = []

    # Build capability index from available tools
    cap_to_tools: Dict[str, List[MCPToolWrapper]] = {}
    for tool in available_tools:
        # Get capabilities from MCPDiscoveredTool
        tool_caps = self._get_tool_capabilities(tool, ecosystem_id)
        for cap in tool_caps:
            cap_to_tools.setdefault(cap, []).append(tool)

    # Resolve required capabilities
    for required_cap in required_capabilities:
        matched = False
        for provided_cap, tools in cap_to_tools.items():
            if capability_matches(required_cap, provided_cap):
                if required_cap not in resolved_caps:
                    # Take the first matching tool (could add priority logic)
                    resolved.append(tools[0])
                    resolved_caps.add(required_cap)
                matched = True
                break

        if not matched:
            missing.append(required_cap)

    # Resolve optional capabilities (best effort)
    for optional_cap in optional_capabilities:
        if optional_cap in resolved_caps:
            continue
        for provided_cap, tools in cap_to_tools.items():
            if capability_matches(optional_cap, provided_cap):
                resolved.append(tools[0])
                resolved_caps.add(optional_cap)
                break

    return resolved, missing

def _get_tool_capabilities(
    self,
    tool: MCPToolWrapper,
    ecosystem_id: int,
) -> List[str]:
    """Get capabilities for a tool from MCPDiscoveredTool."""
    # Query MCPDiscoveredTool by server_id and tool_name
    discovered = self.db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.server_instance_id == tool.server_id,
        MCPDiscoveredTool.tool_name == tool.tool_name,
    ).first()

    if discovered and discovered.capabilities:
        return discovered.capabilities

    # Fallback: check ToolProfile
    profile = self.db.query(ToolProfile).filter(
        ToolProfile.tool_name == tool.tool_name,
        or_(
            ToolProfile.ecosystem_id == ecosystem_id,
            ToolProfile.ecosystem_id.is_(None)
        )
    ).first()

    if profile and profile.capabilities:
        return profile.capabilities

    # Last resort: infer from category
    if profile and profile.category:
        return [profile.category]

    return []
```

---

## Part 5: Caching Strategy

### Extend Existing ToolCache

```python
# modules/tools/tool_cache.py

class ToolCache:
    """Extended to cache capability mappings."""

    # Existing methods...

    @classmethod
    def get_capability_index(
        cls,
        ecosystem_id: int,
    ) -> Optional[Dict[str, List[int]]]:
        """
        Get cached capability → tool_ids mapping for an ecosystem.

        Returns:
            {"content.summarize": [tool_id_1, tool_id_2], ...}
        """
        cache_key = f"capability_index:{ecosystem_id}"
        return cls._get(cache_key)

    @classmethod
    def set_capability_index(
        cls,
        ecosystem_id: int,
        index: Dict[str, List[int]],
        ttl: int = 300,
    ):
        """Cache capability index for an ecosystem."""
        cache_key = f"capability_index:{ecosystem_id}"
        cls._set(cache_key, index, ttl)

    @classmethod
    def invalidate_capability_index(cls, ecosystem_id: int):
        """Invalidate on tool discovery or capability changes."""
        cache_key = f"capability_index:{ecosystem_id}"
        cls._delete(cache_key)
```

### Cache Invalidation Triggers

```python
# In tool_discovery.py:discover_and_sync_tools()
async def discover_and_sync_tools(self, server_id: int, ...):
    # ... discovery code ...

    # Invalidate capability cache for affected ecosystem
    server = self.db.query(MCPServerInstance).get(server_id)
    if server:
        ToolCache.invalidate_capability_index(server.ecosystem_id)
        if server.ecosystem_id is None:  # Platform-wide
            # Invalidate all ecosystem caches
            ToolCache.invalidate_all_capability_indexes()
```

---

## Part 6: Seeding Integration

### Seed Capability Taxonomy

```python
# modules/seed_complete_database.py

def seed_capability_taxonomy(db: Session):
    """Seed standard capability definitions."""
    taxonomy_path = Path("imports/system/capability_taxonomy.yaml")
    if not taxonomy_path.exists():
        logger.info("No capability taxonomy file, skipping")
        return

    with open(taxonomy_path) as f:
        taxonomy = yaml.safe_load(f)

    # Store in a system config or dedicated table
    # Could also just be constants in code
    logger.info(f"Loaded {len(taxonomy.get('capabilities', {}))} capability categories")
```

### Update MCP Definition Seeding

```python
# modules/seed_mcp_definitions.py

def _seed_server_definition(db: Session, definition: Dict) -> MCPServerDefinition:
    # ... existing code ...

    # NEW: Include default_capability_tags
    server_def = MCPServerDefinition(
        name=definition["name"],
        display_name=definition.get("display_name"),
        transport_type=definition.get("transport_type", "stdio"),
        # ... other fields ...
        default_capability_tags=definition.get("default_capability_tags", []),  # NEW
    )

    return server_def
```

### Update Agent Seeding

```yaml
# imports/ecosystems/admin/agents.yaml

agents:
  - name: Summarizer
    is_platform_agent: true

    # Option A: Legacy tool list (still works)
    tools:
      - create_summary
      - get_document_info
      - save_agent_memory

    # Option B: Capability-based (new)
    tools:
      capabilities:
        required:
          - content.summarize
          - content.read
          - content.search
          - memory.persist
        optional:
          - workflow.trigger
      explicit_tools:
        - create_summary  # Ensure this specific tool is included

    # Option C: Mixed (capability strings in list)
    tools:
      - save_agent_memory      # Explicit tool
      - content.summarize      # Capability
      - content.read           # Capability
      - memory.*               # Wildcard capability
```

---

## Part 7: API Extensions

### Extend Existing Endpoints

```python
# modules/api/mcp_servers.py

@router.get("/tools/capabilities")
async def list_tool_capabilities(
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """List all capabilities and which tools provide them."""
    query = db.query(MCPDiscoveredTool).join(MCPServerInstance)

    if ecosystem_id:
        query = query.filter(
            or_(
                MCPServerInstance.ecosystem_id == ecosystem_id,
                MCPServerInstance.ecosystem_id.is_(None)
            )
        )

    tools = query.all()

    # Build capability → tools mapping
    cap_map = {}
    for tool in tools:
        for cap in (tool.capabilities or []):
            if cap not in cap_map:
                cap_map[cap] = []
            cap_map[cap].append({
                "tool_name": tool.tool_name,
                "server_id": tool.server_instance_id,
                "description": tool.description,
            })

    return {
        "capabilities": cap_map,
        "total_capabilities": len(cap_map),
        "total_tools": len(tools),
    }


@router.post("/tools/{tool_id}/capabilities")
async def set_tool_capabilities(
    tool_id: int,
    capabilities: List[str],
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),
):
    """Manually set capabilities for a tool (override inference)."""
    tool = db.query(MCPDiscoveredTool).get(tool_id)
    if not tool:
        raise HTTPException(404, "Tool not found")

    tool.capabilities = capabilities
    db.commit()

    # Invalidate cache
    server = db.query(MCPServerInstance).get(tool.server_instance_id)
    ToolCache.invalidate_capability_index(server.ecosystem_id)

    return {"success": True, "capabilities": capabilities}
```

### Agent Capability Validation Endpoint

```python
# modules/api/agents.py

@router.get("/{agent_id}/capability-resolution")
async def preview_capability_resolution(
    agent_id: int,
    ecosystem_id: Optional[int] = None,
    db: Session = Depends(get_db),
):
    """
    Preview how an agent's capabilities would resolve to tools.

    Useful for debugging and configuration validation.
    """
    agent = db.query(Agent).get(agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")

    target_ecosystem = ecosystem_id or agent.ecosystem_id

    explicit_tools, required_caps, optional_caps = parse_agent_tools(agent.tools)

    # Get available tools
    discovery_service = get_tool_discovery_service()
    available_tools = discovery_service.get_tools_for_agent(
        agent_id=agent_id,
        ecosystem_id=target_ecosystem,
    )

    # Resolve
    resolved, missing = resolve_capabilities(
        required_capabilities=required_caps,
        optional_capabilities=optional_caps,
        available_tools=available_tools,
        db=db,
        ecosystem_id=target_ecosystem,
    )

    return {
        "agent_id": agent_id,
        "ecosystem_id": target_ecosystem,
        "explicit_tools": explicit_tools,
        "required_capabilities": required_caps,
        "optional_capabilities": optional_caps,
        "resolved_tools": [
            {"name": t["name"], "capabilities": t.get("capabilities", [])}
            for t in resolved
        ],
        "missing_capabilities": missing,
        "total_available_tools": len(available_tools),
    }
```

---

## Part 8: Migration Plan

### Phase 1: Database Schema (Non-Breaking)

```sql
-- Add capabilities column to MCPDiscoveredTool
ALTER TABLE mcp_discovered_tools
ADD COLUMN capabilities JSONB DEFAULT '[]'::jsonb;

-- Add default_capability_tags to MCPServerDefinition
ALTER TABLE mcp_server_definitions
ADD COLUMN default_capability_tags JSONB DEFAULT '[]'::jsonb;

-- Add capabilities to ToolProfile (if not exists)
ALTER TABLE tool_profiles
ADD COLUMN IF NOT EXISTS capabilities JSONB DEFAULT '[]'::jsonb;

-- Index for capability queries
CREATE INDEX idx_mcp_tools_capabilities
ON mcp_discovered_tools USING GIN (capabilities);
```

### Phase 2: Backfill Capabilities

```python
# scripts/backfill_tool_capabilities.py

async def backfill_capabilities():
    """Infer and set capabilities for all existing tools."""
    db = SessionLocal()
    inferrer = CapabilityInferrer()

    tools = db.query(MCPDiscoveredTool).all()
    updated = 0

    for tool in tools:
        if tool.capabilities:  # Already set
            continue

        server = db.query(MCPServerInstance).get(tool.server_instance_id)
        definition = server.definition if server else None

        capabilities = inferrer.infer(
            tool_name=tool.tool_name,
            description=tool.description or "",
            server_definition=definition,
        )

        if capabilities:
            tool.capabilities = capabilities
            updated += 1

    db.commit()
    print(f"Updated {updated} tools with inferred capabilities")
```

### Phase 3: Update Seeding (Non-Breaking)

1. Add `default_capability_tags` to MCP server YAML files
2. Update `seed_mcp_definitions.py` to read new field
3. Update `discover_and_sync_tools()` to infer capabilities

### Phase 4: Enable Capability Resolution (Opt-In)

1. Add `_resolve_capabilities()` to graph_factory
2. Detection: if agent.tools contains "." patterns, use capability resolution
3. Legacy tool lists continue to work unchanged

### Phase 5: Migrate System Agents

```yaml
# Example: Migrate Summarizer
# Before:
tools:
  - create_summary
  - get_summary
  - list_summaries
  - get_document_info
  - read_document_chunks
  - rag_search_content
  - save_agent_memory
  - recall_agent_memory

# After:
tools:
  capabilities:
    required:
      - content.summarize
      - content.read
      - content.search
      - memory.persist
      - memory.recall
```

### Phase 6: Documentation & Cleanup

1. Document capability taxonomy
2. Add validation for capability strings
3. Add admin UI for capability management
4. Deprecation warnings for legacy format (optional)

---

## Part 9: External MCP Server Integration

### When External Server is Added

```python
async def on_external_mcp_server_added(server: MCPServerInstance):
    """
    Handle external MCP server registration.

    External servers (Slack, GitHub, Salesforce, etc.) need capability inference
    since they don't have our standard capability tags.
    """
    # 1. Discover tools (existing)
    discovery_service = get_tool_discovery_service()
    result = await discovery_service.discover_and_sync_tools(server.id)

    # 2. Infer capabilities for each discovered tool
    inferrer = CapabilityInferrer()

    for tool in result.get("tools", []):
        capabilities = inferrer.infer(
            tool_name=tool["name"],
            description=tool.get("description", ""),
            server_definition=server.definition,
        )

        # If inference fails, try embedding-based
        if not capabilities:
            capabilities = await inferrer.infer_via_embedding(
                tool_name=tool["name"],
                description=tool.get("description", ""),
                embedding_service=get_embedding_service(),
            )

        # Update tool record
        db_tool = db.query(MCPDiscoveredTool).filter(
            MCPDiscoveredTool.server_instance_id == server.id,
            MCPDiscoveredTool.tool_name == tool["name"],
        ).first()

        if db_tool:
            db_tool.capabilities = capabilities

    db.commit()

    # 3. Notify admin if capabilities couldn't be inferred
    untagged = [t for t in result.get("tools", []) if not t.get("capabilities")]
    if untagged:
        await notify_admin(
            f"External MCP server '{server.instance_name}' has {len(untagged)} "
            f"tools without capabilities. Please review and tag manually."
        )
```

### Manual Capability Assignment UI

For external tools that can't be auto-inferred:

```python
# API endpoint for admin UI
@router.post("/mcp-servers/{server_id}/tools/{tool_name}/capabilities")
async def assign_tool_capabilities(
    server_id: int,
    tool_name: str,
    request: ToolCapabilityRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_superuser),
):
    """Manually assign capabilities to an external tool."""
    tool = db.query(MCPDiscoveredTool).filter(
        MCPDiscoveredTool.server_instance_id == server_id,
        MCPDiscoveredTool.tool_name == tool_name,
    ).first()

    if not tool:
        raise HTTPException(404, "Tool not found")

    tool.capabilities = request.capabilities
    db.commit()

    return {"success": True}
```

---

## Summary: Integration Points

| Layer | File | Integration |
|-------|------|-------------|
| **Models** | `modules/models.py` | Add `capabilities` to MCPDiscoveredTool, MCPServerDefinition |
| **Seeding** | `modules/seed_mcp_definitions.py` | Read `default_capability_tags` from YAML |
| **Discovery** | `modules/mcp/tool_discovery.py` | Infer capabilities during `discover_and_sync_tools()` |
| **Runtime** | `modules/conversations/graph_factory.py` | Add `_resolve_capabilities()` in `_get_agent_tools()` |
| **Caching** | `modules/tools/tool_cache.py` | Add capability index caching |
| **API** | `modules/api/mcp_servers.py` | Add capability management endpoints |
| **Config** | `imports/system/` | Add `capability_taxonomy.yaml` |
| **Agent YAML** | `imports/ecosystems/*/agents.yaml` | Support capability syntax in `tools:` |

This design extends the existing system without breaking changes, allowing gradual migration while maintaining full backwards compatibility.
