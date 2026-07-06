# Plugins × Custom Fields (the runtime that lights up the dormant layers)

## Summary

Two systems were built on opposite sides of the same seam and have now been
wired together for the first time.

**Custom fields** (`docs/architecture/DYNAMIC_CUSTOM_FIELDS.md`) shipped a typed,
governed surface: tenant-defined fields with JSON-Schema validation, cascading
inheritance, three-axis access control (`visibility` / `value_visibility` /
`writable_by`), and — the keystone — **content types**, named field sets chosen
by a discriminator (`kind=release` turns a `social_post` into a *release* and
gives it `version`/`channel`/`breaking`/`components`). But the content-type
`config` block (`view` / `collection` / `on_publish`) and the field-level
`compute` hook were declared **inert**: schema without a runtime. The doc's own
layer roadmap names the gaps — Compute, Behavior, Query, Render — and says the
behavior layer "depends on the tenant plugin runtime."

**Plugins** (`docs/plans/TENANT_PLUGIN_SYSTEM.md`) shipped that runtime: a
first-class `plugin` entity of sandboxed, audited, approved, versioned
tenant-authored code that binds to platform behavior only at *declared hook
points* — one of which is the **computed custom field**. Plugins are the missing
execution layer; they are what a dormant custom-field seam calls when it fires.

The relationship is symmetric and each half makes the other useful:

- **Plugins are the runtime that lights up custom fields' dormant layers.** A
  computed field's `ui_config.compute = "plugin:<slug>.<entry>"` is a deterministic
  score computed in a sandbox with zero LLM. `config.on_publish` is a behavior
  dispatch to plugin code. Value-set events are reactive plugin triggers. Every
  layer the custom-fields doc left "wired but inert" is a plugin invocation.
- **Custom fields are a typed, governed I/O surface for plugins.** A plugin does
  not read or write free-form blobs; it reads sibling field values as a typed,
  validated, access-controlled dict and returns a value that is re-validated
  against the field's schema and gated by `writable_by: [system]`. The custom-field
  layer is the plugin's contract, its permission boundary, and its persistence.

This document is the joint plan: the seams where the two meet, an integration
catalogue (expected / novel / brand-aligned), the Phase-0 examples **already
seeded and verified**, and a phased roadmap for the layers still inert. It
reuses the plugin system's rails wholesale — nothing here re-invents the
sandbox, the write-spine, the approval gate, or the versioning; it wires them to
the custom-field surface.

## The seams (where a plugin meets a field)

The custom-fields layer roadmap enumerates six meeting points. One is DONE (wired
and verified by the Phase-0 examples below); the rest are seams with a designed
plugin fit and near-total reuse.

