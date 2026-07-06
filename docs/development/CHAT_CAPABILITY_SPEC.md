# LaborForge Chat Capability Specification

## Document Status

- Status: Draft (implementation-grounded)
- Last Updated: 2026-03-31
- Audience: Product, frontend, backend, platform, QA
- Scope: Chat and conversation capabilities across public and authenticated surfaces, including agent-to-agent pathways

---

## 1) Purpose and Scope

This document defines the current chat and conversation capability model in LaborForge and sets a forward plan for parity, reliability, and testability.

This spec covers:

- User-to-agent chat modalities (public and authenticated)
- Conversation routing, execution, and persistence flow
- Voice and realtime chat pathways
- Agent-to-agent and workflow-driven conversation pathways
- Capability gaps, risks, and prioritized remediation

This spec does not cover full UX design standards for non-chat surfaces.

---

## 2) Canonical Modality Matrix

| Modality | Audience | Entry | Frontend Core | Transport | Backend Contract |
|---|---|---|---|---|---|
| Public full-page chat | Guest/public user | `/discover/agents/:agentSlug` | `PublicChatPage`, `GameChatContainer`, `useGameChat` | HTTP + SSE | `POST /api/public/agents/:agentId/chat`, `POST /api/public/conversations/:conversationId/messages/stream` |
| Public sidebar text chat (desktop) | Guest/public user | Public shell chat launcher | `PublicSidebarChatLauncher`, `PublicSidebarTextChat`, `GameChatContainer` | HTTP + SSE | Same public endpoints |
| Public voice chat | Guest/public user | Public chat surfaces with voice enabled | `GameChatContainer`, `useGameVoice`, `useLiveKitVoice`, `GameLiveKitVoiceModeView` | Voice WS and/or LiveKit | `GET /api/voice-modes/public/agent/:agentSlug`, `POST /api/voice/livekit/sessions/public/:agentSlug`, `WS /api/voice/ws/:conversationId?...public=true` |
| Authenticated full-page chat | Member/admin/superuser | `/ecosystem/:slug/chat` (or subdomain `/chat`) | `ChatPage`, `ChatWindow` | HTTP + SSE | `POST /api/conversations`, `POST /api/conversations/:conversationSlug/messages/stream` |
| Authenticated sidebar text chat (desktop) | Member/admin/superuser | App sidebar launcher | `SidebarChatLauncher`, `SidebarTextChat`, `ChatWindow` | HTTP + SSE | Same tenant conversation endpoints |
| Authenticated mobile chat launcher | Member/admin/superuser | Mobile bottom nav chat icon | `MobileChatLauncher` (agent select -> navigates to full chat) | HTTP + SSE | Same tenant conversation endpoints |
| Authenticated voice chat | Member/admin/superuser | Chat mode selectors | `GameChatContainer`, voice components | Voice WS and/or LiveKit | `GET /api/voice-modes/agent/:id`, `POST /api/voice/livekit/sessions`, `WS /api/voice/ws/:conversationId` |
| Shared transcript view | Anyone with token and access | `/share/conversation/:token` | `PublicConversationPage` | HTTP | Shared conversation read APIs (view-only) |
| Content-embedded chat sidebar | Guest/public user | Content detail pages (reading view) | `PublicContentChatSidebar`, `GameChatContainer` | HTTP + SSE | Same public endpoints (always `usePublicEndpoint=true`) |
| Room-linked conversation entry | Member/admin/superuser | Ecosystem rooms and conversation links | Room pages plus conversation pages | HTTP + SSE | Conversation endpoints; room-specific message APIs |

---

## 3) Route-to-Component Contract

### Public routing

- `/discover/agents` -> `DiscoverAgentsPage`
- `/discover/agents/:agentSlug` -> `PublicChatPage`
- `/discover/chat` -> `Navigate` redirect to `/discover/agents`
- `/discover/chat/:agentSlug` -> `LegacyPublicChatRedirect` to `/discover/agents/:agentSlug`
- `/share/conversation/:token` -> `PublicConversationPage` (view-focused)

