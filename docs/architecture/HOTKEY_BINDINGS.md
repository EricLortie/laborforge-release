# Hotkey Bindings — Configurable, Cascading Keyboard Shortcuts

**Status:** Design (pre-implementation)
**Owner:** Platform / Frontend
**Related:** [CASCADING configuration](#), [AUTHENTICATED_EDITOR_FRAMEWORK.md](AUTHENTICATED_EDITOR_FRAMEWORK.md), [DYNAMIC_CUSTOM_FIELDS.md](DYNAMIC_CUSTOM_FIELDS.md), [COMPOSABLE_SURFACES.md](COMPOSABLE_SURFACES.md), WebMCP (`frontend/src/webmcp/`)

---

## 1. Purpose

Give the platform a single, configurable keyboard-shortcut system that:

- ships **platform-default bindings** seeded into the admin ecosystem,
- **cascades** those defaults into every tenant ecosystem,
- lets a **tenant override** bindings for its members,
- lets an **individual user** override bindings for themselves,
- is **editable through the existing schema-driven editor** (no bespoke form),
- and **binds keys to the same named actions that WebMCP agents already invoke**, so a keypress and an agent tool-call travel one execution path.

The guiding constraint: **tie existing rails together, add as few new things as possible.** This system is ~90% reuse. The only genuinely new core abstraction is a frontend **Action Registry**; the only new UI primitive is a **key-capture field**.

---

## 2. The core idea: one Action Registry, three clients

Today there is **no** named-action registry. Roughly ten components each call
`window.addEventListener('keydown')` independently (the ⌘K spotlight, WorkflowCanvas
undo/redo, Esc-to-exit, voice push-to-talk, several modals), and WebMCP's
`UIControlBridge.executeAction(action, params)` resolves actions heuristically by
sniffing the DOM. Nothing shares a vocabulary.

The keystone of this design is a single **Action Registry**: a declared map of
`action_id → { label, scope, run }`. Three clients resolve against it:

```
                         ┌─────────────────────────────┐
                         │       ActionRegistry         │   ← NEW (the one core addition)
                         │  action_id → {label,scope,run}│
                         └─────────────────────────────┘
                            ▲            ▲             ▲
              ┌─────────────┘            │             └──────────────┐
        useHotkeys                UIControlBridge                 ⌘K Spotlight
   (global keydown dispatch)     .executeAction()             (commands surface)
        ▲                        (agents / WebMCP,                 (future: commands
   bindings (key→action_id)       already exists)                   alongside search)
   from the cascade
```

A user pressing `mod+k` and an agent calling a WebMCP action both resolve the same
`action_id`. This is the "tie a bunch of things together" win — without the registry,
hotkeys would just be an eleventh disconnected keyboard listener.

---

## 3. Four-layer cascade

Bindings resolve through the platform's existing cascade machinery
(`modules/cascading_config.py`, `CascadingConfigManager`), extended with a user layer:

```
1. Platform defaults        — hardcoded fail-closed floor in the Pydantic model
2. Admin ecosystem (id=1)    — canonical seeded set (settings.hotkeys), cascades to all tenants
3. Tenant ecosystem          — per-ecosystem override (settings.hotkeys)
4. User                      — per-user personal override
```

Layers 1–3 are exactly the pattern used by `resource_management` (the most complex
existing cascade) and `brand_palette`, `content_views`, etc.: each
`get_*_config()` returns `(config, source, is_inherited)` and deep-merges
admin → tenant. **Layer 4 (user) is new** and is the only addition to the cascade.

Bindings merge **by `action_id`**: a higher layer replaces the binding for a given
action, leaving other actions inherited. This means a user can rebind one shortcut
without losing the inherited set.

### User-layer storage

User overrides are persisted **server-side** (so they follow the user across devices),
keyed by user, and merged as the final layer when the frontend resolves bindings.

> **Implementation decision to confirm:** persist user overrides in the existing
> user-scoped settings store vs. a dedicated `user_hotkey_overrides` table. Recommendation:
> reuse the user-settings path if one exists; otherwise a small dedicated table keyed by
> `(user_id, action_id)`. The frontend applies them as the last merge step on top of the
> cascaded ecosystem config returned by the API.

---

## 4. Data shapes

### 4.1 Backend config (Pydantic — `modules/api/hotkeys.py`)

Modeled directly after `ResourceManagementConfig`:

```python
class HotkeyBinding(BaseModel):
    action: str               # action_id; must exist in the frontend Action Registry
    keys: str                 # normalized combo, e.g. "mod+k", "ctrl+shift+z"
    scope: str = "global"     # "global" | a page-id (page-scoped)
    enabled: bool = True

class HotkeyBindingsConfig(BaseModel):
    enabled: bool = True
    bindings: list[HotkeyBinding] = []   # merged by `action` across cascade layers
```

`keys` uses a normalized, platform-neutral grammar:

- `mod` = ⌘ on macOS, Ctrl elsewhere (resolved at dispatch time).
- Explicit `ctrl`, `alt`, `shift`, `meta` allowed when a binding must be literal.
- Lowercased, `+`-joined, modifiers first in canonical order
  (`ctrl`/`mod` → `alt` → `shift` → key), e.g. `"mod+shift+k"`.

### 4.2 Frontend action (registry entry)

```typescript
interface ActionDefinition {
  id: string                       // "open-search", "toggle-sidebar"
  label: string                    // shown in settings editor + spotlight
  scope: 'global' | string         // page-id when page-scoped
  defaultKeys?: string             // fallback if the cascade omits a binding
  run: (params?: Record<string, unknown>) => void
}
```

### 4.3 Editor schema

A single `EditorSchema` file drives the binding form via `SchemaEditor` + `GameField`.
Fields:

| Field    | Type          | Notes |
|----------|---------------|-------|
| `keys`   | `key_capture` | **new field type** (see §6) |
| `action` | `select`      | options auto-populated from the Action Registry |
| `scope`  | `select`      | `global` / current page |
| `enabled`| `boolean`     | |

`describeEditorSchema()` gives agents introspection of this form for free.

---

## 5. Seeding (admin ecosystem, via the import package — the canonical launch path)

Platform-default bindings are authored as a **top-level `hotkeys:` block in the admin
ecosystem package** and synced into `Ecosystem.settings["hotkeys"]` by the existing
seed path — exactly how `resource_management:` is authored today (a top-level YAML key
that the `SETTINGS_TO_SYNC` whitelist routes into the settings JSONB). This **exercises
the same create/validate path used at runtime** on every platform launch; it is not a
special-case writer.

**File:** `imports/packages/platform/ecosystems/admin/ecosystem.yaml`

```yaml
# Platform-default keyboard shortcuts. Cascades to every tenant ecosystem
# (admin ecosystem id=1). Tenants override per-ecosystem; users override per-user.
# See docs/architecture/HOTKEY_BINDINGS.md.
hotkeys:
  enabled: true
  bindings:
    - { action: open-search,    keys: "mod+k",       scope: global }
    - { action: toggle-sidebar, keys: "mod+b",       scope: global }
    - { action: undo,           keys: "mod+z",       scope: workflow-canvas }
    - { action: redo,           keys: "mod+shift+z", scope: workflow-canvas }
    # ... full default set, one entry per registered action
```

**Wiring required:**

1. Add `"hotkeys"` to `SETTINGS_TO_SYNC` in
   `modules/services/entity_management/settings_merge.py` (otherwise the key is
   silently dropped on seed/import — see that file's regression comments).
2. On read, `CascadingConfigManager.get_hotkeys_config()` validates the merged dict
   through `HotkeyBindingsConfig(**data)` — the same validate-on-read contract as
   `resource_management`.
3. **Optional:** register a `hotkeys` seed scope in `modules/seeding/seed_scopes.py`
   so `lf db_seed --only hotkeys` can reconcile just this block additively. Because
   the data lives inside `ecosystem.yaml`, the existing `ecosystems` scope already
   reseeds it; a dedicated scope is a convenience, not a requirement.

The hardcoded Pydantic default (layer 1) is a **minimal fail-closed floor only**
(e.g. `enabled: true`, empty or 1–2 essential bindings). The **authoritative** default
binding set lives in the seed, per the platform rule that defaults come from an
authoritative seeded source, not invented in code.

---

## 6. Frontend

### 6.1 Reading the cascade

`useEcosystem()` already exposes `settings` plus `*_source` / `*_inherited` cascade
metadata. The hotkeys feature reads `settings.hotkeys`, applies the user-override layer,
and feeds the result to the dispatcher. The `source` / `inherited` flags let the
settings UI show "inherited from platform / tenant / customized" badges for free.

### 6.2 New: `ActionRegistry` + `useHotkeys`

- **`ActionRegistry`** — a singleton (same pattern as `WebMCPBridge` /
  `UIControlBridge`) mapping `action_id → ActionDefinition`. Pages/components register
  their actions on mount.
- **`useHotkeys`** — one global `keydown` listener that:
  - normalizes the event to the `keys` grammar (resolving `mod`),
  - looks up the active binding (respecting **scope**: global vs current page),
  - applies **conflict resolution** (user > tenant > admin > default; later layer wins),
  - is **focus-aware** (ignores bindings while typing in inputs/textareas/contenteditable,
    except explicitly allowed ones),
  - dispatches `registry.get(action_id).run(params)`.

### 6.3 New: `GameKeyCapture` field type

The schema editor's 8 native `GameFieldType`s do not include key capture. Add a 9th:

- Add `'key_capture'` to the `GameFieldType` union in
  `frontend/src/components/game/GameField.tsx` and a render case.
- Create `GameKeyCapture` in `frontend/src/components/game/`: captures a keydown,
  renders the combo as `GameChip`s, has a Clear button, normalizes to the `keys`
  grammar, and warns on conflicts (`GameAlert`).
- Add `key_capture` to the backend custom-fields supported-types list
  (`modules/api/custom_fields.py`) so the type round-trips through the
  field-definition adapter (`CustomFieldFormModal` pattern).

### 6.4 New: `KeyboardShortcutsSettingsTab`

A settings tab composed from `SchemaEditor` + the binding schema, slotted into
`SettingsSidebar`. Reuses `useSettings()` form state and the standard save bar
(`PUT /api/hotkeys` for ecosystem-level; user-override endpoint for personal).
Replaces the current display-only, hardcoded `KeyboardShortcutsDialog` with a
registry-driven reference view.

### 6.5 Refactor existing handlers onto the registry

Migrate the scattered listeners to **register actions** instead of owning their own
`keydown` listeners:

- ⌘K spotlight (`useGlobalSearchHotkey`) → `open-search` action
- WorkflowCanvas undo/redo → `undo` / `redo` actions (scope `workflow-canvas`)
- Esc-to-exit immersive (ChatPage) → `exit-immersive` action

Contextual in-component keys that are not user-configurable (arrow-key navigation
inside a list, spacebar push-to-talk) may stay local, but should be **documented** as
reserved so the editor can warn on conflicts.

---

## 7. Backend API

- `GET /api/hotkeys` — returns the merged config for the current ecosystem with
  `source` / `is_inherited` metadata (cascade layers 1–3), plus the caller's user
  overrides (layer 4) so the frontend can present the effective set and the provenance.
- `PUT /api/hotkeys` — writes a **tenant** override into `Ecosystem.settings["hotkeys"]`
  (validated through `HotkeyBindingsConfig`).
- User-override read/write — persists layer 4 (storage per §3).

All writes validate through the Pydantic model; no direct JSONB pokes.

---

## 8. WebMCP / agent integration

**v1 is share-only.** Hotkeys and WebMCP agents share the **same action vocabulary**:
`useHotkeys` and `UIControlBridge.executeAction(action, params)` both resolve
`action_id` against the `ActionRegistry`. Concretely:

- Point `UIControlBridge`'s action resolution at the registry, and feed
  `PageState.availableActions` from the registry's currently-registered actions
  instead of the current DOM-sniffing heuristic. This makes the agent-reported action
  list authoritative and identical to what hotkeys can trigger.

This unifies user-keyboard and agent-tool triggers without giving agents the ability to
**change** bindings.

### Future consideration (documented, not built)

A `laborforge_manage_hotkeys` WebMCP tool (and/or an agent edit path through the schema
editor) would let agents **list and rebind** shortcuts on a user's behalf. Deferred from
v1 because rebinding is a power-user/agent feature with its own confirmation and
safety-surface requirements. When pursued, it should reuse `describeEditorSchema()` for
introspection and route writes through the same validated `PUT /api/hotkeys` /
user-override endpoints — never a separate write path.

---

## 9. What's reused vs. net-new

| Concern | Reused rail | Net-new |
|---|---|---|
| Cascade resolution | `CascadingConfigManager` (model after `resource_management`) | `get_hotkeys_config()` + user layer |
| Config validation | Pydantic validate-on-read | `HotkeyBindingsConfig` |
| Settings storage | `Ecosystem.settings` JSONB + `SETTINGS_TO_SYNC` | add `"hotkeys"` key |
| Seeding | admin `ecosystem.yaml` + whitelist sync (create path) | `hotkeys:` block (+ optional scope) |
| Frontend cascade read | `useEcosystem()` + `*_source`/`*_inherited` | — |
| Editing form | `SchemaEditor` + `GameField` + `describeEditorSchema` | one schema file |
| Field widget | 8 `GameFieldType`s | `key_capture` / `GameKeyCapture` |
| Settings page | `SettingsSidebar` + `useSettings()` | `KeyboardShortcutsSettingsTab` |
| Action dispatch | `UIControlBridge.executeAction` (agents) | **`ActionRegistry`** + `useHotkeys` |
| Agent integration | shared action vocabulary | (rebinding deferred) |

**Net-new core:** `ActionRegistry`, `useHotkeys` dispatcher, `GameKeyCapture`. Everything
else extends an existing rail.

---

## 10. Documentation & seeded-content updates (in scope)

This feature is not done until the platform's own documentation and seeded content
describe it accurately:

- **This doc** (`docs/architecture/HOTKEY_BINDINGS.md`) — the architecture of record.
- **`imports/CLAUDE.md`** — note `hotkeys` as a cascading `settings.*` block and its
  `SETTINGS_TO_SYNC` requirement (alongside the existing cascade docs).
- **`frontend/src/components/game/GAME_THEME.md`** — document the new `key_capture`
  field type / `GameKeyCapture` primitive in the inventory.
- **`AUTHENTICATED_EDITOR_FRAMEWORK.md`** — add `key_capture` to the supported field
  types.
- **Reserved-shortcuts reference** — a short doc (or section) listing
  non-configurable/contextual keys so the editor's conflict warnings are grounded.
- **Seeded platform content** — ensure the admin ecosystem's seeded help/onboarding
  content references keyboard shortcuts where appropriate, so a freshly seeded platform
  communicates the capability to users and agents.

---

## 11. Build sequence (one logical change per commit)

**Backend**
1. `HotkeyBindingsConfig` + `get_hotkeys_config()` (cascade layers 1–3).
2. Add `"hotkeys"` to `SETTINGS_TO_SYNC`.
3. `hotkeys:` block in admin `ecosystem.yaml` (canonical defaults) [+ optional `hotkeys` seed scope].
4. `GET/PUT /api/hotkeys` (ecosystem read/write with cascade metadata).
5. User-override layer (storage + read/write) — cascade layer 4.

**Frontend**
6. `ActionRegistry` + `useHotkeys` (dispatch, scope, conflict resolution, focus-awareness).
7. `GameKeyCapture` field type (+ backend custom-fields supported-types entry).
8. `KeyboardShortcutsSettingsTab` (`SchemaEditor` + schema) in `SettingsSidebar`.
9. Refactor ⌘K / undo-redo / Esc onto the registry; replace hardcoded `KeyboardShortcutsDialog`.

**Tie-in**
10. Point `UIControlBridge.executeAction` + `PageState.availableActions` at the registry.

**Docs & content**
11. Documentation + seeded-content updates (§10).

**Deferred (documented):** `laborforge_manage_hotkeys` WebMCP tool / agent rebinding.

---

## 12. Reserved / non-configurable keys

Some keys are handled contextually by individual components and are **not** part
of the configurable Action Registry. The shortcuts editor should treat these as
reserved (warn on conflict) rather than offer them for rebinding:

- **Arrow keys / Enter / Escape inside menus, lists, and the spotlight palette** —
  navigation within an open surface (e.g. `GlobalSearchPalette` result navigation).
- **Spacebar push-to-talk** in the voice components (held-key, not a combo).
- **Escape to close** modals/dialogs (handled by the dialog primitives).

`escape` *is* configurable for the `exit-immersive` action specifically (chat
immersive mode); generic modal-close Escape remains component-local.

---

## 13. Implementation status

Shipped (branch `claude/hotkey-bindings`): backend cascade resolver + Pydantic
config (`modules/api/hotkeys.py`), `SETTINGS_TO_SYNC` entry, seeded admin
defaults, `GET/PUT /api/hotkeys/config`, `User.hotkey_overrides` (+ migration),
the frontend `ActionRegistry` + `useHotkeys` dispatcher, the `key_capture`
field type / `GameKeyCapture`, the Keyboard Shortcuts settings tab, the handler
refactor (⌘K / undo-redo / Esc → registry), and the WebMCP `executeAction`
tie-in. Also shipped: the **device-agnostic trigger model** (§14) with
press/hold, high-level nav actions (`open-chat`, `open-content`), and
push-to-talk / `toggle-voice` wired to the existing voice session. Phase 2
(§14) — gamepad driver + spatial navigation — is also shipped.
Deferred: agent rebinding (§8); rebinding gamepad buttons from the settings UI.

---

## 14. Input devices: one vocabulary, many sources (gamepad, nav, voice)

Keyboard, gamepad, and arrow-key navigation are **input sources** that resolve to
the *same* `ActionRegistry` actions — not parallel control schemes. A binding is
therefore device-agnostic:

```python
class HotkeyBinding(BaseModel):
    action: str
    keys: str | None = None       # keyboard combo
    gamepad: str | None = None    # gamepad token, e.g. "button:lb", "axis:lstick"
    trigger: str = "press"        # "press" (discrete) or "hold" (push-to-talk)
    scope: str = "global"
    enabled: bool = True
    # at least one of keys / gamepad required
```

One action can carry both a keyboard combo and a gamepad button (the seeded
`push-to-talk` binding does). The cascade, settings editor, and seed are unchanged
— gamepad just adds a token and a capture mode to the same machinery.

**Press vs hold.** `ActionDefinition` gains `onHoldStart` / `onHoldEnd`. For a
`hold` binding the dispatcher fires `onHoldStart` on key-down and `onHoldEnd` on
key-up (window blur releases all holds, fail-safe). This is push-to-talk:
`push-to-talk` calls `voice.startRecording` / `stopRecording`.

**No named control schemes.** Per-device parallelism is handled by one binding
with multiple triggers; *named presets* (switchable saved binding sets) are a
deliberate future option, not built — the 4-layer cascade already covers
per-user customization.

### Phase 2 — gamepad + spatial navigation (shipped)

Both are additive input sources over the existing registry — the same way
`useHotkeys` is — so no model reshape was needed:

- **Gamepad driver** (`useGamepad`) — polls `navigator.getGamepads()` on rAF
  (only while a pad is connected), edge-detects buttons via the standard mapping
  (`gamepad.ts` tokens), and dispatches matching `gamepad` bindings (press →
  `run`, hold → `onHoldStart`/`onHoldEnd`) against the registry. Unbound d-pad /
  left stick drive spatial nav; button A activates the focused element (no native
  Enter on a pad). Explicit bindings take precedence over the nav defaults.
- **Spatial navigation** (`spatialNav` singleton + `useSpatialNav`) — roving
  focus among visible focusables, scored nearest-in-direction. Driven by arrow
  keys (conservatively: skips editable fields and arrow-consuming widgets, and
  only preventDefaults when focus actually moves so the page can still scroll) and
  by gamepad d-pad / stick. The candidate selection + scoring are heuristics meant
  to be **tuned over time**.

**Remaining nicety (deferred):** rebinding a *gamepad* button from the settings
UI. Gamepad bindings are seeded and shown read-only in the editor today;
keyboard rebinding is fully editable. A "press a button" capture mode (gamepad
analog of `key_capture`) is the natural next step.
