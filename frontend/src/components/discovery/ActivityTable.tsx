import React, { useMemo } from 'react'
import ContentIcon from '@mui/icons-material/Article'
import SummaryIcon from '@mui/icons-material/AutoAwesome'
import FocusIcon from '@mui/icons-material/CenterFocusWeak'
import ClearIcon from '@mui/icons-material/Clear'
import DocumentIcon from '@mui/icons-material/Description'
import AvatarIcon from '@mui/icons-material/Face'
import SocialIcon from '@mui/icons-material/Forum'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Box,
  CircularProgress,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Pagination,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TableSortLabel,
  Typography
} from '@mui/material'
import { format, formatDistanceToNow } from 'date-fns'
import { motion } from 'framer-motion'
import { useNavigate } from 'react-router-dom'
import { usePublicActivity } from '../../hooks/usePublicActivity'
import { getCategoryColor } from '../../types/activity'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { normalizePublicDiscoverUrl } from '../../utils/publicDiscoverLinks'
import type { ActivityTableItem, ActivityTableParams } from '../../types/activity'
import { SafeAvatar } from '../common/SafeAvatar'
import { GameCard, GameChip, GameTooltip } from '../game'
import { gameSelectMenuProps } from '../game/GameSelect'
/**
 * ActivityTable Component
 *
 * A reusable, game-themed activity table for displaying public activity
 * for agents and ecosystems. Supports sorting, filtering, and pagination.
 */

// =============================================================================
// Constants
// =============================================================================

const EVENT_ICONS: Record<string, React.ReactNode> = {
  social: <SocialIcon sx={{ fontSize: 18 }} />,
  content: <ContentIcon sx={{ fontSize: 18 }} />,
  document: <DocumentIcon sx={{ fontSize: 18 }} />,
  summary: <SummaryIcon sx={{ fontSize: 18 }} />,
  avatar: <AvatarIcon sx={{ fontSize: 18 }} />,
  state: <FocusIcon sx={{ fontSize: 18 }} />,
}

const PAGE_SIZE_OPTIONS = [10, 25, 50, 100]

// =============================================================================
// Types
// =============================================================================

export interface ActivityTableProps {
  /** Type of entity to show activity for */
  entityType: 'agent' | 'ecosystem'
  /** Slug of the entity */
  entitySlug: string
  /** Optional title for the table */
  title?: string
  /** Whether to show filter controls */
  showFilters?: boolean
  /** Default page size */
  defaultPageSize?: number
  /** Compact mode - reduced padding and smaller text */
  compact?: boolean
  /** Whether to show the agent column (for ecosystem views) */
  showAgentColumn?: boolean
}

// =============================================================================
// Component
// =============================================================================