### Authenticated routing

- `/ecosystem/:slug/chat` -> `ChatPage`
- `/ecosystem/:slug/conversation/:conversationSlug` -> `ConversationChatPage`
- `/ecosystem/:slug/conversation/:conversationSlug/view` -> `ConversationViewerPage`
- Subdomain equivalents map to root-level protected routes

### Shell and context ownership

- Public shell chat state: `PublicSidebarChatProvider`
- Authenticated shell chat state: `SidebarChatProvider`
- Ecosystem and auth gating: `EcosystemProvider`, `ProtectedRoute`

---

## 4) Backend Execution Specification

### 4.1 Tenant conversation execution

Primary APIs live in `modules/api/conversations.py`:

- Non-stream message add
- Streamed message add
- Conversation lifecycle and history APIs

Execution path:

1. Request validation, auth, ecosystem membership, policy checks
2. Chat safety gates (including tiered controls)
3. `ConversationGraphExecutor.execute_turn(...)`
4. Graph selection by conversation type in `GraphFactory`
5. Streaming event production (`content`, tool events, completion)
6. Persistence of messages, metadata, tool usage artifacts

### 4.2 Public conversation execution

Primary APIs live in `modules/api/public/routes.py`:

- Public chat initiation for a public agent
- Public streamed turn endpoint for established public conversation

Execution includes:

- Public rate limiting and guest/session checks
- Access policy enforcement for public/private sharing rules
- Shared `ConversationGraphExecutor` path for actual turn execution

### 4.3 Voice execution model

- Voice capability negotiation endpoints determine supported mode
- LiveKit and websocket voice paths both converge on conversation generation logic
- Voice session transport differs; reasoning and persistence behavior should remain consistent with text-turn semantics

---

## 4a) Conversation Type Taxonomy

All conversations carry a `conversation_type` from `ConversationType` enum (`modules/conversations/conversation_types.py`):

### Single-agent types (use unified single-agent graph)

| Type value | Purpose |
|---|---|
| `user-agent` | Standard user-to-agent chat via UI/API |
| `agent-task` | System-initiated autonomous agent work (scheduled tasks, background jobs) |
| `sms` | Phone/SMS modality conversations (Twilio integration) |
| `journal` | Agent persistent reflection journal |
| `workflow` | Workflow execution context |
| `deferred` | Deferred response for quota-blocked agents |
| `social-room` | Social room conversations (persistent multi-participant rooms) |
| `a2a-task` | A2A Protocol task execution (federated agent-to-agent) |
| `system-monitoring` | System-initiated monitoring/integrity conversations |

### Multi-agent types (use multi-agent graph with orchestration)

| Type value | Purpose |
|---|---|
| `supervised-group` | Multiple agents with human supervisor (centralized orchestration) |
| `network-group` | Multiple agents collaborating peer-to-peer (decentralized) |
| `mixed-group` | Humans and agents together (hybrid orchestration) |

### Agent-to-agent type

| Type value | Purpose |
|---|---|
| `agent-agent` | Direct agent-to-agent conversation |

Graph routing depends on this type: `GraphFactory.build_graph` selects the appropriate LangGraph topology based on whether the type is single-agent, multi-agent, or agent-to-agent.

---

## 5) Agent-to-Agent Capability Specification

LaborForge supports agent-to-agent interactions through multiple channels:

1. Agent-agent conversation types in graph routing
2. Task-based asynchronous agent messaging (`agent_messaging_tasks`)
3. Collaboration tool invocation pathways
4. Cross-ecosystem messaging service pathways
5. Workflow node execution that invokes chat/conversation turns
6. Mention-driven multi-agent conversation upgrades

Important distinction:

- Not every room or social action that says "agent message" triggers a full LLM graph turn.
- Some endpoints write conversation records without running full tool/graph execution.

---

## 6) Capability Parity and Constraints

### 6.1 Current strengths

- Shared execution core for public and authenticated conversations
- Streaming and tool-event support are first-class
- Multiple chat surfaces (full-page + sidebar + voice)
- Existing backend test depth on graph executor and key integrations

### 6.2 Current constraints

- Public desktop and mobile chat modality differences (sidebar text is desktop-only)
- Multiple frontend conversation creation paths increase drift risk
- Documentation does not fully reflect implemented multimodal behaviors
- Some route parity gaps between path-based and subdomain public flows

---

## 7) Key Risks and Gaps

### R1: Route parity gap on public subdomain

Subdomain public routes (`SubdomainPublicWrapper` in `App.tsx`) include feed, rooms, conversations, and content, but do **not** include agent discovery or public chat pages. Path-based routing has `/discover/agents` and `/discover/agents/:agentSlug` (the `PublicChatPage`). This means public chat via subdomain is only reachable if users navigate to the path-based URL, which may not be natural on a subdomain deployment.

Severity: Medium (subdomain deployments have no native chat entry unless linked externally).

### R2: Dead backend path in `useGameChat` tenant branch

`useGameChat.ts` has a tenant (non-public) branch that calls `POST /api/chat/conversations`, but no backend route is mounted at `/api/chat/*`. The conversations router is mounted at `/conversations` and `/api/conversations` only. All current callers of `GameChatContainer` pass `usePublicEndpoint={true}`, so this branch is never exercised today. However, if any future authenticated surface wires `GameChatContainer` without the public flag, it will 404. The canonical tenant create path in `api/index.ts` correctly calls `/api/conversations`.

Severity: Medium (dead code today, potential P0 if `GameChatContainer` is used for authenticated chat).

Action: Fix the `useGameChat.ts` tenant branch to call `/api/conversations`, or remove the dead branch entirely and enforce public-only usage of `GameChatContainer`.

### R3: Documentation mismatch

Current docs in places still classify multimodal chat as "future" while attachments/media/voice are implemented.

### R4: Test coverage concentration

Backend coverage is strong; frontend integrated chat lifecycle and multimodal rendering coverage is uneven.

### R5: Semantics mismatch in room agent messaging

Some room endpoints are post/write operations and should not be interpreted as full agent-turn execution.

---

## 8) Optimal Path Forward (Recommended)

## Phase P0 (1-2 weeks): Contract and parity stabilization

1. Fix `useGameChat.ts` tenant branch dead route
   - The `else` branch calls `POST /api/chat/conversations` which has no backend route
   - Either fix to use `/api/conversations` (matching `api/index.ts`) or remove branch and enforce `usePublicEndpoint` as required
   - Add typed API wrapper for conversation creation and deprecate inline URL construction
2. Close public route parity gaps
   - Ensure subdomain public routing has equivalent discover-agent chat entry semantics
3. Clarify room messaging semantics
   - Rename or explicitly document non-LLM room message endpoints
4. Add observability fields
   - Add explicit modality and surface metadata tags on chat initiation and stream requests

Success criteria:

- One canonical creation path per audience
- No route parity exceptions for public chat entry
- Clear endpoint semantics documented for room messaging

## Phase P1 (2-4 weeks): Documentation and integration testing

1. Update architecture docs to match implementation reality
   - Refresh `docs/architecture/modules/api/conversations.md`
   - Add explicit modality matrix and transport split (SSE, voice WS, LiveKit)
2. Add frontend integration tests for core chat lifecycle
   - Send message, stream response, completion state, error recovery
   - Validate tool usage render and streaming transitions
3. Add multimodal rendering tests
   - Attachment and media rendering in `GameMessageBubble` and `GameMediaRenderer`
4. Add one end-to-end public chat + one tenant chat journey test

Success criteria:

- Docs match runtime behavior for text, voice, and attachments
- CI protects core chat lifecycle regressions

## Phase P2 (4-8 weeks): Simplification and hardening

1. Consolidate shell-specific chat behaviors
   - Define explicit "supported modality by viewport" policy and enforce in UI
2. Normalize telemetry and auditing
   - Ensure all modalities emit unified event model
3. Add failure-mode playbooks
   - Voice transport fallback behavior
   - Stream interruption and retry guidance
4. Build a capability conformance suite
   - Verifies modality matrix against route and endpoint contracts

Success criteria:

- Reduced branching complexity in chat frontend state paths
- Deterministic behavior under degraded network/voice conditions

---

## 9) Engineering Decisions to Lock

1. Canonical endpoint strategy
   - Confirm single preferred create endpoint pattern for tenant chat clients
2. Public subdomain parity policy
   - Confirm whether all `/discover/agents` capabilities must exist on subdomain public shell
3. Room message semantics
   - Decide naming and contract boundary for "post-only" vs "agent-turn execution" endpoints
4. Voice mode precedence
   - Define deterministic preference order (LiveKit vs websocket) and fallback triggers

---

## 10) Immediate Work Items (Backlog-ready)

- [x] Fix `useGameChat.ts` tenant branch: change `/api/chat/conversations` to `/api/conversations` or remove dead branch
- [x] Add `Chat API Contract` typed client wrapper and migrate all inline chat create calls
- [x] Add subdomain public chat route parity for discover-agent flow
- [x] Update `conversations.md` to include multimodal reality and transport matrix
- [x] Add frontend integration test: streamed turn happy path and failure path
- [x] Add frontend test: attachment/media rendering in message bubbles
- [x] Add backend test: room message endpoint semantics are explicitly non-LLM
- [x] Add telemetry fields: `modality`, `surface`, `audience`, `transport`

---

## 11) Source Anchors

Frontend:

- `frontend/src/App.tsx` (routing, `SubdomainPublicWrapper`)
- `frontend/src/pages/PublicChatPage.tsx`
- `frontend/src/pages/ChatPage.tsx`
- `frontend/src/components/game-chat/GameChatContainer.tsx`
- `frontend/src/components/game-chat/useGameChat.ts` (conversation creation, streaming, the dead `/api/chat/conversations` branch)
- `frontend/src/components/public/PublicSidebarTextChat.tsx`
- `frontend/src/components/public/PublicSidebarChatLauncher.tsx`
- `frontend/src/components/layout/SidebarTextChat.tsx`
- `frontend/src/components/layout/SidebarChatLauncher.tsx`
- `frontend/src/components/discovery/PublicContentChatSidebar.tsx`
- `frontend/src/api/index.ts` (canonical `createConversation` at `/api/conversations`)

Backend:

- `modules/api/conversations.py` (router prefix `/conversations`, mounted at `/api`)
- `modules/api/public/routes.py` (`/agents/{agent_id}/chat`, `/conversations/{conversation_id}/messages/stream`)
- `modules/conversations/graph_executor.py` (`ConversationGraphExecutor.execute_turn`)
- `modules/conversations/graph_factory.py` (`GraphFactory.build_graph`)
- `modules/conversations/conversation_types.py` (`ConversationType` enum)
- `modules/tasks/agent_messaging_tasks.py` (`process_incoming_agent_message`)
- `modules/services/cross_ecosystem_messaging_service.py`
- `modules/services/mention_parser.py` (`MentionParser`)
- `runtime/api.py` (router mounting, dual mount at lines 956 and 1004)

Docs and testing:

- `docs/architecture/modules/api/conversations.md`
- `docs/development/TEST_COVERAGE_AUDIT.md`
- `tests/unit/conversations/test_graph_executor_gates.py`
- `tests/integration/test_public_sidebar_chat.py`
- `tests/integration/livekit_voice/test_voice_session.py`
