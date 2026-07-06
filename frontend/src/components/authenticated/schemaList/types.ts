import type React from 'react'
import type { GameSelectOption } from '../../game/GameSelect'
import type { ViewMode } from '../../common/discoveryConstants'
import type { EditorSchema } from '../schemaEditor'
import type { SurfaceContext } from '../surface'

/**
 * Schema-driven authenticated list — types.
 *
 * A list surface is declared as data: columns, filters, sort, pagination, and
 * row/bulk actions over a row type. A single renderer (SchemaList) turns that
 * into GameTheme UI (GameDataTable + GameSearchFilterPanel + pagination +
 * optional view toggle), and an embedded SchemaEditor (in a GameDialog) powers
 * create/edit. Filtering/sorting/pagination are client-side by default and
 * implemented as pure functions, so they are unit-testable and a page only has
 * to hand the engine its already-loaded rows.
 *
 * See docs/architecture/AUTHENTICATED_ENGINE_FAMILY.md.
 */

/** The list renders for a collection — `SurfaceContext` in `view` mode. */
export type ListContext<E = unknown> = SurfaceContext<E>

export interface ColumnSpec<Row, E = unknown> {
  /** Stable key; also the default value accessor (`row[key]`) and sort key. */
  key: string
  label: string
  sortable?: boolean
  align?: 'left' | 'center' | 'right'
  width?: string | number
  /** Hide this column for a variant/viewer. */
  visibleWhen?: (ctx: ListContext<E>) => boolean
  /** Pull the cell value (defaults to `row[key]`). Used for sort + render. */
  accessor?: (row: Row) => unknown
  /** Named renderer from the cell registry (e.g. 'datetime', 'boolean', 'chip'). */
  type?: string
  /** Bespoke cell renderer (wins over `type`). */
  render?: (row: Row, ctx: ListContext<E>) => React.ReactNode
}

export interface FilterSpec<Row> {
  key: string
  label: string
  /** Options, or a function deriving them from the loaded rows. */
  options: GameSelectOption[] | ((rows: readonly Row[]) => GameSelectOption[])
  /** Does the row match the chosen value? An empty value means "all". */
  predicate: (row: Row, value: string) => boolean
}

export interface ActionSpec<Target, E = unknown> {
  id: string
  label: string
  icon?: React.ReactNode
  destructive?: boolean
  onClick: (target: Target) => void
  visibleWhen?: (target: Target, ctx: ListContext<E>) => boolean
  /**
   * Require confirmation before firing. The engine shows a GameDialog with the
   * resolved message; only on confirm is `onClick` called. Use for destructive
   * or consequential actions (remove, role change).
   */
  confirm?: {
    title?: string
    message?: string | ((target: Target) => string)
    confirmLabel?: string
  }
}

export interface ListSchema<Row, E = unknown> {
  /** The collection's entity name, for the agent descriptor (e.g. 'invite'). */
  entity: string
  columns: ColumnSpec<Row, E>[]
  getRowKey: (row: Row) => string | number
  /** Client-side free-text search across these row fields. */
  search?: {
    placeholder?: string
    fields: ((row: Row) => string)[]
  }
  filters?: FilterSpec<Row>[]
  sort?: { default?: { key: string; dir: 'asc' | 'desc' } }
  pagination?: { pageSize: number }
  rowActions?: ActionSpec<Row, E>[]
  bulkActions?: ActionSpec<Row[], E>[]
  /** Navigate on row click (one of href/onRowClick). */
  rowHref?: (row: Row) => string
  onRowClick?: (row: Row) => void
  /** Optional grid/list view toggle + card renderer for non-table modes. */
  view?: {
    modes?: ViewMode[]
    renderCard?: (row: Row, ctx: ListContext<E>) => React.ReactNode
  }
  emptyMessage?: string
  glowColor?: string
}

/**
 * Runtime wiring for the embedded create/edit editor. Kept separate from
 * `ListSchema` because it carries IO (initial values + submit), the same way
 * `SchemaEditor` separates its `schema` (data) from `onSubmit` (IO). Pass it as
 * the `editor` prop to `SchemaList` to get a "+ New" button and per-row edit
 * that open a `SchemaEditor` inside a `GameDialog`.
 */
export interface ListEditorConfig<Row> {
  schema: EditorSchema
  /** Form values for create (`row` null) or edit (`row` set). */
  initialValues: (row: Row | null) => Record<string, unknown>
  onSubmit: (values: Record<string, unknown>, row: Row | null) => void | Promise<void>
  /** Editor context variant for the row (e.g. its computed class). */
  variant?: (row: Row | null) => string | null
  /** Label for the create button (default "New"). */
  createLabel?: string
  submitLabel?: string
  /** Dialog title for create/edit (default derives from createLabel). */
  title?: (row: Row | null) => string
  loading?: boolean
}
