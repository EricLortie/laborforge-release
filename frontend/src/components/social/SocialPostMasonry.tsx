import React from 'react'
import { Box } from '@mui/material'


/**
 * Pinterest-style masonry using CSS columns.
 * - No extra dependency (e.g., @mui/lab/Masonry)
 * - Works well for variable-height cards
 */
export function SocialPostMasonry({
  children,
  columns = { xs: 1, sm: 2, md: 3, lg: 4 },
  gap = 2,
}: {
  children: React.ReactNode
  columns?: { xs: number; sm: number; md: number; lg: number }
  gap?: number
}) {
  return (
    <Box
      sx={{
        columnCount: columns,
        columnGap: gap,
        // Avoid jitter when cards have transforms on hover
        transform: 'translateZ(0)',
        '& > *': {
          breakInside: 'avoid',
          WebkitColumnBreakInside: 'avoid',
          pageBreakInside: 'avoid',
          display: 'inline-block',
          width: '100%',
        },
      }}
    >
      {children}
    </Box>
  )
}


