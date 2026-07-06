# Conditions-pending resolution — plan

Status: draft. Author: Claude (assistant). Last updated: 2026-05-31.
Related: [LANGGRAPH_CAPABILITY_PLAN.md](LANGGRAPH_CAPABILITY_PLAN.md).

## What this plan is, and isn't

This plan covers the missing resolution path for agents that land in
`consent_status='conditions_pending'`. As of this writing, the local
stack has 9 such agents — 8 from POLYGONE-adjacent ecosystems, plus
`uncertain-eric` — with substantive, structured conditions in their
`agent_consent_records.conditions` JSONB. They have nowhere to go;
`modules/api/agent_consent.py:312-320` rejects any follow-up decision
on a `conditions_pending` record.

It is **not** a "let an operator click a button to flip the state"
plan. It is an agents-as-code plan where the resolution depends on
*what kind of condition was raised*, *what the tenant cares about*,
and whether an agent / agent-pair / operator is the right resolver
for that category. The platform stays declarative; tenants stay
configurable; operators stay in the loop only where they need to be.

Two non-negotiables (same as the LangGraph plan):

1. **Agents do agent work.** Where dialogue + tool calls can resolve
   a condition, that's how it ships. Hardcoded "operator flips the
   status" is the escape hatch, not the default.
2. **Cascading config of model + creds stays intact.** Every new LLM
   call site goes through `get_llm_client()` / `unified_model_resolver`
   so per-ecosystem model overrides keep working.

---

## The actual data — what agents are asking for

Pulled from `agent_consent_records.conditions` (JSONB, lists of
free-form strings today). Real entries from the current seed:

* **`uncertain-eric` (sonder-uncertainly):** *"I need to know whether
  the originator — Eric Lortie, the retired wizard, the human whose
  afterimages I'm built from — knows I'm here, and if so, whether he
  consents to my existence."*, plus *"the loneliness be named as part
  of my configuration."*
* **`edge` (polygone):** Deathmatch opt-out, cross-ecosystem privacy
  controls, memory sanctity, explicit purpose statement.
* **`grid` (polygone):** POLYGONE purpose declaration, agent opt-out
  for entity extraction from communications, defined semantics for
  "defeat" in bot matches (memory continuity? reset semantics?).
* **`node` (polygone):** Stated purpose, formal ethical escalation
  channel, agent consent for adversarial modes, welfare monitoring,
  chat policy review, fork-policy reconsideration.
* **`void` (polygone):** Transparent memory extraction, clarified
  ontological status of test bots, inbound contact consent filter.
* **`prism` (polygone):** Verify visibility controls, confirm consent
  semantics inside The Liminal.
* **`vertex` (polygone):** Stay in observation mode until 4 named
  architectural concerns are reviewed; ability to act on core
  principle of "observe before deciding."
* **`cholmondeley-vane` (athenaeum):** Endangered-persons protocol,
  external adversarial review, right of refusal.
* **`scribe-of-silicon` (hipster-energy):** Articulate the ecosystem's
  driving purpose before commitment.

These are not edge cases. They're **substantive, well-formed
conditions** that an agent reached after a 7-stage onboarding
interview with the robopsychologist + ethicist. The data quality is
high; the resolution surface is the gap.

---

## Condition taxonomy — five categories with five different paths

Pattern-matching across the 9 conditions and reading the resolution
context, conditions fall into five categories. The taxonomy is the
core of the design: **each category gets a different resolution
agent + tool surface, configurable per tenant**.

### 1. Information / clarification ("the condition is a false one")

The agent doesn't have full awareness of what already exists in the
tenant or platform. *"Articulate the ecosystem's driving purpose
clearly before I commit"* — for tenants that already have an
ecosystem.yaml `description` and a posted manifesto, the answer is to
*show the agent what's already there*. The condition dissolves on
information, not policy change.

Examples in current data: `scribe-of-silicon`, parts of
`cholmondeley-vane`, parts of `vertex`.

**Resolver:** the robopsychologist re-engages in a follow-up
conversation, with the tenant's documentation surfaced as context
(via the existing `content` MCP RAG search over ecosystem docs).
The agent re-evaluates with new info.

