/**
 * Donor Wall — high-score table for the arcade donation page.
 *
 * Renders only donors who opted into public_attribution. Default ordering is
 * by total donated (high score). Pass `order="recent"` for a chronological feed.
 *
 * Designed to slot into InsertTokensPage (or any tenant donation page) below
 * the tier grid. No-op when there are zero public donors.
 */
import React from 'react'
import { Box, Stack, Typography, alpha } from '@mui/material'
import { keyframes, styled } from '@mui/material/styles'
import { useQuery } from '@tanstack/react-query'

import { getPublicDonorWall, PublicDonor } from '../../api/donations'

interface DonorWallProps {
  ecosystemSlug?: string
  campaignId?: number
  order?: 'amount' | 'recent'
  limit?: number
  title?: string
}

const marquee = keyframes`
  0% { transform: translateY(0); }
  100% { transform: translateY(-50%); }
`

const ScrollFrame = styled(Box)({
  position: 'relative',
  overflow: 'hidden',
  border: '2px solid rgba(255, 215, 0, 0.4)',
  borderRadius: '8px',
  background: 'rgba(0, 0, 0, 0.5)',
  padding: '12px',
  minHeight: '120px',
  maxHeight: '320px',
})

const HighScoreRow = styled(Stack)<{ $rank: number }>(({ $rank }) => ({
  display: 'flex',
  flexDirection: 'row',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '6px 8px',
  fontFamily: '"Press Start 2P", monospace',
  fontSize: '0.65rem',
  color:
    $rank === 1
      ? '#FFD700'
      : $rank === 2
      ? '#C0C0C0'
      : $rank === 3
      ? '#CD7F32'
      : 'var(--game-text-secondary)',
  borderBottom: '1px dashed rgba(255, 215, 0, 0.15)',
  '&:last-child': { borderBottom: 'none' },
}))

const formatUsd = (n: number | null) => {
  if (n === null || n === undefined) return ''
  if (n >= 1000) return `$${(n / 1000).toFixed(1)}K`
  return `$${n.toFixed(0)}`
}

export const DonorWall: React.FC<DonorWallProps> = ({
  ecosystemSlug,
  campaignId,
  order = 'amount',
  limit = 25,
  title = 'HIGH SCORES',
}) => {
  const { data, isLoading } = useQuery({
    queryKey: ['donor-wall', ecosystemSlug, campaignId, order, limit],
    queryFn: () => getPublicDonorWall({ ecosystemSlug, campaignId, order, limit }),
    staleTime: 60 * 1000, // 1 min
    refetchOnWindowFocus: false,
  })

  if (isLoading) return null
  const donors = data?.donors ?? []
  if (donors.length === 0) return null

  return (
    <Stack spacing={2} sx={{ width: '100%' }}>
      <Typography
        sx={{
          fontFamily: '"Press Start 2P", monospace',
          fontSize: '0.7rem',
          color: 'var(--game-warning)',
          textAlign: 'center',
          letterSpacing: '0.15em',
          textShadow: `0 0 8px ${alpha('#FFD700', 0.6)}`,
        }}
      >
        {title}
      </Typography>

      <ScrollFrame>
        <Stack spacing={0}>
          {donors.map((d: PublicDonor, i: number) => (
            <HighScoreRow key={d.id} $rank={i + 1} direction="row">
              <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', minWidth: 0, flex: 1 }}>
                <Typography
                  component="span"
                  sx={{
                    fontFamily: '"Press Start 2P", monospace',
                    fontSize: '0.65rem',
                    color: 'inherit',
                    minWidth: '32px',
                  }}
                >
                  {String(i + 1).padStart(2, '0')}
                </Typography>
                <Typography
                  component="span"
                  sx={{
                    fontFamily: '"Press Start 2P", monospace',
                    fontSize: '0.65rem',
                    color: 'inherit',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {d.display_name}
                </Typography>
              </Box>
              {d.total_donated_usd !== null && (
                <Typography
                  component="span"
                  sx={{
                    fontFamily: '"Press Start 2P", monospace',
                    fontSize: '0.65rem',
                    color: 'inherit',
                    pl: 2,
                  }}
                >
                  {formatUsd(d.total_donated_usd)}
                </Typography>
              )}
            </HighScoreRow>
          ))}
        </Stack>
      </ScrollFrame>
    </Stack>
  )
}

export default DonorWall
