import React from 'react'
import ResolvedIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import PolicyIcon from '@mui/icons-material/Gavel'
import DefaultIcon from '@mui/icons-material/Info'
import MaxTurnsIcon from '@mui/icons-material/Loop'
import UserEndedIcon from '@mui/icons-material/PersonOff'
import ShutdownIcon from '@mui/icons-material/PowerSettingsNew'
import MaxDurationIcon from '@mui/icons-material/Schedule'
import AgentEndedIcon from '@mui/icons-material/SmartToy'
import TransferredIcon from '@mui/icons-material/SwapHoriz'
import TimeoutIcon from '@mui/icons-material/Timer'
import { Box, Typography, styled } from '@mui/material'
import { motion } from 'framer-motion'
import type { SessionEndReason, SessionStatus } from '../../types/streaming'
import { GameButton } from '../game'
/**
 * GameSessionEndedBanner Component
 *
 * Game-themed banner displayed when a conversation session has ended.
 * Uses the game design system for consistent styling with discover/public views.
 */



// =============================================================================
// TYPES
// =============================================================================

interface GameSessionEndedBannerProps {
  /** The session status (should be non-active) */
  sessionStatus: SessionStatus
  /** The reason the session ended */
  endReason?: SessionEndReason
  /** Optional user-friendly message about why session ended */
  message?: string
  /** Callback to start a new conversation */
  onStartNewConversation?: () => void
  /** Whether the user can start a new conversation */
  canStartNew?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const BannerWrapper = styled(motion.div)<{ severity: string }>(({ severity }) => {
  const colors = {
    success: {
      bg: 'rgba(0, 255, 136, 0.08)',
      border: 'rgba(0, 255, 136, 0.3)',
      glow: '0 0 20px rgba(0, 255, 136, 0.2)',
    },
    info: {
      bg: 'rgba(0, 240, 255, 0.08)',
      border: 'rgba(0, 240, 255, 0.3)',
      glow: '0 0 20px rgba(0, 240, 255, 0.2)',
    },
    warning: {
      bg: 'rgba(255, 170, 0, 0.08)',
      border: 'rgba(255, 170, 0, 0.3)',
      glow: '0 0 20px rgba(255, 170, 0, 0.2)',
    },
    error: {
      bg: 'rgba(255, 82, 82, 0.08)',
      border: 'rgba(255, 82, 82, 0.3)',
      glow: '0 0 20px rgba(255, 82, 82, 0.2)',
    },
  }

  const c = colors[severity as keyof typeof colors] || colors.info

  return {
    display: 'flex',
    flexDirection: 'column',
    gap: '8px',
    margin: '12px 16px',
    padding: '16px',
    borderRadius: '12px',
    background: c.bg,
    border: `1px solid ${c.border}`,
    boxShadow: c.glow,
    backdropFilter: 'blur(8px)',
  }
})

const HeaderRow = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  gap: '12px',
})

const IconWrapper = styled(Box)<{ severity: string }>(({ severity }) => {
  const iconColors = {
    success: 'var(--game-success, #00ff88)',
    info: 'var(--game-primary, #00f0ff)',
    warning: 'var(--game-warning, #ffaa00)',
    error: 'var(--game-error, #ff5252)',
  }

  return {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    color: iconColors[severity as keyof typeof iconColors] || iconColors.info,
    marginTop: '2px',
  }
})

const ContentWrapper = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const Title = styled(Typography)<{ severity: string }>(({ severity }) => {
  const textColors = {
    success: 'rgba(0, 255, 136, 0.9)',
    info: 'rgba(0, 240, 255, 0.9)',
    warning: 'rgba(255, 170, 0, 0.9)',
    error: 'rgba(255, 82, 82, 0.9)',
  }

  return {
    fontFamily: 'var(--game-font-heading)',
    fontWeight: 600,
    fontSize: '0.95rem',
    lineHeight: 1.4,
    color: textColors[severity as keyof typeof textColors] || textColors.info,
  }
})

const Description = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.85rem',
  lineHeight: 1.5,
  color: 'var(--game-text-secondary, #a0aec0)',
  marginTop: '4px',
})

// =============================================================================
// HELPERS
// =============================================================================

/**
 * Get the appropriate icon for a session end reason.
 */
