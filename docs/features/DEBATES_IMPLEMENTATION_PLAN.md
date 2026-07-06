# Debates: Agent‑to‑Agent Orchestration Plan

## Overview
Debates are a first‑class agent‑to‑agent activity. A scheduled task triggers an Orchestrator agent to initiate a debate between two agents selected for a given ecosystem and topic. The flow uses LangChain tool‑calling where possible, falls back to ReAct when needed, and records structured events and analytics.

## Goals
- Dynamically select two eligible agents in an ecosystem and start a debate on a topic.
- Drive the flow through tools: `debate_start_tool` and `roll_for_initiative_tool`.
- Orchestrator coordinates: announces topic, collects initiative rolls, sets speaking order, and manages rounds.
- Multi‑tenant aware: system → ecosystem → agent configuration and permissions.
- Testable end‑to‑end via scheduled tasks and API endpoints.

## Key Components
- Backend API: `modules/api/debates.py` (list/start/stream and debate state queries)
- Orchestrator flow: `modules/debate_engine.py` (controller), `modules/langchain_agents.py` (tool agents)
- Tools: `modules/langchain_tools.py` + registry (`modules/tool_registry_manager.py`)
- Scheduler: `modules/scheduler.py` and `modules/api/scheduler.py` to create/trigger debate tasks
- Conversations: `modules/api/conversations.py` for message streaming and memory
- Logging: `modules/logging_utils.py`, analytics in `modules/analytics.py`
- Frontend: activity block in prompt editor and debate viewer (stream + controls)

## Data Model & Config
- Conversation
  - `conversation_metadata` keys: `activity: 'debate'`, `topic`, `participants: [agent_id, agent_id]`, `orchestrator_agent_id`, `round`, `max_rounds`, `initiative: {agent_id: roll}`, `order: [agent_id, agent_id]`, `status: 'pending'|'active'|'completed'`.
- Task (scheduled)
  - `task_type: 'system'`, `category: 'workflow'`, `action_type: 'debate_start'`, `function_name: 'debate_start_tool'`, `function_params: {ecosystem_id, topic, selection: 'auto'|'by_ids', agent_ids?: [a,b], max_rounds}`.
- Tool registry entries
  - `debate_start_tool` (system/ecosystem enabled), `roll_for_initiative_tool` (system/ecosystem enabled)
  - Permission level: orchestrator‑only for `debate_start_tool`; any debate participant for `roll_for_initiative_tool`.

## Tools
- debate_start_tool
  - Purpose: choose two agents for a debate and open an orchestrated conversation thread.
  - Inputs: `{ ecosystem_id: int, topic: str, selection?: 'auto'|'by_ids', agent_ids?: [int,int], max_rounds?: int }`
  - Output: `{ conversation_id: int, orchestrator_agent_id: int, participants: [int,int], topic: str, max_rounds: int }`
  - Behavior: if `selection == auto`, query eligible agents from `modules.models.Agent` filtered by ecosystem, status, and capability tags (optional). Creates a new conversation with `activity = 'debate'` and an initial message to the orchestrator to kick off the flow.
- roll_for_initiative_tool
  - Purpose: produce a random integer per agent in [0,100].
  - Inputs: `{ agent_id: int, seed?: int }`
  - Output: `{ agent_id: int, roll: int }`
  - Behavior: cryptographically safe randomness not required; use `secrets.randbelow(101)`; log usage and attach to conversation metadata.

## Orchestrator Flow
1. Scheduled task invokes `debate_start_tool` (via `modules/scheduler.py` custom task execution) with ecosystem/topic.
2. Tool returns `conversation_id`, participants, `max_rounds`.
3. Orchestrator agent posts system message: announce topic and ask each participant to call `roll_for_initiative_tool` and return the roll result.
4. Participants respond (via normal chat route) using tool‑calling or ReAct prompting to call `roll_for_initiative_tool` and reply with the roll.
5. Orchestrator aggregates rolls, sets order, and informs the first speaker with the debate rules and round time/token budget.
6. Rounds proceed: orchestrator alternates turns; each turn the speaker replies. Optionally provide a lightweight `judge` observer (future) to summarize and track points.
7. Completion: after `max_rounds` each, orchestrator posts a wrap‑up message and marks conversation `status='completed'` with summary in metadata.

## LangChain Integration
- Agent choice:
  - Use `create_openai_tools_agent` for providers supporting tools; otherwise `create_tool_calling_agent`; fall back to `create_react_agent`.
  - Ensure tools bound via `llm.bind_tools(self.tools)` when available.
