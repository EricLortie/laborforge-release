import React, { useEffect } from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import LoadingSpinner from '../LoadingSpinner'
import RouteLoadingOverlay from './RouteLoadingOverlay'
import LoadingShell from './LoadingShell'
import { useLoadingLifecycleStore } from '../../stores/loadingLifecycleStore'
/**
 * LoadingIndicator Component
 * 
 * Universal loading indicator that handles all loading states across the app.
 * Provides consistent, branded loading experience with multiple variants.
 * 
 * Usage:
 *   <LoadingIndicator variant="page" message="Loading ecosystem..." />
 *   <LoadingIndicator variant="route" message="Opening page..." />
 *   <LoadingIndicator variant="section" message="Loading documents..." />
 *   <LoadingIndicator variant="component" message="Loading data..." />
 *   <LoadingIndicator variant="inline" message="Loading models..." />
 *   <LoadingIndicator variant="button" />
 */



export type LoadingVariant = 'page' | 'route' | 'section' | 'component' | 'inline' | 'button';

export interface LoadingIndicatorProps {
  /**
   * Loading indicator variant
   * - page: Full-page loading (uses LoadingSpinner large)
   * - route: Compact route overlay for navigation transitions
   * - section: Section/modal loading (uses LoadingSpinner medium)
   * - component: Component/card loading (uses LoadingSpinner small)
   * - inline: Inline/dropdown loading (compact horizontal layout)
   * - button: Button loading (small CircularProgress)
   */
  variant?: LoadingVariant;
  
  /**
   * Loading message to display
   */
  message?: string;
  
  /**
   * Custom size override (for button/inline variants)
   */
  size?: number;
  
  /**
   * Additional sx props for customization
   */
  sx?: object;
}

/**
 * Inline loader component for compact spaces
 */
const InlineLoader: React.FC<{ message?: string; size?: number }> = ({ 
  message = 'Loading...', 
  size = 20 
}) => (
  <Box 
    display="flex" 
    alignItems="center" 
    gap={1}
    sx={{ py: 1 }}
  >
    <CircularProgress size={size} />
    <Typography variant="body2" color="text.secondary">
      {message}
    </Typography>
  </Box>
);

const PageLoader: React.FC<{ message: string }> = ({ message }) => {
  const beginPhase = useLoadingLifecycleStore((s) => s.beginPhase)
  useEffect(() => {
    beginPhase('page', message)
  }, [beginPhase, message])
  return <LoadingShell message={message} phase="page" variant="fullscreen" />
}

/**
 * Universal loading indicator component
 */
export const LoadingIndicator: React.FC<LoadingIndicatorProps> = ({
  variant = 'component',
  message = 'Loading...',
  size,
  sx = {},
}) => {
  switch (variant) {
    case 'route':
      // Unified route/navigation overlay — same visual as RouteTransitionIndicator.
      return <RouteLoadingOverlay message={message} />

    case 'page':
      return <PageLoader message={message} />
      
    case 'section':
      // Section/modal loading - uses medium LoadingSpinner
      return <LoadingSpinner message={message} size="medium" />
      
    case 'component':
      // Component/card loading - uses small LoadingSpinner
      return <LoadingSpinner message={message} size="small" />
      
    case 'inline':
      // Inline/dropdown loading - compact horizontal layout
      return (
        <Box sx={sx}>
          <InlineLoader message={message} size={size} />
        </Box>
      )
      
    case 'button':
      // Button loading - small CircularProgress only
      return <CircularProgress size={size || 20} sx={sx} />
      
    default:
      // Fallback to component variant
      return <LoadingSpinner message={message} size="small" />
  }
}

export default LoadingIndicator
