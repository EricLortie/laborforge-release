import React from 'react'
import { SxProps, Theme, Typography } from '@mui/material'


/**
 * CardDescription component props
 */
export interface CardDescriptionProps {
  /** Description text */
  children: React.ReactNode;
  /** Number of lines to clamp (default: 3) */
  lines?: number;
  /** Typography variant (default: 'body2') */
  variant?: 'body1' | 'body2' | 'caption';
  /** Text color (default: 'text.secondary') */
  color?: string;
  /** Custom sx styling */
  sx?: SxProps<Theme>;
}

/**
 * Reusable card description component
 * 
 * Displays multi-line text with automatic clamping/ellipsis.
 * Commonly used for agent persona, ecosystem description, etc.
 * 
 * @example
 * ```tsx
 * <CardDescription lines={3}>
 *   Primary system administrator and escalation handler for the platform.
 * </CardDescription>
 * ```
 */
export function CardDescription({
  children,
  lines = 3,
  variant = 'body2',
  color = 'text.secondary',
  sx
}: CardDescriptionProps) {
  return (
    <Typography 
      variant={variant} 
      color={color}
      sx={{ 
        display: '-webkit-box',
        WebkitLineClamp: lines,
        WebkitBoxOrient: 'vertical',
        overflow: 'hidden',
        lineHeight: 1.4,
        ...sx
      }}
    >
      {children}
    </Typography>
  );
}

export default CardDescription;

