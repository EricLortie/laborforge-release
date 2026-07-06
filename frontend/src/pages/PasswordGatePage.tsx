import React, { useEffect, useMemo, useState } from 'react'
import LockIcon from '@mui/icons-material/Lock'
import ScheduleIcon from '@mui/icons-material/Schedule'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Fade,
  Link,
  Paper,
  TextField,
  Typography,
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'


interface PasswordGatePageProps {
  scope: 'site' | 'ecosystem'
  ecosystemId?: number
  message?: string | null
  expectedLaunchDate?: string | null
  onUnlock: () => void
}

/**
 * Full-page password entry for protected content.
 */
export default function PasswordGatePage({
  scope,
  ecosystemId,
  message,
  expectedLaunchDate,
  onUnlock,
}: PasswordGatePageProps) {
  const navigate = useNavigate()
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Countdown state
  const [countdown, setCountdown] = useState<{
    days: number
    hours: number
    minutes: number
    seconds: number
  } | null>(null)

  // Calculate countdown if launch date is set
  useEffect(() => {
    if (!expectedLaunchDate) {
      setCountdown(null)
      return
    }

    const targetDate = new Date(expectedLaunchDate)
    if (isNaN(targetDate.getTime())) {
      setCountdown(null)
      return
    }

    const calculateCountdown = () => {
      const now = new Date()
      const diff = targetDate.getTime() - now.getTime()

      if (diff <= 0) {
        setCountdown({ days: 0, hours: 0, minutes: 0, seconds: 0 })
        return
      }

      const days = Math.floor(diff / (1000 * 60 * 60 * 24))
      const hours = Math.floor((diff % (1000 * 60 * 60 * 24)) / (1000 * 60 * 60))
      const minutes = Math.floor((diff % (1000 * 60 * 60)) / (1000 * 60))
      const seconds = Math.floor((diff % (1000 * 60)) / 1000)

      setCountdown({ days, hours, minutes, seconds })
    }

    calculateCountdown()
    const interval = setInterval(calculateCountdown, 1000)

    return () => clearInterval(interval)
  }, [expectedLaunchDate])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!password.trim()) {
      setError('Please enter a password')
      return
    }

    setLoading(true)
    setError(null)

    try {
      const response = await api.post('/api/password-gate/verify', {
        password,
        scope,
        ecosystem_id: ecosystemId,
      })

      if (response.data.success) {
        onUnlock()
      } else {
        setError(response.data.error || 'Invalid password')
      }
    } catch (err: any) {
      const errorMessage = err.response?.data?.detail || err.response?.data?.error || 'Invalid password'
      setError(errorMessage)
    } finally {
      setLoading(false)
    }
  }

  const displayMessage = message || 'This content is password protected.'

  return (
    <Box
      sx={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: `
          radial-gradient(circle at top center, color-mix(in srgb, var(--game-primary) 20%, transparent) 0%, transparent 42%),
          radial-gradient(circle at 80% 70%, color-mix(in srgb, var(--game-secondary) 14%, transparent) 0%, transparent 38%),
          linear-gradient(135deg, var(--game-surface-dark) 0%, color-mix(in srgb, var(--game-surface-dark) 60%, var(--game-primary)) 100%)
        `,
        p: 2,
      }}
    >
      <Fade in timeout={500}>
        <Paper
          elevation={24}
          sx={{
            maxWidth: 440,
            width: '100%',
            p: 4,
            borderRadius: 'var(--game-radius-lg)',
            textAlign: 'center',
            background: 'var(--game-surface-medium)',
            backgroundImage: 'none',
            color: 'var(--game-text-primary)',
            border: '1px solid var(--game-border-medium)',
            backdropFilter: 'blur(var(--game-blur-medium))',
          }}
        >
          {/* Logo/Icon */}
          <Box
            sx={{
              width: 80,
              height: 80,
              borderRadius: '50%',
              background: 'linear-gradient(135deg, var(--game-primary), var(--game-secondary))',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              mx: 'auto',
              mb: 3,
              boxShadow: '0 4px 20px var(--game-primary-glow)',
            }}
          >
            <LockIcon sx={{ fontSize: 40, color: 'white' }} />
          </Box>

          {/* Title */}
          <Typography
            variant="h4"
            component="h1"
            sx={{
              fontWeight: 700,
              mb: 2,
              background: 'linear-gradient(135deg, var(--game-primary), var(--game-secondary))',
              backgroundClip: 'text',
              WebkitBackgroundClip: 'text',
              color: 'transparent',
            }}
          >
            {scope === 'site' ? 'Coming Soon' : 'Protected Content'}
          </Typography>

          {/* Message */}
          <Typography
            variant="body1"
            color="text.secondary"
            sx={{ mb: 3, lineHeight: 1.6 }}
          >
            {displayMessage}
          </Typography>

          {/* Countdown Timer */}
          {countdown && (
            <Box sx={{ mb: 4 }}>
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  gap: 0.5,
                  color: 'text.secondary',
                  mb: 2,
                }}
              >
                <ScheduleIcon fontSize="small" />
                <Typography variant="body2">Expected Launch</Typography>
              </Box>
              <Box
                sx={{
                  display: 'flex',
                  justifyContent: 'center',
                  gap: 2,
                }}
              >
                {[
                  { value: countdown.days, label: 'Days' },
                  { value: countdown.hours, label: 'Hours' },
                  { value: countdown.minutes, label: 'Mins' },
                  { value: countdown.seconds, label: 'Secs' },
                ].map(({ value, label }) => (
                  <Box key={label} sx={{ textAlign: 'center' }}>
                    <Box
                      sx={{
                        width: 56,
                        height: 56,
                        borderRadius: 'var(--game-radius-sm)',
                        background: 'var(--game-surface-light)',
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'center',
                        mb: 0.5,
                      }}
                    >
                      <Typography
                        variant="h5"
                        sx={{
                          fontWeight: 700,
                          fontFamily: 'monospace',
                          color: 'var(--game-primary)',
                        }}
                      >
                        {String(value).padStart(2, '0')}
                      </Typography>
                    </Box>
                    <Typography variant="caption" color="text.secondary">
                      {label}
                    </Typography>
                  </Box>
                ))}
              </Box>
            </Box>
          )}

          {/* Password Form */}
          <Box component="form" onSubmit={handleSubmit}>
            {error && (
              <Alert severity="error" sx={{ mb: 2, textAlign: 'left' }}>
                {error}
              </Alert>
            )}

            <TextField
              fullWidth
              type="password"
              label="Password"
              variant="outlined"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              disabled={loading}
              autoFocus
              sx={{ mb: 2 }}
              InputProps={{
                sx: { borderRadius: 2 },
              }}
            />

            <Button
              fullWidth
              type="submit"
              variant="contained"
              size="large"
              disabled={loading}
              sx={{
                borderRadius: 'var(--game-radius-sm)',
                py: 1.5,
                fontWeight: 600,
                boxShadow: '0 4px 14px var(--game-primary-glow)',
                '&:hover': {
                  boxShadow: '0 6px 20px var(--game-primary-glow)',
                  filter: 'brightness(1.1)',
                },
              }}
            >
              {loading ? (
                <CircularProgress size={24} color="inherit" />
              ) : (
                'Enter'
              )}
            </Button>
          </Box>

          {/* Login Link */}
          <Box sx={{ mt: 3 }}>
            <Typography variant="body2" color="text.secondary">
              Already have an account?{' '}
              <Link
                component="button"
                variant="body2"
                onClick={() => navigate('/login')}
                sx={{ fontWeight: 600, cursor: 'pointer' }}
              >
                Log in
              </Link>
            </Typography>
          </Box>
        </Paper>
      </Fade>
    </Box>
  )
}
