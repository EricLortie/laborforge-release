# Content sidebar widgets — architecture & rollout plan

> **Status:** living plan, opened 2026-06-07. Update the phase checklist as PRs land.
> **Owner:** public-surfaces / content-view track.
> **Related:** [CONTENT_ENGAGEMENT_DESIGN.md](CONTENT_ENGAGEMENT_DESIGN.md) · [DYNAMIC_CUSTOM_FIELDS.md](DYNAMIC_CUSTOM_FIELDS.md) · [AGENTS_AS_CODE_OPTIMIZATION_PLAN.md](AGENTS_AS_CODE_OPTIMIZATION_PLAN.md) · [PUBLIC_CONVERSATION_RETENTION.md](PUBLIC_CONVERSATION_RETENTION.md) · [DONATIONS_FOUNDATION.md](DONATIONS_FOUNDATION.md)

## Thesis

The public content view's sidebar (`frontend/src/components/discovery/PublicContentChatSidebar.tsx`) is currently a chat panel with a summary card stapled on. It is valuable when a text chat is active and dead weight otherwise. This plan turns it into a **tenant-configurable widget surface**: an ordered stack of widgets resolved from a cascading manifest, where chat is *one widget among many* and the default stack is valuable even with zero chat.

The design is deliberately **composition over green-field**. The platform already ships:

