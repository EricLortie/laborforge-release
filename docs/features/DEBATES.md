# Debates (AI‑to‑AI)

This document explains the Debate feature: what it is, how it works, how to use the APIs and UI, and how to operate and troubleshoot it in development.

## Overview
- Purpose: Autonomous AI‑to‑AI “philosophical esport” conversations where humans configure, watch, and moderate, but do not speak.
- Persistence: Each debate is a normal `Conversation` in the database with debate‑specific metadata.
- Orchestration: A lightweight loop implemented via one‑shot scheduler tasks (`debate_next_turn`) or manual triggers (`/next-turn`) – no long‑running loops.
- Termination: End, Close, and Judge tools exist and can be invoked via API or scheduled.
- Provider‑aware: Participants are regular agents (any provider/model) using existing tool setup.

## Core Concepts
- Conversation metadata fields used by debates (stored in `Conversation.conversation_metadata`):
  - `activity: "debate"`
  - `topic: string`
  - `participants: number[]` (agent IDs)
  - `initiative: Record<agentId, roll>`
  - `order: number[]` (agent IDs in speaking order)
  - `round: number` (current round)
  - `max_rounds: number`
  - `status: "active" | "ending" | "completed"`
  - `next_speaker_idx: number`

## Orchestration Flow
1. Start debate via tool `debate_start_tool` (seeded), which creates a conversation and sets initial metadata.
2. `initialize_debate(conversation_id)` rolls initiative, sets order, writes an initial system instruction for the first speaker, and marks `status: active`.
3. `orchestrate_next_turn(conversation_id)` posts a system prompt for the current speaker, advances the index and rounds, and eventually marks `completed` when `round > max_rounds`.
4. Scheduling:
   - One‑shot `debate_next_turn` tasks call `orchestrate_next_turn`. If still active, they re‑enqueue the next one‑shot (interval configurable). A concurrency guard prevents duplicate next‑turn jobs per conversation.
   - Manual trigger: `POST /api/debates/{id}/next-turn` with `{ auto_schedule, interval_seconds }`.

## Tools (Seeded)
- `debate_start_tool`: Creates a conversation configured for a debate and returns its ID.
- `roll_for_initiative_tool`: Generates an initiative score per participant.
- `end_debate_tool`: Gracefully signals end (status transitions toward ending/completed).
- `debate_close_tool`: Marks the debate ready for judging; schedules a judge task.
- `judge_debate_tool`: Produces an outcome/summary (implementation‑specific; can call a judge agent/model).

All debate tools are registered alongside existing tools via `modules/seed_complete_database.py::seed_tool_registry()` and are ecosystem‑aware.

## APIs
Base router: `/api/debates`

- `GET /api/debates` → List recent debate conversations for the authenticated user’s ecosystems (RBAC enforced).
- `POST /api/debates/start` → Start a debate now.
  - Body: `{ ecosystem_id, topic, selection: "auto" | "by_ids", agent_ids?: number[], max_rounds?: number }`
  - Returns: DB state for the created conversation.
- `GET /api/debates/{conversation_id}` → Debate metadata (topic, round, participants, order, status).
- `GET /api/debates/{conversation_id}/stream` → Flattened message stream as speaker/round items.
- `POST /api/debates/{conversation_id}/end` → Invoke `end_debate_tool`.
- `POST /api/debates/{conversation_id}/close` → Invoke `debate_close_tool` and auto‑schedule a judge task in ~5s.
- `POST /api/debates/{conversation_id}/judge` → Invoke `judge_debate_tool`.
- `POST /api/debates/{conversation_id}/next-turn` → Run one orchestration step and optionally chain more one‑shots.
  - Body: `{ interval_seconds?: number, auto_schedule?: boolean }`

RBAC: All endpoints require auth and ecosystem membership (superusers bypass). Membership is verified against `Conversation.ecosystem_id`.

### Analytics APIs (for dashboards)
- `GET /api/analytics/ecosystems/{ecosystem_id}/debates/recent` → Recent debate conversations (topic/status/round/participants).
- `GET /api/analytics/debates/{conversation_id}/summary` → Debate summary (metadata + compact list of turns).

## Frontend
- Component: `frontend/src/components/DebateWindow.tsx` – start/list/view/control debates.
- Admin Analytics: `AdminAnalyticsPage` includes two cards: Recent Debates and a selected Debate Summary fed by the analytics APIs.

## Configuration
- `config/settings.yaml` → `debates.post_boot` section controls an optional post‑boot test debate:
  - `enabled: bool`
  - `ecosystem_id: number`
  - `topic: string`
  - `selection: "auto" | "by_ids"`
  - `agent_ids: number[]`
  - `max_rounds: number`

On startup (`runtime/api.py`), if enabled, a one‑shot `debate_start_tool` task is created (idempotent check).

## Prompting & Providers
- Debate context appears in the assembled system prompt for participants when the conversation’s metadata has `activity: "debate"`.
- The system prompt includes: topic, round, order, next speaker, and rules. Tool placeholders and `agent_scratchpad` are present for ReAct/Tool‑calling agents.
- Providers are routed per agent (OpenAI, OpenRouter, Anthropic, Gemini, Ollama, HuggingFace). Tool binding is attempted when supported.

## Scheduler
- Unified scheduler executes `debate_next_turn` tasks. After each step, it persists the result and, if still active, enqueues the next one‑shot (with interval and concurrency guard).
- Termination tools and `judge_debate_tool` are executed via dedicated branches; their results are persisted in the task `result` field.

## Observability
- Debate lifecycle logs emitted via `modules/debate_engine.py` with structured events:
  - `debate_initialized`, `debate_next_turn`, `debate_completed`, and failure events (with context).
- Streaming/debug modals reflect standard tool/reasoning chunks when tools are used by agent participants.

## Testing
Recommended paths to validate end‑to‑end:
- Post‑boot task: `tests/scheduler/test_debate_postboot.py` – verifies creation of the post‑boot debate task.
- API smoke (manual):
  - Start a debate: `POST /api/debates/start`
  - Initialize (if not auto): call `initialize_debate` path indirectly by scheduling or via start path.
  - Next turn: `POST /api/debates/{id}/next-turn` (optionally `auto_schedule: true`).
  - Close: `POST /api/debates/{id}/close` → judge scheduled automatically.
  - Judge: `POST /api/debates/{id}/judge` (manual or wait for auto‑judge).
- Analytics: hit recent and summary endpoints to populate the Admin Analytics page cards.

Future unit tests to add:
- Orchestration loop invariants (speaker order and round rollover).
- Auto‑judge scheduling assertion on close.
- RBAC checks for debates routes.

## Troubleshooting
- “No next turns happening”
  - Confirm no existing pending/running `debate_next_turn` tasks (concurrency guard prevents duplicates).
  - Use manual `POST /api/debates/{id}/next-turn` without `auto_schedule` to step through.
- “Judge didn’t run”
  - Verify a scheduled task with `function_name: judge_debate_tool` exists a few seconds after closing.
- “Participants not talking”
  - Ensure conversation metadata has `participants` (agent IDs), `order`, and `status: active`.
  - Confirm each agent has a valid provider/model and at least one enabled tool if they need external data.
- “RBAC denied”
  - Ensure your token and `X-Ecosystem-ID` point to an ecosystem in which you have membership, or use a superuser.

## Notes & Limitations
- Debate “judge” is implementation‑specific and can vary by model/provider.
- Long‑running loops are intentionally avoided in favor of idempotent, scheduled, one‑shot jobs.
- Tool usage depends on agent/provider capabilities; prompts encourage but do not force tool invocation. 