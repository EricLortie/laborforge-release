# Agent-Driven Skill & Plugin Management

> The agent-operated realization of skill and plugin management. An agent can
> **author** skills and stage runnable plugin code — but it can never make that
> code **run**. Every write is mediated by a platform MCP server; the agent holds
> no database handle and no secrets.
>
> Builds on the tenant plugin system — see
> [docs/plans/TENANT_PLUGIN_SYSTEM.md](../../../../../../../docs/plans/TENANT_PLUGIN_SYSTEM.md).

---

## The core principle: mediated writes, no direct agent DB access

The platform's standing contract is *agents never touch the database.* This
feature keeps that contract while giving agents real authorship power. Nothing an
agent does here is a direct write — it is always a request to a capability-gated
tool that runs a platform service on the agent's behalf.

The write path, end to end:

```
agent
  → capability-gated MCP tool         (runs in the mcp-skills container on an
                                        RLS-scoped laborforge_app session;
                                        holds no APP_SECRET, no admin DB)
    → platform service                 (SkillService / ingest_uploaded_plugin,
                                        with an ecosystem-ownership check)
      → audit log
```

```mermaid
flowchart LR
    A["Agent (Ecosystem Engineer, …)"] -->|capability-gated call| T["MCP tool<br/>mcp-skills container<br/>laborforge_app · RLS-scoped<br/>no APP_SECRET · no admin DB"]
    T --> S["Platform service<br/>SkillService / ingest_uploaded_plugin<br/>ecosystem-ownership check"]
    S --> DB[("app_db")]
    S --> L["Audit log"]
```

What this buys us:

- **The agent holds no database handle and no secrets.** It cannot bypass the
  service, cannot reach another tenant's rows, and cannot read the master
  encryption key. The `mcp-skills` container runs as `laborforge_app` (no
  `BYPASSRLS`) with `SECRETS_PROVIDER=http`, so Postgres Row-Level Security is a
  second wall behind the ORM `ecosystem_id` filter.
- **Every write is ecosystem-scoped and ownership-checked** by the service, then
  audited. An agent invoked in ecosystem *X* can only touch *X*'s skills and
  plugins.
- **The MCP server mediates every write.** There is no "author mode" that hands
  the agent raw SQL. If a task needs more authority than the tools give, the
  correct move is to route it to a human/superuser — not to route around the
  boundary.

---

## The new MCP tools

These are added to the **existing `skills` MCP server** (the one that already
carried `create_skill` / `update_skill` / `fork_skill` / `delete_skill`). They run
in the `mcp-skills` container.

### Skill lifecycle

| Tool | What it does |
|------|--------------|
| `deactivate_skill(skill_slug)` | Sets `is_active=False`. Reversible; **prefer this over `delete_skill`.** Routes through `SkillService.update_skill(is_active=...)`. |
| `reactivate_skill(skill_slug)` | Sets `is_active=True`. Finds a deactivated skill and brings it back into service. |

`update_skill` also grew two fields:

- **`backend`** — wire a skill to a plugin at runtime. Value is
  `"plugin:<slug>.<entry_point>"` (e.g. `"plugin:hipster-tools.biif"`). This makes
  the skill **compute** via approved plugin code instead of prompting an LLM.
  Setting `backend=""` reverts the skill to its LLM prompt path.
- **`is_active`** — the field `deactivate_skill` / `reactivate_skill` flip.

### Plugin authoring

| Tool | What it does |
|------|--------------|
| `create_plugin(manifest, files)` | Wraps `ingest_uploaded_plugin`. The Python source is statically **AST risk-audited**, trust fields are forced, and the plugin lands `approval_state="pending"` — or `"rejected"` if the risk score is `>= 65`. It is **never auto-approved.** |
| `list_plugins()` | Lists the ecosystem's plugins **plus** cascaded platform plugins, each with `approval_state` and `risk_score`. This is how an agent honestly reports whether something it authored has been approved — read it, never guess. |

`create_plugin` returns the new plugin's `approval_state` and `risk_score`. A
plugin that is `pending` cannot run; any skill wired to a not-yet-approved plugin
falls back to its LLM prompt.

---

## Capabilities and the surfacing model

### The `plugins.*` namespace

Added to `imports/packages/platform/system/capability_taxonomy.yaml`:

