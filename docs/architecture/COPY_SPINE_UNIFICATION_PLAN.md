# Copy Spine Unification — Plan

**Status:** PLAN (Phase 0 — this document) · **Started:** 2026-06-18

> Goal in one sentence: make every "make a copy of X" flow — in-app clone,
> MCP `fork_entity`, the package importer/installer, and the ecosystem
> round-trip — go out and back in through **one snapshot envelope** and
> **one rehydrator**, so a copy produced by any door is bit-identical to a
> copy produced by any other door.
>
> We do not care about the verbs (clone / fork / successor / snapshot /
> round-trip). We care that "plop it out, move it around, plop it back in"
> works the same way everywhere.

This extends the existing write-spine convergence
([WRITE_SPINE_CONVERGENCE.md](WRITE_SPINE_CONVERGENCE.md),
[ENTITY_SERVICE_PATTERN.md](ENTITY_SERVICE_PATTERN.md)) from *first-class
create/update* to *copy-in* flows, which were never folded into it.

---

## 1. Why (the problem)

A June 2026 audit found that "cloning" is not one feature — it is **five
unrelated systems with four names, three lineage mechanisms, and six distinct
"reconstruct an entity from serialized data" code paths**, three of which
bypass the canonical write spine with raw `Model(**dict)` construction. The
user-facing ones (conversation clone, agent fork) have **zero tests** and are
silently lossy.

Concrete debt this plan retires:

- **Three independent hand-mappings of the same agent YAML shape** that must be
  kept in sync by hand: `AgentSnapshot.to_export_dict`
  ([agent_snapshot.py:424](../../modules/snapshots/agent_snapshot.py)),
  `PackageApplyService._map_agent_package_to_fields`
  ([package_apply_service.py:1572](../../modules/services/package_apply_service.py)),
  and `AgentPackageInstaller._build_agent_attrs`
  ([agent_package_service.py:762](../../modules/services/agent_package_service.py)).
- **Two divergent fork-lineage stores:** entity columns (`Agent.forked_from_id`
  + `AgentFork` table), used by the REST fork endpoints, vs.
  `entity_versions.forked_from_version_id`, used by `VersionService.fork_version`
  ([version_service.py:833](../../modules/services/version_service.py)). Workflows
  have *two* fork endpoints writing *different* stores.
- **Bypasses of the write spine** in copy paths: `VersionService.fork_version` /
  `restore_from_version` (`model(**snapshot)` / `setattr` loops),
  `AgentPackageInstaller._create_or_update_agent`
  ([agent_package_service.py:648](../../modules/services/agent_package_service.py)),
  the agent-fork endpoint ([api/agents.py:2240](../../modules/api/agents.py)),
  `PackageApplyService.apply_job_package`
  ([package_apply_service.py:719](../../modules/services/package_apply_service.py)),
  and conversation clone ([api/conversations.py:6167](../../modules/api/conversations.py)),
  which has no entity service at all.
- **Conversation clone bugs** (no tests, no `try/except`, unbounded O(N) copy on
  the request thread, silently drops participants / `conversation_type` /
  routing / artifacts — multi-agent conversations clone incorrectly).

The good news: the codebase already contains the right primitive twice over.
`modules/snapshots/AgentSnapshot` is a clean, tested **serialize-out**, and the
newer entity services (`Workflow`, `Skill`, `Job`, …) already accept a generic
`fields=` blob via `ROW_FIELDS`/`IGNORE_FIELDS` — a clean **serialize-in**. The
work is to generalize both and route everything through them.

---

## 2. Goal & principles

1. **One envelope out, one rehydrator in.** A single typed, versioned
   `EntitySnapshot` envelope is the only serialized form; a single
   `Rehydrator` is the only way it becomes live rows.
2. **All doors converge.** In-app clone, MCP fork, importer, installer,
   ecosystem round-trip, and version fork/restore all call the same rehydrator.
   Same envelope ⇒ bit-identical entity. (Extends rule 7 / the "four doors"
   guarantee to copy flows.)
3. **The registry is the single source of truth.** What fields and relations
   define an entity lives in one place (today: `SNAPSHOT_FIELDS`), read by both
   halves. Adding a field there shows up in export, versioning, and copy
   automatically.
4. **Verbs are cosmetic.** `clone`/`fork`/`restore`/`install`/`round-trip` are
   just `RehydrateContext.mode` values over the same machinery.

