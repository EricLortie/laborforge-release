# Live Agent View & the Producer Pattern — Build Spec

**Status:** Draft / proposed
**Date:** 2026-06-20
**Related:** [OPERATING_MODES_EXPANSION.md](OPERATING_MODES_EXPANSION.md) · [CAPABILITY_BASED_TOOL_SURFACING.md](CAPABILITY_BASED_TOOL_SURFACING.md) · [EXTERNAL_COMMS_ROADMAP.md](EXTERNAL_COMMS_ROADMAP.md) · [AGENT_ROOMS.md](AGENT_ROOMS.md)

---

## 0. TL;DR

Build a **watchable live view of an agent operating a computer/browser**, rendered as an artifact in chat — the ChatGPT-agent-mode experience (a viewport you watch + a synced narration of what the agent is doing).

The twist that makes this more than a clone: ChatGPT bakes the presentation into the product. On an agents-as-code platform we make **presentation itself an agent** — a *producer* that subscribes to the raw activity stream and curates what each audience sees. That turns "multiple channels" (operator, end-user, public, audit, supervising agent) from a second system into config.

Architect it as a **fan-out activity bus + a pluggable producer** from day one, but ship it as a **null-producer pass-through** first. Each phase is an independently revertable slice.

**Key realization:** the live "remote desktop" is *not* video/VNC. It's the same screenshots the agent already takes to act, pushed as a cadence of stills, time-synced with the tool-call event log we already stream. The transport and event bus we need **mostly already exist** — see §2.

---

## 1. Background & non-goals

### What ChatGPT agent mode does (the target experience)
- The agent runs on a virtual computer (visual browser + text browser + terminal + file workspace + connectors).
- The chat shows a replay-like pane: a **viewport** (watch it click/scroll/type) + an **activity log** (reasoning + tool + findings), with **confirmation gates**, **takeover** for sensitive input, and **interrupt/stop**.
- Implementation internals are unpublished, but the live view is best understood as **streamed screenshots + a synchronized event log**, not a video codec.

### Why us
- **Separation of doing from presenting.** The worker emits ground truth; how/whether/to-whom it's shown is a *different* competence. Making the presenter an agent is the natural agents-as-code expression of that split.
- **Multi-channel falls out.** Once presentation reads a bus and emits curated streams, additional audiences are additional channels, not additional plumbing.

### Non-goals (v1)
- No true video codec / generic RDP / WebRTC. Stills at 1–2 fps is the target.
- **No new low-level agent capability.** Browser, VM, terminal, screenshot, and computer-control already exist (§2). This is a workflow + presentation layer on top.
- No LLM in the synchronous frame path (cost/latency — see §6).

---

## 2. What already exists (build the delta, not the base)

| Building block | Where | Maturity |
|---|---|---|
| Sandbox / VM provisioning | [modules/api/vm_provisioning.py](../../modules/api/vm_provisioning.py) | prod |
| Computer-control sessions (screenshot/click/type) | [modules/api/computer_control.py](../../modules/api/computer_control.py), [modules/mcp_servers/computer_control/server.py](../../modules/mcp_servers/computer_control/server.py) | prod |
| Browser automation | [modules/mcp_servers/browser/server.py](../../modules/mcp_servers/browser/server.py) (Playwright / Browserbase) | partial — accessibility-tree driven, no screencast |
| Stream event vocabulary | [modules/conversations/stream_events.py](../../modules/conversations/stream_events.py) — string constants (`MESSAGE`, `TOOL_EXECUTING`, `TOOL_USAGE_DETAILS`, `REASONING`, `STREAMING_COMPLETE`, `ERROR`, …) | prod |
| Event emission (the turn generator) | [modules/conversations/graph_executor.py](../../modules/conversations/graph_executor.py) — `execute_turn()` yields dict chunks | prod |
| SSE endpoint | `POST /conversations/{slug}/messages/stream` in [modules/api/conversations.py](../../modules/api/conversations.py) → `StreamingResponse` | prod |
| Frontend SSE parser | `sendConversationMessageStream()` in [frontend/src/api/index.ts](../../frontend/src/api/index.ts) — dispatches `onChunk` / `onMetadata` / `onError` / `onComplete` | prod |
| Artifact system | [frontend/src/components/artifacts/ArtifactRenderer.tsx](../../frontend/src/components/artifacts/ArtifactRenderer.tsx) — `switch(display_type)`; types in [frontend/src/types/artifacts.ts](../../frontend/src/types/artifacts.ts). **Backend emits any `display_type` string; no central enum; unknown → graceful fallback.** | prod |
| **Cross-worker fan-out** | [modules/redis_pubsub.py](../../modules/redis_pubsub.py) (`RedisPubSubManager`) + [modules/api/conversation_websocket.py](../../modules/api/conversation_websocket.py), channel `conversation:{id}:events` | prod |
| Agents-as-code | `imports/packages/agents/{slug}/agent.yaml` (+`manifest.json`) → seeded via [modules/yaml_seeder.py](../../modules/yaml_seeder.py) / [modules/seed_complete_database.py](../../modules/seed_complete_database.py) | prod |
| Capability → job → tool binding | capabilities in agent.yaml (`category.action`), taxonomy at [imports/packages/platform/system/capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml); tools granted via **jobs** (`tool_policy.always_include`); bound at `_get_agent_tools` in [modules/conversations/graph_factory.py](../../modules/conversations/graph_factory.py); matching in [modules/mcp/capability_inference.py](../../modules/mcp/capability_inference.py). **Fail-closed: ungranted tools are structurally absent.** | prod |
| Operating modes (narrow-only) | `OperatingMode` model + [modules/conversations/operating_mode_resolver.py](../../modules/conversations/operating_mode_resolver.py) | prod |
| Tenant isolation pattern (reuse for channel policy) | RLS `SET LOCAL app.ecosystem_id`; `laborforge_app` (RLS) vs `laborforge_admin` (BYPASSRLS); see [modules/conversations/memory_store.py](../../modules/conversations/memory_store.py) | prod |

