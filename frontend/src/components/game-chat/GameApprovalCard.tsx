import { useState } from 'react'
import ExpiresIcon from '@mui/icons-material/AccessTime'
import ApproveIcon from '@mui/icons-material/Check'
import DenyIcon from '@mui/icons-material/Close'
import PendingIcon from '@mui/icons-material/HourglassEmpty'
import InfoIcon from '@mui/icons-material/Info'
import PersonIcon from '@mui/icons-material/Person'
import AgentIcon from '@mui/icons-material/SmartToy'
import UrgentIcon from '@mui/icons-material/Warning'
import {
  Box,
  CircularProgress,
  Collapse,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { motion } from 'framer-motion'
import { api } from '../../api'
import type { ApprovalRequestArtifact } from '../../types/artifacts'
import { logger } from '../../utils/logger'
import { useEcosystem } from '../EcosystemProvider'
import { GameButton, GameTooltip } from '../game'
import { useToast } from '../ToastContext'
import { shouldForwardTransientProp } from '../../utils/styled'

const approvalLog = logger.scope('GameApprovalCard')

/**
 * GameApprovalCard Component
 *
 * Prominent in-conversation display for approval requests.
 * Features:
 * - Full-width banner-style display
 * - Urgency-based color coding (critical=red, high=orange, normal=cyan, low=gray)
 * - Approve/Deny action buttons
 * - Expandable context section
 * - Expiration countdown
 * - Status indicators for completed approvals
 */

export interface GameApprovalCardProps {
  /** The approval request artifact */
  artifact: ApprovalRequestArtifact
  /** Callback when approval decision is made */
  onDecision?: (approved: boolean, reason?: string) => void
  /** Whether to show in compact mode */
  compact?: boolean
}

// =============================================================================
// THEME-AWARE URGENCY AND STATUS COLORS
// =============================================================================

/**
 * Maps urgency levels to game theme CSS variable names.
 * Uses semantic color roles from the theme system.
 */
const URGENCY_CSS_VARS = {
  critical: {
    base: 'var(--game-danger, #f44336)',
    dim: 'var(--game-danger-dim, #c62828)',
    glow: 'var(--game-danger-glow, rgba(244, 67, 54, 0.4))',
  },
  high: {
    base: 'var(--game-warning, #ff9800)',
    dim: 'var(--game-warning-dim, #e65100)',
    glow: 'var(--game-warning-glow, rgba(255, 152, 0, 0.4))',
  },
  normal: {
    base: 'var(--game-primary, #00f0ff)',
    dim: 'var(--game-primary-dim, #0097a7)',
    glow: 'var(--game-primary-glow, rgba(0, 240, 255, 0.4))',
  },
  low: {
    base: 'var(--game-text-muted, #9e9e9e)',
    dim: 'var(--game-text-muted, #757575)',
    glow: 'rgba(158, 158, 158, 0.3)',
  },
} as const

/**
 * Maps approval status to game theme CSS variable names.
 */
const STATUS_CSS_VARS = {
  pending: {
    base: 'var(--game-warning, #ffc107)',
    dim: 'var(--game-warning-dim, #ffa000)',
    glow: 'var(--game-warning-glow, rgba(255, 193, 7, 0.4))',
  },
  approved: {
    base: 'var(--game-success, #4caf50)',
    dim: 'var(--game-success-dim, #388e3c)',
    glow: 'var(--game-success-glow, rgba(76, 175, 80, 0.4))',
  },
  rejected: {
    base: 'var(--game-danger, #f44336)',
    dim: 'var(--game-danger-dim, #c62828)',
    glow: 'var(--game-danger-glow, rgba(244, 67, 54, 0.4))',
  },
  expired: {
    base: 'var(--game-text-muted, #9e9e9e)',
    dim: 'var(--game-text-muted, #757575)',
    glow: 'rgba(158, 158, 158, 0.3)',
  },
} as const

type UrgencyLevel = keyof typeof URGENCY_CSS_VARS
type StatusLevel = keyof typeof STATUS_CSS_VARS

/**
 * Get urgency color set with fallbacks
 */
function getUrgencyColors(urgency: string): (typeof URGENCY_CSS_VARS)[UrgencyLevel] {
  return URGENCY_CSS_VARS[urgency as UrgencyLevel] || URGENCY_CSS_VARS.normal
}

/**
 * Get status color set with fallbacks
 */
function getStatusColors(status: string): (typeof STATUS_CSS_VARS)[StatusLevel] {
  return STATUS_CSS_VARS[status as StatusLevel] || STATUS_CSS_VARS.pending
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const CardContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $urgency: string; $status: string }>(
  ({ $urgency, $status }) => {
    const colors = getUrgencyColors($urgency)
    const isPending = $status === 'pending'
    const isPulsing = isPending && ($urgency === 'critical' || $urgency === 'high')

    return {
      position: 'relative',
      borderRadius: '12px',
      overflow: 'hidden',
      background: 'var(--game-surface-medium, rgba(15, 30, 50, 0.95))',
      border: `2px solid ${isPending ? colors.base : colors.glow}`,
      boxShadow: isPending
        ? `0 0 20px ${colors.glow}, inset 0 0 30px rgba(0, 0, 0, 0.1)`
        : 'none',
      transition: 'all 0.3s ease',

      // Animated border glow for pending critical/high
      ...(isPulsing && {
        animation: 'approvalPulse 2s ease-in-out infinite',
      }),

      '@keyframes approvalPulse': {
        '0%, 100%': {
          boxShadow: `0 0 15px ${colors.glow}, inset 0 0 30px rgba(0, 0, 0, 0.1)`,
        },
        '50%': {
          boxShadow: `0 0 25px ${colors.glow}, inset 0 0 40px rgba(0, 0, 0, 0.05)`,
          borderColor: colors.base,
        },
      },
    }
  }
)

const Header = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $urgency: string }>(({ $urgency }) => {
  const colors = getUrgencyColors($urgency)
  return {
    display: 'flex',
    alignItems: 'center',
    gap: '12px',
    padding: '14px 16px',
    background: `linear-gradient(90deg, ${colors.glow} 0%, transparent 100%)`,
    borderBottom: `1px solid ${colors.glow}`,
  }
})