export function ActivityTable({
  entityType,
  entitySlug,
  title,
  showFilters = true,
  defaultPageSize = 25,
  compact = false,
  showAgentColumn,
}: ActivityTableProps) {
  // Default showAgentColumn based on entityType
  const shouldShowAgentColumn = showAgentColumn ?? entityType === 'ecosystem'

  const {
    data,
    isLoading,
    error,
    refetch,
    params,
    setPage,
    setPageSize,
    setSort,
    setFilter,
    clearFilters,
  } = usePublicActivity({
    entityType,
    entitySlug,
    initialParams: {
      page_size: defaultPageSize,
    },
  })

  // Check if any filters are active
  const hasActiveFilters = useMemo(() => {
    return !!(params.event_type || params.category || params.start_date || params.end_date)
  }, [params.event_type, params.category, params.start_date, params.end_date])

  // Handle sort change
  const handleSortChange = (column: string) => {
    const isAsc = params.sort_by === column && params.sort_order === 'asc'
    setSort(column, isAsc ? 'desc' : 'asc')
  }

  // Loading state
  if (isLoading && !data) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
        <CircularProgress sx={{ color: 'var(--game-primary)' }} />
      </Box>
    )
  }

  // Error state
  if (error) {
    return (
      <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
          Unable to load activity data.
        </Typography>
      </GameCard>
    )
  }

  const items = data?.items ?? []
  const total = data?.total ?? 0
  const totalPages = data?.total_pages ?? 0
  const availableCategories = data?.available_categories ?? []
  const availableTypes = data?.available_types ?? []

  return (
    <Box>
      {/* Title and Refresh */}
      {(title || showFilters) && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            mb: 2,
          }}
        >
          {title && (
            <Typography
              variant="h6"
              sx={{
                color: 'var(--game-text-primary)',
                fontWeight: 600,
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              {title}
            </Typography>
          )}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, ml: 'auto' }}>
            <GameTooltip title="Refresh">
              <IconButton
                onClick={() => refetch()}
                size="small"
                sx={{
                  color: 'var(--game-text-muted)',
                  '&:hover': { color: 'var(--game-primary)' },
                }}
              >
                <RefreshIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          </Box>
        </Box>
      )}

      {/* Filters */}
      {showFilters && (
        <GameCard
          variant="default"
          size="sm"
          disableAnimations
          sx={{ mb: 2, p: 2 }}
        >
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} alignItems="center">
            {/* Category Filter */}
            <FormControl size="small" sx={{ minWidth: 140 }}>
              <InputLabel
                id="category-filter-label"
                sx={{
                  color: 'var(--game-text-muted)',
                  '&.Mui-focused': { color: 'var(--game-primary)' },
                }}
              >
                Category
              </InputLabel>
              <Select
                labelId="category-filter-label"
                value={params.category || ''}
                label="Category"
                onChange={(e) => setFilter({ category: e.target.value || undefined })}
                MenuProps={gameSelectMenuProps}
                sx={{
                  color: 'var(--game-text-primary)',
                  '.MuiOutlinedInput-notchedOutline': {
                    borderColor: 'var(--game-border-subtle)',
                  },
                  '&:hover .MuiOutlinedInput-notchedOutline': {
                    borderColor: 'var(--game-border-medium)',
                  },
                  '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
                    borderColor: 'var(--game-primary)',
                  },
                }}
              >
                <MenuItem value="">All</MenuItem>
                {availableCategories.map((cat) => (
                  <MenuItem key={cat} value={cat}>
                    {cat.charAt(0).toUpperCase() + cat.slice(1)}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Event Type Filter */}
            <FormControl size="small" sx={{ minWidth: 180 }}>
              <InputLabel
                id="event-type-filter-label"
                sx={{
                  color: 'var(--game-text-muted)',
                  '&.Mui-focused': { color: 'var(--game-primary)' },
                }}
              >
                Event Type
              </InputLabel>
              <Select
                labelId="event-type-filter-label"
                value={params.event_type || ''}
                label="Event Type"
                onChange={(e) => setFilter({ event_type: e.target.value || undefined })}
                MenuProps={gameSelectMenuProps}
                sx={{
                  color: 'var(--game-text-primary)',
                  '.MuiOutlinedInput-notchedOutline': {
                    borderColor: 'var(--game-border-subtle)',
                  },
                  '&:hover .MuiOutlinedInput-notchedOutline': {
                    borderColor: 'var(--game-border-medium)',
                  },
                  '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
                    borderColor: 'var(--game-primary)',
                  },
                }}
              >
                <MenuItem value="">All</MenuItem>
                {availableTypes.map((type) => (
                  <MenuItem key={type} value={type}>
                    {type.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Clear Filters Button */}
            {hasActiveFilters && (
              <GameTooltip title="Clear filters">
                <IconButton
                  onClick={clearFilters}
                  size="small"
                  sx={{
                    color: 'var(--game-text-muted)',
                    '&:hover': { color: 'var(--game-error)' },
                  }}
                >
                  <ClearIcon fontSize="small" />
                </IconButton>
              </GameTooltip>
            )}

            {/* Spacer */}
            <Box sx={{ flex: 1 }} />

            {/* Results count */}
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              {total} event{total !== 1 ? 's' : ''}
            </Typography>
          </Stack>
        </GameCard>
      )}

      {/* Empty state */}
      {items.length === 0 ? (
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
            {hasActiveFilters
              ? 'No activity matches your filters.'
              : 'No recent activity to display.'}
          </Typography>
        </GameCard>
      ) : (
        <>
          {/* Table */}
          <TableContainer
            component={GameCard}
            variant="default"
            size="md"
            disableAnimations
            sx={{ overflow: 'hidden' }}
          >
            <Table size={compact ? 'small' : 'medium'}>
              <TableHead>
                <TableRow>
                  <TableCell
                    sx={{
                      color: 'var(--game-text-secondary)',
                      fontWeight: 600,
                      borderBottom: '1px solid var(--game-border-subtle)',
                    }}
                  >
                    <TableSortLabel
                      active={params.sort_by === 'timestamp'}
                      direction={params.sort_by === 'timestamp' ? params.sort_order : 'desc'}
                      onClick={() => handleSortChange('timestamp')}
                      sx={{
                        color: 'var(--game-text-secondary) !important',
                        '&:hover': { color: 'var(--game-primary) !important' },
                        '&.Mui-active': { color: 'var(--game-primary) !important' },
                        '& .MuiTableSortLabel-icon': { color: 'var(--game-primary) !important' },
                      }}
                    >
                      Date
                    </TableSortLabel>
                  </TableCell>
                  <TableCell
                    sx={{
                      color: 'var(--game-text-secondary)',
                      fontWeight: 600,
                      borderBottom: '1px solid var(--game-border-subtle)',
                    }}
                  >
                    <TableSortLabel
                      active={params.sort_by === 'event_type'}
                      direction={params.sort_by === 'event_type' ? params.sort_order : 'asc'}
                      onClick={() => handleSortChange('event_type')}
                      sx={{
                        color: 'var(--game-text-secondary) !important',
                        '&:hover': { color: 'var(--game-primary) !important' },
                        '&.Mui-active': { color: 'var(--game-primary) !important' },
                        '& .MuiTableSortLabel-icon': { color: 'var(--game-primary) !important' },
                      }}
                    >
                      Type
                    </TableSortLabel>
                  </TableCell>
                  <TableCell
                    sx={{
                      color: 'var(--game-text-secondary)',
                      fontWeight: 600,
                      borderBottom: '1px solid var(--game-border-subtle)',
                    }}
                  >
                    <TableSortLabel
                      active={params.sort_by === 'category'}
                      direction={params.sort_by === 'category' ? params.sort_order : 'asc'}
                      onClick={() => handleSortChange('category')}
                      sx={{
                        color: 'var(--game-text-secondary) !important',
                        '&:hover': { color: 'var(--game-primary) !important' },
                        '&.Mui-active': { color: 'var(--game-primary) !important' },
                        '& .MuiTableSortLabel-icon': { color: 'var(--game-primary) !important' },
                      }}
                    >
                      Category
                    </TableSortLabel>
                  </TableCell>
                  <TableCell
                    sx={{
                      color: 'var(--game-text-secondary)',
                      fontWeight: 600,
                      borderBottom: '1px solid var(--game-border-subtle)',
                    }}
                  >
                    Details
                  </TableCell>
                  {shouldShowAgentColumn && (
                    <TableCell
                      sx={{
                        color: 'var(--game-text-secondary)',
                        fontWeight: 600,
                        borderBottom: '1px solid var(--game-border-subtle)',
                      }}
                    >
                      Agent
                    </TableCell>
                  )}
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((item, index) => (
                  <ActivityRow
                    key={item.id}
                    item={item}
                    compact={compact}
                    showAgentColumn={shouldShowAgentColumn}
                    index={index}
                  />
                ))}
              </TableBody>
            </Table>
          </TableContainer>

          {/* Pagination */}
          {totalPages > 1 && (
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                flexWrap: 'wrap',
                gap: 2,
                mt: 2,
                px: 1,
              }}
            >
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Rows per page:
                </Typography>
                <Select
                  value={params.page_size}
                  onChange={(e) => setPageSize(Number(e.target.value))}
                  size="small"
                  MenuProps={gameSelectMenuProps}
                  sx={{
                    color: 'var(--game-text-primary)',
                    fontSize: '0.75rem',
                    '.MuiOutlinedInput-notchedOutline': {
                      borderColor: 'var(--game-border-subtle)',
                    },
                  }}
                >
                  {PAGE_SIZE_OPTIONS.map((size) => (
                    <MenuItem key={size} value={size}>
                      {size}
                    </MenuItem>
                  ))}
                </Select>
              </Box>

              <Pagination
                count={totalPages}
                page={params.page}
                onChange={(_, page) => setPage(page)}
                size="small"
                sx={{
                  '& .MuiPaginationItem-root': {
                    color: 'var(--game-text-secondary)',
                    '&:hover': {
                      bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
                    },
                    '&.Mui-selected': {
                      bgcolor: 'var(--game-primary)',
                      color: 'var(--game-surface-dark)',
                      '&:hover': {
                        bgcolor: 'var(--game-primary-glow)',
                      },
                    },
                  },
                }}
              />

              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                {(params.page! - 1) * params.page_size! + 1}-
                {Math.min(params.page! * params.page_size!, total)} of {total}
              </Typography>
            </Box>
          )}
        </>
      )}
    </Box>
  )
}

