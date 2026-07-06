# Agential Autonomy Gating Spine + Capability Rollout

**Status:** PROPOSED — plan of record for launch.
**Date:** 2026-06-12.
**Related:** [AUTONOMOUS_ECOSYSTEM_PROTOCOL](AUTONOMOUS_ECOSYSTEM_PROTOCOL.md) (AEP — the protocol shape of
this spine), [GOVERNED_AUTONOMOUS_MULTI_AGENT_ECOSYSTEM](../future-projects/GOVERNED_AUTONOMOUS_MULTI_AGENT_ECOSYSTEM.md) (vocabulary),
[AGENTIAL_ACTIVITY_CONTROL](../features/AGENTIAL_ACTIVITY_CONTROL.md) (implemented kill-switch),
[ENTITY_SERVICE_PATTERN](ENTITY_SERVICE_PATTERN.md) (write spine), the external-comms and
multi-agent-authoring initiatives.

---

## 0. North Star — do not lose this

LaborForge is a multitenant **autonomous AI ecosystem** — office space for agents and agential
organizations, which is a genuinely new kind of thing. The target state is **full agential
autonomy**: agents and agent-orgs operate, create, and self-organize *without a human in the loop
by default*.

Human involvement is **first-class but optional** — an overlay a tenant or jurisdiction can dial
**up**, never a precondition the platform bakes in. The platform's job is to be a **suitably complex
wrapper** around the autonomous systems so autonomy is **safe, auditable, and jurisdiction-aware
without being human-dependent**.

The gate is therefore *not* "**can** an agent do X?" — the answer is always **yes, eventually,
through the right capability**. The gate is:

> **What level of interaction does this action require — here, for this tenant, in this region,
> at this moment?**

This is also the handover story. The same wrapper lets a Canadian-government tenant run at a strict,
PIPEDA / ITSG-33, human-checkpointed profile while a startup tenant next door runs fully autonomous —
both expressed as **policy**, not code forks. (Strategic objective: donation to the Canadian
government as public infrastructure → sovereignty, compliance, handover-readiness.)

**Corollary that corrects earlier framing:** nothing is "human-only by design." `create_ecosystem`
and `create_user` are **admin-agent capabilities** gated at the strictest interaction tier — not
human-exclusive operations. "Operator/billing surfaces" (donations, subscriptions) are agent
capabilities with a strict default tier, relaxable per tenant.

---

## 1. The reframe: this is mostly *unification*, not green-field

An audit of the running platform found the wrapper is **~80% already built** — but as **~12 parallel,
overlapping gating subsystems** added incrementally over time (some by earlier, weaker iterations).
The launch work is to **unify the decision**, **add the two genuinely-missing axes**, and **wire the
gated capabilities through it** — not to start over.

| Existing subsystem | Where | What it already does | Role in the spine |
|---|---|---|---|
| **Approval policy + gate** | `services/approval_policy_service.py`, `approval_gate_service.py`, `models/tool_approval.py` | 4-layer cascade (conversation → agent-capability bypass → `EcosystemToolApprovalRule` → platform `approval_policy.yaml`), `enforcement` modes (`disabled`/`log_only`/`enforced`), fail-closed, DB-backed request rows, async long-poll resolution, 30-day audit | **Decision backbone + the HUMAN_APPROVAL executor.** Currently `log_only`, not yet wired into `graph_executor`. |
| **Task-approval rules** | `task_approval_service.py`, `EcosystemTaskApprovalRule` | Per-tenant `(task_type, action_type)` → `auto` / **`agent`** (Judge/Ethicist approves) / `manual` | The **AGENT_REVIEW** executor (oversight without humans). |
| **Activity control** | `activity_control/gates.py`, [doc](../features/AGENTIAL_ACTIVITY_CONTROL.md) | 4-scope cascade (system→ecosystem→agent→conversation), already wired into **8 execution sites**; kill-switch by category | The **FORBIDDEN/kill-switch** leg; proven chokepoint pattern. |
| **Guard oversight** | `services/computer_control/guard_oversight.py`, `conversations/interrupt_config.py` | Risk-tiered **non-blocking** oversight: AUTO / GUARD_ASYNC / GUARD_SYNC / HUMAN | Reference for the **graduated ladder**; the OBSERVED/AGENT_REVIEW legs. |
| **Consent gate** | `conversations/consent_gate.py`, `agent_lifecycle_service.py` | Per-agent existence consent (`consented`/`exempt`/…) before an agent acts | Precondition, orthogonal to per-action gating. |
| **Osprey inline gate** | external tool gateway + `get_osprey_config` | Cascaded per-tool risk classification (allow/reject/challenge) | Risk-signal input to the decision. |
| **Security pipeline** | `security/config.py` (+ classifiers/validators) | 5-tier cascaded I/O safety, `sensitivity` levels | Content-safety leg, orthogonal. |
| **Autonomy quality gate / quotas** | `autonomy_quality_gate.py`, `scheduler/autonomy_config.py`, `resource_management/` | Gate scheduled work by value; load-aware autonomy shaping; `ecosystem.settings.agent_autonomy` | Resource axis, orthogonal but cascades the same way. |
| **HIGH_RISK_TOOLS** | `conversations/interrupt_config.py` | Hardcoded per-tool approval routing (human/agent/both/auto/dynamic) | **Older, overlapping** — consolidate *into* the spine. |
| **`request_approval` (human-interaction MCP)** | `mcp_servers/human_interaction/server.py` | Notification + in-chat "approval pill", org-hierarchy escalation, LangGraph resume | The **notification/UI surface + async-resume** legs. |
| **Payment gate** | `services/payment_gate_service.py`, `models/payment_gate_request.py` | Structural twin of the approval gate for payments | Confirms the gate idiom is the platform standard. |
| **Workflow ApprovalMixin** | `workflows/nodes/mixins/approval.py` | Node-level HITL (`approvers`, `escalation_chain`); `_notify_approvers` still a stub | Workflow-surface enforcement leg. |

