import React from 'react'
import ApproveIcon from '@mui/icons-material/Check'
import CloseIcon from '@mui/icons-material/Close'
import ApprovalIcon from '@mui/icons-material/HowToVote'
import UrgentIcon from '@mui/icons-material/Warning'
import {
  Box,
  CircularProgress,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { motion, AnimatePresence } from 'framer-motion'
import { GameButton } from './game'
import { shouldForwardTransientProp } from '../utils/styled'

/**
 * ApprovalToast Component
 *
 * A prominent toast notification for approval requests.
 * Features:
 * - Larger than regular toasts with action buttons
 * - Urgency-based color coding
 * - Fixed position in top-right corner
 * - Slide-in animation
 * - Auto-dismiss can be disabled for critical items
 */

export interface ApprovalToastData {
  id: string
  approval_id: number | string
  conversation_id?: number
  thread_id?: string
  workflow_request_id?: string
  workflow_id?: number
  execution_id?: number
  title: string
  description: string
  urgency: 'low' | 'normal' | 'high' | 'critical'
  requesting_agent?: string
  expires_at?: string
}

export interface ApprovalToastProps {
  toast: ApprovalToastData
  onApprove: (toast: ApprovalToastData) => Promise<void>
  onDeny: (toast: ApprovalToastData) => Promise<void>
  onDismiss: (id: string) => void
  processing?: boolean
  processingAction?: 'approve' | 'deny' | null
}

// =============================================================================
// THEME-AWARE URGENCY COLORS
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

type UrgencyLevel = keyof typeof URGENCY_CSS_VARS

/**
 * Get urgency color set with fallbacks
 */
function getUrgencyColors(urgency: string): (typeof URGENCY_CSS_VARS)[UrgencyLevel] {
  return URGENCY_CSS_VARS[urgency as UrgencyLevel] || URGENCY_CSS_VARS.normal
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const ToastContainer = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $urgency: string }>(({ $urgency }) => {
  const colors = getUrgencyColors($urgency)
  const isPulsing = $urgency === 'critical' || $urgency === 'high'

  return {
    position: 'relative',
    width: '380px',
    maxWidth: 'calc(100vw - 32px)',
    borderRadius: '12px',
    overflow: 'hidden',
    background: 'var(--game-surface-medium, rgba(15, 30, 50, 0.98))',
    border: `2px solid ${colors.base}`,
    boxShadow: `0 8px 32px rgba(0, 0, 0, 0.4), 0 0 20px ${colors.glow}`,
    backdropFilter: 'blur(8px)',

    // Pulsing animation for critical/high
    ...(isPulsing
      ? {
          animation: 'toastPulse 2s ease-in-out infinite',
        }
      : {}),

    '@keyframes toastPulse': {
      '0%, 100%': {
        boxShadow: `0 8px 32px rgba(0, 0, 0, 0.4), 0 0 15px ${colors.glow}`,
      },
      '50%': {
        boxShadow: `0 8px 32px rgba(0, 0, 0, 0.4), 0 0 30px ${colors.glow}`,
        borderColor: colors.base,
      },
    },
  }
})

const Header = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $urgency: string }>(({ $urgency }) => {
  const colors = getUrgencyColors($urgency)
  return {
    display: 'flex',
    alignItems: 'center',
    gap: '10px',
    padding: '12px 14px',
    background: `linear-gradient(90deg, ${colors.glow} 0%, transparent 100%)`,
    borderBottom: `1px solid ${colors.glow}`,
  }
})

const IconWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $urgency: string }>(({ $urgency }) => {
  const colors = getUrgencyColors($urgency)
  return {
    width: '32px',
    height: '32px',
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
  fontSize: '0.9rem',
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
  flex: 1,
})

const UrgencyBadge = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $urgency: string }>(({ $urgency }) => {
  const colors = getUrgencyColors($urgency)
  return {
    padding: '3px 8px',
    borderRadius: '4px',
    background: colors.glow,
    border: `1px solid ${colors.base}`,
    color: colors.base,
    fontSize: '0.65rem',
    fontWeight: 700,
    textTransform: 'uppercase',
    letterSpacing: '0.05em',
    fontFamily: 'var(--game-font-heading)',
  }
})

const Content = styled(Box)({
  padding: '12px 14px',
})

const Description = styled(Typography)({
  fontSize: '0.85rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-secondary, #94a3b8)',
  lineHeight: 1.5,
  marginBottom: '8px',
  display: '-webkit-box',
  WebkitLineClamp: 2,
  WebkitBoxOrient: 'vertical',
  overflow: 'hidden',
})

const AgentInfo = styled(Typography)({
  fontSize: '0.75rem',
  color: 'var(--game-text-muted, #64748b)',
  marginBottom: '12px',
})

const ActionsRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'flex-end',
  gap: '8px',
})

const CloseButton = styled(IconButton)({
  position: 'absolute',
  top: '8px',
  right: '8px',
  padding: '4px',
  color: 'var(--game-text-muted, #64748b)',
  '&:hover': {
    color: 'var(--game-text-secondary, #94a3b8)',
    background: 'rgba(255, 255, 255, 0.1)',
  },
})

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export function ApprovalToast({
  toast,
  onApprove,
  onDeny,
  onDismiss,
  processing = false,
  processingAction = null,
}: ApprovalToastProps) {
  const handleApprove = async () => {
    await onApprove(toast)
  }

  const handleDeny = async () => {
    await onDeny(toast)
  }

  return (
    <ToastContainer
      $urgency={toast.urgency}
      initial={{ x: 400, opacity: 0 }}
      animate={{ x: 0, opacity: 1 }}
      exit={{ x: 400, opacity: 0 }}
      transition={{ type: 'spring', damping: 20, stiffness: 300 }}
    >
      <CloseButton onClick={() => onDismiss(toast.id)} size="small">
        <CloseIcon fontSize="small" />
      </CloseButton>

      <Header $urgency={toast.urgency}>
        <IconWrapper $urgency={toast.urgency}>
          {toast.urgency === 'critical' || toast.urgency === 'high' ? (
            <UrgentIcon fontSize="small" />
          ) : (
            <ApprovalIcon fontSize="small" />
          )}
        </IconWrapper>
        <Title>{toast.title}</Title>
        <UrgencyBadge $urgency={toast.urgency}>{toast.urgency}</UrgencyBadge>
      </Header>

      <Content>
        <Description>{toast.description}</Description>

        {toast.requesting_agent && (
          <AgentInfo>Requested by: {toast.requesting_agent}</AgentInfo>
        )}

        <ActionsRow>
          <GameButton
            variant="danger"
            size="sm"
            disabled={processing}
            onClick={handleDeny}
            startIcon={
              processingAction === 'deny' ? <CircularProgress size={12} /> : undefined
            }
          >
            Deny
          </GameButton>

          <GameButton
            variant="primary"
            size="sm"
            disabled={processing}
            onClick={handleApprove}
            startIcon={
              processingAction === 'approve' ? <CircularProgress size={12} /> : <ApproveIcon />
            }
          >
            Approve
          </GameButton>
        </ActionsRow>
      </Content>
    </ToastContainer>
  )
}

export default ApprovalToast
