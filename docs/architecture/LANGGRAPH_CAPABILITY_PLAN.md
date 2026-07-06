# LangGraph capability plan — six items, agents-as-code shaped

Status: draft. Author: Claude (assistant). Last updated: 2026-05-29.

## What this plan is, and isn't

This plan surfaces six LangGraph capabilities the platform either underuses
or hasn't exposed to authors. **It is not** a re-architecture — every item
either wires up something the codebase already declares but doesn't
enforce, or layers an opt-in mode on top of existing graph factory paths.

Two non-negotiables run through every item:

1. **Agents do agent work.** When a behavior can be expressed as
   *agent + tool + cascading policy*, that's how we ship it. Bespoke
   FastAPI endpoints, hardcoded Python services, and one-off scripts are
   the exception. Each item below specifies the agents-as-code surface
   (YAML, MCP tool, job template, conversation pattern) before any new
   imperative Python.
2. **Cascading config of creds + models must keep working.** Every
   feature touches an LLM call through `get_llm_client()` /
   `unified_model_resolver`, never raw provider SDKs. Every credential
   touch goes through `UnifiedCredentialService`. Per-ecosystem +
   per-agent overrides must continue to flow through `cascading_config`
   without bespoke escape hatches.

The ordering below matches my prior recommendation: lowest-risk,
highest-ROI work first; the biggest lift (Deep Agent mode + thread
continuity, item 4) sits in the middle so we earn the credibility on
items 1-3 before taking it on.

---

## Item 1 — Enforce `approval_required` from MCP tool decorator metadata

