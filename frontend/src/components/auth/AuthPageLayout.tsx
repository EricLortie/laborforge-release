import React from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { GamePanel } from '../game'

/**
 * AuthPageLayout
 *
 * Shared layout wrapper for all authentication pages (login, register,
 * forgot password, reset password, accept invite, onboarding success/error).
 *
 * Provides:
 * - Dark game-themed background with gradient orbs
 * - Centered content area
 * - Optional GamePanel wrapper with title
 * - Loading state support
 */

export interface AuthPageLayoutProps {
  /** Panel title */
  title?: string
  /** Panel subtitle */
  subtitle?: string
  /** Max width of the content panel */
  maxWidth?: number | string
  /** Custom glow color */
  glowColor?: string
  /** Whether to show loading state */
  loading?: boolean
  /** Loading message */
  loadingMessage?: string
  /** Whether to wrap children in GamePanel (default: true) */
  usePanel?: boolean
  /** Panel variant */
  variant?: 'default' | 'elevated' | 'sunken' | 'bordered'
  /** Children content */
  children: React.ReactNode
}

export function AuthPageLayout({
  title,
  subtitle,
  maxWidth = 420,
  glowColor = 'var(--game-primary)',
  loading = false,
  loadingMessage = 'Loading...',
  usePanel = true,
  variant = 'elevated',
  children,
}: AuthPageLayoutProps) {
  const content = loading ? (
    <Box sx={{ py: 4, textAlign: 'center' }}>
      <CircularProgress size={32} sx={{ color: 'var(--game-primary)' }} />
      <Typography
        sx={{
          mt: 2,
          color: 'var(--game-text-secondary)',
          fontFamily: 'var(--game-font-body)',
        }}
      >
        {loadingMessage}
      </Typography>
    </Box>
  ) : (
    children
  )

  return (
    <Box
      display="flex"
      flexDirection="column"
      alignItems="center"
      justifyContent="center"
      minHeight="100vh"
      sx={{
        p: 2,
        bgcolor: 'var(--game-bg-dark, #0a0a0f)',
        backgroundImage: `
          radial-gradient(ellipse at 20% 30%, rgba(0, 240, 255, 0.08) 0%, transparent 50%),
          radial-gradient(ellipse at 80% 70%, rgba(255, 0, 255, 0.06) 0%, transparent 50%)
        `,
      }}
    >
      {usePanel ? (
        <GamePanel
          variant={variant}
          title={title}
          subtitle={subtitle}
          glowColor={glowColor}
          sx={{ maxWidth, width: '100%' }}
        >
          {content}
        </GamePanel>
      ) : (
        <Box sx={{ maxWidth, width: '100%' }}>
          {content}
        </Box>
      )}
    </Box>
  )
}

export default AuthPageLayout
