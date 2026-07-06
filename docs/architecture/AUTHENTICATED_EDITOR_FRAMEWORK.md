# Authenticated Editor Framework (schema-driven)

> Status: design (branch `claude/authenticated-editor-framework`, 2026-06-28)
> Owner: platform / frontend
> Decisions (Eric, 2026-06-28): **schema-driven engine**; schema source
> **hand-authored TS now, backend-derived later**.

## Why

The authenticated surfaces are bespoke. Today:

- `components/authenticated` is a **layout-only** shell (`AuthenticatedEditorPage`
  = header + breadcrumbs + document title + a section grid; `AuthenticatedSectionCard`).
  It has no form engine, no field rendering, no validation, no entity awareness.
- It's adopted by ~12 of 100+ pages; the rest are hand-rolled.
- Every agent-edit component imports raw `@mui/material`; 5 use no GameTheme at
  all. The form shell is raw MUI `Tabs`/`Button`/`Alert` + a native
  `window.confirm`.

Two instinct-driven asks surfaced this:

1. **Hide irrelevant controls for reflex Instincts** (Models/Tools/Jobs/UX/
   Integrations/Access Policy are meaningless for a reflex).
2. **Migrate the agent edit form to GameTheme.**

Doing #1 and #2 as patches on `AgentFormContainer` is polishing a bespoke form
we will delete. Pre-launch, with no other users, the only thing worth building
is the **destination**, of which agent-edit is one instance. This is the
frontend mirror of the backend's "four doors, one write spine": **many pages,
one editor framework.**

`#1` and `#2` then *dissolve* rather than get done:

- **#1** becomes `visibleWhen: ctx => classOf(ctx.entity) !== 'instinct'` on a
  section — configuration, and it generalises to any future agent variant.
- **#2** falls out because the one generic renderer *is* GameTheme — migrate the
  engine once, not 16 files by hand.
- The "can't save an Instinct" bug class dies: validation is declared per field,
  not hardcoded.

## The model

An authenticated editor is **data**: a list of sections, each with fields, each
with visibility and validation predicates over a render context. A single
generic renderer turns that into GameTheme UI.

```ts
// Context an editor renders for — drives visibility AND validation.
interface EditorContext<E = unknown> {
  entity: E | null            // loaded entity (null in create mode)
  mode: 'create' | 'edit'
  variant?: string | null     // e.g. agent_class: 'instinct' | 'standard'
  ecosystemSlug?: string
}

// Fields ARE the platform's GameFieldDefinition — the SAME vocabulary the
// curator emits as `custom_field_form` artifacts and the WebMCP bridge drives.
// We do NOT invent a parallel field type. The 9 GameFieldType primitives —
// text / textarea / number / select / multi_select / boolean / date / datetime /
// key_capture — cover most fields; rich sub-editors use a section-level `render`
// escape hatch. (`key_capture` was added for the hotkey-bindings editor; see
// docs/architecture/HOTKEY_BINDINGS.md.)
import type { GameFieldDefinition } from '../game/GameField'

interface EditorSectionSpec<V = EditorValues, E = unknown> {
  id: string
  label: string
  icon?: React.ReactNode
  description?: string
  visibleWhen?: (ctx: EditorContext<E>) => boolean    // ← #1 lives here
  fields?: GameFieldDefinition[]                       // declarative (common case)
  layout?: 'stacked' | 'grid'
  render?: (p: EditorCustomSectionProps<V, E>) => React.ReactNode  // escape hatch
  validate?: (values: V, ctx: EditorContext<E>) => Record<string, string> | null
}

interface EditorSchema<V = EditorValues, E = unknown> {
  sections: EditorSectionSpec<V, E>[]
}
```

> As-built in `components/authenticated/schemaEditor` — `types.ts`,
> `validation.ts` (pure, unit-tested), `SchemaEditor.tsx`. Fields reuse
> `GameFieldDefinition`; there is no bespoke field system.

### The renderer

```tsx
<SchemaEditor
  schema={agentEditorSchema}
  context={{ entity: agent, mode, variant: agent?.agent_class, ecosystemSlug: slug }}
  initialValues={initialData}
  onSubmit={handleSubmit}
/>
```

Lives in `components/authenticated`. Responsibilities (and *only* these):

- Render **visible** sections as tabs (or a stack) using GameTheme primitives
  (`GamePanel`/`GameField`/`GameForm`/`GameButton`/`GameDialog`). Never raw MUI.
- A hidden section is **not rendered and not validated** — so instinct-hiding and
  instinct-validation are the same predicate.
- Aggregate per-field + per-section validation; focus the first failing visible
  section on submit.
- Own dirty-tracking, the unsaved-changes guard (`GameDialog`, not
  `window.confirm`), the footer actions, and tab-deep-linking.

