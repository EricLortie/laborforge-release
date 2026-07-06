import React from 'react'
import SuccessIcon from '@mui/icons-material/CheckCircleOutline'
import EmailIcon from '@mui/icons-material/Email'
import { Box, Stack, Typography } from '@mui/material'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { AuthPageLayout } from '../components/auth'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton } from '../components/game'


interface SuccessConfig {
  title: string;
  message: string;
  buttonText: string;
  nextAction: () => void;
  severity: 'success' | 'info';
  icon: React.ReactNode;
  hint?: string;
}

export default function OnboardingSuccessPage() {
  const [params] = useSearchParams();
  const { slug } = useParams<{ slug: string }>();
  const navigate = useNavigate();
  const { name: ecosystemName } = useEcosystem();

  const type = params.get('type');
  const email = params.get('email');

  const getSuccessConfig = (): SuccessConfig => {
    const baseConfig: SuccessConfig = {
      title: 'Success!',
      message: 'Your action was completed successfully.',
      buttonText: 'Continue',
      nextAction: () => navigate(`/ecosystem/${slug}/dashboard`),
      severity: 'success',
      icon: <SuccessIcon sx={{ fontSize: 64, color: 'var(--game-success)' }} />,
    };

    switch (type) {
      case 'invite':
        return {
          title: 'Welcome to LaborForge!',
          message: `You have successfully joined ${ecosystemName}. Your account is now active and ready to use.`,
          buttonText: 'Go to Dashboard',
          nextAction: () => navigate(`/ecosystem/${slug}/dashboard`),
          severity: 'success',
          icon: <SuccessIcon sx={{ fontSize: 64, color: 'var(--game-success)' }} />,
          hint: 'You can now access all features of your ecosystem.',
        };

      case 'register':
        return {
          title: 'Registration Successful!',
          message: 'Your account has been created successfully. You can now log in to access your ecosystem.',
          buttonText: 'Go to Login',
          nextAction: () => navigate(`/ecosystem/${slug}/login`),
          severity: 'success',
          icon: <SuccessIcon sx={{ fontSize: 64, color: 'var(--game-success)' }} />,
          hint: 'You can now access all features of your ecosystem.',
        };

      case 'reset':
        return {
          title: 'Password Reset Successful!',
          message: 'Your password has been updated successfully. You can now log in with your new password.',
          buttonText: 'Go to Login',
          nextAction: () => navigate(`/ecosystem/${slug}/login`),
          severity: 'success',
          icon: <SuccessIcon sx={{ fontSize: 64, color: 'var(--game-success)' }} />,
          hint: 'Your new password is now active.',
        };

      case 'forgot-password':
        return {
          title: 'Reset Email Sent!',
          message: `If an account exists for ${email}, you will receive a password reset email shortly.`,
          buttonText: 'Back to Login',
          nextAction: () => navigate(`/ecosystem/${slug}/login`),
          severity: 'info',
          icon: <EmailIcon sx={{ fontSize: 64, color: 'var(--game-primary)' }} />,
          hint: "If you don't see the email, check your spam folder.",
        };

      default:
        return baseConfig;
    }
  };

  const config = getSuccessConfig();

  return (
    <AuthPageLayout maxWidth={500} usePanel={false}>
      <Box
        sx={{
          textAlign: 'center',
          p: 4,
          bgcolor: 'var(--game-surface-medium)',
          borderRadius: '16px',
          border: '1px solid var(--game-border-medium)',
          backdropFilter: 'blur(16px)',
        }}
      >
        <Box sx={{ mb: 3 }}>
          {config.icon}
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

        {config.hint && (
          <GameAlert severity={config.severity} sx={{ mb: 3, textAlign: 'left' }}>
            {config.hint}
          </GameAlert>
        )}

        <Stack spacing={2}>
          <GameButton
            variant="primary"
            size="lg"
            onClick={config.nextAction}
            glow
            glowColor={config.severity === 'success' ? 'var(--game-success)' : 'var(--game-primary)'}
            fullWidth
          >
            {config.buttonText}
          </GameButton>
        </Stack>
      </Box>
    </AuthPageLayout>
  );
}
