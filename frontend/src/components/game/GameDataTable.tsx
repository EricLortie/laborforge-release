import React, { forwardRef, useMemo, useState } from 'react'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import SortDescIcon from '@mui/icons-material/KeyboardArrowDown'
import SortAscIcon from '@mui/icons-material/KeyboardArrowUp'
import SortNoneIcon from '@mui/icons-material/UnfoldMore'
import {
  Box,
  Checkbox,
  Collapse,
  IconButton,
  Skeleton,
  Typography,
  styled
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameDataTable Component
 *
 * A video game-styled data table for analytics and admin pages.
 * Features sortable columns, selection, pagination, and game-themed styling.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameTableSize = 'sm' | 'md' | 'lg'
export type SortDirection = 'asc' | 'desc' | null

export interface GameTableColumn<T = Record<string, unknown>> {
  /** Unique column key */
  key: string
  /** Column header label */
  label: string
  /** Column width (CSS value) */
  width?: string | number
  /** Enable sorting */
  sortable?: boolean
  /** Text alignment */
  align?: 'left' | 'center' | 'right'
  /** Custom cell renderer */
  render?: (value: unknown, row: T, index: number) => React.ReactNode
  /** Hide on mobile */
  hideOnMobile?: boolean
}

export interface GameDataTableProps<T = Record<string, unknown>> {
  /** Column definitions */
  columns: GameTableColumn<T>[]
  /** Data rows */
  data: T[]
  /** Row key accessor. `index` is the row's position and is useful as a tie-breaker
   *  when the row's natural identifier may collide (e.g. provider tables that show
   *  the same `provider_name` twice). Existing callers that ignore the second arg
   *  continue to work. */
  getRowKey: (row: T, index: number) => string | number
  /** Size variant */
  size?: GameTableSize
  /** Enable row selection */
  selectable?: boolean
  /** Selected row keys */
  selectedKeys?: (string | number)[]
  /** Selection change handler */
  onSelectionChange?: (keys: (string | number)[]) => void
  /** Row click handler */
  onRowClick?: (row: T, index: number) => void
  /** Current sort column */
  sortColumn?: string
  /** Current sort direction */
  sortDirection?: SortDirection
  /** Sort change handler */
  onSortChange?: (column: string, direction: SortDirection) => void
  /** Loading state */
  loading?: boolean
  /** Loading rows count */
  loadingRows?: number
  /** Empty state message */
  emptyMessage?: string
  /** Custom glow color */
  glowColor?: string
  /** Striped rows */
  striped?: boolean
  /** Hoverable rows */
  hoverable?: boolean
  /** Additional className */
  className?: string

  // ----- Expandable rows -----
  // When `renderExpandedRow` is provided, GameDataTable prepends an
  // expand-icon column (chevron toggle) on the left. Each expanded row
  // renders the result of `renderExpandedRow(row, index)` inside a
  // full-width `<TableCell colSpan>` below the data row, with a Collapse
  // animation. Use `isRowExpandable` to opt rows out of being toggled
  // (e.g. servers with no nested tools render no chevron, no detail row).
  /** Render the expanded detail content for a row */
  renderExpandedRow?: (row: T, index: number) => React.ReactNode
  /** Per-row opt-in for expansion (default: every row is expandable when renderExpandedRow is set) */
  isRowExpandable?: (row: T) => boolean
  /** Controlled expanded keys (uncontrolled if omitted) */
  expandedKeys?: (string | number)[]
  /** Handler called when the user toggles a row's expansion */
  onExpandToggle?: (key: string | number) => void

  // Agent accessibility props
  agentId?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig = {
  sm: {
    headerPadding: '10px 12px',
    cellPadding: '8px 12px',
    fontSize: '0.8rem',
    headerSize: '0.75rem',
  },
  md: {
    headerPadding: '12px 16px',
    cellPadding: '12px 16px',
    fontSize: '0.875rem',
    headerSize: '0.8rem',
  },
  lg: {
    headerPadding: '16px 20px',
    cellPadding: '16px 20px',
    fontSize: '0.95rem',
    headerSize: '0.85rem',
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================
//
// All styling sourced from the GameTheme CSS variables (defined in
// `components/game/theme/utils.ts` and applied by `GameThemeProvider`).
// We do NOT key off `theme.palette.mode` — that's the legacy MUI palette
// mode the platform has migrated away from. The game theme is always-on,
// presets handle dark/light variation, and all visual contracts route
// through CSS vars.

// TableWrapper: matches GameCard's surface signature so data tables sit
// visually with the rest of the platform. Adds:
// - Backdrop blur for the glassmorphism look
// - Top-of-card inner glow (radial gradient ::after)
// - Proper depth via box-shadow + inset highlight
// - Bracket corner accents (positioned via the four ::before / outer corners
//   below — implemented as four absolutely-positioned spans inside the wrapper
//   so they don't conflict with `overflowX: auto`).
const TableWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  position: 'relative',
  width: '100%',
  overflowX: 'auto',
  // The wrapper itself gets the GameCard surface treatment; the table inside
  // sits on this background, so we don't need a separate background on rows
  // unless they're striped/selected/hovered.
  borderRadius: 'var(--game-radius-md)',
  background: 'var(--game-surface-medium)',
  border: '1px solid var(--game-border-subtle)',
  backdropFilter: 'blur(var(--game-blur-medium))',
  WebkitBackdropFilter: 'blur(var(--game-blur-medium))',
  boxShadow: `
    0 4px 20px rgba(0, 0, 0, 0.3),
    inset 0 1px 0 rgba(255, 255, 255, 0.05)
  `,

  // Atmospheric inner glow at the top of the card (matches GameCard ::after).
  // Lives inside the wrapper but doesn't intercept clicks.
  '&::after': {
    content: '""',
    position: 'absolute',
    inset: 0,
    borderRadius: 'inherit',
    background: `radial-gradient(
      ellipse at 50% 0%,
      ${$glowColor}10 0%,
      transparent 70%
    )`,
    pointerEvents: 'none',
    // Sit above the surface tint, below the table content
    zIndex: 0,
  },

  '&::-webkit-scrollbar': {
    height: '8px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'var(--game-surface-dark)',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium)',
    borderRadius: '4px',
    '&:hover': {
      background: 'var(--game-border-bright)',
    },
  },
}))

// Bracket corner accent — same primitive GameCard uses, slightly smaller size
// tuned for tables (which tend to be wider than they are tall, so the corner
// marks should be subtle rather than dominant).
const BracketCorner = styled('span', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $position: 'tl' | 'tr' | 'bl' | 'br'; $glowColor: string }>(
  ({ $position, $glowColor }) => {
    const size = '14px'
    const offset = '8px'
    const borderWidth = '1.5px'
    return {
      position: 'absolute',
      width: size,
      height: size,
      pointerEvents: 'none',
      opacity: 0.55,
      zIndex: 1,
      ...($position === 'tl' && {
        top: offset,
        left: offset,
        borderTop: `${borderWidth} solid ${$glowColor}`,
        borderLeft: `${borderWidth} solid ${$glowColor}`,
      }),
      ...($position === 'tr' && {
        top: offset,
        right: offset,
        borderTop: `${borderWidth} solid ${$glowColor}`,
        borderRight: `${borderWidth} solid ${$glowColor}`,
      }),
      ...($position === 'bl' && {
        bottom: offset,
        left: offset,
        borderBottom: `${borderWidth} solid ${$glowColor}`,
        borderLeft: `${borderWidth} solid ${$glowColor}`,
      }),
      ...($position === 'br' && {
        bottom: offset,
        right: offset,
        borderBottom: `${borderWidth} solid ${$glowColor}`,
        borderRight: `${borderWidth} solid ${$glowColor}`,
      }),
    }
  }
)

const StyledTable = styled('table')({
  width: '100%',
  borderCollapse: 'collapse',
  minWidth: '600px',
  // Sit above the wrapper's ::after glow.
  position: 'relative',
  zIndex: 1,
  // Defense in depth against legacy `table { background: var(--surface-1) }`
  // in index.css. We want the dark wrapper surface to show through; cells own
  // their own backgrounds (hover/select tints).
  background: 'transparent',
})

const TableHead = styled('thead', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  // Stronger top-band gradient so the header reads as a distinct section,
  // not just slightly-tinted body rows.
  background: `linear-gradient(180deg, ${$glowColor}1f 0%, ${$glowColor}08 60%, transparent 100%)`,
  borderBottom: `1px solid ${$glowColor}33`,
}))

