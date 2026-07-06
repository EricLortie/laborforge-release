import React from 'react'
import { Box, type BoxProps } from '@mui/material'
import { DISCOVERY_CARD_TOKENS } from '../cardThemeTokens'
import { discoveryCardStickyFooterSx } from './discoveryCatalogTile'

export interface DiscoveryCardFooterProps extends BoxProps {
  /** When true, children share equal flex width (two-button footers). */
  equalWidth?: boolean
  /** Stack actions in a single column instead of a row. */
  singleColumn?: boolean
}

/**
 * Shared action strip for discovery cards (top border + padding + flex row).
 */
export function DiscoveryCardFooter({
  children,
  sx,
  equalWidth = false,
  singleColumn = false,
  ...rest
}: DiscoveryCardFooterProps) {
  return (
    <Box
      px={2}
      py={1.5}
      borderTop={DISCOVERY_CARD_TOKENS.actionTopBorder}
      display="flex"
      flexDirection={singleColumn ? 'column' : 'row'}
      gap={1}
      // `stretch` (not `center`) so the two action buttons stay the same height
      // when one label wraps to a second line on a narrow card (e.g. the longer
      // "Sign in to join" CTA next to a one-word "Explore").
      alignItems="stretch"
      sx={[
        discoveryCardStickyFooterSx,
        equalWidth && !singleColumn
          ? {
              '& > *': { flex: 1, minWidth: 0 },
            }
          : {},
        ...(Array.isArray(sx) ? sx : sx != null ? [sx] : []),
      ]}
      {...rest}
    >
      {children}
    </Box>
  )
}
