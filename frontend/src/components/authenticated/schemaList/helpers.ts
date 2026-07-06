import { visibleItems } from '../surface'
import type { ColumnSpec, FilterSpec, ListContext, ListSchema } from './types'

/**
 * Pure list logic — search / filter / sort / paginate / column visibility.
 * Kept free of React so the engine's behaviour is unit-testable in isolation
 * and a page can lean on client-side processing of its already-loaded rows.
 */

export function visibleColumns<Row, E>(
  schema: ListSchema<Row, E>,
  ctx: ListContext<E>,
): ColumnSpec<Row, E>[] {
  return visibleItems(schema.columns, ctx)
}

/** Resolve a column's cell value (accessor wins, else `row[key]`). */
export function columnValue<Row, E>(col: ColumnSpec<Row, E>, row: Row): unknown {
  return col.accessor
    ? col.accessor(row)
    : (row as Record<string, unknown>)[col.key]
}

export function resolveFilterOptions<Row>(
  filter: FilterSpec<Row>,
  rows: readonly Row[],
) {
  return typeof filter.options === 'function'
    ? filter.options(rows)
    : filter.options
}

export function applySearch<Row>(
  rows: readonly Row[],
  fields: readonly ((row: Row) => string)[] | undefined,
  query: string,
): Row[] {
  const q = query.trim().toLowerCase()
  if (!q || !fields || fields.length === 0) return [...rows]
  return rows.filter((row) =>
    fields.some((f) => (f(row) ?? '').toLowerCase().includes(q)),
  )
}

export function applyFilters<Row>(
  rows: readonly Row[],
  filters: readonly FilterSpec<Row>[] | undefined,
  values: Record<string, string>,
): Row[] {
  if (!filters || filters.length === 0) return [...rows]
  return rows.filter((row) =>
    filters.every((filter) => {
      const value = values[filter.key]
      if (!value) return true // empty == "all"
      return filter.predicate(row, value)
    }),
  )
}

function compare(a: unknown, b: unknown): number {
  if (a == null && b == null) return 0
  if (a == null) return -1
  if (b == null) return 1
  if (typeof a === 'number' && typeof b === 'number') return a - b
  if (typeof a === 'boolean' && typeof b === 'boolean') {
    return a === b ? 0 : a ? 1 : -1
  }
  return String(a).localeCompare(String(b))
}

export function applySort<Row, E>(
  rows: readonly Row[],
  columns: readonly ColumnSpec<Row, E>[],
  sortKey: string | null,
  dir: 'asc' | 'desc',
): Row[] {
  if (!sortKey) return [...rows]
  const col = columns.find((c) => c.key === sortKey)
  if (!col) return [...rows]
  const sign = dir === 'desc' ? -1 : 1
  // Stable sort: decorate with index, compare, then undecorate.
  return rows
    .map((row, index) => ({ row, index }))
    .sort((x, y) => {
      const c = compare(columnValue(col, x.row), columnValue(col, y.row))
      return c !== 0 ? sign * c : x.index - y.index
    })
    .map((d) => d.row)
}

export function paginate<Row>(
  rows: readonly Row[],
  page: number,
  pageSize: number | undefined,
): Row[] {
  if (!pageSize || pageSize <= 0) return [...rows]
  const start = page * pageSize
  return rows.slice(start, start + pageSize)
}

export interface DerivedRows<Row> {
  /** Rows after search + filter + sort, before pagination (for total counts). */
  matched: Row[]
  /** The current page slice. */
  page: Row[]
  total: number
  totalPages: number
}

/** Run the full client-side pipeline and return the page slice + counts. */
export function deriveRows<Row, E>(
  schema: ListSchema<Row, E>,
  ctx: ListContext<E>,
  rows: readonly Row[],
  state: {
    query: string
    filterValues: Record<string, string>
    sortKey: string | null
    sortDir: 'asc' | 'desc'
    page: number
  },
): DerivedRows<Row> {
  const cols = visibleColumns(schema, ctx)
  const searched = applySearch(rows, schema.search?.fields, state.query)
  const filtered = applyFilters(searched, schema.filters, state.filterValues)
  const sorted = applySort(filtered, cols, state.sortKey, state.sortDir)
  const pageSize = schema.pagination?.pageSize
  const total = sorted.length
  const totalPages = pageSize ? Math.max(1, Math.ceil(total / pageSize)) : 1
  return {
    matched: sorted,
    page: paginate(sorted, state.page, pageSize),
    total,
    totalPages,
  }
}
