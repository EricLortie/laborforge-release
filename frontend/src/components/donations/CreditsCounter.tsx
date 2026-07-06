/**
 * Credits Counter — live "CREDITS REMAINING" display.
 *
 * On the platform/admin donation page this shows aggregated LLM provider
 * credits ("the platform's quarters"). On a tenant donation page it shows
 * total settled donations ("your supporters' contribution").
 *
 * Critical/low states drive color + flicker for the arcade aesthetic.
 */
import React from 'react'
import { Box, Stack, Typography, alpha } from '@mui/material'
import { keyframes, styled } from '@mui/material/styles'
import { useQuery } from '@tanstack/react-query'

import { getPublicCreditCounter } from '../../api/donations'

interface CreditsCounterProps {
  ecosystemSlug?: string
  refetchIntervalMs?: number
}

const criticalFlicker = keyframes`
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
`

const Frame = styled(Box)<{ $critical?: boolean; $low?: boolean }>(({ $critical, $low }) => ({
  display: 'inline-flex',
  flexDirection: 'column',
  alignItems: 'center',
  padding: '12px 24px',
  borderRadius: '6px',
  border: '2px solid',
  borderColor: $critical
    ? 'var(--game-error, #FF4040)'
    : $low
    ? 'var(--game-warning, #FFD700)'
    : 'rgba(0, 240, 255, 0.4)',
  background: 'rgba(0, 0, 0, 0.6)',
  fontFamily: '"Press Start 2P", monospace',
  animation: $critical ? `${criticalFlicker} 1.2s ease-in-out infinite` : 'none',
}))

const formatNumber = (n: number) => {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1_000).toFixed(1)}K`
  if (n >= 1_000) return n.toFixed(0)
  return n.toFixed(2)
}

export const CreditsCounter: React.FC<CreditsCounterProps> = ({
  ecosystemSlug,
  refetchIntervalMs = 30_000,
}) => {
  const { data } = useQuery({
    queryKey: ['donations', 'credits', ecosystemSlug],
    queryFn: () => getPublicCreditCounter(ecosystemSlug),
    refetchInterval: refetchIntervalMs,
    staleTime: refetchIntervalMs,
    retry: 1,
  })

  if (!data) return null

  const isCritical = data.is_critical
  const isLow = data.is_low && !isCritical
  const color = isCritical
    ? 'var(--game-error, #FF4040)'
    : isLow
    ? 'var(--game-warning, #FFD700)'
    : 'var(--game-info, #00F0FF)'

  return (
    <Stack spacing={1} alignItems="center">
      <Frame $critical={isCritical} $low={isLow}>
        <Typography
          sx={{
            fontFamily: '"Press Start 2P", monospace',
            fontSize: '0.55rem',
            letterSpacing: '0.15em',
            color: 'var(--game-text-muted)',
          }}
        >
          {data.label}
        </Typography>
        <Typography
          sx={{
            fontFamily: '"Press Start 2P", monospace',
            fontSize: '1.4rem',
            color,
            mt: 1,
            textShadow: `0 0 12px ${alpha(typeof color === 'string' ? color : '#FFD700', 0.6)}`,
          }}
        >
          ${formatNumber(data.credits_remaining_usd)}
        </Typography>
        {data.scope === 'platform' && data.providers.length > 0 && (
          <Typography
            sx={{
              fontFamily: '"Press Start 2P", monospace',
              fontSize: '0.45rem',
              color: 'var(--game-text-muted)',
              mt: 1,
            }}
          >
            {data.providers.length} PROVIDER{data.providers.length === 1 ? '' : 'S'}
          </Typography>
        )}
      </Frame>
      {isCritical && (
        <Typography
          sx={{
            fontFamily: '"Press Start 2P", monospace',
            fontSize: '0.55rem',
            color: 'var(--game-error, #FF4040)',
          }}
        >
          GAME OVER IMMINENT
        </Typography>
      )}
    </Stack>
  )
}

export default CreditsCounter
