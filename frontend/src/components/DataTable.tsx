import React from 'react'
import ArrowDownward from '@mui/icons-material/ArrowDownward'
import ArrowUpward from '@mui/icons-material/ArrowUpward'
import {
  Box,
  IconButton,
  Paper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography
} from '@mui/material'
import { useTheme } from '@mui/material/styles'


export type SortDirection = 'asc' | 'desc' | null

/**
 * A single column in our table.
 *
 * - `field` can now be any string (so you can do "actions" or real fields)
 * - supply EITHER `valueGetter` OR `renderCell` if you don't want the fallback
 */
export interface Column<T> {
  /** this was widened to `string` so virtual columns like "actions" work */
  field: string

  /** what shows in the header */
  headerName: string

  /** fixed pixel width */
  width?: number

  /** flex weight (turns into % of remaining space) */
  flex?: number

  /**
   * Pin the column to the right edge (useful for Actions).
   * Works best when the table is horizontally scrollable.
   */
  stickyRight?: boolean

  /**
   * Pin the column to the left edge.
   * Note: This currently assumes `width` is provided for sticky-left columns so offsets can be computed.
   */
  stickyLeft?: boolean

  /** reserved for sorting in the future */
  sortable?: boolean

  /** use this to pull a simple value out of row */
  valueGetter?: (params: { row: T }) => React.ReactNode

  /** or use this to render arbitrary JSX */
  renderCell?: (params: { row: T }) => React.ReactNode
}

export interface DataTableProps<T> {
  columns: Column<T>[]
  rows: T[]
  autoHeight?: boolean
  maxHeight?: number | string
  sortField?: string
  sortDirection?: SortDirection
  onSort?: (field: string, direction: SortDirection) => void
}