| Seam | Today's state | The plugin fit | Reuse |
|---|---|---|---|
| **`ui_config.compute`** (computed field) | ✅ **DONE.** `CustomFieldService._compute_field_value` reads a field's `ui_config.compute = "plugin:<slug>.<entry>"`, invokes `PluginRuntime(db).invoke(...)` with the record's sibling custom-field values wrapped as `{"components": {…}}`, and reduces the `*_score` scalar from the plugin output at read time. Field is `writable_by: [system]` (derived, never set by hand). Zero LLM, deterministic. | A pure `deterministic: true` plugin entry point (`hook: computed_field`) does the aggregation; the caller supplies the 0–10 component scores as sibling fields. `AUTO` oversight tier (no egress, no callback). | `PluginRuntime.invoke`, the plugin sandbox, `output_schema` validation, `CustomFieldService.get_field_value`. |
| **`config.on_publish`** (behavior) | Declared inert on `CustomFieldSet.config`. The custom-fields doc calls it explicitly "the plugin seam." Today it is auditable config that nothing reads. | Resolve the record's content type on publish, read `config.on_publish`, and fire the declared plugins/tools with the record payload — a plugin whose `hook: event`. | `dispatch_plugin_event` (event-hook dispatch already designed in the plugin plan, Phase 3 event hook), `resolve_content_type`, the publish path. |
| **Value-set events** | The custom-fields doc sketches `CustomFieldEvents.VALUE_SET`; no bus emission is wired to plugins. | A field value changing is a reactive trigger — an event-hook plugin (or a tenant instinct scorer) reacts to `{entity, field, old, new}`. Enables reactive recompute of dependent computed fields. | The event dispatch spine, the instinct `metric` contract, the plugin event hook. |
| **Plugin-backed validation** | Validation is JSON-Schema only (`validate_field_values` → `jsonschema.validate`). No custom predicate can run. | A field declares `validate: plugin:<slug>.<fn>`; the plugin returns `{ok, errors}` for validation JSON-Schema can't express (cross-field invariants, external-format checks). Deterministic, `AUTO` tier. | `PluginRuntime.invoke`, the existing `(is_valid, errors)` return contract of `validate_field_values`. |
| **Plugin-provided field types** | `FIELD_TYPE_REGISTRY` is a documented extension seam (`docs/architecture/DYNAMIC_CUSTOM_FIELDS.md` §Extensibility) with in-code `register_field_type`. No tenant path. | A plugin registers a `BaseFieldType` handler (`validate` + `render_ui_config`) for a tenant-defined type (e.g. a domain-specific `iso_currency`), sandboxed. The type's validation runs as plugin code. | `FIELD_TYPE_REGISTRY`, `register_field_type`, the plugin manifest's typed entry points. |
| **Deterministic extraction** | `extraction_hint` + `auto_extract` route a field through `FieldExtractionService` — an **LLM** call. Probabilistic, costs tokens. | For structured fields, a plugin extractor (`extract: plugin:<slug>.<fn>`) parses the source deterministically (regex/format/lookup) instead of an LLM. Falls back to `extraction_hint` when no plugin is declared. | `FieldExtractionService` (as the router), `PluginRuntime.invoke`, the `validate_field_values` post-check already run on extracted values. |

The through-line: **every seam is a `PluginRuntime.invoke` at a different point in
the field lifecycle** — compute at read, validate at write, extract at ingest,
behavior at publish, react at value-change. The runtime is one; the binding
points are five plus the one already done.

## Integration catalogue

Three flavors, from "obvious and partly built" to "brand-defining."

### Expected

1. **Computed fields — DONE.** The flagship, already seeded and verified (see
   Phase 0). A field with `ui_config.compute = "plugin:<slug>.<entry>"` returns a
   deterministic score computed in the sandbox from sibling field values. Cited
   examples: `hipster-energy` `biif_score` (72.0), `admin` `impact_score` (82.0),
   `brand` `brand_strength_score` (7.55), `social` `engagement_potential_score`
   (7.65) — each `writable_by: [system]`, zero LLM.
2. **`on_publish` → plugin behavior.** A release content type declares
   `config.on_publish: [{ plugin: "platform-signals.notify" }]`; publishing a
   release fires the plugin with the record. This is the behavior layer the
   custom-fields doc explicitly reserved for the plugin runtime.
3. **Plugin validation.** A field with `validate: plugin:<slug>.<fn>` runs a
   deterministic predicate JSON-Schema can't express — e.g. "`version` must be
   greater than the last published release's `version`." Returns `{ok, errors}`,
   folded into `validate_field_values`.
4. **Plugin field types.** A tenant registers a domain field type (validation +
   UI config) as sandboxed plugin code via `FIELD_TYPE_REGISTRY`, widening the
   type vocabulary beyond the built-in twelve without a platform release.

### Novel / creative

1. **Field-set-as-function-call.** A content type *is* a typed function
   signature: its component fields are the parameters, its computed field is the
   return value, and the discriminator selects which function. `kind=release`
   binds `{version, channel, breaking, components}` → `impact_score`. Setting the
   discriminator is choosing an overload. The plugin is the function body; the
   field set is its type-checked signature, seeded declaratively.