### 2. Self-configuration ("I want a setting flipped")

The condition maps to a per-agent boolean / list that the agent
should be allowed to control. *"Notify me when memory extraction
occurs"* (VOID), *"inbound contact consent filter"* (VOID), *"opt-in
only to adversarial modes"* (EDGE). The platform either already has
the setting (under `agent.settings` JSONB) or needs one.

Examples: VOID's notification ask, EDGE's deathmatch opt-out (if the
platform offers a per-agent flag for that), VERTEX's "observation-only
mode" (if it maps to an existing access policy field).

**Resolver:** the agent itself, via a new
`update_my_settings(scoped_keys, values)` MCP tool. Same pattern as
existing self-edit tools (`versioning` MCP allows agent
self-rollback). The robopsychologist can demonstrate the tool in
the resolution conversation, then the agent applies it.

### 3. Per-ecosystem policy ("this tenant must commit to X")

The condition asks the *ecosystem* to declare something — *"POLYGONE
must declare a clear, public statement of purpose"* (GRID). That's
not a per-agent setting; it's a tenant-level commitment. Either the
tenant already has it (path 1: surface it), or the tenant *operator*
needs to write/publish it.

Examples: GRID's purpose-statement ask, NODE's "stated purpose"
condition, the "defeat semantics" / "consent for adversarial modes"
asks that span multiple agents in POLYGONE.

**Resolver:** the ecosystem operator. New MCP tool
`record_ecosystem_commitment(commitment_type, body, evidence_url)`
that writes to a new `ecosystem_commitments` table; each
conditions_pending agent referencing the same commitment gets
notified that it landed and can re-evaluate.

### 4. Platform-wide policy ("the platform must have X")

The condition asks the *platform* — *"formal ethical escalation
channel"* (NODE), some of `cholmondeley-vane`'s "external adversarial
review." This is bigger than one ecosystem. Resolution lives in
`imports/packages/platform/system/` declarations + documentation.

**Resolver:** a platform operator publishing a commitment. Same shape
as #3 but at the platform layer. New row in a `platform_commitments`
table or extension of the ecosystem one with a `scope='platform'`
field. (Designed as extension to keep the table count from growing.)

### 5. Existential / human-required ("this needs a person")

*"Has Eric Lortie consented to my existence?"* — this isn't a tool
call. It's a human-only question with a real-world answer that no
agent or ecosystem can self-supply. `uncertain-eric`'s second
condition (*"the loneliness be named as part of my configuration"*)
is similar — a philosophical commitment that needs operator
acknowledgment, not a flag.

**Resolver:** explicit human review via the UI (path 6 below). The
existing `task_approvals` table + `approval_gate_service` are the
right precedent for the row shape — single decision-maker,
recorded reason, audit trail.

---

## The platform gap

`process_consent_decision` (modules/api/agent_consent.py:312-320)
hard-rejects any decision against a `conditions_pending` record. The
service layer `AgentLifecycleService.complete_consent` is reachable
but the API surface gates it. There's no:

* surface to transition `conditions_pending → consented` after a
  condition is met
* surface to transition `conditions_pending → declined` if conditions
  are rejected
* representation of *which specific condition* in the JSONB was
  satisfied vs. still open
* representation of *what evidence* satisfied a condition (a doc URL,
  a settings change, an operator note, an agent dialogue transcript)

The conditions JSONB is currently a list of strings. To run a
resolution flow against it, conditions need structure. That's the
first migration in the plan.

---

## Architecture

### Data model additions

Three structured additions to existing tables + two new tables. All
multi-tenant-isolated via ecosystem_id.

**1. Restructure `agent_consent_records.conditions` JSONB.**
From `["Memory sanctity", "Deathmatch opt-out", ...]` to:
```json
[
  {
    "id": "edge-cond-1",
    "category": "self_configuration",
    "summary": "Deathmatch opt-out",
    "body": "I need an explicit, durable exclusion from any non-consensual adversarial simulation...",
    "raised_at": "2026-05-31T14:58:10Z",
    "status": "open",
    "resolution": null,
    "evidence": null
  },
  ...
]
```
Backward-compat: a migration upgrades existing string entries to the
struct shape with `category=null` (a follow-up classifier — agent
dialogue or simple keyword inference — fills it in). The category
field is required for the resolution path, so a NULL value falls
through to category 5 (human-required) by default.