export default function DataTable<T extends object>({
  columns,
  rows,
  autoHeight = false,
  maxHeight = 400,
  sortField,
  sortDirection,
  onSort
}: DataTableProps<T>) {
  const theme = useTheme()

  const stickyLeftOffsets = React.useMemo(() => {
    const offsets = new Map<string, number>()
    let running = 0
    for (const col of columns) {
      if (col.stickyLeft) {
        offsets.set(col.field, running)
        running += typeof col.width === 'number' ? col.width : 0
      }
    }
    return offsets
  }, [columns])

  const totalFlex = React.useMemo(
    () => columns.reduce((sum, c) => sum + (c.flex ?? 0), 0),
    [columns]
  )

  const handleSort = (field: string) => {
    if (!onSort) return
    
    let newDirection: SortDirection
    if (sortField === field) {
      if (sortDirection === 'asc') {
        newDirection = 'desc'
      } else if (sortDirection === 'desc') {
        newDirection = null
      } else {
        newDirection = 'asc'
      }
    } else {
      newDirection = 'asc'
    }
    
    onSort(field, newDirection)
  }

  const getSortIcon = (field: string) => {
    if (sortField !== field) return null
    return sortDirection === 'asc' ? <ArrowUpward fontSize="small" /> : <ArrowDownward fontSize="small" />
  }

  return (
    <TableContainer
      component={Paper}
      sx={{
        // Always allow horizontal scroll so wide tables don't clip important columns (e.g., Actions).
        overflowX: 'auto',
        ...(!autoHeight ? { maxHeight, overflowY: 'auto' } : {}),
        bgcolor: 'background.paper',
        '& .MuiTable-root': {
          bgcolor: 'background.paper'
        },
        '& .MuiTableContainer-root': {
          bgcolor: 'background.paper'
        }
      }}
    >
      <Table
        size="small"
        stickyHeader={!autoHeight}
        sx={{ 
          tableLayout: 'auto',
          minWidth: 'max-content',
          width: 'max-content',
          bgcolor: 'background.paper'
        }}
      >
        <TableHead>
          <TableRow>
            {columns.map((col) => {
              let width: number | string | undefined
              if (col.width != null) {
                width = col.width
              } else if (col.flex && totalFlex > 0) {
                width = `${(col.flex / totalFlex) * 100}%`
              }

              const isSortable = col.sortable !== false && col.field !== 'actions'
              const stickyRight = !!col.stickyRight
              const stickyLeft = !!col.stickyLeft
              const stickyLeftOffset = stickyLeft ? stickyLeftOffsets.get(col.field) ?? 0 : 0

              return (
                <TableCell
                  key={col.field}
                  sx={{
                    ...(width != null ? { width, minWidth: width } : {}),
                    bgcolor: 'background.paper',
                    color: 'text.primary',
                    fontWeight: 600,
                    position: 'sticky',
                    top: 0,
                    zIndex: 1,
                    ...(stickyLeft
                      ? {
                          left: stickyLeftOffset,
                          zIndex: 3,
                          boxShadow: '8px 0 12px -12px rgba(0,0,0,0.6)',
                        }
                      : {}),
                    ...(stickyRight
                      ? {
                          right: 0,
                          zIndex: 2,
                          boxShadow: '-8px 0 12px -12px rgba(0,0,0,0.6)',
                        }
                      : {}),
                    borderBottom: `1px solid ${theme.palette.divider}`,
                    cursor: isSortable ? 'pointer' : 'default',
                    // Prevent header overflow
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                    '&:hover': isSortable ? {
                      backgroundColor: theme.palette.action.hover
                    } : {}
                  }}
                  onClick={isSortable ? () => handleSort(col.field) : undefined}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <Typography variant="body2" noWrap>{col.headerName}</Typography>
                    {getSortIcon(col.field)}
                  </Box>
                </TableCell>
              )
            })}
          </TableRow>
        </TableHead>

        <TableBody>
          {rows.map((row, ri) => (
            <TableRow
              key={ri}
              sx={{
                bgcolor: 'background.paper',
                '&:hover': {
                  backgroundColor: theme.palette.action.hover
                },
                '&:nth-of-type(even)': {
                  bgcolor: 'var(--game-surface-transparent)'
                }
              }}
            >
              {columns.map((col) => {
                // decide what to render
                const content = col.renderCell
                  ? col.renderCell({ row })
                  : col.valueGetter
                  ? col.valueGetter({ row })
                  : // fallback – you can remove this if you force everyone to use one of the two above
                    ((row as any)[col.field] as React.ReactNode) || ''

                let width: number | string | undefined
                if (col.width != null) {
                  width = col.width
                } else if (col.flex && totalFlex > 0) {
                  width = `${(col.flex / totalFlex) * 100}%`
                }
                const stickyRight = !!col.stickyRight
                const stickyLeft = !!col.stickyLeft
                const stickyLeftOffset = stickyLeft ? stickyLeftOffsets.get(col.field) ?? 0 : 0

                return (
                  <TableCell
                    key={col.field}
                    sx={{
                      ...(width != null ? { width, minWidth: width } : {}),
                      bgcolor: 'inherit',
                      color: 'text.primary',
                      borderBottom: `1px solid ${theme.palette.divider}`,
                      ...(stickyLeft
                        ? {
                            position: 'sticky',
                            left: stickyLeftOffset,
                            zIndex: 2,
                            bgcolor: 'inherit',
                            boxShadow: '8px 0 12px -12px rgba(0,0,0,0.6)',
                          }
                        : {}),
                      ...(stickyRight
                        ? {
                            position: 'sticky',
                            right: 0,
                            zIndex: 1,
                            // Keep Actions readable over alternating row backgrounds.
                            bgcolor: 'var(--game-surface-medium)',
                            boxShadow: '-8px 0 12px -12px rgba(0,0,0,0.6)',
                          }
                        : {}),
                      // Allow content to wrap for multi-line content
                      whiteSpace: 'normal',
                      wordBreak: 'break-word',
                      verticalAlign: 'top',
                      '& > *': {
                        maxWidth: '100%'
                      }
                    }}
                  >
                    {content}
                  </TableCell>
                )
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </TableContainer>
  )
}