2. **Reactive computed-field DAG.** Computed fields can depend on other computed
   fields. A value-set event on a leaf field invalidates and recomputes its
   dependents in topological order — a spreadsheet-style recalculation engine
   where each cell's formula is a sandboxed plugin. `biif_score` feeds a
   `belief_portfolio_score` that feeds an ecosystem `vibe_index`; changing one
   0–10 input ripples deterministically.
3. **Value-set → metric instinct.** A field value crossing a threshold emits to
   the plugin event spine, which drives a tenant **instinct** on the `metric`
   contract (`{score, components, interpretation}`, `docs/architecture/INSTINCTS.md`)
   whose scorer is itself a plugin. A field change becomes an enforced reflex with
   deterministic numbers, not an LLM's vibe read.
4. **Computed field → ontology / memory.** A computed field's result auto-links
   to the ontology (the `ontology_reference` field type already exists) or writes
   a durable note through `LaborForgeMemoryStore` — deterministic scores become
   graph nodes and recallable memories. A `release` with a high `impact_score`
   becomes an ontology `Event` the platform can reason over, and the score is
   remembered per the memory write-classifier rules (never a direct
   `agent_memories` write).

### Brand / purpose-aligned

1. **hipster-energy "vibe is an input" (flagship).** The BDEF/ULM formulas were
   the canonical ceiling of the old declarative-only world: real formulas
   (`BIIF = Σ(Aᵢ×Iᵢ)/N`) that an LLM could only *approximate from a prompt*, never
   *compute*. Now they compute. The seeded **belief-post** content type
   (`reuse:hipster-tools`, entry point `biif`, computed field `biif_score` from
   siblings `alignment_of_actions` + `influence`) is the proof: an agent sets two
   0–10 scores on a belief-post, and `biif_score` (`writable_by: [system]`)
   computes itself at read time via the plugin sandbox — `8 × 9 / N=1 = 72.0`,
   verified. **The vibe is a typed input; the number is deterministic.** Judgment
   lives with the agent that assigns the sub-scores; aggregation lives in pure,
   auditable code.
2. **Agent-authored content type, behavior end-to-end.** The **Ecosystem
   Engineer** builder agent (per the agent-managed-plugins work) authors a plugin,
   defines a content type with component + computed fields in its ecosystem YAML,
   wires `ui_config.compute` and (Phase 1) `config.on_publish`, and submits the
   package through the mediated-write spine to superuser approval — all via
   capability-gated MCP tools, never a direct DB write. On approval the field set
   seeds and the behavior is live. A tenant defines a *new kind of thing with its
   own math and its own reaction* without a platform code change.
3. **Agent-operated release pipeline.** The seeded **admin** `release` content
   type (`platform-signals`, entry point `release_impact`, computed field
   `impact_score`) is the platform eating its own dog food: an agent files a
   release as a typed record `{version, channel, breaking, components}`, and
   `impact_score` computes deterministically —
   `len(components)*15 + 40·breaking + (1−stability_weight)*30 = 82.0`, verified.
   Phase 1's `on_publish` turns that score into a syndication / notification
   behavior: the release pipeline becomes agent-operated, typed, and deterministic
   end to end.

## Phase 0 — what already shipped (seeded and verified)

Four computed-field × plugin pairs are seeded into the platform ecosystem YAMLs
and **verified end-to-end** against `laborforge-dev-api-1` — each proves the full
loop twice: (STEP 1) `PluginRuntime(db).invoke(...)` returns the score, and
(STEP 2) `CustomFieldService(...).get_field_value(...)` reduces the same scalar
from the record's sibling fields via the sandbox. Verification ran under admin
ecosystem `id=1` (the only ecosystem seeded in the current admin-only stack); the
real per-tenant field sets seed on the user's next reset. **All four compute with
zero new platform code** — the compute × plugin seam already exists on `main`;
these edits are seed content (ecosystem YAML +, where new, a plugin package).