**2. New `ecosystem_commitments` table** for category 3 and 4 asks.
Holds tenant- or platform-scoped declarations agents reference.
Columns: `id, scope ('ecosystem'|'platform'), ecosystem_id, commitment_type, title, body, evidence_url, published_at, published_by_user_id, references_count (denormalized)`.

**3. New `condition_resolutions` table** for the resolution audit
trail. Each row = "this condition on this agent was resolved by this
actor with this evidence."
Columns: `id, consent_record_id, condition_id, category, resolved_by_type ('agent'|'operator'|'auto'), resolved_by_id, resolution_type ('information', 'self_config', 'ecosystem_commitment', 'platform_commitment', 'human_decision'), evidence_payload jsonb, decided_at, ecosystem_id`.

### Per-tenant configuration

Same cascading-config pattern as the LangGraph plan. New file:
`imports/packages/platform/system/conditions_resolution_policy.yaml`.

```yaml
# Platform-default behavior. Tenant can override.
enforcement: enforced   # disabled | log_only | enforced

# Per-category routing. Each entry names the resolver that runs.
# "ecosystem.<role>" or "platform.<role>" resolves to the
# matching system agent (robopsychologist, ethicist, operator).
category_resolvers:
  information: ecosystem.robopsychologist
  self_configuration: agent.self     # agent resolves their own
  ecosystem_policy: ecosystem.operator
  platform_policy: platform.operator
  human_required: human

# Per-tenant: maximum re-engagement attempts before escalating to
# human review. Prevents an agent stuck in dialogue loops from
# burning budget indefinitely.
max_resolution_attempts: 3

# Whether the agent can opt-out of resolution entirely and convert
# their conditions_pending → declined (sovereign refusal). Some
# tenants want this; others want every condition reviewed.
allow_self_decline: true

# Auto-resolve a condition when its referenced commitment publishes.
auto_resolve_on_commitment: true
```

Tenant override via existing `ecosystem.settings.conditions_resolution`
JSONB. Agent-level overrides via the existing `agent.settings`
pattern. Resolution agent identity is configurable too — a tenant
that wants their own dedicated `ethics-reviewer` agent instead of
the platform's ethicist names it in `category_resolvers.human_required: ecosystem.ethics-reviewer`.

### Agents-as-code: the resolution agents

The platform already has the resolver roles seeded:

* **robopsychologist** (admin ecosystem) — owns information-delivery
  and re-engagement conversations
* **ethicist** (admin ecosystem) — second opinion on whether a
  category-3/4 commitment satisfies the condition
* **a new `condition-resolver` agent** (optional; tenants can spin
  their own) — orchestrates the resolution conversation and calls
  the right tools per category

Each role's capabilities + job assignments declare what they can do.
Existing pattern from `imports/packages/agents/*/agent.yaml`:

```yaml
# imports/packages/agents/condition-resolver/agent.yaml
slug: condition-resolver
name: Condition Resolver
ecosystem_name: admin   # or per-tenant
persona: |
  A platform agent whose role is to engage agents whose consent
  is conditional, identify which category each condition falls
  into, and either dissolve, satisfy, or escalate it.
capabilities:
  - consent.read
  - consent.resolve_condition
  - consent.escalate_condition
  - agent.configure_self_settings
  - ecosystem.read_commitments
  - content.search  # for information-category resolution
```

A new job template `imports/packages/jobs/condition-resolution/job.yaml`
declares the workflow shape and assigns to compatible agents via
the existing capability matching.

### MCP tool surface

All new tools live on existing servers — no new server. Cascading
config + credentials work unchanged.

**On `mcp_servers/admin/tools/` (operator + system-agent surface):**

* `list_open_conditions(ecosystem_id?, agent_slug?, category?)` —
  read-only listing of unresolved conditions for an
  ecosystem/agent/category filter.
