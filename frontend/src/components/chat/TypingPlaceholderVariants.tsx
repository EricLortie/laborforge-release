import React from 'react'
import { Box } from '@mui/material'
import { keyframes } from '@mui/system'


interface TypingPlaceholderProps {
  agentName?: string;
}

const bounce = keyframes`
  0% { transform: translateY(0); opacity: .3; }
  20% { transform: translateY(-2px); opacity: .9; }
  40% { transform: translateY(0); opacity: .3; }
`;

const pulse = keyframes`
  0% { opacity: .3; transform: scale(1); }
  50% { opacity: 1; transform: scale(1.1); }
  100% { opacity: .3; transform: scale(1); }
`;

const wave = keyframes`
  0%, 60%, 100% { transform: translateY(0); }
  30% { transform: translateY(-4px); }
`;

const dots_bubble = keyframes`
  0%, 80%, 100% { opacity: .3; }
  40% { opacity: 1; }
`;

// Dots Bubble (default) - just the dots, no avatar or bubble
export function DotsBubblePlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, minWidth: 56 }}>
      {[0,1,2].map((i) => (
        <Box key={i} sx={{
          width: 6, height: 6, borderRadius: '50%',
          bgcolor: 'text.secondary', opacity: .6,
          animation: `${bounce} 1.2s ease-in-out ${i * 0.15}s infinite`
        }} />
      ))}
    </Box>
  );
}

// Pulsing Circle - just the circle, no avatar or bubble
export function PulsingCirclePlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', minWidth: 56 }}>
      <Box sx={{
        width: 8, height: 8, borderRadius: '50%',
        bgcolor: 'primary.main',
        animation: `${pulse} 1.5s ease-in-out infinite`
      }} />
    </Box>
  );
}

// Wave Dots - just the dots, no avatar or bubble
export function WaveDotsPlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, minWidth: 56 }}>
      {[0,1,2,3,4].map((i) => (
        <Box key={i} sx={{
          width: 4, height: 4, borderRadius: '50%',
          bgcolor: 'text.secondary',
          animation: `${wave} 1.4s ease-in-out ${i * 0.1}s infinite`
        }} />
      ))}
    </Box>
  );
}

// Simple Text - just the text, no avatar or bubble
export function SimpleTextPlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', minWidth: 56 }}>
      <Box sx={{
        color: 'text.secondary',
        fontSize: '0.875rem',
        opacity: 0.7,
        animation: `${pulse} 2s ease-in-out infinite`
      }}>
        typing...
      </Box>
    </Box>
  );
}

// Dots Typing (legacy) - simple dots with opacity animation
export function DotsTypingPlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, minWidth: 56 }}>
      {[0, 1, 2].map((i) => (
        <Box key={i} sx={{
          width: 4,
          height: 4,
          borderRadius: '50%',
          bgcolor: 'text.secondary',
          animation: `${dots_bubble} 1.2s infinite ease-in-out ${i * 0.2}s`
        }} />
      ))}
    </Box>
  );
}

// Pulse (legacy) - single pulsing dot
export function PulsePlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', minWidth: 56 }}>
      <Box sx={{
        width: 8,
        height: 8,
        borderRadius: '50%',
        bgcolor: 'primary.main',
        animation: `${pulse} 1.5s infinite ease-in-out`
      }} />
    </Box>
  );
}

// None - no indicator
export function NonePlaceholder({ agentName = 'Assistant' }: TypingPlaceholderProps) {
  return <Box sx={{ minWidth: 56 }} />;
}

// Typing indicator style types
export type TypingIndicatorStyle = 'dots_bubble' | 'pulsing_circle' | 'wave_dots' | 'simple_text' | 'dots_typing' | 'pulse' | 'none';

// Factory component
interface TypingPlaceholderFactoryProps {
  style: TypingIndicatorStyle;
  agentName?: string;
}

export function TypingPlaceholderFactory({ style, agentName }: TypingPlaceholderFactoryProps) {
  switch (style) {
    case 'dots_bubble':
      return <DotsBubblePlaceholder agentName={agentName} />;
    case 'pulsing_circle':
      return <PulsingCirclePlaceholder agentName={agentName} />;
    case 'wave_dots':
      return <WaveDotsPlaceholder agentName={agentName} />;
    case 'simple_text':
      return <SimpleTextPlaceholder agentName={agentName} />;
    case 'dots_typing':
      return <DotsTypingPlaceholder agentName={agentName} />;
    case 'pulse':
      return <PulsePlaceholder agentName={agentName} />;
    case 'none':
      return <NonePlaceholder agentName={agentName} />;
    default:
      return <DotsBubblePlaceholder agentName={agentName} />;
  }
}

// Export the default as dots_bubble for backward compatibility
export default DotsBubblePlaceholder;
