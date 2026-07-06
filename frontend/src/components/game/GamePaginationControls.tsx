import React, { useCallback, useRef } from 'react'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import FirstPageIcon from '@mui/icons-material/FirstPage'
import LastPageIcon from '@mui/icons-material/LastPage'
import { Box, IconButton, Typography } from '@mui/material'
import type { SxProps, Theme } from '@mui/material'
import { GameTooltip } from '.'
import { GameButton } from './GameButton'
import { emitNavigationIntent } from '../../utils/navigationLoading'
/**
 * GamePaginationControls
 *
 * Game-themed pagination component for discovery pages.
 * Provides consistent, accessible pagination with keyboard navigation.
 *
 * Features:
 * - Previous/Next buttons with disabled states
 * - Page number display with total pages
 * - Optional page jump (for large result sets)
 * - Keyboard navigation support
 * - Screen reader announcements
 * - Responsive sizing
 */

// =============================================================================
// TYPES
// =============================================================================

export type PaginationSize = 'sm' | 'md' | 'lg'
export type PaginationVariant = 'minimal' | 'standard' | 'full'

export interface GamePaginationControlsProps {
  /** Current page (0-indexed) */
  page: number
  /** Total number of pages */
  totalPages: number
  /** Callback when page changes */
  onPageChange: (page: number) => void
  /** Size variant */
  size?: PaginationSize
  /** Display variant - minimal (arrows only), standard (with page info), full (with first/last) */
  variant?: PaginationVariant
  /** Hide when only one page */
  hideOnSinglePage?: boolean
  /** Show page info text */
  showPageInfo?: boolean
  /** Custom page info format */
  pageInfoFormat?: (page: number, totalPages: number) => string
  /** Use styled page info with highlighted numbers (for discover pages) */
  styledPageInfo?: boolean
  /** Disable all controls */
  disabled?: boolean
  /** Additional styling */
  sx?: SxProps<Theme>
  /** Agent accessibility ID */
  agentId?: string
  /**
   * Scroll behavior when the page changes. Defaults to `'auto'` which walks
   * up from this control to find the nearest scrolling ancestor (any element
   * whose computed `overflow-y` is `auto` or `scroll`) and scrolls it to the
   * top. Falls back to `window` when no scrollable ancestor is found — this
   * matters on layouts like `PublicLayout` where the real scroll container
   * is a `<main>` with `overflow: auto`, not the window itself.
   *
   * Pass `'window'` to force scrolling the window, `'none'` to disable, or a
   * ref to scroll a specific element into view.
   */
  scrollOnPageChange?: 'auto' | 'window' | 'none' | React.RefObject<HTMLElement>
}

function findScrollableAncestor(el: HTMLElement | null): HTMLElement | null {
  let node: HTMLElement | null = el?.parentElement ?? null
  while (node && node !== document.body && node !== document.documentElement) {
    const overflowY = window.getComputedStyle(node).overflowY
    if (overflowY === 'auto' || overflowY === 'scroll') {
      return node
    }
    node = node.parentElement
  }
  // Fallback: the closest semantic <main> is often the real scroll container
  // even if the ref hasn't settled yet or its ancestors aren't measurable
  // (e.g. during animated transitions or when a Suspense fallback has
  // temporarily replaced the list content with a skeleton whose height is
  // smaller than the container).
  if (typeof document !== 'undefined') {
    const main = document.querySelector('main') as HTMLElement | null
    if (main) {
      const overflowY = window.getComputedStyle(main).overflowY
      if (overflowY === 'auto' || overflowY === 'scroll') return main
    }
  }
  return null
}

// =============================================================================
// CONSTANTS
// =============================================================================

