import type React from 'react'
import type { GameFieldDefinition } from '../../game/GameField'
import type { SurfaceContext } from '../surface'

/**
 * Schema-driven authenticated editor — types.
 *
 * An editor is declared as data: sections of fields, each with visibility and
 * validation predicates over a render context. A single renderer (SchemaEditor)
 * turns that into GameTheme UI. Fields reuse the platform's GameFieldDefinition
 * vocabulary (1:1 with the `custom_field_form` artifacts agents emit), so the
 * same schema is legible to humans and agents alike.
 *
 * See docs/architecture/AUTHENTICATED_EDITOR_FRAMEWORK.md.
 */

/**
 * The context an editor renders for — drives visibility AND validation.
 *
 * This is the shared `SurfaceContext` from the surface foundation; the alias is
 * kept so existing editor call sites and imports stay stable. Editors only ever
 * use `mode: 'create' | 'edit'` (the foundation also allows `'view'` for read
 * surfaces).
 */
export type EditorContext<E = unknown> = SurfaceContext<E>

/** Flat value bag keyed by `GameFieldDefinition.name`. Nested entity mapping is
 *  the host's job (initialValues in, onSubmit out) — mirrors GameForm.
 *
 *  `V` is left UNCONSTRAINED across the framework so a plain entity interface
 *  (e.g. AgentFormValues, which has no string index signature) can be used as
 *  `V` without TypeScript friction. Internal index access goes through casts. */
export type EditorValues = Record<string, any>

/** Props handed to a `render` (custom) section so existing rich sub-editors can
 *  plug into the engine unchanged. */
export interface EditorCustomSectionProps<
  V = EditorValues,
  E = unknown,
> {
  values: V
  ctx: EditorContext<E>
  errors: Record<string, string>
  /** Set a single value by field name. */
  setValue: (name: string, value: unknown) => void
  /** Merge a patch of values (for sub-editors that own several keys). */
  setValues: (patch: Partial<V>) => void
}

export interface EditorSectionSpec<
  V = EditorValues,
  E = unknown,
> {
  id: string
  label: string
  icon?: React.ReactNode
  description?: string
  /**
   * Hidden sections are neither rendered nor validated — so visibility and
   * variant-aware validation are the same predicate. Omit to always show.
   */
  visibleWhen?: (ctx: EditorContext<E>) => boolean
  /** Declarative fields (the common case). */
  fields?: GameFieldDefinition[]
  /** Field layout within the section (passed to GameForm). Default 'stacked'. */
  layout?: 'stacked' | 'grid'
  /**
   * Escape hatch: render an existing rich sub-editor (job stack, tool picker,
   * voice/avatar config, …) instead of `fields`. The engine still owns the
   * section's visibility, the tab, and the footer.
   */
  render?: (props: EditorCustomSectionProps<V, E>) => React.ReactNode
  /**
   * Cross-field validation for this section. Return `{ [fieldName]: message }`
   * (use the section `id` as the key for a section-level message), or null/{}.
   */
  validate?: (values: V, ctx: EditorContext<E>) => Record<string, string> | null
}

export interface EditorSchema<
  V = EditorValues,
  E = unknown,
> {
  sections: EditorSectionSpec<V, E>[]
}