### Goal
Make `@mcp_tool(approval_required=True, approval_tags=[...])` at
`modules/mcp_servers/_framework/decorators.py:53` actually halt
execution at call time, route through the approval gate, and resume
from the same checkpoint after operator decision. The flag is
declared but documented as metadata-only ("Until that dispatcher hook
is wired in (deferred follow-up), this flag is purely declarative").

### Why first
Smallest blast radius, highest immediate utility, removes a documented
TODO, and exercises the same patterns the rest of the plan depends on
(interrupt → checkpoint → resume). If we can't do this cleanly we'll
struggle with the harder items, so it's a useful smoke test.

### Stack-fit design

**Discovery / metadata propagation.** Tool decorators set
`_mcp_approval_required` / `_mcp_approval_tags` / `_mcp_approval_context`
on the wrapper function. These are not currently synced into
`mcp_discovered_tools` (verified: that table only has `capabilities`,
not `approval_required`). Two options:

- **a.** Add `approval_required: bool` and `approval_tags: jsonb`
  columns to `mcp_discovered_tools` via Alembic autogenerate. Update
  the discovery pipeline (`modules/mcp/tool_discovery.py`) to populate
  them from the decorator metadata.
- **b.** Look up the in-process server's tool definition at dispatch
  time (no schema change) — `BaseMCPServer._tool_definitions[name]`
  carries the metadata. Requires the dispatcher to know which server
  object hosts the tool, but the in-process servers already register
  in `mcp_entrypoint.py:server_map`.

Choose **(a)** so external agents can see the policy in the published
schema (`/api/external/tools/available`), and so audit queries can
answer "which tools required approval and how often." Migration is
trivial and we already need richer tool metadata going forward.

**Dispatcher hook.** Add an approval check inside
`modules/mcp/client_manager.py:call_tool`, between the quota
pre-check (section 1) and the JWT generation (section 2). When the
tool's `approval_required=True`:

```python
approval = await approval_gate_service.evaluate(
    db, ecosystem_id, agent_id, conversation_id,
    tool_name, tool_arguments, tags=tool_def.approval_tags,
)
if approval.decision == "approved":
    # autoapproved by an ecosystem rule — record and proceed
    ...
elif approval.decision == "pending":
    # raise interrupt with the call payload; LangGraph
    # checkpoints the state and pauses
    raise interrupt({
        "kind": "tool_approval",
        "tool": tool_name,
        "arguments": redacted_arguments,
        "approval_id": approval.id,
        "tags": tool_def.approval_tags,
        "estimated_cost": action_cost,
    })
elif approval.decision == "denied":
    return {"success": False, "error": f"Tool {tool_name} denied: {approval.reason}",
            "approval_denied": True}
```

The `approval_gate_service.evaluate` consults
`ecosystem_task_approval_rules` (table exists), the agent's elevated
capabilities, any conversation-level overrides
(`conversations.session_config.auto_approve_tags`), and finally
falls back to "pending → requires operator." Auto-approvals **must**
be cached per (ecosystem_id, tool_name, tags) for the lifetime of a
conversation turn — this is the hot path; we cannot do a DB roundtrip
per tool call.

**Resume.** `interrupt_handler.py` already knows how to surface
interrupted state back to operators. Extend the resume side: when an
operator approves via existing UI / API, the runtime
(`runtime_approval_service`) writes the decision back, the graph
resumes from the same checkpoint, and the dispatcher re-enters
`call_tool` with the now-approved payload. This is the LangGraph
"Command(resume=...)" pattern.

### Cascading config

| Layer | Knob | Default |
|---|---|---|
| Platform default | `imports/packages/platform/system/approval_policy.yaml` (new) — global approval-required tags, default-deny categories | All `destructive=True` tools require approval; `read_only=True` never |
| Ecosystem | `ecosystem_task_approval_rules` rows (existing table) — auto-approve / auto-deny patterns | Empty (= falls back to platform default) |
| Agent | `agent.elevated_capabilities` (existing) — list of approval tags this agent can auto-clear | Empty |
| Conversation | `conversations.session_config.auto_approve_tags` (new key in existing JSONB) — e.g. an active autonomous run that pre-approved a class of writes | None |

This makes approval policy **declarative and tiered** in exactly the
way the rest of cascading_config works. Nothing hardcoded.

### Agents-as-code surface

- **Tool authoring:** unchanged. Authors set
  `@mcp_tool(approval_required=True, approval_tags=["destructive"])`
  in the decorator. That stays the source of truth.
- **Ecosystem authoring:** ecosystem YAML can declare auto-approval
  rules under `approval_policy:` block (writes to
  `ecosystem_task_approval_rules` at seed time).
- **Agent authoring:** agent YAML can declare
  `elevated_capabilities: [bypass_approval:destructive]` for trusted
  system agents (e.g. `auditor`, `guard`).

### Verification before building

- [ ] Re-read `modules/services/approval_gate_service.py` and
  `runtime_approval_service.py` — confirm they already have
  `evaluate` semantics, or design what's missing.
- [ ] Re-read `modules/mcp/tool_discovery.py` to confirm how decorator
  metadata flows into `mcp_discovered_tools` today and where to add
  the two new columns.
- [ ] Confirm `interrupt_handler.py` resumes the *same* checkpoint
  (not a new one). The plan assumes LangGraph's `Command(resume=...)`
  semantics.
- [ ] Sample current tools to find which ones already set
  `approval_required=True`. If many are flagged but nothing enforces
  → the rollout needs a soft-launch (log-only mode) before hard
  enforcement, or many tools will start blocking unexpectedly.

### Risks + mitigations

| Risk | Mitigation |
|---|---|
| Hot-path latency from approval DB lookups | Per-turn cache keyed by (ecosystem_id, tool_name); only invalidates when ecosystem rules change |
| Interrupts deadlock concurrent agent runs | Approval is per-call, not per-agent; multiple pending approvals are queued, not serialized |
| Existing flagged tools start failing at rollout | Stage 1: log-only mode (record what *would* be blocked); Stage 2: enforce. Behind a platform flag in `imports/packages/platform/system/approval_policy.yaml` (`enforcement: log_only \| enforced`) |
| Operator never responds → conversation stuck | Conversation-level timeout (already exists post PR #444) closes the interrupted conversation with `ended_reason='approval_timeout'` |

### Test plan
- Unit: tool with `approval_required=True` raises interrupt; with
  matching auto-approve rule, proceeds directly; with deny rule,
  returns error.
- Integration: real conversation hits an approval-required tool,
  pauses, operator approves via API, conversation resumes and the
  tool actually runs with the original arguments.
- Migration: existing 64 `mcp_get_registry_stats`-style calls
  unaffected (no `approval_required` flag).
- Negative: approval timeout closes conversation cleanly.

### Definition of done
- [ ] Two new columns on `mcp_discovered_tools` via migration
- [ ] Discovery pipeline populates them from decorator metadata
- [ ] `client_manager.call_tool` consults approval gate
- [ ] Soft-launch mode (`enforcement: log_only`) works end-to-end
- [ ] Hard-enforce mode works for a known approval-required tool
- [ ] Auto-approval cascading config (4-layer) flows through
- [ ] Unit + integration tests pass
- [ ] One ecosystem (admin) configured with at least one auto-approve
  rule as proof of the cascading surface

### Scope estimate
1-2 days. One Alembic migration, ~150 lines in `client_manager.py`,
~80 lines in `approval_gate_service`, new YAML schema for ecosystem
approval policy, tests.

---

## Item 2 — Checkpoint forking API + agent-facing "alternate path" tool

### Goal
Surface AsyncPostgresSaver's checkpoint-forking capability via:
1. an API endpoint operators can use to fork a conversation from any
   prior checkpoint with optional state edits, and
2. an MCP tool agents can use to propose forks for themselves
   ("at step N I should have done X instead, let me try"). Lineage is
   recorded via existing `conversations.cloned_from_conversation_id`
   and `conversation_lineage` columns.

### Why second
Independent of item 1, very useful in isolation, and exercises the
checkpointer in ways that flush out any AsyncPostgresSaver quirks
before we lean on it for thread continuity (item 4).

### Stack-fit design

**Backend API.**
`POST /api/conversations/{conversation_id}/fork`
Body: `{ "checkpoint_id": "...", "state_overrides": {...}, "reason": "..." }`
- Loads the parent conversation, resolves the checkpoint via the
  conversation's `langgraph_thread_id`,
- Creates a new conversation row with `cloned_from_conversation_id`
  and `original_conversation_id` set,
- Copies the checkpoint into a new thread (new `langgraph_thread_id`)
  via AsyncPostgresSaver's `put` with the same state, optionally
  merged with `state_overrides`,
- Records the parent's checkpoint_id in
  `conversation_lineage` (JSONB),
- Returns the new conversation_id + the checkpoint_id from which it
  was forked.

The fork's first turn re-enters the graph at the same node the
parent was at, with the merged state.

**Agent-facing MCP tool.**
On `mcp_servers/conversation/` (new internal server, or extend
`memory` if a conversation server doesn't exist yet — verify
during build):
```
fork_my_conversation(
    checkpoint_id: str,
    state_overrides: dict,
    reason: str,
) -> {"forked_conversation_id": int, "checkpoint_id": str}
```
Agent calls this when it realises it took a wrong turn. The new
conversation is owned by the same agent in the same ecosystem;
multi-tenancy is respected (the new row's ecosystem_id is copied
from the parent — verified via existing `Conversation` model
default behavior).

Restrict via the existing cascading-config pattern:
`agent.allow_self_fork: bool` (defaults False), and a per-conversation
turn budget for self-forks to prevent infinite-fork loops. Loop
detection in `modules/workflows/loop_detection.py` can be extended
for this.

**Admin / operator tool.**
On the admin MCP server:
```
fork_conversation_for_testing(
    conversation_id: int,
    checkpoint_offset: int,  # 0 = latest, -1 = previous turn, ...
    new_state: dict,
    reason: str,
) -> {...}
```
For A/B testing prompt changes against the same earlier state.

### Cascading config

| Layer | Knob | Default |
|---|---|---|
| Platform default | `imports/packages/platform/system/conversation_forking.yaml` (new) — global max forks per parent conversation, max fork depth | 10 forks, depth 3 |
| Ecosystem | `ecosystem.settings.conversation_forking` JSON — overrides | inherit |
| Agent | `agent.allow_self_fork: bool` | `False` |
| Conversation | `conversation.session_config.fork_budget: int` for ongoing budget across self-forks | platform default |

### Agents-as-code surface
- Agents that should have self-fork capability (probably none by
  default; maybe `researcher`, `auditor`) declare it in their YAML.
- Ecosystems can disable forking entirely (per
  `ecosystem.settings.conversation_forking.enabled: false`).
- The MCP tool is just another tool in the platform's tool surface,
  exposed via the same job-based capability flow as everything else.

### Verification before building

- [ ] Read `modules/conversations/checkpointer.py` to confirm
  AsyncPostgresSaver tables and key structure; verify
  `put`/`get_tuple`/`list` semantics for fork.
- [ ] Confirm `langgraph_thread_id` is the LangGraph thread key (not
  conversation_id); the fork creates a new thread_id mapped to the
  new conversation_id.
- [ ] Test: can we replay a graph from an arbitrary checkpoint after
  copying it to a new thread? (Spike before building the API.)
- [ ] Check whether anything in graph_executor assumes
  `conversation_id == thread_id`.

### Risks + mitigations

| Risk | Mitigation |
|---|---|
| Forks burn budget (each replay is full LLM cost) | Mandatory `reason` field for audit + cost attribution; per-ecosystem fork budget |
| Checkpoint table growth | Each fork adds checkpoints under a new thread_id; not a leak, but worth a TTL on heavily-forked conversation trees |
| Stale external state (memory written, social post made) replays into wrong context | Forks restart from a checkpoint *before* any external side-effects; clearly document that side-effects of replayed turns will re-fire (the LLM may decide differently the second time). Pair with a "dry_run" flag in fork API (logs intended side effects without firing them) |
| Self-fork infinite loop | Per-conversation fork budget; loop_detection integration |

### Test plan
- Unit: `fork_conversation` creates a new conversation row, links
  lineage, copies checkpoint, returns new id.
- Integration: take a real onboarding conversation, fork from
  `ethical_assessment` stage, replay with state_overrides changing
  the agent's recorded reasoning — confirm subsequent turns reflect
  the change.
- Migration: existing conversations still load and execute (no
  schema change to existing tables).
- Negative: forking past depth limit returns 400.
- Negative: agent calling fork_my_conversation without
  `allow_self_fork` returns "permission denied" with a helpful hint.

### Definition of done
- [ ] `POST /api/conversations/{id}/fork` works
- [ ] `fork_my_conversation` MCP tool works for agents with the
  capability
- [ ] `fork_conversation_for_testing` admin MCP tool works
- [ ] Cascading-config layers all wired (platform → ecosystem →
  agent → conversation)
- [ ] `conversation_lineage` JSONB records the parent chain
- [ ] Tests pass; one fork-replay smoke test in the test suite

### Scope estimate
2-3 days. AsyncPostgresSaver internals are the unknown; everything
else is platform-pattern boilerplate.

---

## Item 3 — Three-tier memory typing (semantic / episodic / procedural)

### Goal
Formalize memory writes into three tiers with auto-classification
when not specified. Make recall tier-aware. Wire procedural
memories into the system prompt (the platform already does this for
`is_institutional=True` memories; we're generalizing).

### Why third
Pairs with the importance-scale fix we just shipped (same code path
in `mcp_servers/memory/server.py`). Sets up the memory surface that
the Deep Agent mode (item 4) will lean on heavily. Mostly additive
to existing schema.

### Stack-fit design

**Vocabulary.** `agent_memories.memory_type` today holds two values:
`ecosystem_knowledge` and `semantic_fact`. Add `episodic` and
`procedural` as canonical tier names, AND keep a `subtype` for
finer classification:

| Tier | Subtypes (examples) | Maps to today |
|---|---|---|
| `semantic` | `fact`, `preference`, `relationship`, `entity` | current `semantic_fact` |
| `episodic` | `interaction`, `incident`, `success_pattern`, `failure_pattern` | new |
| `procedural` | `prompt_directive`, `workflow_preference`, `tool_pref`, `style_guide` | current `is_institutional=True` partially fits |
| `ecosystem_knowledge` | (keep as-is for ecosystem-level docs) | unchanged |

The first three are agent-scoped; `ecosystem_knowledge` stays
ecosystem-scoped. The existing `memory_category` column is now the
**subtype**.

**Migration.** Alembic migration:
1. Add no new columns (we reuse `memory_type` + `memory_category`)
2. Backfill: existing `semantic_fact` rows stay semantic; existing
   `ecosystem_knowledge` stays. `is_institutional=True` rows with
   strong "use this when…" content get classified as procedural via
   a backfill script (optional — can defer).

**Tool surface (MCP `memory`).**
- `save_agent_memory`: extend with `tier: "semantic" | "episodic" |
  "procedural"` (optional; auto-classified when omitted). `category`
  stays for subtype.
- Auto-classifier service in `modules/services/memory_classifier.py`
  (new) — uses a cheap LLM call (with the platform's chat model via
  `get_llm_client()` — never a hardcoded model!) to classify. Cached
  by content hash to avoid repeat classifications. Falls back to
  heuristics (regex/embedding similarity to exemplars) when LLM is
  unavailable.
- `recall_agent_memory`: extend with `tiers: ["semantic", "episodic"]`
  filter (defaults to all). Recall scoring weights vary per tier
  (semantic = exact relevance; episodic = pattern match; procedural
  = high-importance + always-include).
- `list_agent_memories`: extend with `tier` filter.

**Procedural feedback into prompts.** `unified_prompt_builder.py`
already pulls `is_institutional=True` memories into a stable section.
Generalize: add a "procedural directives" sub-section that pulls
`memory_type='procedural'` for the current agent at high importance.
This is how the platform turns "I learned: always check
degradation_states before re-enabling" into a persistent prompt
addition — purely declarative, agent-owned, no human-in-the-loop
prompt editing.

### Cascading config

| Layer | Knob | Default |
|---|---|---|
| Platform default | `imports/packages/platform/system/memory_policies.yaml` (new) — tier retention, classifier model preference (capability id), procedural-write requires_approval | semantic 365d, episodic 90d, procedural never expires; procedural-write `approval_required=True` |
| Ecosystem | `ecosystem.settings.memory_policy` JSON | inherit |
| Agent | `agent.memory_capabilities: [semantic.write, episodic.write, procedural.write]` (extends capability_taxonomy) | `[semantic.write, episodic.write]` (procedural off by default) |
| Conversation | none — at the agent layer |

The classifier's LLM call goes through `unified_model_resolver` with
the `text_generation` capability so per-ecosystem model overrides
work. **No hardcoded model selection.** This is exactly the
cascading-config concern the user flagged.

### Agents-as-code surface

- `capability_taxonomy.yaml` gets new entries:
  `memory.write.semantic`, `memory.write.episodic`,
  `memory.write.procedural`, `memory.read.semantic`, etc.
- Agent YAMLs continue to declare capabilities; job assignment
  flows through `auto_capability_match` unchanged.
- A procedural-write capability is dangerous (agent self-modifies
  its own prompt). Default OFF; tied to `approval_required` from
  item 1.

### Verification before building

- [ ] Sample existing `agent_memories` content to validate the
  proposed three-tier classification actually fits the data we
  already have.
- [ ] Confirm `unified_prompt_builder` section for institutional
  memories is the right hook for procedural injection.
- [ ] Confirm `memory_consolidation_service` won't fight the new
  typing (it might already do tier-like consolidation we should
  preserve).
- [ ] Confirm `cascading_config` exposes
  `text_generation` capability resolution for non-agent service
  callers (the classifier is a system service, not an agent).
- [ ] Decide: classifier is async (write happens immediately with
  `tier=None`, classifier fills it in via Celery) vs sync (write
  blocks on classifier). Async is better for hot path; sync gives
  immediate recall benefits.

### Risks + mitigations

| Risk | Mitigation |
|---|---|
| Classifier cost dominates memory writes | Cache by content hash; cheap model (cascading config picks a small model for the `memory_classification` capability); fallback to heuristics |
| Existing 101 memories misclassified during backfill | Backfill is optional; default classification = semantic; only reclassify on next access |
| Procedural memories enable agent self-modification at unbounded scope | Default-off capability; procedural-write is `approval_required=True` from item 1 (the two items compose) |
| Tier vocabulary becomes inconsistent | Single source of truth in `capability_taxonomy.yaml`; enum in code references it |

### Test plan
- Unit: classifier deterministically picks `episodic` for "we tried
  X and it worked", `procedural` for "always do Y first", `semantic`
  for "Eric prefers terse explanations".
- Integration: agent saves a memory without a tier → classifier
  runs → recall returns it correctly tier-filtered.
- Prompt-builder: procedural memory written by an agent shows up in
  that agent's next turn's system prompt.
- Cascading: ecosystem A has memory_classifier_model overridden;
  classification uses that model.

### Definition of done
- [ ] Migration runs (no schema change, just vocabulary)
- [ ] Classifier service exists with cache + fallback
- [ ] `save_agent_memory` accepts tier; classifies when omitted
- [ ] `recall_agent_memory` accepts tier filter
- [ ] `list_agent_memories` accepts tier filter
- [ ] `unified_prompt_builder` pulls procedural memories into prompt
- [ ] capability_taxonomy.yaml updated
- [ ] Tests pass; one full save → classify → recall → prompt-injection
  smoke test

### Scope estimate
3-4 days. The classifier is the unknown; if heuristic-only suffices
this is 2 days, if it needs cheap LLM in the loop it's 4.

---

## Item 4 — Deep Agent mode + thread continuity (the big one)

### Goal
A new `orchestration_mode='deep_agent'` (or
`conversation_type='deep_agent'`) that bundles existing primitives —
`todos`, `scratchpad`, `reflection_node`, subagent spawning via A2A
or workflow, auto-compaction via `prompt_budget` — into a coherent
long-horizon mode. Pair with durable threads so an agent can pause
at end of day and resume tomorrow with full context.

### Why fourth
Biggest lift. The three preceding items provide the substrate:
- Item 1 (approval) lets a deep agent run destructive actions safely
- Item 2 (forking) lets an operator rewind a deep agent's bad branch
- Item 3 (memory tiers) lets a deep agent write procedural notes
  ("for this kind of project, do X first") that persist beyond the
  thread

Doing this first would mean rebuilding parts of those substrates
inline; doing it fourth means we just compose them.

### Stack-fit design

**Conversation type.** Add `deep_agent` to the
`conversations.conversation_type` enum. Add a corresponding pattern
entry in `imports/packages/platform/system/conversation_patterns.yaml`.

**Graph shape.** In `graph_factory.py`, when conversation type is
`deep_agent`, the assembled graph has:
- Standard reasoning node (existing)
- `todos` tools attached (existing)
- `scratchpad` tools attached (existing)
- `spawn_subagent` tool (new) — see below
- `read_files` / `write_files` virtual filesystem tools (new) —
  thin wrappers over `memory` MCP and `content` MCP that present a
  filesystem-like surface to the agent. `read_files("research/topic.md")`
  reads from a memory or content draft; `write_files("research/topic.md",
  body)` writes to one. This is the Deep Agents virtual-FS pattern,
  mapped to existing stores — no new storage backend.
- Reflection node (existing) wired to trigger every N turns (config)
- Auto-compaction (existing in `prompt_budget`) triggered earlier in
  this mode

**Subagent spawning.** `spawn_subagent` is the platform's existing
A2A-task mechanism with a friendlier interface. The MCP tool:

```
spawn_subagent(
    role: str,                  # capability or agent slug; resolves via job system
    prompt: str,                # the work to do
    context_files: list[str],   # virtual-FS paths to pass through
    deadline_seconds: int,
    return_to_files: list[str], # where the subagent should write results
) -> {"task_id": str, "status": "spawned" | "queued"}
```

Internally:
- Resolves `role` via the same capability-matching logic jobs use
- Creates an A2A task (existing `a2a_tasks` table; full schema
  needs verification before build — see verification below)
- Returns immediately; subagent runs in its own conversation
- Parent agent polls / gets notified via existing inbox mechanism
- Subagent's writes to `return_to_files` are visible to parent on
  completion

This is **not** a new orchestration framework — it's existing A2A
with a friendlier surface that maps onto the Deep Agents mental
model.

**Thread continuity.** Pair `deep_agent` conversations with the
existing `agent_autonomy_moment` task type. A deep_agent conversation
declares a wake schedule (e.g. "every weekday at 09:00") and the
existing scheduled task system resumes the conversation by sending
a system "check-in" message. The agent re-enters the graph at the
same place via AsyncPostgresSaver and continues. This is exactly
the durable-execution pattern LangGraph advertises; we already have
all the pieces.

### Cascading config

| Layer | Knob | Default |
|---|---|---|
| Platform default | `conversation_patterns.yaml: deep_agent` block — max subagent depth, max concurrent subagents, default budget, default max_duration | depth 3, concurrent 5, budget $5, duration 14d |
| Ecosystem | `ecosystem.settings.deep_agent` JSON | inherit |
| Job | `deep_agent_compatible: bool` on job templates; `auto_capability_match` picks deep-mode agents for deep-mode jobs | False (opt-in per job) |
| Agent | `agent.deep_agent_max_concurrent_threads: int` (default 1) | 1 |
| Conversation | `conversation.session_config.deep_agent` for per-thread overrides | inherit |

**Model resolution must work end to end.** Subagents may need a
different model than the parent (e.g. cheap model for retrieval,
strong model for synthesis). The cascading config already supports
this via `capability_models`; we don't need new resolution code, we
need to make sure the subagent's role resolution doesn't bypass it.
**This is the cascading-config concern the user flagged most
explicitly.** Subagents must call `get_llm_client(role=...)` with the
ecosystem context, not pin to a model.

### Agents-as-code surface

- New job template: `imports/packages/jobs/deep-researcher/job.yaml`
  with `deep_agent_compatible: true` and the appropriate capability
  declarations
- Existing jobs (researcher, curator, writer, project-manager) get
  `deep_agent_compatible: true` added; their assigned agents can
  opt in
- Subagent roles are declarative: agents declare what they're good
  at via `capabilities`, the platform resolves at spawn time —
  no hardcoded role-to-agent maps

### Verification before building

- [ ] **Verify `a2a_tasks` schema** thoroughly: parent task linkage,
  status transitions, result propagation. Today's audit showed only
  `status` matched my probe; need the full picture before building
  on it.
- [ ] **Verify AsyncPostgresSaver supports long pauses** — does a
  thread idle for 7 days still resume cleanly? Spike test required.
- [ ] **Verify `agent_autonomy_moment` can re-enter a graph at the
  right state** — today this might re-create state rather than
  resume. If it doesn't resume from checkpoint, we need a new
  task type that does.
- [ ] **Confirm reflection_node integrates without conflict** with
  multi-turn deep flows
- [ ] **Loop detection** in `modules/workflows/loop_detection.py`
  must extend to detect subagent fan-out loops, not just
  graph-internal loops
- [ ] **Budget enforcement** — `conversations.execution_cost_today`
  exists; verify it's actually populated and respected as a hard
  ceiling (audit found it was 0.0 — instrumentation is likely
  broken; fixing this is a prerequisite or rolled in)

### Risks + mitigations

| Risk | Mitigation |
|---|---|
| Cost explosion from runaway subagent spawning | Hard per-conversation budget; subagent depth limit (3 default); per-agent concurrent-thread limit (1 default) |
| Stale external state when resuming after days | Resume re-runs reflection node before continuing; reflection prompt explicitly asks "what has changed since you last worked on this?" |
| Subagent uses wrong model (bypassing cascading_config) | Plan-side: all subagent LLM calls go through `get_llm_client(role=...)` — no shortcuts. Lint-side: a code-search test that fails on hardcoded model strings in deep_agent code paths |
| Loop: agent creates infinite todos | Existing `_MAX_TODOS=60` cap; subagent spawn requires non-empty plan in todos (forces commitment) |
| Compaction loses important context | The virtual-FS write_files lets the agent explicitly save "must-remember" notes that survive compaction |

### Test plan
- Unit: `spawn_subagent` creates an a2a_task, returns task_id; can
  poll status; on completion, parent sees the subagent's output via
  the virtual-FS read.
- Integration: a real deep_agent conversation runs for 5 turns,
  pauses, resumes 1 minute later (proxy for days), continues from
  same state including todos.
- Cascading: spawn subagent in ecosystem with overridden model; the
  subagent's LLM call uses that model.
- Budget: deep_agent conversation hits budget cap, gracefully ends
  with `ended_reason='budget_exhausted'` and writes a procedural
  memory ("budget for this kind of work needs to be ~$X").
- Loop: agent attempts to spawn subagent of subagent of subagent at
  depth 3; depth 4 attempt is rejected with a clear error.

### Definition of done
- [ ] `deep_agent` conversation_type works end-to-end
- [ ] `conversation_patterns.yaml` entry documents the mode
- [ ] `spawn_subagent` MCP tool exists and creates a2a_tasks
  correctly
- [ ] Virtual-FS read/write tools work over memory + content
- [ ] Thread resumes cleanly after a pause
- [ ] One job template (deep-researcher) demonstrates the surface
- [ ] All four cascading-config layers respected
- [ ] All LLM calls in new code go through `get_llm_client()`
  (verified by lint-style grep test)
- [ ] Budget and depth limits enforced
- [ ] Tests pass

### Scope estimate
1-2 weeks. The single biggest item by far. If verification reveals
that `a2a_tasks` or `agent_autonomy_moment` aren't fit for purpose,
add another 3-5 days for schema/code uplift.

---

## Item 5 — Swarm orchestration_mode (Command-based agent handoffs)

### Goal
Add `orchestration_mode='swarm'` as a peer to `supervised-group`.
Agents in a swarm can hand off directly to each other via
`Command(goto="agent_slug")` without an orchestrator LLM round-trip.
Cuts per-handoff latency / cost roughly in half for flows where
routing is deterministic.

### Why fifth
Useful but specific to flows where routing is unambiguous (incident
response, editorial pipeline, dev hand-offs). Lower-priority than
items 1-4 because the supervised pattern works fine for everything
else.

### Stack-fit design

**Conversation pattern.** New entry in
`imports/packages/platform/system/conversation_patterns.yaml`:

```yaml
swarm:
  routing_style: direct_handoff
  default_turn_budget: 12
  handoff_tools: auto    # generates handoff_to_<agent> tools per participant
  fallback_on_unknown_target: orchestrator
```

When `conversations.orchestration_mode='swarm'`, `graph_factory`
builds a multi-node graph where each participant node:
- Has a `handoff_to(target_agent_slug, context_summary)` tool that
  emits `Command(goto=target_agent_slug_node)`
- Can route to END via a `complete_swarm(summary)` tool
- Falls back to the orchestrator if the agent picks an
  out-of-allowlist target (graceful degradation, not error)

**Handoff allowlists.** Per-agent declaration of legal handoff
targets. Without this, a confused agent could ping-pong between
unrelated agents.

```yaml
# in agent YAML
swarm_handoff:
  allowed_targets: [triage-engineer, incident-historian]
  required_in_room: true  # must be in the swarm conversation, not just any agent
```

### Cascading config

| Layer | Knob | Default |
|---|---|---|
| Platform default | `conversation_patterns.yaml: swarm` block — max handoffs per turn, fallback policy | 1 handoff/turn, orchestrator fallback |
| Ecosystem | `ecosystem.settings.swarm` — disable swarm mode entirely; restrict allowed_targets to ecosystem-internal | inherit |
| Conversation | `conversation.session_config.swarm_participants: [slugs]` — which agents are in this swarm | required |
| Agent | `agent.swarm_handoff.allowed_targets` | empty (= no swarm participation) |

### Agents-as-code surface
- Conversation creation declares `orchestration_mode='swarm'` and
  the participant list
- Agents declare their swarm role + allowed handoff targets in YAML
- The `handoff_to_*` tools are auto-generated per participant; agent
  authors don't manually list them

### Verification before building

- [ ] Confirm `Command(goto=...)` can target a node by slug in the
  current graph_factory's multi-participant graph shape
- [ ] Confirm the `MentionBasedOrchestratorNode` doesn't conflict
  (swarm is a different beast)
- [ ] Confirm A2A doesn't already do this — swarm and A2A are not
  the same thing (swarm = within-conversation direct routing;
  A2A = cross-conversation task delegation)
- [ ] Check whether existing supervised-group implementation has
  hooks we can reuse vs build fresh

### Risks + mitigations

| Risk | Mitigation |
|---|---|
| Misrouting churns conversations | Allowed-target allowlist; per-turn handoff budget; fallback to orchestrator on unknown target |
| Agents prefer staying silent / never handoff | Conversation has a max-stagnant-turn budget; auto-orchestrator wake-up after N turns without handoff |
| Schema confusion: supervised vs swarm | Conversation pattern is the single switch; `graph_factory` branches cleanly |

### Test plan
- Unit: swarm conversation with 3 agents; agent A calls
  `handoff_to(B, ...)`; next turn is agent B; agent B handoffs to
  C; C calls `complete_swarm(summary)`; conversation ends.
- Negative: agent A tries `handoff_to(X)` where X is not in
  allowlist; falls back to orchestrator with a clear log line.
- Budget: 12 handoffs in one swarm; cap at 12 enforces end.

### Definition of done
- [ ] `swarm` conversation pattern exists
- [ ] `orchestration_mode='swarm'` graph_factory branch works
- [ ] Auto-generated handoff tools per participant
- [ ] Allowlist enforcement
- [ ] Orchestrator fallback on misrouting
- [ ] Cascading-config layers respected
- [ ] One demonstration conversation (e.g. incident-response) shipped
  as a pattern
- [ ] Tests pass

### Scope estimate
3-5 days. Mostly additive to graph_factory; the per-participant
tool generation is the only new wrinkle.

---

## Item 6 — Subgraph composition for workflow authors

### Goal
Let YAML workflow authors compose sub-workflows as a single
embedded node, using LangGraph's native subgraph support. Pair with
the existing `workflow_versions` table for version pinning, and the
`imports/packages/workflows/` packaging path for registry-style
discovery.

### Why last
Lowest urgency. The custom workflow-node library (Orchestrator,
ParticipantNode, ParallelAgents, etc.) already serves the
composition need today; this item makes complex multi-stage flows
easier to author and version. Wait until we have 2-3 obviously-reusable
sub-flows that justify the abstraction.

### Stack-fit design

**New workflow node.**
`SubworkflowNode(workflow_slug, version, input_mapping, output_mapping)`
in `modules/workflows/nodes/`. At compile time, the node loads the
referenced workflow's compiled graph and embeds it as a subgraph in
the parent (LangGraph supports passing a compiled `StateGraph` to
`add_node`).

```yaml
# in workflow YAML
nodes:
  - id: research_phase
    type: subworkflow
    config:
      workflow_slug: research-and-summarize
      version: v3
      input_mapping:
        topic: "{{state.topic}}"
        depth: 2
      output_mapping:
        state.research_results: "subgraph.results"
        state.research_cost: "subgraph.cost_usd"
```

**Version pinning.** `workflow_versions` table already exists. The
`version` field accepts an explicit version, or `latest` / `latest_in_workspace`.

**State isolation.** Subgraphs have their own state; only the
mapped values flow into and out of the parent. Prevents accidental
state pollution.

### Cascading config

| Layer | Knob | Default |
|---|---|---|
| Platform | `imports/packages/platform/system/workflow_composition.yaml` (new) — max nesting depth, allowed cross-ecosystem references | depth 3, ecosystem-internal only |
| Ecosystem | `ecosystem.settings.workflow_composition` | inherit |
| Workflow | per-workflow `composition_limits` for self-imposed caps | inherit |

### Agents-as-code surface

- Workflow YAML authors get a single new node type
- Sub-workflows are first-class entries in `imports/packages/workflows/`
- Discovery via the same registry-style flow as skills

### Verification before building

- [ ] Confirm `compiler.py` builds compiled graphs that can be
  embedded as subgraphs
- [ ] Confirm AsyncPostgresSaver handles nested subgraphs correctly
  (checkpoint thread IDs)
- [ ] Confirm cycle detection works across nested workflows

### Risks + mitigations

| Risk | Mitigation |
|---|---|
| Author confusion: float vs pin | Default to pin; floating versions require explicit `version: latest` |
| Deep nesting hides cost | Max depth 3; cost attribution rolls up to the parent workflow's row |
| Cross-ecosystem subworkflow leaks data | Default to ecosystem-internal; cross-ecosystem requires explicit visibility flag on the source workflow |

### Test plan
- Unit: subworkflow node loads, embeds, executes; state mapping
  in/out works.
- Integration: a parent workflow with a subworkflow that itself
  contains a subworkflow (depth 3) runs to completion.
- Versioning: pinning v2 of a workflow whose `latest_in_workspace`
  is v3 still runs v2.
- Negative: depth 4 nesting is rejected at compile time.

### Definition of done
- [ ] `SubworkflowNode` exists and works
- [ ] Version pinning works
- [ ] State isolation works (parent state untouched except via
  output_mapping)
- [ ] At least one example sub-workflow shipped in
  `imports/packages/workflows/` (e.g. "research-and-summarize")
- [ ] Tests pass

### Scope estimate
3-4 days. Largely additive; the unknowns are AsyncPostgresSaver
behavior with nested graphs and compile-time cycle detection.

---

## Cross-cutting concerns

### Cascading config — single source of truth

Across all six items, the cascading-config layers are:

1. **Platform default** — `imports/packages/platform/system/*.yaml`
   files. New files added by this plan:
   - `approval_policy.yaml` (item 1)
   - `conversation_forking.yaml` (item 2)
   - `memory_policies.yaml` (item 3)
   - `workflow_composition.yaml` (item 6)
   - New entries in `conversation_patterns.yaml` (items 4, 5)
2. **Ecosystem** — `ecosystem.settings` JSONB on `ecosystems` table,
   loaded by `cascading_config.py`
3. **Job** — for deep_agent compat (item 4) and similar capability
   flags
4. **Agent** — `agent.YAML` declarations + `capability_taxonomy.yaml`
   entries
5. **Conversation** — `conversation.session_config` JSONB for
   per-thread overrides

Every new knob declared in this plan must:
- Have a documented default at the platform level
- Be overridable at every appropriate downstream layer
- Be readable through the existing `cascading_config.resolve_*` helpers
  (or have a new helper added if the data shape is genuinely new)

### LLM credential / model resolution

Items 3 (memory classifier), 4 (subagents), 5 (swarm handoffs) all
introduce new LLM call sites. **Every one of them must:**
- Use `modules.providers.factory.get_llm_client()` — never
  `litellm.completion()` directly, never a hardcoded provider/model
- Use `unified_model_resolver` for fallback resolution
- Pass ecosystem context so capability_models overrides apply
- Use `UnifiedCredentialService` for credential lookup, not env vars

I'll add a lint-style test that fails the build if new code in these
paths imports `litellm` directly or contains a hardcoded
`"anthropic/..."` / `"openrouter/..."` / `"deepseek/..."` model
string. This is enforcement for the "don't bypass cascading_config"
rule.

### Testing posture

- Every item ships with unit tests + at least one integration test
- Items that change the hot path (1, 3, 5) get a perf check —
  measure tool-call latency before/after; reject if regression > 10%
- Items that touch persistence (1, 2, 4) get a recovery test:
  kill the API mid-flow, restart, confirm resume works
- Migration items (3) get a forward-compat test: existing data still
  reads correctly after the migration

### Single open PR rule

Per existing memory: one open PR at a time. Each item is its own
branch + PR. Sequencing:

1. Item 1 (approval) ships first → user reviews + merges
2. Item 2 (forking) branches off the new main
3. ... and so on

If an item reveals during build that it has a dependency on a later
item that wasn't anticipated, we either:
- pause + spike the dependency, or
- defer the dependent feature within the current item and write a
  follow-up

### Branch + commit hygiene

Same protocol as the last two PRs:
- One logical change per commit
- Each PR opens with the same shape of body (Summary / What this
  fixes / What this doesn't fix / Merge strategy / Test plan)
- Rebase-and-merge preserves granularity

---

## How I'll work through this

1. **Item 1 first** — start a branch off current main, do the
   verifications listed in the "Verification before building"
   subsection (re-read the three named files, sample tools, decide
   sync vs async classifier). Surface any surprises before writing
   code; if a surprise breaks the plan I'll come back here and
   update before proceeding.

2. **Implement, test, commit per-logical-change, push, open PR**,
   same shape as PRs #444 and #456.

3. **Wait for merge → checkout main → pull → next item.**

4. **Update this plan document** as I learn things in implementation
   that should be folded in for the remaining items. The plan is a
   living document, not a contract.

5. **Stop and ask for input** only when a decision falls outside the
   "agents-as-code + cascading config" mandate — e.g. if item 4
   verification reveals `a2a_tasks` needs a significant schema
   redesign, that's a "should I do this in-scope or as a separate
   PR?" question, not something to silently expand.
