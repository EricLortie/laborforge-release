import React from 'react'
import { Box, SxProps, Theme } from '@mui/material'


/**
 * CardSection component props
 */
export interface CardSectionProps {
  /** Section content */
  children: React.ReactNode;
  /** Bottom margin (default: 2) */
  mb?: number;
  /** Top padding */
  pt?: number;
  /** Bottom padding */
  pb?: number;
  /** Custom sx styling */
  sx?: SxProps<Theme>;
}

/**
 * Reusable card section wrapper
 * 
 * Provides consistent spacing and layout for card content sections.
 * 
 * @example
 * ```tsx
 * <CardSection mb={2}>
 *   <CardTextField label="Model" value="gpt-4" />
 * </CardSection>
 * ```
 */
export function CardSection({
  children,
  mb = 2,
  pt,
  pb,
  sx
}: CardSectionProps) {
  return (
    <Box
      sx={{
        mb,
        ...(pt !== undefined && { pt }),
        ...(pb !== undefined && { pb }),
        ...sx
      }}
    >
      {children}
    </Box>
  );
}

export default CardSection;

