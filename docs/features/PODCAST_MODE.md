# Podcast Mode - Contextual Artifacts Feature

## Overview

Podcast Mode is an enhanced voice conversation experience that combines:
1. **Avatar panel** - a live agent visualization synchronized with voice. The
   panel is pluggable per agent: **visualizer** (audio-reactive neural graphic —
   the default, and the type every seeded agent ships with), **wireframe** (3D
   wireframe face), or **live2d** (hidden until Cubism models ship). It falls
   back to the visualizer when an agent has no avatar configured.
2. **Voice Conversation** - Real-time voice input and TTS output
3. **Contextual Artifacts Column** - Real-time contextual information sidebar powered by the Curator agent

This creates a "podcast-style" experience where users can have voice conversations with agents while seeing relevant context, definitions, and related content appear in a sidebar.

## Feature Audit — Capabilities, Modes & Use Cases

> **Audit date:** 2026-07-03 · **Scope:** what Podcast Mode can do, who it's
> for, and the launch-readiness state of each seam. Companion to the
> engineering audit in
> [`docs/plans/PODCAST_MODE_LAUNCH_AUDIT.md`](../plans/PODCAST_MODE_LAUNCH_AUDIT.md),
> which records the code-level defects found and fixed. Status legend:
> **Ready** = wired end-to-end and verified on the running stack ·
> **Wired** = code path complete, not yet exercised under real load ·
> **Partial** = usable with a documented gap or manual step ·
> **Future** = infrastructure exists, no entry point yet.

Podcast Mode is best understood as the **highest-value chat surface** in the
platform: a single view that can host a 1:1 human↔agent voice conversation, a
multi-agent conversation for a human audience, or a background listening
session — with a live knowledge sidebar (the Curator) enriching whatever is
being said. It spans both the authenticated tenant workspace (`/ecosystem/*`)
and the public discovery surface (`/discover/*`).

### Capability matrix

| Capability | What it does | Surface(s) | Status |
|---|---|---|---|
| **3-panel layout** | Avatar (left) · chat transcript (centre) · contextual artifacts (right); collapses to 2-col + drawer on tablet, stacked + drawer on mobile | Authenticated + Public | **Ready** |
| **Pluggable avatar panel** | Renders the agent's configured visual — visualizer / wireframe / live2d — resolved from the avatar's `design_type`; falls back to the visualizer, not an error | Authenticated + Public | **Ready** |
| **Voice I/O (traditional)** | STT → LLM → TTS over `WS /api/voice/ws/{session_id}`; provider-agnostic (ElevenLabs/Deepgram cloud or Piper/Whisper local) | Authenticated + Public | **Ready** (active voice mode) |
| **Voice I/O (LiveKit realtime)** | Room-based WebRTC voice via LiveKit; per-agent voice identity resolved via `resolve_tts_identity` | Authenticated + Public | **Ready** (1:1 sessions verified) |
| **Contextual artifacts column** | Debounced `POST /api/contextual-artifacts/analyze` on each new message surfaces definitions, links, references, keyword matches, related topics, and app-entity cards | Authenticated (live); Public (live when signed in) | **Ready** |
| **Curator emit → chat** | The silent Curator agent analyzes a message and persists a hidden `CuratorContext` message whose artifacts render only in the context panel (`hide_in_transcript`) | Authenticated + Public | **Ready** |
| **Inline agent artifacts** | Agent responses carry structured artifacts rendered in the transcript body; survive reload (persisted + serialized on the `/details` read path) | Authenticated + Public | **Ready** |
| **Artifact memory + pinning** | Contextual artifacts accumulate across turns (deduped, capped); a pin control keeps chosen ones through Clear and the cap | Authenticated + Public | **Ready** |
| **Artifact search + type filter** | Sidebar filter bar: keyword search + per-type toggle chips, display-local | Authenticated + Public | **Ready** |
| **Live artifact streaming** | The out-of-band Curator task broadcasts its artifacts on a `curator_context` WS event so they appear without a reload | Authenticated | **Ready** (activates on worker rebuild) |
| **Multi-agent voice room** | `POST /api/voice/livekit/agent-conversation` dispatches two agents into one room; the caller gets a read-only `listener_token` | Authenticated | **Wired** (dispatch + join + opening TTS verified; no listener UI yet) |
| **Degraded-state UX** | Provider outages surface as platform notices; the artifacts panel shows an error+retry state instead of a silent empty column | Authenticated + Public | **Ready** |
| **Immersive mode** | Esc-dismissable focus mode that clears chrome and centres the conversation (text mode) | Authenticated + Public | **Ready** |

