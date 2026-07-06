import React from 'react'
import RateLimitIcon from '@mui/icons-material/BlockOutlined'
import ConfigIcon from '@mui/icons-material/Build'
import CloseIcon from '@mui/icons-material/Close'
import ProviderIcon from '@mui/icons-material/CloudOff'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import TimeoutIcon from '@mui/icons-material/Timer'
import NetworkIcon from '@mui/icons-material/WifiOff'
import { Box, IconButton, Typography, styled } from '@mui/material'
import { GameChip } from '../game'
import { AnimatePresence, motion } from 'framer-motion'
import {
  getFullErrorInfo,
  type ErrorDisplayContext,
  type ErrorVerbosity,
  type UserErrorRole
} from '../../utils/chatErrorMessages'

/**
 * GameErrorAlert Component
 *
 * Standardized error display for game-themed UI components.
 * Transforms technical errors into context-appropriate messages
 * based on user role, ecosystem settings, and error type.
 *
 * Verbosity levels:
 * - minimal: Generic messages (public users)
 * - standard: Category-specific messages (authenticated members)
 * - detailed: Include provider/model info (admins)
 * - verbose: Full technical details (superusers/developers)
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameErrorAlertProps {
  /** The error message or Error object */
  error: string | Error | null
  /** Whether the user is authenticated */
  isAuthenticated?: boolean
  /** User's role in the ecosystem */
  userRole?: UserErrorRole
  /** Ecosystem error verbosity setting (overrides role-based default) */
  ecosystemVerbosity?: ErrorVerbosity
  /** Called when the error is dismissed */
  onDismiss?: () => void
  /** Whether the alert can be dismissed */
  dismissible?: boolean
  /** Variant for different contexts */
  variant?: 'inline' | 'banner' | 'card'
  /** Show technical details (auto-determined by verbosity if not set) */
  showTechnicalDetails?: boolean
  /** Show suggested actions */
  showSuggestedActions?: boolean
  /** Custom action buttons */
  actions?: React.ReactNode
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const AlertContainer = styled(motion.div)<{
  $variant: 'inline' | 'banner' | 'card'
  $bgColor: string
  $borderColor: string
}>(({ $variant, $bgColor, $borderColor }) => ({
  padding: $variant === 'card' ? '16px' : '10px 16px',
  background: $bgColor,
  border: $variant === 'card' ? `1px solid ${$borderColor}` : 'none',
  borderBottom: $variant === 'banner' ? `1px solid ${$borderColor}` : undefined,
  borderRadius: $variant === 'card' ? '8px' : 0,
  display: 'flex',
  flexDirection: 'column',
  gap: '8px',
}))

const AlertContent = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  justifyContent: 'space-between',
  gap: '12px',
})

const MessageBox = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  gap: '10px',
  flex: 1,
})

const IconWrapper = styled(Box)({
  marginTop: '2px',
  flexShrink: 0,
})

const TextWrapper = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const MainMessage = styled(Typography)({
  fontSize: '0.85rem',
  fontFamily: 'var(--game-font-body)',
  lineHeight: 1.4,
})

const TechnicalDetails = styled(Typography)({
  color: 'var(--game-text-muted)',
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  marginTop: '4px',
  opacity: 0.8,
})

const ActionsBox = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  flexShrink: 0,
})

// =============================================================================
// HELPERS
// =============================================================================

type IconHint = 'network' | 'clock' | 'warning' | 'error' | 'maintenance' | 'config'

/** Get icon for error type */
function getErrorIcon(iconHint: IconHint): React.ReactNode {
  const iconSx = { fontSize: '1.1rem' }

  switch (iconHint) {
    case 'network':
      return <NetworkIcon sx={iconSx} />
    case 'clock':
      return <TimeoutIcon sx={iconSx} />
    case 'warning':
      return <RateLimitIcon sx={iconSx} />
    case 'maintenance':
      return <ProviderIcon sx={iconSx} />
    case 'config':
      return <ConfigIcon sx={iconSx} />
    case 'error':
    default:
      return <ErrorIcon sx={iconSx} />
  }
}

