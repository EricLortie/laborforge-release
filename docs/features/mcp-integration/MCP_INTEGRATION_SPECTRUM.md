# MCP Integration Spectrum & Differentiation Properties

## Overview

MCP servers in LaborForge exist on a **spectrum** of integration depth, from simple agent-callable tools to foundational system capabilities that change the UI. This document defines properties to differentiate these use cases.

---

## The Integration Spectrum

```
Low Integration                                    High Integration
────────────────────────────────────────────────────────────────────────
│                  │                    │                              │
Agent Tools     System Agent     UI-Enabling            Deep System
(GitHub)         Tools           Capabilities          Integration
              (mcp-admin)         (HeyGen)           (Future: Auth)
│                  │                    │                              │
Text results    Platform-wide    Changes UI if       Core app
in chat         for admin        ecosystem           infrastructure
                agents           configured
```

---

## Current Schema (MCPServerDefinition)

```python
class MCPServerDefinition(Base):
    id = Column(Integer, primary_key=True)
    name = Column(String(100), unique=True)  # e.g., 'heygen', 'github'
    display_name = Column(String(200))
    description = Column(Text)
    docker_image = Column(String(500), nullable=True)
    transport_type = Column(String(20), default='sse')  # 'stdio', 'sse', 'http'
    
    # Existing scope field
    scope = Column(String(20), default='ecosystem')  # 'platform', 'ecosystem', 'agent'
    
    # Existing flags
    is_official = Column(Boolean, default=False)  # From official MCP catalog
    is_internal = Column(Boolean, default=False)  # Built by LaborForge
    
    # Config
    required_secrets = Column(JSON, default=[])
    config_schema = Column(JSON, default={})
    default_permissions = Column(JSON, default={})
```

---

## Integration Level Examples

### Level 1: **Agent-Callable Tools** (Standard MCP)
```yaml
Example: GitHub MCP Server
- Agent calls tool during chat
- Result appears as text
- No UI changes
- Agent-level association
```

**Characteristics**:
- Added via Settings > MCP Servers
- Associated with specific agents
- Tools appear in agent's tool list
- Results: text/JSON in chat
- No ecosystem-level configuration needed
- No UI changes when configured

**Existing Properties**:
- `scope: "agent"` or `"ecosystem"`
- `is_official: true`
- `is_internal: false`

---

### Level 2: **System Agent Tools** (Platform-Wide Admin)
```yaml
Example: mcp-admin-platform
- Platform-wide server
- Used by system agents (Admin Agent)
- Admin/management capabilities
- No user-facing UI
```

**Characteristics**:
- Platform-wide (`ecosystem_id: NULL`)
- Associated with specific system agents
- Admin/management tools
- Not visible to regular users
- Internal infrastructure

**Existing Properties**:
- `scope: "platform"`
- `is_internal: true`
- `ecosystem_id: NULL` (on MCPServerInstance)

**Current Seeding**:
```python
# modules/seed_complete_database.py
admin_instance = MCPServerInstance(
    definition_id=admin_def.id,
    ecosystem_id=None,  # Platform-wide
    instance_name='mcp-admin-platform',
    enabled=True
)

# Grant admin agent access
permission = AgentMCPPermission(
    agent_id=admin_agent.id,
    mcp_instance_id=admin_instance.id,
    allowed_tools=None,  # All tools
    permission_level='admin'
)
```

---

### Level 3: **UI-Enabling Capabilities** (Ecosystem-Conditional)
```yaml
Example: HeyGen Video Generation
- Ecosystem-level configuration (API key)
- If configured, UI features appear
- Changes what users see in chat
- Requires custom UI components
- Cost tracking important
```

**Characteristics**:
- Configured at ecosystem level (API key in secrets)
- **If configured → enables UI features**
- **If not configured → features hidden**
- Requires custom frontend components
- Video player, audio player, image gallery
- Cost tracking/dashboards
- Default avatar/voice selection
- Library UI (past generations)

