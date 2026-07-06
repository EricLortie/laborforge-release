import React, { useEffect, useMemo, useState } from 'react'
import { Box } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import {
  GameButton,
  GameDataTable,
  GameSearchFilterPanel,
  GamePaginationControls,
  type GameTableColumn,
  type GameFilterConfig,
  type SortDirection,
} from '../../game'
import { ViewModeToggle } from '../../common/ViewModeToggle'
import type { ViewMode } from '../../common/discoveryConstants'
import { SchemaEditor } from '../schemaEditor'
import { GameDialog } from '../../game'
import { getCellRenderer } from '../surface'
import type { ActionSpec, ListContext, ListEditorConfig, ListSchema } from './types'
import {
  columnValue,
  deriveRows,
  resolveFilterOptions,
  visibleColumns,
} from './helpers'

/**
 * SchemaList — the one generic renderer for the authenticated list family.
 * Turns a `ListSchema` into GameTheme UI: a `GameSearchFilterPanel` (search +
 * filters), a `GameDataTable` (columns, sort, selection, row actions), optional
 * pagination + grid/list toggle, and an embedded `SchemaEditor` (in a
 * `GameDialog`) for create/edit. Search / filter / sort / paginate run
 * client-side over the rows the host hands in (pure helpers in `helpers.ts`).
 *
 * It owns presentation + list mechanics only; the host owns data (loading the
 * rows) and IO (the editor's submit, action handlers). GameTheme only — agent
 * accessibility is inherited from the Game primitives' `data-*` hooks, and the
 * surface is describable via `describeListSchema`.
 *
 * See docs/architecture/AUTHENTICATED_ENGINE_FAMILY.md.
 */
export interface SchemaListProps<Row, E = unknown> {
  schema: ListSchema<Row, E>
  context: ListContext<E>
  rows: Row[]
  loading?: boolean
  /** Enables the "+ New" button and per-row edit dialog. */
  editor?: ListEditorConfig<Row>
  agentId?: string
}

