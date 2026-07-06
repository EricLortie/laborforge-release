# Operating Modes — Expansion Roadmap (Capability A, Part 2)

**Status:** Planning. Phases are deliberately coarse — **expand each before building it**.
Per-phase "Open questions" seed that expansion.
**Authored:** 2026-06-15. Prefer cited *symbol names* over line numbers when they drift
(`git grep` the symbol).
**Revised:** 2026-06-15 — incorporates external-landscape validation (§ Landscape grounding) and
seven research-driven adjustments folded into the phases below.
**Foundation:** [`AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`](./AGENT_MODES_AND_RESUMPTION_KEYSTONE.md).
This doc assumes that map and does not repeat it. Read Part I (the agent-infra planes) and
Part III (Capability A) of the keystone first.

---

## 0. Where we are (the shipped baseline)

Capability A landed. An operating mode is a **first-class authored entity** that, when active
on a conversation, narrows the agent to a *purpose-aligned subset of its own tools* plus a
*focused posture*, applied per-turn through the same carrier (`conversation_metadata`) the
model-tier override uses.

| Slice | State | Anchor |
|---|---|---|
| `OperatingMode` model (narrow-only: `tool_policy`/`capability_policy`/`job_policy`/`workflow_policy`/`prompt_addition`/`enforcement`) | ✅ | `modules/_models_core.py` (`class OperatingMode` ~`:9200`) |
| Entity service (write-spine, all four doors) | ✅ | `modules/services/entity_management/operating_mode_service.py` |
| Package-as-code (reader/schema/analyzer, signed) | ✅ | `modules/import_package/reader.py`; `imports/packages/operating_modes/*/operating_mode.yaml` |
| Runtime resolver + `mode_policy` gate (fail-closed) | ✅ | `modules/conversations/operating_mode_resolver.py` |
| Tool scoping (final narrowing via `is_tool_allowed`, **fnmatch globs**) | ✅ | `graph_factory.py` `_get_agent_tools`; `modules/agents/lifecycle.py` |
| **Structural scoping** — `job_policy`/`capability_policy`/`workflow_policy` enforced at runtime (opt-in `enforce_structural_scoping`, strict modes only) | ✅ | `operating_mode_resolver.py` primitives; `graph_factory.py` (jobs+caps), `unified_prompt_builder.py` (workflows) |
| Posture injection (cache-first dynamic section) | ✅ | `modules/conversations/unified_prompt_builder.py` |
| Activation 1 — schedule/job-declared | ✅ | `modules/jobs/scheduling.py:41,289` (`operating_mode` on the scheduled-task contract) |
| Activation 2 — agent self-select (`enter_mode`/`exit_mode`) | ✅ | `graph_factory.py:3801` (always-injected closures) |
| Activation 3 — user-select (composer selector + PUT endpoint) | ✅ | `OperatingModeSelector.tsx`; `PUT /conversations/{slug}/operating-mode` |
| 4 canonical system modes (generic, cascade to all) | ✅ | `investigate` · `audit` · `plan` · `content_creation` |
| Frontend: selector + header indicator + management page (GameTheme) | ✅ | `game-chat/OperatingModeSelector.tsx`, `OperatingModesPage.tsx` |
| Instrumentation (Log + MonitoringEvent + cost tag) | ✅ | per keystone A7b / Part V |

**Two facts from the baseline shape everything below:**
1. **Modes are cooperative.** `exit_mode` is always in the surface — an agent can always step
   out. Today a mode is a *focusing* contract the agent consents to, **not a cage**.
2. **Modes only narrow, never grant** (locked invariant; `_models_core.py:9206`). Every
   expansion must preserve least-privilege intersection.

## 1. The shape of the gap

The four canonical modes are excellent, but they span **one axis** — *how much can you change
the world*: read → assess → draft → publish. That is the knowledge-work ladder. Whole
categories of agent activity sit off it (operate a system, talk to a person, clean up), and
two structural capabilities are absent (an *enforced* mode for untrusted agents; *interception*
postures like supervised / dry-run). This roadmap rounds out the axis, adds the missing
families, and builds the two structural capabilities.