**What's Different**:
- This is **conditional UI** based on configuration
- Not just "agent can call a tool"
- Changes user experience for entire ecosystem

**Example Flow**:
```
Admin configures HeyGen at ecosystem level
  ↓
Ecosystem.settings["heygen_configured"] = true
  ↓
Frontend detects configuration
  ↓
Video generation button appears in chat UI
  ↓
User clicks → agent generates → video player displays
  ↓
Cost tracking dashboard shows usage
```

---

### Level 4: **Deep System Integration** (Future)
```yaml
Example: Auth Provider MCP (hypothetical)
- Changes core app behavior
- Authentication/authorization
- Database schema changes
- Deeply embedded throughout app
```

**Characteristics**:
- Core infrastructure dependency
- Architectural impact
- Multiple database tables
- Used throughout frontend/backend
- Not "optional" - foundational

---

## Proposed New Properties

### Option A: Add `integration_level` Field

```python
class MCPServerDefinition(Base):
    # ... existing fields ...
    
    integration_level = Column(String(20), default='tool')
    # Values:
    # - 'tool': Standard agent-callable tool (GitHub, databases)
    # - 'platform': Platform-wide system tools (mcp-admin)
    # - 'capability': Ecosystem-conditional UI capability (HeyGen, voice)
    # - 'infrastructure': Core system dependency (future: auth, storage)
```

**Usage**:
```yaml
# GitHub MCP
integration_level: tool
scope: agent

# mcp-admin-platform
integration_level: platform  
scope: platform

# HeyGen
integration_level: capability
scope: ecosystem
```

---

### Option B: Add `ui_integration` JSON Field

```python
class MCPServerDefinition(Base):
    # ... existing fields ...
    
    ui_integration = Column(JSON, nullable=True)
    # Structure:
    # {
    #   "enabled": true,
    #   "components": ["video_player", "cost_dashboard"],
    #   "conditional": true,  # Only show UI if ecosystem configured
    #   "settings_section": "video_generation"
    # }
```

**Usage**:
```yaml
# GitHub MCP (no UI integration)
ui_integration: null

# HeyGen
ui_integration:
  enabled: true
  conditional: true
  components:
    - video_player
    - cost_dashboard  
    - avatar_library
  settings_section: "video_generation"
  requires_ecosystem_config: true
```

---

### Option C: Add `capability_metadata` JSON Field

```python
class MCPServerDefinition(Base):
    # ... existing fields ...
    
    capability_metadata = Column(JSON, nullable=True)
    # Structure:
    # {
    #   "type": "video_generation" | "audio_synthesis" | "tool" | "admin",
    #   "ui_conditional": true,  # Show UI only if configured
    #   "requires_ecosystem_secrets": ["HEYGEN_API_KEY"],
    #   "enables_features": ["chat_video", "agent_video_messages"],
    #   "cost_tracking": true,
    #   "library_ui": true  # Has browseable asset library
    # }
```

**Usage**:
```yaml
# GitHub MCP
capability_metadata:
  type: tool
  ui_conditional: false

# HeyGen
capability_metadata:
  type: video_generation
  ui_conditional: true
  requires_ecosystem_secrets: [HEYGEN_API_KEY]
  enables_features: [chat_video, agent_video_messages]
  cost_tracking: true
  library_ui: true

# mcp-admin
capability_metadata:
  type: admin
  platform_scope: true
```

---

## Recommended Approach: **Option C (capability_metadata)**

### Why?
1. **Flexible** - JSON field allows evolution without schema changes
2. **Descriptive** - Clearly indicates integration requirements
3. **UI-Aware** - Frontend can detect what UI to show
4. **Backwards Compatible** - Existing servers get `null`, work as before

### How It Works

#### 1. Database Schema Addition

```python
# In MCPServerDefinition
capability_metadata = Column(JSON, nullable=True, default=None)
```

#### 2. YAML Configuration

