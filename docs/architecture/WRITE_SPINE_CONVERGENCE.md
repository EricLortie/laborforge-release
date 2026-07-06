# Write Spine Convergence

Status: **planning**. This document is the contract for converging the four
"doors" of platform entity creation/update onto a single service-layer spine.
The work lands across multiple PRs on `eric/converge-write-spine` (and
follow-ups).

## Why this matters

There are intentionally many ways to provision a tenant on LaborForge:

1. **Import** -- `EcosystemRoundTripDriver.install_minimal` (and the heavier
   `install` path it sits next to), reading a package ZIP into the DB.
2. **Seed** -- `YAMLSeeder` reading the `imports/packages/...` tree at
   bootstrap / reset time.
3. **Authenticated REST API** -- handlers under `modules/api/*.py` invoked by
   the React frontend (Settings UI, Discover, the agent inspector, etc.).
4. **Authenticated MCP servers and tools** -- `create_ecosystem`,
   `create_agent`, `install_package` exposed to LLM agents over MCP.

The product promise is "lots of ways in, all end up at the same data shape." A
tenant created via import should be **bit-identical** to one created via the
UI, which should be **bit-identical** to one provisioned by an MCP tool.

A quick audit (`docs/architecture/WRITE_SPINE_CONVERGENCE.md` -- audit
section below) shows we do **not** currently have that. Import and Seed go
through `EcosystemService` / `AgentService`. REST API and MCP do direct ORM
writes that reimplement validation inline and skip side effects the service
layer applies.

That divergence is acceptable today only because the service layer is young.
Now is the moment to converge -- before we wire up Job + Workflow +
SystemPromptTemplate import paths, otherwise we'll be solving the same
problem N times across N entity types.

## Audit summary (the four doors today)

Detailed in three Explore-agent passes; full transcripts are in commit
notes. The condensed picture:

### Ecosystem

| Door | Write | Validation | Side effects fired |
|---|---|---|---|
| Import (`install_minimal`) | `EcosystemService.upsert_by_slug` | service | `skip_versioning=True`, `auto_commit=True` -- no lifecycle hooks |
| Seed (`yaml_seeder`) | `EcosystemService.upsert_by_slug` | service | `UpdateMode.SEED`, inheritance resolved, model_config transformed |
| REST API (`api/admin.py:140-153`) | **direct ORM** | inline slug uniqueness only | `trigger_summary_if_needed`, `initialize_new_ecosystem` baseline jobs, `_invalidate_provider_cache` on settings change, `SecurityAudit.log` for API key set/delete, MCP instance create/disable on API key change |
| MCP (`mcp_servers/admin/tools/ecosystem_management.py:456`) | **direct ORM** | inline | `bootstrap_active_ecosystems()` post-create |

### Agent

| Door | Write | Validation | Side effects fired |
|---|---|---|---|
| Import (`install_minimal`) | `AgentService.upsert_by_slug` | service | `skip_versioning=True`, no consent/lifecycle |
| Seed (`yaml_seeder`) | `AgentService.upsert_by_slug` | service | `UpdateMode.SEED`, template inheritance, tools merged from ecosystem defaults |
| REST API (`api/agents.py:785-788`) | **direct ORM** | inline | feature flag, subscription enforcement, `FollowGraphService.ensure_default_agent_follow_sync`, `AgentLifecycleService.on_agent_created(CreationPathway.API_CREATE)`, `enqueue_seo_generation`, cache invalidation (agent list + A2A card), `sync_checkin_tasks_for_agent` |
| MCP (`mcp_servers/admin/tools/ecosystem_management.py:905`) | **direct ORM** | inline | `AgentLifecycleService.on_agent_created(CreationPathway.ADMIN_MCP)` |

### Other entities (worse off)

