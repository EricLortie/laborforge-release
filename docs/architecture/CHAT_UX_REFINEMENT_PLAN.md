# Chat UX Refinement & Capability-Derived Controls — Plan

**Status:** IN PROGRESS — Phases 1–7 implemented · **Started:** 2026-06-18

> **Progress (2026-06):** all seven phases landed.
> - Phase 1+2 — composer consolidation + `GameRadialMenu` ([#1026])
> - Phase 3 — modality resolver + registry + endpoints ([#1030]); surface-gate column fix ([#1044])
> - Phase 4 — launchpad + per-agent `start_experience` + mode-on-pick ([#1035])
> - Phase 5 — `job_policy` / `capability_policy` runtime enforcement, opt-in flag ([#1037])
> - Phase 6 — per-message model/mode attribution ([#1040])
> - Phase 7 — `workflow_policy` enforcement + docs/cleanup (this branch)
>
> **Remaining follow-ups (not blocking):** session-intent *unification* (collapse the four mode
> concepts — `presentationMode` / `displayMode` / voice / operating mode — into one launch+inline
> control; needs browser verification); and ensuring the live SSE chat path always populates
> `model_used` / `operating_mode` into message metadata so the attribution chips are always present.

[#1026]: https://github.com/EricLortie/laborforge/pull/1026
[#1030]: https://github.com/EricLortie/laborforge/pull/1030
[#1035]: https://github.com/EricLortie/laborforge/pull/1035
[#1037]: https://github.com/EricLortie/laborforge/pull/1037
[#1040]: https://github.com/EricLortie/laborforge/pull/1040
[#1044]: https://github.com/EricLortie/laborforge/pull/1044

> Refine the chat composer and conversation-start experience for launch, built
> entirely on GameTheme components (existing / modified / new), with the
> video-game-UX pizazz GameTheme is for. The defining idea: **the controls a
> user sees are derived from what the agent can actually do** — its capabilities,
> operating modes, and jobs — surfaced through a radial "spin-out" command
> control on the composer and a capability-tile launchpad on the start screen.

Builds directly on the prior ideation (composer consolidation + launchpad +
per-agent start toggle). This plan grounds those in the real platform and adds
the infra to make them work consistently. Sibling docs:
[OPERATING_MODES_EXPANSION.md](OPERATING_MODES_EXPANSION.md),
[CAPABILITY_BASED_TOOL_SURFACING.md](CAPABILITY_BASED_TOOL_SURFACING.md),
[ENTITY_SERVICE_PATTERN.md](ENTITY_SERVICE_PATTERN.md).

---

## 1. Problem

Two launch-blocking UX gaps, plus an infra gap they expose:

1. **The composer doesn't fit mobile.** [GameChatInput.tsx](../../frontend/src/components/game-chat/GameChatInput.tsx)
   is one non-shrinking flex row — `[image][file] · textarea · [voice][video] · modeSlot · voiceSlot · send` —
   with no responsive collapse. The `OperatingModeSelector` renders a `nowrap`
   text label and `voiceSlot` is three controls, so on a phone the clusters eat
   ~330px before the textarea gets anything. `density="compact"` is sidebar-only
   and only shrinks padding, never the control count.
2. **The conversation-start screen is empty.** [GameChatContainer.tsx:1033](../../frontend/src/components/game-chat/GameChatContainer.tsx)
   renders just a heading + one line — no starters, no modality choice. Yet the
   platform already has four disjoint "mode" systems (`presentationMode`,
   `ChatDisplayMode`, voice mode, operating modes) that are never surfaced at the
   start, and conversations are created with a hardcoded `modality:'text'` and
   **no mode passed at creation** (mode is only set post-hoc via `PUT`).
3. **"A mode locks in different jobs" isn't wired.** The data model supports it
   (`OperatingMode.job_policy = {allowed_job_categories}`) and the modes API
   exposes it, but **no runtime code reads it** (verified: every `job_policy`
   consumer is authoring/serialization/versioning or the separate
   lifecycle-restrictions path — nothing in `graph_factory`, the mode resolver,
   or any job/tool resolver). Today a mode narrows only the **tool surface** and
   **prompt posture**. Making mode→jobs real is net-new enforcement.

The opportunity: a platform with *many differently-configured agents* can do
something single-assistant products can't — **derive the chat UI from the
agent's own config**. That's the through-line here.

---

## 2. Goal & principles

1. **Config-derived controls.** The composer's radial actions and the start
   screen's tiles are generated from the agent's real capabilities / granted
   operating modes / assigned jobs — never a hardcoded list, never a dead tile.
2. **One command surface, GameTheme-native.** Replace the crowded button row with
   the existing radial "spin-out bubbles" control ([RadialMenu](../../frontend/src/components/layout/RadialMenu.tsx)),
   promoted into the GameTheme system. Pizazz + decluttered input in one move.
3. **One "session intent."** Collapse the four mode concepts into a single
   "how do you want to work with this agent" choice, made at launch and
   adjustable inline — set **at conversation creation**, not post-hoc.
4. **Everything on GameTheme components** (existing / modified / new), per the
   always-on `--game-*` contract. No raw-MUI one-offs where a Game primitive fits.
5. **Honest about what's wired.** Where a policy is inert today (job/capability/
   workflow scoping), the UI tells the truth until Phase 5 makes it real.

### Hard constraints

- GameTheme always-on rule: no `theme.palette.mode` branching, all color via
  `--game-*` tokens with hex fallbacks; new primitives live in
  `components/game/` with co-located `__tests__` (per [GAME_THEME.md](../../frontend/src/components/game/GAME_THEME.md)).
- **Never show a control/tile whose backing MCP server is unconfigured or absent
  in this environment.** Intersect the agent's declared capabilities with the
  *resolved* tool surface (`ResolvedTools.surface`, [agent_resolvers.py](../../modules/snapshots/agent_resolvers.py))
  and respect the two hard gates: `required_secrets` config filter and the
  `LABORFORGE_ENV` MCP profile.
- Modes only ever **narrow**; mode availability honors `agent.settings["mode_policy"]`.
- Tenant/permission and creation gates unchanged.

---

## 3. Grounding (verified current state)

### 3.1 The radial control exists — and is the centerpiece
[RadialMenu.tsx](../../frontend/src/components/layout/RadialMenu.tsx) is a generic,
controlled "popup that spins out bubbles": `RadialMenuOption` =
`{id, icon, label, description?, color?, disabled?, badge?, onClick, subOptions?}`
(nested wheels supported); `RadialMenuProps` = `{options, open, onClose, anchorEl,
radius?, optionSize?, animationDuration?}` (RadialMenu.tsx:34-64). Staggered arc
animation (responsive arc: fans up-right on mobile, right on desktop), Portal +
backdrop, viewport clamping. Used today only by
[PublicChatLauncher.tsx](../../frontend/src/components/public/PublicChatLauncher.tsx),
with reusable option factories in
[chatLauncherModeOptions.tsx](../../frontend/src/components/chat-launcher/chatLauncherModeOptions.tsx).
**Caveats to fix:** it uses MUI palette tokens (not `--game-*` — GAME_THEME.md
lists it as still-to-migrate), lives under `components/layout/` not
`components/game/`, and labels only show on hover (a touch concern).

### 3.2 GameTheme inventory & gaps
Rich primitive set ([GAME_THEME.md](../../frontend/src/components/game/GAME_THEME.md)):
`GameCard` (interactive/selected — tile candidate), `GamePrimaryActionCard` /
`GamePrimaryAgentCTA` (hero CTA), `GameSwitch` (toggle), `GameChip`,
`GameMenu`/`GamePopover` (anchored overflow), `GameDialog` (fullscreen via size),
`GameTooltip`, `GameTextArea`, plus `animations.ts` (framer-motion variants:
`staggerContainer`, `scale`, `slide*`, `spin`). **Gaps:** no bottom-sheet, no
`GameFab`/`GameSpeedDial`, and no radial in the `game/` namespace. The composer is
theme-compliant but primitive-light: raw `textarea` (not `GameTextArea`), raw
`IconButton`s (not a game primitive — none exists for icon buttons),
`SlashCommandChip` (not `GameChip`). It exposes `modeSlot` / `voiceSlot` /
`contextFooterSlot` — clean injection points for the radial.

### 3.3 Capabilities (two systems — don't conflate)
- **Agent capability taxonomy** — `category.action` strings (e.g.
  `media.generate_image`, `knowledge.web_search`, `web.browse`, `content.search`)
  defined in [capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml),
  stored on `Agent.capabilities` (JSONB). **This drives the tiles.**
- **Provider `Capability` enum** ([capability_system.py:16](../../modules/providers/capability_system.py)) —
  model-level (`VISION`, `IMAGE_GEN`, `DELIBERATION`, …). Plumbing, not what
  agents are configured with. The one bridge: `DELIBERATION` /
  `"multi_model_deliberation"` / `"fusion"` appears in `agent.capabilities` to grant
  the OpenRouter Fusion panel.

Capability resolution is currently a **passthrough** (no ecosystem cascade —
[agent_resolvers.py](../../modules/snapshots/agent_resolvers.py)), so an agent's
capability list is exactly its row. But capabilities only *imply* tools; the real
surface is `compute_effective_tool_policy` ([effective_tool_policy.py](../../modules/tools/effective_tool_policy.py)),
which is **job-first** (capabilities → auto-assigned jobs → `tool_policy.always_include`).
So tiles must be cross-checked against the resolved surface, not the raw list.

### 3.4 Operating modes & jobs (what's actually wired)
- **Wired:** `tool_policy.allowed_tools` (strict modes intersect the surface) +
  `prompt_addition` + `enforcement`. Resolution: `resolve_operating_mode` →
  `scope_tools_to_mode` ([operating_mode_resolver.py](../../modules/conversations/operating_mode_resolver.py)),
  applied in `graph_factory._get_agent_tools`.
- **Inert (authored/persisted/API-exposed but no runtime reader):**
  `job_policy`, `capability_policy`, `workflow_policy`, `skill_slugs`,
  `model_tier` (verified by grep). Parked in OPERATING_MODES_EXPANSION Wave B/D.
- **Jobs are capability bundles, not runnable actions.** `JobTemplate/Release/
  Install/AgentJobAssignment` grant tools + scheduled tasks; there is **no
  "agent runs JobTemplate X from chat" primitive**. `trigger_job` pokes
  `ScheduledTask` rows (a different namespace). Scheduling is Celery-Beat fan-out.
- **Mode is set post-hoc:** `PUT /api/conversations/{slug}/operating-mode`
  ([conversations.py:3919](../../modules/api/conversations.py)); nothing passes a
  mode at creation. Per-agent default exists only in the backend resolver
  (`agent.settings["mode_policy"]["default"]`), never surfaced in the UI.

---

## 4. Target architecture

### 4.1 `GameRadialMenu` — the composer command surface
Promote [RadialMenu](../../frontend/src/components/layout/RadialMenu.tsx) into
`components/game/GameRadialMenu.tsx`: migrate colors to `--game-*` (keep the MUI
fallback for `PublicChatLauncher` during transition or migrate it too), add an
always-visible-label affordance for touch, optionally re-base the animation on
`animations.ts` variants. At rest the composer becomes **field + radial FAB ("+")
+ mic↔send swap**; tapping the FAB spins out bubbles for attach-image, attach-file,
voice, tools, mode, slash-commands — the long tail leaves the input row. Inject via
the existing `modeSlot` (or a new `controlSlot`). Reuse the `chatLauncherModeOptions`
factory pattern for building `RadialMenuOption[]`.

### 4.2 Capability → modality registry (shared)
One mapping table (capability string → `{icon, label, mode?, presentationMode?,
tile?}`) consumed by **both** the radial bubbles and the launchpad tiles. Backed
by a new **effective-modality resolver/endpoint** that returns "what can this
agent actually do right now" = `Agent.capabilities` ∩ `ResolvedTools.surface` ∩
env/config gates, plus the DELIBERATION/fusion check and (when a mode is active)
intersection with the mode's `capability_policy`. This is the single source of
truth for which controls render. Anchor map (from the taxonomy):

| Tile / bubble | Capability | Sets |
|---|---|---|
| Deep research | `knowledge.web_search` / `web.browse` | research operating mode |
| Generate image | `media.generate_image` | — |
| Analyze image / OCR | `media.analyze_image` / `media.extract_text` | attach + vision |
| Document / RAG | `content.search`/`.read`/`.summarize` | — |
| Voice | platform voice + audio model caps | `presentationMode` voice |
| Ask a panel | `multi_model_deliberation` (fusion) | deliberation |
| Run a task | workflow / scheduled-task (see §4.5) | task-shaped mode |

### 4.3 Conversation-start launchpad
Per-agent `agent.settings["start_experience"]` = `"text" | "launchpad"`
(JSONB; same pattern as `mode_policy`, no migration), resolved
agent → ecosystem → platform (mirror `default_mode_for_agent` +
`get_operating_modes_config`). Edited in [UserExperienceTab.tsx](../../frontend/src/components/agents/tabs/UserExperienceTab.tsx)
(where "Default streaming mode" is already stubbed). `launchpad` renders
`GameCard` tiles (or a radial variant) from the effective-modality registry;
`text` renders the composer with a few dismissible `GameChip` starters. Either
way it injects through the already prop-threaded `emptyState` slot. **Picking a
tile sets `operating_mode` + `presentationMode` at creation** (see §4.4).

### 4.4 Thread session intent into creation
Extend `createTenantConversation` / `createPublicConversation`
([useGameChat.ts](../../frontend/src/components/game-chat/useGameChat.ts)) and the
backend create path to accept an initial `operating_mode` (and presentation mode),
so turn one is already in the right mode — closing the post-hoc-only gap. The
inline mode bubble continues to use the existing `PUT` for mid-conversation changes.

### 4.5 Make "mode locks jobs" real (infra)
Wire the inert `OperatingMode` policies into runtime, mirroring how `tool_policy`
is enforced today:
- `job_policy.allowed_job_categories` → filter the resolved job stack in
  `_resolve_job_stack_tool_policy` / `compute_effective_tool_policy`.
- `capability_policy.allowed_capabilities` → clamp capability→tool expansion in
  `graph_factory`.
- `workflow_policy` → scope workflow availability.
Honor "modes only narrow." Gate behind an enforcement flag and test heavily — this
is behavior-changing. **"Run a task" tile:** map to **workflows** (which *are*
invokable) or a scheduled-task trigger; a true on-demand JobTemplate runner is
net-new and out of scope unless explicitly prioritized.

---

## 5. GameTheme component plan (existing / modified / new)

| Component | Status | Role |
|---|---|---|
| `RadialMenu` → **`GameRadialMenu`** | **modify + promote** | composer command surface; move to `components/game/`, `--game-*` tokens, touch labels, `__tests__` |
| `GameChatInput` | **modify** | inject radial; mic↔send swap; responsive collapse; migrate raw `textarea`→`GameTextArea`, `SlashCommandChip`→`GameChip` |
| `GameCard` (`interactive`/`selected`) | **reuse** | launchpad tiles |
| `GamePrimaryActionCard` / `GamePrimaryAgentCTA` | **reuse** | hero "start" CTA |
| `GameSwitch` | **reuse** | per-agent `start_experience` toggle in `UserExperienceTab` |
| `GameChip` | **reuse** | starter chips, active-mode/model indicators |
| `GameMenu` / `GamePopover` | **reuse** | desktop overflow / mode popover fallback |
| `GameDialog` | **reuse** | mobile fullscreen launchpad if needed |
| `animations.ts` | **reuse** | radial stagger / tile entrance |
| **`GameIconButton`** | **new (small)** | the composer's attach/voice/send icons (no game icon-button primitive exists; composer uses raw `IconButton`) |
| **`GameBottomSheet`** | **new (optional)** | only if a sheet is preferred over the radial on mobile; the radial likely removes the need |

Every new/modified primitive follows the GAME_THEME.md authoring contract
(transient `$props`, `--game-*` + hex fallback, agent `data-*` attrs, `__tests__`).

---

## 6. Phases (each independently shippable & revertable)

- **Phase 0 — this plan.**
- **Phase 1 — Composer consolidation (launch blocker, direction-independent).**
  Responsive collapse + mic↔send swap + pass `isMobile` into `GameChatInput`;
  migrate raw elements to Game primitives (`GameTextArea`, `GameChip`, new
  `GameIconButton`). Mobile text field reclaims the majority of the row.
- **Phase 2 — `GameRadialMenu`.** Promote/migrate RadialMenu; wire it as the
  composer's spin-out command control (the pizazz). Reuse the option factories.
- **Phase 3 — Effective-modality resolver + registry.** Backend endpoint
  ("what can this agent do now" = capabilities ∩ resolved surface ∩ gates) +
  shared capability→modality map; a "modes allowed for agent" endpoint
  (none exists today — compute via `is_mode_allowed_for_agent`).
- **Phase 4 — Launchpad + start_experience + mode-at-creation.** `GameCard`
  tile launchpad from the registry; per-agent toggle in `UserExperienceTab`;
  thread `operating_mode`/`presentationMode` into conversation creation.
- **Phase 5 — Wire mode→jobs/capabilities/workflows enforcement.** Make the
  inert `OperatingMode` policies real (flag-gated, tested); surface "this mode
  scopes these jobs" in the launcher/mode picker.
- **Phase 6 — Session-intent unification & polish.** Collapse the four mode
  concepts into one launch/inline choice; optional "Run a task" tile via
  workflows; active-mode/model labels on the composer (and ideally messages).
- **Phase 7 — Docs, tests, cleanup.** Update GAME_THEME.md (radial promoted) and
  OPERATING_MODES_EXPANSION.md (policies wired); stories for new primitives.

---

## 7. Cross-cutting contracts

- **No dead controls.** Every bubble/tile is gated by the effective-modality
  resolver (capabilities ∩ resolved surface ∩ env/config). 
- **GameTheme-native.** All new/modified UI on `--game-*`; new primitives in
  `components/game/` with tests.
- **Mobile.** Radial is the overflow; tap targets reach 44/48px via padding (not
  icon size); mic↔send swap; never hide a primary action on first keystroke.
- **Truthful modes.** Until Phase 5, the launcher reflects tool-scoping only;
  after, it reflects job/capability/workflow scoping too. "Modes only narrow."
- **Tenant/permissions** unchanged; mode availability honors `mode_policy`.

---

## 8. Non-goals

- No new export/wire formats; no forcing versioning onto runtime data.
- No generic on-demand JobTemplate runner (map "task" to workflows/scheduled
  tasks) unless explicitly prioritized later.
- No renaming of user-facing verbs.
- Not migrating every raw-MUI usage in the chat stack — only what the composer
  and launchpad touch.

---

## 9. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Radial token migration breaks its one consumer (`PublicChatLauncher`) | Keep MUI fallbacks during transition or migrate both in Phase 2; snapshot/visual test |
| `job_policy` enforcement is behavior-changing | Flag-gated rollout, heavy tests, "only narrow" invariant, per-ecosystem opt-in first |
| Capability passthrough → tiles that look available but have no tool | Always intersect with `ResolvedTools.surface` + config/env gates (Phase 3 resolver) |
| Touch users can't read radial labels | Always-visible labels / larger bubbles on `down('md')` |
| Composer is shared by many surfaces (conversation-view, public, sidebar, embed) | Phase 1 keeps the `density` contract; verify each surface |

---

## 10. Acceptance criteria

1. On a phone, the text field gets the majority of the composer row; every
   secondary control is reachable via the radial.
2. Radial bubbles and launchpad tiles are derived from the agent's config and
   never show a capability whose tool surface is absent.
3. Conversation-start honors per-agent `start_experience`; picking a launch tile
   sets the mode **at creation**.
4. Selecting an operating mode actually scopes jobs/capabilities/workflows at
   runtime (Phase 5), not just tools.
5. All new/changed UI is GameTheme-native; `GameRadialMenu` lives in
   `components/game/` with tests.

---

## 11. Open questions

- Radial for the composer only, or also as a flashy empty-state launcher variant?
  (Lean: radial = composer controls; `GameCard` tiles = start screen.)
- Implement real on-demand job execution, or map "task" to workflows? (Lean:
  workflows.)
- Ship `job_policy` enforcement platform-wide or behind a per-ecosystem flag
  first? (Lean: flag first.)
- Do we build `GameBottomSheet`, or does the radial fully remove the need?

---

## References

Code anchors: [RadialMenu.tsx](../../frontend/src/components/layout/RadialMenu.tsx),
[chatLauncherModeOptions.tsx](../../frontend/src/components/chat-launcher/chatLauncherModeOptions.tsx),
[GameChatInput.tsx](../../frontend/src/components/game-chat/GameChatInput.tsx),
[GameChatContainer.tsx](../../frontend/src/components/game-chat/GameChatContainer.tsx),
[useGameChat.ts](../../frontend/src/components/game-chat/useGameChat.ts),
[UserExperienceTab.tsx](../../frontend/src/components/agents/tabs/UserExperienceTab.tsx),
[GAME_THEME.md](../../frontend/src/components/game/GAME_THEME.md),
[capability_taxonomy.yaml](../../imports/packages/platform/system/capability_taxonomy.yaml),
[capability_system.py](../../modules/providers/capability_system.py),
[agent_resolvers.py](../../modules/snapshots/agent_resolvers.py),
[effective_tool_policy.py](../../modules/tools/effective_tool_policy.py),
[operating_mode_resolver.py](../../modules/conversations/operating_mode_resolver.py),
[_models_core.py](../../modules/_models_core.py) (`OperatingMode` ~9201, `Agent` ~728),
[conversations.py](../../modules/api/conversations.py) (`set_conversation_operating_mode` ~3919),
[jobs.py](../../modules/api/jobs.py) (`get_agent_job_stack` ~1236).
Docs: [OPERATING_MODES_EXPANSION.md](OPERATING_MODES_EXPANSION.md),
[CAPABILITY_BASED_TOOL_SURFACING.md](CAPABILITY_BASED_TOOL_SURFACING.md),
[AGENT_MODES_AND_RESUMPTION_KEYSTONE.md](AGENT_MODES_AND_RESUMPTION_KEYSTONE.md).