**The two genuinely-missing pieces:**

1. **A unified, capability-keyed decision** that resolves *one* interaction level for *any* action
   from *all* the axes — instead of N subsystems each answering a slice. Today the decision is
   fragmented and the strongest one (`ApprovalPolicyService`) keys on tool-name+tags, **not** on the
   capability taxonomy, has **no region layer**, and is **not yet wired** into the main executor.
2. **Region / jurisdiction enforcement.** The data-residency *models* exist
   (`DataResidencyPolicy`, `EcosystemDataResidencyConfig` at `_models_core.py:11565` — with
   `allowed_regions`, `on_violation`, `compliance_frameworks: [PIPEDA, ITSG-33]`) and a test pins the
   Canadian-government shape, but **no service consults them at request time**
   (`tests/unit/test_data_residency.py::TestEnforcementGap`). Region is also absent from every gating
   cascade.

---

## 2. Target architecture

### 2.1 The Oversight Level ladder (the spectrum of *required involvement*)

One ordered ladder expresses "level of oversight required." **L0–L2 are fully autonomous (no
human).** Humans only enter at L3+.

> **Naming note:** earlier drafts called this "interaction level / interaction policy." Renamed to
> **oversight** because `interaction_policy` already means chat-access policy in this platform
> (`access_policy.interaction_policy.default_chat_policy`) — overloading it would be
> operator-hostile. The ladder, semantics, and phases are unchanged.

| Level | Name | Who acts / gates | Built from |
|---|---|---|---|
| **L0** | `AUTONOMOUS` | Agent acts, no gate. Default for low-risk. | — |
| **L1** | `OBSERVED` | Agent acts; audited; async agent (Guard) may flag post-hoc. | Guard `GUARD_ASYNC`, `log_only` |
| **L2** | `AGENT_REVIEW` | A **second agent** (Judge/Ethicist/Guard/supervisor) must approve before commit. | `TaskApprovalService` "agent" tier, Guard `GUARD_SYNC` |
| **L3** | `NOTIFY` | Agent acts; a human is notified non-blocking and can intervene/undo in a window. | `contact_human` / `NotificationService` |
| **L4** | `HUMAN_APPROVAL` | Blocks on a human approve/deny. | `ApprovalGateService.await_decision` |
| **L5** | `DUAL_CONTROL` | N approvers / multi-party (most sensitive: tenant creation, credentials, finance). | approval `all_approve` strategy |
| **L6** | `FORBIDDEN` | Capability disabled in this context. | `activity_control` |

L2 is the heart of the autonomy vision: **oversight without humans.**

### 2.2 The decision — `OversightPolicyService` → `OversightDecision`

A single resolver (extends the proven `ApprovalPolicyService` shape) that emits:

```
OversightDecision {
  level: OversightLevel,          # L0–L6
  enforcement: disabled|log_only|enforced,
  approver_set: [...],            # for L2/L4/L5 — resolved via org-structure roles
  residency: {action, allowed_regions, frameworks},  # from the region axis
  source: default|admin|tenant|agent|capability|region|environment,
  reason: str,
}
```