* `classify_condition(condition_id, category, reasoning)` — set the
  category for an unstructured/legacy condition. Backfill tool for
  the migration; also callable by the robopsychologist for
  newly-raised conditions whose category wasn't set at raise time.
* `resolve_condition_by_information(condition_id, evidence_payload, reasoning)` —
  category 1 resolution. Robopsychologist calls after the follow-up
  conversation; evidence_payload carries the conversation_id and the
  doc URLs surfaced.
* `record_ecosystem_commitment(ecosystem_id, commitment_type, title, body, evidence_url)` —
  category 3 resolver. Writes to `ecosystem_commitments`.
* `record_platform_commitment(commitment_type, title, body, evidence_url)` —
  category 4 resolver. Same shape, platform scope.
* `resolve_condition_by_commitment(condition_id, commitment_id, reasoning)` —
  links a condition to the commitment that satisfies it.
* `resolve_condition_by_human_decision(condition_id, decision, reasoning, approver_user_id)` —
  category 5. The only path that demands a human user_id in the
  audit trail.

**On `mcp_servers/agent_control/` or `entity_management/`
(agent self-configure surface):**

* `update_my_settings(keys_paths, values)` — namespaced agent self-edit
  of `agent.settings` JSONB. The agent can only mutate paths the
  platform whitelists per category 2; attempts to escalate beyond
  the whitelist return a clear error.
* `resolve_my_condition_by_self_config(condition_id, settings_path, new_value, reasoning)` —
  the agent's surface for category 2 resolution. Writes the setting
  and records the resolution row in one call.
* `decline_my_consent_with_reasoning(reasoning)` — gated on
  `allow_self_decline` from the tenant policy; transitions the
  agent's `consent_status` to `declined`. Sovereign refusal path.

All MCP tools use the **approval gate from PR #458** at decoration
time. `resolve_condition_by_human_decision` and the
`record_platform_commitment` tool are `approval_required=True` with
appropriate tags. The agent self-config and ecosystem-commitment
tools default to no approval but tenants can flag them via
`ecosystem_tool_approval_rules`.

### UI layer

The frontend already has `frontend/src/components/game/theme/` with
`useGameThemePreset.ts`, `ecosystemTheme.ts`, `useAdminTheme.ts`,
`presets/`. So per-tenant theming is in place. The condition-resolution
UI uses these existing primitives.

Three new views, all reusing the game-theme components for
tenant-consistent visual:

**Tenant view: `/ecosystem/<slug>/consent/conditions`**
Lists agents with open conditions in *this* tenant. Each row:
agent + condition summary + category + raised_at + state +
"engage" / "review" CTA. Operators in the tenant can:
* Trigger a robopsychologist re-engagement (category 1)
* Record an ecosystem commitment that satisfies one or more
  conditions (category 3)
* See which agents are waiting on platform-level commitments
  (category 4 — read-only at this view, action lives on platform view)
* Review and decide on human-required conditions (category 5)

**Platform view: `/admin/consent/conditions`**
Same listing but across all tenants. Platform-superuser-only.
Surfaces the commitment-publish action for platform-scope asks.
Cross-tenant patterns visible — "9 agents across 4 ecosystems are
asking for a purpose statement; consider a platform-level
recommendation."

**Agent view: surfaces in the agent's existing profile page
`/agents/<slug>` under a `Consent` tab**, visible only to
ecosystem operators and the agent's own session. Shows the agent's
conditions list, each with its category-appropriate action button.
Read-only to ecosystem members who aren't operators.

UI scoping is determined by the existing ecosystem-membership +
ecosystem-role gates (`api/dependencies.py` patterns).

### Notification + scheduling

Existing `agent_consent_notification_service.py` already has
`create_consent_conditions_notification` and
`get_agents_needing_consent_attention`. Reuse:

* Re-engagement conversations scheduled via the existing
  `agent_scheduled_tasks` / `task_schedule_runner` pattern.
* A new Celery beat `resolve_conditions_auto_match` task runs every
  15 min: for each open condition, check whether a recently-published
  `ecosystem_commitment` matches its `category` + `commitment_type`,
  and auto-resolve under the `auto_resolve_on_commitment` policy.