**Implication:** the bus substrate (Redis pub/sub, per-key channels), the event vocabulary, the artifact contract, and the agent/capability machinery are all already in production. The genuinely new work is (a) a **named activity channel + a tap**, (b) a **frame cadence**, (c) a **`live_viewport` artifact**, and (d) the **producer role + channel/policy model**.

---

## 3. Architecture

```
Worker agent(s)  ──▶  RAW ACTIVITY BUS  ──▶  Producer agent  ──▶  CHANNELS  ──▶  Surfaces
 (frames, actions,     append-only,          curate · redact      output×audience   chat artifact,
  reasoning, state)    fan-out, persisted     · broker            ×policy           /discover, audit,
                       (source of truth)      (optional)                            agent-subscriber
        ◀──────────────────────  interaction (approve · take over · redirect), brokered per channel
```

### 3.1 Raw activity bus — source of truth
- **Append-only**, fan-out-able, replayable. It is the canonical record; the producer's output is an *edit*, never the record.
- **Reuse:** `redis_pubsub.py` already does cross-worker fan-out. Add a new channel namespace **`session:{session_id}:activity`** distinct from the existing `conversation:{id}:events`.
- **The tap:** wrap the `execute_turn()` generator (or the SSE `generate()` in `conversations.py`) with a pass-through that publishes each yielded chunk to the bus *before* re-yielding to the direct SSE consumer. The operator's direct SSE path keeps zero added latency; the bus is an async copy.
- **Persistence (later slice):** an `activity_events` table for replay/audit. **v0 is ephemeral (Redis only) to avoid a migration from a worktree** — see §8 gotcha.

### 3.2 Event-schema additions
Extend `stream_events.py` in the existing string-constant idiom (mirror in `frontend/src/types/streaming.ts` — sync is manual today):

| New constant | Payload | Purpose |
|---|---|---|
| `VIEWPORT_FRAME` | `{frame_ref, w, h, ts, source}` | a still (URL/blob ref, **not** inline base64 in the hot path) |
| `AGENT_ACTION` | `{action, target, coords?, element?, ts}` | spatial metadata for overlay (click/type/scroll) — today's `tool_executing` lacks coords |
| `AGENT_STATE` | `{status: working|blocked|waiting, detail}` | drives "stuck on CAPTCHA"-type cues |
| `INTERACTION_REQUEST` | `{kind: confirm|takeover|choice, prompt, options?}` | producer→human asks, routed per channel |