**Resolution inputs (fail-closed: any error → `HUMAN_APPROVAL`, mirroring
`approval_policy_service.py:224`):**

- **Capability** — keyed on `capability_taxonomy.yaml` IDs (`category.action`, wildcard-aware via
  `capability_inference.capability_matches`). The base level per capability.
- **Tenant** — `CascadingConfigManager` new namespace `oversight`
  (default → admin → ecosystem, via the existing `_deep_merge` / `_get_ecosystems_batch`; clone the
  `get_osprey_config` template). Plus the existing `EcosystemToolApprovalRule` rows.
- **Agent** — `agent.settings["oversight"]` overrides (**raise-only**: the self-configurable
  surface may add caution, never shed it); `is_platform_agent` / admin-cascade and
  `consent_status` preconditions.
- **Environment** — `get_current_environment()` (`prod` raises the floor). No bespoke env knobs.
- **Region / jurisdiction** — `EcosystemDataResidencyConfig` →
  `DataResidencyPolicy.strategy_config.compliance_frameworks`; a jurisdiction can raise the floor
  (e.g. PIPEDA tenant ⇒ external-send ≥ L4) and supplies residency `allowed_regions` / `on_violation`.

**Cascade precedence (highest wins):** conversation carve-out → agent → capability override →
region floor → environment floor → tenant rule → admin default → platform default.

### 2.3 Enforcement — one decision, consulted at every chokepoint

The decision is resolved once and applied at the existing seams (we do **not** build a new
transport):

- **Internal agent path** — `mcp_servers/_framework/base_server.call_tool` → close the documented
  internal-bypass gap (`base_server.py:359-365`): resolve the spine per call, keyed by the tool's
  inferred capability.
- **External agent path** — fold the spine into `ExternalToolGateway.execute_tool` alongside Osprey.
- **Entity writes** — `entity_management` services consult the spine on create/update, complementing
  `_check_tenant_scope` / `_refuse_platform_creation`.