### Artifact types rendered in-panel

| Group | Types | Renderer |
|---|---|---|
| **Knowledge** (Curator) | `definition`, `content_link`, `reference`, `keyword_match`, `related_topic` | `ContextualArtifactRenderer` |
| **App entities** | `agent`, `ecosystem`, `conversation`, `task`, `document_ref`, `summary`, `memory`, `workflow`, `social_post`, `analytics`, `quick_action` | `ContextualArtifactRenderer` (dedicated cards for the first four, generic card for the rest) |
| **Structured output** (agents) | `table`, `chart`, `code`, `card_list`, `tool_output`, `system_status`, `image`, `summary_update`, `status_brief` | `ArtifactRenderer` (inline) |
| **Planned** | `video`, `audio`, `document`, `timeline`, `metrics`, `form`, `map` | Info-style "not yet supported" placeholder |

### Use cases

| Use case | How Podcast Mode serves it | Entry point | Status |
|---|---|---|---|
| **Human ↔ agent, voice + live context** (the core podcast) | Speak or type to one agent; hear TTS replies; watch the Curator surface definitions/links/entities as the topic evolves | `/ecosystem/:slug/chat?mode=podcast` → Podcast button | **Ready** |
| **Human types, reads along** | Same 3-panel view driven by the text composer instead of the mic; context still populates per message | Podcast button, then type | **Ready** |
| **Public showcase / discovery voice chat** | An anonymous visitor gets the full 3-panel podcast layout for a public agent; live artifacts require sign-in (analyze is authenticated), otherwise the column shows its empty state | `/discover/agents/:slug?mode=podcast` → Podcast button | **Ready** (anon: layout; signed-in: + live artifacts) |
| **Two+ agents converse for an audience** | `agent-conversation` dispatches both agents into one LiveKit room; a human joins as a read-only listener via `listener_token` | `POST /api/voice/livekit/agent-conversation` | **Wired** (backend ready; listener frontend not built) |
| **Background listen / monitor while a human is on a call** | Reuses the agent-conversation / voice-session plumbing to keep an agent in-room passively; `AgentVoiceChatService` is the scriptable seam | — | **Future** (no entry point; noted in `agent_voice_chat_service.py`) |
| **Knowledge companion for any conversation** | The Curator runs out-of-band on ordinary (non-podcast) conversations too, feeding the same artifact pipeline into the sidebar/curator panel | Any chat with the curator panel enabled | **Ready** |
| **Rich agent output in chat** | Agents emit tables/charts/code/tool-output/status briefs as structured artifacts that render inline and persist across reloads | Any chat surface | **Ready** |

### Launch-readiness summary

| Area | State | Notes |
|---|---|---|
| Authenticated podcast UI | **Ready** | Button gated on visualizer **or** wireframe avatars; 3-panel layout verified in-browser |
| Public podcast UI | **Ready** | Mode wired into `PublicChatPage`; anonymous visitors get the layout, signed-in get live artifacts |
| 1:1 LiveKit voice endpoints | **Ready** | Authenticated + public session creation return 200 with tokens; first `voice_sessions` rows created |
| Multi-agent dispatch | **Wired** | `dispatched:true`, both workers join, initiator speaks its opening prompt; needs a listener view for a shipped UX |
| Curator → artifacts → panel | **Ready** | Emit + render + reload-persistence verified; skips log distinctly from empty results |
| Background monitoring mode | **Future** | Plumbing present; no scheduler/entry point |
| Local voice engine wiring | **Partial** | Full audio path works once the CPU `voice-localai` engine is running and reachable at the endpoint `voice_config` resolves; platform-level `voice_config → voice-localai:8080` wiring is a tracked follow-on (see `docs/architecture/LOCAL_VOICE_PROVIDER.md`) |

## Agent as Code Paradigm

This feature follows the **"agent as code" paradigm**:

- **The Curator agent** (not regex or hardcoded logic) analyzes conversation content
- **LLM intelligence** identifies keywords, concepts, and relevant search queries
- **MCP tools** are invoked by the agent to search the knowledge base
- **Structured artifacts** are returned by the agent in JSON format

