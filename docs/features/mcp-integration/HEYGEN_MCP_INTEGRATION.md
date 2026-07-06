# HeyGen MCP Server Integration

## Overview

This document maps out the integration of HeyGen's official MCP server into LaborForge's existing MCP infrastructure. The integration leverages the app's existing MCP client architecture to provide video generation capabilities to agents through dynamic tool discovery.

---

## What Exists in the App

### 1. MCP Infrastructure (Fully Built)

#### Database Models
- **`MCPServerDefinition`**: Templates/types of MCP servers (e.g., HeyGen, GitHub, PostgreSQL)
- **`MCPServerInstance`**: Running instances of MCP servers (per-ecosystem or platform-wide)
- **`AgentMCPPermission`**: Fine-grained agent access to specific MCP server instances
- **`MCPDiscoveredTool`**: Cached tool metadata from MCP servers
- **`MCPToolCallLog`**: Audit log of all MCP tool calls

#### Backend Services
- **`MCPClientManager`** (`modules/mcp/client_manager.py`):
  - Connection pooling and session management
  - Health checks and automatic reconnection
  - Support for stdio, HTTP, SSE transports
  - Methods: `get_connection()`, `discover_tools()`, `call_tool()`

- **`MCPToolDiscoveryService`** (`modules/mcp/tool_discovery.py`):
  - Automatic tool discovery from MCP servers
  - Database synchronization
  - Agent-level tool filtering
  - Methods: `discover_and_sync_tools()`, `get_tools_for_agent()`

#### API Endpoints (`modules/api/mcp_servers.py`)
- **`GET /mcp-servers/definitions`**: List available MCP server templates
- **`POST /mcp-servers/`**: Create new MCP server instance
- **`GET /mcp-servers/{id}`**: Get instance details
- **`PUT /mcp-servers/{id}`**: Update instance configuration
- **`POST /mcp-servers/{id}/sync`**: Trigger tool discovery
- **`GET /mcp-servers/{id}/tools`**: List discovered tools
- **`GET /mcp-servers/agent/{id}/available-tools`**: Get agent's MCP tools
- **`POST /mcp-servers/agent/{id}/servers`**: Associate agent with MCP server
- **`DELETE /mcp-servers/agent/{id}/servers/{server_id}`**: Remove association

#### Tool Integration
- **`LaborForgeToolAdapter`** (`modules/tools/langchain_adapter.py`):
  - Line 216-239: `_load_mcp_tool()` method already checks for MCP tools
  - Automatically includes MCP tools in agent tool lists
  - Seamless integration with LangChain agent framework

#### Existing MCP Servers
- **Admin Tools**: System management MCP server (already implemented)
- Pattern: MCP tools are discovered, stored in DB, and made available to agents

---

## HeyGen MCP Server Details

### Official Package
- **NPM Package**: `@heygen-com/heygen-mcp`
- **Install Command**: `npx -y @heygen-com/heygen-mcp`
- **Transport**: HTTP (streamable-http)
- **Authentication**: API key via `HEYGEN_API_KEY` environment variable

### Available Tools (Per HeyGen Documentation)
1. **`list_avatars`**
   - Description: Get available HeyGen avatars
   - Input: None
   - Output: List of avatar objects with IDs and metadata

2. **`list_voices`**
   - Description: Get available HeyGen voices
   - Input: None
   - Output: List of voice objects with IDs and metadata

3. **`create_video`**
   - Description: Generate avatar video with text and voice
   - Input: `{ avatar_id, voice_id, text, title? }`
   - Output: Video generation job ID

4. **`check_credits`**
   - Description: Check remaining API credits
   - Input: None
   - Output: Credit balance information

5. **`get_video_status`**
   - Description: Check status of video generation job
   - Input: `{ video_id }`
   - Output: Job status and video URL (when complete)

---

## Integration Architecture

### Phase 1: MCP Server Definition (Database Seed)