| Capability | Grants |
|------------|--------|
| `plugins.create` | `create_plugin` — author a plugin (→ pending; never auto-approves) |
| `plugins.list` | `list_plugins` — see approval state + risk score |
| `plugins.manage` | plugin lifecycle (deactivate / delete) — distinct from authoring |
| `plugins.approve` | approve a pending plugin for execution — **high trust; normally human/superuser** |

The skill lifecycle tools are tagged under the existing `skills.*` namespace:
`deactivate_skill` and `reactivate_skill` are **`skills.manage`** (alongside
`get_skill_details`, `delete_skill`).

### ANY-of surfacing

Capability-based tool surfacing is **ANY-of**: an agent sees a tool if **any** of
its declared capabilities matches **any** of that tool's capability tags. This is
what makes agent configs portable — an agent declares *what it can do*, and the
platform resolves *which tools* fulfill it (see `CAPABILITY_TAXONOMY.md`).

Because surfacing is ANY-of, tool descriptions matter: the capability inferrer
keyword-tags tools from their name and description. `create_plugin` was
**deliberately worded to avoid an incidental `integration.code` tag** — its
description says "runnable logic," never "sandbox" or "execute code," which would
have let *any* code-capable agent author plugins. It is pinned to **`plugins.create`
only**.

Verified via tool discovery: the Ecosystem Engineer's grant surfaces **exactly**
`create_plugin`, `list_plugins`, `create_skill`, `update_skill`,
`deactivate_skill`, `reactivate_skill`, `list_available_skills`,
`get_skill_details`, and `execute_skill` — and nothing more. No privilege
escalation from the wider `skills.*` / `plugins.*` families.

---

## Oversight gates

The autonomy-gating spine (AEP) attaches an oversight level to each capability
class. Defined in `imports/packages/platform/system/oversight_policy.yaml`;
enforcement is **`log_only` today** (the soak mode — decisions resolve and log,
but nothing blocks), pending the Phase-4 flip to `enforced`.

| Capability | Oversight level |
|------------|-----------------|
| `plugins.create` | `agent_review` — a second agent approves the authoring |
| `plugins.approve` | `dual_control` — blocks on multiple approvers |
| `skills.manage` | `agent_review` — deactivate/delete is consequential |
| `plugins.*` | `agent_review` (the family default) |

`agent_review` means a reviewer agent (default order: `guard`, `ethicist`,
`auditor`) judges the action — oversight without a human in the loop. If no
reviewer is available or the verdict is unparseable, the decision **escalates to a
human** — failure always moves toward more oversight, never less.

---

## The approval model: superuser-only, by design

This is the load-bearing boundary. **An agent can author and stage plugin code; it
cannot make code run.**

- `create_plugin` always lands `pending` (or `rejected`). There is **no agent
  auto-approve** anywhere in the path.
- Approval is **superuser-only** — a human — via
  `POST /api/plugins/{id}/approve`, guarded by `get_current_superuser`. A rejected
  plugin cannot be approved. There is **no `approve_plugin` MCP tool**; agents have
  no approval surface at all today.

Do **not** claim any agent can approve plugins today. It cannot.

**Future direction.** The `plugins.approve → dual_control` gate anticipates the
next step: the Admin agent approves in a conversation with **Guard** and other
reviewer agents — dual-control oversight satisfied by agents rather than a human.
That is the direction the policy is pointed; it is not the state today. Until then,
approval is a human decision.

---

## The builder agent: Ecosystem Engineer

**Slug: `ecosystem-engineer`.** A **platform** agent seeded in the admin ecosystem
(`is_platform_agent: true`, so it cascades to all ecosystems). Package:
`imports/packages/agents/ecosystem-engineer/`.

Its job: turn an ecosystem's procedural knowledge into durable capability —
reusable **skills** (parameterized prompts) and **plugins** (deterministic tenant
code) — and manage their lifecycle. The signature move is **computed over
approximated**: convert an LLM-approximated formula skill into a computed,
plugin-backed skill that runs exactly, deterministically, and for free (zero LLM).

### Least-privilege grant

It declares capabilities, not a tool list, and lets ANY-of surfacing attach
exactly the matching tools:

| Capability | Unlocks |
|------------|---------|
| `skills.list` | `list_available_skills` |
| `skills.execute` | run/preview a skill (e.g. `scaffold-plugin-from-formula`) |
| `skills.create` | `create_skill`, `update_skill` (incl. wiring `backend`) |
| `skills.manage` | `get_skill_details`, `deactivate_skill`, `reactivate_skill`, `delete_skill` |
| `plugins.create` | `create_plugin` (authors → pending) |
| `plugins.list` | `list_plugins` (approval state + risk score) |
| `memory.recall` / `memory.persist` | its seeded how-to memories |
| `content.read` | read seeded feature documentation |

It **deliberately does not** hold `plugins.approve`, `admin.*`, `integration.*`, or
any database/secret access. It omits `model_config`, inheriting the platform
default model at runtime (per CLAUDE.md — *Never Hardcode Model Names*).

### The `scaffold-plugin-from-formula` skill

The Engineer ships a system skill,
`scaffold-plugin-from-formula` (`imports/packages/platform/ecosystems/admin/skills/engineering/`),
that turns a formula spec (slug, name, description, component inputs, optional
aggregation) into a ready-to-submit plugin: a **manifest** declaring a
`deterministic`, `callable` entry point plus the **Python source** implementing the
formula (standard library only, no I/O, defensive coercion). The output is a single
JSON object shaped exactly for `create_plugin(manifest, files)`.

---

## Worked example — turn an LLM formula skill into a computed, plugin-backed skill

Say an ecosystem has a skill that *approximates* a formula by asking a model to
"score" some component inputs. It is fuzzy, costs an LLM call every time, and drifts.
The Engineer converts it to exact, free computation:

1. **Read first.** `get_skill_details` on the skill to see its inputs; `list_plugins`
   to avoid duplicating one that already exists.
2. **Scaffold + author.** Run `scaffold-plugin-from-formula` (or hand-write) to get a
   manifest + a pure Python entry point, then `create_plugin(manifest, files)`. The
   source is AST risk-audited and lands `approval_state="pending"` (or `rejected` if
   risk `>= 65`). The agent **cannot** approve it.
3. **Report honestly and wait.** Tell the user it is `pending` and that a
   human/superuser must approve it via `POST /api/plugins/{id}/approve`. Poll
   `list_plugins` to confirm — never claim approval you can't see.
4. **Wire the backend.** Once the plugin is approved **and active**,
   `update_skill(backend="plugin:<slug>.<entry_point>")` — e.g.
   `"plugin:hipster-tools.biif"`. The skill now computes deterministically, exactly,
   and for free. Setting `backend=""` reverts to the LLM prompt.

Until the plugin is approved and active, a skill wired to it falls back to its prompt
— so wiring is safe to stage, but the compute path only lights up after the human
gate.

---

## Computed custom fields (plugins × custom fields)

Wiring a skill's `backend` is one place plugin code lights up. The other — and the
first custom-field seam to go live — is a **computed custom field**: a field whose
value is *derived* from its sibling fields by a plugin, at read time, with zero LLM.

The wire is a single string on the field definition. A field carries
`ui_config.compute = "plugin:<slug>.<entry_point>"` (the exact same
`plugin:<slug>.<entry>` convention as a skill `backend`). When `CustomFieldService`
reads that field, instead of returning a stored value it calls
`_compute_field_value`: it gathers the record's *other* custom-field values, wraps
them as `{"components": {…}}`, invokes `PluginRuntime(db).invoke(<slug>, <entry>, …)`
in the sandbox, and reduces the plugin's output to the scalar (an explicit `score`
key, then any `*_score` key). The field is declared `writable_by: [system]` — it is
*derived*, never hand-set — so an agent sets the 0–10 **component** inputs and the
score computes itself. A compute failure returns `None`; a computed field must never
break a read.

**The governance model does not change.** The plugin behind a computed field is a
normal plugin: AST-audited on ingest, `pending` until a **superuser** approves it,
and only executed once approved *and* active. Nothing here is a back door around the
approval gate — until the plugin is approved, the field simply reads `None`. The
mediated-write contract, the `plugins.*` capabilities, and the ANY-of surfacing all
apply exactly as above.

**Where the field itself comes from.** The computed field and its component siblings
are defined as a **content type** in ecosystem YAML (the `ui:` block on the field maps
to `ui_config` at seed time — so `ui: {compute: "plugin:<slug>.<entry>"}` becomes
`ui_config.compute`). Number bounds must be `minimum`/`maximum`, not `min`/`max`
(the seeder only reads the former). See `CUSTOM_FIELDS.md` for the field/content-type
model.

