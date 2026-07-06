# Composable surfaces — UI-as-data, the unifying architecture for launch

> Status: strategy / map (branch `claude/composable-surfaces-launch-map`, 2026-06-28)
> Owner: platform
> Unifies: [DYNAMIC_PAGES.md](DYNAMIC_PAGES.md) ·
> [AUTHENTICATED_ENGINE_FAMILY.md](AUTHENTICATED_ENGINE_FAMILY.md) ·
> [AUTHENTICATED_PAGES_SURVEY.md](AUTHENTICATED_PAGES_SURVEY.md)

## Thesis

LaborForge already renders several surface families **from data**, using the
**same recurring pattern** — but the instances grew independently and don't share
a foundation. For the open-source launch the move is to **name that pattern,
unify the shared pieces, and pull the remaining hardcoded surfaces onto it.**

The extensibility story for an open-source platform *is* this: **operators and
agents extend the product by writing data (descriptors, schemas, templates),
not by forking React.** Several pieces of that story are already true; this doc
maps what's done, what's parallel-but-should-converge, what's hardcoded, and the
sequence to launch.

## The one pattern (four invariants)

Every "made dynamic" surface in the codebase is the same shape:

```
descriptor-as-data  →  registry(kind → component)  →  GameTheme leaves  →  agent contract
```

1. **Descriptor as data** — the surface is a serializable object (JSON in
   settings / a packaged YAML / a TS schema), not bespoke markup.
2. **Registry** — a `kind → component` map renders each piece; extending = adding
   a registry entry, not rewriting the page.
3. **GameTheme leaves** — everything bottoms out in `components/game/*`, so the
   surface inherits the `data-*` / WebMCP agent hooks for free.
4. **Agent contract** — the surface is describable (catalog/introspection),
   authorable (validated write), and drivable. Humans and agents use one contract.

## Inventory — where each family sits today

| Surface family | Descriptor | Registry | Agent contract | Status |
|---|---|---|---|---|
| **Page-as-data** (landing/public) | `ecosystem.settings['landing']` JSON | `SECTION_REGISTRY` ([sectionRegistry.tsx](../../frontend/src/lib/pages/sectionRegistry.tsx)) + backend mirror ([page_sections/registry.py](../../modules/services/page_sections/registry.py)) | **full** — `set_landing_page` tool + [landing_authoring.py](../../modules/services/landing_authoring.py) validates; catalog fed to agent | **mature** (seeded, agent-authorable) |
| **custom_field_form** (agent→form) | agent-emitted `FieldDefinition` artifact | `GameField` type switch | **full** — agent *emits* the UI-as-data | **mature** (proves the loop) |
| **Schema introspection** | backend entity metadata | SchemaVisualizerPage canvas | read-only | **built** (the backend-derived seam) |
| **SchemaEditor** (authenticated edit) | `EditorSchema` (TS) | `GameField` + section `render` | **planned** (describe/drive/propose) | **built** (agent-edit pilot) |
| **SchemaList / Detail / Dashboard** | (planned schemas) | (planned) | planned | **planned** (engine-family map) |
| **Charts / reports** | none — inline Chart.js per page | none (seam: `GameChartCard`/`GameMetricCard`) | none | **hardcoded** |
| **Emails / notifications** | none — strings in Python | none (seam: `TemplateEngine`, unwired) | none | **hardcoded** |

Key reads of this table:

- **It is not "one is frontend, one is backend."** Every mature instance is
  full-stack: a backend data model + API + seeding + validation (+ a backend
  registry mirror and an agent-authoring service for pages), *and* a frontend
  registry + renderer over GameTheme.
- **The instances are ahead in different places.** Page-as-data leads on the
  **agent-authoring loop** (MCP tool + validation + catalog mirror). The engine
  family leads on **typed fields** (`GameFieldDefinition`, shared with
  custom_field_form). Each should adopt the other's strength — that mutual borrow
  *is* the unification.
- **`GameFieldDefinition` is already the de-facto shared vocabulary** for fields
  (custom_field_form + SchemaEditor). It should also become the type system for
  page-section props, list columns, detail rows, and report metrics.

## The shared foundation (extract once, all families consume)

This is the thing to converge on — most of it exists in one instance already:

- **Descriptor envelope + versioning** — a common `{version, ...}` wrapper
  (page-as-data already versions via `EcosystemService`).
- **Registry convention** — `kind → component` on the frontend, **mirrored on the
  backend** for validation + agent catalog discovery (page-as-data already does
  both; make it the convention for editor/list/detail/dashboard).
- **One field/prop/column vocabulary = `GameFieldDefinition`** (1:1 with
  custom_field_form). No parallel field systems anywhere.
- **The agent contract** — describe (introspect the catalog/schema) · author
  (validated write) · drive (the `data-*` hooks) · propose. Page-as-data already
  has describe(catalog)+author(tool+validate); generalize it across the family.
- **Seeding + backend-derived seam** — packaged YAML / settings today; the
  schema-introspection service is the seam to later *derive* descriptors from
  backend entity metadata instead of hand-authoring them.
- **GameTheme-only rendering** — the non-negotiable that makes #3 (agent hooks)
  free.

## The frontier — what to make dynamic, in priority order

1. **Foundation + agent contract** (extract `surface/`, lock describe/drive/
   propose). Retrofit-expensive; do first. — *engine family*
2. **SchemaList** — the largest authenticated bucket (~15 pages) and it powers
   the create/edit modals inside many of them. — *engine family*
3. **SchemaDashboard = "reports/charts as data"** — a `ChartSpec`/`MetricSpec`
   registry over `GameChartCard`/`GameMetricCard`, killing the per-page Chart.js
   wiring. Highest "make the backend views dynamic" payoff Eric named. — *engine family*
4. **SchemaDetail = "view pages as data"** — read sections + actions. — *engine family*
5. **Expand page-as-data to more public page types** (agent / content / job
   pages) — same `SECTION_REGISTRY`, more section kinds. — *dynamic pages*
6. **Templates-as-data for email/notifications** — wire the existing
   `TemplateEngine` to operator/agent-authorable comms templates. Separate track,
   same philosophy. — *comms*
7. **Convergence: typed section props** — page-as-data adopts `GameFieldDefinition`
   for section props (today freeform JSON), so the page authoring UI and the
   editor engine share one field renderer + validation.

## Launch posture (in place / ongoing / mapped)

What's realistic to have **by** the open-source launch:

- **In place (done):** page-as-data (seeded + agent-authorable), SchemaEditor +
  agent-edit pilot, custom_field_form, schema introspection.
- **Ongoing (building now):** the shared foundation + agent contract, SchemaList,
  SchemaDashboard (charts-as-data).
- **Mapped (doc'd, lands after launch):** SchemaDetail, public page-type
  expansion, email/notification templates, backend-derived descriptors, the
  SettingsPage Phase-2 decomposition.

The launch narrative this supports: **"composable, agent-authorable surfaces —
extend the platform by data."** It's a differentiated, honest story because the
foundation (registry + GameTheme + agent contract) is already real in multiple
places, not vaporware.

## Guardrails / non-goals

- The ~17 **distinct** surfaces (canvas/studio/chat/viewer/diagnostic — see the
  survey) stay bespoke. "Everything-as-data" is a default, not a mandate.
- **One vocabulary** (`GameFieldDefinition`) — never a parallel field system.
- **Registries mirror to the backend** so agents can discover capabilities
  without scraping the DOM.
- **Strangler** — old surface stays until its data-driven replacement lands.
- **Don't pre-extract speculatively** — the foundation is pulled out of the
  editor when SchemaList needs it, not before.
