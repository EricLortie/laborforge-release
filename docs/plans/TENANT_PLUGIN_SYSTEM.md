# Tenant Plugin System (tenant-authored code / "mods")

## Overview

Today every tenant-authorable extension is **declarative** — skills are prompt
templates, workflows are DAGs of platform-defined functions, jobs are tool
bundles, custom fields are JSON-Schema. No tenant-supplied *executable code*
ever crosses the trust boundary. That is deliberate (it is the same boundary as
the credential model: tenants never ship logic into the domain that holds
`APP_SECRET`), but it caps what a tenant can build. The hipster-energy "tools"
are the canonical example of the ceiling: the BDEF / ULM formulas
(`imports/packages/platform/ecosystems/hipster-energy/skills/formulas/*.yaml`)
are real formulas — `BIIF = Σ(Aᵢ×Iᵢ)/N` — but they can only be *approximated by
an LLM reading a prompt*, never *computed*.

This plan adds a first-class **`plugin`** entity: well-scoped, tenant-authored
runnable files that flow through the **existing** package-audit + approval
pipeline, execute in the **existing** E2B/Firecracker sandbox with zero ambient
authority, and attach to platform behavior only at **declared hook points**. The
proof-of-value is seeding the hipster-energy formula family as real computed
plugins bound to three different hook types (skill backend, computed custom
field, tenant instinct scorer).

The good news, established during design: **~70% of the machinery already
exists** and is reused unchanged. The net-new trust surface is small and
contained.

A plugin runs **unattended in a sandbox**, so *watching what it does* is part of
the trust story, not a nice-to-have — and that observability layer just landed in
this repo. The live-agent-view substrate ported from origin PR #1080 (spec:
`docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md`) is exactly it: a plugin's
execution publishes to the **activity bus**, a deterministic **channel-policy**
gate decides what each audience sees, and the **`live_viewport`** artifact makes
it watchable — the "viewport into agential activity" this whole effort started
from. See the `presentation.*` capability domain
(`imports/packages/platform/system/capability_taxonomy.yaml`).

## Where we are (current-state map)