const IconWrapper = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $urgency: string }>(({ $urgency }) => {
  const colors = getUrgencyColors($urgency)
  return {
    width: '36px',
    height: '36px',
    borderRadius: '8px',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
    background: colors.glow,
    color: colors.base,
    border: `1px solid ${colors.base}`,
  }
})

const Title = styled(Typography)({
  fontWeight: 700,
  fontSize: '0.95rem',
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
  lineHeight: 1.3,
  flex: 1,
})

const UrgencyBadge = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $urgency: string }>(({ $urgency }) => {
  const colors = getUrgencyColors($urgency)
  return {
    padding: '4px 10px',
    borderRadius: '4px',
    background: colors.glow,
    border: `1px solid ${colors.base}`,
    color: colors.base,
    fontSize: '0.7rem',
    fontWeight: 700,
    textTransform: 'uppercase',
    letterSpacing: '0.05em',
    fontFamily: 'var(--game-font-heading)',
  }
})

const StatusBadge = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: string }>(({ $status }) => {
  const colors = getStatusColors($status)
  return {
    padding: '4px 10px',
    borderRadius: '4px',
    background: colors.glow,
    border: `1px solid ${colors.base}`,
    color: colors.base,
    fontSize: '0.7rem',
    fontWeight: 700,
    textTransform: 'uppercase',
    letterSpacing: '0.05em',
    fontFamily: 'var(--game-font-heading)',
    display: 'flex',
    alignItems: 'center',
    gap: '4px',
  }
})