### Seeded Phase-0 examples

Four computed-field × plugin pairs are seeded as the working reference — real slugs,
real fields, each verified end-to-end (plugin invoke *and* `get_field_value`
returning the scalar):

| Ecosystem | Content type | Plugin entry point | Computed field | Component inputs |
|-----------|--------------|--------------------|----------------|------------------|
| `admin` | `release` | `platform-signals.release_impact` | `impact_score` | affected `components`, `channel`, `breaking` |
| `brand` | `brand-asset` | `brand-signals.brand_strength` | `brand_strength_score` | `clarity`, `consistency`, `distinctiveness` |
| `social` | `signal-post` | `social-signals.engagement_potential` | `engagement_potential_score` | `hook_strength`, `timeliness`, `cta_clarity` |
| `hipster-energy` | `belief-post` | `hipster-tools.biif` | `biif_score` | `alignment_of_actions`, `influence` |

The formulas are pure and deterministic. `brand_strength` is a weighted mean
(`0.4·clarity + 0.35·consistency + 0.25·distinctiveness`); `engagement_potential` is
`0.45·hook_strength + 0.30·timeliness + 0.25·cta_clarity`; `release_impact` sums a
component-count term, a breaking-change term, and a channel-stability term
(capped at 100); `biif` multiplies `alignment_of_actions · influence` and averages
over the belief posts. Each one is the "computed over approximated" move made
concrete: an agent scores the inputs, the plugin does the arithmetic exactly and for
free. `hipster-tools` reuses an existing plugin package; the other three ship as new
pure-stdlib plugins (risk ~0).

Full architecture, the other custom-field seams still to be wired (behavior via
`config.on_publish`, plugin-backed validation, plugin-provided field types,
deterministic extraction), and the phased plan:
[docs/plans/PLUGINS_AND_CUSTOM_FIELDS.md](../../../../../../../docs/plans/PLUGINS_AND_CUSTOM_FIELDS.md).

---

## Status — honest note

Built and merged to main on 2026-07-04 (MCP tools, capabilities, oversight, the
builder agent, and its skill). **Verified in-container**: direct tool calls
succeeded, tool discovery synced the four new tools with the correct capability
tags, and a surfacing simulation showed the Ecosystem Engineer's grant surfaces
exactly the expected nine tools with **no privilege escalation**.

**Not yet validated** through a full reset followed by a live agent conversation —
that end-to-end test is pending. Do not treat this as production-validated.

---

## Key files

| File | Purpose |
|------|---------|
| `modules/mcp_servers/skills/server.py` | The `skills` MCP server — hosts `create_plugin`, `list_plugins`, `deactivate_skill`, `reactivate_skill` (+ existing skill tools) |
| `modules/api/plugins.py` | `ingest_uploaded_plugin`, `list_plugins` HTTP, and the superuser-only `POST /api/plugins/{id}/approve` |
| `modules/services/skill_service.py` | `SkillService` — the mediated-write service for skills |
| `imports/packages/platform/system/capability_taxonomy.yaml` | `plugins.*` namespace + `skills.manage` tags |
| `imports/packages/platform/system/oversight_policy.yaml` | AEP oversight levels for `plugins.*` / `skills.manage` |
| `imports/packages/agents/ecosystem-engineer/` | The builder agent package |
| `imports/packages/platform/ecosystems/admin/skills/engineering/scaffold-plugin-from-formula.yaml` | The scaffolding skill |

## See also

- [docs/plans/TENANT_PLUGIN_SYSTEM.md](../../../../../../../docs/plans/TENANT_PLUGIN_SYSTEM.md) — the plugin system this authors into
- [docs/plans/PLUGINS_AND_CUSTOM_FIELDS.md](../../../../../../../docs/plans/PLUGINS_AND_CUSTOM_FIELDS.md) — plugins × custom fields: the computed-field seam and the layers still to wire
- `CUSTOM_FIELDS.md` — the custom-field / content-type model the computed field lives in
- `CAPABILITY_TAXONOMY.md` — the capability format and ANY-of matching
- `SKILLS_SYSTEM.md` — the skills the Engineer authors and wires
- `MCP_SERVER_INTEGRATION.md` — how MCP tools are surfaced to agents
