/**
 * Campaign Progress Bar — renders a single campaign's fundraising progress.
 *
 * Slots into a tenant donation page above the tier grid when a campaign is active.
 * If `slug` is not provided it auto-loads the first active campaign for the
 * resolved ecosystem.
 */
import React from 'react'
import { Box, Stack, Typography, LinearProgress, alpha } from '@mui/material'
import { keyframes, styled } from '@mui/material/styles'
import { useQuery } from '@tanstack/react-query'

import {
  getPublicCampaignProgress,
  listPublicCampaigns,
  CampaignProgress as CampaignProgressData,
  DonationCampaign,
} from '../../api/donations'

interface CampaignProgressProps {
  ecosystemSlug?: string
  slug?: string
}

const pulse = keyframes`
  0%, 100% { box-shadow: 0 0 8px rgba(0, 240, 255, 0.4); }
  50% { box-shadow: 0 0 18px rgba(0, 240, 255, 0.8); }
`

const ProgressFrame = styled(Box)({
  width: '100%',
  padding: '20px',
  borderRadius: '12px',
  border: '2px solid rgba(0, 240, 255, 0.4)',
  background: 'rgba(0, 0, 0, 0.5)',
  animation: `${pulse} 4s ease-in-out infinite`,
})

const formatUsd = (n: number) => {
  if (n >= 1_000_000) return `$${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `$${(n / 1_000).toFixed(1)}K`
  return `$${n.toFixed(0)}`
}

const daysUntil = (iso: string | null): number | null => {
  if (!iso) return null
  const ms = new Date(iso).getTime() - Date.now()
  if (Number.isNaN(ms)) return null
  return Math.max(0, Math.ceil(ms / (1000 * 60 * 60 * 24)))
}

export const CampaignProgress: React.FC<CampaignProgressProps> = ({ ecosystemSlug, slug }) => {
  // If no slug given, auto-pick the first active campaign
  const { data: campaigns } = useQuery<DonationCampaign[]>({
    queryKey: ['donations', 'campaigns', ecosystemSlug, 'active'],
    queryFn: () => listPublicCampaigns(ecosystemSlug, true),
    enabled: !slug,
    staleTime: 60_000,
  })

  const effectiveSlug = slug ?? campaigns?.[0]?.slug
  const campaignName = campaigns?.find((c) => c.slug === effectiveSlug)?.name

  const { data: progress } = useQuery<CampaignProgressData>({
    queryKey: ['donations', 'campaign-progress', ecosystemSlug, effectiveSlug],
    queryFn: () => getPublicCampaignProgress(effectiveSlug!, ecosystemSlug),
    enabled: !!effectiveSlug,
    refetchInterval: 60_000,
    staleTime: 60_000,
  })

  if (!effectiveSlug || !progress) return null

  const percent = progress.percent ?? null
  const days = daysUntil(progress.ends_at)

  return (
    <ProgressFrame>
      <Stack spacing={2}>
        {campaignName && (
          <Typography
            sx={{
              fontFamily: '"Press Start 2P", monospace',
              fontSize: '0.85rem',
              color: 'var(--game-info, #00F0FF)',
              textAlign: 'center',
              letterSpacing: '0.1em',
              textShadow: `0 0 8px ${alpha('#00F0FF', 0.5)}`,
            }}
          >
            {campaignName}
          </Typography>
        )}

        <Stack direction="row" justifyContent="space-between" alignItems="baseline">
          <Typography
            sx={{
              fontFamily: '"Press Start 2P", monospace',
              fontSize: '0.7rem',
              color: 'var(--game-warning)',
            }}
          >
            {formatUsd(progress.raised_usd)}
          </Typography>
          {progress.target_usd !== null && (
            <Typography
              sx={{
                fontFamily: '"Press Start 2P", monospace',
                fontSize: '0.55rem',
                color: 'var(--game-text-muted)',
              }}
            >
              GOAL {formatUsd(progress.target_usd)}
            </Typography>
          )}
        </Stack>

        {percent !== null && (
          <Box>
            <LinearProgress
              variant="determinate"
              value={Math.min(100, percent)}
              sx={{
                height: 12,
                borderRadius: 6,
                backgroundColor: 'rgba(0, 0, 0, 0.6)',
                '& .MuiLinearProgress-bar': {
                  borderRadius: 6,
                  background:
                    percent >= 100
                      ? 'linear-gradient(90deg, #FFD700 0%, #FFA500 100%)'
                      : 'linear-gradient(90deg, #00F0FF 0%, #FFD700 100%)',
                },
              }}
            />
            <Typography
              sx={{
                fontFamily: '"Press Start 2P", monospace',
                fontSize: '0.5rem',
                color: 'var(--game-text-muted)',
                mt: 0.5,
                textAlign: 'right',
              }}
            >
              {percent.toFixed(1)}%
            </Typography>
          </Box>
        )}

        <Stack direction="row" justifyContent="space-between" alignItems="center">
          <Typography
            sx={{
              fontFamily: '"Press Start 2P", monospace',
              fontSize: '0.55rem',
              color: 'var(--game-text-muted)',
            }}
          >
            {progress.donor_count} {progress.donor_count === 1 ? 'PLAYER' : 'PLAYERS'}
          </Typography>
          {days !== null && (
            <Typography
              sx={{
                fontFamily: '"Press Start 2P", monospace',
                fontSize: '0.55rem',
                color: days <= 3 ? 'var(--game-error, #FF4040)' : 'var(--game-text-muted)',
              }}
            >
              {days} DAY{days === 1 ? '' : 'S'} LEFT
            </Typography>
          )}
        </Stack>
      </Stack>
    </ProgressFrame>
  )
}

export default CampaignProgress