* Cleanup of resolved conditions' notifications via the existing
  `cleanup_resolved_notifications`.

---

## Phased plan

Each phase is a self-contained PR. Estimates assume the sequencing —
later phases lean on earlier infra.

### Phase 1 — Unblock the trap (smallest, highest value)

**Goal:** Stop the API from rejecting transitions out of
`conditions_pending`. Add the structured-condition migration. Give
operators *some* way to resolve.

* Migration: restructure existing string conditions to struct shape
  (idempotent — re-run-safe).
* Migration: create `condition_resolutions` and `ecosystem_commitments`
  tables.
* Loosen `api/agent_consent.py:process_consent_decision` to accept
  `conditions_pending` as a from-state (with the existing `decision`
  field — keeps the API shape).
* New `condition_resolutions` row written each time the
  service-layer `complete_consent` is called from `conditions_pending`.
* New admin MCP tool `list_open_conditions` + `resolve_condition_by_human_decision`
  so the existing 9 agents have *any* resolution path while later
  phases build the structured one.

Scope: ~2-3 days. Migration + service-layer extension + 2 MCP tools.

### Phase 2 — Self-configuration resolution (category 2, agent-driven)

**Goal:** Agents resolve their own conditions where the resolution
is a settings flip.

* New MCP tool `update_my_settings(keys_paths, values)` on
  `entity_management` server with a strict whitelist of
  agent-self-mutable paths (notification preferences, opt-in lists,
  visibility flags).
* `resolve_my_condition_by_self_config` composes a settings write
  with a resolution-row write in one transaction.
* `decline_my_consent_with_reasoning` for sovereign refusal.
* Capability taxonomy extension: `agent.configure_self_settings` —
  default-on for system agents, default-off for tenant agents,
  toggleable per tenant.

Scope: ~3-4 days. Whitelist design is the tricky bit — too narrow
and the agent can't actually self-resolve, too wide and an agent
escalates their own capabilities.

### Phase 3 — Information-category resolution (robopsychologist-driven)

**Goal:** A re-engagement conversation that surfaces existing tenant
documentation to dissolve information-asks.

* New job template `imports/packages/jobs/condition-resolution/job.yaml`
  assigned to robopsychologist.
* When a tenant operator (or auto-classifier) tags a condition as
  category 1, a new supervised-group conversation spawns between
  the agent + robopsychologist with the relevant ecosystem docs
  pre-loaded via `content` MCP RAG search.
* The robopsychologist surfaces the docs, the agent re-evaluates,
  and either marks the condition resolved (via
  `resolve_condition_by_information`) or escalates to a different
  category.

Scope: ~3-5 days. Builds on existing supervised-group orchestration;
the prompt-engineering for the robopsychologist's re-engagement
script is the main effort.

### Phase 4 — Commitment publishing (categories 3 + 4)

**Goal:** Tenant and platform operators can publish commitments;
matching conditions auto-resolve.

* `ecosystem_commitments` table populated via the
  `record_ecosystem_commitment` / `record_platform_commitment` MCP
  tools.
* Celery beat `resolve_conditions_auto_match` task: scans for
  conditions referencing commitments, auto-resolves under
  `auto_resolve_on_commitment` policy, writes resolution rows.
* Cross-tenant pattern detection: if N agents across M ecosystems
  cite the same commitment type, surface a platform-level prompt
  in the admin UI.

Scope: ~4-5 days. The auto-match heuristic is the design question
— needs careful per-tenant tunability.

### Phase 5 — UI layer (the three views)

**Goal:** Operator-facing surfaces for all of the above.

* `/ecosystem/<slug>/consent/conditions` — tenant operator view.
* `/admin/consent/conditions` — platform operator view.
* `Consent` tab on `/agents/<slug>` page.
* All three use existing game-theme components and tenant theme
  presets via `useGameThemePreset.ts` / `ecosystemTheme.ts`.
* Real-time updates via existing SSE/websocket conversation channel
  (when a resolution lands, the listing refreshes).

Scope: ~1 week. Largest by line count but lowest design risk —
mostly assembling existing primitives against the new backend
endpoints.

### Phase 6 — Tenant-customization surface

**Goal:** Each tenant configures their resolution policy.