/** Get colors for error type */
function getErrorColors(iconHint: IconHint): {
  color: string
  bgColor: string
  borderColor: string
} {
  switch (iconHint) {
    case 'network':
    case 'clock':
      return {
        color: 'var(--game-warning)',
        bgColor: 'color-mix(in srgb, var(--game-warning) 12%, transparent)',
        borderColor: 'color-mix(in srgb, var(--game-warning) 45%, transparent)',
      }
    case 'warning':
      return {
        color: 'var(--game-semantic-category)',
        bgColor: 'color-mix(in srgb, var(--game-semantic-category) 12%, transparent)',
        borderColor: 'color-mix(in srgb, var(--game-semantic-category) 45%, transparent)',
      }
    case 'maintenance':
      return {
        color: 'var(--game-primary)',
        bgColor: 'color-mix(in srgb, var(--game-primary) 12%, transparent)',
        borderColor: 'color-mix(in srgb, var(--game-primary) 45%, transparent)',
      }
    case 'config':
      return {
        color: 'var(--game-semantic-role)',
        bgColor: 'color-mix(in srgb, var(--game-semantic-role) 12%, transparent)',
        borderColor: 'color-mix(in srgb, var(--game-semantic-role) 45%, transparent)',
      }
    case 'error':
    default:
      return {
        color: 'var(--game-error)',
        bgColor: 'color-mix(in srgb, var(--game-error) 12%, transparent)',
        borderColor: 'color-mix(in srgb, var(--game-error) 45%, transparent)',
      }
  }
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameErrorAlert({
  error,
  isAuthenticated = false,
  userRole,
  ecosystemVerbosity,
  onDismiss,
  dismissible = true,
  variant = 'inline',
  showTechnicalDetails,
  showSuggestedActions = false,
  actions,
}: GameErrorAlertProps) {
  if (!error) return null

  // Build context for error classification
  const context: Partial<ErrorDisplayContext> = {
    isAuthenticated,
    userRole: userRole || (isAuthenticated ? 'member' : 'public'),
    ecosystemVerbosity,
  }

  const errorInfo = getFullErrorInfo(error, context)
  const colors = getErrorColors(errorInfo.iconHint)

  // Show technical details if explicitly requested or if verbosity includes them
  const shouldShowTechnical = showTechnicalDetails ?? !!errorInfo.technicalDetails

  return (
    <AnimatePresence>
      <AlertContainer
        $variant={variant}
        $bgColor={colors.bgColor}
        $borderColor={colors.borderColor}
        initial={{ opacity: 0, height: 0 }}
        animate={{ opacity: 1, height: 'auto' }}
        exit={{ opacity: 0, height: 0 }}
        transition={{ duration: 0.2 }}
      >
        <AlertContent>
          <MessageBox>
            <IconWrapper sx={{ color: colors.color }}>
              {getErrorIcon(errorInfo.iconHint)}
            </IconWrapper>
            <TextWrapper>
              <MainMessage sx={{ color: colors.color }}>
                {errorInfo.message}
              </MainMessage>
              {shouldShowTechnical && errorInfo.technicalDetails && (
                <TechnicalDetails>
                  {errorInfo.technicalDetails}
                </TechnicalDetails>
              )}
              {showSuggestedActions && errorInfo.suggestedActions.length > 0 && (
                <Box sx={{ mt: 1, display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
                  {errorInfo.suggestedActions.map((action, i) => (
                    <GameChip
                      key={i}
                      label={action}
                      size="small"
                      variant="outlined"
                      sx={{
                        fontSize: '0.65rem',
                        height: 20,
                        borderColor: colors.borderColor,
                        color: colors.color,
                        opacity: 0.8,
                      }}
                    />
                  ))}
                </Box>
              )}
            </TextWrapper>
          </MessageBox>

          <ActionsBox>
            {actions}
            {dismissible && onDismiss && (
              <IconButton
                size="small"
                onClick={onDismiss}
                sx={{ color: colors.color }}
              >
                <CloseIcon fontSize="small" />
              </IconButton>
            )}
          </ActionsBox>
        </AlertContent>
      </AlertContainer>
    </AnimatePresence>
  )
}

/**
 * Simple inline error message for smaller contexts.
 * Uses the same classification but with minimal styling.
 */
export function GameErrorText({
  error,
  isAuthenticated = false,
  userRole,
  ecosystemVerbosity,
}: {
  error: string | Error | null
  isAuthenticated?: boolean
  userRole?: UserErrorRole
  ecosystemVerbosity?: ErrorVerbosity
}) {
  if (!error) return null

  const context: Partial<ErrorDisplayContext> = {
    isAuthenticated,
    userRole: userRole || (isAuthenticated ? 'member' : 'public'),
    ecosystemVerbosity,
  }

  const errorInfo = getFullErrorInfo(error, context)
  const colors = getErrorColors(errorInfo.iconHint)

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, color: colors.color }}>
      {getErrorIcon(errorInfo.iconHint)}
      <Typography
        variant="body2"
        sx={{
          color: colors.color,
          fontFamily: 'var(--game-font-body)',
        }}
      >
        {errorInfo.message}
      </Typography>
    </Box>
  )
}

export default GameErrorAlert
