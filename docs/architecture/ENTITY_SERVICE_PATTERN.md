# Entity Service Pattern

Status: **steady-state recipe**. Companion to
[WRITE_SPINE_CONVERGENCE.md](WRITE_SPINE_CONVERGENCE.md) (which captured
the migration history). Use this doc when adding a service for a *new*
entity type. The goal is that every entity follows the same shape so a
contributor who has seen one service can author the next without
re-deriving the design.

## Why a single shape

Every "entity service" exists to give the four doors
(**Import / Seed / REST API / MCP**) one place to land writes. A row
created through any door must be bit-identical to a row created through
any other. The repeatable shape below pins:

* what callers can pass,
* what the service silently refuses to let callers pass,
* what hooks fire on create / update,
* how seed/import callers opt out of those hooks,
* how the analyzer (`scripts/maintenance/check_direct_orm_writes.py`)
  enforces routing.

Entities that have shipped on this shape today:
`Ecosystem`, `Agent`, `Skill`, `LangGraphWorkflow`, `JobTemplate`
(+ the three related Job rows).

Entities that should adopt it next:
`SystemPromptTemplate`, `MCPInstance`, `SocialRoom`,
`AgentJobAssignment` (role-based variant).

## The five-piece skeleton

A new entity service `XService` ships these pieces, ideally in the
order below.

### 1. Module-level constants

```python
# modules/services/entity_management/x_service.py

# Caller-supplied / declarative columns. A package YAML, a REST PATCH,
# or an MCP tool argument can push values for any of these and the
# service will write them onto the row. Adding a new model column?
# Slot it here (or in IGNORE_FIELDS if it is service-managed).
X_ROW_FIELDS: tuple = ("name", "description", "category", ...)

# Service-managed columns. The service decides their value (timestamps,
# computed counts, foreign-key relationship state, ID). Caller blobs
# can include them; the service silently drops them. Listed explicitly
# so a typo-rename does not silently bypass the guard.
X_IGNORE_FIELDS: tuple = (
    "id", "ecosystem_id", "created_at", "updated_at",
    "execution_count", "last_used_at", ...
)
```

`unit_test`: `set(X_ROW_FIELDS) & set(X_IGNORE_FIELDS) == set()`.

### 2. Service class

```python
class XService(BaseEntityService):
    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
        skip_versioning: bool = False,
        skip_lifecycle_hooks: bool = False,
        auto_commit: bool = True,
        caller: Optional[CallerContext] = None,
    ): ...
```

`skip_versioning` and `skip_lifecycle_hooks` are the seed/import escape
hatches. The REST API and MCP servers leave them at their defaults
(False); the seeder and the package-apply path pass `True` because
they bring their own equivalents (or run in bulk at boot when
hooks would be wasted work).