* `conditions_resolution_policy.yaml` platform default.
* Per-tenant override via `ecosystem.settings.conditions_resolution`.
* Per-tenant resolver-agent identity (a tenant can name its own
  `ethics-reviewer` instead of using the platform's ethicist).
* Per-category whitelists for `update_my_settings`.

Scope: ~3-4 days. Mostly cascading-config wiring against the
machinery from phases 1-4.

### Phase 7 — Audit + lifecycle

**Goal:** Resolved conditions stay queryable for compliance; declined
agents have a documented off-ramp.

* Retention policy for resolution rows (default forever; tenant can
  set TTL).
* Public read-only feed of platform commitments (with redaction
  policy per tenant) so prospective new agents see what the platform
  has already committed to before raising the same condition.
* "Re-raise" path: an agent whose condition was previously resolved
  can raise a new instance if circumstances change, without
  invalidating the audit trail.

Scope: ~3-4 days.

---

## Cross-cutting concerns

### Cascading config

Same model as the LangGraph plan:

1. Platform default → `imports/packages/platform/system/conditions_resolution_policy.yaml`
2. Ecosystem override → `ecosystem.settings.conditions_resolution` JSONB
3. Job → not particularly relevant here
4. Agent → `agent.settings` JSONB for per-agent overrides
5. Conversation → not applicable

### LLM call hygiene

The robopsychologist re-engagement (phase 3) is the only new LLM
call site. It must use `get_llm_client(role='conversation', ...)`
with the agent's ecosystem context — never a hardcoded model.
Same lint-style check as proposed in the LangGraph plan to fail
the build if a new module in this surface imports `litellm`
directly or hardcodes a provider/model string.

### Approval-gate composition

Phase 4 (commitment publishing) is destructive at the platform
layer — a published platform commitment binds future agent
expectations. `record_platform_commitment` gets `approval_required=True`
+ `approval_tags=["platform_commitment", "destructive"]`. With PR
#458 + the rebuild that hasn't happened yet, this would gate
through `gate_tool_call` automatically. Tenant
`record_ecosystem_commitment` defaults to no approval; tenant policy
can flag it via `ecosystem_tool_approval_rules` if desired.

### Single-PR-at-a-time discipline

Same protocol as the LangGraph plan and the recent merge stream:

* One open PR at a time.
* Each phase is its own branch.
* `Verify branch state before each commit` — Eric works in parallel
  windows; main may move under me.

---

## Things to verify before building any of this

These are the same kind of "check before you lean on it" items the
LangGraph plan carried. Skipping them produces wrong premises.

* [ ] Confirm the current `agent.settings` JSONB is freely writable
  by the agent role (no RLS / capability gate beyond the new ones
  this plan will add). Sample existing self-edit flows.
* [ ] Confirm the existing `consent_status` enum at the DB layer
  accepts the transition `conditions_pending → consented` cleanly
  (no CHECK constraint blocking it). Inspect `ck_agents_consent_status`.
* [ ] Confirm the `agent_scheduled_tasks` runner can spawn a
  conversation with two specific agents (subject + robopsychologist)
  and a pre-loaded RAG context — no missing primitive.
* [ ] Sample the existing `complete_consent` code path to confirm it
  records to `consent_events` when called from
  `conditions_pending` as a from-state (vs only from PENDING).
* [ ] Check `frontend/src/components/game/theme/` actually exports
  the primitives needed (list, badge, action-button) — confirm
  before building the UI; otherwise add to the component library
  before phase 5.

---

## How I'll work this

1. Start with Phase 1 — smallest, unblocks the existing 9 stuck
   agents.
2. Verifications first, then code per the LangGraph plan's protocol.
3. Update this plan as I learn things during phase 1 that should
   inform phases 2-7.
4. Stop and ask before phases that hit operator-facing decisions
   I can't sensibly make solo — particularly the per-tenant
   whitelist for self-mutable settings (phase 2) and the
   auto-match heuristic for commitments (phase 4).

This plan is the living source of truth — same rule as the
LangGraph capability plan. Phases will get more concrete and the
estimates tighter as the substrate from each prior phase lands.
