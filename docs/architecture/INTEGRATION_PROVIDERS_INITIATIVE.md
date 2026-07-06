# Integration Providers Initiative

Multi-PR plan to turn the four hand-rolled integration-provider routers
(`calendar_providers.py`, `communication_providers.py`, `email_providers.py`,
`project_providers.py`) into a config-driven `ProviderKind` registry plus
router factory — and then extend that abstraction to absorb the half-built
`messaging_providers`, `phone_providers`, `campaign_providers`, and future
external-system integrations.

This is the long-form follow-up to **T1.5** in
[`docs/refactor/SLOP_REMEDIATION_PLAN.md`](../refactor/SLOP_REMEDIATION_PLAN.md).
That deferral was correct — the dedup looked like ~600 lines saved, but
the real lift is structural and the LOC count understates the payoff.

---

## Why

Today every new external integration domain costs:

- A new ~500-line router file copied from one of the existing four.
- A new Pydantic schema trio (`Read` / `Create` / `Update`) duplicating the
  same fields with small per-domain deltas.
- Per-domain `_require_admin_or_superuser`, `_mask_sensitive_config`,
  `_sync_provider_auth_notifications`, `_serialize_provider` helpers — six
  of which we already know to be subtly inconsistent (one carries a latent
  bug; five have independently-hardened masking policies that don't all
  agree on what's sensitive).
- A new frontend page wired to the new routes.
- A new test file with the same CRUD smoke pattern.
- Manual integration into the watch-subscription, OAuth-notification, and
  capability subsystems.

That cost is why `messaging_providers/`, `phone_providers/`, and
`campaign_providers/` are stalled half-built today. Each one stuck on
"copy the calendar router and find-replace."

The payoff of a real `ProviderKind` registry isn't LOC reduction — it's:

1. **New integration kinds become a YAML drop.** No new Python module per kind.
2. **Tenant-configurable kind availability.** Each ecosystem opts in / out
   of which kinds are even mounted.
3. **Capability-based provider resolution.** Agents say "I want to send a
   message"; the platform picks the right provider instance from the
   bindings. Agent code stops needing to know whether the message goes via
   email, Slack, Discord, or SMS.
4. **Multi-account per agent.** An agent can have a `work_email` binding
   to one provider and a `personal_email` binding to another.
5. **Auto-generated UI surface.** The introspection endpoint returns the
   schema; the integration management page renders from it. New kinds
   require no React changes.
6. **One test contract per kind, parametric across implementations.** Adding
   a new SMTP-style mail provider or a new GitHub-style project provider
   gets free CRUD/OAuth/watch test coverage.
7. **One review surface for security work.** Sensitive-field masking,
   admin-policy enforcement, OAuth dance correctness — all live in one
   factory file. Audit it once; every kind benefits.

---

## Architecture sketch

```
modules/api/_provider_kinds/
├── __init__.py
├── kind_config.py        # ProviderKindConfig dataclass + enums
├── policy_helpers.py     # Admin policy + sensitive-field policy
├── router_factory.py     # make_provider_router(config)
├── lifecycle_hooks.py    # Per-kind extension points
└── registry.py           # YAML loader + kind discovery

imports/packages/platform/system/provider_kinds/
├── calendar.yaml
├── communication.yaml
├── email.yaml
├── project.yaml
├── messaging.yaml          # New kinds drop here
└── phone.yaml
```

A `ProviderKindConfig` carries everything the factory needs to mint a router:

```python
@dataclass(frozen=True)
class ProviderKindConfig:
    # Identity
    kind: str                            # "calendar", "email", "messaging" ...
    display_name: str
    description: str

    # Persistence
    model_cls: type                      # e.g. CalendarProvider ORM class
    binding_model_cls: type | None       # e.g. AgentCalendarBinding (or None)

    # Schema
    read_schema_cls: type[BaseModel]     # Pydantic Read model
    create_schema_cls: type[BaseModel]
    update_schema_cls: type[BaseModel]

    # Policy
    admin_policy: AdminPolicy            # LAX_MEMBERSHIP | STRICT_ADMIN_ROLE
    sensitive_fields: SensitiveFieldPolicy
        # allowlist: frozenset[str]
        # suffix_match: tuple[str, ...]
        # substring_match: tuple[str, ...]

    # Capabilities (which endpoint groups to mount)
    supports_oauth: bool                 # mount /oauth/url etc.
    supports_watch: bool                 # mount /watch/ensure etc.
    supports_test_connection: bool

    # Lifecycle hooks (per-kind extensions)
    on_list: Callable[..., None] | None
    on_create: Callable[..., None] | None
    on_update: Callable[..., None] | None
    on_delete: Callable[..., None] | None

    # Custom serialization (extras beyond the standard envelope)
    extra_serializer: Callable[..., dict] | None

    # OAuth status resolver (kinds where status derives from config)
    oauth_status_resolver: Callable[..., str] | None

    # Extra endpoints (per-kind verbs the factory can't model)
    extra_endpoints: tuple[ExtraEndpoint, ...]
```

The factory then has one job: take a config, return a fully-wired
FastAPI `APIRouter` with consistent shape across kinds.

---

## PR sequence

Each PR is sized so it can merge independently. Stacking rule: I keep
dependent work local until the prior PR merges (per the project's
"no stacked dependent branches" memory note). Migrations get authored in
the main checkout, not the worktree, per the "alembic in worktrees" note.

### PR 1 — Foundation (this one)

- This planning doc.
- `modules/api/_provider_kinds/{kind_config,policy_helpers,router_factory}.py`
- Unit tests at `tests/unit/api/test_provider_router_factory.py` that mint a
  toy router from a synthetic config and verify route registration, admin
  policy gating, and sensitive-field masking.
- **No existing router migrated.** Pure infrastructure.
- Updates `docs/refactor/SLOP_REMEDIATION_PLAN.md` to link here.

### PR 2 — Calendar pilot

- New `imports/packages/platform/system/provider_kinds/calendar.yaml`.
- New thin `modules/api/calendar_providers.py` that calls
  `make_provider_router(load_kind("calendar"))`.
- The non-CRUD calendar-specific endpoints (`/calendars`, `/events`,
  `/freebusy`) move into `extra_endpoints` declared in YAML and implemented
  in `modules/api/calendar_extras.py`.
- All existing calendar tests pass unchanged.
- Calendar is the pilot because it has the largest extension surface
  (`_sync_provider_watch`, freebusy, calendar list) — if the factory
  absorbs calendar cleanly, the others are easier.

### PR 3 — Communication ✅ #511

- Smallest of the three remaining kinds — 6 routes, no OAuth dance
  (oauth_status derived from config), no watch.
- Validated the factory's policy enums + ``promote_successor_on_default_delete``
  flag with an agent-binding-aware kind.

### PR 4 — Project (this branch)

- Big surface (22 routes, 9 domain schemas) — the largest of the four
  hand-rolled kinds.
- Exercises the YAML loader's full ``extra_endpoints`` block (12 entries).
- Validates the ``oauth_status_resolver`` pattern for kinds that have
  a "no OAuth needed" provider type (project's ``"internal"``).

### PR 5 — Email (hardest kind)

- Email has the strict-admin policy and the hardened sensitive-field
  policy. Migrating it forces the factory to fully express both axes of
  policy variance.
- **Resolves T1.2b and T1.2c from the original slop plan** — the strict
  policy + suffix-matched masking land in `policy_helpers.py` as
  first-class options, and the lax-form callers (calendar / communication
  / project) keep their existing behavior because they explicitly declare
  the lax policy in their YAML.
- The latent 2-arg-call bug in calendar/communication/project is fixed
  here too — the factory uses one canonical helper, no caller passes the
  wrong number of args.

### PR 6 — Introspection endpoint

- `GET /api/integration-providers/kinds` returns:
  ```json
  {"kinds": [{"kind": "calendar", "display_name": "Calendar",
    "supports_oauth": true, "capabilities": [...],
    "schema": {...JSON schema for Create/Read/Update...}}, ...]}
  ```
- Backend-only — frontend can be progressively rewritten against this
  surface in its own follow-up work.

### PR 7 — Per-tenant kind enablement *(migration required)*

- New `Ecosystem.enabled_integration_kinds: list[str] | None` column.
  Null = all kinds enabled (cascading-config defaults apply).
- Cascading config integration: admin ecosystem sets defaults; tenants
  override.
- Routes for disabled kinds 404 cleanly with a helpful message.
- **Migration authored from main checkout, not worktree.** Worktree PR
  body will include a hand-off note for the migration commit.

### PR 8 — Capability-based dispatch

- `modules/services/capability_dispatch_service.py` with
  `dispatch_capability(agent_id, capability, **kwargs)`.
- Walks the agent's bindings, asks each candidate provider whether it
  declares the requested capability, picks by precedence (explicit
  binding → ecosystem default → admin fallback).
- Replaces a couple of representative agent flows (e.g. `send_email` in
  the agent run loop, `post_message` in social handlers) to prove the
  shape.

### PR 9 — Multi-account-per-agent bindings *(migration required)*

- `AgentEmailBinding`, `AgentProjectBinding`, etc. grow an `alias` column.
- Unique key becomes `(agent_id, kind, alias)`.
- Existing rows get `alias = "default"` in a backfill.
- The agent-bindings API surfaces alias as a first-class param.

### PR 10+ — Harvest (deferred, recommended approach inline)

One PR per remaining integration directory. Originally these were
sized as "small YAML drops" but a survey during the completion sprint
turned up a complication worth noting:

- **`phone_providers/`** has a 1,084-line `modules/api/phone_providers.py`
  that mixes **four shapes of route**:
    - 4 CRUD routes (`/phone-providers/*`) — would fit the factory
    - 4 binding routes (`/phone-bindings/*`) — agent-binding management,
      different ORM, doesn't fit the provider factory
    - 4 webhook routes (`/phone/webhook/twilio/*`) — Twilio-shaped
      request bodies, no auth header, don't fit
    - 1 WebSocket route (`/phone/stream/twilio/{session_id}`)
  Migrating just the 4 CRUD routes onto the factory still leaves a
  ~700-line file. The leverage is much lower than the calendar /
  email / project migrations.
- **`campaign_providers/`** is similar — the `campaigns.py` router
  mixes provider management with workflow/sprint orchestration.
- **`messaging_providers/`** only has `messaging_webhooks.py` today (no
  provider management surface). A migration would be a green-field
  YAML for the kind plus the standard CRUD; the existing webhook
  routes stay where they are.

**Recommended approach for each:**

1. Split out the provider-CRUD routes from the file (probably keep them
   alongside the webhook/binding routes in the same file or move them
   to e.g. `phone_providers_management.py`).
2. Create a `<kind>.yaml` declaring the kind config + capability
   surface.
3. Mint a thin wrapper using `make_provider_router(load_kind("<kind>"))`.
4. Keep webhook + binding + websocket routes hand-rolled — those don't
   fit the factory.

Each of these PRs is sized at "the factory absorbs the CRUD; everything
else stays" rather than "the whole file collapses to a thin wrapper."
The leverage is still positive (consistent admin policy, sensitive-field
masking, OAuth shape, kind discovery via introspection) but the cosmetic
LOC count won't drop as much as the four-kind sweep did.

---

## Tracking

| PR | Status | Notes |
|---|---|---|
| PR 1 — Foundation + dev plan | ✅ #499 | |
| PR 2 — Calendar pilot | ✅ #501 | 1014 → 51 lines |
| PR 3 — Communication | ✅ #511 | 332 → 41 lines; project split out (see below) |
| PR 4 — Project | ✅ #513 | 1382 → 55 lines; 12 extras handlers |
| PR 5 — Email | ✅ #514 | 1010 → 50 lines; resolves T1.2b + T1.2c |
| PR 6 — Introspection endpoint | ✅ this PR | `/api/integration-providers/{kinds,kinds/{slug},capabilities}` |
| PR 7 — Per-tenant kind enablement | ✅ this PR | `Ecosystem.enabled_integration_kinds` ARRAY column + factory gate |
| PR 8 — Capability-based dispatch | ✅ this PR | `modules/services/capability_dispatch_service.py` + `declared_capabilities` on every kind |
| PR 9 — Multi-account bindings | ✅ this PR | `alias` column on all 4 binding tables + alias-aware dispatcher |
| PR 10+ — Harvest remaining kinds | deferred (see below) | one PR per kind, recommended approach inline |

**Plan adjustment in PR 3:** the original plan bundled communication +
project into one PR. After surveying both, project's surface
(22 routes, 9 domain schemas) is significantly larger than calendar's
(15 routes, 4 schemas) and would have made the combined diff hard to
review. Communication shipped alone as PR 3 (#511); project moves to
PR 4 and everything downstream shifts by one. Email — originally
billed as the "hardest kind" because of policy variance — is now
PR 5.

---

## Worktree caveats

- **Tests:** Worktree can run unit tests (`docker exec laborforge-dev-api-1
  pytest ...`) and smoke-import the touched modules. Integration tests that
  require the full stack route should be run by the reviewer on main.
- **Migrations:** PR 6 and PR 8 require alembic migrations. These cannot
  be authored from the worktree (the `down_revision` would go stale at
  merge time and produce a multiple-heads error). The worktree PR will
  hand off to a small follow-up migration PR authored from the main
  checkout.
- **Frontend:** This initiative doesn't change the frontend surface in any
  PR before PR 5. The existing integration-management React pages keep
  working unchanged because the backend route shapes are preserved
  byte-equal by the factory. After PR 5 lands, the frontend can be
  progressively rewritten against the introspection endpoint in its own
  follow-up.
