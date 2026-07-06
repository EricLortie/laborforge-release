import { useEffect, useRef } from 'react'
import { Navigate } from 'react-router-dom'
import { Box, CircularProgress, Typography } from '@mui/material'

import { useSession } from '../components/SessionManager'

/**
 * LogoutPage
 *
 * Wire-up for the `/logout` route. Calls the session logout (clears
 * local-storage tokens, posts to /api/auth/logout and
 * /api/auth/local/logout to clear cookies and revoke server-side
 * sessions, then resets the in-memory user/auth state) and redirects
 * to `/` once the call is in flight.
 *
 * Before this page existed, the `/logout` URL rendered "Checking
 * access…" briefly and then a blank screen — the user remained in
 * Superuser Mode (badge at bottom of every page) because nothing
 * actually called the session-clearing path. That dead-link state was
 * F8 in the 2026-06-03 chat-frontend friction audit.
 *
 * Note: `logout()` is best-effort about the network call (catches and
 * silently drops API errors) so the local state always clears even if
 * the backend is unreachable. We rely on that contract: once the
 * effect fires, the in-memory state has been mutated synchronously,
 * and the redirect lands the visitor on a signed-out home page.
 */
export default function LogoutPage() {
  const { logout, isAuthenticated } = useSession()
  // The session contract treats logout() as idempotent, but React 18
  // StrictMode double-invokes effects in dev — we only need to call it
  // once on mount.
  const ranRef = useRef(false)

  useEffect(() => {
    if (ranRef.current) return
    ranRef.current = true
    logout()
  }, [logout])

  // Once the local auth state has cleared, the redirect lands on the
  // signed-out landing surface.
  if (!isAuthenticated) {
    return <Navigate to="/" replace />
  }

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        height: '100vh',
        gap: 2,
      }}
    >
      <CircularProgress size={36} />
      <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
        Signing you out…
      </Typography>
    </Box>
  )
}
