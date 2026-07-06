import React, { useState } from 'react'
import { CircularProgress, Typography } from '@mui/material'
import axios from 'axios'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AuthPageLayout } from '../components/auth'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton, GameTextField } from '../components/game'
import { navigateWithIntent } from '../utils/navigationLoading'


const AcceptInvitePage: React.FC = () => {
  const { slug } = useParams<{ slug: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { name: ecosystemName } = useEcosystem();

  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const token = searchParams.get('token') || '';
  const email = searchParams.get('email') || '';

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
      await axios.post(`/api/ecosystem/${slug}/accept-invite`, {
        token,
        email,
        password,
      });
      // Redirect to success page
      navigate(`/ecosystem/${slug}/onboarding-success?type=invite&email=${encodeURIComponent(email)}`);
    } catch (err: any) {
      const errorDetail = err.response?.data?.detail || 'Failed to accept invite.';
      let reason = 'unknown';

      // Map backend errors to specific reasons
      if (errorDetail.includes('expired')) reason = 'expired';
      else if (errorDetail.includes('invalid') || errorDetail.includes('used')) reason = 'invalid';
      else if (errorDetail.includes('not found')) reason = 'not_found';

      // Redirect to error page
      navigate(`/ecosystem/${slug}/onboarding-error?type=invite&reason=${reason}&email=${encodeURIComponent(email)}`);
    } finally {
      setLoading(false);
    }
  };

  if (!token || !email) {
    return (
      <AuthPageLayout title="Invalid Invitation">
        <GameAlert severity="error" sx={{ mb: 3 }}>
          This invitation link is invalid or missing required information.
        </GameAlert>
        <GameButton
          variant="primary"
          size="lg"
          fullWidth
          onClick={() => navigateWithIntent(navigate, `/ecosystem/${slug}/login`)}
        >
          Go to Sign In
        </GameButton>
      </AuthPageLayout>
    );
  }

  return (
    <AuthPageLayout title="Accept Your Invite">
      <Typography
        sx={{
          mb: 3,
          color: 'var(--game-text-secondary)',
          fontFamily: 'var(--game-font-body)',
          fontSize: '0.9rem',
        }}
      >
        You are joining <strong style={{ color: 'var(--game-primary)' }}>{ecosystemName}</strong> as{' '}
        <strong style={{ color: 'var(--game-text-primary)' }}>{email}</strong>.
      </Typography>

      {error && (
        <GameAlert severity="error" dismissible onClose={() => setError(null)} sx={{ mb: 2 }}>
          {error}
        </GameAlert>
      )}

      <form onSubmit={handleSubmit}>
        <GameTextField
          label="Password"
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
          {loading ? <CircularProgress size={24} sx={{ color: 'inherit' }} /> : 'Set Password & Join'}
        </GameButton>
      </form>
    </AuthPageLayout>
  );
};

export default AcceptInvitePage;
