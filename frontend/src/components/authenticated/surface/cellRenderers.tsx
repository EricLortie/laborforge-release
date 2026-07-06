import React from 'react'
import { GameChip } from '../../game'

/**
 * Surface foundation — the cell/column renderer registry.
 *
 * A list column (and, later, a detail row or dashboard tile) names a renderer
 * `type`; the registry maps it to a GameTheme-rendered cell. New display types
 * are added here once rather than re-implemented per page. A column can always
 * fall back to a bespoke `render`, but the common cases route through here so
 * the look stays consistent and agent-legible.
 */
export type CellRenderer = (value: unknown) => React.ReactNode

const muted = (text: string): React.ReactNode => (
  <span style={{ color: 'var(--game-text-muted)' }}>{text}</span>
)

const text: CellRenderer = (value) =>
  value === null || value === undefined || value === ''
    ? muted('—')
    : String(value)

const datetime: CellRenderer = (value) => {
  if (value === null || value === undefined || value === '') return muted('—')
  const d = new Date(value as string)
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString()
}

const boolean: CellRenderer = (value) =>
  value ? (
    <span style={{ color: 'var(--game-success, var(--game-primary))' }}>✓</span>
  ) : (
    muted('—')
  )

const chip: CellRenderer = (value) =>
  value === null || value === undefined || value === ''
    ? muted('—')
    : <GameChip label={String(value)} size="small" variant="outlined" />

const CELL_RENDERERS: Record<string, CellRenderer> = {
  text,
  datetime,
  boolean,
  chip,
}

/** Register (or override) a named cell renderer for the whole family. */
export function registerCellRenderer(type: string, renderer: CellRenderer): void {
  CELL_RENDERERS[type] = renderer
}

/** Resolve a renderer by name, falling back to plain text. */
export function getCellRenderer(type: string | undefined): CellRenderer {
  return (type && CELL_RENDERERS[type]) || text
}