The host page keeps owning **data**: load the entity, build `initialValues`,
implement `onSubmit` (mutations, cache invalidation, navigation). The shell owns
**presentation + form mechanics**.

## Human & agent accessibility

Operable by humans and agents through the **same** schema — a core requirement,
not an add-on:

- **Shared field vocabulary.** Fields are `GameFieldDefinition`, identical to the
  `custom_field_form` artifacts the curator already emits. An agent that can
  author a curator form can read/author an editor section.
- **Inherited agent affordances.** `GameField`/`GameForm`/`GamePanel` already
  stamp `data-game-component` / `data-field-name` / `data-field-type` /
  `data-required` / `data-agent-*` onto the DOM — the hooks the WebMCP
  `UIControlBridge` uses to read and drive forms. The engine renders through
  those primitives, so every schema editor is agent-navigable for free.
- **a11y.** Labels, required markers, error text, and keyboard tab nav come from
  the Game primitives; the engine adds nothing that bypasses them.
- **One contract, two consumers.** The schema is the machine-readable
  description of "what is editable + what is valid." Humans get the rendered
  form; agents get the same shape to introspect and submit through the same
  validated path — which is also the seam for the later backend-derived schema.

## Custom (render) sections — the migration escape hatch

We do **not** rewrite every rich sub-editor to ship the framework. A section's
`render` lets existing widgets drop in unchanged:

| Existing | Becomes |
|---|---|
| `JobsTab` | the Jobs section's `render` |
| `ToolsTab` | the Tools section's `render` |
| voice / avatar (`UserExperienceTab`, `AvatarConfigSection`) | the UX section's `render` |
| `IntegrationsTab`, binding sections | the Integrations section's `render` |
| `AccessPolicyTab` | the Access Policy section's `render` |

`render` receives `{ values, ctx, errors, setValue, setValues }`, so a sub-editor
reads/writes the same value bag. The engine owns layout, visibility, validation,
and the **simple** fields (Identity, the new Instinct kind/tier); rich
sub-editors plug in as-is and get GameTheme-migrated individually over time. This
makes the pilot tractable.

## Schema source — phased

```ts
interface EditorSchemaProvider<V = any> {
  getSchema(ctx: EditorContext): EditorSchema<V> | Promise<EditorSchema<V>>
}
```

- **v1 (now): hand-authored TS** — one `agentEditorSchema` config, typed,
  frontend-owned. Fast, no FE↔BE coupling.
- **v2 (later): backend-derived** — the platform already has schema
  introspection (`SchemaVisualizerPage`, the schema service). A provider can map
  the backend entity schema onto the same `EditorSchema` shape. The renderer
  consumes `EditorSchema` either way, so this is additive — the seam exists from
  day one, we don't pay for it yet.

## The agent-edit pilot

The first consumer. Sketch (visibility shown; fields elided):

| Section | visibleWhen |
|---|---|
| Identity (name, persona, instructions, email) | always |
| **Instinct** (kind, tier — `settings.instinct`) | `isInstinct` |
| Models (provider/model picker — `custom`) | `!isInstinct` |
| Tools (`custom` ToolsTab) | `!isInstinct` |
| Jobs (`custom` JobsTab) | `!isInstinct` |
| User Experience (voice/avatar — `custom`) | `!isInstinct` |
| Integrations (`custom`) | `mode==='edit' && !isInstinct` |
| Access Policy (`custom`) | `mode==='edit' && !isInstinct` |

Where `isInstinct = ctx.variant === 'instinct'` (the computed `agent_class`
already on the API). This is #1 — as config — and #2, because the shell is
GameTheme. `AgentEditPage`'s data/`onSubmit` logic is reused; `AgentFormContainer`
and its raw-MUI tab scaffolding are deleted once the pilot lands.

## Migration sequence (strangler)

1. **Framework**: `SchemaEditor` + types + the GameTheme renderer, in
   `components/authenticated`. Storybook + unit tests for the engine.
2. **Pilot**: agent-edit on the engine; delete `AgentFormContainer`. Proves
   #1/#2 dissolve. (Supersedes the interim fixes in PR #1355.)
3. **Other editor pages** (~11 current `AuthenticatedEditorPage` adopters) onto
   the engine, one PR each.
4. **Long tail**: remaining authenticated management/list/detail surfaces. A
   sibling `SchemaList` / `SchemaDetail` may follow the same pattern; out of
   scope here but the naming/home (`components/authenticated`) anticipates them.

## Guardrails / non-goals

- **GameTheme only** in the renderer — no raw `@mui/material` in new framework
  code (MUI primitives may still hide inside Game components).
- **Typecheck budget only decreases.** Each migration should remove more than it
  adds.
- **Don't break the live page mid-migration** — strangler, page by page; the old
  component stays until its replacement lands, then is deleted.
- Not building a generic drag-drop form *builder*; schemas are authored in code.
- Not migrating list/detail surfaces in this initiative (named, not built).