| Ecosystem | Plugin slug | Entry point | Content type | Component fields | Computed field | Verified value |
|---|---|---|---|---|---|---|
| `hipster-energy` | `reuse:hipster-tools` | `biif` | `belief-post` | `alignment_of_actions`, `influence` | `biif_score` | `72.0` (`8×9 / N=1`) |
| `admin` | `platform-signals` | `release_impact` | `release` | `version`, `channel`, `breaking`, `components` | `impact_score` | `82.0` (`2·15 + 40 + 0.4·30`) |
| `brand` | `brand-signals` | `brand_strength` | `brand-asset` | `clarity`, `consistency`, `distinctiveness` | `brand_strength_score` | `7.55` (`0.4·8 + 0.35·6 + 0.25·9`) |
| `social` | `social-signals` | `engagement_potential` | `signal-post` | `hook_strength`, `timeliness`, `cta_clarity` | `engagement_potential_score` | `7.65` (`0.45·9 + 0.30·7 + 0.25·6`) |

Notes carried from the seeding work, for the next author:

- **`hipster-energy`** reuses the existing `imports/packages/plugins/hipster-tools`
  package (no new plugin); the belief-post field set was added as a `content_types:`
  block to `hipster-energy/ecosystem.yaml`. On reset, `seed_plugins` registers
  `hipster-tools` for the ecosystem and `seed_content_types` / `seed_custom_fields`
  create the field set.
- **`admin` / `brand` / `social`** each ship a new pure-stdlib, deterministic,
  no-egress plugin package (`imports/packages/plugins/{platform-signals,brand-signals,social-signals}/`
  with `plugin.py` + `manifest.json`) — risk ~0, so `seed_plugins` auto-approves
  under threshold. The `ecosystem.yaml` edits add the content type + fields.
- **Seeder mechanics that bit us (write them down):** the YAML `ui:` block maps to
  the `ui_config` column (`seed_custom_fields.py:141`), so `ui.compute` becomes
  `ui_config.compute`. Number-field bounds must be `minimum`/`maximum`, **not**
  `min`/`max` — `_build_value_schema` silently drops `min`/`max`
  (`seed_custom_fields.py:216-221`). Computed fields are `writable_by: [system]`.
- **The sibling-wrapping contract:** the compute hook passes the record's sibling
  custom-field values to the plugin wrapped as `{"components": {…}}`; the plugin
  reads its inputs by field name out of that dict. Component field **names** must
  match exactly what the entry point reads.

Phase 0 is the existence proof for the whole document: the compute seam is real,
the field-set-as-signature model works, and four ecosystems already carry a
deterministic, agent-supplied-vibe, zero-LLM score.

## Phased roadmap (the layers still inert)

Ordering mirrors the plugin plan's bias: **build each seam early even if
implemented minimally**, reuse the rails, and gate progression on the smoke suite
(`lf tools run smoke`) + a new `tests/integration/plugins/` slice per seam.

### Phase 1 — `on_publish` → plugin dispatch (the behavior layer)

**What to build.** On the publish path for an entity that has a content type,
resolve the type (`CustomFieldService.resolve_content_type`), read its
`config.on_publish` list, and fire each declared plugin/tool with the record
payload. Each `on_publish` entry is `{ plugin: "<slug>.<fn>" }` (or a platform
`{ tool: … }`, already legal in the schema). Dispatch goes through the plugin
event-hook path — **reuse `dispatch_plugin_event`** (the event-hook dispatcher
designed in `TENANT_PLUGIN_SYSTEM.md` Phase 3 / event hooks) rather than a new
publish-side runner.

**Files.** `modules/custom_fields/service.py` (a `run_on_publish(entity_type,
entity_id, actor)` helper next to `resolve_content_type`); the publish call sites
(`SocialPost` publish, `Content` publish); the event dispatcher module that owns
`dispatch_plugin_event`. Manifest: plugins bind `hook: event` entry points.