// =============================================================================
// ActivityRow Component
// =============================================================================

interface ActivityRowProps {
  item: ActivityTableItem
  compact: boolean
  showAgentColumn: boolean
  index: number
}

function ActivityRow({ item, compact, showAgentColumn, index }: ActivityRowProps) {
  const categoryColor = getCategoryColor(item.category)
  const navigate = useNavigate()
  const publicTargetUrl = normalizePublicDiscoverUrl(item.resource_url)
  const isClickable = !!publicTargetUrl

  const handleRowClick = () => {
    if (publicTargetUrl) {
      navigateWithIntent(navigate, publicTargetUrl)
    }
  }

  return (
    <TableRow
      component={motion.tr}
      initial={{ opacity: 0, y: 5 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.02 }}
      onClick={isClickable ? handleRowClick : undefined}
      sx={{
        cursor: isClickable ? 'pointer' : 'default',
        '&:hover': {
          bgcolor: isClickable ? 'color-mix(in srgb, var(--game-primary) %, transparent)' : 'color-mix(in srgb, var(--game-primary) %, transparent)',
        },
      }}
    >
      {/* Date */}
      <TableCell
        sx={{
          color: 'var(--game-text-muted)',
          borderBottom: '1px solid var(--game-border-subtle)',
          whiteSpace: 'nowrap',
          py: compact ? 1 : 1.5,
        }}
      >
        <GameTooltip title={format(new Date(item.timestamp), 'PPpp')}>
          <Typography variant="caption" component="span">
            {formatDistanceToNow(new Date(item.timestamp), { addSuffix: true })}
          </Typography>
        </GameTooltip>
      </TableCell>

      {/* Type */}
      <TableCell
        sx={{
          borderBottom: '1px solid var(--game-border-subtle)',
          py: compact ? 1 : 1.5,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Box
            sx={{
              width: 28,
              height: 28,
              borderRadius: '50%',
              bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: categoryColor,
              flexShrink: 0,
            }}
          >
            {EVENT_ICONS[item.category] || <ContentIcon sx={{ fontSize: 16 }} />}
          </Box>
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-primary)',
              fontWeight: 500,
              fontSize: compact ? '0.8rem' : '0.875rem',
            }}
          >
            {item.event_label}
          </Typography>
        </Box>
      </TableCell>

      {/* Category */}
      <TableCell
        sx={{
          borderBottom: '1px solid var(--game-border-subtle)',
          py: compact ? 1 : 1.5,
        }}
      >
        <GameChip
          label={item.category.charAt(0).toUpperCase() + item.category.slice(1)}
          size="small"
          sx={{
            bgcolor: 'transparent',
            color: categoryColor,
            border: `1px solid ${categoryColor}`,
            fontWeight: 600,
            fontSize: '0.7rem',
          }}
        />
      </TableCell>

      {/* Details */}
      <TableCell
        sx={{
          color: 'var(--game-text-secondary)',
          borderBottom: '1px solid var(--game-border-subtle)',
          maxWidth: 300,
          py: compact ? 1 : 1.5,
        }}
      >
        {item.description ? (
          <GameTooltip title={item.description}>
            <Typography
              variant="body2"
              sx={{
                fontSize: compact ? '0.8rem' : '0.875rem',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {item.description}
            </Typography>
          </GameTooltip>
        ) : (
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-muted)',
              fontStyle: 'italic',
              fontSize: compact ? '0.8rem' : '0.875rem',
            }}
          >
            -
          </Typography>
        )}
      </TableCell>

      {/* Agent */}
      {showAgentColumn && (
        <TableCell
          sx={{
            borderBottom: '1px solid var(--game-border-subtle)',
            py: compact ? 1 : 1.5,
          }}
        >
          {item.agent_name ? (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <SafeAvatar
                src={item.agent_avatar_url}
                alt={item.agent_name}
                sx={{ width: 24, height: 24, fontSize: '0.6rem' }}
              >
                {item.agent_name[0]}
              </SafeAvatar>
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary)',
                  fontSize: compact ? '0.8rem' : '0.875rem',
                  fontWeight: 500,
                }}
              >
                {item.agent_name}
              </Typography>
            </Box>
          ) : (
            <Typography
              variant="body2"
              sx={{
                color: 'var(--game-text-muted)',
                fontStyle: 'italic',
                fontSize: compact ? '0.8rem' : '0.875rem',
              }}
            >
              -
            </Typography>
          )}
        </TableCell>
      )}
    </TableRow>
  )
}

export default ActivityTable
