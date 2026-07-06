# MCP Integration: Use Cases & Architecture Patterns

## Overview

This document analyzes the different use cases for MCP servers in LaborForge and determines the appropriate integration pattern for each type of functionality.

---

## Existing MCP Infrastructure

### ✅ **Settings > MCP Servers Tab** (Already Built!)

**Location**: `frontend/src/components/settings/MCPServerTab.tsx` (760 lines)

**Features**:
- List all MCP server instances with status indicators
- Create/Edit/Delete server instances
- Connection configuration (URL, transport type, region)
- **Sync Tools** button (triggers tool discovery)
- **View Tools** dialog (shows discovered tools with schemas)
- Resource limits (CPU, memory)
- Enable/disable servers
- Health check status
- Last sync timestamp
- Error displays

**Current Use Case**: Ecosystem-level MCP server management

---

## Two Distinct MCP Use Case Patterns

### Pattern A: **Agent-Callable External Tools** (Chat-Time)

#### Characteristics:
- **Discrete tool calls** during agent conversations
- **Agent-driven** decision making ("I need to search GitHub")
- **No UI embedding** - results appear in chat as text/data
- **Dynamic tool discovery** - tools appear in agent's tool list automatically
- **Permission-based** - admin associates agents with MCP servers
- **One-off interactions** - call tool, get result, continue conversation

#### Examples:
```
✅ GitHub MCP Server
   - Agent calls: "Check GitHub issues for repo X"
   - Returns: List of issues as JSON
   - User sees: Text response in chat

✅ Database Query MCP Server
   - Agent calls: "Query customers table where status=active"
   - Returns: Database results
   - User sees: Formatted table in chat

✅ Wikipedia MCP Server
   - Agent calls: "Look up information about quantum physics"
   - Returns: Wikipedia article excerpt
   - User sees: Text information in chat
```

#### Integration Flow:
```
Admin (Settings > MCP Servers)
  ↓
Add MCP server instance
  ↓
Sync tools (discovers available tools)
  ↓
Associate agent with server (Agents tab)
  ↓
Agent gets tools in their tool list
  ↓
User chats with agent
  ↓
Agent decides: "I need GitHub tool"
  ↓
Agent calls tool via MCP
  ↓
Result appears in chat
```

#### Current Status: ✅ **Fully Supported**
- MCP Servers tab (Settings)
- Agent association (TODO: needs UI, but API exists)
- Tool discovery (working)
- Runtime execution (working)
- Chat display (text results)

---

### Pattern B: **Foundational System Capabilities** (Embedded UI)

#### Characteristics:
- **Core system functionality** embedded into app architecture
- **UI integration required** - dedicated components, not just chat text
- **Consistent UX patterns** - polished user experience
- **Cost tracking important** - dashboards, reports, budgets
- **Configuration UI** - dedicated settings beyond "add MCP server"
- **User-facing features** - not just "agent tool calls"

#### Examples:
```
⭐ HeyGen Video Generation
   - User requests: "Create a video"
   - Agent generates video
   - User sees: Video player in chat (not just URL)
   - Admin sees: Cost dashboard, avatar library, voice selector
   - Configuration: Dedicated "Video Generation" settings section

⭐ Voice Synthesis (ElevenLabs/OpenAI/Deepgram)
   - User clicks: Voice button in chat
   - System uses: Configured voice provider
   - User sees: Audio player, waveform visualization
   - Admin sees: Voice library, provider switcher, cost tracking
   - Configuration: Dedicated "Voice Settings" section

⭐ Image Generation (Stable Diffusion/DALL-E)
   - Agent generates images
   - User sees: Image gallery with zoom, download
   - Admin sees: Style presets, resolution settings, cost dashboard
   - Configuration: Dedicated "Image Generation" section
```

#### Integration Flow:
```
Admin (Settings > Video Generation)
  ↓
Configure HeyGen (API key, default avatar, etc.)
  ↓
Set default models per capability
  ↓
Configure cost limits, rate limits
  ↓
[Optional: Also uses MCP for tool discovery]
  ↓
User chats with agent
  ↓
Agent generates video
  ↓
Frontend displays VIDEO PLAYER (not just text)
  ↓
User watches video inline
  ↓
Admin reviews cost dashboard
```

#### Current Status: ⚠️ **Partially Supported**
- ✅ MCP connection/execution infrastructure exists
- ✅ MCP tool discovery works
- ❌ No dedicated "Video Generation" settings section
- ❌ No video player component in chat
- ❌ No cost tracking dashboard
- ❌ No avatar/voice library UI

