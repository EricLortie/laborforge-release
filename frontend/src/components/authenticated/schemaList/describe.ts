import type { SurfaceDescriptor } from '../surface'
import type { ListContext, ListSchema } from './types'
import { resolveFilterOptions, visibleColumns } from './helpers'

/**
 * The list's half of the agent-interaction contract: emit a machine-readable
 * `SurfaceDescriptor` of the columns an agent can read, the filters it can set,
 * and the actions it can invoke — for the current context (so columns hidden by
 * variant/viewer aren't advertised). Pass `rows` to resolve row-derived filter
 * options into the descriptor.
 */
export function describeListSchema<Row, E>(
  schema: ListSchema<Row, E>,
  ctx: ListContext<E>,
  rows: readonly Row[] = [],
): SurfaceDescriptor {
  const columns = visibleColumns(schema, ctx).map((c) => ({
    name: c.key,
    label: c.label,
    type: c.type ?? 'text',
    ...(c.sortable ? { sortable: true } : {}),
  }))

  const filters = (schema.filters ?? []).map((f) => ({
    name: f.key,
    label: f.label,
    type: 'select',
    options: resolveFilterOptions(f, rows).map((o) => ({
      value: String(o.value),
      label: o.label,
    })),
  }))

  const actions = [
    ...(schema.rowActions ?? []),
    ...(schema.bulkActions ?? []),
  ].map((a) => ({
    id: a.id,
    label: a.label,
    ...(a.destructive ? { destructive: true } : {}),
  }))

  return {
    kind: 'list',
    entity: schema.entity,
    columns,
    ...(filters.length ? { filters } : {}),
    ...(actions.length ? { actions } : {}),
  }
}