- Prompting:
  - Add an Activity section in prompts: `ACTIVITY: DEBATE`. Include concise rules and tool instructions. Expose tools list (`{tools}`, `{tool_names}`) and ensure `{agent_scratchpad}` for ReAct.
- Memory:
  - Use `ConversationBufferWindowMemory` with `output_key='output'`. Debate metadata is kept on `Conversation.conversation_metadata` and updated between turns.

## Scheduler Hook
- Add system task template: `debate_start` with cron or on‑demand trigger via `modules/api/scheduler.py`.
- Execution path in `modules/scheduler.py::_execute_custom_task`:
  - When `function_name == 'debate_start_tool'`, call the registered tool implementation; returns IDs; log and store `task.result` JSON.

## Tool Registry
- Register tools in DB via `scripts/seed_tool_registry.py` and expose via `EnhancedToolRegistryManager` so that agents can see and call them like other tools.
- Add canonical IDs: `debate_start_tool`, `roll_for_initiative_tool` to `modules/langchain_tools.py::get_available_tools()` and `get_tools_by_names()`.

## API Extensions
- `modules/api/debates.py`
  - POST `/debates/start` → invoke scheduler to run `debate_start_tool` now (optional).
  - GET `/debates/{id}` → return session state (participants, topic, rounds, order, status).
  - GET `/debates/{id}/stream` → stream chunks by reading conversation messages and mapping to speaker/round.

## Frontend
- Prompt Editor: new Activity block for Debates.
  - Fields: subject/topic, max rounds, auto/explicit participants, orchestrator agent.
  - Adds system additions to prompts for orchestrator and participants.
- Debate Viewer: timeline with rounds, speaker badges, initiative rolls, and live stream; link to source conversation.

## Testing Plan
- Unit
  - Tools: deterministic initiative with seed; validate output schema.
  - Selection: auto‑select filters eligible agents in ecosystem; respects disabled agents.
- Integration
  - Scheduler triggers `debate_start_tool` and creates conversation + initial message.
  - Participants call `roll_for_initiative_tool` via agent run; orchestrator computes order.
  - Multi‑provider: OpenRouter/Gemini tools path vs. HF/Ollama ReAct path.
- API/E2E
  - Start debate via API and observe stream over rounds; ensure completion marks metadata.
  - Error paths: missing API keys; zero eligible agents; tie on initiative → reroll.

## Observability
- Structured logs per event: `debate_started`, `initiative_requested`, `initiative_received`, `order_set`, `round_started`, `round_completed`, `debate_completed`.
- Metrics: time to first turn, rounds completed, tool latency distribution, failure categorization.

## Migration/Seeding
- Add tool registry entries and ecosystem enables.
- Optional seed: a daily cron debate in admin ecosystem to validate post‑boot.

## Phased Delivery
1) Tools + registry + tests
2) Orchestrator prompts + initiative loop
3) API endpoints + scheduler glue
4) Frontend activity block + viewer
5) Judge/Scoring (future)

## Risks & Mitigations
- Tool‑calling variance across providers → fallback to ReAct + explicit tool instructions.
- Streaming variability → reuse unified streaming manager; buffer for HF if no streaming.
- Multi‑tenant permissions → restrict debate_start_tool to orchestrator/system roles at ecosystem scope.

## Open Questions
- How to persist per‑debate scoring/judging? Add `Debate` table or piggyback on conversation metadata.
- Tie‑break policy for equal initiative (reroll vs. coin flip)? Default reroll. 

## A2A vs. MCP and Provider Interop
- Agent‑to‑Agent (A2A) in this system is our internal conversation/message protocol over the existing `/api/conversations` flow with streaming, memory, analytics, and multi‑tenancy. It is provider‑agnostic and works with OpenAI, OpenRouter, Anthropic, Gemini, HF, and Ollama via our adapters.
- Model Context Protocol (MCP) is a standard for exposing/consuming external tool servers. It is not tied to any single LLM provider. We can adopt MCP to host or consume tools (repos, files, browsers) and surface them through our tool registry. Agents from any provider can call MCP‑backed tools through our LangChain tool interface.
- Interchange: keep A2A as the transport for inter‑agent messages; use MCP for tool backends where useful. Providers do not limit A2A or MCP usage; provider adapters ensure tool‑calling or ReAct prompts function as expected.