---

## HeyGen: Which Pattern?

### The Hybrid Reality

**HeyGen straddles both patterns:**

1. **From MCP Tool Perspective** (Pattern A):
   - HeyGen publishes official MCP server ✅
   - Can be added via Settings > MCP Servers ✅
   - Tools are discoverable (`create_video`, etc.) ✅
   - Agents can call tools during chat ✅

2. **From User Experience Perspective** (Pattern B):
   - Video generation is **foundational capability**, not just "another tool"
   - Requires **video player UI** in chat (not just URL text)
   - Needs **cost tracking** (videos are expensive)
   - Deserves **dedicated configuration** (avatars, voices, defaults)
   - Should have **library UI** (past videos, avatar catalog)

### Recommended Architecture: **Hybrid Approach**

```
Layer 1: MCP Connection (Pattern A)
├─ Use existing MCP infrastructure
├─ HeyGen MCP server for tool discovery
├─ Runtime execution via MCPClientManager
└─ Leverages existing Settings > MCP Servers tab

Layer 2: UI Integration (Pattern B)
├─ Dedicated video player component in chat
├─ Poll video generation status (not just one-off tool call)
├─ Display thumbnail, progress indicator
├─ Cost tracking and dashboard
└─ [Future] Avatar/voice library UI

Layer 3: Configuration (Pattern B)
├─ Keep HeyGen in Settings > MCP Servers (technical config)
├─ [Optional] Add "Video Generation" settings section (user-facing config)
├─ Default avatar/voice selection
└─ Cost limits, rate limits per ecosystem
```

---

## Comparison Table

| Aspect | Pattern A: Agent Tools | Pattern B: System Capabilities | HeyGen Recommendation |
|--------|----------------------|-------------------------------|----------------------|
| **Configuration UI** | Settings > MCP Servers | Dedicated settings section | Both (hybrid) |
| **Tool Discovery** | Automatic via MCP | Manual/hardcoded or MCP | MCP (automatic) |
| **Chat Display** | Text results | Custom components | Video player component |
| **Cost Tracking** | Optional | Critical | Yes, dashboard |
| **Permission Model** | Agent-level | Ecosystem-level | Both |
| **UI Embedding** | None | Deep integration | Video player + library |
| **Examples** | GitHub, DB queries | Voice, video, images | Video generation |

---

## Detailed Use Case Breakdown

### Use Case 1: **Admin Adds HeyGen MCP Server**

**Current Flow** (Settings > MCP Servers):
```
1. Admin navigates to Settings > MCP Servers tab
2. Clicks "Add Server"
3. Selects "HeyGen Video Generation" from definitions dropdown
4. Enters:
   - Instance name: "HeyGen Production"
   - Connection URL: [auto-filled for npx execution]
   - API Key: [stored in secrets]
   - Region: "us"
5. Clicks "Create"
6. System creates MCPServerInstance
7. Admin clicks "Sync Tools"
8. System discovers 5 tools:
   - list_avatars
   - list_voices
   - create_video
   - check_credits
   - get_video_status
9. Tools appear in "View Tools" dialog
```

**Status**: ✅ **Already works!** (UI exists, API exists)

---

### Use Case 2: **Admin Associates Agent with HeyGen**

**Desired Flow** (Agent Edit > MCP Servers Tab):
```
1. Admin edits agent
2. Navigates to "MCP Servers" tab
3. Sees list of available MCP servers (including HeyGen)
4. Clicks "Add MCP Server" next to HeyGen
5. Configures:
   - Allowed tools: ["create_video", "get_video_status"]
   - Permission level: "write"
   - Rate limit: 10/minute
6. Clicks "Save"
7. System creates AgentMCPPermission record
8. Agent now has HeyGen tools in their tool list
```

**Status**: ⚠️ **API exists, UI missing**
- ✅ API: `POST /mcp-servers/agent/{id}/servers`
- ❌ UI: Agent Edit form doesn't have "MCP Servers" tab yet

---

### Use Case 3: **User Requests Video Generation**

