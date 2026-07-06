/**
 * Pricing Tier Card — one subscription tier on the public /pricing page.
 *
 * Purely presentational: the page decides the CTA semantics (login redirect,
 * Stripe checkout, contact-us, current plan) and passes them down.
 */
import React from 'react'
import CheckIcon from '@mui/icons-material/Check'
import { Box, Stack, Typography, alpha } from '@mui/material'
import { GameButton, GameCard, GameChip } from '../game'
import type { SubscriptionTier, BillingInterval } from '../../api/subscriptions'

// =============================================================================
// FEATURE / LIMIT FORMATTING
// =============================================================================

const formatNumber = (n: number): string => n.toLocaleString('en-US')

/** Turn a features-dict key like "priority_support" into "Priority support". */
const prettifyKey = (key: string): string => {
  const words = key.replace(/[_-]+/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/**
 * Build the displayed feature list from the tier's typed limit columns plus
 * its free-form `features` dict (truthy entries only).
 */
export const buildFeatureList = (tier: SubscriptionTier): string[] => {
  const items: string[] = []
  if (tier.max_agents !== null) {
    items.push(`${formatNumber(tier.max_agents)} agent${tier.max_agents === 1 ? '' : 's'}`)
  }
  if (tier.max_members !== null) {
    items.push(`${formatNumber(tier.max_members)} member${tier.max_members === 1 ? '' : 's'}`)
  }
  if (tier.llm_budget_monthly_usd !== null) {
    items.push(`$${formatNumber(tier.llm_budget_monthly_usd)} LLM budget / month`)
  }
  if (tier.vm_hours_monthly !== null) {
    items.push(`${formatNumber(tier.vm_hours_monthly)} VM hours / month`)
  }
  if (tier.platform_agent_calls_monthly !== null) {
    items.push(`${formatNumber(tier.platform_agent_calls_monthly)} platform agent calls / month`)
  }
  if (tier.max_mcp_servers !== null) {
    items.push(`${formatNumber(tier.max_mcp_servers)} MCP server${tier.max_mcp_servers === 1 ? '' : 's'}`)
  }
  for (const [key, value] of Object.entries(tier.features || {})) {
    if (value === false || value === null || value === undefined || value === 0 || value === '') continue
    if (value === true) {
      items.push(prettifyKey(key))
    } else if (typeof value === 'number' || typeof value === 'string') {
      items.push(`${prettifyKey(key)}: ${value}`)
    }
  }
  return items
}

// =============================================================================
// COMPONENT
// =============================================================================

export interface PricingTierCardProps {
  tier: SubscriptionTier
  billingInterval: BillingInterval
  /** This tier is the ecosystem's current plan. */
  isCurrent?: boolean
  /** CTA button label (page-computed: "Get started", "Contact us", …). */
  ctaLabel: string
  ctaDisabled?: boolean
  /** Show the loading spinner on the CTA (checkout session being created). */
  ctaBusy?: boolean
  onCtaClick?: () => void
}

const ACCENT = 'var(--game-primary)'

export const PricingTierCard: React.FC<PricingTierCardProps> = ({
  tier,
  billingInterval,
  isCurrent = false,
  ctaLabel,
  ctaDisabled = false,
  ctaBusy = false,
  onCtaClick,
}) => {
  const price =
    billingInterval === 'yearly' ? tier.price_yearly_usd : tier.price_monthly_usd
  // Backend serializes $0 as null; a null price on a non-custom tier is free.
  const isFree = !tier.is_custom && tier.price_monthly_usd === null && tier.price_yearly_usd === null

  const features = buildFeatureList(tier)

  return (
    <GameCard
      variant="elevated"
      size="md"
      glowIntensity={tier.is_popular || isCurrent ? 'intense' : 'subtle'}
      animatedBorder={tier.is_popular}
      sx={{
        position: 'relative',
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
      }}
    >
      {/* Badges */}
      {(tier.is_popular || isCurrent) && (
        <Box sx={{ position: 'absolute', top: -12, right: 12, zIndex: 4, display: 'flex', gap: 1 }}>
          {isCurrent && (
            <GameChip
              label="CURRENT PLAN"
              size="small"
              sx={{
                background: 'var(--game-success, #22c55e)',
                color: '#000',
                fontFamily: '"Press Start 2P", monospace',
                fontSize: '0.5rem',
                fontWeight: 'bold',
              }}
            />
          )}
          {tier.is_popular && !isCurrent && (
            <GameChip
              label="POPULAR"
              size="small"
              sx={{
                background: `linear-gradient(135deg, ${'#FFD700'} 0%, ${alpha('#FFD700', 0.7)} 100%)`,
                color: '#000',
                fontFamily: '"Press Start 2P", monospace',
                fontSize: '0.5rem',
                fontWeight: 'bold',
              }}
            />
          )}
        </Box>
      )}

      <Stack spacing={2} sx={{ flex: 1, pt: tier.is_popular || isCurrent ? 1 : 0 }}>
        <Typography
          sx={{
            fontFamily: '"Press Start 2P", monospace',
            fontSize: '0.8rem',
            color: ACCENT,
            letterSpacing: '0.05em',
          }}
        >
          {tier.name}
        </Typography>

        {/* Price */}
        <Stack direction="row" alignItems="baseline" spacing={1}>
          {tier.is_custom ? (
            <Typography
              sx={{
                fontFamily: '"Orbitron", sans-serif',
                fontSize: '1.6rem',
                fontWeight: 'bold',
                color: 'var(--game-text-primary)',
              }}
            >
              Custom
            </Typography>
          ) : isFree || price === null ? (
            <Typography
              sx={{
                fontFamily: '"Orbitron", sans-serif',
                fontSize: '1.6rem',
                fontWeight: 'bold',
                color: 'var(--game-text-primary)',
              }}
            >
              {isFree ? 'Free' : '—'}
            </Typography>
          ) : (
            <>
              <Typography
                sx={{
                  fontFamily: '"Orbitron", sans-serif',
                  fontSize: '2rem',
                  fontWeight: 'bold',
                  color: 'var(--game-text-primary)',
                }}
              >
                ${formatNumber(price)}
              </Typography>
              <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
                / {billingInterval === 'yearly' ? 'year' : 'month'}
              </Typography>
            </>
          )}
        </Stack>

        {tier.description && (
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-secondary)', minHeight: 40 }}
          >
            {tier.description}
          </Typography>
        )}

        {/* Feature / limit list */}
        {features.length > 0 && (
          <Stack spacing={1} sx={{ flex: 1 }}>
            {features.map((feature) => (
              <Stack key={feature} direction="row" spacing={1} alignItems="flex-start">
                <CheckIcon sx={{ fontSize: 16, mt: '2px', color: 'var(--game-success, #22c55e)' }} />
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  {feature}
                </Typography>
              </Stack>
            ))}
          </Stack>
        )}

        {/* CTA */}
        <Box sx={{ pt: 1 }}>
          <GameButton
            variant={tier.is_popular ? 'primary' : 'secondary'}
            size="md"
            fullWidth
            loading={ctaBusy}
            disabled={ctaDisabled || ctaBusy}
            onClick={onCtaClick}
          >
            {ctaLabel}
          </GameButton>
        </Box>
      </Stack>
    </GameCard>
  )
}

export default PricingTierCard