`caller` is the **tenant-scope identity**. When supplied, the service
refuses cross-tenant writes from non-system callers (see
[§ Caller-context tenant scope](#caller-context-tenant-scope)). A
`None` caller marks the call as a trusted internal path -- the same
seeders / importers / fixtures that pass `skip_versioning=True`. New
write paths should always build and pass a `CallerContext`; legacy
paths are migrated incrementally.

### 3. Three public methods

```python
def create(self, *, ...required_args..., fields=None) -> EntityResult: ...
def update(self, *, x_id, updates: Dict[str, Any], ...) -> EntityResult: ...
def upsert_by_slug(self, *, slug, ...required_args..., fields=None) -> EntityResult: ...
```

* **`create`** -- net-new row. Validates uniqueness, runs hooks, snapshots
  a version when significant fields are set.
* **`update`** -- mutate an existing row by id. Diffs against current
  values, bumps version, runs hooks.
* **`upsert_by_slug`** -- find-or-create by `(ecosystem_id, slug)`. Used
  by **every importer-shaped flow** (package apply, yaml seeder,
  package-import REST endpoint). Returns `EntityResult.success_created`
  on insert, `success_updated` on in-place mutation (with
  `changed_fields` populated), `success_no_change` when the row already
  matches the caller's payload. **Always idempotent.**

Pick one of those three to be the *canonical write* — i.e. the method
the analyzer is enforcing. For most entities it's `upsert_by_slug`
because importers vastly outnumber human creators.

### 4. The `fields` blob convention

The package YAML / package import / settings JSON for a real entity
carries 20-40 columns. Listing them as named kwargs creates a thousand-
line signature; passing them as `**kwargs` swallows typos.

**Convention:** the few columns that are *always required for a meaningful
write* are named (e.g. `slug`, `name`, `prompt_template` for Skill;
`reactflow_definition`, `langgraph_definition` for Workflow). Everything
else flows through a single `fields: Optional[Dict[str, Any]] = None`
blob. The service filters that blob against `X_ROW_FIELDS` and
`X_IGNORE_FIELDS`. Unknown keys are silently dropped.

This gives importers permission to hand the whole config dict in
without re-filtering, while still preventing a malicious or buggy
caller from setting `execution_count = 9999` on a fresh row.

### 5. EntityResult return shape

All three methods return `modules.services.entity_management.types.EntityResult`:

```python
EntityResult.success_created(entity=row)
EntityResult.success_updated(entity=row, changed_fields=[...])
EntityResult.success_no_change(entity=row)
EntityResult.failure(error="...")
```

REST handlers convert these to HTTP status codes; the apply path uses
`changed_fields is None` to distinguish "created" from "updated"; the
analyzer doesn't care.

## Wiring the four doors

After the service exists, route each door:

| Door | Where | Pattern |
|---|---|---|
| **REST API** | `modules/api/*.py` create/update handlers | Pre-checks (auth, request-shape validation) at handler; row write via service. Convert `EntityResult.failure` to `HTTPException`. Keep side effects that need `actor_user_id` (timeline events, cache invalidation) at the handler. |
| **MCP** | `modules/mcp_servers/admin/tools/*.py` | Same pattern as REST. Auth via the MCP framework; row write via service. |
| **YAML Seeder** | `modules/yaml_seeder.py` | `XService(db, ecosystem_id=..., skip_versioning=True, skip_lifecycle_hooks=True, auto_commit=False)`. Pass each YAML stanza in as a `fields=` blob. Seeder owns version-gating ("only update if YAML version > existing version"); service owns the write. |
| **Package Apply** | `modules/services/package_apply_service.py` | Same as seeder. The apply path owns canonical_id synthesis (`"x/{package_id}:{slug}"`) and version pass-through (since `version` lives in `IGNORE_FIELDS` for most entities the apply path explicitly mutates `row.version` post-call). |

## Add the analyzer hook

When the new entity ships, add its model class to `WATCHED_ENTITIES` in
`scripts/maintenance/check_direct_orm_writes.py`:

```python
WATCHED_ENTITIES: Set[str] = {
    "Agent", "Ecosystem", "Skill", "LangGraphWorkflow",
    "JobTemplate", "JobRelease", "JobInstall", "AgentJobAssignment",
    "YourNewEntity",   # add here
}
```

## Caller-context tenant scope

Multi-tenancy is the *most* important invariant the service spine is
responsible for. Tool attachment used to be the only boundary: a tenant
agent simply didn't have the `create_agent` tool wired up. That's a
weak boundary -- if anyone ever attaches the admin MCP server to a
tenant agent, every cross-tenant write becomes available, with
arguments that take any `target_ecosystem_id`.

The service spine takes over: regardless of how the call arrived, a
caller can only write to its own ecosystem unless it's a **system
agent** or a **superuser**.

### CallerContext

`modules.services.entity_management.CallerContext` is a frozen
dataclass:

```python
@dataclass(frozen=True)
class CallerContext:
    agent_id: Optional[int] = None
    user_id: Optional[int] = None
    ecosystem_id: Optional[int] = None   # caller's HOME ecosystem
    is_platform_agent: bool = False
    is_superuser: bool = False

    @property
    def can_cross_tenants(self) -> bool:
        return self.is_platform_agent or self.is_superuser
```

### Building it at each door

**MCP tools** -- inject `agent_id` (the MCP framework already does),
look up the Agent row, build the context:

```python
def _build_caller_context(db, agent_id):
    if not agent_id:
        return None       # trusted internal path
    a = db.query(Agent).filter(Agent.id == agent_id).first()
    if not a:
        return CallerContext(agent_id=agent_id)   # fail closed
    return CallerContext(
        agent_id=a.id,
        ecosystem_id=a.ecosystem_id,
        is_platform_agent=bool(a.is_platform_agent),
    )
```

**REST API** -- build from the authenticated user and any ambient
agent context:

```python
caller = CallerContext(
    user_id=current_user.id,
    ecosystem_id=current_user_eco_id,    # from membership lookup
    is_superuser=bool(current_user.is_superuser),
)
```

**Seeders / importers** -- pass `caller=None`. They are trusted
internal paths, the same way they're trusted for `skip_versioning` /
`skip_lifecycle_hooks`.

### Guards the base class provides

```python
self._check_tenant_scope(target_ecosystem_id)    # -> None or error str
self._refuse_platform_creation(label)            # -> None or error str
```

`_check_tenant_scope` allows the write when:

* `caller is None` (trusted internal),
* `caller.can_cross_tenants` (system / superuser),
* `target_ecosystem_id == caller.ecosystem_id`.

It refuses with a clear error in every other case, including "tenant
caller, target unspecified / platform-scoped" (unless you opt in with
`allow_platform_scope=True`).

`_refuse_platform_creation` is stricter: only `caller is None` or a
cross-tenant-capable caller may proceed. Use it in `EcosystemService.create`
and any future service that creates platform-level rows (not bound to a
single tenant). Tenants cannot spawn new tenants from chat.

### Service-level pattern

Inside `create` / `update` / `delete`:

```python
def create(self, ...):
    scope_error = self._check_tenant_scope(self.ecosystem_id)
    if scope_error:
        return EntityResult.failure(scope_error)
    # ... rest of the create flow
```

For platform-level creation (e.g. `EcosystemService.create`):

```python
def create(self, ...):
    refuse_error = self._refuse_platform_creation("ecosystem")
    if refuse_error:
        return EntityResult.failure(refuse_error)
    # ... rest of the create flow
```

### Argument defaulting at the tool layer

A tenant primary agent shouldn't need to know its own ecosystem id.
The MCP tool layer defaults `target_ecosystem_id` to the caller's home
ecosystem when it isn't supplied:

```python
resolved_id, err = self._resolve_target_ecosystem(
    db, caller, target_ecosystem_id, target_ecosystem_slug,
)
```

System agents must still pass `target_ecosystem_id` explicitly -- the
defaulting only fires for non-system callers, so a system agent
operating on ecosystem 1 doesn't accidentally write to a tenant's
ecosystem when it omits the target.

Run the analyzer locally:

```bash
python scripts/maintenance/check_direct_orm_writes.py
```

If there are findings outside the allow-list, you have a `db.add(YourNewEntity(...))`
somewhere the convergence rule says you shouldn't. Route it through the
service. If there's a real reason a specific file should bypass (a
migration helper, a one-off backfill), add a focused per-file entry to
`ALLOW_LIST_FILES` with a comment naming the bypass and the followup
that would remove it.

