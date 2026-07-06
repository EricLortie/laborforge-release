import React, { useEffect, useRef } from 'react'
import { Box, alpha, keyframes } from '@mui/material'
/**
 * AudioRing Component
 * 
 * Circular SVG visualization that responds to audio levels.
 * Shows pulse/glow effects based on voice chat state.
 */



export type AudioRingState = 'idle' | 'listening' | 'processing' | 'speaking' | 'connecting' | 'error';

export interface AudioRingProps {
  size: number;
  audioLevel: number;  // 0-1 normalized
  state: AudioRingState;
  onClick?: () => void;
  disabled?: boolean;
  children?: React.ReactNode;  // Content to show in center (avatar, icon)
}

// Color schemes for different states
const stateColors = {
  idle: {
    primary: '#6b7280',     // Gray
    secondary: '#9ca3af',
    glow: '#6b7280'
  },
  listening: {
    primary: '#3b82f6',     // Blue
    secondary: '#60a5fa',
    glow: '#3b82f6'
  },
  processing: {
    primary: '#06b6d4',     // Cyan - thinking/processing
    secondary: '#22d3ee',
    glow: '#06b6d4'
  },
  speaking: {
    primary: '#8b5cf6',     // Purple
    secondary: '#a78bfa',
    glow: '#8b5cf6'
  },
  connecting: {
    primary: '#f59e0b',     // Amber
    secondary: '#fbbf24',
    glow: '#f59e0b'
  },
  error: {
    primary: '#ef4444',     // Red
    secondary: '#f87171',
    glow: '#ef4444'
  }
};

// Keyframes for animations
const breathe = keyframes`
  0%, 100% { transform: scale(1); opacity: 0.6; }
  50% { transform: scale(1.02); opacity: 0.8; }
`;

const spin = keyframes`
  0% { transform: rotate(0deg); }
  100% { transform: rotate(360deg); }
`;

const pulseGlow = keyframes`
  0%, 100% { filter: drop-shadow(0 0 8px var(--glow-color)); }
  50% { filter: drop-shadow(0 0 20px var(--glow-color)); }
`;

// Dots animation for processing state
const thinkingPulse = keyframes`
  0%, 100% { transform: scale(1); opacity: 0.4; }
  50% { transform: scale(1.1); opacity: 1; }
`;