| Entity | Service layer | REST API | MCP | Notes |
|---|---|---|---|---|
| `JobTemplate` + `JobRelease` + `JobInstall` + `AgentJobAssignment` | **none** | direct ORM (`api/jobs.py`) | none (read-only) | Multi-entity atomic flow lives in `yaml_seeder` only |
| `LangGraphWorkflow` | **none** | direct ORM (`api/workflows.py:340`) | **none** | No MCP write surface; no import path |
| `SystemPromptTemplate` | **none** | **read-only in REST** | none | Only seed writes them |
| `MCPServerInstance` | **none** | direct ORM (`api/mcp_servers.py:666`) | none | Per-ecosystem provisioning is seed-only |
| `Skill` | **`SkillService` + `ExternalSkillService`** | service (`api/skills.py:166`) | service (`mcp_servers/external_skills/server.py:213`) | The one entity that already works the way we want |
| `Conversation` (rooms) | none | direct ORM | none | Multi-entity (`Conversation` + `SocialRoomSubscription` + `RoomMembership`) only seeder-aware |

### Inventory of side effects: where they belong post-convergence

Sorted by audit observation. Each row gets a target home after the work.

| Side effect | Currently fires at | Belongs at | Why |
|---|---|---|---|
| Slug / name / email uniqueness | service + inline at API | **service** | Single source of truth |
| Model/provider normalization | service + inline at API | **service** | Belongs with the data; rerunning on update is safe |
| Settings/voice merge | service | **service** | Already there |
| `VersionService.create_version` | service (skippable) | **service** | API callers opt out via flag if needed |
| `AgentLifecycleService.on_agent_created(pathway)` | API + MCP only | **service** (accepts `creation_pathway` arg) | All doors should trigger lifecycle; seed/import pass `CreationPathway.SEED` / `IMPORT` |
| `FollowGraphService.ensure_default_agent_follow_sync` | API only | **service** (post-create hook) | Imported agents should also bootstrap follow graph |
| `trigger_summary_if_needed` | API only | **service** (post-create hook, gated by `is_listed`) | Same for imported listed ecosystems |
| `_invalidate_provider_cache` | API only | **service** (post-update hook on settings change) | Cache invariant should not depend on which door wrote |
| `enqueue_seo_generation` for listed/public | API only | **service** (post-create + post-update if `listed`/`access_level` changed) | |
| Agent list cache + A2A card cache invalidation | API only | **service** (post-create + post-update on Agent) | |
| `sync_checkin_tasks_for_agent` on `enabled` flip | API only | **service** (post-update on `enabled` change) | |
| `bootstrap_active_ecosystems()` post-create | MCP only | **service** (post-create hook on Ecosystem) | |
| `SubscriptionEnforcementService.check_can_create_agent` | API only | **alongside** -- caller-owned | API enforces user-level quotas; seed/import bypass legitimately |
| `feature_flag.agent_creation_enabled` check | API only | **alongside** -- caller-owned | Same reason |
| `SecurityAudit.log` for API key writes | API only | **alongside** -- caller-owned | Audit log knows the user, not the data |

The pattern: **anything that's a property of the data lives in the service.
Anything that's a property of the caller (auth, quotas, audit identity) stays
at the caller.**

## The unified spine

After this work, the access pattern is:

```
[Import]   [Seed]    [REST API]   [MCP tool]
    \        \           |           /
     \________\__________|__________/
                         |
              <Entity>Service.<verb>_*
                         |
               (validation, normalize,
                versioning, post-write hooks)
                         |
                       ORM
```

Each entity gets a service in `modules/services/entity_management/`:

- `EcosystemService` (exists)
- `AgentService` (exists)
- `JobService` (new) -- covers `JobTemplate`/`JobRelease`/`JobInstall`/`AgentJobAssignment` as a coordinated unit
- `WorkflowService` (new)
- `SystemPromptTemplateService` (new, small)
- `MCPInstanceService` (new, small)
- `SocialRoomService` (new)
- `SkillService` -- already exists, stays

Each service exposes:

- `create(...)` -- validated insert
- `update(...)` -- validated patch with change detection
- `upsert_by_slug(slug, **fields, update_mode=...)` -- idempotent create-or-update
- `delete(...)` where appropriate

