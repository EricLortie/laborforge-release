import React from 'react'
import {
  Box,
  SxProps,
  Theme,
  Typography,
  alpha,
  useTheme
} from '@mui/material'

import { GameTooltip } from '../game'
/**
 * Single metric item configuration
 */
export interface MetricItem {
  /** Icon element */
  icon: React.ReactNode;
  /** Numeric value */
  value?: number | string | null;
  /** Label text */
  label: string;
  /** Optional color for the icon/value */
  color?: string;
  /** Optional tooltip text */
  tooltip?: string;
}

/**
 * MetricsGrid component props
 */
export interface MetricsGridProps {
  /** Array of metric items to display */
  metrics: MetricItem[];
  /** Number of columns (default: auto based on count) */
  columns?: number;
  /** Size variant (default: 'medium') */
  size?: 'small' | 'medium' | 'large';
  /** Layout variant: 'stacked' (icon above value) or 'inline' (icon beside value) */
  variant?: 'stacked' | 'inline';
  /** Show zero values (default: true) */
  showZeros?: boolean;
  /** Hide the background/border container (default: false) */
  transparent?: boolean;
  /** Custom sx for the grid container */
  sx?: SxProps<Theme>;
}

/**
 * Compact metrics grid for displaying stats/counts
 *
 * Commonly used for agent counts, document counts, member counts, etc.
 * Supports icons, values, labels, and optional colors.
 *
 * @example Basic usage
 * ```tsx
 * <MetricsGrid
 *   metrics={[
 *     { icon: <AgentIcon />, value: 12, label: 'Agents', color: '#8b5cf6' },
 *     { icon: <ChatIcon />, value: 48, label: 'Chats', color: '#06b6d4' },
 *     { icon: <ContentIcon />, value: 156, label: 'Docs', color: '#3b82f6' },
 *     { icon: <MembersIcon />, value: 8, label: 'Members', color: '#10b981' },
 *   ]}
 * />
 * ```
 *
 * @example Small variant for cards
 * ```tsx
 * <MetricsGrid
 *   metrics={[...]}
 *   size="small"
 *   columns={3}
 * />
 * ```
 */
export function MetricsGrid({
  metrics,
  columns,
  size = 'medium',
  variant = 'stacked',
  showZeros = true,
  transparent = false,
  sx,
}: MetricsGridProps) {
  const theme = useTheme();

  // Filter out zeros if needed
  const displayMetrics = showZeros
    ? metrics
    : metrics.filter((m) => m.value !== 0 && m.value !== null && m.value !== undefined);

  if (displayMetrics.length === 0) {
    return null;
  }

  // Auto-calculate columns if not specified
  const gridColumns = columns ?? Math.min(displayMetrics.length, 4);

  // Size-based styling
  const sizing = {
    small: {
      iconSize: 16,
      valueFontSize: '0.875rem',
      labelFontSize: '0.6rem',
      gap: 0.25,
      padding: 1,
    },
    medium: {
      iconSize: 18,
      valueFontSize: '0.95rem',
      labelFontSize: '0.6rem',
      gap: 0.5,
      padding: 1.25,
    },
    large: {
      iconSize: 24,
      valueFontSize: '1.25rem',
      labelFontSize: '0.75rem',
      gap: 0.75,
      padding: 2,
    },
  }[size];

  const isInline = variant === 'inline';

  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: `repeat(${gridColumns}, 1fr)`,
        gap: 1,
        p: sizing.padding,
        borderRadius: 1,
        ...(transparent
          ? {}
          : {
              bgcolor: alpha(theme.palette.action.hover, 0.5),
              border: `1px solid ${theme.palette.divider}`,
            }),
        ...sx,
      }}
    >
      {displayMetrics.map((metric, index) => {
        const content = (
          <Box
            key={index}
            sx={{
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              textAlign: 'center',
              gap: isInline ? 0.25 : sizing.gap,
            }}
          >
            {/* Icon + Value row (inline) or Icon only (stacked) */}
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: isInline ? 0.5 : 0,
                mb: isInline ? 0.25 : 0,
              }}
            >
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  color: metric.color || 'text.secondary',
                  '& svg': {
                    fontSize: sizing.iconSize,
                  },
                }}
              >
                {metric.icon}
              </Box>
              {isInline && (
                <Typography
                  sx={{
                    fontSize: sizing.valueFontSize,
                    fontWeight: 700,
                    lineHeight: 1,
                    color: 'text.primary',
                  }}
                >
                  {formatMetricValue(metric.value)}
                </Typography>
              )}
            </Box>

            {/* Value (stacked only - shown separately) */}
            {!isInline && (
              <Typography
                sx={{
                  fontSize: sizing.valueFontSize,
                  fontWeight: 700,
                  lineHeight: 1,
                  color: metric.color || 'text.primary',
                }}
              >
                {formatMetricValue(metric.value)}
              </Typography>
            )}

            {/* Label */}
            <Typography
              sx={{
                fontSize: sizing.labelFontSize,
                color: 'text.disabled',
                lineHeight: 1.2,
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                fontWeight: 500,
              }}
            >
              {metric.label}
            </Typography>
          </Box>
        );

        if (metric.tooltip) {
          return (
            <GameTooltip key={index} title={metric.tooltip} arrow>
              {content}
            </GameTooltip>
          );
        }

        return <React.Fragment key={index}>{content}</React.Fragment>;
      })}
    </Box>
  );
}

/**
 * Format metric value for display
 */
function formatMetricValue(value: number | string | null | undefined): string {
  if (value === null || value === undefined) {
    return '—';
  }
  if (typeof value === 'string') {
    return value;
  }
  // Format large numbers with K/M suffix
  if (value >= 1000000) {
    return `${(value / 1000000).toFixed(1)}M`;
  }
  if (value >= 1000) {
    return `${(value / 1000).toFixed(1)}K`;
  }
  return value.toString();
}

export default MetricsGrid;