```yaml
# imports/system/mcp_server_definitions.yaml
mcp_servers:
  heygen:
    display_name: "HeyGen Video Generation"
    description: "AI avatar video generation"
    transport_type: "streamable-http"
    scope: "ecosystem"
    is_official: true
    is_internal: false
    required_secrets: [HEYGEN_API_KEY]
    
    # NEW: Capability metadata
    capability_metadata:
      type: "video_generation"
      ui_conditional: true  # Show UI only if ecosystem has API key
      requires_ecosystem_secrets: [HEYGEN_API_KEY]
      enables_features:
        - chat_video_button
        - agent_video_messages
        - video_player_component
      ui_components:
        - name: "video_player"
          location: "chat_message"
          required: true
        - name: "cost_dashboard"
          location: "settings_video"
          required: false
        - name: "avatar_library"
          location: "settings_video"
          required: false
      cost_tracking:
        enabled: true
        unit: "video"
        estimated_cost_per_unit: 0.50
      library_ui:
        enabled: true
        asset_types: ["video", "avatar", "voice"]

  github:
    display_name: "GitHub Integration"
    description: "Access GitHub repos, issues, PRs"
    transport_type: "http"
    scope: "agent"
    is_official: true
    is_internal: false
    required_secrets: [GITHUB_TOKEN]
    
    # No special UI integration
    capability_metadata:
      type: "tool"
      ui_conditional: false

  mcp-admin:
    display_name: "Platform Admin Tools"
    description: "System administration tools"
    transport_type: "sse"
    scope: "platform"
    is_official: false
    is_internal: true
    required_secrets: []
    
    capability_metadata:
      type: "admin"
      platform_scope: true
      restricted_to_system_agents: true
```

#### 3. Frontend Detection Logic

```typescript
// frontend/src/hooks/useEcosystemCapabilities.ts
export function useEcosystemCapabilities() {
  const { ecosystemId } = useEcosystem();
  
  // Fetch MCP servers configured for this ecosystem
  const { data: mcpServers } = useQuery({
    queryKey: ['mcp-servers', ecosystemId],
    queryFn: () => fetchMCPServers(ecosystemId)
  });
  
  // Check if HeyGen is configured
  const heygenServer = mcpServers?.find(s => 
    s.definition_name === 'heygen' && 
    s.enabled && 
    s.secrets?.api_key  // Has API key configured
  );
  
  const capabilities = {
    videoGeneration: !!heygenServer,
    voiceSynthesis: false,  // Check other providers
    imageGeneration: false
  };
  
  return capabilities;
}

// Usage in Chat UI
function ChatInput() {
  const { videoGeneration } = useEcosystemCapabilities();
  
  return (
    <Box>
      <TextField {...} />
      
      {/* Only show if HeyGen configured */}
      {videoGeneration && (
        <IconButton onClick={handleVideoRequest}>
          <VideoIcon />
        </IconButton>
      )}
    </Box>
  );
}
```

#### 4. Settings UI Detection

```typescript
// frontend/src/pages/SettingsPage.tsx
function SettingsPage() {
  const { mcpServers } = useMCPServers();
  
  // Find servers with UI integration
  const uiEnabledServers = mcpServers.filter(server => 
    server.definition.capability_metadata?.ui_conditional
  );
  
  return (
    <Box>
      {/* Standard tabs */}
      <Tab label="User Profile" />
      <Tab label="Ecosystem Settings" />
      <Tab label="Providers" />
      <Tab label="MCP Servers" />
      
      {/* Dynamically add tabs for UI-integrated capabilities */}
      {uiEnabledServers.map(server => (
        <Tab 
          key={server.id} 
          label={server.definition.capability_metadata.settings_section || server.display_name}
        />
      ))}
    </Box>
  );
}
```

---

## Detection Algorithm