### Hard constraints (non-negotiable)

- **Export wire format stays byte-compatible.** Packages already in the wild
  must keep importing. `to_export_dict` is contractually pinned to the
  `AgentPackageReader` shape; the generalized envelope must preserve it.
- **Secrets are never copied.** `ecosystem_secrets.encrypted_value` is Fernet
  ciphertext bound to the source stack's `APP_SECRET`. Envelopes carry a
  **key-names-only** required-secrets manifest (the existing ecosystem-export
  pattern); the rehydrator re-keys or leaves blank for the operator.
- **Tenant isolation holds at the new chokepoint.** The rehydrator enforces
  `_check_tenant_scope`; RLS-protected reads/writes (memories) use the admin
  (BYPASSRLS) role with an explicit `ecosystem_id` filter, exactly as the
  ecosystem export already does.
- **Do not force versioning onto runtime data.** Conversations/messages are
  high-volume and are *not* versioned config entities; they ride a parallel
  runtime envelope (see §3.4), not `entity_versions`.

---

## 3. Target architecture

### 3.1 The registry (extend `SNAPSHOT_FIELDS`)

Promote `SNAPSHOT_FIELDS`
([version_service.py:78](../../modules/services/version_service.py)) into a
per-entity descriptor that declares, in one place:

| Facet | Meaning |
|-------|---------|
| `fields` | the row columns that define the entity (today's `SNAPSHOT_FIELDS`) |
| `relations` | child rows that travel with a copy (e.g. agent → `AgentJobAssignment`, `AgentSkillAssignment`; conversation → messages, `ConversationParticipant`) |
| `lineage` | the lineage column(s) the rehydrator stamps (`forked_from_id`, `cloned_from_conversation_id`, …) |
| `reset_on_copy` | fields zeroed/reset on a copy (counters, ids, timestamps, share tokens) |
| `secret_keys` | credential key names referenced (for the required-secrets manifest) |

This descriptor must live in a **dependency-free module** (e.g.
`modules/snapshots/registry.py`) so both `VersionService` and the entity
services can import it without a cycle (see §3.6).

### 3.2 `EntitySnapshot` envelope (serialize-OUT)

Generalize `AgentSnapshot` from agent-only to all entity types. The envelope is
a typed, self-describing container:

```
EntitySnapshot:
  entity_type: str            # "agent" | "ecosystem" | "conversation" | ...
  schema_version: int         # envelope format version (for forward-compat)
  fields: dict                # registry.fields projection of the row
  relations: dict             # registry.relations, each serialized recursively
  lineage: dict               # source ids: {forked_from, cloned_from, original}
  required_secrets: list[str] # KEY NAMES ONLY, never values
  fingerprint: str            # content hash (already in AgentSnapshot)
  meta: dict                  # provenance: source stack, ecosystem, exported_at
```

This single producer **subsumes**: `AgentSnapshot.to_export_dict`, the
`VersionService` `config_snapshot`, and the ecosystem-export per-section
writers. `to_export_dict` becomes a thin, byte-compatible projection of the
envelope (the pinned YAML shape is preserved).

### 3.3 `Rehydrator` (serialize-IN)

One entrypoint, mode-driven:

```
rehydrate(snapshot: EntitySnapshot, ctx: RehydrateContext) -> EntityResult

RehydrateContext:
  target_ecosystem_id: int
  mode: "clone" | "fork" | "restore" | "install" | "seed"
  overrides: dict          # slug/name/owner/enabled overrides
  owner_user_id: int | None
  include_memories: bool    # default False; opt-in, RLS-correct path
  secret_resolution: ...    # re-key | leave-blank | operator-manifest
  caller: CallerContext     # tenant guard + creation gate
```

The rehydrator owns everything the bypasses each reinvented inconsistently:

- **Routing** to the correct entity service via its generic `fields=` blob
  entrypoint (§3.5 / Phase 1).
- **Collision handling** (slug/name/email uniqueness; reuse
  `_generate_unique_slug`).
- **Relation reconstruction** (the part that is *not* part of `create` today —
  see §6).
- **Lineage stamping** in the one canonical store (§6).
- **Reset-on-copy** (counters, ids, share tokens) from the registry.
- **Enable/consent policy** (one explicit decision, not the current
  `enabled=True`-then-silently-disabled contradiction).
- **Atomicity** (single transaction, or a saga with compensation for
  multi-table entities like jobs).
- **Secret + memory policy** per `ctx`.

### 3.4 Two families, one interface

| Family | Entities | Backing | Why separate |
|--------|----------|---------|--------------|
| **Config** | the 8 versioned types (agent, ecosystem, skill, workflow, job, mcp_server_definition, system_prompt_template, operating_mode) | `EntitySnapshot` + entity_management spine | small, versioned, fingerprinted |
| **Runtime** | conversation+messages, social posts, memories | `RuntimeEnvelope` (generalize `RuntimeDataExporter`) + bulk/stream rehydrate | high-volume; must NOT be versioned per copy |

Both implement the **same outer envelope shape and the same `rehydrate(...)`
dispatch signature**, so surfaces don't special-case. Only the internals differ
(version snapshot vs. bulk row stream). The runtime half already half-exists:
`RuntimeDataExporter` (out) and `_import_runtime_memories` (in) in the ecosystem
round-trip — it needs generalizing and a real rehydrate path for
conversations/messages.

### 3.5 Surfaces become thin adapters

| Surface | Today | Target |
|---------|-------|--------|
| In-app conversation clone | raw `Conversation`/`Message` ([conversations.py:6167](../../modules/api/conversations.py)) | `rehydrate(runtime_snapshot, mode=clone)` |
| In-app agent fork | `AgentModel(**data)` ([api/agents.py:2240](../../modules/api/agents.py)) | `rehydrate(agent_snapshot, mode=fork)` |
| MCP `fork_entity` | `VersionService.fork_version` | `rehydrate(snapshot, mode=fork)` |
| Version fork / restore | `model(**snapshot)` / `setattr` ([version_service.py:833,785](../../modules/services/version_service.py)) | `rehydrate(..., mode=fork/restore)` |
| Package importer/installer | 3 hand-mappings; `AgentPackageInstaller` bypass | reader → `EntitySnapshot` → `rehydrate(mode=install)` |
| Ecosystem round-trip | per-section writers + partial runtime import | collection of envelopes → `rehydrate` |

### 3.6 Dependency inversion (the one tricky constraint)

The write spine already depends on `VersionService` for snapshots
(`base.py` `_create_version`). So `VersionService.fork_version` cannot simply
"call the spine" without a cycle. Resolution: the **registry + envelope live in
a dependency-free `modules/snapshots/` module** that both sides import; the
`Rehydrator` imports the entity services (one direction); `VersionService`
calls *into* the rehydrator for fork/restore. No service imports the rehydrator.

---

## 4. Current-state map (grounded)

Six reconstruction paths today; three converge, three bypass:

| Path | Entry | Spine? | Construction |
|------|-------|--------|--------------|
| YAML seed (agents) | `yaml_seeder._seed_agent_via_service` | ✅ | `AgentService` |
| Package apply | `PackageApplyService.apply_*` | ⚠️ partial | services, **except jobs** (raw `JobTemplate`) |
| Agent package install | `AgentPackageInstaller._create_or_update_agent` | ❌ | raw `Agent(**attrs)` |
| Version fork / restore | `VersionService.fork_version` / `restore_from_version` | ❌ | `model(**snapshot)` / `setattr` |
| Agent fork endpoint | `api/agents.py` `fork_agent` | ❌ | `AgentModel(**data)` |
| Conversation clone | `api/conversations.py` `clone_conversation` | ❌ | raw `Conversation` + `Message` loop |

**Biggest single obstacle:** `AgentService.create` (~40 typed kwargs) and
`EcosystemService.create` (~50) are **not** generic dict sinks — splatting a
snapshot throws on any extra key, which is *why* the bypasses chose
`model(**snapshot)`. The newer services already solved this with `fields=` +
`ROW_FIELDS`/`IGNORE_FIELDS`. **Retrofitting Agent/Ecosystem with a `fields=`
blob entrypoint is the keystone unblocker.**

**Second obstacle:** relations (`AgentJobAssignment`, `AgentSkillAssignment`,
`FollowGraph`, ecosystem membership, conversation participants/messages) are
**not** created by the entity `create` methods — only `JobService` is
relation-aware. The rehydrator must own relation reconstruction explicitly.

---

## 5. Phases

Each phase is independently shippable and revertable (one logical change per
commit; see root `CLAUDE.md`). Phases 1–3 are pure additions (no behavior
change); 4–6 migrate callers one at a time; 7 cleans up.

- **Phase 0 — Plan & contracts (this document).** Commit the plan. No code.

- **Phase 1 — Unblock the spine.** Add a generic `fields=` blob entrypoint +
  `AGENT_ROW_FIELDS`/`ECOSYSTEM_ROW_FIELDS`/`IGNORE_FIELDS` to `AgentService`
  and `EcosystemService`, matching the newer services. Pure addition; no callers
  change. **Done when:** `create(fields=snapshot.fields)` produces a row
  identical to the typed-kwarg `create`, proven by test.

- **Phase 2 — Generalize serialize-OUT.** Lift the registry into a
  dependency-free `modules/snapshots/registry.py`; generalize `AgentSnapshot`
  into `EntitySnapshot` covering all 8 config types + relations. Keep
  `to_export_dict` byte-compatible (pin with the existing source-contract
  tests). **Done when:** one snapshot producer feeds export, versioning, and
  (next phase) copy; the three agent hand-mappings are reduced to one.

- **Phase 3 — Build the Rehydrator.** New `rehydrate(snapshot, ctx)` routing
  through the Phase-1 blob entrypoints; owns collision/lineage/relations/
  reset/enable/atomicity/secrets/memory. Invert the `VersionService` cycle
  (§3.6). **Done when:** snapshot→rehydrate round-trips every config entity type
  with relations, under test.

- **Phase 4 — Migrate config-entity copy surfaces** (one commit each, behavior-
  preserving): `VersionService.fork_version` + `restore_from_version`; the
  agent-fork endpoint; `AgentPackageInstaller`; `apply_job_package`. Delete each
  bypass mapping as it is replaced. **Done when:** no config-entity copy path
  constructs `Model(**dict)` directly.

- **Phase 5 — Runtime half + conversation clone.** Generalize
  `RuntimeDataExporter` into the `RuntimeEnvelope` producer; build the runtime
  rehydrate path (bulk insert, bounded/async for large conversations). Rewrite
  conversation clone onto it: copy *all* message fields + participants +
  `conversation_type`, add `try/except`, and either reproduce multi-agent
  structure faithfully or reject it with a clear error. Add the tests that don't
  exist today. **Done when:** cloning a multi-agent conversation preserves
  participants/routing, large clones don't block the loop, and there is test
  coverage.

- **Phase 6 — Unify lineage + ecosystem round-trip + MCP + docs.** Point the
  ecosystem round-trip's per-entity reconstruction and the MCP `fork_entity`
  tool at the rehydrator; converge on **one** lineage store (recommend: entity
  columns as the user-facing lineage, written only by the rehydrator; version
  lineage becomes the audit mirror); pin the `AdminSessionLocal`/RLS guarantee
  with a test; sign export bundles (the current gap). Fix `modules/CLAUDE.md`
  doc drift (versioning is 8 entity types / 14 tools, not 7 / 13).

- **Phase 7 — Cleanup & guardrail.** Remove dead scaffolding (versioning
  cross-instance-sync columns — implement or delete); extend
  `scripts/maintenance/check_direct_orm_writes.py` to forbid new `Model(**…)`
  copy bypasses for watched entities; write the canonical
  `COPY_SPINE.md` how-to.

---

## 6. Cross-cutting contracts

- **Relations (per entity).** The rehydrator explicitly reconstructs:
  - *agent* → capabilities/tools (JSON cols, trivial); `AgentJobAssignment`,
    `AgentSkillAssignment`; avatar media. (FollowGraph: **not** copied on a
    clone — decide per mode.)
  - *conversation* → all messages (full field set), `ConversationParticipant`
    (relational **and** JSON), `conversation_type`, orchestration/supervisor.
  - *ecosystem* → members, agents, jobs (already handled by round-trip).
- **Secrets.** Key-names-only manifest in the envelope; rehydrate per
  `ctx.secret_resolution`. Never serialize ciphertext.
- **Memories.** `ctx.include_memories` (default `False`); when on, use
  `AdminSessionLocal` + explicit `ecosystem_id` filter (RLS-correct path that
  already exists).
- **Lineage.** Exactly one writer (the rehydrator) into exactly one canonical
  store; mirror to the audit store during transition, then drop the duplicate.
- **Atomicity.** Single transaction for single-row entities; saga with
  compensation for multi-table entities (jobs) — never the current "best-effort
  lineage in a swallowed `except`."
- **Enable/consent.** One explicit policy per `mode` (no `enabled=True` that a
  later hook silently flips). Respect the "inactive = disabled for a reason"
  invariant by *design*, not call-ordering accident.

---

## 7. Non-goals

- Renaming user-facing verbs or UI labels (orthogonal; not required for
  consistency).
- Versioning conversations/messages, or putting runtime data in
  `entity_versions`.
- Changing the export package wire format (byte-compat is a hard constraint).
- Building cross-instance / cross-stack live sync (the existing sync columns
  are out of scope here — Phase 7 only decides delete-vs-keep).

---

## 8. Risks & mitigations

| Risk | Mitigation |
|------|-----------|
| Circular import (spine ↔ VersionService) | Registry/envelope in a dependency-free module; rehydrator imports services, VersionService imports rehydrator (§3.6) |
| Relation reconstruction is where copy bugs hide | Per-entity relation tests are the acceptance gate for Phases 3–5 |
| Breaking package import round-trip | Keep `to_export_dict` byte-compatible; the existing source-contract tests stay green |
| Behavior drift while migrating callers | Phases 4–6 are behavior-preserving; each migrated surface keeps its existing tests + gains round-trip tests before the bypass is deleted |
| Large conversation clone blocks the event loop | Phase 5 bounds/offloads the copy and bulk-inserts |
| Secret leakage through a copy | Envelope carries key names only; rehydrator never writes ciphertext; covered by a negative test |

---

## 9. Acceptance criteria (definition of done for the tranche)

1. There is **one** `EntitySnapshot`/`RuntimeEnvelope` format and **one**
   `rehydrate(...)` entrypoint.
2. In-app clone, MCP `fork_entity`, importer, installer, ecosystem round-trip,
   and version fork/restore **all** route through it; no copy path constructs
   `Model(**dict)` directly (enforced by CI guard).
3. The same envelope rehydrated by any two surfaces yields a **bit-identical**
   entity (the convergence guarantee).
4. **One** lineage store, written in one place.
5. Conversation clone preserves multi-agent fidelity, is bounded/non-blocking,
   and has test coverage (currently zero).
6. Export package wire format is unchanged (round-trip tests green).
7. No secret values ever appear in an envelope (negative test).

---

## 10. Open questions (decide as phases land, not now)

- Lineage convergence target: entity columns vs. version lineage as canonical?
  (Recommendation in Phase 6; confirm when migrating.)
- Does an in-app conversation clone copy participants by default, or start the
  cloner as the sole participant? (Product call; default to faithful copy.)
- Cross-instance sync columns: implement or delete? (Phase 7.)
- Should `Conversation` become a first-class entity_management entity (with a
  service) even though it isn't versioned? (Leaning yes, for the tenant-guard +
  convergence benefits, without adding it to `SNAPSHOT_FIELDS`.)

---

## References

- [WRITE_SPINE_CONVERGENCE.md](WRITE_SPINE_CONVERGENCE.md) — the create/update
  convergence this plan extends to copy flows.
- [ENTITY_SERVICE_PATTERN.md](ENTITY_SERVICE_PATTERN.md) — the
  `ROW_FIELDS`/`IGNORE_FIELDS`/`fields=`/`EntityResult` idiom Phase 1 retrofits
  onto Agent/Ecosystem.
- [ENTITY_VERSIONING_GAP_ANALYSIS.md](ENTITY_VERSIONING_GAP_ANALYSIS.md),
  [ECOSYSTEM_PACKAGE_EXPORT.md](ECOSYSTEM_PACKAGE_EXPORT.md) — the versioning and
  export systems being unified.
- Key code anchors: `modules/snapshots/agent_snapshot.py`,
  `modules/services/version_service.py` (`SNAPSHOT_FIELDS:78`, `fork_version:833`),
  `modules/services/entity_management/` (base + per-entity services),
  `modules/services/package_apply_service.py`,
  `modules/services/agent_package_service.py`,
  `modules/api/agents.py:2240`, `modules/api/conversations.py:6151`.