function getReasonIcon(reason?: SessionEndReason): React.ReactNode {
  switch (reason) {
    case 'resolved':
      return <ResolvedIcon />
    case 'user_ended':
      return <UserEndedIcon />
    case 'agent_ended':
      return <AgentEndedIcon />
    case 'timeout':
      return <TimeoutIcon />
    case 'max_turns':
      return <MaxTurnsIcon />
    case 'max_duration':
      return <MaxDurationIcon />
    case 'error':
      return <ErrorIcon />
    case 'transferred':
      return <TransferredIcon />
    case 'policy_violation':
      return <PolicyIcon />
    case 'system_shutdown':
      return <ShutdownIcon />
    default:
      return <DefaultIcon />
  }
}

/**
 * Get display configuration based on session status and reason.
 */
function getDisplayConfig(status: SessionStatus, reason?: SessionEndReason): {
  title: string
  description: string
  severity: 'success' | 'info' | 'warning' | 'error'
} {
  // First check by status
  if (status === 'completed') {
    return {
      title: 'Conversation Completed',
      description: 'This conversation has been successfully completed.',
      severity: 'success',
    }
  }

  if (status === 'transferred') {
    return {
      title: 'Conversation Transferred',
      description: 'This conversation has been transferred to another agent.',
      severity: 'info',
    }
  }

  if (status === 'expired') {
    return {
      title: 'Session Expired',
      description: 'This session expired due to inactivity.',
      severity: 'warning',
    }
  }

  if (status === 'paused') {
    return {
      title: 'Session Paused',
      description: 'This session has been paused.',
      severity: 'info',
    }
  }

  // Then check by reason for more specific messaging
  switch (reason) {
    case 'resolved':
      return {
        title: 'Issue Resolved',
        description: 'The agent has marked this conversation as resolved.',
        severity: 'success',
      }
    case 'user_ended':
      return {
        title: 'Session Ended',
        description: 'You ended this conversation session.',
        severity: 'info',
      }
    case 'agent_ended':
      return {
        title: 'Session Ended',
        description: 'The agent has concluded this conversation.',
        severity: 'info',
      }
    case 'timeout':
      return {
        title: 'Session Timed Out',
        description: 'This session timed out due to inactivity.',
        severity: 'warning',
      }
    case 'max_turns':
      return {
        title: 'Turn Limit Reached',
        description: 'This conversation reached the maximum number of turns.',
        severity: 'warning',
      }
    case 'max_duration':
      return {
        title: 'Duration Limit Reached',
        description: 'This conversation reached the maximum allowed duration.',
        severity: 'warning',
      }
    case 'error':
      return {
        title: 'Session Error',
        description: 'This session ended due to an error.',
        severity: 'error',
      }
    case 'transferred':
      return {
        title: 'Transferred',
        description: 'This conversation was transferred to another agent.',
        severity: 'info',
      }
    case 'policy_violation':
      return {
        title: 'Policy Violation',
        description: 'This session was ended due to a policy violation.',
        severity: 'error',
      }
    case 'system_shutdown':
      return {
        title: 'System Shutdown',
        description: 'This session was ended due to system maintenance.',
        severity: 'warning',
      }
    default:
      return {
        title: 'Session Ended',
        description: 'This conversation session is no longer active.',
        severity: 'info',
      }
  }
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameSessionEndedBanner({
  sessionStatus,
  endReason,
  message,
  onStartNewConversation,
  canStartNew = true,
}: GameSessionEndedBannerProps) {
  const config = getDisplayConfig(sessionStatus, endReason)
  const icon = getReasonIcon(endReason)

  // Don't render if session is active
  if (sessionStatus === 'active') {
    return null
  }

  return (
    <BannerWrapper
      severity={config.severity}
      initial={{ opacity: 0, height: 0 }}
      animate={{ opacity: 1, height: 'auto' }}
      exit={{ opacity: 0, height: 0 }}
      transition={{ duration: 0.3, ease: 'easeOut' }}
      role="status"
      aria-live="polite"
    >
      <HeaderRow>
        <IconWrapper severity={config.severity}>
          {icon}
        </IconWrapper>

        <ContentWrapper>
          <Title severity={config.severity}>
            {config.title}
          </Title>
          <Description>
            {message || config.description}
          </Description>
        </ContentWrapper>

        {canStartNew && onStartNewConversation && (
          <GameButton
            variant="secondary"
            size="sm"
            onClick={onStartNewConversation}
          >
            New Chat
          </GameButton>
        )}
      </HeaderRow>
    </BannerWrapper>
  )
}

export default GameSessionEndedBanner