const SIZE_STYLES = {
  sm: {
    buttonSize: 'sm' as const,
    iconSize: 18,
    fontSize: '0.8rem',
    gap: 1,
    py: 0.5,
  },
  md: {
    buttonSize: 'md' as const,
    iconSize: 22,
    fontSize: '0.9rem',
    gap: 1.5,
    py: 1,
  },
  lg: {
    buttonSize: 'lg' as const,
    iconSize: 26,
    fontSize: '1rem',
    gap: 2,
    py: 1.5,
  },
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GamePaginationControls({
  page,
  totalPages,
  onPageChange,
  size = 'sm',
  variant = 'standard',
  hideOnSinglePage = true,
  showPageInfo = true,
  pageInfoFormat,
  styledPageInfo = false,
  disabled = false,
  sx,
  agentId,
  scrollOnPageChange = 'auto',
}: GamePaginationControlsProps) {
  const styles = SIZE_STYLES[size]
  const navRef = useRef<HTMLDivElement>(null)

  // Fire scroll at click time rather than via useEffect on `page` change. On
  // pages that use `useSuspenseQuery`, changing the page suspends and the
  // Suspense boundary remounts this component — our ref-based prev/next
  // detection never sees the change. Click-time scroll is immune to that.
  const performScroll = useCallback(() => {
    if (scrollOnPageChange === 'none') return
    const prefersReducedMotion =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    const behavior: ScrollBehavior = prefersReducedMotion ? 'auto' : 'smooth'
    if (scrollOnPageChange === 'window') {
      window.scrollTo({ top: 0, behavior })
      return
    }
    if (scrollOnPageChange === 'auto') {
      // Smooth scroll on overflow:auto boxes inside flex layouts is
      // inconsistent across browsers (no-ops silently in some Chrome/MUI
      // combos), so we fall back to instant scrollTop for element
      // containers and reserve smooth for the window.
      const scroller = findScrollableAncestor(navRef.current)
      if (scroller) {
        scroller.scrollTop = 0
      }
      window.scrollTo({ top: 0, behavior })
      return
    }
    if (scrollOnPageChange && 'current' in scrollOnPageChange && scrollOnPageChange.current) {
      scrollOnPageChange.current.scrollIntoView({ behavior, block: 'start' })
    }
  }, [scrollOnPageChange])

  const requestPageChange = useCallback(
    (nextPage: number) => {
      // Most callers map page changes to a URL update (setSearchParams,
      // navigate). Emit intent up front so the route-transition overlay
      // appears immediately, before the caller's async data prefetch.
      emitNavigationIntent()
      onPageChange(nextPage)
      // Scroll twice: once synchronously so we beat any Suspense-induced remount
      // that would throw away deferred work, and once on the next frame so that
      // if the container's scrollHeight shrank (skeleton replaces list) the
      // browser doesn't restore the previous scroll position.
      performScroll()
      window.requestAnimationFrame(() => {
        performScroll()
      })
    },
    [onPageChange, performScroll]
  )

  // Hide if only one page and hideOnSinglePage is true
  if (hideOnSinglePage && totalPages <= 1) {
    return null
  }

  const isFirstPage = page === 0
  const isLastPage = page >= totalPages - 1

  // Handlers — route through requestPageChange so scroll-to-top fires.
  const handleFirst = useCallback(() => {
    if (!isFirstPage && !disabled) {
      requestPageChange(0)
    }
  }, [isFirstPage, disabled, requestPageChange])

  const handlePrevious = useCallback(() => {
    if (!isFirstPage && !disabled) {
      requestPageChange(page - 1)
    }
  }, [page, isFirstPage, disabled, requestPageChange])

  const handleNext = useCallback(() => {
    if (!isLastPage && !disabled) {
      requestPageChange(page + 1)
    }
  }, [page, isLastPage, disabled, requestPageChange])

  const handleLast = useCallback(() => {
    if (!isLastPage && !disabled) {
      requestPageChange(totalPages - 1)
    }
  }, [totalPages, isLastPage, disabled, requestPageChange])

  // Keyboard navigation
  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (disabled) return

      switch (e.key) {
        case 'ArrowLeft':
          e.preventDefault()
          handlePrevious()
          break
        case 'ArrowRight':
          e.preventDefault()
          handleNext()
          break
        case 'Home':
          e.preventDefault()
          handleFirst()
          break
        case 'End':
          e.preventDefault()
          handleLast()
          break
      }
    },
    [disabled, handlePrevious, handleNext, handleFirst, handleLast]
  )

  // Format page info
  const pageInfo = pageInfoFormat
    ? pageInfoFormat(page + 1, totalPages)
    : `Page ${page + 1} of ${totalPages}`

  return (
    <Box
      ref={navRef}
      role="navigation"
      aria-label="Pagination"
      onKeyDown={handleKeyDown}
      tabIndex={0}
      data-agent-section="pagination"
      data-agent-id={agentId}
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        gap: styles.gap,
        py: styles.py,
        ...sx,
      }}
    >
      {/* First Page Button (full variant only) */}
      {variant === 'full' && (
        <GameTooltip title="First page (Home)">
          <span>
            <IconButton
              onClick={handleFirst}
              disabled={isFirstPage || disabled}
              size="small"
              aria-label="Go to first page"
              sx={{
                color: 'var(--game-text-secondary)',
                '&:hover': {
                  color: 'var(--game-primary)',
                  bgcolor: 'var(--game-primary-glow)',
                },
                '&.Mui-disabled': {
                  color: 'var(--game-text-muted)',
                },
              }}
            >
              <FirstPageIcon sx={{ fontSize: styles.iconSize }} />
            </IconButton>
          </span>
        </GameTooltip>
      )}

      {/* Previous Button */}
      <GameButton
        variant="secondary"
        size={styles.buttonSize}
        disabled={isFirstPage || disabled}
        onClick={handlePrevious}
        startIcon={<ChevronLeftIcon sx={{ fontSize: styles.iconSize }} />}
        aria-label="Go to previous page"
        agentId={agentId ? `${agentId}-prev` : 'pagination-prev'}
        agentAction="previous-page"
      >
        {variant !== 'minimal' && 'Previous'}
      </GameButton>

      {/* Page Info */}
      {showPageInfo && variant !== 'minimal' && (
        styledPageInfo ? (
          <Typography
            component="span"
            aria-live="polite"
            aria-atomic="true"
            sx={{
              fontFamily: 'var(--game-font-display)',
              color: 'var(--game-text-secondary)',
              fontSize: styles.fontSize,
              px: 2,
              userSelect: 'none',
            }}
          >
            Page{' '}
            <Box component="span" sx={{ color: 'var(--game-primary)', fontWeight: 700 }}>
              {page + 1}
            </Box>{' '}
            of{' '}
            <Box component="span" sx={{ color: 'var(--game-primary)', fontWeight: 700 }}>
              {totalPages}
            </Box>
          </Typography>
        ) : (
          <Typography
            component="span"
            aria-live="polite"
            aria-atomic="true"
            sx={{
              color: 'var(--game-text-secondary)',
              fontSize: styles.fontSize,
              fontFamily: 'var(--game-font-body)',
              minWidth: 100,
              textAlign: 'center',
              userSelect: 'none',
            }}
          >
            {pageInfo}
          </Typography>
        )
      )}

      {/* Next Button */}
      <GameButton
        variant="secondary"
        size={styles.buttonSize}
        disabled={isLastPage || disabled}
        onClick={handleNext}
        endIcon={<ChevronRightIcon sx={{ fontSize: styles.iconSize }} />}
        aria-label="Go to next page"
        agentId={agentId ? `${agentId}-next` : 'pagination-next'}
        agentAction="next-page"
      >
        {variant !== 'minimal' && 'Next'}
      </GameButton>

      {/* Last Page Button (full variant only) */}
      {variant === 'full' && (
        <GameTooltip title="Last page (End)">
          <span>
            <IconButton
              onClick={handleLast}
              disabled={isLastPage || disabled}
              size="small"
              aria-label="Go to last page"
              sx={{
                color: 'var(--game-text-secondary)',
                '&:hover': {
                  color: 'var(--game-primary)',
                  bgcolor: 'var(--game-primary-glow)',
                },
                '&.Mui-disabled': {
                  color: 'var(--game-text-muted)',
                },
              }}
            >
              <LastPageIcon sx={{ fontSize: styles.iconSize }} />
            </IconButton>
          </span>
        </GameTooltip>
      )}
    </Box>
  )
}

export default GamePaginationControls