Construction args: `db`, `user_id` (for audit/versioning), `skip_versioning`,
`auto_commit`, `skip_lifecycle_hooks`. Defaults match the most common call
site (REST API).

Post-write hooks are wired inside the service. Callers that legitimately
need to skip them (seeders re-running across already-seeded data) pass
`skip_lifecycle_hooks=True`.

## System agents and the query-time UNION

System agents (`Agent.is_platform_agent=True`) live in the admin ecosystem and
are visible from every other ecosystem via a query-time UNION in
`api/agents.py:~370-390`. **This logic moves to `AgentService.list_for_ecosystem`** as part of the agent convergence work. The
write paths don't need to know about it -- the read path encapsulates it.

The `is_platform_agent` flag itself stays immutable in `UpdateMode.SEED`
(can't upgrade a tenant agent to a system agent via re-seed). API/MCP doors
preserve this same semantic via the service.

## UI components on agents

`UIComponentDeclaration` lives on `agent.settings.ui_components` (read by
the frontend `UIResourceRenderer.tsx` and tool-result middleware). It's
data-only -- no cache or refresh side effect. The shortcode catalog at
`modules/services/component_shortcodes/registry.py` is independent and
not affected by this work.

The agent convergence work must preserve the field round-trip: every door
that writes an Agent row needs to accept `ui_components` + `ui_action_policy`
and pass them through to the service unchanged. **Adding a regression test
for this** is part of P6.

## Tactical PR ordering

Each PR is one logical change; multi-commit PRs use `Rebase and merge` per
project convention. All under branch `eric/converge-write-spine`.

| # | PR title | Surface | Effort | Depends on |
|---|---|---|---|---|
| 0 | _this doc_ | docs only | small | -- |
| 1 | `feat(entity): Ecosystem -- API + MCP route through EcosystemService` | api/admin.py, mcp_servers/admin/tools/ecosystem_management.py, EcosystemService post-write hooks | medium | 0 |
| 2 | `feat(entity): Agent -- API + MCP route through AgentService` | api/agents.py, mcp_servers/admin/tools/ecosystem_management.py, AgentService post-write hooks, query-time UNION moved to `AgentService.list_for_ecosystem` | large | 1 |
| 3 | `test(entity): parity tests across all four doors -- Ecosystem + Agent` | tests/integration/entity_management/ | medium | 2 |
| 4 | `feat(entity): JobService covers Template + Release + Install + Assignment as a coordinated transaction; api/jobs.py routes through it; new MCP write tools` | new service + refactor api/jobs.py + new MCP tools + yaml_seeder | large | 3 |
| 5 | `feat(entity): WorkflowService + Workflow MCP write tools` | new service + refactor api/workflows.py + new MCP tools + seed_workflows.py | medium | 3 |
| 6 | `feat(entity): SystemPromptTemplate write surface -- REST + MCP` | new service + new REST endpoints + new MCP tools + seed path refactor | small | 3 |
| 7 | `feat(entity): MCPInstanceService + SocialRoomService` | new services + refactor api + new MCP tools | medium | 3 |
| 8 | `docs(entity): convergence rule in modules/CLAUDE.md` -- "platform entity writes MUST route through entity_management services; direct ORM is forbidden" + import-package analyzer rule that flags new direct-ORM writes | docs + analyzer | small | 7 |

PR 0 (this doc) lands first to anchor the architectural commitment.

## Parity test pattern (PR 3 and beyond)

For each entity, one test per door pair. The pattern:

```python
def test_ecosystem_parity_api_vs_import(db):
    api_row = _create_via_api(db, slug="parity-test-api", ...same payload...)
    import_row = _create_via_import(db, slug="parity-test-import", ...same payload...)

    # Strip stack-bound fields that legitimately differ (id, timestamps).
    a = _normalize(api_row)
    b = _normalize(import_row)

    assert a == b, f"API vs Import diverge:\n{_diff(a, b)}"
```

The `_normalize` step zeroes out `id`, `created_at`, `updated_at`, and the
slug itself (since the test gives each row a unique slug). Everything else
must match.

Run the same comparison across all 4 doors (6 pairs per entity). If any
pair diverges, the test reports which field. Goal: 0 diverging fields after
convergence.

## Out of scope for this branch

- **Runtime data import** (conversations, messages, memories) -- still
  follows the `tenant_state_import` plumbing. Not touched here.
- **Encrypted secrets re-wrap** -- the `required_secrets.json` sidecar
  pattern is the current answer. Not touched here.
- **Federation / cross-stack identity** -- separate initiative.
- **Frontend changes** -- this is a pure backend refactor. The frontend's
  POST shapes don't change; the response shapes don't change. If they did
  we'd have failed at the convergence.

## Done definition

This work is done when:

1. Every platform entity write (Ecosystem, Agent, Job/Release/Install/Assignment,
   Skill, Workflow, SystemPromptTemplate, MCPInstance, SocialRoom) goes
   through a service in `modules/services/entity_management/`.
2. Parity tests for each entity pass across all four doors.
3. `modules/CLAUDE.md` carries the "direct ORM writes are forbidden for
   platform entities" rule and `import_package/security.py` (or similar
   analyzer layer) catches new direct writes.
