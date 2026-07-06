import React, { useMemo, useState } from 'react'
import ArrowIcon from '@mui/icons-material/ArrowForward'
import TaskIcon from '@mui/icons-material/Assignment'
import CancelIcon from '@mui/icons-material/Cancel'
import CompleteIcon from '@mui/icons-material/CheckCircle'
import FailedIcon from '@mui/icons-material/Error'
import PendingIcon from '@mui/icons-material/HourglassEmpty'
import InProgressIcon from '@mui/icons-material/PlayCircle'
import RefreshIcon from '@mui/icons-material/Refresh'
import ExpiredIcon from '@mui/icons-material/Schedule'
import {
  Alert,
  Box,
  DialogActions,
  DialogContent,
  DialogTitle,
  Grid,
  Skeleton,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  cancelDelegation,
  completeDelegation,
  getAllDelegations,
  orgStructureQueryKeys,
} from '../../api/orgStructure'
import type { DelegationStatus, OrgDelegationWithDetails, Urgency } from '../../types/orgStructure'
import { SafeAvatar } from '../common/SafeAvatar'
import {
  GameButton,
  GameCard,
  GameChip,
  GameDialog,
  GameTextField,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../game'
import { formatDateTime } from '../../utils/formatters'

/**
 * OrgDelegationsTab Component
 *
 * Admin view for tracking active delegations between agents.
 */

export interface OrgDelegationsTabProps {
  ecosystemSlug: string
}

const STATUS_CONFIG: Record<DelegationStatus, { label: string; color: string; icon: typeof PendingIcon }> = {
  pending: { label: 'Pending', color: 'var(--game-warning)', icon: PendingIcon },
  accepted: { label: 'Accepted', color: 'var(--game-primary)', icon: CompleteIcon },
  in_progress: { label: 'In Progress', color: 'var(--game-primary)', icon: InProgressIcon },
  completed: { label: 'Completed', color: 'var(--game-success)', icon: CompleteIcon },
  failed: { label: 'Failed', color: 'var(--game-error)', icon: FailedIcon },
  expired: { label: 'Expired', color: 'var(--game-text-muted)', icon: ExpiredIcon },
  rejected: { label: 'Rejected', color: 'var(--game-error)', icon: CancelIcon },
  cancelled: { label: 'Cancelled', color: 'var(--game-text-muted)', icon: CancelIcon },
}

const URGENCY_CONFIG: Record<Urgency, { label: string; color: string }> = {
  low: { label: 'Low', color: 'var(--game-text-muted)' },
  normal: { label: 'Normal', color: 'var(--game-text-secondary)' },
  high: { label: 'High', color: 'var(--game-warning)' },
  critical: { label: 'Critical', color: 'var(--game-error)' },
}

interface DelegationCardProps {
  delegation: OrgDelegationWithDetails
  onViewDetails: (d: OrgDelegationWithDetails) => void
}

function DelegationCard({ delegation, onViewDetails }: DelegationCardProps) {
  const statusConfig = STATUS_CONFIG[delegation.status] || STATUS_CONFIG.pending
  const urgencyConfig = URGENCY_CONFIG[delegation.urgency] || URGENCY_CONFIG.normal
  const StatusIcon = statusConfig.icon

  const isActive = ['pending', 'accepted', 'in_progress'].includes(delegation.status)

  return (
    <GameCard
      variant="default"
      size="sm"
      sx={{
        p: 2,
        cursor: 'pointer',
        transition: 'all 0.2s',
        borderLeft: `3px solid ${statusConfig.color}`,
        '&:hover': {
          bgcolor: 'var(--game-surface-light)',
        },
      }}
      onClick={() => onViewDetails(delegation)}
    >
      {/* Header */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1.5 }}>
        <Box sx={{ flex: 1 }}>
          <Typography
            variant="body1"
            sx={{
              fontWeight: 600,
              color: 'var(--game-text-primary)',
              display: '-webkit-box',
              WebkitLineClamp: 2,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
          >
            {delegation.task_description}
          </Typography>
        </Box>
        <GameChip
          size="small"
          icon={<StatusIcon sx={{ fontSize: 14 }} />}
          label={statusConfig.label}
          sx={{
            bgcolor: `${statusConfig.color}20`,
            color: statusConfig.color,
            fontWeight: 600,
            ml: 1,
            '& .MuiChip-icon': { color: statusConfig.color },
          }}
        />
      </Box>

      {/* From -> To */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1.5 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <SafeAvatar
            src={delegation.from_agent?.avatar_url}
            sx={{ width: 24, height: 24 }}
            fallbackText={delegation.from_agent?.name || 'F'}
          />
          <Box>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block' }}>
              From
            </Typography>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', fontWeight: 600 }}>
              {delegation.from_agent?.name || delegation.from_role_slug}
            </Typography>
          </Box>
        </Box>

        <ArrowIcon sx={{ fontSize: 16, color: 'var(--game-text-muted)', mx: 0.5 }} />

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <SafeAvatar
            src={delegation.to_agent?.avatar_url}
            sx={{ width: 24, height: 24 }}
            fallbackText={delegation.to_agent?.name || 'T'}
          />
          <Box>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block' }}>
              To
            </Typography>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', fontWeight: 600 }}>
              {delegation.to_agent?.name || delegation.to_role_slug}
            </Typography>
          </Box>
        </Box>
      </Box>

      {/* Footer */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Box sx={{ display: 'flex', gap: 1 }}>
          <GameChip
            size="small"
            label={delegation.delegation_type}
            variant="outlined"
            sx={{
              height: 20,
              fontSize: '0.65rem',
              borderColor: 'var(--game-border-medium)',
              color: 'var(--game-text-muted)',
            }}
          />
          <GameChip
            size="small"
            label={urgencyConfig.label}
            sx={{
              height: 20,
              fontSize: '0.65rem',
              bgcolor: `${urgencyConfig.color}20`,
              color: urgencyConfig.color,
            }}
          />
        </Box>
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
          {formatDateTime(delegation.created_at)}
        </Typography>
      </Box>
    </GameCard>
  )
}

interface DelegationDetailDialogProps {
  delegation?: OrgDelegationWithDetails
  onClose: () => void
}

function DelegationDetailDialog({ delegation, onClose }: DelegationDetailDialogProps) {
  const queryClient = useQueryClient()
  const [notes, setNotes] = useState('')

  const completeMutation = useMutation({
    mutationFn: ({ id, notes }: { id: number; notes?: string }) => completeDelegation(id, notes),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.allDelegations() })
      onClose()
    },
  })

  const cancelMutation = useMutation({
    mutationFn: ({ id, reason }: { id: number; reason?: string }) => cancelDelegation(id, reason),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.allDelegations() })
      onClose()
    },
  })

  if (!delegation) return null

  const statusConfig = STATUS_CONFIG[delegation.status] || STATUS_CONFIG.pending
  const urgencyConfig = URGENCY_CONFIG[delegation.urgency] || URGENCY_CONFIG.normal
  const StatusIcon = statusConfig.icon
  const isActive = ['pending', 'accepted', 'in_progress'].includes(delegation.status)

  return (
    <GameDialog compat
      open={!!delegation}
      onClose={onClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          bgcolor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-medium)',
        },
      }}
    >
      <DialogTitle sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)' }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <TaskIcon sx={{ color: statusConfig.color }} />
          Delegation Details
        </Box>
      </DialogTitle>
      <DialogContent>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, mt: 1 }}>
          {/* Status */}
          <Box sx={{ display: 'flex', gap: 1 }}>
            <GameChip
              icon={<StatusIcon />}
              label={statusConfig.label}
              sx={{
                bgcolor: `${statusConfig.color}20`,
                color: statusConfig.color,
                fontWeight: 600,
                '& .MuiChip-icon': { color: statusConfig.color },
              }}
            />
            <GameChip
              label={urgencyConfig.label}
              sx={{
                bgcolor: `${urgencyConfig.color}20`,
                color: urgencyConfig.color,
              }}
            />
            <GameChip
              label={delegation.delegation_type}
              variant="outlined"
              sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)' }}
            />
          </Box>

          {/* Task */}
          <Box>
            <Typography variant="overline" sx={{ color: 'var(--game-text-muted)' }}>
              Task
            </Typography>
            <Typography variant="body1" sx={{ color: 'var(--game-text-primary)' }}>
              {delegation.task_description}
            </Typography>
          </Box>

          {/* From / To */}
          <Grid container spacing={2}>
            <Grid item xs={6}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <SafeAvatar
                  src={delegation.from_agent?.avatar_url}
                  sx={{ width: 32, height: 32 }}
                  fallbackText={delegation.from_agent?.name || 'F'}
                />
                <Box>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    From
                  </Typography>
                  <Typography variant="body2" sx={{ color: 'var(--game-text-primary)', fontWeight: 600 }}>
                    {delegation.from_agent?.name || delegation.from_role_slug}
                  </Typography>
                </Box>
              </Box>
            </Grid>
            <Grid item xs={6}>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <SafeAvatar
                  src={delegation.to_agent?.avatar_url}
                  sx={{ width: 32, height: 32 }}
                  fallbackText={delegation.to_agent?.name || 'T'}
                />
                <Box>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    To
                  </Typography>
                  <Typography variant="body2" sx={{ color: 'var(--game-text-primary)', fontWeight: 600 }}>
                    {delegation.to_agent?.name || delegation.to_role_slug}
                  </Typography>
                </Box>
              </Box>
            </Grid>
          </Grid>

          {/* Timestamps */}
          <Box sx={{ display: 'flex', gap: 3, flexWrap: 'wrap' }}>
            <Box>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Created
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                {formatDateTime(delegation.created_at)}
              </Typography>
            </Box>
            {delegation.accepted_at && (
              <Box>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Accepted
                </Typography>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  {formatDateTime(delegation.accepted_at)}
                </Typography>
              </Box>
            )}
            {delegation.completed_at && (
              <Box>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Completed
                </Typography>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  {formatDateTime(delegation.completed_at)}
                </Typography>
              </Box>
            )}
            {delegation.expires_at && (
              <Box>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Expires
                </Typography>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  {formatDateTime(delegation.expires_at)}
                </Typography>
              </Box>
            )}
          </Box>

          {/* Completion notes (for already completed) */}
          {delegation.completion_notes && (
            <Box>
              <Typography variant="overline" sx={{ color: 'var(--game-text-muted)' }}>
                Completion Notes
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                {delegation.completion_notes}
              </Typography>
            </Box>
          )}

          {/* Notes input for active delegations */}
          {isActive && (
            <Box>
              <GameTextField
                fullWidth
                label="Notes"
                placeholder="Add notes for completion or cancellation..."
                multiline
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </Box>
          )}
        </Box>
      </DialogContent>
      <DialogActions sx={{ p: 2, gap: 1 }}>
        <GameButton variant="ghost" onClick={onClose}>
          Close
        </GameButton>
        {isActive && (
          <>
            <GameButton
              variant="secondary"
              startIcon={<CancelIcon />}
              onClick={() => cancelMutation.mutate({ id: delegation.id, reason: notes })}
              disabled={cancelMutation.isPending}
            >
              Cancel
            </GameButton>
            <GameButton
              variant="primary"
              startIcon={<CompleteIcon />}
              onClick={() => completeMutation.mutate({ id: delegation.id, notes })}
              disabled={completeMutation.isPending}
            >
              Mark Complete
            </GameButton>
          </>
        )}
      </DialogActions>
    </GameDialog>
  )
}