```python
# Backend: Determine integration level
def get_integration_level(mcp_server_definition):
    metadata = mcp_server_definition.capability_metadata
    
    if not metadata:
        return "tool"  # Default: standard tool
    
    capability_type = metadata.get("type", "tool")
    
    if capability_type == "admin":
        return "platform"
    elif metadata.get("ui_conditional") or metadata.get("enables_features"):
        return "capability"
    elif capability_type in ["video_generation", "audio_synthesis", "image_generation"]:
        return "capability"
    else:
        return "tool"

# Frontend: Check if capability is available
def is_capability_available(ecosystem_id, capability_name):
    # Get MCP server instance for this ecosystem
    server_instance = get_mcp_server_instance(ecosystem_id, capability_name)
    
    if not server_instance or not server_instance.enabled:
        return False
    
    # Check if required secrets are configured
    required_secrets = server_instance.definition.required_secrets
    if required_secrets:
        for secret_key in required_secrets:
            if not server_instance.secrets.get(secret_key):
                return False  # Missing required API key
    
    # Check capability metadata
    metadata = server_instance.definition.capability_metadata
    if metadata and metadata.get("ui_conditional"):
        # Requires ecosystem-level configuration
        return bool(server_instance.secrets)
    
    return True  # Available!
```

---

## Migration Strategy

### Phase 1: Add Field (No Breaking Changes)
```sql
ALTER TABLE mcp_server_definitions 
ADD COLUMN capability_metadata JSON DEFAULT NULL;
```

### Phase 2: Seed Existing Servers
```python
# Update mcp-admin
admin_def = db.query(MCPServerDefinition).filter_by(name='mcp-admin').first()
admin_def.capability_metadata = {
    "type": "admin",
    "platform_scope": True,
    "restricted_to_system_agents": True
}

# Future servers get it from YAML
```

### Phase 3: Frontend Detection
- Add `useEcosystemCapabilities()` hook
- Conditional UI rendering
- Dynamic settings tabs

---

## Comparison Table

| Server | Type | Scope | UI Integration | Ecosystem Config | Integration Level |
|--------|------|-------|----------------|------------------|-------------------|
| **GitHub** | tool | agent | None | Optional | Level 1: Tool |
| **Database** | tool | agent | None | Optional | Level 1: Tool |
| **mcp-admin** | admin | platform | None | N/A | Level 2: Platform |
| **HeyGen** | capability | ecosystem | Video player | Required | Level 3: Capability |
| **Voice** | capability | ecosystem | Audio player | Required | Level 3: Capability |
| **Auth** (future) | infrastructure | platform | Deep | Required | Level 4: Infrastructure |

---

## Key Insight: Conditional UI

The defining characteristic of **Level 3 (UI-Enabling Capabilities)** is:

```
IF ecosystem_configured(heygen_api_key):
    THEN show_ui_features(video_button, video_player, cost_dashboard)
ELSE:
    hide_ui_features()
```

This is **different** from Level 1 (agent tools) where the UI doesn't change based on configuration.

**GitHub MCP**: UI is always the same (text in chat)  
**HeyGen MCP**: UI changes (video player appears) when ecosystem configures it

---

## Implementation Checklist

- [ ] Add `capability_metadata` column to `MCPServerDefinition`
- [ ] Create migration script
- [ ] Update YAML schema for new field
- [ ] Seed HeyGen with capability_metadata
- [ ] Create `useEcosystemCapabilities()` hook
- [ ] Implement conditional UI rendering in chat
- [ ] Add dynamic settings tabs
- [ ] Document integration levels
- [ ] Update API to return capability_metadata
- [ ] Create admin UI for viewing/editing metadata

---

## Conclusion

The `capability_metadata` JSON field provides a flexible way to differentiate MCP server integration levels without breaking changes. It enables:

1. **Standard tools** continue working as-is (`capability_metadata: null`)
2. **Platform tools** are marked appropriately (`type: "admin"`)
3. **UI-enabling capabilities** declare their UI requirements (`ui_conditional: true`)
4. **Frontend** can dynamically adapt based on ecosystem configuration
5. **Future capabilities** can be added without schema changes

This solves the spectrum problem: from simple agent tools → platform admin → UI-enabling capabilities → deep system integration.

**Next step**: Implement `capability_metadata` field and update HeyGen definition to include UI integration requirements.

