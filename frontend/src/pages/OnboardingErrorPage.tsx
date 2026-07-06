import React from 'react'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import WarningIcon from '@mui/icons-material/Warning'
import { Box, Stack, Typography } from '@mui/material'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AuthPageLayout } from '../components/auth'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton } from '../components/game'


interface ErrorConfig {
  title: string;
  message: string;
  primaryButtonText: string;
  primaryAction: () => void;
  secondaryButtonText?: string;
  secondaryAction?: () => void;
  severity: 'error' | 'warning';
  showContactSupport?: boolean;
}

export default function OnboardingErrorPage() {
  const [params] = useSearchParams();
  const { slug } = useParams<{ slug: string }>();
  const navigate = useNavigate();
  const { name: ecosystemName } = useEcosystem();

  const type = params.get('type');
  const reason = params.get('reason');
  const email = params.get('email');

  const getErrorConfig = (): ErrorConfig => {
    const baseConfig: ErrorConfig = {
      title: 'Something went wrong',
      message: 'An unexpected error occurred. Please try again.',
      primaryButtonText: 'Go Back',
      primaryAction: () => navigate(-1),
      severity: 'error'
    };

    switch (type) {
      case 'invite':
        switch (reason) {
          case 'expired':
            return {
              title: 'Invite Expired',
              message: 'This invitation has expired. Please contact your ecosystem administrator to request a new invitation.',
              primaryButtonText: 'Back to Login',
              primaryAction: () => navigate(`/ecosystem/${slug}/login`),
              secondaryButtonText: 'Contact Support',
              secondaryAction: () => window.open('mailto:support@laborforge.local', '_blank'),
              severity: 'warning',
              showContactSupport: true
            };

          case 'invalid':
            return {
              title: 'Invalid Invitation',
              message: 'This invitation link is invalid or has already been used. Please contact your ecosystem administrator for a new invitation.',
              primaryButtonText: 'Back to Login',
              primaryAction: () => navigate(`/ecosystem/${slug}/login`),
              secondaryButtonText: 'Contact Support',
              secondaryAction: () => window.open('mailto:support@laborforge.local', '_blank'),
              severity: 'error',
              showContactSupport: true
            };

          case 'not_found':
            return {
              title: 'Invitation Not Found',
              message: 'This invitation could not be found. It may have been revoked or the ecosystem may no longer exist.',
              primaryButtonText: 'Back to Login',
              primaryAction: () => navigate(`/ecosystem/${slug}/login`),
              severity: 'error'
            };

          default:
            return {
              title: 'Invitation Error',
              message: 'There was an error processing your invitation. Please try again or contact support.',
              primaryButtonText: 'Try Again',
              primaryAction: () => navigate(`/ecosystem/${slug}/accept-invite`),
              secondaryButtonText: 'Contact Support',
              secondaryAction: () => window.open('mailto:support@laborforge.local', '_blank'),
              severity: 'error',
              showContactSupport: true
            };
        }

      case 'register':
        switch (reason) {
          case 'email_in_use':
            return {
              title: 'Email Already Registered',
              message: `An account with the email ${email} already exists. Please log in instead.`,
              primaryButtonText: 'Go to Login',
              primaryAction: () => navigate(`/ecosystem/${slug}/login`),
              severity: 'warning'
            };

          case 'invalid_email':
            return {
              title: 'Invalid Email',
              message: 'Please provide a valid email address.',
              primaryButtonText: 'Try Again',
              primaryAction: () => navigate(`/ecosystem/${slug}/register`),
              severity: 'error'
            };

          case 'weak_password':
            return {
              title: 'Password Too Weak',
              message: 'Your password must be at least 8 characters long and contain a mix of letters, numbers, and symbols.',
              primaryButtonText: 'Try Again',
              primaryAction: () => navigate(`/ecosystem/${slug}/register`),
              severity: 'error'
            };

          default:
            return {
              title: 'Registration Failed',
              message: 'There was an error creating your account. Please try again.',
              primaryButtonText: 'Try Again',
              primaryAction: () => navigate(`/ecosystem/${slug}/register`),
              severity: 'error'
            };
        }

      case 'reset':
        switch (reason) {
          case 'invalid_token':
            return {
              title: 'Invalid Reset Token',
              message: 'This password reset link is invalid or has expired. Please request a new password reset.',
              primaryButtonText: 'Request New Reset',
              primaryAction: () => navigate(`/ecosystem/${slug}/forgot-password`),
              severity: 'warning'
            };

          case 'expired_token':
            return {
              title: 'Reset Token Expired',
              message: 'This password reset link has expired. Please request a new password reset.',
              primaryButtonText: 'Request New Reset',
              primaryAction: () => navigate(`/ecosystem/${slug}/forgot-password`),
              severity: 'warning'
            };

          default:
            return {
              title: 'Password Reset Failed',
              message: 'There was an error resetting your password. Please try again.',
              primaryButtonText: 'Try Again',
              primaryAction: () => navigate(`/ecosystem/${slug}/reset-password`),
              severity: 'error'
            };
        }

      case 'login':
        switch (reason) {
          case 'invalid_credentials':
            return {
              title: 'Invalid Credentials',
              message: 'The email or password you entered is incorrect. Please try again.',
              primaryButtonText: 'Try Again',
              primaryAction: () => navigate(`/ecosystem/${slug}/login`),
              secondaryButtonText: 'Forgot Password?',
              secondaryAction: () => navigate(`/ecosystem/${slug}/forgot-password`),
              severity: 'error'
            };

          case 'not_member':
            return {
              title: 'Not a Member',
              message: `You are not a member of ${ecosystemName}. Please contact your ecosystem administrator for an invitation.`,
              primaryButtonText: 'Contact Admin',
              primaryAction: () => window.open('mailto:admin@laborforge.local', '_blank'),
              severity: 'warning'
            };

          default:
            return {
              title: 'Login Failed',
              message: 'There was an error logging you in. Please try again.',
              primaryButtonText: 'Try Again',
              primaryAction: () => navigate(`/ecosystem/${slug}/login`),
              severity: 'error'
            };
        }

      default:
        return baseConfig;
    }
  };

  const config = getErrorConfig();
  const IconComponent = config.severity === 'error' ? ErrorIcon : WarningIcon;
  const iconColor = config.severity === 'error' ? 'var(--game-danger)' : 'var(--game-warning)';

  return (
    <AuthPageLayout maxWidth={500} usePanel={false}>
      <Box
        sx={{
          textAlign: 'center',
          p: 4,
          bgcolor: 'var(--game-surface-medium)',
          borderRadius: '16px',
          border: `1px solid ${iconColor}40`,
          backdropFilter: 'blur(16px)',
        }}
      >
        <Box sx={{ mb: 3 }}>
          <IconComponent sx={{ fontSize: 64, color: iconColor }} />
        </Box>

        <Typography
          sx={{
            fontFamily: 'var(--game-font-heading)',
            fontSize: '1.75rem',
            fontWeight: 700,
            color: 'var(--game-text-primary)',
            mb: 2,
          }}
        >
          {config.title}
        </Typography>

        <Typography
          sx={{
            fontFamily: 'var(--game-font-body)',
            fontSize: '0.95rem',
            color: 'var(--game-text-secondary)',
            mb: 3,
            lineHeight: 1.6,
          }}
        >
          {config.message}
        </Typography>

        <GameAlert severity={config.severity} sx={{ mb: 3, textAlign: 'left' }}>
          {config.severity === 'warning'
            ? 'This is usually a temporary issue. Please try again or contact support if the problem persists.'
            : 'If this problem continues, please contact support for assistance.'
          }
        </GameAlert>

        <Stack spacing={1.5}>
          <GameButton
            variant="primary"
            size="lg"
            onClick={config.primaryAction}
            fullWidth
          >
            {config.primaryButtonText}
          </GameButton>

          {config.secondaryButtonText && config.secondaryAction && (
            <GameButton
              variant="secondary"
              size="lg"
              onClick={config.secondaryAction}
              fullWidth
            >
              {config.secondaryButtonText}
            </GameButton>
          )}
        </Stack>

        {config.showContactSupport && (
          <Typography
            sx={{
              mt: 3,
              fontFamily: 'var(--game-font-body)',
              fontSize: '0.8rem',
              color: 'var(--game-text-muted)',
            }}
          >
            Need help? Contact support at{' '}
            <Box
              component="a"
              href="mailto:support@laborforge.local"
              sx={{
                color: 'var(--game-primary)',
                textDecoration: 'none',
                '&:hover': { textDecoration: 'underline' },
              }}
            >
              support@laborforge.local
            </Box>
          </Typography>
        )}
      </Box>
    </AuthPageLayout>
  );
}