## Testing checklist

Mirror what `tests/integration/entity_management/test_x_service_parity.py`
covers for the existing services (see the AgentService / JobService /
WorkflowService files for live templates):

* `create` writes every canonical column (one assertion per field
  group — Identity, Lifecycle, Discovery, etc.).
* Duplicate slug returns failure; no second row materialises.
* `update` with `merge_settings=True` (where applicable) preserves
  untouched top-level keys; with `merge_settings=False` replaces
  wholesale.
* `upsert_by_slug` is idempotent across two consecutive runs.
* `IGNORE_FIELDS` keys cannot be set via the updates blob.
* Lifecycle gates fire — e.g. `is_system` rows are read-only by default
  in `update`; `allow_system=True` opts in.

Each test runs inside the existing schema-isolated session
(`tests/conftest.py`) and uses the `rollback_session` + `fresh_ecosystem`
fixtures already in `tests/integration/entity_management/conftest.py`.

## Worked examples in the tree

Read these in order:

1. `modules/services/entity_management/ecosystem_service.py` — the simplest,
   shows the bare shape.
2. `modules/services/entity_management/workflow_service.py` — the
   canonical `fields=` blob + ROW_FIELDS pattern.
3. `modules/services/skill_service.py` — `upsert_by_slug` retrofit on an
   older service that still keeps its `create_skill` / `update_skill` for
   the existing REST handlers.
4. `modules/services/entity_management/job_service.py` — multi-row entity
   graph (Template + Release + Install + Assignment) served by one
   service class.

## When the pattern doesn't fit

Some entities are awkward. Document the bypass before opening the PR:

* **Multiple FK shapes for the same row** — e.g.
  `AgentJobAssignment` has `agent_id` *or* `org_role_id` mutually
  exclusive. Either expose two methods (`assign_install_to_agent` +
  `assign_install_to_role`), or one method that branches internally
  on which id is set. Don't try to unify them as one positional shape.
* **Side-table writes** — `FocusStatus` lives in its own table tied to
  `agent_id`. The right call is its own service surface, not bundling
  it into `AgentService.update`. The REST handler can call both
  services in sequence.
* **Stateful workflows** — Workflow execution rows, conversation
  messages, scheduled task runs. These are *event* rows, not entities
  someone authors. They don't need this pattern. The `entity_management`
  package is for things that have an authored definition.