This approach means:
- Better understanding of context and semantics
- More intelligent keyword extraction (understands meaning, not just patterns)
- Agent can use judgment about what's relevant
- Easy to evolve by updating the agent's instructions

## Architecture

### Frontend Components

```
frontend/src/components/
├── podcast/
│   ├── PodcastChatLayout.tsx    # 3-column layout component
│   └── index.ts
├── contextual-artifacts/
│   ├── ContextualArtifactsColumn.tsx   # Right sidebar column with panel fill support
│   ├── ContextualArtifactRenderer.tsx  # Routes artifacts to components
│   ├── ArtifactCard.tsx                # Base card component with theme/interaction support
│   ├── ArtifactDetailPanel.tsx         # Full panel view of expanded artifact
│   │
│   │   # Knowledge artifact components
│   ├── DefinitionArtifact.tsx          # Term definitions
│   ├── ContentLinkArtifact.tsx         # Links to ecosystem content
│   ├── KeywordMatchArtifact.tsx        # Vector search results
│   ├── ReferenceArtifact.tsx           # Citations and references
│   ├── RelatedTopicArtifact.tsx        # Related topic suggestions
│   │
│   │   # App entity artifact components
│   ├── AgentArtifact.tsx               # Agent references
│   ├── EcosystemArtifact.tsx           # Ecosystem references
│   ├── ConversationArtifact.tsx        # Conversation references
│   ├── TaskArtifact.tsx                # Task references
│   └── index.ts
└── chat/
    └── ChatModeSelector.tsx   # Updated with 'podcast' mode
```

### Backend Components

```
modules/
├── api/
│   └── contextual_artifacts.py         # API endpoints
├── services/
│   └── contextual_artifacts_service.py # Keyword extraction & search
└── imports/ecosystems/admin/
    └── agents.yaml                     # Curator agent definition
```

## Contextual Artifact Types

The Curator can surface a rich variety of artifact types, from knowledge content to app entities.

### Knowledge Artifacts

| Type | Description | Use Case |
|------|-------------|----------|
| `definition` | Term definitions with source attribution | Complex terminology |
| `content_link` | Links to ecosystem content with previews | Related articles/docs |
| `keyword_match` | Semantic matches from vector search | Knowledge base snippets |
| `reference` | Academic or technical references | Citations |
| `related_topic` | Suggested topics to explore | Discovery |

### App Entity Artifacts

| Type | Description | Use Case |
|------|-------------|----------|
| `agent` | Reference to another agent that could help | Expert recommendations |
| `ecosystem` | Reference to a relevant ecosystem | Community discovery |
| `conversation` | Reference to a related past conversation | Context linking |
| `document_ref` | Reference to a specific document | Deep content links |
| `summary` | Reference to an existing summary | Quick insights |
| `memory` | Agent memory relevant to discussion | Contextual recall |
| `task` | Reference to a related task or work item | Task awareness |
| `workflow` | Reference to a useful workflow | Process automation |
| `social_post` | Reference to a relevant social post | Community content |
| `analytics` | Analytics snapshot relevant to discussion | Data insights |
| `quick_action` | Suggested action the user might want | Proactive assistance |

### Access Levels

Each artifact respects visibility scoping:

| Level | Description |
|-------|-------------|
| `public` | Anyone can see |
| `authenticated` | Only logged-in users |
| `ecosystem` | Only ecosystem members |
| `private` | Only the owner |

## API Endpoints

### `POST /api/contextual-artifacts/analyze`

Analyze message content and return relevant artifacts.

**Request:**
```json
{
  "message_content": "Let's discuss machine learning and neural networks",
  "conversation_context": ["previous message 1", "previous message 2"],
  "max_artifacts": 5,
  "min_relevance": 0.65,
  "agent_id": 123,
  "conversation_id": 456
}
```

**Response:**
```json
{
  "success": true,
  "artifacts": [
    {
      "artifact_id": "def_1_timestamp",
      "display_type": "definition",
      "title": "Definition: Machine Learning",
      "content": "Machine learning is a subset of AI...",
      "source": "Ecosystem Knowledge",
      "relevance_score": 0.85,
      "timestamp": "2024-01-01T00:00:00Z",
      "metadata": {}
    }
  ],
  "keywords_extracted": ["machine learning", "neural networks"],
  "message": "Found 3 relevant artifacts"
}
```

### `POST /api/contextual-artifacts/keywords`

Extract keywords from text.

### `GET /api/contextual-artifacts/types`

Get available artifact types.

