# Authenticated pages survey — sizing the editor-framework migration

> Status: survey (branch `claude/authenticated-pages-survey`, 2026-06-28)
> Owner: platform / frontend
> Input to: the authenticated editor framework
> ([AUTHENTICATED_EDITOR_FRAMEWORK.md](AUTHENTICATED_EDITOR_FRAMEWORK.md))

## Method

Six parallel audits classified every authenticated workspace page (the
`/ecosystem/:slug/*` + superadmin routes in `App.tsx` — public `/discover`,
auth, and onboarding surfaces excluded). Each page was scored on: **family**,
**editable form?**, **GameTheme vs raw-MUI lean**, **reused shared components vs
bespoke one-offs**, **engine fit**, and **rough migration size**. ~48 surfaces.

## Headline — this is a *family* of engines, not "migrate 11 editor pages"

The single most important finding: **almost nothing is a pure editor.** Of ~48
authenticated surfaces, only **~2 are form editors** (AgentEdit — already
migrated — and the Superadmin onboarding wizard). The bulk is **lists,
detail views, and dashboards**, plus a large **genuinely-distinct** set.

| Engine fit | Count | Notes |
|---|---:|---|
| **Editor** (SchemaEditor — built) | ~2 | AgentEdit (done); Superadmin onboarding (wizard) |
| **List** (needs a SchemaList) | ~15 | the largest bucket |
| **Detail** (needs a SchemaDetail) | ~7 | |
| **Dashboard** (needs a SchemaDashboard) | ~7 | |
| **Distinct / out-of-scope** | ~17 | canvas/studio/chat/viewer/diagnostic + Settings |

Three consequences for the map:

1. **The framework is a family on one shared foundation** — `SchemaEditor` +
   `SchemaList` + `SchemaDetail` + `SchemaDashboard`, all sharing the schema /
   visibility / validation / **agent-interaction** contract. The editor alone
   migrates ~2 pages; the *foundation* is what scales.
2. **The editor engine's biggest reuse is inside list pages.** Many lists embed
   a create/edit **modal** (admin users/invites/ecosystems, social, conversations,
   MCP registry install). Those modals are `SchemaEditor`-in-a-`GameDialog` — so
   the editor composes into the list engine. High-leverage: build editor + list,
   get the modal-forms for free.
3. **GameTheme debt is smaller than feared.** Most lists/dashboards are *already*
   heavily `Game*`-themed. The real consistency win is **shared structure + the
   agent contract**, not re-skinning. Raw-MUI debt concentrates in a handful
   (Settings tabs, the onboarding wizard, a few admin DataGrids).

## The latent engines already exist (as scattered primitives)

Each "new" engine is mostly **consolidation**, not greenfield — the pieces are
already present, duplicated per page:

- **Shell:** `DiscoveryPageHeader` (near-universal), `AuthenticatedEditorPage` /
  `AuthenticatedSectionCard`.
- **List:** `GameDataTable`, `GameSearchFilterPanel`, `GamePaginationControls`,
  `ViewModeToggle`, `GameCard` grids — re-wired ad hoc on ~15 pages.
- **Dashboard:** `GameMetricCard`, `GameStatsGrid`, `GameChartCard`,
  `GameLeaderboardCard`, `GamePanel` tabs.
- **Detail:** `AuthenticatedSectionCard`, `GameChip` lists, hand-rolled
  key-value layouts.
- **Modal forms:** `GameDialog` + bespoke form bodies → the `SchemaEditor` slot.

A `SchemaList`/`SchemaDetail`/`SchemaDashboard` would absorb these into a
declarative, agent-legible contract rather than re-assembling them per page.

## Classification (grouped by engine fit)

### Editor (SchemaEditor — built)
| Page | GameTheme | Size | Note |
|---|---|---|---|
| AgentEditPage | mixed | — | **done** (reference consumer) |
| SuperadminEcosystemOnboardingPage | low | L | multi-step wizard; needs step/draft support in the engine |

