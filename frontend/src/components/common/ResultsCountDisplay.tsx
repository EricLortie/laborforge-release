import React from 'react'
import FilterAltOffIcon from '@mui/icons-material/FilterAltOff'
import {
  Box,
  Skeleton,
  SxProps,
  Theme,
  Typography
} from '@mui/material'
import { GameButton } from '../game/GameButton'
/**
 * ResultsCountDisplay
 *
 * Standardized results count display for discovery pages.
 * Shows "Showing X of Y items" with optional clear filters button.
 *
 * Features:
 * - Consistent styling across all discovery pages
 * - Highlighted numbers for visual emphasis
 * - Optional "Clear filters" action
 * - Loading state support
 * - Screen reader friendly
 */



// =============================================================================
// TYPES
// =============================================================================

export interface ResultsCountDisplayProps {
  /** Number of results currently shown */
  current: number
  /** Total number of results available */
  total: number
  /** Entity name (pluralized, e.g., "skills", "workflows") */
  entityName: string
  /** Whether filters are currently active */
  hasActiveFilters?: boolean
  /** Callback to clear filters */
  onClearFilters?: () => void
  /** Show loading skeleton */
  isLoading?: boolean
  /** Variant - compact shows less info */
  variant?: 'standard' | 'compact' | 'detailed'
  /** Additional styling */
  sx?: SxProps<Theme>
}

// =============================================================================
// COMPONENT
// =============================================================================

export function ResultsCountDisplay({
  current,
  total,
  entityName,
  hasActiveFilters = false,
  onClearFilters,
  isLoading = false,
  variant = 'standard',
  sx,
}: ResultsCountDisplayProps) {
  // Loading state
  if (isLoading) {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          mb: 2,
          ...sx,
        }}
      >
        <Skeleton variant="text" width={180} height={24} />
      </Box>
    )
  }

  // Highlighted number component
  const HighlightedNumber = ({ value }: { value: number }) => (
    <Box
      component="span"
      sx={{
        color: 'var(--game-primary)',
        fontFamily: 'var(--game-font-display)',
        fontWeight: 600,
      }}
    >
      {value.toLocaleString()}
    </Box>
  )

  // Build the display text based on variant
  const renderText = () => {
    switch (variant) {
      case 'compact':
        return (
          <>
            <HighlightedNumber value={current} /> {entityName}
          </>
        )
      case 'detailed':
        return (
          <>
            Showing <HighlightedNumber value={current} /> of{' '}
            <HighlightedNumber value={total} /> {entityName}
            {hasActiveFilters && (
              <Box
                component="span"
                sx={{
                  color: 'var(--game-warning)',
                  ml: 1,
                }}
              >
                (filtered)
              </Box>
            )}
          </>
        )
      case 'standard':
      default:
        return (
          <>
            Showing <HighlightedNumber value={current} /> of{' '}
            <HighlightedNumber value={total} /> {entityName}
          </>
        )
    }
  }

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        mb: 2,
        flexWrap: 'wrap',
        gap: 1,
        ...sx,
      }}
      role="status"
      aria-live="polite"
      aria-atomic="true"
    >
      {/* Results count text */}
      <Typography
        variant="body2"
        sx={{
          color: 'var(--game-text-muted)',
          fontFamily: 'var(--game-font-body)',
        }}
      >
        {renderText()}
      </Typography>

      {/* Clear filters button */}
      {hasActiveFilters && onClearFilters && (
        <GameButton
          variant="ghost"
          size="sm"
          onClick={onClearFilters}
          startIcon={<FilterAltOffIcon sx={{ fontSize: 16 }} />}
          aria-label="Clear all filters"
        >
          Clear filters
        </GameButton>
      )}
    </Box>
  )
}

// =============================================================================
// EMPTY RESULTS VARIANT
// =============================================================================

export interface NoResultsDisplayProps {
  /** Entity name (pluralized) */
  entityName: string
  /** Whether filters are active (changes the message) */
  hasActiveFilters?: boolean
  /** Search query if any */
  searchQuery?: string
  /** Callback to clear filters */
  onClearFilters?: () => void
  /** Additional styling */
  sx?: SxProps<Theme>
}

/**
 * NoResultsDisplay - Inline message when no results found
 * Use EmptyState for full-page empty states instead.
 */
export function NoResultsDisplay({
  entityName,
  hasActiveFilters = false,
  searchQuery,
  onClearFilters,
  sx,
}: NoResultsDisplayProps) {
  const message = hasActiveFilters
    ? searchQuery
      ? `No ${entityName} match "${searchQuery}"`
      : `No ${entityName} match your filters`
    : `No ${entityName} available`

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        py: 2,
        color: 'var(--game-text-muted)',
        ...sx,
      }}
      role="status"
    >
      <Typography variant="body2" sx={{ fontStyle: 'italic' }}>
        {message}
      </Typography>

      {hasActiveFilters && onClearFilters && (
        <GameButton
          variant="ghost"
          size="sm"
          onClick={onClearFilters}
          startIcon={<FilterAltOffIcon sx={{ fontSize: 16 }} />}
        >
          Clear filters
        </GameButton>
      )}
    </Box>
  )
}

export default ResultsCountDisplay