## Provider Logic Loop (Interoperability)
- Capability routing: detect function‑calling/tool‑use vs ReAct per provider+model; bind tools when supported; fallback to ReAct otherwise.
- Streaming: reuse unified streaming adapters (OpenAI/Anthropic/Gemini/Ollama/OpenRouter/HF). Non‑streaming providers use invoke+progress buffer.
- Multi‑tenant: ecosystem‑aware API key retrieval for tools and providers; never hardcode.
- Tool visibility: register `debate_start_tool`, `roll_for_initiative_tool`, `end_debate_tool`, `debate_close_tool` in the registry; expose per ecosystem/agent settings to control availability.

## LangGraph Orchestration Details
- State schema stored in `Conversation.conversation_metadata` under `graph_state` and top‑level keys:
  - `activity: 'debate'`, `topic`, `participants`, `orchestrator_agent_id`, `round`, `max_rounds`, `initiative`, `order`, `status`, `termination`, `judge_task_id`, `summary`, `graph_state: { node, step, retries }`.
- Nodes (suggested):
  - `init`: validate inputs, create conversation metadata, emit `debate_started`.
  - `request_initiative`: orchestrator requests both participants roll.
  - `collect_initiative`: wait/parse participant replies; on tie → `request_initiative`.
  - `set_order`: compute speaking order, emit event, message first speaker with rules.
  - `turn_loop`: composite loop
    - `speaker_turn`: call participant agent; ensure tool access and token/time budgets.
    - `check_termination`: end conditions: end_debate_tool accepted; no‑new‑arguments heuristic; max_rounds/time/token exceeded; joint consent.
    - `swap_or_end`: if continue, swap speaker; else → `close`.
  - `close`: orchestrator summary → `debate_close_tool` → schedule judge → `done`.
- Guards & retries: node idempotency; re‑entrancy on network/provider failures; exponential backoff for tool errors.
- Implementation pattern: LangGraph nodes call our LangChain agents with bound tools; graph transitions on explicit tool outputs and guards derived from conversation metadata.

## Termination Tools and Judge Scheduling
- `end_debate_tool`
  - Inputs: `{ conversation_id: int, agent_id: int, reason?: str }`
  - Output: `{ accepted: bool, policy_reason?: str }`
  - Behavior: participant proposes termination; orchestrator policy decides; records `termination` in metadata.
- `debate_close_tool`
  - Inputs: `{ conversation_id: int, reason?: str }`
  - Output: `{ closed: true, judge_task_id: str }`
  - Behavior: sets `status='completed'`, writes final summary scaffold, creates a scheduled task for the Judge with `{conversation_id, topic, participants}` and returns `judge_task_id`.
- `judge_debate_tool` (scheduled)
  - Inputs: `{ conversation_id: int }`
  - Output: `{ verdict: {...}, scores: {...}, rationale: str, summary: str }`
  - Behavior: Judge agent reads the conversation, produces a verdict, posts a final message, and updates conversation metadata with structured results.

## Expanded Testing Details
- Unit
  - Tool schemas: strict Pydantic validation; seeded RNG for initiative; policy acceptance for `end_debate_tool`.
  - Metadata transitions: functions to update `graph_state`, `termination`, `order`, `round` are pure and idempotent.
- Integration
  - LangGraph execution: simulate participant turns; termination via tool; ensure retries and idempotent writes.
  - Provider matrix: tool‑calling (OpenRouter/Gemini/OpenAI) vs ReAct (HF/Ollama) paths both reach `close`.
  - Scheduler: `debate_close_tool` creates Judge task; Judge runs and writes verdict.
- API/E2E
  - POST `/debates/start` starts or schedules; GET `/debates/{id}` returns conversation+metadata; stream shows round progression; end via in‑chat `end_debate_tool`.
  - Multi‑tenancy: isolation across ecosystems; orchestrator/participant permissions enforced via registry.

## Implementation Notes
- Registry seeding: add four tools, enable at ecosystem level for admin; agent‑level toggles for participants and orchestrator.
- Prompt additions: Activity block injected for orchestrator and participants (compact rules, tool usage guidance, termination policy, and safety prompts).
- Observability: event categories for debate lifecycle; correlation IDs per debate; cost and latency per round; error normalization across providers.
- Roll ties: reroll up to N attempts; fallback coin flip; configurable via ecosystem settings. 

## Phased Development Plan

### Phase 0 – Bootstrap & Post‑Boot Test Debate (Flag‑gated)
- Config
  - Add flag in `config/settings.yaml` (and env override) e.g., `debates.post_boot.enabled: true`, `debates.post_boot.topic`, `debates.post_boot.ecosystem_id`, `debates.post_boot.selection: auto|by_ids`, `debates.post_boot.agent_ids?: [a,b]`.