#### File: `imports/system/mcp_server_definitions.yaml`
```yaml
mcp_servers:
  heygen:
    display_name: "HeyGen Video Generation"
    description: "Official HeyGen MCP server for AI avatar video generation"
    transport_type: "streamable-http"
    scope: "platform"  # Available to all ecosystems
    is_official: true
    is_internal: false
    required_secrets:
      - HEYGEN_API_KEY
    config_schema:
      type: "object"
      properties:
        api_key:
          type: "string"
          description: "HeyGen API key"
        region:
          type: "string"
          enum: ["us", "eu", "asia"]
          default: "us"
    default_permissions:
      permission_level: "read"
      rate_limit_per_minute: 10
```

#### Seeding Script: `modules/seed_mcp_definitions.py`
```python
def seed_mcp_definitions(db: Session):
    """Seed MCP server definitions from YAML."""
    definitions_file = Path("imports/system/mcp_server_definitions.yaml")
    
    if not definitions_file.exists():
        logger.warning("MCP definitions file not found")
        return
    
    with open(definitions_file) as f:
        data = yaml.safe_load(f)
    
    for server_key, config in data.get("mcp_servers", {}).items():
        existing = db.query(MCPServerDefinition).filter(
            MCPServerDefinition.name == server_key
        ).first()
        
        if not existing:
            definition = MCPServerDefinition(
                name=server_key,
                display_name=config["display_name"],
                description=config["description"],
                transport_type=config["transport_type"],
                scope=config["scope"],
                is_official=config["is_official"],
                is_internal=config["is_internal"],
                required_secrets=config.get("required_secrets", []),
                config_schema=config.get("config_schema", {}),
                default_permissions=config.get("default_permissions", {})
            )
            db.add(definition)
            logger.info(f"Added MCP definition: {config['display_name']}")
    
    db.commit()
```

### Phase 2: Platform-Wide Instance Creation

#### Admin UI Flow (Settings > Integrations > MCP Servers)
1. User navigates to MCP Servers page
2. Clicks "Add MCP Server"
3. Selects "HeyGen Video Generation" from definitions
4. Provides:
   - Instance name: "HeyGen Platform"
   - API Key (stored encrypted in `secrets` JSON)
   - Region: "us"
   - Connection config:
     ```json
     {
       "transport": "streamable-http",
       "command": "npx",
       "args": ["-y", "@heygen-com/heygen-mcp"],
       "env": {
         "HEYGEN_API_KEY": "${api_key}"
       }
     }
     ```
5. System creates `MCPServerInstance` with:
   - `ecosystem_id`: NULL (platform-wide)
   - `status`: "pending"
   - `enabled`: true

#### Automatic Tool Discovery
Upon instance creation:
1. API triggers `POST /mcp-servers/{id}/sync`
2. `MCPToolDiscoveryService.discover_and_sync_tools()` runs:
   - Connects to HeyGen MCP server via `MCPClientManager`
   - Calls `session.list_tools()`
   - Stores 5 tools in `mcp_discovered_tools` table:
     - `list_avatars`, `list_voices`, `create_video`, `check_credits`, `get_video_status`
   - Updates `MCPServerInstance.last_tool_sync`
3. Tools are now discoverable by agents

### Phase 3: Agent Association

#### Agent Configuration UI Flow (Agent Edit > MCP Servers Tab)
1. User edits an agent
2. Navigates to "MCP Servers" tab
3. Sees list of available MCP servers (including HeyGen Platform)
4. Clicks "Add MCP Server" on HeyGen Platform
5. Configures:
   - **Allowed Tools**: `["create_video", "get_video_status"]` (or NULL for all)
   - **Denied Tools**: `[]`
   - **Permission Level**: `"write"`
   - **Rate Limit**: `10` calls/minute
6. System creates `AgentMCPPermission` record

#### Result:
- Agent now has access to HeyGen video generation tools
- Tools appear in agent's tool list automatically
- Agent can call tools during conversations

### Phase 4: Runtime Tool Execution

#### Agent Decision-Making
```python
# In UnifiedAgent._get_available_tools()
def _get_available_tools(self):
    """Get tools from tool registry + MCP tools"""
    
    # Get native tools
    tools = self.tool_adapter.create_langchain_tools(self.tool_ids)
    
    # Get MCP tools (automatically included via LaborForgeToolAdapter)
    # Line 27-31 in langchain_adapter.py already checks for MCP tools
    # via _load_mcp_tool() method
    
    return tools
```