interface TableHeaderCellProps {
  $size: GameTableSize
  $align: 'left' | 'center' | 'right'
  $sortable: boolean
  $glowColor: string
}

const TableHeaderCell = styled('th', {
  shouldForwardProp: shouldForwardTransientProp,
})<TableHeaderCellProps>(
  ({ $size, $align, $sortable, $glowColor }) => {
    const config = sizeConfig[$size]
    return {
      padding: config.headerPadding,
      textAlign: $align,
      fontFamily: '"Rajdhani", var(--game-font-heading)',
      fontSize: config.headerSize,
      fontWeight: 700,
      // Brighter than the previous `text-muted` so the header reads as
      // first-class GameTheme chrome (matches GameCard / GameButton headings).
      color: 'var(--game-text-secondary)',
      textTransform: 'uppercase',
      letterSpacing: '0.08em',
      whiteSpace: 'nowrap',
      cursor: $sortable ? 'pointer' : 'default',
      userSelect: 'none',
      transition: 'color var(--game-transition-fast) ease',

      '&:hover': $sortable ? {
        color: $glowColor,
      } : {},
    }
  }
)

const HeaderContent = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '6px',
})

const SortIcon = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $active: boolean; $glowColor: string }>(
  ({ $active, $glowColor }) => ({
    display: 'flex',
    alignItems: 'center',
    color: $active ? $glowColor : 'var(--game-text-muted)',
    opacity: $active ? 1 : 0.5,
    transition: 'all var(--game-transition-fast) ease',

    '& svg': {
      fontSize: '16px',
    },
  })
)