## The Curator Agent

The Curator is a silent system agent that powers contextual artifact discovery. It embodies the **"agent as code"** philosophy - using LLM intelligence instead of hardcoded logic.

```yaml
- name: Curator
  slug: curator
  persona: |
    Silent contextual researcher and knowledge curator. Monitors conversations 
    in real-time to surface relevant definitions, content, and artifacts.
  settings:
    silent_mode: true
    artifact_limit: 8    # Increased for richer context
    min_relevance: 0.6   # Slightly lower threshold
  tools:
    # Vector/RAG Search (Vector MCP Server)
    - vector_search_documents
    - vector_list_collections
    - vector_get_similar_documents
    # Content Search (Content MCP Server)
    - rag_search_content
    - get_public_content
    - list_content
    - get_summaries
    # Web Search (Search MCP Server)
    - wikipedia_search
    - web_search
    # Discovery (Discovery MCP Server)
    - list_agents
    - list_ecosystems
    - get_ecosystem_info
    - search_agents
    # Memory (Memory MCP Server)
    - recall_agent_memory
    - search_memories
    # Social (Social MCP Server)
    - get_room_messages
    - search_social_posts
    # Analytics (Analytics MCP Server)
    - get_ecosystem_analytics
    - get_agent_analytics
  access_policy:
    listed: false      # Not visible to users
    chat_policy: disabled  # Cannot be chatted with directly
```

### How the Curator Works (Agent as Code)

1. **Receives conversation content** via the `/api/contextual-artifacts/analyze` endpoint
2. **Uses its LLM** to understand context and identify relevant concepts (not regex!)
3. **Calls its MCP tools** to search the knowledge base
4. **Returns structured JSON** with keywords and artifacts

The Curator's prompt instructs it to:
- Identify key concepts, terms, and topics
- Use vector_search_documents to find relevant content
- Use rag_search_content for ecosystem content
- Search for definitions of technical terms
- Return structured artifacts with relevance scores

### Why Agent as Code?

Traditional approach (code-based):
```python
# Hardcoded stop words, regex patterns, fixed logic
keywords = [w for w in text.split() if w not in STOP_WORDS and len(w) >= 3]
```

Agent-based approach:
```python
# Agent uses LLM intelligence to understand meaning
result = await curator_agent.analyze("Explain quantum entanglement")
# Agent understands: "quantum entanglement" is one concept, not two keywords
# Agent uses judgment: searches for physics content, not generic matches
```

Benefits:
- **Semantic understanding**: Agent understands meaning, not just patterns
- **Contextual awareness**: Agent considers conversation context
- **Tool selection**: Agent decides which tools to use based on content
- **Evolvable**: Update agent instructions, not code logic

## Layout Structure

### Desktop (3-column)
```
┌───────────────────────────────────────────────────────────┐
│ Toolbar (Agent Selector, Mode Selector, etc.)             │
├──────────────┬─────────────────────────┬──────────────────┤
│              │                         │                  │
│  Wireframe   │      Chat Window        │   Contextual     │
│   Avatar     │                         │   Artifacts      │
│   (25%)      │        (45%)            │    (30%)         │
│              │                         │                  │
│              │  Messages + Voice       │  • Definitions   │
│              │  Controls               │  • Links         │
│              │                         │  • Matches       │
│              │                         │                  │
└──────────────┴─────────────────────────┴──────────────────┘
```

### Tablet (2-column + drawer)
- Avatar + Chat visible
- Contextual artifacts in slide-out drawer
- Toggle button on avatar panel

### Mobile (stacked + drawer)
- Compact avatar at top
- Chat fills remaining space
- Contextual artifacts in drawer

## Usage

### Enabling Podcast Mode

1. **URL Parameter**: Navigate to `/chat?mode=podcast`
2. **Mode Selector**: Click the "Podcast" button in the chat toolbar

### Requirements

- Agent must have an avatar configured — **visualizer** (every seeded agent) or
  **wireframe**; the Podcast button is gated on either. Agents with no avatar
  still render the visualizer fallback inside the layout.
- Voice provider must be configured (for the voice path; the text composer works without one)
- Vector database should have content for best contextual-artifact results
- Live contextual artifacts on the **public** surface require a signed-in visitor
  (the analyze endpoint is authenticated); anonymous visitors get the layout with
  the column's empty state

## Real-Time Flow