**Ideal Flow** (Chat with embedded video player):
```
User: "Create a video saying 'Hello World'"
  ↓
Agent: "I'll create that video for you now..."
  ↓
Agent calls: mcp_1_create_video tool
  ↓
HeyGen MCP: {"video_id": "abc123", "status": "processing"}
  ↓
Frontend: Shows "Generating video..." with spinner
  ↓
[Every 3 seconds]
Agent polls: get_video_status({"video_id": "abc123"})
  ↓
HeyGen: {"status": "complete", "url": "https://..."}
  ↓
Frontend: Displays video player with video
  ↓
User: Watches video inline
```

**Status**: ⚠️ **Partially supported**
- ✅ Agent tool calling works
- ✅ MCP execution works
- ❌ Video player component doesn't exist
- ❌ Polling mechanism not implemented
- ❌ Chat UI shows URL as text, not embedded player

---

### Use Case 4: **Admin Views Video Generation Costs**

**Desired Flow** (Settings > Video Generation > Cost Dashboard):
```
Admin navigates to: Settings > Video Generation
  ↓
Sees dashboard:
  ├─ Total videos generated: 142
  ├─ Total cost this month: $47.30
  ├─ Cost breakdown by agent
  ├─ Cost breakdown by video length
  └─ Recent videos (with thumbnails)
  
Admin can:
  ├─ Set monthly budget limits
  ├─ Configure rate limits per agent
  ├─ View cost projections
  └─ Export cost reports
```

**Status**: ❌ **Not implemented**
- ❌ No cost tracking dashboard
- ⚠️ Cost data could be calculated from `mcp_tool_call_logs`
- ❌ No dedicated "Video Generation" settings section

---

### Use Case 5: **Admin Manages Avatar/Voice Library**

**Desired Flow** (Settings > Video Generation > Avatars):
```
Admin navigates to: Settings > Video Generation > Avatars
  ↓
Sees:
  ├─ Available avatars (from list_avatars tool)
  ├─ Thumbnails and names
  ├─ Set default avatar per ecosystem
  ├─ Set default avatar per agent
  
Similarly for voices:
  ├─ Available voices (from list_voices tool)
  ├─ Audio preview samples
  ├─ Language filters
  └─ Set defaults
```

**Status**: ❌ **Not implemented**
- ⚠️ Could call HeyGen MCP tools `list_avatars` / `list_voices`
- ❌ No UI for browsing/selecting
- ❌ No caching in LaborForge database

---

## Architectural Decision Matrix

### Question 1: Should HeyGen use the existing MCP Servers tab?

**Answer**: ✅ **Yes**

**Rationale**:
- HeyGen publishes official MCP server
- Existing UI handles configuration perfectly
- Tool discovery works automatically
- No need to duplicate server management UI

**Action**: Use Settings > MCP Servers for technical configuration

---

### Question 2: Should HeyGen also have a dedicated "Video Generation" section?

**Answer**: ⚠️ **Optional (Future Enhancement)**

**Rationale**:
- **Phase 1 (MVP)**: MCP Servers tab is sufficient
- **Phase 2 (Polish)**: Add dedicated section for:
  - User-friendly avatar/voice browsing (not just raw tool output)
  - Cost dashboard and budgets
  - Video library (past generations)
  - Default settings (avatar, voice, quality)

**Action**: 
- **Now**: Use MCP Servers tab
- **Later**: Build dedicated "Video Generation" settings when usage grows

---

### Question 3: How do agents associate with HeyGen?

**Answer**: ✅ **Agent-level MCP association** (API exists, UI needed)

**Rationale**:
- Not all agents need video generation
- Some agents might have different rate limits
- Permission model allows fine-grained control

**Action**: Build "MCP Servers" tab in Agent Edit form

---

### Question 4: How should videos display in chat?

**Answer**: ✅ **Embedded video player component** (needs implementation)

**Rationale**:
- Videos are foundational capability, not just "tool output"
- Users expect polished UX (video player, not URL text)
- Differentiates from Pattern A tools (GitHub returns text, video returns... video!)

**Action**: Build video player component in MessageDisplay

---

### Question 5: Should cost tracking be ecosystem-level or agent-level?

**Answer**: ✅ **Both**

**Rationale**:
- Ecosystem admins need overall budget management
- Agent-level tracking helps identify expensive agents
- Follows existing pattern (conversation costs are per-agent)

**Action**: 
- Log costs in `mcp_tool_call_logs` (already happening)
- Build dashboard aggregating by ecosystem/agent/time

---

## Recommended Implementation Plan

