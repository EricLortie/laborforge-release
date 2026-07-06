import React from 'react'
import { Box, TablePagination, Typography } from '@mui/material'
/**
 * PaginationControls Component
 *
 * Reusable pagination controls for tables and lists.
 * Built on MUI TablePagination with consistent styling.
 */



/**
 * PaginationControls props
 */
export interface PaginationControlsProps {
  /** Current page (1-indexed) */
  page: number
  /** Number of items per page */
  pageSize: number
  /** Total number of items across all pages */
  totalItems: number
  /** Total number of pages */
  totalPages: number
  /** Callback when page changes */
  onPageChange: (page: number) => void
  /** Callback when page size changes */
  onPageSizeChange: (size: number) => void
  /** Available page size options */
  pageSizeOptions?: number[]
  /** Disable pagination controls */
  disabled?: boolean
  /** Show item range information (e.g., "1-50 of 500") */
  showItemRange?: boolean
}

const DEFAULT_PAGE_SIZE_OPTIONS = [10, 25, 50, 100]

/**
 * PaginationControls - pagination UI for tables and lists
 *
 * @example
 * ```tsx
 * <PaginationControls
 *   page={page}
 *   pageSize={pageSize}
 *   totalItems={data?.meta.total_items ?? 0}
 *   totalPages={data?.meta.total_pages ?? 0}
 *   onPageChange={setPage}
 *   onPageSizeChange={setPageSize}
 * />
 * ```
 */
export function PaginationControls({
  page,
  pageSize,
  totalItems,
  totalPages,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
  disabled = false,
  showItemRange = true,
}: PaginationControlsProps) {
  // Convert from 1-indexed to 0-indexed for MUI TablePagination.
  // Pagination updates the URL's `page` search-param only — it never
  // changes pathname — so it's now an in-page interaction from the
  // RouteTransitionIndicator's perspective (FRONTEND_AUDIT_2026_06_04.md
  // finding #4). Don't fire emitNavigationIntent here: the indicator would
  // briefly show "Opening page…" then time out 1.5s later because no
  // pathname change ever arrives. The component's own data-loading state
  // (table skeleton / fade) is the correct feedback surface for pagination.
  const handlePageChange = (_event: unknown, newPage: number) => {
    onPageChange(newPage + 1)
  }

  const handleRowsPerPageChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    onPageSizeChange(parseInt(event.target.value, 10))
  }

  // Calculate item range
  const startItem = totalItems === 0 ? 0 : (page - 1) * pageSize + 1
  const endItem = Math.min(page * pageSize, totalItems)

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        flexWrap: 'wrap',
        gap: 2,
        px: 2,
        py: 1,
        borderTop: 1,
        borderColor: 'divider',
      }}
    >
      {/* Item range info */}
      {showItemRange && (
        <Typography variant="body2" color="text.secondary">
          {totalItems === 0 ? (
            'No items'
          ) : (
            <>
              Showing <strong>{startItem}</strong>-<strong>{endItem}</strong> of{' '}
              <strong>{totalItems.toLocaleString()}</strong> items
            </>
          )}
        </Typography>
      )}

      {/* MUI TablePagination */}
      <TablePagination
        component="div"
        count={totalItems}
        page={page - 1} // Convert to 0-indexed for MUI
        onPageChange={handlePageChange}
        rowsPerPage={pageSize}
        onRowsPerPageChange={handleRowsPerPageChange}
        rowsPerPageOptions={pageSizeOptions}
        disabled={disabled}
        showFirstButton
        showLastButton
        labelRowsPerPage="Items per page:"
        sx={{
          '& .MuiTablePagination-selectLabel, & .MuiTablePagination-displayedRows': {
            marginBottom: 0,
          },
          '& .MuiTablePagination-toolbar': {
            paddingLeft: 0,
          },
        }}
      />
    </Box>
  )
}

export default PaginationControls