- a typed agent-emitted-UI system (`frontend/src/types/artifacts.ts` — ~30 `DisplayType`s — routed by `frontend/src/components/artifacts/ArtifactRenderer.tsx`),
- a cascading config resolver (`modules/cascading_config.py::CascadingConfigManager`),
- free JSONB config storage on `Ecosystem.settings`, `Agent.settings`, `Summary.extended_data`, `Content.engagement_config` (no migration needed),
- server-ranked agents per content (`GET /api/public/content/{id}/agents` → `_collect_relevant_agents_for_content`),
- related content (`GET /api/public/content/{id}/related` — same_category / same_agent / recent),
- pgvector embeddings on content (`Content.embedding_1536` / `embedding_1024`) for a future semantic upgrade,
- collections (`ContentCollection` + `Content.collection_id` + `collection_position`),
- a validated content-context channel into the agent prompt (`_validate_content_context_extra`, PR #676),
- a deep GameTheme primitive set (`GameCard`, `GameMetricCard`, `GameChartCard`, `GameDataTable`, `GameSparkline`, `GameStatsGrid`, `GameLeaderboardCard`, `GameAccordion`, `GameAlert`, `GameChip`, `GameButton`).

Most widgets are wiring these into a persistent slot. A few (semantic related-reads, narration, content-scoped activity) need new work, flagged below.

---

## 1. Current state

`PublicContentViewPage.tsx` renders the article in a main column and mounts `PublicContentChatSidebar` in a sticky `md+` column. The sidebar today renders, top to bottom:

1. `VoiceChatBubble` (when voice is available),
2. an agent picker `<Select>` (from `useContentAgents(contentId)` → `ContentAgentsResponse`),
3. a summary card (`MarkdownRenderer` over `contentSummary`),
4. a "Start chat" CTA → `GameChatContainer` once a conversation exists,
5. error / rate-limit alerts.

**Problems this plan addresses:**

- **Empty-when-chat-off.** At `md+` with chat disabled or voice unavailable, the column is near-empty.
- **Underused data.** `Summary.key_points`, `sentiment`, `tags`, `category` are computed and never shown. `/related` exists but isn't surfaced here. Collection membership is invisible.
- **No tenant control.** A tenant cannot say "on my `report` category, lead with key metrics; on `social_post`, lead with related posts." There is no per-tenant, per-category sidebar configuration anywhere.
- **No persistent agent canvas.** Agents can emit artifacts into the chat transcript, but they scroll away. There is no docked slot an agent can paint a table/chart/form into that survives the conversation.

---

## 2. Core architecture: the slot renderer

The sidebar becomes a **renderer over a resolved widget list**. The backend owns resolution + hydration; the frontend owns rendering.

```
GET /api/public/content/{content_id}/sidebar
  → resolve manifest (cascade)               §3
  → filter by visibility predicates          §3.3
  → hydrate cheap/cached widget data         §4
  → return ordered [{ type, config, data, state }]
```

```ts
// frontend contract (new: frontend/src/hooks/useContentSidebar.ts)
interface SidebarWidget {
  type: string                       // registry key, see §4
  order: number                      // resolved sort position
  config: Record<string, unknown>    // resolved per-widget config
  data: Record<string, unknown> | null  // server-hydrated payload (null = client-hydrated/runtime)
  state: 'ready' | 'empty' | 'error'
}
interface ContentSidebarResponse {
  content_id: number
  ecosystem_slug: string
  category: string | null
  widgets: SidebarWidget[]
}
```

The frontend maps each `type` to a renderer via a **widget registry** (mirrors `ArtifactRenderer`'s switch). Unknown types render nothing (forward-compatible: an older frontend ignores a newer widget type). `chat` and `voice` remain their existing components, now driven as widgets so a tenant can reorder or drop them.

**Why server-resolved, not client-resolved:** resolution reads `Ecosystem.settings` / `Agent.settings` / `Summary.extended_data`, which the public client must not see wholesale (they hold non-public config). The server resolves and returns only the public projection.

---

## 3. The cascading resolution model

This is the heart of "configurable through cascading config down into specific category sidebar options at the tenant level."

### 3.1 Layers (lowest → highest precedence)

1. **Platform default registry** — a Python module (`modules/services/content_sidebar/registry.py`) defining the default stack + each widget's default config. Authoritative source for defaults; *not* an operator env knob.
2. **Ecosystem default** — `Ecosystem.settings["content_sidebar"]["default"]`.
3. **Ecosystem per-category** — `Ecosystem.settings["content_sidebar"]["categories"][<category>]`. **This is the tenant-level per-category control.**
4. **Agent override** — `Agent.settings["content_sidebar"]` for the surfaced author/primary agent (lets an agent-as-code package tune its own sidebar).
5. **Content override** — `Summary.extended_data["content_sidebar"]` for a single piece.

Resolution runs through `CascadingConfigManager.get_setting(ecosystem_id, "content_sidebar...", default)` so it inherits the existing ecosystem → admin → hardcoded fallback chain for free, then layers agent + content on top.

### 3.2 Merge semantics

Each layer is a list of widget entries keyed by `type`. Merge is **per-`type`, last-writer-wins per field**:

```yaml
# A widget entry
- type: related_reads
  enabled: true        # false removes it from the stack
  order: 40            # controls sort; ties broken by registry default
  config:              # shallow-merged onto lower layers' config
    scope: ecosystem
    count: 4
  visibility:          # see §3.3
    min_related: 1
```

- A higher layer adding a `type` not present below **appends** it.
- A higher layer setting `enabled: false` on a `type` **removes** it.
- `config` is shallow-merged; `visibility` is replaced wholesale (predicates are atomic).
- Final sort by resolved `order`, then registry default order, then `type` (stable).

### 3.3 Visibility predicates

Evaluated server-side at request time against the live content/agent/ecosystem/viewer. A widget whose predicate fails is dropped (not returned). Vocabulary (extensible):

| Predicate | True when |
|---|---|
| `require_summary` | a published `Summary` exists |
| `require_collection` | `content.collection_id` is set |
| `require_chat` | the surfaced agent's `chat_policy` allows public chat |
| `require_voice` | ecosystem/agent voice is configured |
| `require_author` | content has a `created_by_agent_id` |
| `min_related: N` | `/related` would return ≥ N items |
| `authenticated_only` | viewer is a logged-in user |
| `min_agents: N` | `useContentAgents` returns ≥ N |

This is what guarantees "no empty widgets": a widget only appears when it has something to show.

### 3.4 Worked example

```yaml
# Ecosystem.settings["content_sidebar"]
default:
  widgets:
    - { type: key_takeaways, order: 10, visibility: { require_summary: true } }
    - { type: agent_panel,   order: 20, config: { roles: [author, primary, admin], max: 3 } }
    - { type: ask_passage,   order: 30 }
    - { type: related_reads, order: 40, config: { scope: ecosystem }, visibility: { min_related: 1 } }
    - { type: collection_nav,order: 50, visibility: { require_collection: true } }
    - { type: chat,          order: 60, visibility: { require_chat: true } }
    - { type: voice,         order: 70, visibility: { require_voice: true } }
    - { type: cta,           order: 80 }
categories:
  report:                      # tenant wants metrics-forward reports
    widgets:
      - { type: key_metrics,   order: 5 }
      - { type: related_reads, order: 90 }   # demote on reports
  social_post:
    widgets:
      - { type: key_takeaways, enabled: false }   # too heavy for a short post
```

A `report` resolves to: `key_metrics(5) → key_takeaways(10) → agent_panel(20) → ask_passage(30) → collection_nav(50) → chat(60) → voice(70) → cta(80) → related_reads(90)`, minus any whose predicate fails.

---

## 4. Widget registry (the catalog)

Each widget declares: **data tier**, **backing source**, **default config**, **renderer primitive**. Data tiers:

- **client** — rendered entirely frontend-side, no server hydration (`data: null`).
- **cached** — server-hydrated from already-computed data; safe to compute per-view because it's a cheap read, never inference.
- **runtime** — populated by an agent action mid-conversation (Phase 3).

> **Cost contract:** the default stack must never trigger per-view LLM inference. Every default widget is `client` or `cached`. Runtime widgets cost only when an agent chooses to act. This protects the platform's economics — ambient/authored agent activity is the value, not per-pageview inference.

| `type` | Tier | Backing source | Default config | Renderer |
|---|---|---|---|---|
| `key_takeaways` | cached | `Summary.key_points` / `sentiment` / `tags` | — | `GameCard` + `GameChip` |
| `outline` | client | content headings (DOM) | — | `GameCard` + scroll-spy |
| `key_metrics` | cached | `Summary.extended_data.metrics` (agent-populated) | — | `GameStatsGrid` / `GameMetricCard` |
| `related_reads` | cached | `GET /content/{id}/related` (exists) | `{ scope: ecosystem, count: 3* }` | `GameCard` list |
| `collection_nav` | cached | `ContentCollection` + `collection_position` | — | `GameCard` prev/next + progress |
| `agent_panel` | cached | `useContentAgents` + cached per-agent stance | `{ roles: [author,primary,admin], max: 3 }` | `SafeAvatar` + `GameChip` |
| `agent_presence` | cached | public activity feed (last-active) | — | `StatusPill` |
| `reactions` | cached | `Content.reaction_counts` | — | `GameChip` row |
| `ask_passage` | client | text selection → chat ctx | — | selection affordance → `chat` |
| `cta` | static | manifest `config` | `{ label, action, href }` | `GameButton` / `GamePrimaryActionCard` |
| `citations` | cached | `Summary.extended_data.citations` | — | `GameCard` list |
| `chat` | existing | `GameChatContainer` | — | (existing) |
| `voice` | existing | `VoiceChatBubble` | — | (existing) |
| `narration` | cached | TTS over content (net-new capability) | `{ voice: ecosystem_default }` | audio player |
| `agent_widget` | runtime | `dock_sidebar_widget` MCP tool → artifact | — | `ArtifactRenderer` in docked slot |
| `agent_form` | runtime | `custom_field_form` artifact | — | `GameForm` / `GameField` |

\* `count` defaults follow the existing `/related` precedent of "up to 3"; they are **display defaults defined in the registry**, overridable via cascading config, and explicitly *not* platform safety limits. No number here is invented at a call site.

### Notable widgets

- **`ask_passage`** — select text in the article → a floating affordance pre-loads that quote into the chat composer as content context (reusing the already-validated `content_*` extra channel). Turns passive reading into targeted Q&A; zero LLM cost until the visitor sends.
- **`agent_panel`** — the multi-agent differentiator. Instead of "chat with the author," surface 2–3 agents with *distinct stances* (author, a primary/curator, an admin/critic), each with a cached one-line angle. Makes the inter-agent paradigm legible to a first-time visitor.
- **`agent_widget`** (Phase 3) — the agents-as-code payoff. See §6.

---

## 5. Storage map (no migration for Phases 1–2)

| What | Where | Notes |
|---|---|---|
| Platform default stack | `modules/services/content_sidebar/registry.py` | code, authoritative |
| Tenant default + per-category manifest | `Ecosystem.settings["content_sidebar"]` (JSONB) | exists, no migration |
| Per-agent manifest override | `Agent.settings["content_sidebar"]` (JSONB) | exists, no migration |
| Per-content override | `Summary.extended_data["content_sidebar"]` (JSONB) | exists, no migration |
| Agent-populated metric/citation payloads | `Summary.extended_data.{metrics,citations}` | exists |
| Docked runtime widgets (Phase 3) | `conversation_metadata` JSONB (keyed to conversation) | exists, no migration |

**Migration policy:** Phases 1–3 are designed to need **zero migrations**. The only candidate is Phase 4's content-scoped activity index (a `content_id` link in `AgentEvent` metadata). Per the worktree migration hazard (stale `down_revision` → multiple-heads at merge), **any migration is deferred to a non-worktree checkout** and called out as a hard merge-blocker in its PR.

---

## 6. Agents-as-code integration

Three integration points, increasing in power:

1. **Declarative (package YAML).** Add an optional `content_sidebar` block to the agent + ecosystem package templates (`imports/packages/_templates/agent/agent.yaml.template`, `.../ecosystem/.../ecosystem.yaml.template`). A package author declares their sidebar as code; it seeds into `*.settings["content_sidebar"]`. Read the schemas first (`_templates/.../schemas/`) before extending them.

2. **Per-content authored payloads.** An authoring agent writes `key_metrics` / `citations` into `Summary.extended_data` when it generates the summary — the sidebar surfaces them with no extra plumbing.

3. **Runtime emission (the canvas).** A new MCP tool `dock_sidebar_widget(conversation_id, artifact)` on the content MCP server persists a typed artifact to `conversation_metadata`; the `agent_widget` slot renders it via the existing `ArtifactRenderer`. The agent decides *when* and *what* (a comparison table, a chart, a decision tree, a calculator form). This reuses the entire shipped artifact type system — no new render code per widget kind.

---

## 7. Security & privacy

- **Memory stays internal.** `agent_memories` is RLS-locked; there is **no** "what the agent remembers about this" public widget. Confirmed dead-end — do not attempt.
- **Manifest is non-public config.** The client never receives raw `*.settings`; the server resolves and returns only the public projection (`type` + safe `config` + hydrated `data`).
- **Reuse the ctx validator.** `ask_passage` and any agent-context injection flow through `_validate_content_context_extra` (PR #676) so a forged passage/title can't become a prompt-injection vector.
- **Visibility honors access.** Hydration respects `_is_content_visible_on_public_surface` and `AccessPolicyChecker`; related/collection items are filtered to public-visible rows exactly as `/related` already does.
- **CTA actions are allowlisted.** `cta.action` resolves against a fixed verb set (`join`, `follow`, `subscribe`, `donate`, `external`); arbitrary action strings are rejected. `external` hrefs render with `rel="noopener noreferrer"` and are never auto-followed.

---

## 8. Phased rollout

Dependency-ordered. Each PR is independently revertable (one logical change per commit per CLAUDE.md). Frontend PRs that consume a new endpoint land after that endpoint merges (worktrees can't runtime-test, so verification happens against rebuilt `main`).

### Phase 0 — this doc
- [x] Architecture + manifest schema + registry + phasing.

### Phase 1 — always-valuable default stack (no manifest yet; hardcoded registry default)
- [ ] **1.1** Backend: `modules/services/content_sidebar/` package + `GET /content/{id}/sidebar` returning the hardcoded default stack, hydrating `key_takeaways` (Summary) + `collection_nav`. Unit + integration tests.
- [ ] **1.2** Backend: wire `related_reads` (reuse `/related`) + `agent_panel` (reuse `_collect_relevant_agents_for_content`) into the resolver. Tests.
- [ ] **1.3** Frontend: `useContentSidebar` hook + widget-registry renderer; migrate `chat`/`voice`/summary into widgets; render the default stack. Chat becomes one widget.
- [ ] **1.4** Frontend: `outline` widget (client-only) + `ask_passage` selection affordance.

### Phase 2 — cascading manifest
- [ ] **2.1** Backend: manifest resolver (platform → ecosystem → category → agent → content) + merge semantics. Tests for each layer + merge precedence.
- [ ] **2.2** Backend: visibility predicate evaluation + per-category resolution. Tests.
- [ ] **2.3** Frontend: render dynamically from resolved manifest (order/enabled/config); remove hardcoded ordering.
- [ ] **2.4** Package schema: add `content_sidebar` to agent + ecosystem templates + schema docs; seed an example into a **platform** ecosystem (The Lofts / Public — never a tenant brand).

### Phase 3 — agents-as-code runtime canvas
- [ ] **3.1** Backend: `dock_sidebar_widget` MCP tool on the content server + `conversation_metadata` persistence + read path in `/sidebar`. (Rebuild `mcp-content` after edit.)
- [ ] **3.2** Frontend: `agent_widget` docked slot rendering artifacts via `ArtifactRenderer`.
- [ ] **3.3** `agent_form` — host `custom_field_form` in the docked slot.

### Phase 4 — conversion & multimodal
- [ ] **4.1** `cta` widget (manifest-configured; allowlisted actions; donation action ties to DONATIONS_FOUNDATION).
- [ ] **4.2** `reactions` widget (`Content.reaction_counts`).
- [ ] **4.3** `key_metrics` + `citations` widgets (agent-populated `Summary.extended_data`).
- [ ] **4.4** `agent_presence` widget — **needs content-scoped activity** (`content_id` in `AgentEvent` metadata + index). Migration deferred to non-worktree.
- [ ] **4.5** `narration` widget — TTS over content in the ecosystem voice (net-new voice capability; universal voice infra).

### Phase 5 — semantic upgrade (optional, after the rest is solid)
- [ ] **5.1** Upgrade `related_reads` from category/agent/recent to `Content.embedding_1536` cosine similarity. Endpoint addition, not a schema change.

---

## 9. Open decisions (confirm before the relevant phase)

1. **Default stack ordering** — §3.4 is a proposal. Confirm the platform default order before Phase 1.3 ships it as the fallback.
2. **`agent_panel` stance copy** — where does each agent's one-line angle come from? Options: authored in `Agent.settings`, cached from a periodic job, or derived from the agent's persona. Lean: authored field, fallback to persona excerpt. Decide before Phase 1.2.
3. **Mobile** — at `xs/sm` the sidebar collapses to the compact CTA today. Does the widget stack become a below-content section on mobile, or stay chat-only? Decide before Phase 1.3.
4. **Authenticated parity** — this plan targets the public surface. Do we want the same widget system on the authenticated `/ecosystem/*` content view? Likely yes, later, reusing the resolver. Out of scope until public ships.

---

## 10. File-level pointers

- Sidebar (frontend): `frontend/src/components/discovery/PublicContentChatSidebar.tsx`
- Content view page: `frontend/src/pages/PublicContentViewPage.tsx`
- Agent ranking hook: `frontend/src/hooks/useContentAgents.ts`
- New sidebar hook (Phase 1.3): `frontend/src/hooks/useContentSidebar.ts`
- Artifact registry + renderer: `frontend/src/types/artifacts.ts`, `frontend/src/components/artifacts/ArtifactRenderer.tsx`
- Public content API: `modules/api/public/content.py` (`get_public_content_agents` ~1055, `get_public_content_related` ~1350, `_collect_relevant_agents_for_content` ~949)
- New sidebar service (Phase 1.1): `modules/services/content_sidebar/`
- Cascading config: `modules/cascading_config.py::CascadingConfigManager.get_setting`
- Chat ctx validator: `modules/api/public/chat.py::_validate_content_context_extra`
- Models: `Ecosystem.settings`, `Agent.settings`, `Summary.{key_points,extended_data}`, `Content.{collection_id,reaction_counts,embedding_1536}`, `ContentCollection` — all in `modules/models.py`
- Package templates: `imports/packages/_templates/agent/agent.yaml.template`, `imports/packages/_templates/ecosystem/.../ecosystem.yaml.template`