#### Tool Execution Flow
1. Agent decides to create video: "I'll create a video with text: 'Hello'"
2. Agent calls tool: `mcp_{server_id}_create_video`
3. `LaborForgeToolAdapter._load_mcp_tool()` recognizes MCP tool
4. Delegates to `MCPToolExecutor.execute_tool()`:
   ```python
   result = await client_manager.call_tool(
       server_id=server_id,
       tool_name="create_video",
       arguments={
           "avatar_id": "default_avatar",
           "voice_id": "default_voice",
           "text": "Hello"
       }
   )
   ```
5. `MCPClientManager` handles connection, execution, result parsing
6. Result returned to agent: `{ "video_id": "abc123" }`
7. Agent can then check status: `get_video_status({"video_id": "abc123"})`

### Phase 5: UI Dynamicity

#### MCP Server Management UI (Settings > Integrations > MCP Servers)
**Existing Components to Leverage:**
- Server list with status indicators
- Instance creation form
- Tool discovery sync button
- Health check status

**Required: HeyGen-Specific UI Extensions:**
1. **API Key Input**: Secure text field (similar to other provider configs)
2. **Region Selector**: Dropdown for US/EU/Asia
3. **Credit Balance Display**: Show `check_credits` result on instance card
4. **Test Connection Button**: Validates API key by calling `list_avatars`

#### Agent MCP Association UI (Agent Edit > MCP Servers Tab)
**Existing Components:**
- Associated servers list
- Tool selector (allow/deny)
- Permission level dropdown
- Rate limit input

**New: HeyGen Tool Descriptions**
Display helpful descriptions when user hovers over tools:
- `create_video`: "Generate an AI avatar video with custom text and voice"
- `get_video_status`: "Check the status of a video generation job"

#### Chat UI: Video Generation Results
**Integration Point**: `frontend/src/components/chat/MessageDisplay.tsx`

When agent calls `create_video`:
1. Agent message: "I'm creating your video now..."
2. Video ID stored in message metadata
3. Frontend polls `get_video_status` every 5 seconds
4. When complete, display video player:
   ```tsx
   {message.video_url && (
     <Box>
       <video src={message.video_url} controls style={{ maxWidth: '100%' }} />
     </Box>
   )}
   ```

---

## Data Flow Diagram

```
User Action: "Create video"
     │
     ├─> Frontend: Agent Chat UI
     │        └─> POST /chat (message: "create a video saying hello")
     │
     ├─> Backend: UnifiedAgent
     │        ├─> LangGraph decides: Use mcp_1_create_video tool
     │        └─> LaborForgeToolAdapter._load_mcp_tool()
     │              └─> Returns MCP tool wrapper
     │
     ├─> MCP Execution: MCPClientManager
     │        ├─> Get connection to HeyGen MCP server
     │        ├─> Call tool: create_video({"text": "hello", ...})
     │        └─> HeyGen MCP Server (external, npx process)
     │              └─> HeyGen API (https://api.heygen.com)
     │                    └─> Returns: {"video_id": "abc123", "status": "processing"}
     │
     ├─> Logging: MCPToolCallLog
     │        └─> INSERT INTO mcp_tool_call_logs (agent_id, tool_name, result, ...)
     │
     ├─> Response to Agent
     │        └─> "Video generation started. ID: abc123"
     │
     └─> Frontend: Display video player (when complete)
          ├─> Poll: GET /mcp/tools/execute (tool: get_video_status)
          └─> Render: <video src="https://heygen-cdn.com/abc123.mp4" />
```

---

## Ecosystem Configurability

### Per-Ecosystem Instances (Optional)
While HeyGen runs platform-wide by default, ecosystems can have their own instances:

```python
# Create ecosystem-specific instance
instance = MCPServerInstance(
    definition_id=heygen_definition.id,
    ecosystem_id=5,  # Specific ecosystem
    instance_name="HeyGen Ecosystem 5",
    connection_config={...},
    secrets={"api_key": "ecosystem_5_key"},
    enabled=True
)
```

