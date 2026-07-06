import React from 'react'
import QuotaIcon from '@mui/icons-material/Block'
import ProviderIcon from '@mui/icons-material/CloudOff'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import RetryIcon from '@mui/icons-material/Refresh'
import TimeoutIcon from '@mui/icons-material/Timer'
import AuthIcon from '@mui/icons-material/VpnKey'
import NetworkIcon from '@mui/icons-material/WifiOff'
import {
  Box,
  Button,
  CircularProgress,
  Collapse,
  IconButton,
  Typography
} from '@mui/material'
import type { StreamErrorCategory } from '../../types/streaming'
import type { StreamErrorClassification } from '../../utils/errorHandling'
/**
 * ChatErrorMessage Component
 *
 * Displays error messages inline within the chat thread with optional retry button.
 * Uses error classification to determine appropriate styling and actions.
 */



interface ChatErrorMessageProps {
  /** The error message to display */
  message: string
  /** Full error classification for UX decisions */
  classification: StreamErrorClassification
  /** Current retry attempt (0 = no retries yet) */
  retryAttempt?: number
  /** Callback to retry the failed request */
  onRetry?: () => void
  /** Whether a retry is currently in progress */
  isRetrying?: boolean
  /** Whether this is an auto-retry (silent, minimal UI) */
  isAutoRetrying?: boolean
}

/**
 * Get the appropriate icon for an error category.
 */
function getCategoryIcon(category: StreamErrorCategory): React.ReactNode {
  switch (category) {
    case 'network':
      return <NetworkIcon />
    case 'timeout':
      return <TimeoutIcon />
    case 'quota_exceeded':
      return <QuotaIcon />
    case 'authentication':
      return <AuthIcon />
    case 'provider':
      return <ProviderIcon />
    default:
      return <ErrorIcon />
  }
}

/**
 * Get severity-based colors for the error display.
 */
function getSeverityColors(severity: 'error' | 'warning' | 'info'): {
  background: string
  border: string
  text: string
  icon: string
} {
  switch (severity) {
    case 'warning':
      return {
        background: 'rgba(255, 167, 38, 0.08)',
        border: 'rgba(255, 167, 38, 0.3)',
        text: 'rgba(255, 167, 38, 0.9)',
        icon: '#ffa726',
      }
    case 'info':
      return {
        background: 'rgba(41, 182, 246, 0.08)',
        border: 'rgba(41, 182, 246, 0.3)',
        text: 'rgba(41, 182, 246, 0.9)',
        icon: '#29b6f6',
      }
    case 'error':
    default:
      return {
        background: 'rgba(244, 67, 54, 0.08)',
        border: 'rgba(244, 67, 54, 0.3)',
        text: 'rgba(244, 67, 54, 0.9)',
        icon: '#f44336',
      }
  }
}

export function ChatErrorMessage({
  message,
  classification,
  retryAttempt = 0,
  onRetry,
  isRetrying = false,
  isAutoRetrying = false,
}: ChatErrorMessageProps) {
  const [showDetails, setShowDetails] = React.useState(false)
  const colors = getSeverityColors(classification.toastSeverity)
  const icon = getCategoryIcon(classification.category)

  // For auto-retry, show minimal UI
  if (isAutoRetrying) {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          py: 1,
          px: 2,
          color: 'text.secondary',
          fontSize: '0.875rem',
        }}
      >
        <CircularProgress size={14} color="inherit" />
        <Typography variant="body2" color="text.secondary">
          Retrying... (attempt {retryAttempt + 1})
        </Typography>
      </Box>
    )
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
      role="alert"
      aria-live="polite"
    >
      {/* Header row with icon and action */}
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
          {/* User action message (primary text) */}
          <Typography
            variant="body2"
            sx={{
              color: colors.text,
              fontWeight: 500,
              lineHeight: 1.4,
            }}
          >
            {classification.userAction}
          </Typography>

          {/* Show retry info if we've retried */}
          {retryAttempt > 0 && (
            <Typography
              variant="caption"
              sx={{
                color: 'text.secondary',
                display: 'block',
                mt: 0.5,
              }}
            >
              Failed after {retryAttempt} {retryAttempt === 1 ? 'retry' : 'retries'}
            </Typography>
          )}
        </Box>

        {/* Retry button */}
        {classification.retryable && onRetry && (
          <Button
            size="small"
            variant="outlined"
            startIcon={isRetrying ? <CircularProgress size={14} color="inherit" /> : <RetryIcon />}
            onClick={onRetry}
            disabled={isRetrying}
            sx={{
              minWidth: 'auto',
              px: 1.5,
              py: 0.5,
              borderColor: colors.border,
              color: colors.text,
              '&:hover': {
                borderColor: colors.text,
                backgroundColor: 'rgba(255, 255, 255, 0.05)',
              },
            }}
          >
            {isRetrying ? 'Retrying...' : 'Retry'}
          </Button>
        )}
      </Box>

      {/* Expandable details section */}
      {message && message !== classification.userAction && (
        <>
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              cursor: 'pointer',
              color: 'text.secondary',
              '&:hover': { color: 'text.primary' },
            }}
            onClick={() => setShowDetails(!showDetails)}
          >
            <IconButton
              size="small"
              sx={{
                p: 0,
                mr: 0.5,
                transform: showDetails ? 'rotate(180deg)' : 'rotate(0deg)',
                transition: 'transform 0.2s',
              }}
            >
              <ExpandIcon fontSize="small" />
            </IconButton>
            <Typography variant="caption">
              {showDetails ? 'Hide details' : 'Show details'}
            </Typography>
          </Box>
          <Collapse in={showDetails}>
            <Box
              sx={{
                mt: 1,
                p: 1.5,
                borderRadius: 1,
                backgroundColor: 'rgba(0, 0, 0, 0.2)',
                fontFamily: 'monospace',
                fontSize: '0.75rem',
                color: 'text.secondary',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
                maxHeight: 200,
                overflow: 'auto',
              }}
            >
              {message}
            </Box>
          </Collapse>
        </>
      )}

      {/* Retry delay hint */}
      {classification.retryAfter && classification.retryAfter > 0 && (
        <Typography
          variant="caption"
          sx={{
            color: 'text.secondary',
            fontStyle: 'italic',
          }}
        >
          Suggested wait time: {classification.retryAfter} seconds
        </Typography>
      )}
    </Box>
  )
}

export default ChatErrorMessage
