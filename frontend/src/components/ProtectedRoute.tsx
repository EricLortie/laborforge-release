import React from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { Navigate, useLocation } from 'react-router-dom'
import { useOptionalEcosystem } from './EcosystemProvider'
import { useSession } from './SessionManager'


interface ProtectedRouteProps {
  children: React.ReactNode;
  requireAuth?: boolean;
  requireAdmin?: boolean;
  requireSuperuser?: boolean;
  fallback?: React.ReactNode;
}

export default function ProtectedRoute({
  children,
  requireAuth = true,
  requireAdmin = false,
  requireSuperuser = false,
  fallback
}: ProtectedRouteProps) {
  const { isAuthenticated, isLoading: sessionLoading, user } = useSession();
  const eco = useOptionalEcosystem();
  const userRole = eco?.userRole;
  const ecosystemLoading = eco?.loading ?? false;
  const location = useLocation();
  const needsEcosystemRoleCheck = requireAdmin;
  const loadingMessage = location.pathname.includes('/chat')
    ? 'Loading workspace chat...'
    : 'Loading workspace...';

  // Show loading while checking authentication and ecosystem
  if (sessionLoading || (needsEcosystemRoleCheck && ecosystemLoading)) {
    return (
      <Box 
        display="flex" 
        flexDirection="column" 
        alignItems="center" 
        justifyContent="center" 
        minHeight="200px"
      >
        <CircularProgress size={40} />
        <Typography variant="body2" sx={{ mt: 1 }}>
          {loadingMessage}
        </Typography>
      </Box>
    );
  }

  // Check authentication
  if (requireAuth && !isAuthenticated) {
    // Extract ecosystem slug for login redirect
    const pathParts = location.pathname.split('/');
    const ecosystemIndex = pathParts.findIndex(part => part === 'ecosystem');
    const returnUrl = encodeURIComponent(location.pathname);

    // If the current route is already ecosystem-scoped, use the ecosystem login page.
    if (ecosystemIndex !== -1 && pathParts[ecosystemIndex + 1]) {
      const ecosystemSlug = pathParts[ecosystemIndex + 1];
      return <Navigate to={`/ecosystem/${ecosystemSlug}/login?returnUrl=${returnUrl}`} replace />;
    }

    // Otherwise use platform login (ecosystem selector).
    return <Navigate to={`/login?returnUrl=${returnUrl}`} replace />;
  }

  // Check superuser requirement
  if (requireSuperuser && (!user?.is_superuser)) {
    return fallback || (
      <Box sx={{ p: 3, textAlign: 'center' }}>
        <Typography variant="h6" color="error" gutterBottom>
          Access Denied
        </Typography>
        <Typography variant="body2" color="text.secondary">
          This page requires superuser privileges.
        </Typography>
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
          Detected: is_superuser={String(!!user?.is_superuser)}
        </Typography>
      </Box>
    );
  }

  // Check admin requirement
  if (requireAdmin) {
    // Superusers can always access admin-gated pages.
    if (user?.is_superuser) {
      return <>{children}</>;
    }

    // Admin is ecosystem-scoped; if there's no ecosystem context, we can't grant admin access.
    if (!eco || userRole !== 'admin') {
      return fallback || (
        <Box sx={{ p: 3, textAlign: 'center' }}>
          <Typography variant="h6" color="error" gutterBottom>
            Access Denied
          </Typography>
          <Typography variant="body2" color="text.secondary">
            This page requires admin privileges.
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 1 }}>
            Detected: is_superuser={String(!!user?.is_superuser)} userRole={String(userRole || 'none')}
          </Typography>
        </Box>
      );
    }

    // Ecosystem admin
    return <>{children}</>;
  }

  return <>{children}</>;
} 