export function SchemaList<Row, E = unknown>({
  schema,
  context,
  rows,
  loading = false,
  editor,
  agentId,
}: SchemaListProps<Row, E>) {
  const navigate = useNavigate()
  const glowColor = schema.glowColor

  const [query, setQuery] = useState('')
  const [filterValues, setFilterValues] = useState<Record<string, string>>({})
  const [sortKey, setSortKey] = useState<string | null>(
    schema.sort?.default?.key ?? null,
  )
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>(
    schema.sort?.default?.dir ?? 'asc',
  )
  const [page, setPage] = useState(0)
  const [selectedKeys, setSelectedKeys] = useState<(string | number)[]>([])
  const [viewMode, setViewMode] = useState<ViewMode>(
    schema.view?.modes?.[0] ?? 'list',
  )
  const [editState, setEditState] = useState<{ open: boolean; row: Row | null }>(
    { open: false, row: null },
  )
  const [pendingConfirm, setPendingConfirm] = useState<{
    action: ActionSpec<unknown, E>
    target: unknown
  } | null>(null)

  // Reset to the first page whenever the result set changes underneath us.
  useEffect(() => {
    setPage(0)
  }, [query, filterValues, sortKey, sortDir])

  const cols = useMemo(
    () => visibleColumns(schema, context),
    [schema, context],
  )

  const derived = useMemo(
    () =>
      deriveRows(schema, context, rows, {
        query,
        filterValues,
        sortKey,
        sortDir,
        page,
      }),
    [schema, context, rows, query, filterValues, sortKey, sortDir, page],
  )

  const rowActions = schema.rowActions ?? []
  const bulkActions = schema.bulkActions ?? []
  const selectable = bulkActions.length > 0

  // Fire an action — opening the editor for the synthetic edit action, gating on
  // a confirm dialog when the action declares one, else calling through.
  const runAction = (action: ActionSpec<unknown, E>, target: unknown) => {
    if (action.id === '__edit__' && editor) {
      setEditState({ open: true, row: target as Row })
      return
    }
    if (action.confirm) {
      setPendingConfirm({ action, target })
      return
    }
    action.onClick(target)
  }

  // ----- columns → GameDataTable columns (+ synthetic actions column) -----
  const tableColumns: GameTableColumn<Record<string, unknown>>[] = useMemo(() => {
    const base: GameTableColumn<Record<string, unknown>>[] = cols.map((col) => ({
      key: col.key,
      label: col.label,
      sortable: col.sortable,
      align: col.align,
      width: col.width,
      render: (_value, row) => {
        const r = row as unknown as Row
        if (col.render) return col.render(r, context)
        return getCellRenderer(col.type)(columnValue(col, r))
      },
    }))

    if (rowActions.length > 0) {
      base.push({
        key: '__actions__',
        label: '',
        align: 'right',
        render: (_value, row) => {
          const r = row as unknown as Row
          const visible = rowActions.filter(
            (a) => !a.visibleWhen || a.visibleWhen(r, context),
          )
          if (visible.length === 0) return null
          return (
            <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
              {visible.map((a) => (
                <GameButton
                  key={a.id}
                  size="sm"
                  variant={a.destructive ? 'danger' : 'ghost'}
                  startIcon={a.icon}
                  onClick={(e) => {
                    e.stopPropagation()
                    runAction(a as ActionSpec<unknown, E>, r)
                  }}
                >
                  {a.label}
                </GameButton>
              ))}
            </Box>
          )
        },
      })
    }
    return base
  }, [cols, rowActions, context, editor])

  // ----- filters → GameSearchFilterPanel config -----
  const filterConfigs: GameFilterConfig[] = useMemo(
    () =>
      (schema.filters ?? []).map((f) => {
        const opts = resolveFilterOptions(f, rows)
        return {
          key: f.key,
          label: f.label,
          value: filterValues[f.key] ?? '',
          options: [{ value: '', label: `All ${f.label}` }, ...opts],
          onChange: (value: string) =>
            setFilterValues((prev) => ({ ...prev, [f.key]: value })),
        }
      }),
    [schema.filters, rows, filterValues],
  )

  const handleSortChange = (column: string, direction: SortDirection) => {
    if (!direction) {
      setSortKey(null)
    } else {
      setSortKey(column)
      setSortDir(direction)
    }
  }

  const handleRowClick = (row: Record<string, unknown>) => {
    const r = row as unknown as Row
    if (schema.onRowClick) schema.onRowClick(r)
    else if (schema.rowHref) navigate(schema.rowHref(r))
  }

  const selectedRows = useMemo(
    () =>
      derived.matched.filter((r) =>
        selectedKeys.includes(schema.getRowKey(r)),
      ),
    [derived.matched, selectedKeys, schema],
  )

  const showToggle = !!schema.view?.modes && schema.view.modes.length > 1
  const asCards = viewMode === 'grid' && !!schema.view?.renderCard

  const closeEditor = () => setEditState({ open: false, row: null })

  return (
    <Box data-game-component="schema-list" data-entity={schema.entity}>
      {/* Toolbar: create button + view toggle */}
      {(editor || showToggle) && (
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 2,
            mb: 2,
          }}
        >
          <Box>
            {editor && (
              <GameButton
                variant="primary"
                size="sm"
                onClick={() => setEditState({ open: true, row: null })}
              >
                {editor.createLabel ?? 'New'}
              </GameButton>
            )}
          </Box>
          {showToggle && (
            <ViewModeToggle
              value={viewMode}
              onChange={setViewMode}
              modes={schema.view!.modes}
            />
          )}
        </Box>
      )}

      <GameSearchFilterPanel
        showSearch={!!schema.search}
        searchPlaceholder={schema.search?.placeholder}
        searchValue={query}
        onSearchChange={schema.search ? setQuery : undefined}
        filters={filterConfigs}
        glowColor={glowColor}
      />

      {/* Bulk action bar */}
      {selectable && selectedRows.length > 0 && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            mb: 1.5,
            px: 1,
          }}
        >
          <span style={{ color: 'var(--game-text-muted)', fontSize: 13 }}>
            {selectedRows.length} selected
          </span>
          {bulkActions.map((a) => (
            <GameButton
              key={a.id}
              size="sm"
              variant={a.destructive ? 'danger' : 'secondary'}
              startIcon={a.icon}
              onClick={() => runAction(a as ActionSpec<unknown, E>, selectedRows)}
            >
              {a.label}
            </GameButton>
          ))}
        </Box>
      )}

      {asCards ? (
        <Box
          sx={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
            gap: 2,
          }}
        >
          {derived.page.map((r) => (
            <React.Fragment key={schema.getRowKey(r)}>
              {schema.view!.renderCard!(r, context)}
            </React.Fragment>
          ))}
        </Box>
      ) : (
        <GameDataTable
          columns={tableColumns}
          data={derived.page as unknown as Record<string, unknown>[]}
          getRowKey={(row) => schema.getRowKey(row as unknown as Row)}
          loading={loading}
          emptyMessage={schema.emptyMessage}
          glowColor={glowColor}
          sortColumn={sortKey ?? undefined}
          sortDirection={sortKey ? sortDir : null}
          onSortChange={handleSortChange}
          onRowClick={
            schema.onRowClick || schema.rowHref ? handleRowClick : undefined
          }
          selectable={selectable}
          selectedKeys={selectable ? selectedKeys : undefined}
          onSelectionChange={selectable ? setSelectedKeys : undefined}
          agentId={agentId}
        />
      )}

      {schema.pagination && derived.totalPages > 1 && (
        <Box sx={{ mt: 2 }}>
          <GamePaginationControls
            page={page}
            totalPages={derived.totalPages}
            onPageChange={setPage}
          />
        </Box>
      )}

      {/* Create/edit dialog */}
      {editor && (
        <GameDialog
          open={editState.open}
          onClose={closeEditor}
          size="lg"
          title={
            editor.title
              ? editor.title(editState.row)
              : editState.row
                ? 'Edit'
                : (editor.createLabel ?? 'New')
          }
        >
          {editState.open && (
            <SchemaEditor
              schema={editor.schema}
              context={{
                entity: editState.row,
                mode: editState.row ? 'edit' : 'create',
                variant: editor.variant
                  ? editor.variant(editState.row)
                  : context.variant,
                ecosystemSlug: context.ecosystemSlug,
                viewer: context.viewer,
              }}
              initialValues={editor.initialValues(editState.row)}
              onSubmit={async (values) => {
                await editor.onSubmit(values, editState.row)
                closeEditor()
              }}
              onCancel={closeEditor}
              submitLabel={editor.submitLabel}
              loading={editor.loading}
              agentId={agentId}
            />
          )}
        </GameDialog>
      )}

      {/* Action confirmation */}
      {pendingConfirm && (
        <GameDialog
          open
          onClose={() => setPendingConfirm(null)}
          title={pendingConfirm.action.confirm?.title ?? pendingConfirm.action.label}
          description={
            typeof pendingConfirm.action.confirm?.message === 'function'
              ? pendingConfirm.action.confirm.message(pendingConfirm.target)
              : pendingConfirm.action.confirm?.message
          }
          actions={
            <>
              <GameButton variant="ghost" onClick={() => setPendingConfirm(null)}>
                Cancel
              </GameButton>
              <GameButton
                variant={pendingConfirm.action.destructive ? 'danger' : 'primary'}
                onClick={() => {
                  const { action, target } = pendingConfirm
                  setPendingConfirm(null)
                  action.onClick(target)
                }}
              >
                {pendingConfirm.action.confirm?.confirmLabel ?? 'Confirm'}
              </GameButton>
            </>
          }
        />
      )}
    </Box>
  )
}

export default SchemaList
