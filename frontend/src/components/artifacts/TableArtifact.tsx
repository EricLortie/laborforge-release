import React, { useMemo, useState } from 'react'
import ClearIcon from '@mui/icons-material/Clear'
import DownloadIcon from '@mui/icons-material/Download'
import FilterIcon from '@mui/icons-material/FilterList'
import MoreIcon from '@mui/icons-material/MoreVert'
import {
  Box,
  Button,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TablePagination,
  TableRow,
  TableSortLabel,
  TextField,
  Typography
} from '@mui/material'
import { Artifact } from '../../types/artifacts'
import { GameChip, GameMenu, GameTooltip } from '../game'
/**
 * Table Artifact Component
 * 
 * Renders interactive data tables with sorting, filtering, and actions.
 * Follows Material-UI Table patterns used throughout LaborForge.
 */

interface TableArtifactProps {
  artifact: Artifact
}

type SortDirection = 'asc' | 'desc'

export const TableArtifact: React.FC<TableArtifactProps> = ({ artifact }) => {
  const { title, description, data } = artifact
  const { headers, rows, sortable = true, filterable = true } = data

  // State for sorting
  const [orderBy, setOrderBy] = useState<number | null>(null)
  const [order, setOrder] = useState<SortDirection>('asc')

  // State for filtering
  const [filterText, setFilterText] = useState('')
  const [showFilter, setShowFilter] = useState(false)

  // State for pagination
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(25)

  // State for actions menu
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null)
  const menuOpen = Boolean(anchorEl)

  // Handle sort
  const handleSort = (columnIndex: number) => {
    if (!sortable) return

    const isAsc = orderBy === columnIndex && order === 'asc'
    setOrder(isAsc ? 'desc' : 'asc')
    setOrderBy(columnIndex)
  }

  // Sort and filter rows
  const filteredAndSortedRows = useMemo(() => {
    let processed = [...rows]

    // Apply filter
    if (filterText && filterable) {
      processed = processed.filter((row: any[]) =>
        row.some((cell: any) => 
          String(cell).toLowerCase().includes(filterText.toLowerCase())
        )
      )
    }

    // Apply sort
    if (orderBy !== null && sortable) {
      processed.sort((a, b) => {
        const aVal = a[orderBy]
        const bVal = b[orderBy]

        // Handle numbers
        if (typeof aVal === 'number' && typeof bVal === 'number') {
          return order === 'asc' ? aVal - bVal : bVal - aVal
        }

        // Handle strings
        const aStr = String(aVal).toLowerCase()
        const bStr = String(bVal).toLowerCase()
        
        if (order === 'asc') {
          return aStr < bStr ? -1 : aStr > bStr ? 1 : 0
        } else {
          return bStr < aStr ? -1 : bStr > aStr ? 1 : 0
        }
      })
    }

    return processed
  }, [rows, orderBy, order, filterText, sortable, filterable])

  // Apply pagination
  const paginatedRows = useMemo(() => {
    const start = page * rowsPerPage
    const end = start + rowsPerPage
    return filteredAndSortedRows.slice(start, end)
  }, [filteredAndSortedRows, page, rowsPerPage])

  // Handlers for pagination
  const handleChangePage = (event: unknown, newPage: number) => {
    setPage(newPage)
  }

  const handleChangeRowsPerPage = (event: React.ChangeEvent<HTMLInputElement>) => {
    setRowsPerPage(parseInt(event.target.value, 10))
    setPage(0) // Reset to first page
  }

  // Handler for CSV export
  const handleExportCSV = () => {
    const csvContent = [
      headers.join(','), // Header row
      ...filteredAndSortedRows.map((row: any[]) => 
        row.map((cell: any) => {
          // Escape commas and quotes
          const cellStr = String(cell).replace(/"/g, '""')
          return cellStr.includes(',') ? `"${cellStr}"` : cellStr
        }).join(',')
      )
    ].join('\n')

    // Create blob and download
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' })
    const link = document.createElement('a')
    const url = URL.createObjectURL(blob)
    
    link.setAttribute('href', url)
    link.setAttribute('download', `${title || 'table'}.csv`)
    link.style.visibility = 'hidden'
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    
    setAnchorEl(null) // Close menu
  }

  // Reset page when filter changes
  React.useEffect(() => {
    setPage(0)
  }, [filterText])

  return (
    <Paper elevation={2} sx={{ mt: 2, overflow: 'hidden' }}>
      {/* Header */}
      <Box sx={{ p: 2, pb: 1, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <Box>
          <Typography variant="h6" component="div">
            {title}
          </Typography>
          {description && (
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
              {description}
            </Typography>
          )}
        </Box>
        
        <Box sx={{ display: 'flex', gap: 0.5 }}>
          {filterable && (
            <GameTooltip title={showFilter ? 'Hide filter' : 'Show filter'}>
              <IconButton 
                size="small" 
                onClick={() => setShowFilter(!showFilter)}
                color={showFilter ? 'primary' : 'default'}
              >
                <FilterIcon />
              </IconButton>
            </GameTooltip>
          )}
          
          <GameTooltip title="Export & Actions">
            <IconButton 
              size="small" 
              onClick={(e) => setAnchorEl(e.currentTarget)}
            >
              <MoreIcon />
            </IconButton>
          </GameTooltip>
          
          <GameMenu
            anchorEl={anchorEl}
            open={menuOpen}
            onClose={() => setAnchorEl(null)}
          >
            <MenuItem onClick={handleExportCSV}>
              <DownloadIcon fontSize="small" sx={{ mr: 1 }} />
              Export as CSV
            </MenuItem>
          </GameMenu>
        </Box>
      </Box>

      {/* Filter Input */}
      {showFilter && filterable && (
        <Box sx={{ px: 2, pb: 2 }}>
          <TextField
            size="small"
            fullWidth
            placeholder="Filter table..."
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            InputProps={{
              endAdornment: filterText && (
                <IconButton size="small" onClick={() => setFilterText('')}>
                  <ClearIcon fontSize="small" />
                </IconButton>
              )
            }}
          />
        </Box>
      )}

      {/* Table */}
      <TableContainer sx={{ maxHeight: 500 }}>
        <Table stickyHeader size="small">
          <TableHead>
            <TableRow>
              {headers.map((header: any, index: number) => (
                <TableCell key={index}>
                  {sortable ? (
                    <TableSortLabel
                      active={orderBy === index}
                      direction={orderBy === index ? order : 'asc'}
                      onClick={() => handleSort(index)}
                    >
                      <strong>{header}</strong>
                    </TableSortLabel>
                  ) : (
                    <strong>{header}</strong>
                  )}
                </TableCell>
              ))}
            </TableRow>
          </TableHead>
          <TableBody>
            {filteredAndSortedRows.length === 0 ? (
              <TableRow>
                <TableCell colSpan={headers.length} align="center">
                  <Typography variant="body2" color="text.secondary" sx={{ py: 3 }}>
                    {filterText ? 'No results found' : 'No data available'}
                  </Typography>
                </TableCell>
              </TableRow>
            ) : (
              paginatedRows.map((row: any[], rowIndex: number) => (
                <TableRow key={page * rowsPerPage + rowIndex} hover>
                  {row.map((cell: any, cellIndex: number) => (
                    <TableCell key={cellIndex}>
                      {renderCell(cell)}
                    </TableCell>
                  ))}
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </TableContainer>

      {/* Pagination */}
      {filteredAndSortedRows.length > 0 && (
        <TablePagination
          rowsPerPageOptions={[10, 25, 50, 100]}
          component="div"
          count={filteredAndSortedRows.length}
          rowsPerPage={rowsPerPage}
          page={page}
          onPageChange={handleChangePage}
          onRowsPerPageChange={handleChangeRowsPerPage}
          sx={{
            borderTop: 1,
            borderColor: 'divider'
          }}
          labelDisplayedRows={({ from, to, count }) => {
            const filtered = filterText ? ` (filtered from ${rows.length})` : ''
            return `${from}–${to} of ${count}${filtered}`
          }}
        />
      )}

      {/* Footer with capabilities */}
      <Box sx={{ p: 1, px: 2, borderTop: 1, borderColor: 'divider', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Typography variant="caption" color="text.secondary">
          {filteredAndSortedRows.length === 0 ? 'No rows' : 
            `Total: ${filteredAndSortedRows.length} ${filteredAndSortedRows.length === 1 ? 'row' : 'rows'}`}
          {filterText && filteredAndSortedRows.length > 0 && ` (filtered from ${rows.length})`}
        </Typography>
        
        {(sortable || filterable) && (
          <Box sx={{ display: 'flex', gap: 1 }}>
            {sortable && <GameChip label="Sortable" size="small" variant="outlined" />}
            {filterable && <GameChip label="Filterable" size="small" variant="outlined" />}
            <GameChip label="Paginated" size="small" variant="outlined" />
            <GameChip label="Exportable" size="small" variant="outlined" />
          </Box>
        )}
      </Box>
    </Paper>
  )
}

/**
 * Render individual table cell with appropriate formatting.
 */
function renderCell(cell: any): React.ReactNode {
  // Null/undefined
  if (cell === null || cell === undefined) {
    return <Typography variant="body2" color="text.disabled">—</Typography>
  }

  // Boolean
  if (typeof cell === 'boolean') {
    return (
      <GameChip 
        label={cell ? 'Yes' : 'No'} 
        size="small" 
        color={cell ? 'success' : 'default'}
        variant="outlined"
      />
    )
  }

  // Number
  if (typeof cell === 'number') {
    return <Typography variant="body2">{cell.toLocaleString()}</Typography>
  }

  // String (check for special formats)
  if (typeof cell === 'string') {
    // URL - with sanitization
    if (cell.match(/^https?:\/\//)) {
      // Validate URL is safe (no javascript:, data:, etc.)
      const sanitizedUrl = sanitizeUrl(cell)
      if (sanitizedUrl) {
        return (
          <a href={sanitizedUrl} target="_blank" rel="noopener noreferrer" style={{ textDecoration: 'none' }}>
            <GameChip label="Link" size="small" clickable color="primary" variant="outlined" />
          </a>
        )
      } else {
        // Invalid/dangerous URL - show as text
        return <Typography variant="body2" color="text.disabled">[Invalid URL]</Typography>
      }
    }

    // Long text (truncate)
    if (cell.length > 100) {
      return (
        <GameTooltip title={cell}>
          <Typography variant="body2" sx={{ 
            overflow: 'hidden', 
            textOverflow: 'ellipsis', 
            whiteSpace: 'nowrap',
            maxWidth: 300
          }}>
            {cell}
          </Typography>
        </GameTooltip>
      )
    }

    return <Typography variant="body2">{cell}</Typography>
  }

  // Object/Array (stringify)
  if (typeof cell === 'object') {
    return (
      <GameTooltip title={JSON.stringify(cell, null, 2)}>
        <GameChip label="Object" size="small" variant="outlined" />
      </GameTooltip>
    )
  }

  // Default
  return <Typography variant="body2">{String(cell)}</Typography>
}

/**
 * Sanitize URL to prevent XSS attacks.
 * 
 * Blocks:
 * - javascript: URLs
 * - data: URLs (especially data:text/html)
 * - vbscript: URLs
 * - file: URLs
 * 
 * Allows:
 * - http:// and https:// URLs
 * - mailto: URLs
 * - ftp: URLs
 */
function sanitizeUrl(url: string): string | null {
  try {
    // Check for dangerous schemes
    const dangerousPatterns = [
      /^javascript:/i,
      /^data:/i,
      /^vbscript:/i,
      /^file:/i,
    ]
    
    for (const pattern of dangerousPatterns) {
      if (pattern.test(url)) {
        console.warn(`Blocked dangerous URL: ${url.substring(0, 100)}`)
        return null
      }
    }
    
    // Parse URL
    const parsed = new URL(url)
    
    // Only allow safe schemes
    const allowedSchemes = ['http:', 'https:', 'mailto:', 'ftp:']
    if (!allowedSchemes.includes(parsed.protocol)) {
      console.warn(`Blocked URL with disallowed scheme: ${parsed.protocol}`)
      return null
    }
    
    return url  // Safe URL
  } catch (error) {
    console.warn('Invalid URL format:', error)
    return null
  }
}

export default TableArtifact

