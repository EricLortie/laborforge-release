import React from 'react'
import ContentIcon from '@mui/icons-material/Article'
import SummaryIcon from '@mui/icons-material/AutoAwesome'
import StateIcon from '@mui/icons-material/CenterFocusWeak'
import DocumentIcon from '@mui/icons-material/Description'
import AvatarIcon from '@mui/icons-material/Face'
import SocialIcon from '@mui/icons-material/Forum'
import {
  Box,
  Typography
} from '@mui/material'
import { format, formatDistanceToNow } from 'date-fns'
import { useNavigate } from 'react-router-dom'
import { getCategoryColor } from '../../../../types/activity'
import { navigateWithIntent } from '../../../../utils/navigationLoading'
import { normalizePublicDiscoverUrl } from '../../../../utils/publicDiscoverLinks'
import type { ActivityTableItem, ActivityTableParams } from '../../../../types/activity'
import { SafeAvatar } from '../../../common/SafeAvatar'
import { GameChip, GameDataTable, GamePaginationControls, GameSelect, GameTooltip } from '../../../game'
import type { GameTableColumn, SortDirection as GameSortDirection } from '../../../game'
/**
 * ActivityTableView Component
 *
 * Enhanced table view with expandable rows for activity data.
 */

const EVENT_ICONS: Record<string, React.ReactNode> = {
  social: <SocialIcon sx={{ fontSize: 18 }} />,
  content: <ContentIcon sx={{ fontSize: 18 }} />,
  document: <DocumentIcon sx={{ fontSize: 18 }} />,
  summary: <SummaryIcon sx={{ fontSize: 18 }} />,
  avatar: <AvatarIcon sx={{ fontSize: 18 }} />,
  state: <StateIcon sx={{ fontSize: 18 }} />,
}

const PAGE_SIZE_OPTIONS = [10, 25, 50, 100]

export interface ActivityTableViewProps {
  items: ActivityTableItem[]
  params: ActivityTableParams
  total: number
  totalPages: number
  expandedIds: Set<number>
  onToggleExpand: (id: number) => void
  onSortChange: (column: string) => void
  onPageChange: (page: number) => void
  onPageSizeChange: (pageSize: number) => void
  showAgentColumn?: boolean
  compact?: boolean
}

export function ActivityTableView({
  items,
  params,
  total,
  totalPages,
  expandedIds,
  onToggleExpand,
  onSortChange,
  onPageChange,
  onPageSizeChange,
  showAgentColumn = true,
  compact = false,
}: ActivityTableViewProps) {
  const navigate = useNavigate()

  // Spread `params.sort_order` widening to GameDataTable's SortDirection
  // (which includes `null` for unsorted). The activity hook only emits
  // 'asc' | 'desc', so the cast is safe.
  const sortDirection = (params.sort_by ? params.sort_order ?? null : null) as GameSortDirection

  return (
    <Box>
      <GameDataTable<ActivityTableItem>
        size={compact ? 'sm' : 'md'}
        data={items}
        getRowKey={(item) => item.id}
        sortColumn={params.sort_by}
        sortDirection={sortDirection}
        onSortChange={(column, direction) => {
          // GameDataTable cycles asc → desc → null. Activity hook treats
          // null-direction as "reset to default desc on timestamp" — call
          // onSortChange so the parent re-applies its own toggle logic.
          onSortChange(direction === null ? 'timestamp' : column)
        }}
        onRowClick={(item) => {
          const target = normalizePublicDiscoverUrl(item.resource_url)
          if (target) navigateWithIntent(navigate, target)
        }}
        isRowExpandable={(item) => !!(item.description || item.metadata)}
        expandedKeys={Array.from(expandedIds)}
        onExpandToggle={(key) => onToggleExpand(key as number)}
        renderExpandedRow={(item) => (
          <Box sx={{ px: 2, py: 2 }}>
            <Box
              sx={{
                p: 2,
                bgcolor: 'var(--game-surface-dark)',
                borderRadius: 1,
              }}
            >
              {item.description && (
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-secondary)',
                    lineHeight: 1.6,
                    mb: item.metadata && Object.keys(item.metadata).length > 0 ? 2 : 0,
                  }}
                >
                  {item.description}
                </Typography>
              )}
              {item.metadata && Object.keys(item.metadata).length > 0 && (
                <Box
                  sx={{
                    display: 'grid',
                    gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))',
                    gap: 1,
                  }}
                >
                  {Object.entries(item.metadata).map(([key, value]) => (
                    <Box key={key}>
                      <Typography
                        variant="caption"
                        sx={{
                          color: 'var(--game-text-muted)',
                          textTransform: 'capitalize',
                        }}
                      >
                        {key.replace(/_/g, ' ')}:
                      </Typography>
                      <Typography
                        variant="body2"
                        sx={{
                          color: 'var(--game-text-primary)',
                          fontWeight: 500,
                          wordBreak: 'break-word',
                        }}
                      >
                        {typeof value === 'object' ? JSON.stringify(value) : String(value)}
                      </Typography>
                    </Box>
                  ))}
                </Box>
              )}
            </Box>
          </Box>
        )}
        columns={
          [
            {
              key: 'timestamp',
              label: 'Date',
              sortable: true,
              render: (_v, item) => (
                <GameTooltip title={format(new Date(item.timestamp), 'PPpp')}>
                  <Typography
                    variant="caption"
                    component="span"
                    sx={{ color: 'var(--game-text-muted)', whiteSpace: 'nowrap' }}
                  >
                    {formatDistanceToNow(new Date(item.timestamp), { addSuffix: true })}
                  </Typography>
                </GameTooltip>
              ),
            },
            {
              key: 'event_type',
              label: 'Type',
              sortable: true,
              render: (_v, item) => {
                const categoryColor = getCategoryColor(item.category)
                return (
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
                )
              },
            },
            {
              key: 'category',
              label: 'Category',
              sortable: true,
              render: (_v, item) => {
                const categoryColor = getCategoryColor(item.category)
                return (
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
                )
              },
            },
            {
              key: 'description',
              label: 'Details',
              render: (_v, item) =>
                item.description ? (
                  <Typography
                    variant="body2"
                    sx={{
                      color: 'var(--game-text-secondary)',
                      fontSize: compact ? '0.8rem' : '0.875rem',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                      maxWidth: 300,
                    }}
                  >
                    {item.description}
                  </Typography>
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
                ),
            },
            ...(showAgentColumn
              ? ([
                  {
                    key: 'agent_name',
                    label: 'Agent',
                    render: (_v: unknown, item: ActivityTableItem) =>
                      item.agent_name ? (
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
                      ),
                  },
                ] as GameTableColumn<ActivityTableItem>[])
              : []),
          ] as GameTableColumn<ActivityTableItem>[]
        }
      />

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
            <GameSelect
              value={String(params.page_size)}
              onChange={(value) => onPageSizeChange(Number(value))}
              gameSize="sm"
              ariaLabel="Rows per page"
              options={PAGE_SIZE_OPTIONS.map((size) => ({
                value: String(size),
                label: String(size),
              }))}
              formControlProps={{ sx: { minWidth: 84 } }}
            />
          </Box>

          <GamePaginationControls
            page={params.page! - 1}
            totalPages={totalPages}
            onPageChange={(p) => onPageChange(p + 1)}
            size="sm"
            variant="standard"
            hideOnSinglePage
            scrollOnPageChange="auto"
          />

          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            {(params.page! - 1) * params.page_size! + 1}-
            {Math.min(params.page! * params.page_size!, total)} of {total}
          </Typography>
        </Box>
      )}
    </Box>
  )
}

export default ActivityTableView
