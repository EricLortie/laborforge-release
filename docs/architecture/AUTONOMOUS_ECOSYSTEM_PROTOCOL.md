# AEP — Autonomous Ecosystem Protocol (working title)

**Status:** PROPOSED — protocol-shaped internals first, spec extraction second.
**Date:** 2026-06-12 (renamed from "Autonomous Agent Protocol" same day — see §6).
**Parent plan:** [AGENTIAL_AUTONOMY_GATING_SPINE.md](AGENTIAL_AUTONOMY_GATING_SPINE.md).
**Reference implementation:** `modules/services/oversight_policy_service.py` +
`imports/packages/platform/system/oversight_policy.yaml` (Phase 0, merged).

---

## 1. The gap in the protocol landscape

| Protocol | Standardizes | Steward |
|---|---|---|
| **MCP** | model ↔ tool/resource access | Anthropic → open spec |
| **A2A** | agent ↔ agent task exchange (tasks, artifacts, agent cards) | Google → Linux Foundation |
| **ACP / ANP / AGNTCY** | agent discovery + messaging variants | various |
| **Microsoft ACS / AGT** | *policy authoring* for agent governance (YAML checkpoints) | Microsoft (beta) |
| **← missing →** | **autonomy governance at runtime** — how an autonomous principal discovers what oversight an action requires, how approval lifecycles resolve, how jurisdiction constraints apply, how decisions are audited | **nobody** |

Every serious agent platform reimplements this ad hoc (LaborForge itself accreted ~12 partial
versions — see the parent plan §1). And note the namespace: the existing protocols are all
*agent*-something, all point-to-point. None of them govern **populations** — what a bounded
collection of autonomous processes may do, under whose oversight, in which jurisdiction. That is
the ecosystem-level question, and it is LaborForge's home turf: the platform's premise is
**agential ecosystems operating autonomously by default**, which forces the governance protocol to
be ecosystem-first rather than human-workflow-first.

**AEP is to autonomy governance what MCP is to tool access**: a vendor-neutral contract for the
question *"what level of oversight does this action require — here, for this principal, in this
scope, in this jurisdiction, right now?"* and for the lifecycle that follows the answer.

## 2. Strategy: protocol-shaped internals → extracted spec

Exactly how MCP happened. We do **not** block launch on spec design:

1. **Now (v0, internal):** the Oversight Policy spine (parent plan Phase 0–2) is built with
   protocol discipline — versioned vocabulary, transport-agnostic message shapes, documented
   contracts, no LaborForge-isms in the core objects. The platform is the reference implementation.
2. **Post-launch (v0.x, extraction):** the contracts in §5 are extracted into a standalone spec
   repo (spec + JSON Schemas + a thin SDK), permissively licensed. The platform declares
   conformance rather than ownership of the vocabulary.
3. **Later (v1, governance):** if adoption warrants, donate to a neutral foundation — mirroring
   A2A → Linux Foundation. This *strengthens* the Canadian-government handover story: a public
   institution adopting an open protocol is a stronger position than adopting one vendor's
   internal convention.

## 3. Scopes: every principal is an ecosystem

The protocol's load-bearing abstraction. A **scope** is a bounded population of autonomous
processes under a shared policy overlay and a shared audit stream. Scopes nest:

```
jurisdiction ⊃ platform ⊃ ecosystem (tenant) ⊃ org / team ⊃ agent ⊃ execution
```

**A single agent is the minimal ecosystem.** Externally it presents one identity; internally it is
already a population — tool invocations, sub-agents, workflows, scheduled processes — under one
policy overlay (`agent.settings["oversight"]`) and one audit stream. Like a human: an individual
to the world, a collective inside.

This is why there is **no "individual protocol" and "collective protocol."** There is one
protocol over scopes, and the single-agent case is its unit case. One leads to the other by
construction: when an agent spawns workers, founds a team, or installs an org role, its scope
gains children — same primitives, no mode switch. Conversely, an entire tenant ecosystem can act
as a single principal (an ecosystem-level scheduled job, a federated request) and is governed by
exactly the same decision shape, one level up.

### 3.1 The governance law (implemented in Phase 0)

Two kinds of policy input exist, and the distinction is what makes nesting safe:

- **Overlays** (bidirectional) come from the chain of scopes that **govern** you:
  platform → admin → tenant. A governing scope may raise *or lower* base oversight levels within
  its mandate — that is tenant sovereignty, and it is the whole point: a sovereign-government
  tenant dials strict, a startup tenant dials fully autonomous, on the same platform.
- **Floors** (raise-only, composed by `max()`) come from contexts that **constrain but do not
  govern**: the law (jurisdiction frameworks → `region_floors`), the deployment reality
  (environment → `environment_floors`), and the principal's own self-restraint
  (`agent.settings["oversight"]`).
- **Self-modification only tightens.** Any scope acting on *itself* may add caution, never shed
  it; and enforcement mode never decreases inward (a tenant cannot self-disable the platform's
  enforcement floor).

The Phase-0 resolver implements precisely this: overlays via cascading config, floors via
raise-only `max()` composition, fail-closed everywhere.

### 3.2 Scope-creating capabilities

Some capabilities don't act *within* a scope — they create new ones (`org.create_team`,
`org.create_role`, `admin.create_ecosystem`, `admin.create_user`). Scope creation is
governance-shaping, which is why the platform policy document defaults these to `agent_review`
and `dual_control` rather than `autonomous`. The capability rollout (parent plan §4) is, in scope
terms, the rollout of *self-organization*: agential ecosystems acquiring the gated ability to
grow their own structure.

### 3.3 Federation

A peer platform is a sibling scope-tree. An A2A task handoff between trees carries the resolved
`OversightDecision` as task metadata, so the receiving tree knows under what oversight the work
was authorized — a natural v0.x extension, not a v0 requirement.

## 4. Design principles

1. **Autonomy is the default.** The protocol's zero value is `AUTONOMOUS`. Oversight is something
   a policy *adds*; absence of policy means the principal proceeds. (Inverse of enterprise
   approval systems, which default to "ask.")
2. **Agent-legible by default.** LLM agents behave according to expectations set by their training
   and their tool surface. In the absence of a clearly defined protocol, they improvise. So every
   AEP surface must be conventional and self-explanatory: gate outcomes arrive as ordinary MCP
   tool results with a plain-language `reason`, a stable `status` vocabulary, and explicit
   next-step affordances ("wait", "check status with X", "a reviewer has been notified"). An agent
   that has never seen AEP should behave correctly on first contact.
3. **Oversight ≠ humans.** Levels L1–L2 are agent-supervised (audit streams, agent reviewers).
   Humans enter the loop only at L3+. A fully-agential ecosystem can run a complete governance
   stack with zero humans, and a regulated tenant can demand humans at every step — same protocol.
4. **Jurisdiction is a first-class input**, not an application concern. Compliance frameworks
   (PIPEDA, ITSG-33, …) map to oversight floors and residency constraints inside the protocol —
   floors, because the law is a scope that constrains the platform without being governed by it.
5. **Decisions are explainable.** Every decision carries its `source` (which policy layer decided)
   and the floors applied. Auditability is a protocol property, not an implementation courtesy.
6. **Fail closed, degrade honestly.** A resolver error yields `HUMAN_APPROVAL`, never silent
   passage. Enforcement modes (`log_only` → `enforced`) make rollout observable before binding.

## 5. Protocol objects (v0 vocabulary)

These are the contracts the platform implements now; names below are the protocol terms and the
code terms.

### 5.1 Scope
A governance boundary per §3: identity, parent, policy overlay, audit stream. v0 implements the
chain jurisdiction → platform → tenant → agent (org/team scopes arrive with the Phase-3
capability rollout; execution scopes with Phase-1 chokepoint wiring).

### 5.2 Capability
A namespaced action identifier: `category.action` (e.g. `content.create`, `admin.create_ecosystem`),
with wildcard (`content.*`) and category (`content`) matching. **Already exists** as the platform
capability taxonomy (`capability_taxonomy.yaml`, matching in
`modules/mcp/capability_inference.py::capability_matches`). AEP adopts it unchanged.

### 5.3 OversightLevel
The ordered ladder (parent plan §2.1):

```
L0 AUTONOMOUS · L1 OBSERVED · L2 AGENT_REVIEW · L3 NOTIFY
L4 HUMAN_APPROVAL · L5 DUAL_CONTROL · L6 FORBIDDEN
```

