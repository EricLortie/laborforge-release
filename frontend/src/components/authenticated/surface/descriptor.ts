import type { GameFieldDefinition } from '../../game/GameField'

/**
 * Surface foundation — the agent-interaction contract (the keystone).
 *
 * Every surface in the family is *describable*: it can emit a machine-readable
 * `SurfaceDescriptor` of what it offers — fields + validity (editor), columns +
 * filters + actions (list), fields + actions (detail), metrics (dashboard). An
 * agent reads this (via a WebMCP tool / a REST introspection endpoint) to learn
 * "what can I do on this surface, and what's valid?" without scraping the DOM.
 *
 * Combined with *drivable* (the surface renders through Game primitives whose
 * `data-*` hooks the WebMCP UIControlBridge drives) and *proposable*
 * (suggestedValue), this makes each surface the frontend half of the backend's
 * "four doors, one write spine": a human submit, a REST call, a WebMCP drive,
 * and an MCP tool all flow through the same declarative schema.
 *
 * See docs/architecture/AUTHENTICATED_ENGINE_FAMILY.md and COMPOSABLE_SURFACES.md.
 */

export type SurfaceKind = 'editor' | 'list' | 'detail' | 'dashboard'

export interface DescribedOption {
  value: string
  label: string
}

export interface DescribedField {
  name: string
  label: string
  /** GameFieldType (e.g. text/select/boolean) or 'custom' for render escapes. */
  type: string
  required?: boolean
  options?: DescribedOption[]
}

export interface DescribedColumn {
  name: string
  label: string
  type: string
  sortable?: boolean
}

export interface DescribedFilter {
  name: string
  label: string
  type: string
  options?: DescribedOption[]
}

export interface DescribedAction {
  id: string
  label: string
  destructive?: boolean
}

export interface DescribedMetric {
  key: string
  label: string
}

/** The machine-readable contract an agent reads for any surface. */
export interface SurfaceDescriptor {
  kind: SurfaceKind
  /** The entity/collection the surface operates on (e.g. 'agent', 'invite'). */
  entity: string
  fields?: DescribedField[]
  columns?: DescribedColumn[]
  filters?: DescribedFilter[]
  actions?: DescribedAction[]
  metrics?: DescribedMetric[]
}

/**
 * Describe a list of `GameFieldDefinition`s — the shared field vocabulary used
 * by editors, custom_field_form artifacts, and (read-only) detail rows. Keeps
 * the descriptor in lock-step with what actually renders.
 */
export function describeFields(
  fields: readonly GameFieldDefinition[],
): DescribedField[] {
  return fields.map((f) => ({
    name: f.name,
    label: f.label,
    type: f.fieldType,
    ...(f.required ? { required: true } : {}),
    ...(f.options && f.options.length
      ? { options: f.options.map((o) => ({ value: String(o.value), label: o.label })) }
      : {}),
  }))
}
