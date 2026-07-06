import React, { useState } from 'react'
import { Box, CircularProgress, Link, Typography } from '@mui/material'
import axios from 'axios'
import { useNavigate, useParams } from 'react-router-dom'
import { AuthPageLayout } from '../components/auth'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton, GameTextField } from '../components/game'


const ForgotPasswordPage: React.FC = () => {
  const { slug } = useParams<{ slug: string }>();
  const { id: ecosystemId, name: ecosystemName } = useEcosystem();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await axios.post('/api/auth/forgot-password', {
        email },
        { headers: { 'X-Ecosystem-ID': ecosystemId } }
      );
      // Redirect to success page
      navigate(`/ecosystem/${slug}/onboarding-success?type=forgot-password&email=${encodeURIComponent(email)}`);
    } catch (err: any) {
      // For forgot password, we don't want to show errors to prevent email enumeration
      // Just redirect to success page anyway
      navigate(`/ecosystem/${slug}/onboarding-success?type=forgot-password&email=${encodeURIComponent(email)}`);
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthPageLayout title="Forgot Password">
      <Typography
        sx={{
          mb: 3,
          color: 'var(--game-text-secondary)',
          fontFamily: 'var(--game-font-body)',
          fontSize: '0.9rem',
        }}
      >
        Enter your email to receive a password reset link for <strong style={{ color: 'var(--game-primary)' }}>{ecosystemName}</strong>.
      </Typography>

      {error && (
        <GameAlert severity="error" dismissible onClose={() => setError(null)} sx={{ mb: 2 }}>
          {error}
        </GameAlert>
      )}

      <form onSubmit={handleSubmit}>
        <GameTextField
          label="Email"
          type="email"
          value={email}
          onChange={e => setEmail(e.target.value)}
          fullWidth
          required
          autoFocus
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
          {loading ? <CircularProgress size={24} sx={{ color: 'inherit' }} /> : 'Send Reset Link'}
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

export default ForgotPasswordPage;