**Reuse.** `resolve_content_type`, the plugin event-hook dispatch, `PluginRuntime`,
oversight tiering (`config.on_publish` plugins that only read the record are
`AUTO`; ones that call back or egress are `GUARD_ASYNC`/`GUARD_SYNC`).

**Risk.** Low–moderate. Publish is a user-visible mutation, so `on_publish` runs
**after** the record is durably published (behavior, not gate) and failures are
non-fatal + logged, matching the doc's "extraction failure is a warning" posture.
A misbehaving `on_publish` plugin is disabled by the integrity system like any
degraded plugin.

### Phase 2 — plugin validation + plugin field types

**What to build.** (a) `validate: plugin:<slug>.<fn>` on a field definition:
`validate_field_values` calls the plugin, which returns `{ok, errors}` folded into
the existing `(is_valid, errors)` contract — deterministic predicates JSON-Schema
can't express. (b) Tenant field types via `FIELD_TYPE_REGISTRY`: a plugin
registers a `BaseFieldType` (`validate` + `render_ui_config`) for a tenant-declared
type; the registry entry points at plugin code instead of an in-tree class.

**Files.** `modules/custom_fields/service.py` (`validate_field_values` gains the
plugin branch); `modules/custom_fields/field_types.py` (the `FIELD_TYPE_REGISTRY`
seam + a plugin-backed handler shim); manifest entry points with
`hook: field_validate` / `hook: field_type`.

**Reuse.** `PluginRuntime.invoke` + `output_schema` validation; the documented
`register_field_type` / `FIELD_TYPE_REGISTRY` extension seam; `AUTO` tier (pure,
no egress).

**Risk.** Low. Both are pure, deterministic, read-only-of-input plugins on the
cheapest oversight tier. The failure mode is a validation error, not a data
mutation.

### Phase 3 — value-set events → plugin / instinct reactions + reactive recompute

**What to build.** Emit a value-set event (`{entity, field, old, new, actor,
ecosystem_id}`) when `set_field_value` writes, and route it to: (a) event-hook
plugins subscribed to that field, (b) tenant instincts on the `metric` contract
whose scorer is a plugin, and (c) the **reactive recompute** engine — a dependency
graph over computed fields so a leaf change invalidates and recomputes dependents
in topological order. This is where the computed-field DAG and value-set→metric
patterns from the catalogue land.

**Files.** `modules/custom_fields/service.py` (event emission in the value-set
path; a `_computed_field_deps` resolver reading `ui_config.compute` inputs);
`modules/custom_fields/events.py` (the `CustomFieldEvents` surface the doc
sketches); the instinct invocation path (`InstinctService`); the plugin event
dispatcher.

**Reuse.** The plugin event hook; `InstinctService.invoke_instinct` (the
`metric` contract); the compute hook already built in Phase 0 (recompute is just
re-invoking it in dependency order); the degradation system for reaction-loop
runaway.

**Risk.** Moderate. Reactive recompute needs cycle detection (reject a computed
field that transitively depends on itself at seed/validate time) and a recompute
depth/fan-out ceiling so one value-set can't trigger an unbounded cascade —
enforced by per-tenant plugin compute quotas (`PluginQuotaService`).

### Phase 4 — query/collection + render bindings

**What to build.** The last two inert `config` keys. **Query** (`config.collection`):
a predicate/faceting surface over `custom_field_values` so a content type can
declare its default sort/filter (`collection: { sort: [version desc] }`), with an
optional `filter: plugin:<slug>.<fn>` for computed predicates. **Render**
(`config.view`): bind a content type to a frontend template
(`config.view: release-card`), the WordPress-template analog, so a typed record
renders through its type's view.

**Files.** A query builder over `custom_field_values` (new,
`modules/custom_fields/query.py`); the entity list/search endpoints
(`modules/api/custom_fields.py`); the frontend content-type view registry
(`frontend/src/…`); manifest `hook: collection_filter` where a plugin backs a
predicate.