**Use Cases:**
- Different API keys per ecosystem
- Region-specific deployments
- Custom rate limits per ecosystem

### Agent-Level Tool Filtering
```python
# Agent permission with specific tools only
permission = AgentMCPPermission(
    agent_id=agent.id,
    mcp_instance_id=heygen_instance.id,
    allowed_tools=["create_video"],  # Only allow video creation
    denied_tools=["check_credits"],  # Explicitly deny credit checking
    rate_limit_per_minute=5  # Lower rate limit for this agent
)
```

---

## Provider vs. MCP Server: When to Use Which

### Use Traditional Provider Pattern When:
- ✅ Service requires complex authentication (OAuth2, JWT refresh)
- ✅ Need to implement custom caching/batching logic
- ✅ Service doesn't have an MCP server
- ✅ Tight integration with app's data models (e.g., storing results in DB)

### Use MCP Server Pattern When:
- ✅ Official MCP server exists (like HeyGen)
- ✅ Service provider maintains the integration
- ✅ Tools are discoverable and self-documenting
- ✅ Want automatic updates when provider adds features
- ✅ Need standardized tool calling interface

### Hybrid Approach (Recommended for HeyGen):
```
Video Generation Flow:
│
├─> HeyGen MCP Server (Primary)
│   ├─> Tool discovery: Automatic
│   ├─> Video creation: Direct MCP call
│   └─> Status checking: Direct MCP call
│
└─> Video Storage (LaborForge Native)
    ├─> Store video URLs in conversations table
    ├─> Track costs in video_generation_costs table
    └─> Link to agents table for agent profile videos
```

---

## Cost Tracking Integration

### Approach: Metadata-Based Tracking
Since HeyGen uses their MCP server, we track costs via metadata rather than direct API interception:

```python
# After successful create_video call
tool_call_log = MCPToolCallLog(
    agent_id=agent_id,
    tool_name="create_video",
    result={"video_id": "abc123"},
    success=True
)

# Estimate cost based on HeyGen pricing (updated in config)
estimated_cost = calculate_heygen_cost(
    tool_name="create_video",
    video_duration_seconds=30,  # From arguments
    avatar_tier="standard"  # From arguments
)

# Store in video_generation_costs table (if created)
cost_record = VideoGenerationCost(
    agent_id=agent_id,
    provider="heygen",
    video_id="abc123",
    estimated_cost=estimated_cost,
    ...
)
```

### Configuration: `imports/system/mcp_pricing.yaml`
```yaml
heygen:
  create_video:
    base_cost: 0.10  # $0.10 per video
    cost_per_second: 0.02  # $0.02 per second
    avatar_multipliers:
      standard: 1.0
      premium: 2.0
      custom: 5.0
```

---

## Implementation Checklist

### Backend (Python)
- [ ] Create `imports/system/mcp_server_definitions.yaml`
- [ ] Implement `modules/seed_mcp_definitions.py`
- [ ] Add `seed_mcp_definitions()` call to main seeding script
- [ ] (Optional) Create `imports/system/mcp_pricing.yaml`
- [ ] (Optional) Implement cost tracking in MCP tool execution

### Database
- [ ] Seed HeyGen MCP server definition (run seeder)
- [ ] No schema changes needed (existing tables sufficient)

### Frontend (TypeScript/React)
- [ ] **MCP Server Management Page** (`frontend/src/pages/MCPServersPage.tsx`):
  - [ ] List view with HeyGen instance
  - [ ] Create instance form (API key, region)
  - [ ] Sync tools button
  - [ ] Health status display
  - [ ] Credit balance widget (calls `check_credits`)

- [ ] **Agent Edit MCP Tab** (`frontend/src/components/agents/tabs/MCPServersTab.tsx`):
  - [ ] List available MCP servers
  - [ ] Associate button
  - [ ] Tool selector (allow/deny specific tools)
  - [ ] Permission level selector
  - [ ] Rate limit input

- [ ] **Chat Video Display** (`frontend/src/components/chat/MessageDisplay.tsx`):
  - [ ] Detect video generation messages
  - [ ] Poll `get_video_status` for completion
  - [ ] Render video player when ready

