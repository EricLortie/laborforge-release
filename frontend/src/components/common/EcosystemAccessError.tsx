import React from 'react'
import AdminIcon from '@mui/icons-material/AdminPanelSettings'
import MaintenanceIcon from '@mui/icons-material/Build'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import HomeIcon from '@mui/icons-material/Home'
import LockIcon from '@mui/icons-material/Lock'
import LoginIcon from '@mui/icons-material/Login'
import RequestAccessIcon from '@mui/icons-material/PersonAdd'
import SearchIcon from '@mui/icons-material/Search'
import {
  Box,
  Button,
  Container,
  Divider,
  Paper,
  Stack,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
/**
 * EcosystemAccessError Component
 *
 * Enterprise-grade error handling for ecosystem access scenarios.
 * Handles various access denied, not found, and authentication states
 * with appropriate messaging and actions for different user types.
 */



export type EcosystemAccessErrorType =
  | 'not_authenticated'
  | 'not_member'
  | 'not_found'
  | 'inactive'
  | 'forbidden'
  | 'loading_failed'
  | 'unknown'

export interface EcosystemAccessErrorProps {
  /** Type of access error */
  errorType: EcosystemAccessErrorType
  /** Ecosystem slug (for navigation) */
  ecosystemSlug?: string
  /** Ecosystem name (for display) */
  ecosystemName?: string
  /** Whether the current user is a superuser */
  isSuperuser?: boolean
  /** Whether the current user is authenticated */
  isAuthenticated?: boolean
  /** Custom error message to display */
  customMessage?: string
  /** Callback when user requests access */
  onRequestAccess?: () => void
  /** Show debug info (for development) */
  showDebugInfo?: boolean
  /** Additional debug context */
  debugContext?: Record<string, unknown>
}

interface ErrorConfig {
  icon: React.ReactNode
  title: string
  message: string
  variant: 'error' | 'warning' | 'info'
  actions: Array<{
    label: string
    icon: React.ReactNode
    onClick: () => void
    variant: 'contained' | 'outlined' | 'text'
    color?: 'primary' | 'secondary' | 'error' | 'warning' | 'info'
  }>
}

export const EcosystemAccessError: React.FC<EcosystemAccessErrorProps> = ({
  errorType,
  ecosystemSlug,
  ecosystemName,
  isSuperuser = false,
  isAuthenticated = false,
  customMessage,
  onRequestAccess,
  showDebugInfo = false,
  debugContext,
}) => {
  const navigate = useNavigate()

  // Build navigation helpers
  const goHome = () => navigate('/')
  const goDiscover = () => navigate('/discover')
  const goLogin = () => {
    const returnUrl = encodeURIComponent(window.location.pathname)
    if (ecosystemSlug) {
      navigate(`/ecosystem/${ecosystemSlug}/login?returnUrl=${returnUrl}`)
    } else {
      navigate(`/login?returnUrl=${returnUrl}`)
    }
  }
  const goRegister = () => {
    if (ecosystemSlug) {
      navigate(`/ecosystem/${ecosystemSlug}/register`)
    } else {
      navigate('/register')
    }
  }

  // Configure error display based on type and user state
  const getErrorConfig = (): ErrorConfig => {
    const displayName = ecosystemName || ecosystemSlug || 'this ecosystem'

    switch (errorType) {
      case 'not_authenticated':
        return {
          icon: <LoginIcon sx={{ fontSize: 48 }} />,
          title: 'Authentication Required',
          message: `Please sign in to access ${displayName}.`,
          variant: 'info',
          actions: [
            { label: 'Sign In', icon: <LoginIcon />, onClick: goLogin, variant: 'contained' },
            { label: 'Create Account', icon: <RequestAccessIcon />, onClick: goRegister, variant: 'outlined' },
            { label: 'Browse Public', icon: <SearchIcon />, onClick: goDiscover, variant: 'text' },
          ],
        }

      case 'not_member':
        if (isSuperuser) {
          // Superusers should have access - this is likely a bug
          return {
            icon: <AdminIcon sx={{ fontSize: 48 }} />,
            title: 'Access Issue Detected',
            message: `You are a platform administrator but access was denied. This may indicate a system issue.`,
            variant: 'warning',
            actions: [
              { label: 'Retry', icon: <ErrorIcon />, onClick: () => window.location.reload(), variant: 'contained' },
              { label: 'Go to Admin', icon: <AdminIcon />, onClick: () => navigate('/admin'), variant: 'outlined' },
              { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'text' },
            ],
          }
        }
        return {
          icon: <LockIcon sx={{ fontSize: 48 }} />,
          title: 'Membership Required',
          message: isAuthenticated
            ? `You don't have access to ${displayName}. You may need to request an invitation from an administrator.`
            : `${displayName} requires membership. Please sign in or request access.`,
          variant: 'warning',
          actions: isAuthenticated
            ? [
                ...(onRequestAccess
                  ? [{ label: 'Request Access', icon: <RequestAccessIcon />, onClick: onRequestAccess, variant: 'contained' as const }]
                  : []),
                { label: 'Browse Other Ecosystems', icon: <SearchIcon />, onClick: goDiscover, variant: 'outlined' },
                { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'text' },
              ]
            : [
                { label: 'Sign In', icon: <LoginIcon />, onClick: goLogin, variant: 'contained' },
                { label: 'Create Account', icon: <RequestAccessIcon />, onClick: goRegister, variant: 'outlined' },
                { label: 'Browse Public', icon: <SearchIcon />, onClick: goDiscover, variant: 'text' },
              ],
        }

      case 'not_found':
        return {
          icon: <SearchIcon sx={{ fontSize: 48 }} />,
          title: 'Ecosystem Not Found',
          message: `The ecosystem "${ecosystemSlug || 'requested'}" doesn't exist or may have been removed.`,
          variant: 'error',
          actions: [
            { label: 'Browse Ecosystems', icon: <SearchIcon />, onClick: goDiscover, variant: 'contained' },
            { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'outlined' },
          ],
        }

      case 'inactive':
        return {
          icon: <MaintenanceIcon sx={{ fontSize: 48 }} />,
          title: 'Ecosystem Unavailable',
          message: `${displayName} is currently inactive or undergoing maintenance. Please try again later.`,
          variant: 'warning',
          actions: [
            { label: 'Browse Other Ecosystems', icon: <SearchIcon />, onClick: goDiscover, variant: 'contained' },
            { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'outlined' },
          ],
        }

      case 'forbidden':
        return {
          icon: <LockIcon sx={{ fontSize: 48 }} />,
          title: 'Access Denied',
          message: `You don't have permission to access ${displayName}.`,
          variant: 'error',
          actions: isAuthenticated
            ? [
                { label: 'Browse Other Ecosystems', icon: <SearchIcon />, onClick: goDiscover, variant: 'contained' },
                { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'outlined' },
              ]
            : [
                { label: 'Sign In', icon: <LoginIcon />, onClick: goLogin, variant: 'contained' },
                { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'outlined' },
              ],
        }

      case 'loading_failed':
        return {
          icon: <ErrorIcon sx={{ fontSize: 48 }} />,
          title: 'Failed to Load',
          message: `Unable to load ${displayName}. Please check your connection and try again.`,
          variant: 'error',
          actions: [
            { label: 'Retry', icon: <ErrorIcon />, onClick: () => window.location.reload(), variant: 'contained' },
            { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'outlined' },
          ],
        }

      default:
        return {
          icon: <ErrorIcon sx={{ fontSize: 48 }} />,
          title: 'Something Went Wrong',
          message: customMessage || 'An unexpected error occurred. Please try again.',
          variant: 'error',
          actions: [
            { label: 'Retry', icon: <ErrorIcon />, onClick: () => window.location.reload(), variant: 'contained' },
            { label: 'Home', icon: <HomeIcon />, onClick: goHome, variant: 'outlined' },
          ],
        }
    }
  }

  const config = getErrorConfig()

  // Map variant to color
  const variantColors = {
    error: { bg: 'rgba(211, 47, 47, 0.08)', border: '#d32f2f', icon: '#d32f2f' },
    warning: { bg: 'rgba(237, 108, 2, 0.08)', border: '#ed6c02', icon: '#ed6c02' },
    info: { bg: 'rgba(2, 136, 209, 0.08)', border: '#0288d1', icon: '#0288d1' },
  }
  const colors = variantColors[config.variant]

  return (
    <Container maxWidth="sm" sx={{ py: 8 }}>
      <Paper
        elevation={0}
        sx={{
          p: 4,
          textAlign: 'center',
          border: `1px solid ${colors.border}`,
          borderRadius: 2,
          bgcolor: colors.bg,
        }}
      >
        <Box sx={{ color: colors.icon, mb: 2 }}>{config.icon}</Box>

        <Typography variant="h5" gutterBottom sx={{ fontWeight: 600 }}>
          {config.title}
        </Typography>

        <Typography variant="body1" color="text.secondary" sx={{ mb: 3 }}>
          {customMessage || config.message}
        </Typography>

        <Stack direction="row" spacing={2} justifyContent="center" flexWrap="wrap" useFlexGap>
          {config.actions.map((action, index) => (
            <Button
              key={index}
              variant={action.variant}
              color={action.color || 'primary'}
              startIcon={action.icon}
              onClick={action.onClick}
              sx={{ minWidth: 140 }}
            >
              {action.label}
            </Button>
          ))}
        </Stack>

        {/* Debug info for development */}
        {showDebugInfo && debugContext && (
          <>
            <Divider sx={{ my: 3 }} />
            <Box sx={{ textAlign: 'left' }}>
              <Typography variant="caption" color="text.secondary" component="div">
                Debug Info:
              </Typography>
              <Box
                component="pre"
                sx={{
                  fontSize: '0.75rem',
                  bgcolor: 'rgba(0,0,0,0.05)',
                  p: 1,
                  borderRadius: 1,
                  overflow: 'auto',
                  maxHeight: 200,
                }}
              >
                {JSON.stringify(
                  {
                    errorType,
                    ecosystemSlug,
                    isSuperuser,
                    isAuthenticated,
                    ...debugContext,
                  },
                  null,
                  2
                )}
              </Box>
            </Box>
          </>
        )}
      </Paper>
    </Container>
  )
}

export default EcosystemAccessError
