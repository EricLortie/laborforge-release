import React from 'react'
import { Box, SxProps, Theme, Typography } from '@mui/material'


/**
 * CardTextField component props
 */
export interface CardTextFieldProps {
  /** Field label */
  label: string;
  /** Field value */
  value: string | number | React.ReactNode;
  /** Use monospace font for value (default: false) */
  monospace?: boolean;
  /** Label color */
  labelColor?: string;
  /** Value color */
  valueColor?: string;
  /** Custom sx for container */
  sx?: SxProps<Theme>;
  /** Custom sx for value */
  valueSx?: SxProps<Theme>;
}

/**
 * Reusable card text field (label + value)
 * 
 * Displays a label above a value, commonly used for model/provider info.
 * 
 * @example
 * ```tsx
 * <CardTextField 
 *   label="Model" 
 *   value="openai/gpt-oss-120b" 
 *   monospace 
 * />
 * ```
 */
export function CardTextField({
  label,
  value,
  monospace = false,
  labelColor = 'text.secondary',
  valueColor = 'text.primary',
  sx,
  valueSx
}: CardTextFieldProps) {
  return (
    <Box sx={sx}>
      <Typography 
        variant="caption" 
        color={labelColor} 
        display="block"
        sx={{ mb: 0.25 }}
      >
        {label}
      </Typography>
      <Typography 
        variant="body2" 
        color={valueColor}
        sx={{ 
          ...(monospace && { 
            fontFamily: 'monospace', 
            fontSize: '0.8rem' 
          }),
          ...valueSx
        }}
      >
        {value}
      </Typography>
    </Box>
  );
}

export default CardTextField;