- Seeding/Launch Hook
  - During database seeding or app bootstrap (when scheduler is ready), if flag enabled, create a one‑shot scheduled task to invoke `debate_start_tool` immediately.
  - Task payload example:
    - `function_name: 'debate_start_tool'`
    - `function_params: { ecosystem_id: 1, topic: "[TEST] Post‑boot validation debate", selection: "auto", max_rounds: 3 }`
    - `task_type: 'system'`, `category: 'workflow'`, `priority: 'normal'`
  - Ensure idempotency: if a task with same fingerprint exists in last N minutes, skip creating.
- Acceptance Criteria
  - After boot, the scheduler logs a started test debate; a conversation with `activity='debate'` is created; orchestrator posts the opening message.
  - This path is fully no‑op when flag is disabled.

### Phase 1 – Core Tools & Registry
- Implement LangChain tools and register in tool registry
  - `debate_start_tool`, `roll_for_initiative_tool`, `end_debate_tool`, `debate_close_tool`.
  - Ecosystem‑level enabling for admin; orchestrator/participants agent‑level toggles.
- Unit tests with strict schemas and seeded randomness for initiative.
- Acceptance Criteria
  - Tools load via `get_tools_by_names`, are visible to agents, and pass unit tests.

### Phase 2 – LangGraph Skeleton and Metadata Wiring
- Create LangGraph graph with nodes: `init`, `request_initiative`, `collect_initiative`, `set_order`, `turn_loop` (with `speaker_turn`, `check_termination`, `swap_or_end`), `close`.
- Persist state in `Conversation.conversation_metadata` (`graph_state`, `status`, `round`, etc.).
- Idempotency and retries for each node.
- Acceptance Criteria
  - Graph runs through initiative and one speaking turn; metadata updates are visible via API.

### Phase 3 – Provider Interop & Prompt Activity Block
- Ensure capability routing (tool‑calling vs ReAct) and tool binding across providers.
- Add Debate Activity block content to orchestrator/participant prompts; expose `{tools}`, `{tool_names}`, and `{agent_scratchpad}` for ReAct.
- Acceptance Criteria
  - OpenRouter/Gemini agents call tools; HF/Ollama follow ReAct path; prompts render without missing variables.

### Phase 4 – Scheduler Integration & API Surfaces
- Implement scheduler execution path for `debate_start_tool` and ensure result tracking on `Task.result`.
- Extend `modules/api/debates.py`:
  - POST `/debates/start` to trigger immediate debate (optionally via scheduler).
  - GET `/debates/{id}` returns conversation + metadata snapshot.
  - GET `/debates/{id}/stream` proxies conversation stream with debate annotations.
- Acceptance Criteria
  - Debates can be started via API and scheduler; basic state endpoints work.

### Phase 5 – Open‑Ended Termination & Closing
- Implement `end_debate_tool` proposal path and orchestrator policy checks.
- Implement `debate_close_tool` to finalize, mark conversation completed, and schedule Judge task.
- Acceptance Criteria
  - Participants can end via tool; orchestrator can accept and close; judge task is created and visible in scheduler.

### Phase 6 – Judge Task & Verdict
- Implement `judge_debate_tool` as a scheduled function; Judge agent summarizes, scores, and posts verdict.
- Store verdict and scores in `conversation_metadata.summary` and/or a dedicated structure.
- Acceptance Criteria
  - Judge runs after close, adds final message, and stores structured verdict.

### Phase 7 – Frontend: Activity Block & Viewer
- Prompt Editor: add Debate Activity block with inputs (topic, max rounds, selection, agents, orchestrator).
- Debate Viewer: round timeline, initiative rolls, speaker badges, live stream; link to source conversation.
- Acceptance Criteria
  - Admin can configure debate prompts and view a running debate stream with clear state indicators.

### Phase 8 – Observability, QA, and Matrix Tests
- Structured event logging for debate lifecycle; metrics for latency/cost and turn counts.
- Test matrix across providers; simulate non‑streaming and failure conditions.
- Acceptance Criteria
  - E2E tests pass across providers; logs provide actionable traces; no tenant bleed‑through.

## Rollout & Ops
- Feature flag default: disabled in production until validated.
- Canary: enable in admin ecosystem only; monitor costs and latencies.
- Backout: disable flag to stop post‑boot scheduling; tools remain registered but can be disabled at ecosystem level. 