### 3.3 Frame source
- v0/v1: cadence loop (1–2 fps) calling existing `request_screenshot` (computer-control) or a Playwright/CDP screenshot, published as `VIEWPORT_FRAME`. **Only while a watcher is attached** (don't render frames nobody is watching).
- Frames stored as references (object store / data URL with retention), not streamed inline through Redis.

### 3.4 The producer agent (presentation director)
> **Naming:** we keep your term *producer* for the role, but the agent **package slug is `presentation-producer`** — the slug `producer` is already taken by the video/OBS/DaVinci agent at [imports/packages/agents/producer/agent.yaml](../../imports/packages/agents/producer/agent.yaml). Capability domain is **`presentation.*`**.

- **Declared as code** like any agent: `imports/packages/agents/presentation-producer/agent.yaml` + `manifest.json`.
- **Capabilities** (new taxonomy entries under `presentation:`):
  - `presentation.direct` — subscribe to the bus + compose a channel's edit (altitude, narration, cutting).
  - `presentation.broker` — issue `INTERACTION_REQUEST`s and route human input back to the worker.
  - `presentation.broadcast` — write to public/`discover` channels (higher privilege, gated).
- **Tools via a job** (job-first architecture — agents don't carry direct tool lists): new `imports/packages/jobs/presentation-director/job.yaml` with `required_capabilities: [presentation.*]` and `tool_policy.always_include: [subscribe_activity, emit_to_channel, request_confirmation, request_takeover]`. Tools live in a **new MCP server** `modules/mcp_servers/presentation/` (needs its own container build — §8).
- **Optional & degradable:** if no producer is bound (or it's disabled), the system falls back to **null pass-through**: raw bus → single operator channel → viewport. **v0 is exactly this.**
- **Mode-aware:** reuse `OperatingMode` to vary posture (e.g. a `broadcast` mode = rich narration; a `quiet` mode = minimal). Modes only narrow.
- **Model discipline:** narration runs on a cheap tier via the mode's `model_tier` — **do not hardcode a model id** (per platform rule). Narrate per *meaningful step* or on a cadence, batched.

### 3.5 Channels = `output × audience × policy`
A channel descriptor (new lightweight model/record):

```
{ channel_id, audience: operator|end_user|public|audit|agent,
  surface: chat_artifact|discover|audit_log|agent_subscriber,
  read_policy, redaction_policy, write_policy /* interaction rights */ }
```

- **Read + redaction enforced deterministically *below* the generative producer**, fail-closed, reusing the RLS idiom (an `app.channel_id` context analogous to `app.ecosystem_id`; the producer *proposes* the edit, a non-LLM gate *enforces* what each channel may contain). A buggy/hallucinating producer must not be able to leak a password frame to the public channel.
- **Write policy = per-channel interaction rights:** operator may `take_over`/`stop`; end-user may `approve`; public is watch-only. The producer brokers; policy gates.

### 3.6 Surfaces
- **`live_viewport` artifact** (new `display_type`) — renders the frame sequence + a thin overlay canvas (cursor/highlight) + the activity log + controls. **4 touchpoints:** add to the `DisplayType` union ([artifacts.ts](../../frontend/src/types/artifacts.ts)), a `case` in [ArtifactRenderer.tsx](../../frontend/src/components/artifacts/ArtifactRenderer.tsx), a new `LiveViewportArtifact.tsx` component, and a backend producer that emits the artifact. (Backend takes any `display_type` string, so contract friction is near-zero.)
- **`/discover` public channel** (later) — broadcast/highlight-reel; ties to the public discovery surface.
- **Audit channel** — a **deterministic** structured projection (no pixels, no LLM) for compliance/replay.
- **Agent-subscriber channel** — a supervisor/orchestrator agent subscribes to a *curated* worker stream (the same `subscribe_activity` tool). This unifies "present to a human" and "present to a supervising agent."

### 3.7 Interaction return path
Confirm/takeover/redirect flow channel → producer → worker. Reuse existing approval/escalation primitives (`request_approval`, human-interaction MCP) behind the new `INTERACTION_REQUEST` event. **Takeover** hands the human the *same* computer-control/browser session (security-sensitive — §6).

---

## 4. Build map (delta → files)

| Component | Change | Primary files |
|---|---|---|
| Bus tap | publish each `execute_turn` yield to `session:{id}:activity` | [graph_executor.py](../../modules/conversations/graph_executor.py) / [conversations.py](../../modules/api/conversations.py) `generate()`, [redis_pubsub.py](../../modules/redis_pubsub.py) |
| Event types | add `VIEWPORT_FRAME`, `AGENT_ACTION`, `AGENT_STATE`, `INTERACTION_REQUEST` | [stream_events.py](../../modules/conversations/stream_events.py) + [streaming.ts](../../frontend/src/types/streaming.ts) |
| Frame cadence | screencast loop while watcher attached | [computer_control/server.py](../../modules/mcp_servers/computer_control/server.py) / [browser/server.py](../../modules/mcp_servers/browser/server.py) |
| `live_viewport` artifact | union + case + component + backend emitter | [artifacts.ts](../../frontend/src/types/artifacts.ts), [ArtifactRenderer.tsx](../../frontend/src/components/artifacts/ArtifactRenderer.tsx), new `LiveViewportArtifact.tsx` |
| Producer agent | package + capability taxonomy + job | new `imports/packages/agents/presentation-producer/`, [capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml), new `imports/packages/jobs/presentation-director/job.yaml` |
| Producer tools | new MCP server (`subscribe_activity`, `emit_to_channel`, `request_*`) | new `modules/mcp_servers/presentation/` |
| Channel model + policy gate | descriptor + fail-closed enforcement | new `modules/conversations/presentation_channels.py` (RLS migration deferred) |
| Persistence + channel RLS | `activity_events` table + policies | **author on a non-worktree checkout** (§8) |

---

## 5. Phased delivery (revertable slices)

Each phase is its own commit/PR (one logical change — per the repo's commit-granularity rule).

- **v0 — Null producer / bus-shaped pass-through.** Name the bus, tap the executor, add `VIEWPORT_FRAME`, ship the `live_viewport` artifact rendering live frames + the existing tool narration. Single operator channel, producer = identity. *Ephemeral bus (no table) → no migration → mergeable from a worktree.* **Acceptance:** start a browser tool call, watch frames + tool log update live in chat.
- **v1 — Narrating producer, one audience.** Bind the `presentation-producer` agent; it summarizes `AGENT_ACTION`s to the right altitude and drives the activity-log side. **Acceptance:** 40 raw clicks render as "filled out the application," labeled as interpretation, raw still available.
- **v2 — Policy producer, two channels.** Add the channel descriptor + deterministic redaction/visibility gate (RLS-style). Operator firehose vs end-user curated/redacted feed. **Acceptance:** password-field frames suppressed on the end-user channel but present on operator; enforced below the LLM.
- **v3 — Multi-surface + agent audience.** `/discover` broadcast channel, deterministic audit projection, supervisor-agent subscriber, multi-worker composition into one view. **Acceptance:** a supervisor agent reacts to a worker's curated stream; a public highlight channel renders on `/discover`.

---

## 6. Security & trust

The producer sits where redaction happens — a **privileged truth-mediator**. Three guardrails, all matching existing platform patterns:

1. **Raw bus stays source of truth and is retained.** Producer output is an edit, never the record (faithful-reporting ethos; also yields replay/audit for free).
2. **Per-channel policy enforced deterministically below the generative producer, fail-closed** (RLS idiom: missing context → zero exposure). The LLM never decides redaction by vibes.
3. **No LLM in the synchronous frame path.** Frames go direct to the operator; narration is async, batched, cheap-tier.

Plus: **takeover handoff** transfers session ownership so the human drives the same sandbox; credential entry must stay out of the agent's view/log (tie to the credential-architecture "never log secrets" rule), and frames during takeover may need suppression on non-operator channels. **Tenant isolation:** channels never cross `ecosystem_id`; reuse `X-Ecosystem-ID` + RLS.

---

## 7. Cost & latency budget
- Direct operator frame path: **0 added latency** (bus is an async copy).
- Narration: per-meaningful-step or N-second cadence, batched, `model_tier`-selected (not hardcoded).
- Frames: references not inline base64; cadence cap; **produce only while a watcher is attached**.

---

## 8. Open decisions (need operator input)
1. **Bus transport & persistence:** Redis pub/sub (ephemeral, exists) for v0 + an `activity_events` table later, or Redis Streams (built-in retention) from the start?
2. **Producer placement:** a platform-service agent in `admin` (cascades to all ecosystems) vs per-ecosystem director?
3. **Narration tier:** which `model_tier` for the producer (must come from the tier system, not a pinned model id)?
4. **Frame storage & retention:** object store vs data URLs; how long to keep.
5. **Takeover security depth** for v2/v3 (session-ownership transfer model).

## 9. Non-obvious gotchas (from the codebase)
- **`redis_pubsub` already gives cross-worker fan-out** — the bus is mostly "name a channel + tap the executor," not greenfield.
- **Backend emits any `display_type` string** (no central enum); the frontend `default` case is graceful → `live_viewport` is low-friction.
- **Migrations from a worktree are a merge-blocker** (stale `down_revision` → multiple-heads). Author `activity_events` + channel-RLS migrations on a non-worktree checkout, or keep v0 ephemeral.
- **MCP container staleness** — the new `presentation` MCP server (and any module it imports) needs its own `docker compose build` + `up -d`.
- **Naming collision** — `imports/packages/agents/producer/` is the video/OBS/DaVinci agent; use slug `presentation-producer`.
- **Agents get tools via jobs, not direct `tools:` lists** — declare `presentation.*` capabilities, grant tools through the `presentation-director` job.