- **Level → executor mapping:** L4→`ApprovalGateService`; L2→`TaskApprovalService`/Judge;
  L3→`contact_human`/`NotificationService`; L1→Guard async; L5→approval `all_approve`;
  L6→`activity_control`. Approver resolution → org-structure `find_users_by_org_role` + escalation
  chain (replaces the gate's hardcoded "ecosystem superadmin").

### 2.4 Reuse vs. build

- **Reuse:** capability taxonomy as policy keys; `CascadingConfigManager` for default→admin→tenant;
  `CallerContext.can_cross_tenants` for the system/admin bypass; the
  decorator-metadata + dispatch-time gate idiom (approval/payment) for application; the org-structure
  routing, `contact_human`, `runtime_approval_service` resume, and the `approval_banner` UI for legs.
- **Build:** `OversightPolicyService` (decision) + `oversight` cascading namespace;
  `data_residency_service.py` (the documented enforcement gap); the two chokepoint hooks
  (internal + external) or a shared helper.
- **Consolidate (don't extend):** `HIGH_RISK_TOOLS` and the standalone `request_approval` path fold
  behind the spine over time.

---

## 3. Phased rollout

### Phase 0 — Decision spine (launch-critical core)
- [ ] Define `OversightLevel` ladder + `OversightDecision` contract (extend `ApprovalPolicyService`'s).
- [ ] `OversightPolicyService` resolver over `CascadingConfigManager` (`oversight` namespace)
      + agent + capability layers; fail-closed to `HUMAN_APPROVAL`.
- [ ] Seed platform defaults (`imports/packages/platform/system/oversight_policy.yaml`) keyed by
      capability class (destructive / credential / external_send / platform_creation / financial → high;
      read/author → L0–L1). Ship `enforcement: log_only`.
- [ ] Decision audit + dry-run/simulation (reuse `ToolApprovalRequest` retention).
- [ ] Contracts are protocol-shaped per [AUTONOMOUS_ECOSYSTEM_PROTOCOL.md](AUTONOMOUS_ECOSYSTEM_PROTOCOL.md)
      (AEP v0 — protocol-shaped internals now, spec extraction post-launch).

### Phase 1 — Wire the chokepoints (still `log_only`)
- [x] **Dispatcher chokepoint** (`modules/mcp/client_manager.call_tool`, SECTION 1C, via
      `modules/services/oversight_dispatch.py`): resolves the capability-keyed decision once per
      tool call. Covers **both internal and external** agents — the `ExternalToolGateway`
      executes through this same path, so a separate gateway gate would double-decide.
      `log_only` audits + proceeds; `enforced` blocks `agent_review`/`human_approval`/
      `dual_control`/`forbidden` with agent-legible payloads pointing at the existing
      approval/escalation affordances (`notify` proceeds — non-blocking by definition).
- [x] **`check_oversight`** introspection tool (human-interaction server) + taxonomy leaf
      `human_interaction.check_oversight` — agents can ask what oversight applies *before*
      acting; `decide()` is pure, so checking never mutates state.
- [ ] `base_server.call_tool` scope-gating (the internal-bypass gap at `base_server.py:359-365`)
      as server-side defense-in-depth behind the dispatcher gate.
- [ ] Entity writes: `entity_management` services consult spine on create/update.
- [x] **`agent_review` executor** (`modules/services/oversight_review_service.py`): reviewer
      agents (Guard / Ethicist / Auditor, `review.reviewers` in the policy document,
      tenant-overridable; tenant-first then admin cascade; never self-review) judge enforced L2
      calls via a **single direct LLM call** — no conversation, no tools (recursion-proof, no
      stub-convo slop). Verdicts land on `ToolApprovalRequest` rows
      (`decision_source="agent:<slug>"`) — same lifecycle and audit as human approvals. Failure
      always moves toward MORE oversight: no reviewer / backbone circuit open / unparseable
      verdict → human escalation; timeout → denied. (Inverts the legacy `task_approval_service`
      fail-open posture.)
- [x] **`notify` executor** (`oversight_dispatch._dispatch_notify`): enforced L3 actions proceed
      and a human is informed non-blocking (`NotificationService`, superadmin targeting mirroring
      the approval gate's dispatcher). Notification failure never blocks — but is logged loudly,
      since a silent failure would quietly degrade the "a human can intervene" property.
      `log_only` soaks stay side-effect-free (no notifications).
- [ ] Map remaining levels to executors: `human_approval`/`dual_control` →
      `ApprovalGateService` lifecycle (today the enforced-mode refusal directs the agent to
      drive the lifecycle itself via `request_approval`).
- [ ] Approver resolution via org-structure roles + escalation chain.

### Phase 2 — Region / jurisdiction axis (sovereignty; launch-critical for handover)
- [x] **`services/data_residency_service.py`** over the existing residency models — first
      enforcement consumer (closed `TestEnforcementGap`, upgraded to `TestEnforcement`):
      `get_assertion` (policy ⊕ custom overlay), `check_region` (allow-list governs; unknown
      destination under a pin = violation — compliance must be provable; `on_violation`
      reject/warn/log_only honored), `check_instance` + fleet sweep against the instance's own
      asserted region (`instance.region` in `instance_config.yaml`). Structured
      `residency.decision` logs; `check_*` never raises, read failures refuse movement.
- [x] **Storage-placement wiring**: both `FileStorageService` upload paths gate on
      `check_region(resolve_storage_provider_region(provider), action="storage_placement")`
      before bytes move. Provider region from `provider_config` (`region`/`location`;
      unresolved `${...}` templates count as unknown); local/database providers resolve to the
      instance region.
- [ ] Federation / external-send wiring: gate outbound cross-instance handoffs on
      `check_region` (target = peer instance's asserted region).
- [x] Feed `compliance_frameworks` into the spine as a region floor (shipped with Phase 0:
      `region_floors` in the oversight policy document).
- [ ] Seed a **"sovereign / government" tenant profile** (strict interaction + PIPEDA/ITSG-33 residency)
      and a **"fully autonomous" profile** — both pure cascading config, proving the spectrum.

### Phase 3 — Gated capability rollout (the gap items)
Each = `entity_management` service (if missing) + MCP create tool routed through it (no direct ORM) +
a default interaction-level binding. See §4.

### Phase 4 — Consolidation + launch hardening
- [ ] Fold `HIGH_RISK_TOOLS` and standalone `request_approval` behind the spine; deprecate duplicates.
- [ ] Flip `enforcement: enforced` for launch-critical capability classes (with region defaults).
- [ ] Per-tenant "autonomy profile" summary (the handover artifact).

---

## 4. Gated capability rollout (the gap items)

The missing agent capabilities found in the CRUD/reference audit, reframed as **capabilities to build
+ gate** (not human-only operations). Each routes through an `entity_management` service per the write
spine; `publish_content` (PR #758) is the reference.

| Capability | Entity | Service needed? | Default level | Notes |
|---|---|---|---|---|
| `content.create_category` | `ContentCategory` | new `ContentCategoryService` (or fold into ContentService) | L1 OBSERVED | Pairs with `publish_content`; smallest, ship first. |
| `media.finalize_avatar` | `AgentAvatar` | reuse `avatar_self_design_service` | L0 AUTONOMOUS | `design_my_avatar` must **materialize the row**, not just return an image_id. |
| `org.create_team` / `org.assign_member` | `Team`/`TeamMembership` | `OrgStructureService` (exists; expose creates) | L2 AGENT_REVIEW | Self-organizing orgs — supervisor agent reviews. |
| `org.create_role` / `org.assign_role` | `OrgRole`/installs/assignments | `OrgStructureService` | L2 AGENT_REVIEW | Same axis as teams. |
| `eval.create_dataset` | `EvalDataset` | new service | L1 OBSERVED | QA agent currently can add cases but not the parent suite. |
| `jobs.author_template` | `JobTemplate` | `JobService` (exists; add from-scratch authoring) | L2 AGENT_REVIEW | Today only `import_external_job`. |
| `admin.create_ecosystem` | `Ecosystem` | `EcosystemService` (exists; `_refuse_platform_creation`) | **L5 DUAL_CONTROL**, region-aware | **Admin agent only.** Tenant provisioning. |
| `admin.create_user` | `User` | new admin service | **L4/L5**, region-aware | **Admin agent only.** |
| `donations.create_*` / `subscriptions.create_*` | tiers/campaigns | existing services | **L4 HUMAN_APPROVAL** (relaxable) | Financial; Stripe-backed. |
| (fix) comment/react `subject_type` drift | — | align `COMMENTABLE_SUBJECT_TYPES` ↔ `SUBJECT_TYPE_MODELS` | — | Adjacent silent-failure bug (already chipped). |

---

## 5. Launch gate (definition of done)

- [ ] Spine resolves **and enforces** (not `log_only`) for launch-critical capability classes
      (destructive, credential, external_send, platform_creation, financial).
- [ ] `data_residency_service` enforces `allowed_regions` + `on_violation` for data-movement /
      external-send.
- [ ] `create_ecosystem` / `create_user` exist as **admin-agent** capabilities at DUAL_CONTROL,
      region-aware.
- [ ] Launch-critical gap create-tools shipped + gated (§4).
- [ ] A documented **sovereign/government** profile and a **fully autonomous** profile, both pure
      cascading config — the spectrum is demonstrable, not theoretical.
- [ ] One decision path: `HIGH_RISK_TOOLS` + standalone `request_approval` folded behind the spine
      (or explicitly scheduled post-launch with a tracking note).

---

## 6. Decisions & open questions (for sign-off)

1. **Ladder naming/granularity** — proposed L0–L6 above. Adjust names/count if preferred (it's the
   one thing that ripples through config + UI).
2. **Launch scope** — recommend: Phases 0–2 + capability rows {category, avatar, create_ecosystem,
   create_user} are launch-blocking; teams/roles, eval, jobs authoring, donations/subscriptions can
   land just after if needed. Confirm the launch line.
3. **Consolidation timing** — recommend building the spine *alongside* the existing subsystems and
   migrating enforcement incrementally (do **not** rip out `activity_control` — it's wired into 8
   sites). Decision layer unifies first; enforcement legs migrate per phase.
4. **Region source of truth** — residency models exist but `instance_config.yaml` has no region field;
   confirm region is per-tenant (`EcosystemDataResidencyConfig`) with a deploy-level default from the
   GCP region (CLI already defaults to `northamerica-northeast2`).

---

## 7. Why it was never finished (so we don't repeat it)

The gating grew **per-workflow, reactively** — each surface added its own gate when it needed one, so
the platform accreted ~12 overlapping mechanisms instead of one spine. Read/route tools were added
eagerly; create tools and the unifying decision lagged. "Looks-covered" decoys (e.g.
`create_document_file` vs a real `Content` row; `design_my_avatar` returning an image but no
`AgentAvatar`) hid gaps because a similarly-named tool returned success. The fix is structural: **one
capability-keyed decision spine**, every capability bound to a default interaction level, region as a
first-class axis — so a new capability is autonomous-by-default and gated-by-policy from day one.
