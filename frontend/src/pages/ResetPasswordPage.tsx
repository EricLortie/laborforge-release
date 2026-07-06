import React, { useState } from 'react'
import { Box, CircularProgress, Link, Typography } from '@mui/material'
import axios from 'axios'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AuthPageLayout } from '../components/auth'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton, GameTextField } from '../components/game'


const ResetPasswordPage: React.FC = () => {
  const { slug } = useParams<{ slug: string }>();
  const { id: ecosystemId } = useEcosystem();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const token = searchParams.get('token') || '';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!password || password.length < 8) {
      setError('Password must be at least 8 characters.');
      return;
    }
    if (password !== confirm) {
      setError('Passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      await axios.post('/api/auth/reset-password', {
        token, password },
        { headers: { 'X-Ecosystem-ID': ecosystemId } }
      );
      // Redirect to success page
      navigate(`/ecosystem/${slug}/onboarding-success?type=reset`);
    } catch (err: any) {
      const errorDetail = err.response?.data?.detail || 'Failed to reset password.';
      let reason = 'unknown';

      // Map backend errors to specific reasons
      if (errorDetail.includes('invalid') || errorDetail.includes('token')) reason = 'invalid_token';
      else if (errorDetail.includes('expired')) reason = 'expired_token';

      // Redirect to error page
      navigate(`/ecosystem/${slug}/onboarding-error?type=reset&reason=${reason}`);
    } finally {
      setLoading(false);
    }
  };

  if (!token) {
    return (
      <AuthPageLayout title="Invalid Link">
        <GameAlert severity="error" sx={{ mb: 3 }}>
          This password reset link is invalid or missing the required token.
        </GameAlert>
        <GameButton
          variant="primary"
          size="lg"
          fullWidth
          onClick={() => navigate(`/ecosystem/${slug}/forgot-password`)}
        >
          Request New Reset Link
        </GameButton>
      </AuthPageLayout>
    );
  }

  return (
    <AuthPageLayout title="Reset Password">
      <Typography
        sx={{
          mb: 3,
          color: 'var(--game-text-secondary)',
          fontFamily: 'var(--game-font-body)',
          fontSize: '0.9rem',
        }}
      >
        Enter your new password below.
      </Typography>

      {error && (
        <GameAlert severity="error" dismissible onClose={() => setError(null)} sx={{ mb: 2 }}>
          {error}
        </GameAlert>
      )}

      <form onSubmit={handleSubmit}>
        <GameTextField
          label="New Password"
          type="password"
          value={password}
          onChange={e => setPassword(e.target.value)}
          fullWidth
          required
          autoFocus
          gameSize="md"
          helperText="At least 8 characters"
          sx={{ mb: 2 }}
        />

        <GameTextField
          label="Confirm Password"
          type="password"
          value={confirm}
          onChange={e => setConfirm(e.target.value)}
          fullWidth
          required
          gameSize="md"
          sx={{ mb: 3 }}
        />

        <GameButton
          type="submit"
          variant="primary"
          size="lg"
          fullWidth
          disabled={loading}
          glow
          glowColor="var(--game-primary)"
        >
          {loading ? <CircularProgress size={24} sx={{ color: 'inherit' }} /> : 'Reset Password'}
        </GameButton>
      </form>

      <Box sx={{ mt: 3, textAlign: 'center' }}>
        <Link
          href={`/ecosystem/${slug}/login`}
          sx={{
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-body)',
            fontSize: '0.875rem',
            textDecoration: 'none',
            transition: 'color 0.2s ease',
            '&:hover': {
              color: 'var(--game-primary)',
            },
          }}
        >
          Back to Sign In
        </Link>
      </Box>
    </AuthPageLayout>
  );
};

export default ResetPasswordPage;