4. The import path can be safely extended to cover the additional entity
   types without re-deriving validation logic.

After (4), the original goal -- "spin up a new stack locally and load all
the data from this one into that one" -- is reachable as a single
self-contained PR per remaining entity type, all building on the same spine.

## Update -- caller-context tenant scope (June 2026)

The convergence work above established the *write* spine. A follow-on
question came up almost immediately: with the spine in place, what
stops a tenant primary agent (which has the admin MCP server attached)
from passing ``target_ecosystem_id=<other tenant>`` to ``create_agent``
and getting a successful cross-tenant write?

Answer **today**: nothing at the service layer -- only tool-attachment
hygiene. That's a weak boundary; the moment an attached tenant agent
mis-routes or is prompt-injected, the door is open.

So we moved the boundary into the spine:

* ``modules.services.entity_management.CallerContext`` (frozen
  dataclass) captures who's driving a write: ``agent_id`` /
  ``user_id`` / ``ecosystem_id`` (home) /
  ``is_platform_agent`` / ``is_superuser``.
* ``BaseEntityService`` accepts an optional ``caller``. Two helpers:
  ``_check_tenant_scope(target_ecosystem_id)`` refuses cross-tenant
  writes from non-system callers; ``_refuse_platform_creation(label)``
  refuses platform-level creation (e.g. new ecosystems) for tenants
  entirely.
* All 8 entity services apply the guards in every write method.
* All 3 doors (MCP, REST, package-apply) construct a caller at the
  boundary and pass it through. Seeders and importers continue to
  pass ``caller=None`` -- the *trusted internal path* semantic --
  and skip the guards (same opt-in shape as ``skip_versioning``).
* MCP tools now default ``target_ecosystem_id`` to the caller's home
  ecosystem when omitted by a non-system caller. Primary agents
  can author within their own ecosystem without knowing their own
  numeric id; system agents must still pass an explicit target so
  they don't silently land writes in ecosystem 1.

Reference: see [ENTITY_SERVICE_PATTERN.md](ENTITY_SERVICE_PATTERN.md)
§ "Caller-context tenant scope" for the steady-state authoring
recipe. The migration shipped across PRs #655 (foundation +
AgentService + EcosystemService + MCP wiring + docs), #656 (rolled
the guard across JobService / SkillService / WorkflowService /
SystemPromptTemplateService / MCPInstanceService / SocialRoomService
plus the entity_jobs / entity_workflow MCP tools), and #657 (wired
``build_rest_caller_context`` through every REST handler).

This convergence step is now done; the spine enforces multi-tenancy
end-to-end regardless of door. Followups remaining are integration
parity tests against a real DB and (eventually) wiring federation /
A2A surfaces through the same helper shape.
