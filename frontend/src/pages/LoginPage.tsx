import React, { useEffect, useState } from 'react'
import SecurityIcon from '@mui/icons-material/Security'
import {
  Box,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Link,
  Stack,
  TextField,
  Typography
} from '@mui/material'
import axios from 'axios'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import type { ParticipationState } from '../api/accessPolicy'
import SSOButtons from '../components/auth/SSOButtons'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton, GameDialog, GamePanel, GameSelect, GameTextField } from '../components/game'
import { useSession } from '../components/SessionManager'
import { useToast } from '../components/ToastContext'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { startLocalSuperadminSession } from '../utils/localAuth'


export default function LoginPage() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [localBypassEnabled, setLocalBypassEnabled] = useState(false);
  const [localBypassReason, setLocalBypassReason] = useState<string | null>(null);
  const [localOptionsLoading, setLocalOptionsLoading] = useState(false);
  const [localEcosystems, setLocalEcosystems] = useState<Array<{ id: number; slug: string; name: string }>>([]);
  const [localRoles, setLocalRoles] = useState<string[]>(['member']);
  const [selectedEcosystemId, setSelectedEcosystemId] = useState<number | ''>('');
  const [selectedRole, setSelectedRole] = useState<string>('member');
  const [participationState, setParticipationState] = useState<ParticipationState | null>(null);

  // Magic-link state
  const [magicLoading, setMagicLoading] = useState(false);
  const [magicSent, setMagicSent] = useState(false);

  // MFA state
  const [showMfaDialog, setShowMfaDialog] = useState(false);
  const [mfaSessionToken, setMfaSessionToken] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState('');
  const [mfaError, setMfaError] = useState<string | null>(null);
  const [mfaLoading, setMfaLoading] = useState(false);

  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { slug } = useParams<{ slug: string }>();
  const { loginCookie, loginCookieMfa, isAuthenticated, isLoading: sessionLoading, refreshSession } = useSession();
  const { showToast } = useToast();
  const { id: ecosystemId } = useEcosystem();

  usePublicPageSeo({
    title: 'Sign In',
    description: 'Sign in to LaborForge — choose an ecosystem to enter your workspace.',
  });

  const getSafeReturnUrl = (): string | null => {
    const raw = (searchParams.get('returnUrl') || '').trim();
    if (!raw) return null;
    let decoded = raw;
    try {
      decoded = decodeURIComponent(raw);
    } catch {
      // ignore
    }
    // Only allow same-app relative paths
    if (!decoded.startsWith('/')) return null;
    // Never redirect to any login screen (platform or ecosystem)
    if (decoded === '/login') return null;
    if (decoded.includes('/login')) return null;
    return decoded;
  };

  const resolvePostLoginDestination = async (): Promise<string> => {
    const safeReturnUrl = getSafeReturnUrl();
    if (safeReturnUrl) return safeReturnUrl;

    // Decide ecosystem based on actual memberships
    try {
      const resp = await api.get('/api/ecosystems');
      const raw = resp.data?.results || resp.data || [];
      const list = Array.isArray(raw) ? raw : [];

      const desired = (slug || '').trim();
      if (desired && list.some((e: any) => e?.slug === desired)) {
        return `/ecosystem/${desired}/dashboard`;
      }
      if (list.length > 0 && list[0]?.slug) {
        return `/ecosystem/${list[0].slug}/dashboard`;
      }
      // Logged in, but no memberships yet
      return '/my/ecosystems';
    } catch {
      // If membership fetch fails, fall back to a safe, non-ecosystem route
      return '/my/ecosystems';
    }
  };

  useEffect(() => {
    const loadLocalBypass = async () => {
      // Only relevant for local dev navigation
      const isDev = import.meta.env.DEV;
      const host = window.location.hostname.toLowerCase();
      const isLocalHost = host === 'laborforge.localhost' || host === 'localhost' || host === '127.0.0.1';
      if (!isDev || !isLocalHost) return;

      try {
        const status = await axios.get('/api/auth/local/status');
        const enabled = !!status.data?.enabled;
        setLocalBypassEnabled(enabled);
        setLocalBypassReason(typeof status.data?.reason === 'string' ? status.data.reason : null);

        if (enabled) {
          setLocalBypassEnabled(true);
          setLocalOptionsLoading(true);
          const options = await axios.get('/api/auth/local/options');
          const ecosystems = options.data?.ecosystems || [];
          const roles = Array.isArray(options.data?.roles) && options.data.roles.length > 0
            ? options.data.roles
            : ['member'];
          setLocalEcosystems(ecosystems);
          setLocalRoles(roles);
          setSelectedRole((prev) => (roles.includes(prev) ? prev : roles[0]));

          // Default selection: admin ecosystem if present, else first
          const adminEco = ecosystems.find((e: any) => e.slug === 'admin');
          const defaultEcoId = adminEco?.id ?? ecosystems[0]?.id;
          if (defaultEcoId) setSelectedEcosystemId(defaultEcoId);
        }
      } catch {
        // If the endpoint doesn't exist or fails, ignore quietly.
      } finally {
        setLocalOptionsLoading(false);
      }
    };

    loadLocalBypass();
  }, []);

  useEffect(() => {
    let cancelled = false;
    const loadParticipationState = async () => {
      if (!slug) return;
      try {
        const response = await api.get(`/api/public/ecosystems/${slug}`);
        if (!cancelled) {
          setParticipationState(response.data?.participation_state ?? null);
        }
      } catch {
        if (!cancelled) {
          setParticipationState(null);
        }
      }
    };

    loadParticipationState();
    return () => {
      cancelled = true;
    };
  }, [slug]);

  // Redirect if already authenticated
  useEffect(() => {
    if (sessionLoading || !isAuthenticated) return;
    (async () => {
      const dest = await resolvePostLoginDestination();
      navigate(dest, { replace: true });
    })();
  }, [isAuthenticated, navigate, searchParams, sessionLoading, slug]);

  const handleLocalStartSuperadmin = async () => {
    setLoading(true);
    setError(null);
    try {
      await startLocalSuperadminSession();
      await refreshSession();
      try {
        await api.get('/api/auth/me');
      } catch {
        setError('Local session started but was not established in this browser. Check cookie settings and try again.');
        return;
      }
      showToast('Local session started (superadmin)', 'success');
      const dest = await resolvePostLoginDestination();
      navigate(dest, { replace: true });
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to start local superadmin session');
    } finally {
      setLoading(false);
    }
  };

  const handleLocalCreateUser = async () => {
    setLoading(true);
    setError(null);
    try {
      if (!selectedEcosystemId) {
        setError('Select an ecosystem for the local test account');
        return;
      }
      await axios.post('/api/auth/local/start', {
        mode: 'new_user',
        ecosystem_id: selectedEcosystemId,
        role: selectedRole
      });
      await refreshSession();
      try {
        await api.get('/api/auth/me');
      } catch {
        setError('Local session started but was not established in this browser. Check cookie settings and try again.');
        return;
      }
      showToast('Local test account session started', 'success');
      const dest = await resolvePostLoginDestination();
      navigate(dest, { replace: true });
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to start local test session');
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);

    try {
      // Browser UI uses cookie sessions (HttpOnly) by default.
      const result = await loginCookie(email, password);

      if (result.mfaRequired && result.mfaSessionToken) {
        // MFA is required - show the MFA dialog
        setMfaSessionToken(result.mfaSessionToken);
        setShowMfaDialog(true);
        setLoading(false);
        return;
      }

      if (result.success) {
        // Confirm the session actually exists before redirecting
        try {
          await api.get('/api/auth/me');
        } catch {
          setError('Login succeeded but session was not established. Check cookie settings and try again.');
          return;
        }

        showToast('Login successful!', 'success');
        const dest = await resolvePostLoginDestination();
        navigate(dest, { replace: true });
      } else {
        setError(result.error || 'Invalid email or password');
      }
    } catch (err: any) {
      if (err.response?.data?.detail) {
        const detail = err.response.data.detail;
        if (typeof detail === 'string') {
          setError(detail);
        } else if (detail.includes('not_member')) {
          setError('You are not a member of this ecosystem. Please contact your administrator.');
        } else {
          setError('Invalid email or password');
        }
      } else {
        setError('Login failed. Please try again.');
      }
    } finally {
      setLoading(false);
    }
  };

  const handleMagicLinkRequest = async () => {
    if (!email) {
      setError('Enter your email above, then request a sign-in link.');
      return;
    }
    setMagicLoading(true);
    setError(null);
    try {
      await api.post('/api/auth/magic-link/request', { email });
      setMagicSent(true);
    } catch (err: any) {
      // 429 from the rate limiter is the only expected failure; the endpoint
      // is enumeration-safe and returns 200 for unknown accounts.
      if (err?.response?.status === 429) {
        setError('Too many requests. Wait a minute and try again.');
      } else {
        setError('Could not send the sign-in link. Please try again.');
      }
    } finally {
      setMagicLoading(false);
    }
  };

  const handleMfaVerify = async () => {
    if (!mfaSessionToken || mfaCode.length < 6) {
      setMfaError('Please enter a valid code');
      return;
    }

    setMfaLoading(true);
    setMfaError(null);

    try {
      const result = await loginCookieMfa(mfaSessionToken, mfaCode);

      if (result.success) {
        // Confirm the session actually exists
        try {
          await api.get('/api/auth/me');
        } catch {
          setMfaError('Login succeeded but session was not established.');
          return;
        }

        setShowMfaDialog(false);
        showToast('Login successful!', 'success');
        const dest = await resolvePostLoginDestination();
        navigate(dest, { replace: true });
      } else {
        setMfaError(result.error || 'Invalid verification code');
      }
    } catch (err: any) {
      setMfaError('Verification failed. Please try again.');
    } finally {
      setMfaLoading(false);
    }
  };

  const handleMfaCancel = () => {
    setShowMfaDialog(false);
    setMfaSessionToken(null);
    setMfaCode('');
    setMfaError(null);
  };

  // Build ecosystem options for GameSelect
  const ecosystemOptions = localEcosystems.map((e) => ({
    value: String(e.id),
    label: `${e.name} (${e.slug})`,
  }));

  // Build role options for GameSelect
  const roleOptions = localRoles.map((r) => ({
    value: r,
    label: r.charAt(0).toUpperCase() + r.slice(1),
  }));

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
      <GamePanel
        variant="elevated"
        title="Sign In"
        glowColor="var(--game-primary)"
        sx={{ maxWidth: 420, width: '100%' }}
      >
        {(sessionLoading || isAuthenticated) && (
          <Box sx={{ py: 2, textAlign: 'center' }}>
            <CircularProgress size={28} sx={{ color: 'var(--game-primary)' }} />
            <Typography
              variant="body2"
              sx={{
                mt: 1,
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-body)',
              }}
            >
              Redirecting...
            </Typography>
          </Box>
        )}

        {error && (
          <GameAlert severity="error" dismissible onClose={() => setError(null)} sx={{ mb: 2 }}>
            {error}
          </GameAlert>
        )}

        {/* If already authenticated (or still loading), do not show the login form */}
        {!(sessionLoading || isAuthenticated) && (
          <>
            {!localBypassEnabled && import.meta.env.DEV && (
              <GameAlert severity="info" sx={{ mb: 2 }}>
                Local dev auth bypass is available but disabled{localBypassReason ? `: ${localBypassReason}` : '.'}
                {' '}
                To enable, create the marker file `config/local_auth_bypass.flag` in the repo (dev only).
              </GameAlert>
            )}

            {localBypassEnabled && (
              <>
                <GameAlert severity="info" sx={{ mb: 2 }}>
                  Local auth bypass is enabled. Start a local dev session to test RBAC (no password required).
                </GameAlert>

                <Stack spacing={1.5} sx={{ mb: 2 }}>
                  <GameButton
                    variant="primary"
                    size="lg"
                    fullWidth
                    onClick={handleLocalStartSuperadmin}
                    disabled={loading}
                  >
                    Continue as Superadmin (User 1)
                  </GameButton>

                  <Divider sx={{ borderColor: 'var(--game-border-medium)' }} />

                  <Typography
                    variant="subtitle2"
                    sx={{
                      fontFamily: 'var(--game-font-heading)',
                      color: 'var(--game-text-secondary)',
                      textTransform: 'uppercase',
                      letterSpacing: '0.05em',
                      fontSize: '0.75rem',
                    }}
                  >
                    Create local test account (per browser session)
                  </Typography>

                  <GameSelect
                    label="Ecosystem"
                    value={selectedEcosystemId ? String(selectedEcosystemId) : ''}
                    options={ecosystemOptions}
                    onChange={(val) => setSelectedEcosystemId(Number(val))}
                    disabled={loading || localOptionsLoading}
                    gameSize="md"
                  />

                  <GameSelect
                    label="Role"
                    value={selectedRole}
                    options={roleOptions}
                    onChange={(val) => setSelectedRole(String(val))}
                    disabled={loading || localOptionsLoading}
                    gameSize="md"
                  />

                  <GameButton
                    variant="secondary"
                    size="lg"
                    fullWidth
                    onClick={handleLocalCreateUser}
                    disabled={loading || localOptionsLoading}
                  >
                    Start Local Test Session
                  </GameButton>
                </Stack>

                <Divider sx={{ my: 2, borderColor: 'var(--game-border-medium)' }} />
              </>
            )}

            {/* SSO Buttons */}
            <SSOButtons
              ecosystemId={ecosystemId || undefined}
              showDivider={false}
            />

            <form onSubmit={handleSubmit}>
              <GameTextField
                fullWidth
                name="email"
                label="Email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                disabled={loading}
                autoComplete="email"
                gameSize="md"
                sx={{ mb: 2 }}
              />

              <GameTextField
                fullWidth
                name="password"
                label="Password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                disabled={loading}
                autoComplete="current-password"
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
                {loading ? <CircularProgress size={24} sx={{ color: 'inherit' }} /> : 'Sign In'}
              </GameButton>
            </form>

            {magicSent ? (
              <GameAlert severity="success" sx={{ mt: 2 }}>
                If an account exists for that address, a sign-in link is on its
                way. It expires in 15 minutes.
              </GameAlert>
            ) : (
              <GameButton
                variant="secondary"
                size="md"
                fullWidth
                onClick={handleMagicLinkRequest}
                disabled={magicLoading || loading}
                sx={{ mt: 2 }}
              >
                {magicLoading ? (
                  <CircularProgress size={20} sx={{ color: 'inherit' }} />
                ) : (
                  'Email me a sign-in link'
                )}
              </GameButton>
            )}

            <Box sx={{ mt: 3, textAlign: 'center' }}>
              <Link
                href={`/ecosystem/${slug}/forgot-password`}
                sx={{
                  display: 'block',
                  mb: 1,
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
                Forgot your password?
              </Link>

              {participationState?.state === 'join' && (
                <Link
                  href={`/ecosystem/${slug}/register`}
                  sx={{
                    color: 'var(--game-primary)',
                    fontFamily: 'var(--game-font-body)',
                    fontSize: '0.875rem',
                    textDecoration: 'none',
                    transition: 'opacity 0.2s ease',
                    '&:hover': {
                      opacity: 0.8,
                    },
                  }}
                >
                  Don&apos;t have an account? Sign up
                </Link>
              )}
            </Box>
          </>
        )}
      </GamePanel>

      {/* MFA Verification Dialog - keeping MUI Dialog for now as it's a modal */}
      <GameDialog compat
        open={showMfaDialog}
        onClose={handleMfaCancel}
        maxWidth="xs"
        fullWidth
        PaperProps={{
          sx: {
            bgcolor: 'var(--game-surface-dark)',
            border: '1px solid var(--game-border-medium)',
            borderRadius: '16px',
            backgroundImage: 'none',
          }
        }}
      >
        <DialogTitle sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          fontFamily: 'var(--game-font-heading)',
          color: 'var(--game-text-primary)',
          borderBottom: '1px solid var(--game-border-subtle)',
        }}>
          <SecurityIcon sx={{ color: 'var(--game-primary)' }} />
          Two-Factor Authentication
        </DialogTitle>
        <DialogContent sx={{ pt: 2 }}>
          <Typography
            variant="body2"
            sx={{
              mb: 2,
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
            }}
          >
            Enter the 6-digit code from your authenticator app, or use a backup code.
          </Typography>

          {mfaError && (
            <GameAlert severity="error" sx={{ mb: 2 }}>
              {mfaError}
            </GameAlert>
          )}

          <TextField
            value={mfaCode}
            onChange={(e) => setMfaCode(e.target.value.replace(/\D/g, '').slice(0, 8))}
            placeholder="000000"
            fullWidth
            autoFocus
            inputProps={{
              maxLength: 8,
              style: {
                textAlign: 'center',
                letterSpacing: '0.3em',
                fontSize: '1.5em',
                fontFamily: 'var(--game-font-display)',
              }
            }}
            sx={{
              '& .MuiOutlinedInput-root': {
                bgcolor: 'var(--game-surface-medium)',
                '& fieldset': {
                  borderColor: 'var(--game-border-medium)',
                },
                '&:hover fieldset': {
                  borderColor: 'var(--game-primary)',
                },
                '&.Mui-focused fieldset': {
                  borderColor: 'var(--game-primary)',
                  boxShadow: '0 0 12px var(--game-primary-glow)',
                },
              },
              '& input': {
                color: 'var(--game-text-primary)',
              },
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && mfaCode.length >= 6) {
                handleMfaVerify();
              }
            }}
          />

          <Typography
            variant="caption"
            sx={{
              mt: 1,
              display: 'block',
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-body)',
            }}
          >
            Backup codes can be used if you don't have access to your authenticator.
          </Typography>
        </DialogContent>
        <DialogActions sx={{
          p: 2,
          pt: 0,
          gap: 1,
        }}>
          <GameButton variant="ghost" onClick={handleMfaCancel} disabled={mfaLoading}>
            Cancel
          </GameButton>
          <GameButton
            variant="primary"
            onClick={handleMfaVerify}
            disabled={mfaCode.length < 6 || mfaLoading}
          >
            {mfaLoading ? <CircularProgress size={20} sx={{ color: 'inherit' }} /> : 'Verify'}
          </GameButton>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}