| Capability | Status | Anchor |
|---|---|---|
| Declarative extensions (skills/jobs/workflows/custom fields) | ✅ tenant-authorable | `modules/import_package/reader.py`, `modules/custom_fields/service.py` |
| Isolated code execution (Firecracker microVMs) | ✅ exists, **agent-facing only** | `modules/mcp_servers/terminal/executors/e2b_sandbox.py` |
| Execution contract (`ExecutionRequest`/`Result`, tiers, timeouts) | ✅ exists | `modules/mcp_servers/terminal/executors/base.py` |
| Package trust pipeline (analyzer, `strict` profile, risk score, verdict) | ✅ exists | `modules/import_package/analyzer.py`, `security.py` |
| Signing (Ed25519) | ✅ exists | `modules/import_package/signature_verifier.py` |
| Agent code-auditing (Guard/Auditor over packages) | ✅ exists | `mcp_servers/admin/tools/package_analyzer_tools.py` |
| Runtime tool-call approval gate (cascading policy) | ✅ exists | `modules/services/approval_policy_service.py`, `approval_gate_service.py` |
| Tiered oversight (AUTO / GUARD_ASYNC / GUARD_SYNC / HUMAN) | ✅ exists | `modules/services/computer_control/risk_classifier.py`, `guard_oversight.py` |
| Universal versioning (deploy/rollback, 7 entity types) | ✅ exists | `modules/services/version_service.py` |
| Scoped host-callback for out-of-process actors | ✅ exists (external agents) | `modules/providers/external_agents/tool_gateway.py` |
| Workflow function seam gated on `allowed_modules` | ✅ exists (only `modules.*`) | `modules/workflows/nodes/function_call.py:104` |
| Activity bus — per-session fan-out of agent/plugin activity (fail-open) | ✅ **just landed** (PR #1080) | `modules/conversations/activity_bus.py` |
| Channel-policy core — per-audience read/redaction/write gate | ✅ **just landed** (PR #1080) | `modules/conversations/presentation_channels.py` |
| Watchable surface (`live_viewport` artifact) + `presentation.*` capabilities | ✅ **just landed** (PR #1080) | `frontend/src/components/artifacts/LiveViewportArtifact.tsx`, `capability_taxonomy.yaml` |
| **Tenant code entity + tenant-scoped sandbox dispatch + hook binding** | ❌ **missing — this plan** | — |

The gap is exactly one entity in the middle: a code-carrying package that (a)
rides the audit/approval pipeline, (b) dispatches to the sandbox with tenant
scoping, and (c) binds to declared hooks. Everything around that hole is built.

## Design principles

1. **The sandbox is the security boundary; the audit is a filter.** An LLM/AST
   review tells you what code *looks like* it does, not what it does at runtime
   (dynamic imports, obfuscation, data-dependent branches, time bombs). Agent
   code-auditing is defense-in-depth. The **runtime containment (Firecracker +
   no credentials + egress deny)** is load-bearing. "An agent approved it" must
   never be the boundary.
2. **Zero ambient authority.** Plugin processes get no `APP_SECRET`, no env
   secrets, no DB session, no network route to `/api/internal/credentials/secret`.
   Default-deny egress. The *only* way a plugin touches the platform is a narrow,
   capability-gated host callback carrying a scoped, short-lived token — the same
   posture MCP sidecars and external agents already use.
3. **RLS is never bypassed.** When a plugin reads/writes platform data through
   the callback, the host executes as `laborforge_app` (no `BYPASSRLS`) with the
   tenant's `ecosystem_id` context. A plugin can never reach another tenant's
   rows — fail-closed by the same policies in migration `7a1e9c0b2d4f`.
4. **Hook-bound, not ambient.** Code only runs at *declared entry points* with
   typed input/output contracts. No free-floating daemons, no "just runs." The
   manifest enumerates every hook the plugin binds and every capability it wants.
5. **Reuse the rails.** Analyzer + risk verdict, E2B executor, versioning, tool
   gateway, Guard oversight — all reused. New code is the entity, the reader, the
   runtime dispatcher, and the hook adapters. Minimal new trust surface.
6. **Declarative manifest + contained code.** The manifest is auditable config
   (hooks, capabilities, limits, egress allowlist). The code is the only new
   thing crossing the boundary, and it is sandboxed.
7. **Fail-closed and killable.** Platform ceilings bound every manifest value.
   The degradation system can disable a plugin exactly like it disables a
   degraded agent/ecosystem; quota/timeout/egress violations halt execution and
   raise incidents.
8. **Observable and audience-gated.** A sandboxed plugin runs unattended, so its
   activity is **watchable by default** — it publishes to the live-view activity
   bus and renders in the `live_viewport` artifact — and the channel-policy core
   decides *deterministically* what each audience (operator / tenant / public /
   audit) may see. Watching, and gating what watchers see, is part of the trust
   story — reused from the live-view substrate, not rebuilt.

## Architecture

```
                       ┌──────────────── author / seed ────────────────┐
                       │  imports/packages/plugins/<slug>/               │
                       │    manifest.json  (hooks, caps, limits, egress) │
                       │    plugin.py / *.js  (the code)                 │
                       └───────────────────────┬─────────────────────────┘
                                               │  ingest (import / seed / REST / MCP)
                                               ▼
   ┌───────────────────────────────────────────────────────────────────────┐
   │  PluginService  (write-spine convergence, versioned)                    │
   │    → analyzer.analyze() [strict + NEW code layer] → risk verdict        │
   │        <20 auto-approve · 20–64 human/Auditor review · ≥65 reject       │
   └───────────────────────────────────┬───────────────────────────────────┘
                                        │  approved + version deployed
                                        ▼
   Hook adapters (thin)          PluginRuntime                 E2B / Firecracker
   ─────────────────────         ─────────────────────         ──────────────────
   workflow function node   ┐    build ExecutionRequest    ┐   no secrets
   skill backend            ├──► + tenant scope + limits   ├──► default-deny egress
   instinct scorer (metric) │    + risk-tier (Guard)       │   cpu/mem/timeout cap
   computed custom field    │    dispatch, validate output │   scoped host callback
   event hook (post/cron)   ┘    envelope vs schema        ┘        │
                                        ▲                           │ capability-gated
                                        └───── host callback ◄───────┘  (laborforge_app,
                                              (tool_gateway, RLS-on)     tenant context)
```

## Phase 1 — the `plugin` entity + trust ingestion (no execution yet)

Goal: you can author/seed a plugin; it is read, risk-scored, approved/queued,
and versioned. Nothing runs yet. This lands the entity and proves the audit gate
end-to-end with zero runtime risk.

### 1.1 Package type + reader
- New `package_type: "plugin"`. Add `PluginPackageReader` in
  `modules/import_package/reader.py` mirroring `AgentPackageReader` /
  `OperatingModePackageReader` (each validates `package_type`, exposes
  `.validate()` and a `find_plugin_packages()` helper).
- Package layout:
  ```
  imports/packages/plugins/<slug>/
    manifest.json     # metadata + trust declarations
    plugin.py         # entry points (or index.js for node runtime)
    README.md
  ```

### 1.2 Manifest schema (the auditable contract)
```json
{
  "package_type": "plugin",
  "plugin_slug": "hipster-tools",
  "runtime": "python3.11",
  "target_ecosystem": "hipster-energy",
  "is_platform_agent": false,
  "entry_points": [
    { "name": "biif", "hook": "callable",
      "input_schema": {…}, "output_schema": {…}, "deterministic": true }
  ],
  "requested_capabilities": ["formulas.bdef"],      // scoped, risk-weighted
  "egress_allowlist": [],                             // default: none
  "limits": { "timeout_seconds": 10, "memory_mb": 256, "cpu": 1 },
  "source_files": ["plugin.py"]
}
```
Every field is auditable config. `entry_points[].output_schema` is the runtime
contract (validated like an instinct's Pydantic contract). `deterministic: true`
means "no host callback needed" — the cheapest, safest class (the pure formulas
are all deterministic).

### 1.3 DB model + versioning
- `TenantPlugin` (+ `TenantPluginVersion`) in `models.py` via a migration
  (`--autogenerate`). Fields mirror the manifest + `enabled`, `disabled_by`,
  `source_checksum` (SHA-256, drift detection like the Skill model), risk score,
  approval state.
- Register `plugin` as the **8th** universal versioning entity type in
  `version_service.py` (history / deploy dev→staging→prod / rollback / fork come
  for free).

### 1.4 Code-analysis layer in the analyzer
- Extend `analyzer.py` `strict` profile with a **code layer** (after structural /
  composition / security). Python AST scan flags: `os`/`subprocess`/`socket`
  imports, `eval`/`exec`/`compile`, `__import__`/`importlib` dynamic import,
  `open()` on absolute/`..` paths, `ctypes`, network libs not in the egress
  allowlist. Each is a risk factor feeding the **existing** score → verdict
  thresholds in `security.py` (auto-approve `<20`, mandatory review `20–64`,
  auto-reject `≥65`).
- Tenant-authored plugins run `strict`. Trust follows Decision 4: reuse the
  **existing** Ed25519 stack (`signature_verifier.py`) — unsigned / low-reputation
  authors are **forced to human review** (never auto-approve); signed authors with
  reputation earn an auto-approve-under-threshold lane. No new crypto.
- Guard/Auditor already run `analyze_package_imports`; they now also see plugin
  code findings and can be the reviewing agent on the mandatory-review path.

### 1.5 PluginService (write-spine convergence)
- Follow `docs/architecture/ENTITY_SERVICE_PATTERN.md` (ROW_FIELDS /
  IGNORE_FIELDS / `EntityResult`). Import / seed / REST / MCP converge here so a
  plugin created via any door is bit-identical. Add `TenantPlugin` to
  `WATCHED_ENTITIES` in `scripts/maintenance/check_direct_orm_writes.py`.

**Phase 1 deliverable:** seed or upload a plugin → analyzer risk-scores it →
lands `approved` or `pending_review` → versioned. No execution path exists yet,
so there is no runtime attack surface to secure.

## Phase 2 — sandbox runtime + tenant-scoped dispatch

Goal: invoke an approved plugin entry point in isolation and get a
schema-validated result. This is the phase where the security model is proven.

### 2.1 PluginRuntime service
- `PluginRuntime.invoke(db, plugin_slug, entry_point, typed_input, *, ecosystem_id,
  caller_agent_id=None, tier=None) -> PluginResult`. Mirrors the shape of
  `InstinctService.invoke_instinct` (never raises into caller; returns a result
  envelope; cost-attributed via `call_context`).
- Resolves the approved `TenantPlugin` row (refuses any non-`approved` state),
  reads the plugin source from its package, and **verifies the on-disk source
  checksum matches `source_checksum`** (tamper detection). Builds a runnable script
  (plugin source + the typed input + a thin harness that calls the entry point and
  prints the result), wraps it in an `ExecutionRequest` (`executors/base.py`),
  dispatches to the selected backend, parses the result envelope
  `{ ok, output, logs, error, duration_ms, executor }`, and **validates `output`
  against the entry point's `output_schema`** (contract violation ⇒ `ok=False`,
  like instincts).

### 2.2 Execution backends — pluggable, dev-local by default
The sandbox is a swappable `BaseExecutor` (Decision 1). Two backends ship; the
runtime picks by availability, so **no external dependency or spend is required to
develop or run the common case**:

| Backend | Isolation | When | Cost |
|---|---|---|---|
| **LocalSandboxExecutor** (`executors/local_sandbox.py`) | subprocess with a scrubbed env, `setrlimit` (cpu/mem/fsize/nofile), a hard wall-clock timeout, an ephemeral temp cwd, and a soft in-process network block for `egress_allowlist: []` | **dev default** + the deterministic / low-risk class in any env | free, self-hosted, no daemon, no key, no external containers |
| **E2BSandboxExecutor** (`executors/e2b_sandbox.py`, existing) | Firecracker microVM (own kernel) | prod / high-risk / non-deterministic-callback plugins | paid cloud, needs `E2B_API_KEY` |

Selection: E2B when `E2B_API_KEY` is set and the plugin's class warrants a microVM;
otherwise LocalSandbox. The interface is identical, so gVisor / self-hosted
Firecracker can be added later without touching `PluginRuntime`.

### 2.3 Isolation contract (the load-bearing part)
Enforced by whichever backend runs:
- **No ambient secrets/env.** The process gets a minimal scrubbed env
  (PATH / LANG / HOME-in-tmp only) — `APP_SECRET`, provider keys, and DB creds are
  unreachable. Fully enforceable in *both* backends and the primary guarantee of
  the local one.
- **Egress default-deny.** Only hosts in `manifest.egress_allowlist` are reachable;
  empty ⇒ no network. E2B enforces this at the microVM boundary. The local backend
  enforces it *softly* (in-process `socket` neutering + the audit gate already
  rejecting network imports for deterministic plugins). **Honest limit:** a plain
  subprocess shares the host kernel, so hard network/fs denial for *arbitrary
  untrusted* code needs a microVM/namespace backend (E2B, or self-hosted
  Firecracker/gVisor). The local backend is the right boundary for **deterministic,
  no-egress, low-risk** plugins (the formula class); higher-risk classes route to
  E2B. Because the backend is pluggable, the wall upgrades without a runtime rewrite.
- **Limits** from the manifest, each **clamped to a platform ceiling**
  (`plugin_limits.yaml`, authoritative-default source like `gutcheck_profiles.yaml`).
  cpu/mem via `setrlimit`, wall-clock via kill-on-timeout — both backends honor them.
- **Per-tenant quotas.** `PluginQuotaService` mirroring `vm_quota_service.py`:
  concurrent executions, monthly compute-seconds, cost caps per ecosystem.

### 2.4 The host callback (only for non-deterministic plugins)
- A plugin that needs platform data/tools calls back over a **single** narrow
  channel — reuse the external-agent tool-gateway semantics
  (`tool_gateway.py`): a scoped, short-lived token minted per execution, granting
  only the `requested_capabilities` the plugin was approved for.
- Host side executes as `laborforge_app` with the tenant `ecosystem_id`
  context → RLS enforced. The callback is capability + rate-limited, identical to
  how external agents are gated today.

**Phase 2 deliverable:** `PluginRuntime.invoke("hipster-tools", "biif", {...})`
returns a validated numeric result computed in the **local sandbox** (dev — no key,
no external container) or an E2B microVM (prod), with no credentials reachable and
no egress.

## Phase 3 — hook binding (how plugins attach to behavior)

Goal: plugins stop being invoked ad hoc and start *backing* platform features.
Each hook is a thin adapter: build typed input → `PluginRuntime.invoke` → apply
the runtime approval/oversight tier → return. Ship these seams incrementally.

| Hook | Seam | Binding syntax | Use case |
|---|---|---|---|
| **Workflow function node** | extend `FunctionCallNode.allowed_modules` to recognize a `plugin:` scheme (today gated to `modules.*` at `function_call.py:104`) → route to `PluginRuntime` | `function: "plugin:hipster-tools.biif"` | tenant logic inside a workflow DAG |
| **Skill backend** | Skill gains optional `backend: plugin:<slug>.<fn>`; when present the skill **computes** via the plugin instead of (or before) LLM prompting | `backend: plugin:hipster-tools.biif` | **turns the formula skills into real computed heuristics** |
| **Instinct scorer** | a tenant instinct on a generic `metric` contract (`{score, components, interpretation}` — see `docs/architecture/INSTINCTS.md`) delegates scoring to a plugin fn | `settings.instinct.scorer: plugin:hipster-tools.bima` | enforced reflex whose numbers are deterministic, not vibes |
| **Computed custom field** | custom-field definition gains `compute: plugin:<slug>.<fn>`, evaluated at write/read | `compute: plugin:hipster-tools.cram` | derived per-entity metrics (e.g. a `cram_score` on posts) |
| **Event hook** | `on_post_created` / `on_conversation_finalized` / Celery-scheduled invoke the plugin with the event payload | `hook: on_post_created` | reactive tenant automation |

Do **not** invent a new trigger surface beyond these — "hook-bound, not ambient"
(principle 4) is what keeps "runnable files" bounded.

## Phase 4 — governance, quotas, observability, lifecycle

- **Runtime oversight tiers.** Risk-tier each plugin execution
  (`computer_control/risk_classifier.py` model): deterministic/no-egress ⇒
  `AUTO`; capability callbacks ⇒ `GUARD_ASYNC`; sensitive scopes ⇒ `GUARD_SYNC`
  or `HUMAN`. Guard watches streams and raises incidents on anomalies
  (`guard_oversight.py`), no per-call human bottleneck.
- **Cost attribution.** `call_context(operation="plugin.<slug>.<fn>", …)` so
  compute + any LLM callbacks bill the caller ecosystem, like instincts.
- **Timeline + degradation.** Emit `plugin_invoked` events; a plugin that errors
  past threshold gets disabled by the integrity system (`disabled_by="integrity"`)
  exactly like a degraded agent — and, per the platform rule, does **not**
  auto-re-enable without investigation.
- **Versioned deploy/rollback** across dev/staging/prod workspaces via
  `version_service`.
- **Observability — watch the plugin work.** A plugin execution publishes its
  activity to the live-view **activity bus** (`activity_bus.py`,
  `session:{id}:activity`, fail-open) so an operator can watch it live via the
  `live_viewport` artifact — the same substrate the platform uses to watch any
  agent. The **channel-policy core** (`presentation_channels.py`) deterministically
  gates what each audience (operator / tenant / public / audit) may see of a
  plugin's stream — the redaction boundary a multi-tenant plugin surface needs,
  reused not rebuilt. A curating **`presentation-producer`** agent (capabilities
  `presentation.*`) is the v1 way to make plugin activity legible per audience;
  the deterministic audit channel (structured, no pixels) is the compliance view.

## Phase 5 — hipster-energy seeded test case ("Hipster Energy Tools" as real plugins)

The whole arc, proven in one ecosystem, exercising ingest + audit + approval +
sandbox + three hook types + tenant scoping + quotas.

### 5.1 The plugin package
`imports/packages/plugins/hipster-tools/` targeting `hipster-energy`, runtime
`python`, deterministic entry points implementing the formula math as code:

| Entry point | Implements | Source formula skill it backs |
|---|---|---|
| `biif(components)` | `Σ(Aᵢ×Iᵢ)/N` | `formula-bdef-biif.yaml` |
| `biima(components)` | cumulative BIIF | `formula-bdef-biima.yaml` |
| `bima(components)` | Belief Intensity & Manifestation | `formula-bdef-bima.yaml` |
| `bira(components)` | Belief Impact on Reality | `formula-bdef-bira.yaml` |
| `ulm_living/growth/essence/dynamic(components)` | ULM family | `formula-ulm-*.yaml` |
| `cram(components)` | Comprehensive Reality Assessment | `formula-cram.yaml` |

**Division of labor** (resolves the "who assigns the 0–10 sub-scores?" question):
the *subjective component scores* (e.g. "Alignment of Actions = 7") come from the
caller as structured input — supplied by an agent, a form, or an upstream
scoring instinct/LLM — and the plugin does the *deterministic aggregation*. This
keeps the plugin pure (no egress, `AUTO` tier) and puts the judgment where
judgment belongs. A later non-deterministic variant can call back through the
gateway to a scoring instinct if we want the plugin to source its own sub-scores.

### 5.2 Bindings (demonstrating the hook variety)
1. **Skill backend** — the existing `formula-bdef-biif` skill (and siblings) gain
   `backend: plugin:hipster-tools.biif`. Same skill surface agents already see;
   now it returns a computed score.
2. **Computed custom field** — add a `cram_score` custom field to hipster-energy
   posts with `compute: plugin:hipster-tools.cram`.
3. **Tenant instinct** — seed a hipster-owned `belief-dynamics` instinct
   (`metric` contract) whose scorer is `plugin:hipster-tools.bima`, plus a
   `hipster-tools` gutcheck profile. (This closes the earlier thread: tenant
   instincts backed by tenant code.)

### 5.3 Fixes the orphan gap
Recall no hipster agent currently declares `formulas.*`, so the formula skills
are seeded-but-unsurfaced. Phase 5 also grants `formulas.bdef` / `formulas.ulm`
to the relevant agents (`hipster-harmonizer`, `godels-phenomena-analyst`, …) so
the newly-computed skills actually reach an agent.

**Phase 5 deliverable:** a hipster-energy agent runs a gut-check / uses a skill /
reads a post and gets a *deterministically computed* BDEF/ULM score, produced by
tenant code that was audited, approved, versioned, and sandboxed.

## Implementation order

1. **Phase 1** (entity + audit gate) — highest value / lowest risk; no runtime.
2. **Phase 2** (sandbox dispatch + isolation contract) — the security-critical
   milestone; land behind a feature flag, dev-only first (`local` profile).
3. **Phase 3** in slices — skill backend first (directly serves the hipster
   use case), then computed custom field, then instinct scorer, then workflow
   node, then event hooks.
4. **Phase 5 seed** alongside Phase 3 slices — it *is* the integration test for
   each hook as it lands (single-ecosystem proof).
5. **Lever 1 (store publish/install)** once the hipster seed proves one ecosystem
   — thin add on the existing job-store pattern; makes plugins cross-ecosystem.
6. **Phase 4 + Levers 2–3** (governance, quotas/fairness, SDK versioning) harden
   before any non-`local` enablement.

Cross-cutting decisions to honor from step 1: runtime-pluggable manifest
(Decision 1), warm-pool-ready runtime (Decision 2), stubbed callback SDK
(Decision 3), reputation field on the entity (Decision 4). These are cheap now
and expensive to retrofit.

Gate progression on the smoke suite (`lf tools run smoke`) and a new
`tests/integration/plugins/` proving: unsigned tenant plugin → forced review;
approved deterministic plugin → runs in sandbox with no egress/secrets; egress
attempt → blocked; cross-tenant data access via callback → RLS-denied; quota
exhaustion → halted.

## Security considerations

- **Malicious/compromised plugin.** Contained by Firecracker + no ambient creds +
  egress deny + RLS-scoped callback. Audit is a filter, not the wall.
- **Data exfiltration.** No secrets in-process; default-deny egress; DB access
  only via capability-gated, RLS-enforced callback. A plugin sees only its
  tenant's rows and only the scopes it was approved for.
- **Resource abuse / DoS.** Per-tenant quotas + per-call cpu/mem/timeout ceilings;
  Guard velocity/anomaly detection halts runaway sessions.
- **Privilege escalation.** `requested_capabilities` are risk-weighted;
  high-risk prefixes (`admin.`/`packages.`/`vm.`/`terminal.` in
  `HIGH_RISK_CAPABILITY_PREFIXES`) force human review or auto-reject.
- **Supply chain.** Reuse existing Ed25519 signing + `get_signer_info` author
  identity (Decision 4); `source_checksum` drift detection; pinned versions with
  rollback; store-install provenance (Lever 1) records which signed version an
  ecosystem installed.
- **Audit evasion (obfuscated/time-bomb code).** Accepted as *unpreventable by
  static review* → mitigated at runtime, not review time. This is why the
  sandbox is principle #1.
- Cross-references: `SECURITY.md`, `docs/architecture/CREDENTIAL_ARCHITECTURE.md`,
  `docs/architecture/MEMORY_LAUNCH_CHECKLIST.md` (RLS roles).

## Decisions (resolved 2026-07-03)

Guiding bias: **expansive and scalable.** The recurring move is *build each seam
early even if implemented minimally* — retrofitting the shape after tenants
depend on it is the expensive path. Where the platform already ships a mechanism
(signing, the job store), we **reuse it, not reinvent it**.

1. **Runtime — Python first, runtime-pluggable from day one.** Keep `manifest.runtime`
   and executor dispatch runtime-agnostic (`BaseExecutor` already abstracts it);
   don't leak Python assumptions into `PluginService`/manifest. Python covers the
   formulas + data/ML/scoring surface (~80% of demand). **WASM is the explicit
   runtime #3 target** — near-zero cold-start, poolable, stronger isolation — so
   the interface must accommodate it now.
2. **Cold-start — warm sandbox pools per `(runtime, ecosystem)`.** Per-call
   Firecracker spin-up is a latency+cost killer at volume; this is *the* throughput
   decision. Pure/deterministic plugins (no creds, no egress) share a warm pool;
   callback-holding plugins get dedicated per-ecosystem pools (isolation). Uses the
   existing `persist_sandbox` flag.
3. **Sub-scores — pure by default; callback SDK seam designed in Phase 2.**
   Plugins default to pure (caller supplies component scores, plugin does the
   deterministic math → `AUTO` tier). Design and stub the host-callback SDK now so
   the composable (instinct/memory/tool-reading) variant is an additive capability
   grant, not a re-architecture — gated behind a capability + `GUARD_SYNC`.
4. **Signing/trust — reuse the existing Ed25519 stack, add per-tenant keys +
   reputation.** The crypto is **done**: `ManifestSigner` / `ManifestSignatureVerifier`,
   `generate_signing_keypair`, and `get_signer_info` (already carries signer
   identity + key fingerprint). Net-new is only: (a) issue per-tenant signing keys,
   (b) a **reputation score keyed on signer fingerprint** that raises the
   auto-approve risk threshold with a clean track record. Forced-human-review is a
   scaling ceiling, so it applies to unsigned/low-rep authors only — but reputation
   can **never** clear the high-risk capability prefixes
   (`admin.`/`packages.`/`vm.`/`terminal.`).
5. **Dev loop — `lf plugin` CLI first, Console editor second.** Ship the tight
   local loop first (`lf plugin test` = inline `strict` analyze + ephemeral-sandbox
   dry-run against sample input, risk score + result in seconds); it serves power
   users + CI and is cheap on the existing analyzer. The in-browser editor widens
   the funnel to GUI tenants later. Ergonomics *is* adoption.
6. **Scheduling — event hooks before cron; cron deferred to post-Phase-4.**
   Event-triggered (`on_post_created`) is the safer first reactive surface.
   Unattended scheduled code is the highest-oversight surface: cron waits until the
   oversight tiers have miles on them, then runs at **minimum `GUARD_SYNC`** with
   per-tenant concurrency + compute-budget quotas and a dead-man's-switch
   (auto-disable on repeated failure via the degradation system).

## Scale levers (first-class, not afterthoughts)

1. **Publish plugins through the EXISTING job store — do not build a new
   marketplace.** Jobs already ship the full pattern: `JobTemplate.is_published`
   + `visibility="public"` + `published_at`, install via `JobInstall` +
   `install_config_overrides`, surfaced through `/discover`
   (`modules/api/discover.py`, `modules/mcp_servers/discovery/server.py`) and gated
   by `POST /jobs/{template_id}/publish` (`modules/api/jobs.py`). `TenantPlugin`
   adopts the **same** published/visibility/install fields and the same discovery
   surface, so a plugin authored in one ecosystem is publishable and installable
   into others — with `install_config_overrides` letting each installing ecosystem
   tune limits/egress/capabilities within the author's declared ceiling. This is
   the biggest expansiveness multiplier and it is mostly wiring an existing pattern
   to a new entity type. (Generalizing the store to be entity-agnostic — jobs +
   plugins + skills — is the clean refactor if/when a third publishable type lands.)
2. **Versioned plugin SDK.** The host-callback surface (Decision 3) is an API
   tenants depend on. Version it (major-pinned per plugin) so the platform can
   evolve the SDK without a fleet-wide break; ride the universal versioning already
   backing the entity. Store-installed plugins pin the SDK major they were audited
   against.
3. **Quota fairness / noisy-neighbor.** Per-ecosystem pools (Decision 2) + fair-share
   scheduling so one tenant's heavy plugin can't starve others. Extend
   `vm_quota_service.py` from VM-hours to plugin compute-seconds; enforce
   concurrency and monthly budget per ecosystem, with store-installed plugins
   inheriting the installing ecosystem's quota, not the author's.

## Relationship to prior work

- Extends the Instinct system (`docs/architecture/INSTINCTS.md`): the `metric`
  contract + plugin scorer is how a tenant instinct gets deterministic numbers.
- Turns the hipster-energy formula skills
  (`imports/packages/platform/ecosystems/hipster-energy/skills/formulas/`) from
  LLM-approximated into computed.
- Builds its observability/presentation layer on the live-agent-view substrate
  ported from origin PR #1080 (`docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md`):
  the activity bus, channel-policy core, `live_viewport` artifact, and the
  `presentation.*` capability domain are how a sandboxed plugin's work is watched
  and gated per audience — the "viewport into agential activity" this effort began
  from. Capabilities are documented in `capability_taxonomy.yaml`,
  `docs/architecture/CAPABILITY_BASED_TOOL_SURFACING.md`, and the seeded
  `CAPABILITY_TAXONOMY.md`.
- Reuses, without modification: `import_package/{analyzer,security,signature_verifier}.py`,
  `mcp_servers/terminal/executors/*`, `services/version_service.py`,
  `providers/external_agents/tool_gateway.py`, `services/computer_control/*`,
  `services/approval_*`.
