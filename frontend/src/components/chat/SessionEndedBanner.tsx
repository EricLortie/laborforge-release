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
import { Box, Button, Typography } from '@mui/material'
import type { SessionEndReason, SessionStatus } from '../../types/streaming'
/**
 * SessionEndedBanner Component
 *
 * Displays a banner when a conversation session has ended.
 * Shows the end reason and provides user-friendly messaging.
 */



interface SessionEndedBannerProps {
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

/**
 * Get severity-based colors for the banner display.
 */
function getSeverityColors(severity: 'success' | 'info' | 'warning' | 'error'): {
  background: string
  border: string
  text: string
  icon: string
} {
  switch (severity) {
    case 'success':
      return {
        background: 'rgba(46, 125, 50, 0.08)',
        border: 'rgba(46, 125, 50, 0.3)',
        text: 'rgba(46, 125, 50, 0.9)',
        icon: '#2e7d32',
      }
    case 'warning':
      return {
        background: 'rgba(255, 167, 38, 0.08)',
        border: 'rgba(255, 167, 38, 0.3)',
        text: 'rgba(255, 167, 38, 0.9)',
        icon: '#ffa726',
      }
    case 'error':
      return {
        background: 'rgba(244, 67, 54, 0.08)',
        border: 'rgba(244, 67, 54, 0.3)',
        text: 'rgba(244, 67, 54, 0.9)',
        icon: '#f44336',
      }
    case 'info':
    default:
      return {
        background: 'rgba(41, 182, 246, 0.08)',
        border: 'rgba(41, 182, 246, 0.3)',
        text: 'rgba(41, 182, 246, 0.9)',
        icon: '#29b6f6',
      }
  }
}

export function SessionEndedBanner({
  sessionStatus,
  endReason,
  message,
  onStartNewConversation,
  canStartNew = true,
}: SessionEndedBannerProps) {
  const config = getDisplayConfig(sessionStatus, endReason)
  const colors = getSeverityColors(config.severity)
  const icon = getReasonIcon(endReason)

  // Don't render if session is active
  if (sessionStatus === 'active') {
    return null
  }

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        gap: 1,
        my: 2,
        mx: 2,
        p: 2,
        borderRadius: 2,
        backgroundColor: colors.background,
        border: `1px solid ${colors.border}`,
      }}
      role="status"
      aria-live="polite"
    >
      {/* Header row with icon and title */}
      <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.5 }}>
        {/* Icon */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: colors.icon,
            mt: 0.25,
          }}
        >
          {icon}
        </Box>

        {/* Content */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          {/* Title */}
          <Typography
            variant="body2"
            sx={{
              color: colors.text,
              fontWeight: 600,
              lineHeight: 1.4,
            }}
          >
            {config.title}
          </Typography>

          {/* Description or custom message */}
          <Typography
            variant="body2"
            sx={{
              color: 'text.secondary',
              mt: 0.5,
              lineHeight: 1.4,
            }}
          >
            {message || config.description}
          </Typography>
        </Box>

        {/* New conversation button */}
        {canStartNew && onStartNewConversation && (
          <Button
            size="small"
            variant="outlined"
            onClick={onStartNewConversation}
            sx={{
              minWidth: 'auto',
              px: 1.5,
              py: 0.5,
              borderColor: colors.border,
              color: colors.text,
              whiteSpace: 'nowrap',
              '&:hover': {
                borderColor: colors.text,
                backgroundColor: 'rgba(255, 255, 255, 0.05)',
              },
            }}
          >
            New Conversation
          </Button>
        )}
      </Box>
    </Box>
  )
}

export default SessionEndedBanner