### List (needs SchemaList)
| Page | GameTheme | Size | Note |
|---|---|---|---|
| AgentsPage | high | M | tabs + filters + memory batch loader |
| MyEcosystemsPage | high | M | search/role/status + pagination |
| TasksPageEnhanced | high | M | bulk actions + WebSocket |
| WorkflowsListPage | high | M | templates tab + publish/fork/version |
| MemoriesPage | high | M | search/filter + detail dialog |
| ConversationsPage | high | L | create-multi-agent modal + export/rename |
| SocialFeedPage | high | M | composer + reactions (feed) |
| SocialRoomsPage | mixed | S | tab filter + grid |
| MCPServersPage | high | M | list + inline detail rollup |
| ActivityPage | high | M | trace-correlated feed + scope tabs |
| ContentPage | low | S | sidebar + tab router |
| VectorDBPage | mixed | L | 2300-LOC docs tab, upload, vector search |
| EcosystemAdminUsersPage | mixed | M | DataGrid + role/remove **modals** |
| EcosystemAdminInvitesPage | mixed | S | invites + resend/revoke |
| SuperadminEcosystemsPage | mixed | M | CRUD + API-key **modal** |

### Detail (needs SchemaDetail)
| Page | GameTheme | Size | Note |
|---|---|---|---|
| AgentViewPage | high | L | multi-source data + lifecycle |
| TaskDetailPage | mixed | M | key-value layout + exec history |
| PostDetailPage | high | M | comment threads + edit |
| SuperadminUsersPage | mixed | L | 4-tab detail **modal** |
| GlossaryPage | high | M | term drawer + hierarchy |
| OntologyPage | high | M | entity panel + subtabs |
| MemoryMetricsPage | mixed | S | stat tiles + breakdowns |

### Dashboard (needs SchemaDashboard)
| Page | GameTheme | Size | Note |
|---|---|---|---|
| AgentStatsPage | high | M | dynamic metric selection |
| EcosystemScoreboardPage | high | M | dual leaderboards |
| TasksDashboardPage | mixed | M | tabs + charts + drawer |
| AgentialWorkflowsDashboard | high | M | quota cards + tabs |
| MonitoringPage | high | L | WebSocket multi-panel |
| CostAnalyticsPage | high | M | charts + tables |
| NotificationsPage | high | M | clustering + sticky detail panel |

### Distinct / out-of-scope (leave on bespoke; do NOT force into the framework)
| Page | Why |
|---|---|
| SettingsPage | meta-editor, 35+ domain tabs — **Phase 2**: individual tabs could become schema editors |
| WorkflowBuilderPage | ReactFlow visual canvas + Zustand |
| SchemaVisualizerPage | ReactFlow schema canvas |
| DesignStudioPage | multi-panel design studio |
| ChatPage / ConversationChatPage / ConversationViewerPage | realtime chat / message-windowed viewer |
| TimelinePage | ReactFlow TimelineCanvas wrapper |
| TracePage | span waterfall viewer |
| InsertTokensPage | bespoke "arcade" donation UI |
| AdminIntegrityPage | diagnostics console |
| MCPRegistryPage | install dialogs (the install form could reuse the editor modal) |
| OperatingModesPage | read-only viewer |
| DashboardPage | thin wrapper over DashboardView |
| EcosystemConsentConditionsPage / AdminConsentConditionsPage | read-only condition tables |
| ThemeQAPage | theme QA/diagnostic tool |

## Sizing

- **In scope for the framework family:** ~31 pages (2 editor + 15 list + 7
  detail + 7 dashboard).
- **Distinct / leave alone:** ~17 (canvas/studio/chat/viewer/diagnostic +
  Settings as a Phase-2 special).
- **Rough effort of the in-scope set:** ~5 **L** (VectorDB, Conversations,
  AgentView, Monitoring, SuperadminUsers, onboarding wizard), ~20 **M**, ~6 **S**.
  But because each engine consolidates *existing* shared primitives, the cost is
  front-loaded into **building 3 more engines well**, after which per-page
  migrations are mostly schema authoring (S–M).

## What this means for the map

Scope the map as **a 4-engine family on one shared foundation**, not a list of
page migrations:

1. **Foundation (lock now):** schema/visibility/validation (done for editor) +
   the **agent-interaction contract** (introspect / drive / propose) + the
   field/column-type registry — shared by all four engines.
2. **Engines:** `SchemaEditor` (built) → `SchemaList` (biggest payoff, ~15
   pages + powers list-modal editors) → `SchemaDashboard` (~7, mostly
   consolidation) → `SchemaDetail` (~7).
3. **Sequence:** build `SchemaList` next (it unlocks the largest bucket and
   composes with the editor for modal forms), proving the foundation generalises
   beyond editors; then dashboard, then detail; migrate demand-pulled within
   each.
4. **Explicitly out:** the ~17 distinct surfaces. Settings is its own Phase-2
   track (decompose tabs into schema editors), not part of this family.