```
User speaks → Voice transcription → Message displayed
                                          ↓
                           ┌──────────────┴──────────────┐
                           ↓                              ↓
                    Agent processes              Curator agent invoked
                           ↓                              ↓
                    Agent responds              Agent uses MCP tools
                           ↓                              ↓
                    TTS playback                Artifacts displayed
                    Avatar animates             in sidebar
```

## Platform Integrations

The Curator integrates with all standard platform systems:

### Logging (`/logging`)

All Curator analysis is logged via `LogEntry`:
- Category: `curator`
- Operation: `curator_analysis`
- Includes: artifacts_count, keywords_count, duration_ms

```python
# Example log entry
{
    "level": "INFO",
    "message": "Curator analyzed message: 3 artifacts, 5 keywords",
    "category": "curator",
    "operation_name": "curator_analysis",
    "metadata": {
        "artifacts_count": 3,
        "keywords_count": 5,
        "duration_ms": 450
    }
}
```

### Timeline (`/timeline`)

Curator analysis appears as timeline events:
- Event type: `curator_analysis`
- Source type: `curator_analysis`
- Links to source conversation

### Monitoring & Cost Tracking

Performance metrics are tracked via monitoring events:
- Event type: `AGENT_MESSAGE` (success) or `AGENT_ERROR` (failure)
- Duration, artifacts count, keywords count tracked
- Errors are logged with full context

### Quota & Action Points

The Curator consumes action points like other agents:
- Quota checked before invocation
- Cost: ~1 point per 500ms of processing
- Falls back to simple search if quota exceeded

```python
# Quota check before Curator invocation
quota_result = await self._check_curator_quota(curator.id)
if not quota_result.get("allowed"):
    # Fall back to simple vector search
    return await self._fallback_search(...)
```

### Existing MCP Tools

The Curator uses existing MCP tools (no new tools created). See the "Curator Tools" section below for the complete list of available tools.

## Artifact Interactivity

Each artifact supports multiple interaction modes:

### Interaction Types

| Action | Description | Trigger |
|--------|-------------|---------|
| **Open in New Tab** | Opens artifact URL in new browser tab | Click icon or menu |
| **Expand Modal** | Shows full artifact details in a dialog | Click expand icon |
| **Fill Panel** | Artifact takes over the context column | Click card |
| **Copy** | Copies artifact title to clipboard | Menu option |
| **Bookmark** | Saves artifact for later | Menu option |

### Panel Fill Mode

When an artifact is clicked, it can "fill" the context panel:
- The artifact list is hidden
- Full artifact details are displayed
- Back button returns to the list
- Open button navigates to the full resource

```
┌────────────────────┐      Click      ┌────────────────────┐
│ ┌─ Artifact 1 ───┐ │   ───────────>  │ ← Back      Agent  │
│ │ Preview...     │ │                 │                    │
│ └────────────────┘ │                 │ ┌────────────────┐ │
│ ┌─ Artifact 2 ───┐ │                 │ │    Avatar      │ │
│ │ Preview...     │ │                 │ └────────────────┘ │
│ └────────────────┘ │                 │                    │
│ ┌─ Artifact 3 ───┐ │                 │ Data Analyst       │
│ │ Preview...     │ │                 │ Analytics Ecosystem│
│ └────────────────┘ │                 │                    │
│                    │                 │ Expert in data...  │
│                    │                 │                    │
│                    │                 │ [Open]             │
└────────────────────┘                 └────────────────────┘
     Artifact List                        Panel Fill View
```

## Styling

### Type-Specific Colors

Each artifact type has a distinct color scheme that works with both light and dark themes:

| Type | Light Theme | Dark Theme | Accent |
|------|-------------|------------|--------|
| `definition` | Blue 50 | Blue 900 | Blue 500 |
| `content_link` | Cyan 50 | Cyan 800 | Cyan 500 |
| `keyword_match` | Orange 50 | Orange 800 | Orange 500 |
| `related_topic` | Green 50 | Green 800 | Green 500 |
| `reference` | Purple 50 | Purple 800 | Purple 500 |
| `agent` | Deep Purple 50 | Deep Purple 800 | Deep Purple 500 |
| `ecosystem` | Teal 50 | Teal 800 | Teal 500 |
| `conversation` | Pink 50 | Pink 800 | Pink 500 |
| `task` | Red 50 | Red 800 | Red 500 |
| `analytics` | Grey 50 | Grey 800 | Grey 500 |

### Visual Indicators