Comparison is by rank; **floors** are expressed as "at least L*n*" and compose by `max()`.

### 5.4 Decision
Request: `(capability, principal, scope, context)`.
Response (`OversightDecision`):

```jsonc
{
  "level": "human_approval",          // OversightLevel
  "enforcement": "log_only",          // disabled | log_only | enforced
  "capability": "communication.external_send",
  "source": "policy:communication.*", // which policy entry set the base level
  "floors_applied": ["environment:prod:...", "region:PIPEDA:communication.*"],
  "reason": "External sends require human approval under this tenant's PIPEDA profile."
}
```

Pure/idempotent — *deciding* never mutates state. Implemented by `OversightPolicyService.decide()`.

### 5.5 Oversight Lifecycle
What happens after a decision at L2+: `requested → pending → approved | denied | timed_out |
escalated`, with async resolution (the caller may block, poll, or resume via a continuation
token). Implemented today by `ToolApprovalRequest` + `ApprovalGateService` (L4/L5),
`TaskApprovalService` (L2), `contact_human`/`NotificationService` (L3), and the LangGraph
resume path (`runtime_approval_service`). AEP names the lifecycle; the executors are
implementation detail.

### 5.6 Policy Document
The cascading policy shape (platform default YAML → tenant overlay → agent floor), versioned
`aep_version: 0`. The platform's `oversight_policy.yaml` is the reference document; tenant
overlays live in cascading config (`ecosystems.settings["oversight"]`).

### 5.7 Jurisdiction Assertion
A tenant's declared compliance frameworks + residency constraints
(`DataResidencyPolicy.strategy_config`: `compliance_frameworks`, `allowed_regions`,
`on_violation`). Frameworks map to oversight floors (`region_floors` in the policy document);
residency constraints gate data-movement capabilities (parent plan Phase 2).

### 5.8 Audit Event
Every L1+ decision and every lifecycle transition emits an auditable record (who/what/level/
source/outcome/timestamps). v0: structured logs (`oversight.decision`) + `ToolApprovalRequest`
rows where a gate fires; a dedicated event stream is a v0.x concern.

## 6. Naming (flagged for sign-off at spec-extraction time)

- **AEP — Autonomous Ecosystem Protocol** (recommended working title, adopted in this rename).
  Rationale: the protocol governs *scopes*, and every scope is an ecosystem — the agent is the
  minimal case (§3), so "agent protocol" undersold the actual content. "Ecosystem" also stands
  apart from the crowded agent-protocol namespace (A2A/ACP/ANP), and it is the platform's own
  thesis as a protocol name. Known collision: **Adobe Experience Platform** is "AEP" in martech —
  a different demographic from agent-infrastructure adopters; judged acceptable.
- **AAEP — Autonomous Agential Ecosystem Protocol**: the collision-free fallback. Costs: four
  letters, unpronounceable next to MCP/A2A, and "autonomous + agential" is redundant — agential
  ecosystems are autonomous by construction. Use "agential ecosystem" as the *concept* term in
  prose; keep the protocol name at three words.
- **AAP — Autonomous Agent Protocol**: rejected. Collides with Red Hat's **Ansible Automation
  Platform** — the same operator demographic this protocol courts — and "agent" framing misses §3.
- Vocabulary borrowed deliberately: "checkpoint" framing from Microsoft ACS where it maps cleanly;
  enforcement modes from the platform's own approval gate.

## 7. Relationship to MCP and A2A in this stack

- **AEP gates MCP**: an oversight decision point sits in front of MCP tool dispatch (internal
  `base_server.call_tool` and the external tool gateway) — the "MCP security gateway" pattern,
  generalized. MCP stays ignorant of AEP; the gate speaks MCP-conventional tool results back to
  the agent (principle #2).
- **AEP complements A2A**: A2A negotiates *what* agents do for each other; AEP governs *under what
  oversight* an autonomous action proceeds — including across federated scope-trees (§3.3).

## 8. v0 conformance = parent plan Phases 0–2

No separate workstream. Phase 0 (decision spine — **merged**) ships §5.1–5.4 + 5.6; Phase 1
(chokepoints) ships §5.5 wiring; Phase 2 (jurisdiction) ships §5.7 enforcement. The spec
extraction milestone is explicitly **post-launch**.