interface TableRowProps {
  $striped: boolean
  $hoverable: boolean
  $clickable: boolean
  $selected: boolean
  $glowColor: string
  $index: number
}

const TableRow = styled('tr', {
  shouldForwardProp: shouldForwardTransientProp,
})<TableRowProps>(
  ({ $striped, $hoverable, $clickable, $selected, $glowColor, $index }) => ({
    borderBottom: '1px solid var(--game-border-subtle)',
    transition:
      'background var(--game-transition-fast) ease, box-shadow var(--game-transition-fast) ease',
    cursor: $clickable ? 'pointer' : 'default',

    ...($striped && $index % 2 === 1 && {
      background: 'var(--game-surface-transparent)',
    }),

    ...($selected && {
      background: `${$glowColor}15`,
      // Slightly thicker accent strip + inner glow so a selected row reads
      // distinctly from a hovered one.
      boxShadow: `inset 3px 0 0 ${$glowColor}, inset 0 0 24px ${$glowColor}10`,
    }),

    ...($hoverable && {
      '&:hover': {
        // Tint hover with the glow color — matches GameButton / GameCard's
        // accent-on-hover rather than the previous neutral surface-light.
        background: $selected ? `${$glowColor}22` : `${$glowColor}10`,
        boxShadow: $selected
          ? `inset 3px 0 0 ${$glowColor}, inset 0 0 24px ${$glowColor}18`
          : `inset 2px 0 0 ${$glowColor}50`,
      },
    }),
  })
)

interface TableCellProps {
  $size: GameTableSize
  $align: 'left' | 'center' | 'right'
}

const TableCell = styled('td', {
  shouldForwardProp: shouldForwardTransientProp,
})<TableCellProps>(({ $size, $align }) => {
  const config = sizeConfig[$size]
  return {
    padding: config.cellPadding,
    textAlign: $align,
    fontFamily: 'var(--game-font-body)',
    fontSize: config.fontSize,
    color: 'var(--game-text-primary)',
    verticalAlign: 'middle',
  }
})

const StyledCheckbox = styled(Checkbox, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  padding: '4px',
  color: 'var(--game-text-muted)',

  '&.Mui-checked': {
    color: $glowColor,
  },

  '& svg': {
    fontSize: '18px',
  },
}))

const EmptyState = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '40px 20px',
})

const EmptyText = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.9rem',
  color: 'var(--game-text-muted)',
})

