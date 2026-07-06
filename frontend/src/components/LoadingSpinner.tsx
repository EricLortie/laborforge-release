import React from 'react'
import { Box, Typography } from '@mui/material'


/**
 * Branded loading spinner for section/component embed contexts.
 *
 * @deprecated for full-screen / route overlays — use {@link LoadingShell} via
 * `LoadingIndicator` `page`/`route` variants or `RouteLoadingOverlay`.
 */
interface LoadingSpinnerProps {
  message?: string
  size?: 'small' | 'medium' | 'large'
  minHeight?: number | string
}

const LoadingSpinner: React.FC<LoadingSpinnerProps> = ({ 
  message = 'Loading...', 
  size = 'medium',
  minHeight = '400px',
}) => {
  const sizeMap = {
    small: { container: 60, spinner: 40 },
    medium: { container: 120, spinner: 80 },
    large: { container: 180, spinner: 120 }
  }

  const { container, spinner } = sizeMap[size]

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        minHeight,
        width: '100%',
        gap: 3
      }}
    >
      {/* Animated Spinner */}
      <Box
        sx={{
          position: 'relative',
          width: container,
          height: container,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center'
        }}
      >
        {/* Outer Ring */}
        <Box
          sx={{
            position: 'absolute',
            width: spinner,
            height: spinner,
            border: '3px solid',
            borderColor: 'primary.light',
            borderTopColor: 'primary.main',
            borderRadius: '50%',
            animation: 'spin 1s linear infinite'
          }}
        />
        
        {/* Inner Ring */}
        <Box
          sx={{
            position: 'absolute',
            width: spinner * 0.7,
            height: spinner * 0.7,
            border: '2px solid',
            borderColor: 'secondary.light',
            borderTopColor: 'secondary.main',
            borderRadius: '50%',
            animation: 'spin 1.5s linear infinite reverse'
          }}
        />
        
        {/* Center Dot */}
        <Box
          sx={{
            width: spinner * 0.3,
            height: spinner * 0.3,
            bgcolor: 'primary.main',
            borderRadius: '50%',
            animation: 'pulse 2s ease-in-out infinite'
          }}
        />
        
        {/* Floating Particles */}
        {[...Array(6)].map((_, i) => (
          <Box
            key={i}
            sx={{
              position: 'absolute',
              width: 4,
              height: 4,
              bgcolor: 'primary.main',
              borderRadius: '50%',
              animation: `orbit ${2 + i * 0.2}s linear infinite`,
              transformOrigin: `${spinner / 2}px ${spinner / 2}px`,
              transform: `rotate(${i * 60}deg) translateX(${spinner / 2}px)`
            }}
          />
        ))}
      </Box>

      {/* Loading Message */}
      <Typography
        variant="body1"
        color="text.secondary"
        sx={{
          textAlign: 'center',
          animation: 'fadeInOut 2s ease-in-out infinite'
        }}
      >
        {message}
      </Typography>

      {/* CSS Animations */}
      <style>
        {`
          @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
          }
          
          @keyframes pulse {
            0%, 100% { 
              transform: scale(1);
              opacity: 1;
            }
            50% { 
              transform: scale(1.2);
              opacity: 0.7;
            }
          }
          
          @keyframes orbit {
            0% { transform: rotate(0deg) translateX(${spinner / 2}px) rotate(0deg); }
            100% { transform: rotate(360deg) translateX(${spinner / 2}px) rotate(-360deg); }
          }
          
          @keyframes fadeInOut {
            0%, 100% { opacity: 0.6; }
            50% { opacity: 1; }
          }
        `}
      </style>
    </Box>
  )
}

export default LoadingSpinner 