### Testing
- [ ] Create platform-wide HeyGen instance via API
- [ ] Trigger tool discovery (`POST /mcp-servers/{id}/sync`)
- [ ] Verify 5 tools discovered
- [ ] Associate test agent with HeyGen server
- [ ] Verify tools appear in agent's tool list
- [ ] Test agent video generation in chat
- [ ] Verify tool call logged in `mcp_tool_call_logs`

### Documentation
- [ ] Update `docs/features/mcp-integration/README.md`
- [ ] Add user guide: "Creating Videos with Agents"
- [ ] Update API documentation
- [ ] Create troubleshooting guide for HeyGen MCP issues

---

## Security Considerations

### API Key Management
- **Storage**: HeyGen API keys stored in `MCPServerInstance.secrets` (JSON)
- **Encryption**: TODO: Implement encryption for secrets column
- **Access**: Only superusers can view/edit MCP server instances
- **Environment**: API key passed to npx process via environment variable

### Rate Limiting
- **Agent-Level**: `AgentMCPPermission.rate_limit_per_minute`
- **Instance-Level**: `MCPServerInstance.daily_call_quota`
- **Enforcement**: Tracked via `mcp_tool_call_logs` table

### Permission Model
```
Hierarchy:
├─ Platform Admin: Create/edit HeyGen MCP instance
├─ Ecosystem Admin: Associate agents with HeyGen
├─ Agent: Use HeyGen tools (if associated)
└─ User: Trigger agent video generation via chat
```

---

## Future Enhancements

### 1. Avatar Management
Store HeyGen avatars in LaborForge database:
```python
class HeyGenAvatar(Base):
    id = Column(Integer, primary_key=True)
    heygen_avatar_id = Column(String)
    name = Column(String)
    preview_image_url = Column(String)
    ecosystem_id = Column(Integer, ForeignKey("ecosystems.id"))
```

### 2. Voice Management
Cache HeyGen voices for faster selection:
```python
class HeyGenVoice(Base):
    id = Column(Integer, primary_key=True)
    heygen_voice_id = Column(String)
    name = Column(String)
    language = Column(String)
    preview_audio_url = Column(String)
```

### 3. Video Library
Store generated videos:
```sql
CREATE TABLE generated_videos (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER REFERENCES agents(id),
    conversation_id INTEGER REFERENCES conversations(id),
    heygen_video_id VARCHAR(255),
    video_url TEXT,
    thumbnail_url TEXT,
    duration_seconds INTEGER,
    created_at TIMESTAMP DEFAULT NOW()
);
```

### 4. MCP Server Marketplace
Allow users to discover and install MCP servers:
- Browse official MCP catalog
- One-click install
- Community ratings
- Update notifications

---

## Comparison: HeyGen MCP vs. Custom Provider

| Aspect | HeyGen MCP Server | Custom Provider |
|--------|-------------------|-----------------|
| **Maintenance** | HeyGen maintains | We maintain |
| **Updates** | Automatic (npm update) | Manual code changes |
| **Tool Discovery** | Automatic | Manual registration |
| **API Changes** | HeyGen handles | We handle |
| **Code Bloat** | None (external process) | Provider module + tests |
| **Integration Effort** | 1-2 hours | 8-10 hours |
| **Recommendation** | ✅ **Use this** | ❌ Not needed |

---

## Conclusion

HeyGen's official MCP server integrates seamlessly into LaborForge's existing MCP infrastructure. The integration requires:
1. Seeding the MCP server definition
2. Creating a platform-wide instance via admin UI
3. Associating agents with the instance
4. (Optional) Building UI for video display in chat

**No custom provider code needed.** The existing `MCPClientManager`, `MCPToolDiscoveryService`, and `LaborForgeToolAdapter` handle everything automatically.

This approach:
- ✅ Eliminates code bloat
- ✅ Leverages HeyGen's maintained integration
- ✅ Provides automatic tool discovery
- ✅ Follows the existing provider paradigm
- ✅ Scales to future MCP servers (D-ID, Runway if they publish MCP servers)

**Next Step**: Implement the seeding script and admin UI, then test with a live HeyGen API key.