**Reuse.** `is_filterable` / `is_searchable` field flags already on
`CustomFieldDefinition`; the existing vector-search indexing of searchable fields;
`PluginRuntime` for the optional computed predicate.

**Risk.** Moderate (query correctness / injection over JSONB — parameterize, never
interpolate; the field surface is already validated). Render is low-risk (a view
key → template lookup).

## Reuse & governance

Nothing in this plan opens a new trust surface — it wires the custom-field
lifecycle to the plugin runtime's existing one. The governance is inherited whole:

- **Every plugin routes through the mediated-write spine.** Plugins are authored
  and mutated only through `PluginService` (the write-spine convergence in
  `TENANT_PLUGIN_SYSTEM.md` Phase 1.5) and the capability-gated MCP tools — **never
  a direct agent DB write.** Import / seed / REST / MCP converge so a plugin is
  bit-identical regardless of the door it came through.
- **Superuser approval is the gate.** Analyzer risk-scores every plugin
  (`<20` auto-approve, `20–64` human/Auditor review, `≥65` reject); the Phase-0
  plugins are pure stdlib (risk ~0) and auto-approve, but any plugin that reads a
  callback, egresses, or requests a high-risk capability is forced to review.
  Approval of agent-authored plugins stays **superuser-only**.
- **The Ecosystem Engineer authors these.** The builder agent defines the content
  type, writes the plugin, wires `ui_config.compute` / `config.on_publish`, and
  submits through the spine to approval — the "agent-authored content type,
  behavior end-to-end" catalogue entry. It has no direct write path; it proposes,
  the platform gates.
- **Oversight tiers apply per invocation.** Deterministic, no-egress compute /
  validate / extract plugins run `AUTO`; `on_publish` behavior and value-set
  reactions that call back run `GUARD_ASYNC`/`GUARD_SYNC`; sensitive scopes force
  `HUMAN`. Guard watches the streams and the integrity system disables a
  misbehaving plugin exactly as it disables a degraded agent — and it does **not**
  auto-re-enable without investigation.
- **RLS and the credential boundary are never bypassed.** A plugin sees only its
  tenant's `custom_field_values` (RLS via the `laborforge_app` role), holds no
  `APP_SECRET`, and touches the platform only through the scoped, capability-gated
  host callback — the same posture MCP sidecars and external agents already use.
- **Custom fields remain the permission surface.** `writable_by: [system]` keeps
  computed fields agent-unwritable; `visibility` / `value_visibility` gate who sees
  a plugin's output; `audit_changes` logs value-set reactions. The field layer is
  the plugin's I/O contract *and* its access-control boundary.

The net: the layers the custom-fields doc left "wired but inert" become live by
attaching an already-governed runtime to them. Phase 0 proved the first (compute);
Phases 1–4 attach the rest — each a thin adapter over `PluginRuntime.invoke` at a
different point in the field lifecycle, under the same approval, oversight, and
RLS guarantees the plugin system already ships.

## Relationship to prior work

- **Extends** `docs/plans/TENANT_PLUGIN_SYSTEM.md`: this is the custom-field
  binding surface of the plugin hook system (its Phase 3 "computed custom field"
  and "event hook" rows, made concrete against the field lifecycle).
- **Completes the layer roadmap** in `docs/architecture/DYNAMIC_CUSTOM_FIELDS.md`
  §Content Types: Compute (done), Behavior (`on_publish`, Phase 1), Query
  (`collection`, Phase 4), Render (`view`, Phase 4), plus validation, field
  types, and deterministic extraction.
- **Builds on** the Instinct system (`docs/architecture/INSTINCTS.md`): the
  `metric` contract is how a value-set event becomes an enforced, deterministic
  reflex (Phase 3).
- **Reuses, without modification:** `PluginRuntime`, `PluginService`, the plugin
  sandbox/executors, the analyzer + approval gate, `version_service`, the
  external-agent tool gateway, the degradation system, and the mediated-write
  spine. The only new code is thin lifecycle adapters in
  `modules/custom_fields/`.