const Content = styled(Box)({
  padding: '16px',
})

const Description = styled(Typography)({
  fontSize: '0.9rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-primary, #ffffff)',
  lineHeight: 1.6,
  marginBottom: '12px',
})

const ContextSection = styled(Box)({
  padding: '12px',
  borderRadius: '8px',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.8))',
  marginTop: '12px',
})

const MetaRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '16px',
  flexWrap: 'wrap',
  fontSize: '0.8rem',
  color: 'var(--game-text-muted, #64748b)',
  marginTop: '8px',
})

const MetaItem = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '6px',
})

const ActionsRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'flex-end',
  gap: '10px',
  padding: '12px 16px',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.5))',
})

const CompletedOverlay = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: string }>(({ $status }) => {
  const colors = getStatusColors($status)
  return {
    position: 'absolute',
    top: 0,
    left: 0,
    right: 0,
    bottom: 0,
    background: `linear-gradient(135deg, ${colors.glow} 0%, transparent 100%)`,
    pointerEvents: 'none',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
  }
})

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function formatExpiresIn(expiresAt?: string): string | null {
  if (!expiresAt) return null

  const expires = new Date(expiresAt)
  const now = new Date()
  const diffMs = expires.getTime() - now.getTime()

  if (diffMs <= 0) return 'Expired'

  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMs / 3600000)
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffDays > 0) return `${diffDays}d left`
  if (diffHours > 0) return `${diffHours}h left`
  if (diffMins > 0) return `${diffMins}m left`
  return 'Expiring soon'
}