### Phase 1: MCP Basics (30 minutes)
1. ✅ Use existing Settings > MCP Servers tab (no changes needed)
2. ✅ Create HeyGen MCP server definition in YAML
3. ✅ Seed database
4. ✅ Create HeyGen instance via UI
5. ✅ Sync tools (5 tools discovered)
6. ⚠️ Associate agent (via API, UI pending)
7. ✅ Test video generation via chat (URL appears as text)

**Result**: Video generation works, but UX is basic

---

### Phase 2: Agent Association UI (2 hours)
1. Create `MCPServersTab.tsx` in agent edit form
2. List available MCP servers
3. Associate/disassociate agents
4. Configure allowed tools, rate limits

**Result**: Agents can be associated with HeyGen via UI

---

### Phase 3: Video Player UI (3 hours)
1. Create `VideoPlayer.tsx` component
2. Detect video generation in chat messages
3. Poll `get_video_status` until complete
4. Display video player when ready
5. Add thumbnail, progress indicator

**Result**: Videos display inline in chat, polished UX

---

### Phase 4: Cost Tracking Dashboard (4 hours)
1. Create cost calculation logic from `mcp_tool_call_logs`
2. Build dashboard UI (totals, breakdowns, charts)
3. Add budget limits and alerts
4. Export reports

**Result**: Admins can track and manage video generation costs

---

### Phase 5: Avatar/Voice Library (Future)
1. Cache avatars/voices from HeyGen MCP tools
2. Build browse UI with thumbnails/previews
3. Set defaults per ecosystem/agent
4. Integrate into agent edit form

**Result**: User-friendly avatar/voice selection

---

## Key Insight: Layered Architecture

```
╔══════════════════════════════════════════════════════════╗
║  Layer 3: User-Facing Features (Pattern B)               ║
║  - Video player in chat                                  ║
║  - Cost dashboard                                        ║
║  - Avatar/voice library                                  ║
╠══════════════════════════════════════════════════════════╣
║  Layer 2: Agent Integration (Hybrid)                     ║
║  - Agent-MCP association                                 ║
║  - Tool permission management                            ║
║  - Rate limiting                                         ║
╠══════════════════════════════════════════════════════════╣
║  Layer 1: MCP Infrastructure (Pattern A) ✅ Complete     ║
║  - Settings > MCP Servers tab                            ║
║  - MCPClientManager (connection pooling)                 ║
║  - MCPToolDiscoveryService (tool sync)                   ║
║  - API endpoints (10 endpoints)                          ║
║  - Database (5 tables)                                   ║
╚══════════════════════════════════════════════════════════╝
```

**Layer 1 is 100% built.** HeyGen can use it immediately.

**Layer 2 & 3** are enhancements that make HeyGen feel like a "foundational capability" rather than just "another external tool."

---

## Comparison: GitHub MCP vs. HeyGen MCP

| Aspect | GitHub MCP (Pattern A) | HeyGen MCP (Pattern B) |
|--------|----------------------|------------------------|
| **Setup** | Settings > MCP Servers | Settings > MCP Servers |
| **Tool Discovery** | Automatic (issues, PRs, etc.) | Automatic (create_video, etc.) |
| **Agent Association** | Agent-level permission | Agent-level permission |
| **Chat Result** | Text (issue list) | **Video player** |
| **Cost Tracking** | Not critical | **Dashboard needed** |
| **UI Integration** | None (text is fine) | **Deep (video player)** |
| **Configuration** | URL only | **+ avatars, voices, defaults** |

**Key Difference**: **Output type** (text vs. rich media)

---

## Conclusion

**HeyGen should use BOTH patterns:**

1. **Pattern A (MCP Infrastructure)** for technical plumbing:
   - Connection management ✅ 
   - Tool discovery ✅
   - Runtime execution ✅
   - Settings > MCP Servers tab ✅

2. **Pattern B (System Capability)** for user experience:
   - Video player in chat ⚠️ (needs implementation)
   - Cost dashboard ⚠️ (needs implementation)
   - Agent association UI ⚠️ (needs implementation)
   - [Future] Avatar/voice library ❌

**The existing MCP infrastructure is perfect for Layer 1.** No changes needed.

**Layers 2 & 3** are about making video generation feel like a first-class system capability, not just "another tool an agent can call."

**This is the difference between**:
- "Agent can call GitHub API" (Pattern A only)
- "Agent can generate videos that users watch inline with cost tracking and avatar selection" (Pattern A + B)

The hybrid approach maximizes leverage of existing infrastructure while providing the polished UX that video generation deserves.