- **Left accent bar**: 4px colored stripe indicating artifact type
- **Relevance chip**: "High" badge for scores >= 0.8
- **Access badge**: Shows access level for non-public artifacts
- **Hover effects**: Elevation change and border highlight

## Curator Tools

The Curator uses an expanded set of MCP tools for comprehensive discovery:

### Knowledge Tools

| Tool | MCP Server | Purpose |
|------|------------|---------|
| `vector_search_documents` | Vector Server | Semantic search |
| `vector_get_similar_documents` | Vector Server | Find similar docs |
| `rag_search_content` | Content Server | RAG-enhanced search |
| `get_public_content` | Content Server | Access public content |
| `wikipedia_search` | Search Server | External definitions |
| `web_search` | Search Server | Web search fallback |

### Discovery Tools

| Tool | MCP Server | Purpose |
|------|------------|---------|
| `list_agents` | Discovery Server | Find relevant agents |
| `search_agents` | Discovery Server | Search by capability |
| `list_ecosystems` | Discovery Server | Discover ecosystems |
| `get_ecosystem_info` | Discovery Server | Ecosystem details |

### Memory & Social Tools

| Tool | MCP Server | Purpose |
|------|------------|---------|
| `recall_agent_memory` | Memory Server | Recall related memories |
| `search_memories` | Memory Server | Search memory content |
| `get_room_messages` | Social Server | Social context |
| `search_social_posts` | Social Server | Find relevant posts |

### Analytics Tools

| Tool | MCP Server | Purpose |
|------|------------|---------|
| `get_ecosystem_analytics` | Analytics Server | Ecosystem metrics |
| `get_agent_analytics` | Analytics Server | Agent performance |

## Future Enhancements

1. ~~**Agent-powered curation**: Let Curator agent make intelligent decisions about what to surface~~ ✅ Implemented
2. ~~**User preferences**: Allow users to configure artifact types~~ ✅ Implemented (per-type toggle chips in the sidebar filter bar; a *persisted* preference is the remaining follow-up)
3. ~~**Conversation memory**: Surface artifacts from earlier in the conversation~~ ✅ Implemented (artifacts accumulate across turns, deduped + capped — see [Artifact lifecycle](#artifact-lifecycle-accumulation-pinning-filtering))
4. ~~**Interactive artifacts**: Click to ask agent about an artifact~~ ✅ Implemented (panel fill, modal, open in tab)
5. ~~**Artifact pinning**: Pin important artifacts to stay visible~~ ✅ Implemented (pin control per card; pinned survive Clear + the retention cap)
6. ~~**Artifact search**: Filter displayed artifacts by type or keyword~~ ✅ Implemented (keyword search + per-type toggles in the sidebar)
7. ~~**Real-time updates**: WebSocket streaming for artifact updates~~ ✅ Implemented (the out-of-band Curator task broadcasts its artifacts on a `curator_context` WS event; authenticated surfaces render them live)

### Remaining follow-ups

- **Persisted preferences**: the type-filter selection is per-session; persist it (e.g. `localStorage` keyed by ecosystem) so it survives reloads.
- **Cross-conversation pinning**: pins are ephemeral and reset on conversation/agent change; a persisted "saved artifacts" store would carry them across sessions.
- **Public real-time**: the live `curator_context` WS push lands on authenticated surfaces only (public chat does not subscribe to the conversation WS to avoid duplicate bubbles); public podcast still fetches artifacts synchronously per message.

### Artifact lifecycle (accumulation, pinning, filtering)

The podcast contextual sidebar retains artifacts across turns rather than
replacing them each message. The ordering/eviction rules live in one pure,
unit-tested module — `frontend/src/utils/contextualArtifacts.ts` — shared by
both `ChatPage` and `PublicChatPage`:

| Rule | Behavior |
|---|---|
| **Accumulate** | Each analyze response merges into the retained set (dedupe by `artifact_id`, incoming copy wins, newest-first). |
| **Cap** | Hard total ceiling (`PODCAST_ARTIFACT_MAX = 12`); oldest unpinned evicted first. |
| **Pin** | Pinned artifacts are never evicted by the cap, render first, and survive the **Clear** action. |
| **Clear vs Reset** | The Clear button keeps pinned artifacts; an agent/conversation change fully resets (pins included). |
| **Filter** | Keyword search (title/content/description) + per-type toggle chips are display-local — they never mutate the retained set. |
