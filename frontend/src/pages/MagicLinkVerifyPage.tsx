import React, { useEffect, useRef, useState } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { GameAlert, GameButton, GamePanel, GameTextField } from '../components/game'
import { useSession } from '../components/SessionManager'
import { useToast } from '../components/ToastContext'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'

/**
 * Landing page for magic-link sign-in emails (/login/magic?token=...).
 *
 * Exchanges the token for the standard HttpOnly session cookies via
 * POST /api/auth/magic-link/verify. MFA-enabled accounts complete the code
 * step here through the same /auth/login-cookie/mfa handshake as password
 * login.
 */
export default function MagicLinkVerifyPage() {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const { loginCookieMfa, refreshSession } = useSession()
  const { showToast } = useToast()

  const token = searchParams.get('token') || ''

  const [status, setStatus] = useState<'verifying' | 'mfa' | 'error'>('verifying')
  const [error, setError] = useState<string | null>(null)

  // MFA step state
  const [mfaSessionToken, setMfaSessionToken] = useState<string | null>(null)
  const [mfaCode, setMfaCode] = useState('')
  const [mfaLoading, setMfaLoading] = useState(false)

  const attempted = useRef(false)

  usePublicPageSeo({
    title: 'Sign In',
    description: 'Completing your sign-in link.',
  })

  const finishLogin = async () => {
    await refreshSession()
    showToast('Login successful!', 'success')
    navigate('/', { replace: true })
  }

  useEffect(() => {
    if (attempted.current) return
    attempted.current = true

    if (!token) {
      setStatus('error')
      setError('This sign-in link is missing its token. Request a new one from the login page.')
      return
    }

    ;(async () => {
      try {
        const { data } = await api.post('/api/auth/magic-link/verify', { token })
        if (data?.mfa_required && data?.mfa_token) {
          setMfaSessionToken(data.mfa_token)
          setStatus('mfa')
          return
        }
        await finishLogin()
      } catch (err: any) {
        setStatus('error')
        if (err?.response?.status === 401) {
          setError('This sign-in link is invalid or has expired. Request a new one from the login page.')
        } else if (err?.response?.status === 423) {
          setError('This account is temporarily locked. Try again in a few minutes.')
        } else {
          setError('Sign-in failed. Please try again from the login page.')
        }
      }
    })()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])

  const handleMfaVerify = async () => {
    if (!mfaSessionToken || mfaCode.length < 6) return
    setMfaLoading(true)
    setError(null)
    try {
      const result = await loginCookieMfa(mfaSessionToken, mfaCode)
      if (result.success) {
        await finishLogin()
      } else {
        setError(result.error || 'Invalid verification code')
      }
    } catch {
      setError('Verification failed. Please try again.')
    } finally {
      setMfaLoading(false)
    }
  }

  return (
    <Box
      display="flex"
      flexDirection="column"
      alignItems="center"
      justifyContent="center"
      minHeight="60vh"
      sx={{ p: 2 }}
    >
      <GamePanel
        variant="elevated"
        title="Sign In"
        glowColor="var(--game-primary)"
        sx={{ maxWidth: 420, width: '100%' }}
      >
        {status === 'verifying' && (
          <Box sx={{ py: 3, textAlign: 'center' }}>
            <CircularProgress size={28} sx={{ color: 'var(--game-primary)' }} />
            <Typography
              variant="body2"
              sx={{ mt: 1, color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)' }}
            >
              Checking your sign-in link...
            </Typography>
          </Box>
        )}

        {status === 'mfa' && (
          <>
            <Typography
              variant="body2"
              sx={{ mb: 2, color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)' }}
            >
              Enter the 6-digit code from your authenticator app to finish signing in.
            </Typography>
            {error && (
              <GameAlert severity="error" dismissible onClose={() => setError(null)} sx={{ mb: 2 }}>
                {error}
              </GameAlert>
            )}
            <GameTextField
              fullWidth
              label="Verification code"
              value={mfaCode}
              onChange={(e) => setMfaCode(e.target.value.replace(/\s/g, ''))}
              autoFocus
              gameSize="md"
              sx={{ mb: 2 }}
            />
            <GameButton
              variant="primary"
              size="lg"
              fullWidth
              onClick={handleMfaVerify}
              disabled={mfaLoading || mfaCode.length < 6}
            >
              {mfaLoading ? <CircularProgress size={24} sx={{ color: 'inherit' }} /> : 'Verify'}
            </GameButton>
          </>
        )}

        {status === 'error' && (
          <>
            <GameAlert severity="error" sx={{ mb: 2 }}>
              {error}
            </GameAlert>
            <GameButton variant="secondary" size="md" fullWidth onClick={() => navigate('/login')}>
              Back to login
            </GameButton>
          </>
        )}
      </GamePanel>
    </Box>
  )
}