export function OrgDelegationsTab({ ecosystemSlug }: OrgDelegationsTabProps) {
  const [statusFilter, setStatusFilter] = useState<DelegationStatus | 'all' | 'active'>('active')
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedDelegation, setSelectedDelegation] = useState<OrgDelegationWithDetails | undefined>()

  const { data: delegations, isLoading, error, refetch } = useQuery<OrgDelegationWithDetails[]>({
    queryKey: orgStructureQueryKeys.allDelegations({ direction: 'all' }),
    queryFn: () => getAllDelegations({ direction: 'all', limit: 100 }),
    staleTime: 30 * 1000, // Refresh more frequently
  })

  const filteredDelegations = useMemo(() => {
    if (!delegations) return []

    return delegations.filter((d) => {
      // Status filter
      if (statusFilter === 'active') {
        if (!['pending', 'accepted', 'in_progress'].includes(d.status)) return false
      } else if (statusFilter !== 'all' && d.status !== statusFilter) {
        return false
      }

      // Search filter
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase()
        const matches =
          d.task_description?.toLowerCase().includes(q) ||
          d.from_agent?.name?.toLowerCase().includes(q) ||
          d.to_agent?.name?.toLowerCase().includes(q) ||
          d.from_role_slug?.toLowerCase().includes(q) ||
          d.to_role_slug?.toLowerCase().includes(q)
        if (!matches) return false
      }

      return true
    })
  }, [delegations, statusFilter, searchQuery])

  // Stats
  const stats = useMemo(() => {
    if (!delegations) return { active: 0, pending: 0, completed: 0, failed: 0 }
    return {
      active: delegations.filter((d) => ['pending', 'accepted', 'in_progress'].includes(d.status)).length,
      pending: delegations.filter((d) => d.status === 'pending').length,
      completed: delegations.filter((d) => d.status === 'completed').length,
      failed: delegations.filter((d) => ['failed', 'expired', 'rejected', 'cancelled'].includes(d.status)).length,
    }
  }, [delegations])

  // Loading state
  if (isLoading) {
    return (
      <Box data-agent-section="delegations-tab">
        <Skeleton
          variant="rectangular"
          height={80}
          sx={{ mb: 2, bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
        />
        <Grid container spacing={2}>
          {[...Array(4)].map((_, i) => (
            <Grid item xs={12} sm={6} key={i}>
              <Skeleton
                variant="rectangular"
                height={150}
                sx={{ bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
              />
            </Grid>
          ))}
        </Grid>
      </Box>
    )
  }

  // Error state
  if (error) {
    return (
      <Alert
        severity="error"
        sx={{
          bgcolor: 'rgba(255, 100, 100, 0.1)',
          border: '1px solid var(--game-error)',
          color: 'var(--game-text-secondary)',
        }}
      >
        Failed to load delegations. Please try again later.
      </Alert>
    )
  }

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="delegations-tab"
    >
      {/* Stats */}
      <GameCard
        variant="default"
        size="sm"
        component={motion.div}
        variants={staggerItemVariants}
        sx={{ p: 2, mb: 2 }}
      >
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 2 }}>
          <Box sx={{ display: 'flex', gap: 3 }}>
            <Box sx={{ textAlign: 'center' }}>
              <Typography
                variant="h5"
                sx={{ fontWeight: 700, color: 'var(--game-primary)' }}
              >
                {stats.active}
              </Typography>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Active
              </Typography>
            </Box>
            <Box sx={{ textAlign: 'center' }}>
              <Typography
                variant="h5"
                sx={{ fontWeight: 700, color: 'var(--game-warning)' }}
              >
                {stats.pending}
              </Typography>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Pending
              </Typography>
            </Box>
            <Box sx={{ textAlign: 'center' }}>
              <Typography
                variant="h5"
                sx={{ fontWeight: 700, color: 'var(--game-success)' }}
              >
                {stats.completed}
              </Typography>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Completed
              </Typography>
            </Box>
            <Box sx={{ textAlign: 'center' }}>
              <Typography
                variant="h5"
                sx={{ fontWeight: 700, color: 'var(--game-error)' }}
              >
                {stats.failed}
              </Typography>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Failed/Cancelled
              </Typography>
            </Box>
          </Box>
          <GameButton
            variant="ghost"
            size="sm"
            startIcon={<RefreshIcon />}
            onClick={() => refetch()}
          >
            Refresh
          </GameButton>
        </Box>
      </GameCard>

      {/* Filters */}
      <Box
        component={motion.div}
        variants={staggerItemVariants}
        sx={{
          display: 'flex',
          gap: 2,
          mb: 2,
          flexWrap: 'wrap',
          alignItems: 'center',
        }}
      >
        <Box sx={{ flex: 1, minWidth: 200 }}>
          <GameTextField
            fullWidth
            gameVariant="search"
            placeholder="Search delegations..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </Box>

        <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
          <GameChip
            size="small"
            label="Active"
            onClick={() => setStatusFilter('active')}
            sx={{
              bgcolor: statusFilter === 'active' ? 'var(--game-primary)' : 'transparent',
              color: statusFilter === 'active' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
              fontWeight: 600,
            }}
          />
          <GameChip
            size="small"
            label="All"
            onClick={() => setStatusFilter('all')}
            sx={{
              bgcolor: statusFilter === 'all' ? 'var(--game-primary)' : 'transparent',
              color: statusFilter === 'all' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
              fontWeight: 600,
            }}
          />
          <GameChip
            size="small"
            label="Pending"
            onClick={() => setStatusFilter('pending')}
            sx={{
              bgcolor: statusFilter === 'pending' ? 'var(--game-warning)' : 'transparent',
              color: statusFilter === 'pending' ? 'var(--game-surface-dark)' : 'var(--game-warning)',
              fontWeight: 600,
            }}
          />
          <GameChip
            size="small"
            label="Completed"
            onClick={() => setStatusFilter('completed')}
            sx={{
              bgcolor: statusFilter === 'completed' ? 'var(--game-success)' : 'transparent',
              color: statusFilter === 'completed' ? 'var(--game-surface-dark)' : 'var(--game-success)',
              fontWeight: 600,
            }}
          />
        </Box>
      </Box>

      {/* Delegations Grid */}
      {filteredDelegations.length > 0 ? (
        <Grid
          container
          spacing={2}
          component={motion.div}
          variants={staggerContainerVariants}
        >
          {filteredDelegations.map((delegation) => (
            <Grid
              item
              xs={12}
              sm={6}
              key={delegation.id}
              component={motion.div}
              variants={staggerItemVariants}
            >
              <DelegationCard
                delegation={delegation}
                onViewDetails={setSelectedDelegation}
              />
            </Grid>
          ))}
        </Grid>
      ) : (
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <TaskIcon sx={{ fontSize: 48, color: 'var(--game-text-muted)', mb: 2 }} />
          <Typography variant="body1" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>
            {searchQuery || statusFilter !== 'active'
              ? 'No delegations match your filters.'
              : 'No active delegations.'}
          </Typography>
          {(searchQuery || statusFilter !== 'active') && (
            <GameButton
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearchQuery('')
                setStatusFilter('active')
              }}
            >
              Clear filters
            </GameButton>
          )}
        </GameCard>
      )}

      {/* Detail Dialog */}
      <DelegationDetailDialog
        delegation={selectedDelegation}
        onClose={() => setSelectedDelegation(undefined)}
      />
    </Box>
  )
}

export default OrgDelegationsTab