const SkeletonCell = styled(Skeleton)({
  borderRadius: '4px',
  backgroundColor: 'var(--game-surface-dark)',
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameDataTable = forwardRef<HTMLDivElement, GameDataTableProps>(
  function GameDataTable<T extends Record<string, unknown>>(
    {
      columns,
      data,
      getRowKey,
      size = 'md',
      selectable = false,
      selectedKeys = [],
      onSelectionChange,
      onRowClick,
      sortColumn,
      sortDirection,
      onSortChange,
      loading = false,
      loadingRows = 5,
      emptyMessage = 'No data available',
      glowColor = 'var(--game-primary)',
      striped = false,
      hoverable = true,
      className,
      renderExpandedRow,
      isRowExpandable,
      expandedKeys,
      onExpandToggle,
      agentId,
    }: GameDataTableProps<T>,
    ref: React.ForwardedRef<HTMLDivElement>
  ) {
    const allSelected = data.length > 0 && selectedKeys.length === data.length
    const someSelected = selectedKeys.length > 0 && selectedKeys.length < data.length

    // Uncontrolled-by-default expansion state. If `expandedKeys` is supplied,
    // we treat it as the source of truth (controlled mode).
    const [internalExpanded, setInternalExpanded] = useState<Set<string | number>>(new Set())
    const expandableEnabled = !!renderExpandedRow
    const effectiveExpanded = useMemo(
      () => new Set<string | number>(expandedKeys ?? Array.from(internalExpanded)),
      [expandedKeys, internalExpanded]
    )
    const toggleExpand = (key: string | number) => {
      onExpandToggle?.(key)
      if (expandedKeys !== undefined) return // controlled
      setInternalExpanded((prev) => {
        const next = new Set(prev)
        if (next.has(key)) next.delete(key)
        else next.add(key)
        return next
      })
    }
    const totalColSpan =
      columns.length + (selectable ? 1 : 0) + (expandableEnabled ? 1 : 0)

    const handleSelectAll = () => {
      if (!onSelectionChange) return
      if (allSelected) {
        onSelectionChange([])
      } else {
        onSelectionChange(data.map(getRowKey))
      }
    }

    const handleSelectRow = (key: string | number) => {
      if (!onSelectionChange) return
      if (selectedKeys.includes(key)) {
        onSelectionChange(selectedKeys.filter((k) => k !== key))
      } else {
        onSelectionChange([...selectedKeys, key])
      }
    }

    const handleSort = (column: string) => {
      if (!onSortChange) return
      let newDirection: SortDirection = 'asc'
      if (sortColumn === column) {
        if (sortDirection === 'asc') newDirection = 'desc'
        else if (sortDirection === 'desc') newDirection = null
      }
      onSortChange(column, newDirection)
    }

    const getSortIcon = (column: string) => {
      if (sortColumn !== column || !sortDirection) {
        return <SortNoneIcon />
      }
      return sortDirection === 'asc' ? <SortAscIcon /> : <SortDescIcon />
    }

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'data-table',
      'data-size': size,
      'data-loading': loading ? 'true' : 'false',
      'data-row-count': String(data.length),
      ...(agentId && { 'data-agent-id': agentId }),
    }

    const renderLoadingRows = () => {
      return Array.from({ length: loadingRows }).map((_, rowIndex) => (
        <TableRow
          key={`loading-${rowIndex}`}
          $striped={striped}
          $hoverable={false}
          $clickable={false}
          $selected={false}
          $glowColor={glowColor}
          $index={rowIndex}
        >
          {selectable && (
            <TableCell $size={size} $align="center" style={{ width: '48px' }}>
              <SkeletonCell variant="rectangular" width={18} height={18} />
            </TableCell>
          )}
          {expandableEnabled && (
            <TableCell $size={size} $align="center" style={{ width: '40px' }} />
          )}
          {columns.map((col) => (
            <TableCell
              key={col.key}
              $size={size}
              $align={col.align || 'left'}
              style={{ width: col.width }}
            >
              <SkeletonCell variant="text" width="80%" height={20} />
            </TableCell>
          ))}
        </TableRow>
      ))
    }

    return (
      <TableWrapper ref={ref} className={className} $glowColor={glowColor} {...agentDataAttrs}>
        {/* Bracket-corner accents — same primitive vocabulary as GameCard so
            data tables sit visually with the rest of the platform. */}
        <BracketCorner $position="tl" $glowColor={glowColor} />
        <BracketCorner $position="tr" $glowColor={glowColor} />
        <BracketCorner $position="bl" $glowColor={glowColor} />
        <BracketCorner $position="br" $glowColor={glowColor} />
        <StyledTable>
          <TableHead $glowColor={glowColor}>
            <tr>
              {selectable && (
                <TableHeaderCell
                  $size={size}
                  $align="center"
                  $sortable={false}
                  $glowColor={glowColor}
                  style={{ width: '48px' }}
                >
                  <StyledCheckbox
                    $glowColor={glowColor}
                    checked={allSelected}
                    indeterminate={someSelected}
                    onChange={handleSelectAll}
                    size="small"
                  />
                </TableHeaderCell>
              )}
              {expandableEnabled && (
                <TableHeaderCell
                  $size={size}
                  $align="center"
                  $sortable={false}
                  $glowColor={glowColor}
                  style={{ width: '40px' }}
                  aria-hidden="true"
                />
              )}
              {columns.map((col) => (
                <TableHeaderCell
                  key={col.key}
                  $size={size}
                  $align={col.align || 'left'}
                  $sortable={!!col.sortable}
                  $glowColor={glowColor}
                  onClick={() => col.sortable && handleSort(col.key)}
                  style={{ width: col.width }}
                >
                  <HeaderContent
                    sx={{ justifyContent: col.align === 'right' ? 'flex-end' : 'flex-start' }}
                  >
                    {col.label}
                    {col.sortable && (
                      <SortIcon
                        $active={sortColumn === col.key && !!sortDirection}
                        $glowColor={glowColor}
                      >
                        {getSortIcon(col.key)}
                      </SortIcon>
                    )}
                  </HeaderContent>
                </TableHeaderCell>
              ))}
            </tr>
          </TableHead>
          <tbody>
            {loading ? (
              renderLoadingRows()
            ) : data.length === 0 ? (
              <tr>
                <td colSpan={totalColSpan}>
                  <EmptyState>
                    <EmptyText>{emptyMessage}</EmptyText>
                  </EmptyState>
                </td>
              </tr>
            ) : (
              data.map((row, index) => {
                const rowKey = getRowKey(row, index)
                const isSelected = selectedKeys.includes(rowKey)
                const rowIsExpandable =
                  expandableEnabled && (isRowExpandable ? isRowExpandable(row) : true)
                const isExpanded = rowIsExpandable && effectiveExpanded.has(rowKey)

                return (
                  <React.Fragment key={rowKey}>
                    <TableRow
                      $striped={striped}
                      $hoverable={hoverable}
                      $clickable={!!onRowClick || rowIsExpandable}
                      $selected={isSelected}
                      $glowColor={glowColor}
                      $index={index}
                      onClick={() => {
                        if (onRowClick) {
                          onRowClick(row, index)
                        } else if (rowIsExpandable) {
                          toggleExpand(rowKey)
                        }
                      }}
                    >
                      {selectable && (
                        <TableCell $size={size} $align="center" style={{ width: '48px' }}>
                          <StyledCheckbox
                            $glowColor={glowColor}
                            checked={isSelected}
                            onChange={(e) => {
                              e.stopPropagation()
                              handleSelectRow(rowKey)
                            }}
                            onClick={(e) => e.stopPropagation()}
                            size="small"
                          />
                        </TableCell>
                      )}
                      {expandableEnabled && (
                        <TableCell $size={size} $align="center" style={{ width: '40px' }}>
                          {rowIsExpandable && (
                            <IconButton
                              size="small"
                              onClick={(e) => {
                                e.stopPropagation()
                                toggleExpand(rowKey)
                              }}
                              sx={{
                                p: 0.5,
                                color: 'var(--game-text-muted)',
                                '&:hover': { color: glowColor },
                              }}
                              aria-label={isExpanded ? 'Collapse row' : 'Expand row'}
                              aria-expanded={isExpanded}
                            >
                              {isExpanded ? (
                                <ExpandLessIcon fontSize="small" />
                              ) : (
                                <ExpandMoreIcon fontSize="small" />
                              )}
                            </IconButton>
                          )}
                        </TableCell>
                      )}
                      {columns.map((col) => {
                        const value = row[col.key]
                        const content = col.render
                          ? col.render(value, row, index)
                          : String(value ?? '')

                        return (
                          <TableCell
                            key={col.key}
                            $size={size}
                            $align={col.align || 'left'}
                            style={{ width: col.width }}
                          >
                            {content}
                          </TableCell>
                        )
                      })}
                    </TableRow>
                    {rowIsExpandable && (
                      <tr>
                        <td
                          colSpan={totalColSpan}
                          style={{
                            padding: 0,
                            borderBottom: isExpanded
                              ? '1px solid var(--game-border-subtle)'
                              : 'none',
                          }}
                        >
                          <Collapse in={isExpanded} timeout="auto" unmountOnExit>
                            <Box
                              sx={{
                                background: 'var(--game-surface-transparent)',
                                color: 'var(--game-text-primary)',
                              }}
                              data-game-component="data-table-detail"
                            >
                              {renderExpandedRow!(row, index)}
                            </Box>
                          </Collapse>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                )
              })
            )}
          </tbody>
        </StyledTable>
      </TableWrapper>
    )
  }
) as <T extends Record<string, unknown>>(
  props: GameDataTableProps<T> & { ref?: React.ForwardedRef<HTMLDivElement> }
) => React.ReactElement

export default GameDataTable