function formatTimestamp(timestamp: string): string {
  const date = new Date(timestamp)
  return date.toLocaleString()
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export function GameApprovalCard({
  artifact,
  onDecision,
  compact = false,
}: GameApprovalCardProps) {
  const { id: ecosystemId } = useEcosystem()
  const { showToast } = useToast()
  const [processingAction, setProcessingAction] = useState<string | null>(null)
  const [showContext, setShowContext] = useState(false)

  const { data } = artifact
  const isPending = data.status === 'pending'
  const expiresIn = formatExpiresIn(data.expires_at)

  const handleApprovalAction = async (action: 'approve' | 'deny') => {
    const conversationId = data.conversation_id
    const threadId = data.thread_id

    if (!conversationId) {
      showToast('Missing conversation context for approval', 'error')
      return
    }

    try {
      setProcessingAction(action)

      await api.post(`/api/conversations/${conversationId}/resume`, null, {
        params: {
          action: action,
          thread_id: threadId,
          approval_id: data.approval_id,
          ecosystem_id: ecosystemId,
        },
      })

      showToast(
        action === 'approve' ? 'Request approved successfully' : 'Request denied',
        action === 'approve' ? 'success' : 'info'
      )

      onDecision?.(action === 'approve')
    } catch (error: any) {
      approvalLog.error(`Failed to ${action} request:`, error)
      const errorMessage = error.response?.data?.detail || error.message || `Failed to ${action} request`
      showToast(errorMessage, 'error')
    } finally {
      setProcessingAction(null)
    }
  }

  return (
    <CardContainer
      $urgency={data.urgency}
      $status={data.status}
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
    >
      {/* Completed overlay */}
      {!isPending && (
        <CompletedOverlay $status={data.status}>
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 1,
              px: 2,
              py: 1,
              borderRadius: 1,
              bgcolor: 'rgba(0,0,0,0.5)',
            }}
          >
            {data.status === 'approved' ? (
              <ApproveIcon sx={{ color: getStatusColors('approved').base }} />
            ) : data.status === 'rejected' ? (
              <DenyIcon sx={{ color: getStatusColors('rejected').base }} />
            ) : (
              <PendingIcon sx={{ color: getStatusColors('expired').base }} />
            )}
            <Typography
              sx={{
                color: getStatusColors(data.status).base,
                fontWeight: 600,
                textTransform: 'uppercase',
                fontSize: '0.75rem',
              }}
            >
              {data.status}
            </Typography>
          </Box>
        </CompletedOverlay>
      )}

      {/* Header */}
      <Header $urgency={data.urgency}>
        <IconWrapper $urgency={data.urgency}>
          {data.urgency === 'critical' || data.urgency === 'high' ? (
            <UrgentIcon />
          ) : (
            <PendingIcon />
          )}
        </IconWrapper>

        <Title>Approval Required</Title>

        <UrgencyBadge $urgency={data.urgency}>{data.urgency}</UrgencyBadge>

        {!isPending && <StatusBadge $status={data.status}>{data.status}</StatusBadge>}
      </Header>

      {/* Content */}
      <Content>
        <Description>{data.action_description}</Description>

        {/* Meta information */}
        <MetaRow>
          {data.requested_by_agent && (
            <MetaItem>
              <AgentIcon sx={{ fontSize: '1rem' }} />
              <span>Requested by: {data.requested_by_agent}</span>
            </MetaItem>
          )}

          {isPending && expiresIn && (
            <MetaItem sx={{ color: expiresIn === 'Expired' ? getStatusColors('expired').base : 'inherit' }}>
              <ExpiresIcon sx={{ fontSize: '1rem' }} />
              <span>{expiresIn}</span>
            </MetaItem>
          )}

          {data.decided_by && (
            <MetaItem>
              <PersonIcon sx={{ fontSize: '1rem' }} />
              <span>Decided by: {data.decided_by}</span>
            </MetaItem>
          )}

          {data.decided_at && (
            <MetaItem>
              <span>at {formatTimestamp(data.decided_at)}</span>
            </MetaItem>
          )}
        </MetaRow>

        {/* Context section (expandable) */}
        {data.context_summary && (
          <>
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1,
                mt: 1.5,
                cursor: 'pointer',
                color: 'var(--game-text-muted)',
                '&:hover': { color: 'var(--game-text-secondary)' },
              }}
              onClick={() => setShowContext(!showContext)}
            >
              <InfoIcon sx={{ fontSize: '0.9rem' }} />
              <Typography sx={{ fontSize: '0.8rem' }}>
                {showContext ? 'Hide context' : 'Show context'}
              </Typography>
            </Box>

            <Collapse in={showContext}>
              <ContextSection>
                <Typography
                  sx={{
                    fontSize: '0.85rem',
                    color: 'var(--game-text-secondary)',
                    lineHeight: 1.6,
                  }}
                >
                  {data.context_summary}
                </Typography>
              </ContextSection>
            </Collapse>
          </>
        )}

        {/* Decision reason (if completed) */}
        {data.decision_reason && (
          <ContextSection sx={{ mt: 2 }}>
            <Typography
              sx={{
                fontSize: '0.75rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                mb: 0.5,
              }}
            >
              Reason
            </Typography>
            <Typography
              sx={{
                fontSize: '0.85rem',
                color: 'var(--game-text-secondary)',
              }}
            >
              {data.decision_reason}
            </Typography>
          </ContextSection>
        )}
      </Content>

      {/* Action buttons (only for pending) */}
      {isPending && (
        <ActionsRow>
          <GameButton
            variant="danger"
            size="sm"
            disabled={processingAction !== null}
            onClick={() => handleApprovalAction('deny')}
            startIcon={
              processingAction === 'deny' ? <CircularProgress size={14} /> : <DenyIcon />
            }
          >
            Deny
          </GameButton>

          <GameButton
            variant="primary"
            size="sm"
            disabled={processingAction !== null}
            onClick={() => handleApprovalAction('approve')}
            startIcon={
              processingAction === 'approve' ? <CircularProgress size={14} /> : <ApproveIcon />
            }
          >
            Approve
          </GameButton>
        </ActionsRow>
      )}
    </CardContainer>
  )
}

export default GameApprovalCard