**Framing that guides every choice:** a mode is a unit of **bounded delegation** — handing an
agent (or a sub-agent, or an ambient job) a *named, legible, instrumented* slice of agency.
The human (or supervisor, or schedule) picking the mode is dialing the trust boundary. That
legibility is also why modes matter to the platform's public-infrastructure trajectory: they
make agent agency auditable and bounded by construction, not by hope.

The mechanism is uniform — every mode is *(purpose-aligned tool subset) + (posture) + (per-turn,
via the carrier)* — so almost everything here is **authoring + small resolver/runtime seams**,
not new architecture. The exceptions (Wave D) are called out explicitly.

---

## Landscape grounding & positioning (2026 external validation)

This roadmap was validated against the current (2025–2026) agentic-platform landscape (parallel
web research, June 2026). The finding: the *individual* capabilities are **best-practice-aligned,
not novel** — most ship today, several in Anthropic's own Claude Code — and the **innovation is
the synthesis**: one *multi-tenant, versioned, authorable* entity spanning interactive posture +
scheduled scope + orchestration binding + escalation rung + audit unit. No single primitive here
is the differentiator; the reusable unification across all of them, in a multi-tenant platform,
is.

| Capability | Maturity | Named analog / standard |
|---|---|---|
| Mode = scoped tools + posture, composer-selectable, read→act ladder | **Converged** | Claude Code permission modes (incl. plan), Cursor modes, Cline Plan/Act, Copilot Ask/Edit/Agent — *actually tool-scoped*, not prompt theater |
| Pinned / enforced (agent can't self-exit) | **Established** | Claude Code plan mode is *runtime-enforced*; our always-present `exit_mode` is the weaker posture the field warns against |
| "Enforce at the boundary, not the prompt" | **Canonical** | OWASP LLM06:2025 Excessive Agency; >90% prompt-injection success vs prompt-level guardrails |
| Tenant-authored custom modes | **Established (recent)** | Cursor Custom Modes, Copilot custom agents (`tools:` frontmatter), Custom GPTs |
| Supervisor-assigned sub-agent scope | **The norm** | Anthropic multi-agent research system, OpenAI Agents SDK, Claude Code subagents (`allowed-tools` + permission mode) |
| Escalation / graduated autonomy | **Emerging** | "Levels of Autonomy for AI Agents" (arXiv 2506.12469), CSA Autonomy Levels (Jan 2026), MCP step-up auth |
| Modes as a governance / audit primitive | **Emerging — active battleground** | Microsoft ACS, OWASP Agentic Top 10 (Dec 2025), Singapore "bounded authority" framework (Jan 2026), NIST delegation-chain accountability |

**Positioning (load-bearing).** The frontier bets two ways that are *not* "modes": *agents-not-modes*
(OpenAI / LangGraph **handoffs**, specialized sub-agents) and *classifier-decides* (Claude Code
**auto mode**, where a classifier judges each action). Frame a mode as **the reusable scope a
handoff carries, a supervisor binds, and an escalation mutates** — a *complement* to agents and
handoffs, never a replacement. Have the answer to *"why a mode instead of just another sub-agent?"*
ready: **shared context + memory continuity, cheaper than agent proliferation, and tenant-authorable
without spinning up new agents.** Positioned as a replacement, this reads as idiosyncratic; positioned
as the scope primitive, it complements the dominant model.

**Standards-mapping is now a first-class requirement** (see Cross-cutting). A government or
enterprise buyer asks *"does this map to ACS / OWASP ASI / NIST?"* — so modes must be
*expressible-as / emittable-to* Microsoft **ACS**-style YAML and **MCP** auth scopes, mapped to
OWASP ASI mitigations and NIST delegation-chain accountability — not a bespoke schema a buyer has
to translate. The standards are converging-but-unsettled in mid-2026 (ACS is public preview; NIST's
agentic profile and EU harmonized standards land late 2026), so shipping the synthesis early **and**
mapping it onto the emerging vocabulary is the position — especially for the government-handover
thesis, which Singapore's "bounded authority" framework (Jan 2026) validates directly.

---

## Phase 0 — Decisions to settle first (they gate later waves)

No code. A short ADR per fork, because each one changes a runtime contract downstream.

| Fork | Question | Gates |
|---|---|---|
| **Cooperative vs. pinned** | Can a mode withhold `exit_mode` so an agent *cannot* leave it (operator/policy-pinned)? Today: always exitable. | Wave B, all of Wave D's safety value |
| **Scope-only / posture-only / both** | Is a mode allowed to change *only* posture (no narrowing)? `enforcement: advisory` already permits this mechanically — do we **bless and author** a style family, or keep "mode == narrowed surface" and push styles to a separate personas feature? | Wave D's style phase |
| **Subtractive vs. interception** | Is a mode strictly tool-subtraction, or may it *route* an allowed tool (through approval) or *neutralize* it (dry-run no-op)? Interception is new runtime at `safe_tool_node` / executor. | Wave D's supervised + dry-run |
| **`model_tier` coupling** | Should a mode declare a tier (investigate → cheap, operate → capable)? The optional `model_tier` field exists per keystone A1 and flows through the existing tier resolver — **verify it's wired**, then author it into the new modes. | Wave A (authored in), cost surfacing |
| **Default / boot mode** | May an agent declare a *default* mode it boots into (vs. only `mode_policy` allow/deny/allowlist)? | Wave B's default-boot phase |
| **Standards-mapping (new)** | Do modes emit/translate to ACS-style YAML + MCP scopes, and is that a build item or a doc item? | Cross-cutting; the govt thesis |

**Recommended resolutions** (to be ratified, not assumed): pinned = **yes** (it's the
prerequisite for every untrusted-agent story); posture-only = **yes, as authored modes** (the
per-turn/selectable/exitable plumbing fits styles too); interception = **yes but Wave D** (own
its runtime cost explicitly); `model_tier` = **author it in**; default-boot = **yes**, a thin
`mode_policy` extension; standards-mapping = **yes** (start as a doc/mapping table, harden to
emitted ACS YAML when a buyer requires it).

**The 2026 research reinforces `pinned = yes`** as the single highest-leverage decision: a mode
the agent can always exit is the weaker "cooperative" posture the field explicitly warns against,
and pinned is the prerequisite for the entire untrusted / customer-facing quadrant.

---

## Wave A — Round out the vocabulary
*Cheap. Pure subtraction. Rides shipped rails (authoring path + the three activation surfaces).
No fork dependencies. This is mostly YAML + docs.*

### A-1 · `respond` (engage) — the highest-value addition
A posture for agents that **talk to people**: read context + send messages / replies /
engagements, but **not** publish public artifacts, change config, or touch admin. Distinct
from `content_creation` (which conflates "publish an artifact" with "DM a person"). Rides the
just-shipped `human_interaction.engagement` capability; every customer-facing, community, or
support agent needs it, and messaging is table-stakes, not niche. **Research-validated as the top
addition** — comms is converged table-stakes and this rides a shipped capability.
- **Scope (globs):** reads + `mcp__*__send_*`, `mcp__*__reply_*`, `mcp__*__message_*`,
  `mcp__*__engage_*`, `mcp__*__notify_*`, `mcp__*__respond_*` — **excluding** publish/post/upload
  and all destructive verbs. Validate the verb set against the real comms tool surface
  (`send_agent_message`, `notify_team`, `escalate_issue` confirmed present).
- **New?** No runtime. One package + seed entry; the existing resolver narrows it.
- **Open questions:** does `respond` overlap `content_creation`'s `post/share` enough to
  re-scope the latter? Should outbound-to-a-*new*-recipient (cold outreach) be a separate, more
  guarded mode than reply-in-thread?

### A-2 · `operate` — the missing execution rung
Read + **run / execute / trigger / sync** (jobs, workflows, external integrations) while still
excluding destructive-admin, irreversible delete, and publish. The rung between
`content_creation` and full; matters for ops agents and external-system drivers (the
POLYGONE × Liminal pattern). Only meaningful for agents that *have* execute tools — consistent
with "each agent applies its own version."
- **Scope:** reads + `mcp__*__run_*`, `mcp__*__execute_*`, `mcp__*__trigger_*`, `mcp__*__sync_*`,
  `mcp__*__invoke_*`, `mcp__*__start_*` + `list_available_workflows` / workflow-invoke; exclude
  `delete/remove/purge/revoke/disable` and admin.
- **Open questions:** is `operate` ⊃ `content_creation`, or orthogonal (execute-but-don't-author)?
  Should it carry a `model_tier: capable` by default?

### A-3 · `maintain` — the only sanctioned home for `delete`
A narrow housekeeping posture that **is** the one place destructive verbs live
(`delete/remove/archive/purge/prune/dedup`), and nothing generative. Turns "delete exists
everywhere or nowhere" into "delete exists in exactly one labelled, instrumented posture."
- **Research caveat (load-bearing).** No shipped tool encodes `delete` as a mode *rung* — the
  **credential / identity boundary does the real enforcement**, not the mode label. So treat
  `maintain` as **UX legibility**, not the security control: keep destructive tools *unbound*
  outside this mode (least-privilege at the capability layer), and require a **separate approving
  principal** for the destructive calls (separation of duties). A mode label alone does not limit
  blast radius — a prompt-injected agent that can still *reach* a destructive tool defeats it.
- **Open questions:** should `maintain` be **pinned-by-default** (Wave B) so an agent can't drift
  into it accidentally, and/or **approval-gated** (Wave D) on each destructive call? Likely both.

### A-4 · Author `model_tier` into the canonical + new modes
Once Phase 0 confirms the field is wired: investigate/audit → economical tier; operate → capable.
Cost auto-attributes correctly (the tier changes the model; the cost dimension already groups by
`operating_mode`). No new runtime — authoring only.

### A-5 · Tenant-authoring cookbook (the real payoff)
The generic design's whole point: **tenants author their own domain modes** with zero platform
code. What's missing is the *cookbook*, not the engine. **Research-validated**: user-authored
custom modes are an established (if recent) pattern — Cursor Custom Modes, Copilot custom agents,
Custom GPTs — so this is a known-good investment, and the multi-tenant authoring angle is genuine
whitespace.
- A `docs/` how-to: the YAML schema, behavior-glob philosophy (scope by *verb*, never by server),
  the strict-vs-advisory choice, `mode_policy`, the package round-trip.
- **1–2 worked example packages** as teaching cases — the canonical one is a support agent's
  `triage` (read tickets + categorize + route, no resolution) vs. `resolve` (+ respond + close);
  a `moderation` `review` vs. `enforce` pair is a strong second.
- **New?** Docs + example packages only. Highest leverage-to-effort ratio in the roadmap.

---

## Wave B — Enforcement & defaults
*Depends on Phase 0's cooperative-vs-pinned + default-boot resolutions. Small resolver/runtime
changes; unblocks every untrusted-agent and customer-facing story. The research elevates this wave:
pinned is the best-practice gap, not a nice-to-have.*

> **Shipped (2026-06):** the **structural** narrowing — `job_policy.allowed_job_categories`,
> `capability_policy.allowed_capabilities`, and `workflow_policy.categories_allowed` — is now
> enforced at runtime for **strict** modes, gated by the opt-in per-ecosystem flag
> `settings.operating_modes.enforce_structural_scoping` (default **OFF** = today's behavior). Jobs +
> capabilities scope in `graph_factory._get_agent_tools`; workflows in
> `unified_prompt_builder._build_available_workflows`; primitives live in
> `operating_mode_resolver.py` (`scope_capabilities_to_mode`, `mode_allowed_job_categories`, etc.).
> Default-boot (B-2, via `mode_policy['default']`) and the resolver gate shipped earlier; **pinning
> (B-1) is still the remaining piece of this wave.**

### B-1 · Pinned (enforced) modes
A mode can be **pinned** by policy so the agent **cannot** `exit_mode`. The single genuinely-new
runtime concept in Waves A–C, and the prerequisite for safely scoping untrusted agents. The field
ships exactly this (Claude Code plan mode is runtime-enforced; map our vocabulary onto the standard
term *policy enforcement point*).
- **Seam:** `enter_mode`/`exit_mode` are injected closures (`graph_factory.py:3801`). Make
  `exit_mode` injection **conditional** on (the agent's `mode_policy` allows exit) ∧ (the mode is
  not pinned). A pinned mode set by an operator / schedule / supervisor simply never exposes the
  exit tool.
- **Boundary to state loudly in the docs:** even pinned, a mode is a *focusing/ergonomics* layer,
  **not a security control** — a determined model could still attempt out-of-scope work; the tool
  just isn't there to succeed with. Hard limits remain `capabilities` + `mode_policy` + access
  predicates + RLS + the credential boundary. Pinned modes raise the floor; they are not the wall.
- **Open questions:** who may pin (operator only? a supervisor agent? a schedule)? Can a pinned
  mode be *escalated out of* via approval (ties to Wave C escalation)?

### B-2 · Per-agent default / boot mode
An agent may declare a **default mode** it boots into (interactive and ambient), extending
`mode_policy` from allow/deny/allowlist to also carry a `default`. A community agent boots into
`respond`; a research agent into `investigate`. Combined with B-1, "boots into `respond`, pinned"
is the complete customer-facing contract.
- **Seam:** the resolver (`operating_mode_resolver.py`) falls back to the agent's default when
  `conversation_metadata` carries no mode. Migration for the `mode_policy` shape change —
  **author it on a non-worktree checkout** (keystone gotcha: worktree `down_revision` → multiple
  heads).
- **Open questions:** does an explicit per-conversation selection override a *pinned* default? (No,
  by definition.) Does a schedule's declared mode override the agent default? (Yes.)

---

## Wave C — New activation paths
*Mostly composition of shipped primitives. Each new transition type needs its own Log category +
MonitoringEventType + cost/metrics dimension, or it phantom-zeros (keystone Part V).*

### C-1 · Orchestration-driven — modes as role-scoping for agent teams
A supervisor (or workflow) assigns a mode to each **sub-agent** it spawns: investigators in
`investigate`, a synthesizer in `plan`, an executor in `operate`. Mode becomes the bounded-delegation
primitive for multi-agent work — the cleanest tie to the multi-agent authoring initiative. **This is
the "mode complements handoffs" thesis made concrete**: the supervisor *binds* a mode onto each
spawned sub-agent (per-agent tool scoping is already the industry norm); the mode is the *reusable
named scope*, the handoff is the *transfer*.
- **Seam:** the workflow **Agent Caller node** (`modules/workflows/`) and supervisor spawn path —
  thread `operating_mode` into the sub-conversation's `conversation_metadata` exactly as the
  scheduler threads it (A5). The keystone already names "mode propagation into agent-call nodes" as
  the hook; this develops it.
- **Open questions:** does the sub-agent's own `mode_policy` gate the supervisor's assignment (yes —
  least privilege), and what's the failure mode if it denies?

### C-2 · Event-driven — the escalation ladder
A structured climb up the destructiveness axis, each rung gated by human approval:
`investigate → plan → operate`. The agent works narrow, and *requests* the next rung via the
existing approval backbone; on approval, the mode is set and the surface widens. Directly tracks
the graduated-autonomy literature (CSA Autonomy Levels; "Levels of Autonomy for AI Agents") and
the MCP step-up-authorization pattern — we'd ship the *mechanism* the standards describe as *levels*.
- **Seam:** `request_approval` / `WorkflowApprovalRequest` at `safe_tool_node` (already the
  privilege-escalation gate per keystone A7b) → on grant, `mode_activation.set_operating_mode`.
  Reuses the work-followup backbone end-to-end.
- **Open questions:** is the ladder authored (a mode declares its "next rung up") or free-form?

### C-3 · Event-driven — incident lockdown
On an incident, drop affected agents to read-only (`investigate`) until cleared. **Reuse, don't
rebuild:** this is a `DegradationState` action / `activity_control` posture that sets a pinned
default mode, **not** a new ecosystem-wide mode column.
- **Seam:** `degradation_action_service.py` action that pins `investigate`; the resolver already
  intersects `check_activity_allowed()` (keystone A7), so the two compose.
- **Open questions:** auto-trigger thresholds vs. operator-only; does lockdown cover `interactive_chat`
  (the activity-readiness gate deliberately never pauses chat — mirror that).

---

## Wave D — Advanced safety (interception runtime)
*The heaviest wave; genuinely new runtime beyond subtraction. Depends on Phase 0's
subtractive-vs-interception + posture-only resolutions. Each can be deferred independently.*

### D-1 · Supervised mode (approval-routing)
The agent keeps its tools, but mutating calls in scope route through approval. Unlike subtraction
(tool absent) this is *interception* (tool present, gated). The "I trust you to propose, not to
commit" posture. Established pattern (LangGraph HITL middleware, Semantic Kernel filters, MS Agent
Framework).
- **Seam:** mark the mode's in-scope mutating tools as `tool_requires_approval` at `safe_tool_node`
  (the gate exists; the new part is mode-driven application rather than per-tool authoring).
- **Research adjustment (load-bearing):** make interruption **risk-tiered** — pause only on
  destructive / high-risk calls, **not** on *every* mutation. Blanket approval degrades into
  rubber-stamping (approval fatigue is the documented failure mode); "interrupt on destructive
  action" is the practical sweet spot. Drive the tiering off the tool backbone's read-only /
  destructive annotation (name-prefix guessing is banned, per the work-followup fix).
- **Open questions:** batch / approve-session semantics? Overlap with B-1 pinned + C-2 escalation
  (supervised is the "stay, but gated" sibling of "climb a rung").

### D-2 · Dry-run / sandbox mode
The agent's mutating actions are **simulated and logged, not executed** — no real side effects.
Invaluable for testing an agent, rehearsing an autonomous job, or onboarding. Pure interception:
a no-op wrapper at tool execution that records intent. **We'd be slightly ahead of the frameworks
here** — it's a demanded capability (an open Claude Code feature request) but no major framework
ships "simulate the mutation, return a synthetic result" as a first-class feature, so there's no
reference implementation to copy.
- **Seam:** a wrapper in the executor's tool path (`graph_executor.py`) that, when the active mode
  is dry-run, short-circuits mutating tools to a structured "would have done X" result. The
  scratchpad/plan-reconstruction substrate already captures intent for read-back.
- **Research caveat (load-bearing):** a simulated call returns *synthetic success*, which the model
  then reasons over — downstream steps can corrupt, and an agent can't tell simulated from real
  (OpenClaw filed exactly this as a bug). **Label simulated results in the transcript** and decide
  return semantics deliberately (fabricated data vs. a bare "ok" — fabricated data risks nonsense
  chains, "ok" makes the rehearsal unrealistic).
- **Open questions:** how to classify "mutating" reliably (reuse the read-only/destructive
  annotation); do reads still hit live data (yes)?

### D-3 · Posture-only / style modes
If Phase 0 blesses it: `concise`, `explain` (teaching), `brainstorm` (commit nothing), `red-team`
(adversarial). `enforcement: advisory` already supports posture-without-narrowing mechanically —
this phase is **authoring + a UX decision** (do styles live in the same selector as scope modes, or
a separate control?), not new runtime.
- **Open questions:** one selector or two (scope vs. style are orthogonal — an agent could be
  `investigate` *and* `concise`); does that imply modes should **compose** (a scope mode + a style
  mode active together)? That is a deeper resolver change — flag it, don't assume it.

---

## Cross-cutting (carry the keystone's invariants forward)

- **Narrow, never grant.** Every new mode is a subset of the agent's surface; interception
  (Wave D) narrows *effect/friction*, still never grants. Security-review each resolver change.
- **Standards-mapping (new, first-class).** Modes must be *expressible-as / emittable-to* Microsoft
  **ACS**-style YAML (allow/deny/`require_approval` at the tool-execution checkpoint + audit emit)
  and **MCP** auth scopes, and map to **OWASP ASI** mitigations + **NIST** delegation-chain
  accountability. If gating lives *only* in `is_tool_allowed` and not the wire standards, we diverge
  from what a buyer audits against. Start as a mapping table; harden to emitted YAML when required.
- **Enforcement-point integrity is the real question.** Every mutation must funnel through *one*
  policy-enforcement point; a raw SQL/shell/HTTP tool in scope defeats a "no-destructive" mode
  regardless of the label (OWASP Agentic #4 — authorization must propagate to downstream tools).
  Audit that modes cannot be routed around; the credential boundary, not the mode label, limits
  blast radius.
- **Modes complement agents/handoffs.** Never position a mode as a replacement for a sub-agent. A
  mode is the reusable *scope* a handoff transfers, a supervisor binds, and an escalation mutates
  (see Landscape grounding). Keep the "why a mode, not another agent?" answer at hand.
- **Phantom-zero discipline.** New mode *families* auto-inherit the cost/metrics `operating_mode`
  grouping. New *transition types* (orchestration assignment, escalation grant, lockdown,
  dry-run intent) each need a `LogEntry` category + `MonitoringEventType` + a collector dimension,
  or they read 0.
- **Cache-first posture.** Every `prompt_addition` is a dynamic section under `prompt_budget.py`;
  keep new postures tight or they bust the cache / silently truncate.
- **No operator env knobs, no model literals.** Enablement via `mode_policy` + cascading config;
  any tier via the resolver, never a hardcoded model.
- **`activity_control` intersection.** A mode never re-enables a paused activity category — the
  resolver already enforces this; new activation paths (Wave C) must not bypass it.
- **Migrations on a non-worktree checkout** (B-2's `mode_policy` shape; any new field). Worktree
  `down_revision` → multiple-heads at merge.
- **Commit granularity.** One logical change per commit; multi-commit branch → rebase-and-merge.

## Sequencing & dependencies

```
Phase 0 (decisions) ─┬─► Wave A (vocabulary)         ── independent, ship anytime
                     │     A-1 respond  ◄ start here (value)
                     │     A-5 cookbook ◄ start here (leverage)
                     │     A-2 operate · A-3 maintain · A-4 tiers
                     │
   pinned? ──────────┼─► Wave B  B-1 pinned ─► B-2 default-boot   ◄ elevate (best-practice gap)
                     │              │
                     │              ▼ (pinned enables)
   ─────────────────►└─► Wave C  C-1 orchestration · C-2 escalation · C-3 lockdown
                     │
 interception? ──────────► Wave D  D-1 supervised · D-2 dry-run · D-3 styles
```

**Recommended first cut:** A-1 (`respond`) + A-5 (cookbook) — highest value and leverage, zero
new runtime, no fork needed (the research confirms this order — `respond` rides the shipped
engagement capability and is converged best practice; the cookbook is the established "custom modes"
pattern). Then ratify Phase 0's **pinned** decision and build B-1 — it closes the best-practice gap
and unblocks the entire untrusted-agent quadrant. Everything else is prioritized per stakeholder
appetite.

## Verification (lean on the established loop)

The deterministic proof from Capability A holds: enforcement is **structural** (forbidden tools
absent), so a unit assert on the resolved tool set is the core check, and the live agent-chat
demo (a write-requiring prompt → the agent reports it lacks the tool) is the experiential one.
Per new phase:
- **Unit:** the resolver returns the correctly intersected surface; pinned withholds `exit_mode`;
  default-boot falls back correctly; dry-run wrapper no-ops a mutating call.
- **Smoke (no-LLM):** `lf tools call smoke`; round-trip any new authoring/package paths.
- **Package round-trip:** `ecosystem_round_trip --action install` carries the new modes; export
  under `AdminSessionLocal`.
- **Self-chat (agents-as-code):** via `POST /api/external/tools/execute` drive an agent into the
  new mode and assert narrowing/refusal; browser self-chat at `laborforge.local` when a provider is
  healthy (gate on health on the throwaway dev stack).

## Open questions for the stakeholder (to resolve while expanding phases)

1. **Pinned modes — who may pin?** Operator-only, or also supervisor agents / schedules?
2. **Mode composition** — can a scope mode and a style mode be active together (Wave D-3)? This is
   the single biggest resolver-design fork hiding in the roadmap.
3. **`respond` vs `content_creation` boundary** — re-scope the latter, or let them overlap?
4. **Escalation ladder** — authored ("next rung") or free-form approval?
5. **How many *canonical* modes is too many?** Recommendation: keep the canonical set to "primary
   colors" (the 4 + `respond` + maybe `operate`/`maintain`) and invest in the **authoring cookbook**
   so tenants self-serve domain modes — resist canonical-set bloat.
6. **Why a mode, not a sub-agent?** Settle the crisp answer (Landscape grounding) — the dominant
   multi-agent metaphor is handoffs, and reviewers / buyers will ask.
7. **Which governance vocabulary do we map to first** — ACS YAML, MCP scopes, or both — and is the
   mapping a build item or a documentation item?

---

## Related documentation
- [`AGENT_MODES_AND_RESUMPTION_KEYSTONE.md`](./AGENT_MODES_AND_RESUMPTION_KEYSTONE.md) — the foundation (planes, Capability A/B)
- [`AGENTIAL_AUTONOMY_GATING_SPINE.md`](./AGENTIAL_AUTONOMY_GATING_SPINE.md) — the autonomy axes a mode intersects
- [`ENTITY_SERVICE_PATTERN.md`](./ENTITY_SERVICE_PATTERN.md) — the write-spine new modes join
- [`PROMPT_COMPOSITION.md`](./PROMPT_COMPOSITION.md) — the cache-first prompt postures live in
- [`../features/LOCAL_CODING_AGENT_INTEGRATION.md`](../features/LOCAL_CODING_AGENT_INTEGRATION.md) — the self-verification loop

**External landscape (2026 validation — what to map onto and watch):**
- Microsoft **Agent Control Specification (ACS)** / Agent Governance Toolkit — closest governance standard; allow/deny/`require_approval` at five checkpoints + audit emit
- **OWASP** Top 10 for LLM Apps (LLM06:2025 Excessive Agency) + Top 10 for Agentic Applications v1.0 (Dec 2025)
- **MCP** authorization spec (2025-11-25, step-up scopes); OpenAI Agents SDK / Anthropic multi-agent (handoffs, orchestrator-workers) — the agents/handoffs metaphor a mode complements
- **NIST** AI RMF + CAISI agentic profile (delegation-chain accountability); **Singapore** Model AI Governance Framework for Agentic AI (Jan 2026, "bounded authority"); EU AI Act Art. 14 (human oversight; high-risk enforcement Aug 2026)
