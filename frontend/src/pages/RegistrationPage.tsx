import React, { useEffect, useState } from 'react'
import { Box, CircularProgress, Divider, Link, Typography } from '@mui/material'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { AuthPageLayout, SSOButtons } from '../components/auth'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton, GameTextField } from '../components/game'
import type { ParticipationState } from '../api/accessPolicy'

const RegistrationPage: React.FC = () => {
  const { slug } = useParams<{ slug: string }>();
  const { id: ecosystemId, name: ecosystemName } = useEcosystem();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [participationState, setParticipationState] = useState<ParticipationState | null>(null);
  const [policyLoading, setPolicyLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    const loadPolicy = async () => {
      if (!slug) {
        setPolicyLoading(false);
        return;
      }

      try {
        const response = await api.get(`/api/public/ecosystems/${slug}`);
        if (!cancelled) {
          setParticipationState(response.data?.participation_state ?? null);
        }
      } catch {
        if (!cancelled) {
          setParticipationState(null);
        }
      } finally {
        if (!cancelled) {
          setPolicyLoading(false);
        }
      }
    };

    loadPolicy();
    return () => {
      cancelled = true;
    };
  }, [slug]);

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
      await api.post('/api/auth/register', {
        email, password, ecosystem_slug: slug },
        { headers: { 'X-Ecosystem-ID': ecosystemId } }
      );
      // Redirect to success page
      navigate(`/ecosystem/${slug}/onboarding-success?type=register&email=${encodeURIComponent(email)}`);
    } catch (err: any) {
      const errorDetail = err.response?.data?.detail || 'Registration failed.';
      let reason = 'unknown';

      // Map backend errors to specific reasons
      if (errorDetail.includes('already exists') || errorDetail.includes('email')) reason = 'email_in_use';
      else if (errorDetail.includes('invalid') || errorDetail.includes('email')) reason = 'invalid_email';
      else if (errorDetail.includes('password') || errorDetail.includes('weak')) reason = 'weak_password';

      // Redirect to error page
      navigate(`/ecosystem/${slug}/onboarding-error?type=register&reason=${reason}&email=${encodeURIComponent(email)}`);
    } finally {
      setLoading(false);
    }
  };

  if (policyLoading) {
    return (
      <AuthPageLayout title={`Register for ${ecosystemName}`}>
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <CircularProgress />
        </Box>
      </AuthPageLayout>
    );
  }

  if (participationState?.state !== 'join') {
    return (
      <AuthPageLayout title="Registration unavailable">
        <GameAlert severity="info" sx={{ mb: 2 }}>
          {participationState?.state === 'request_access'
            ? 'Sign in to request access to this ecosystem.'
            : 'Registration is by invitation only.'}
        </GameAlert>
        <Typography
          sx={{
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-body)',
            fontSize: '0.9rem',
            mb: 3,
          }}
        >
          {participationState?.state === 'request_access'
            ? <>Use your account to request access to <strong style={{ color: 'var(--game-primary)' }}>{ecosystemName}</strong>.</>
            : <>Please use your invite link to join <strong style={{ color: 'var(--game-primary)' }}>{ecosystemName}</strong>.</>}
        </Typography>
        <GameButton
          variant="secondary"
          size="lg"
          fullWidth
          onClick={() => navigate(`/ecosystem/${slug}/login${searchParams.toString() ? `?${searchParams.toString()}` : ''}`)}
        >
          {participationState?.state === 'request_access' ? 'Sign In' : 'Back to Sign In'}
        </GameButton>
      </AuthPageLayout>
    );
  }

  return (
    <AuthPageLayout title={`Register for ${ecosystemName}`}>
      {/* SSO Buttons */}
      <SSOButtons
        ecosystemId={ecosystemId || undefined}
        showDivider={false}
      />

      <Divider sx={{ my: 2, borderColor: 'var(--game-border-medium)' }} />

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
          sx={{ mb: 2 }}
        />

        <GameTextField
          label="Password"
          type="password"
          value={password}
          onChange={e => setPassword(e.target.value)}
          fullWidth
          required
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
          {loading ? <CircularProgress size={24} sx={{ color: 'inherit' }} /> : 'Register'}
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
          Already have an account? Sign in
        </Link>
      </Box>
    </AuthPageLayout>
  );
};

export default RegistrationPage;
