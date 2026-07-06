import React from 'react'
import { Box, Typography } from '@mui/material'


/**
 * Single metric configuration
 */
export interface CardMetric {
  /** Metric label */
  label: string;
  /** Metric value */
  value: string | number | React.ReactNode;
  /** Use monospace font (default: false) */
  monospace?: boolean;
  /** Custom formatting for value */
  valueTransform?: 'capitalize' | 'uppercase' | 'lowercase' | 'none';
}

/**
 * CardMetricRow component props
 */
export interface CardMetricRowProps {
  /** Array of metrics to display */
  metrics: CardMetric[];
  /** Gap between metrics (default: 2) */
  gap?: number;
}

/**
 * Reusable card metric row component
 * 
 * Displays multiple metrics in a horizontal row with equal spacing.
 * Commonly used for confidence, memory, counts, etc.
 * 
 * @example
 * ```tsx
 * <CardMetricRow
 *   metrics={[
 *     { label: 'Confidence', value: '95%' },
 *     { label: 'Memory', value: 'All', valueTransform: 'capitalize' }
 *   ]}
 * />
 * ```
 */
export function CardMetricRow({
  metrics,
  gap = 2
}: CardMetricRowProps) {
  return (
    <Box sx={{ display: 'flex', gap, width: '100%' }}>
      {metrics.map((metric, index) => (
        <Box key={index} sx={{ flex: 1, minWidth: 0 }}>
          <Typography 
            variant="caption" 
            color="text.secondary" 
            display="block"
            sx={{ mb: 0.25 }}
          >
            {metric.label}
          </Typography>
          <Typography 
            variant="body2"
            sx={{ 
              ...(metric.monospace && { 
                fontFamily: 'monospace' 
              }),
              ...(metric.valueTransform && metric.valueTransform !== 'none' && {
                textTransform: metric.valueTransform
              }),
              fontWeight: 500
            }}
          >
            {metric.value}
          </Typography>
        </Box>
      ))}
    </Box>
  );
}

export default CardMetricRow;