export default function AudioRing({
  size,
  audioLevel,
  state,
  onClick,
  disabled = false,
  children
}: AudioRingProps) {
  const colors = stateColors[state];
  const svgRef = useRef<SVGSVGElement>(null);
  
  // Calculate ring dimensions
  const strokeWidth = Math.max(3, size * 0.04);
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;
  const center = size / 2;
  
  // Audio-reactive values
  const pulseScale = 1 + audioLevel * 0.15;
  const glowIntensity = 8 + audioLevel * 30;
  const ringOpacity = 0.4 + audioLevel * 0.6;
  
  // Dynamic stroke dash for audio visualization
  const activeDash = circumference * (0.3 + audioLevel * 0.7);
  const gapDash = circumference - activeDash;

  return (
    <Box
      onClick={disabled ? undefined : onClick}
      sx={{
        position: 'relative',
        width: size,
        height: size,
        cursor: disabled ? 'default' : 'pointer',
        transition: 'transform 0.2s ease',
        '--glow-color': colors.glow,
        '&:hover': disabled ? {} : {
          transform: 'scale(1.05)'
        },
        '&:active': disabled ? {} : {
          transform: 'scale(0.98)'
        }
      }}
    >
      {/* Background glow layer */}
      <Box
        sx={{
          position: 'absolute',
          inset: -10,
          borderRadius: '50%',
          background: `radial-gradient(circle, ${alpha(colors.glow, 0.3 * audioLevel)} 0%, transparent 70%)`,
          filter: `blur(${10 + audioLevel * 10}px)`,
          transition: 'all 0.1s ease',
          opacity: state === 'idle' ? 0.3 : 1
        }}
      />
      
      {/* Main SVG */}
      <svg
        ref={svgRef}
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          transform: `scale(${pulseScale})`,
          transition: 'transform 0.1s ease',
          filter: `drop-shadow(0 0 ${glowIntensity}px ${colors.glow})`
        }}
      >
        {/* Background ring */}
        <circle
          cx={center}
          cy={center}
          r={radius}
          fill="none"
          stroke={alpha(colors.secondary, 0.2)}
          strokeWidth={strokeWidth}
        />
        
        {/* Animated ring for connecting state */}
        {state === 'connecting' && (
          <circle
            cx={center}
            cy={center}
            r={radius}
            fill="none"
            stroke={colors.primary}
            strokeWidth={strokeWidth}
            strokeDasharray={`${circumference * 0.25} ${circumference * 0.75}`}
            strokeLinecap="round"
            style={{
              transformOrigin: 'center',
              animation: `${spin} 1s linear infinite`
            }}
          />
        )}

        {/* Pulsing ring for processing/thinking state */}
        {state === 'processing' && (
          <>
            <circle
              cx={center}
              cy={center}
              r={radius}
              fill="none"
              stroke={colors.primary}
              strokeWidth={strokeWidth}
              strokeDasharray={`${circumference * 0.15} ${circumference * 0.1}`}
              strokeLinecap="round"
              style={{
                transformOrigin: 'center',
                animation: `${spin} 2s linear infinite`
              }}
            />
            <circle
              cx={center}
              cy={center}
              r={radius}
              fill="none"
              stroke={alpha(colors.secondary, 0.5)}
              strokeWidth={strokeWidth * 0.5}
              style={{
                transformOrigin: 'center',
                animation: `${thinkingPulse} 1s ease-in-out infinite`
              }}
            />
          </>
        )}
        
        {/* Audio-reactive ring */}
        {state !== 'connecting' && state !== 'processing' && (
          <circle
            cx={center}
            cy={center}
            r={radius}
            fill="none"
            stroke={colors.primary}
            strokeWidth={strokeWidth}
            strokeDasharray={`${activeDash} ${gapDash}`}
            strokeDashoffset={circumference * 0.25}
            strokeLinecap="round"
            opacity={ringOpacity}
            style={{
              transition: 'stroke-dasharray 0.1s ease, opacity 0.1s ease',
              transformOrigin: 'center'
            }}
          />
        )}
        
        {/* Pulse ring for speaking state */}
        {state === 'speaking' && audioLevel > 0.1 && (
          <circle
            cx={center}
            cy={center}
            r={radius + strokeWidth}
            fill="none"
            stroke={alpha(colors.primary, 0.5)}
            strokeWidth={strokeWidth * 0.5}
            opacity={audioLevel}
            style={{
              animation: `${breathe} 0.5s ease-in-out infinite`
            }}
          />
        )}
      </svg>
      
      {/* Center content container */}
      <Box
        sx={{
          position: 'absolute',
          top: '50%',
          left: '50%',
          transform: 'translate(-50%, -50%)',
          width: size - strokeWidth * 4,
          height: size - strokeWidth * 4,
          borderRadius: '50%',
          overflow: 'hidden',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          bgcolor: alpha('#000', 0.3),
          backdropFilter: 'blur(4px)'
        }}
      >
        {children}
      </Box>
      
      {/* State indicator dot */}
      <Box
        sx={{
          position: 'absolute',
          bottom: 2,
          right: 2,
          width: size * 0.12,
          height: size * 0.12,
          borderRadius: '50%',
          bgcolor: colors.primary,
          border: '2px solid',
          borderColor: '#1a1a2e',
          animation: state === 'connecting' ? `${pulseGlow} 1s ease-in-out infinite` :
                    state === 'processing' ? `${pulseGlow} 0.8s ease-in-out infinite` :
                    state === 'speaking' ? `${pulseGlow} 0.5s ease-in-out infinite` : 'none',
          boxShadow: `0 0 ${4 + audioLevel * 8}px ${colors.glow}`
        }}
      />
    </Box>
  );
}



