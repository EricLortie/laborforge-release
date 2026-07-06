/**
 * Pricing Page — public subscription tier listing with Stripe Checkout.
 *
 * Route: /pricing (public — no auth required to browse).
 *
 * - Tiers come from GET /api/subscriptions/tiers (public).
 * - Authenticated members also see their current plan (GET /api/subscriptions/current)
 *   and can jump to the Stripe billing portal (POST /api/subscriptions/portal).
 * - Selecting a paid tier POSTs /api/subscriptions/checkout and redirects the
 *   browser to the returned Stripe Checkout URL. Unauthenticated visitors are
 *   routed to /login first.
 * - Stripe returns to /pricing?checkout=success|cancelled (we pass explicit
 *   success_url / cancel_url).
 */
import React, { useCallback, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  Box,
  CircularProgress,
  Container,
  Grid,
  Stack,
  Typography,
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'

import {
  BillingInterval,
  CurrentSubscription,
  SubscriptionTier,
  createBillingPortal,
  createSubscriptionCheckout,
  getCurrentSubscription,
  listSubscriptionTiers,
} from '../api/subscriptions'
import { PricingTierCard } from '../components/billing'
import { GameAlert, GameButton, GameCard, GameChip, GameTabs, type GameTab } from '../components/game'
import { useSession } from '../components/SessionManager'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'

// =============================================================================
// HELPERS
// =============================================================================

const INTERVAL_TABS: GameTab[] = [
  { value: 'monthly', label: 'Monthly' },
  { value: 'yearly', label: 'Yearly' },
]

const formatDate = (iso: string | null): string | null => {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

/** Extract a human-readable message from an axios error, with fallback. */
const errorDetail = (err: unknown, fallback: string): string => {
  const detail = (err as any)?.response?.data?.detail
  return typeof detail === 'string' && detail.length > 0 ? detail : fallback
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export default function PricingPage() {
  const navigate = useNavigate()
  const { isAuthenticated } = useSession()
  const [searchParams, setSearchParams] = useSearchParams()

  const [billingInterval, setBillingInterval] = useState<BillingInterval>('monthly')
  const [busyTierSlug, setBusyTierSlug] = useState<string | null>(null)
  const [portalBusy, setPortalBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)

  // Stripe Checkout return state (?checkout=success|cancelled)
  const checkoutResult = searchParams.get('checkout')
  const dismissCheckoutResult = useCallback(() => {
    const next = new URLSearchParams(searchParams)
    next.delete('checkout')
    next.delete('session_id')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams])

  usePublicPageSeo({
    title: 'Pricing',
    description: 'LaborForge subscription plans — compare tiers, budgets, and limits, and subscribe with Stripe.',
  })

  // Public tier listing
  const {
    data: tiers,
    isLoading,
    error: tiersError,
    refetch: refetchTiers,
  } = useQuery<SubscriptionTier[]>({
    queryKey: ['subscriptions', 'tiers'],
    queryFn: listSubscriptionTiers,
    staleTime: 5 * 60 * 1000,
    retry: 2,
  })
  useMarkRouteReady(isLoading)

  // Current subscription — authenticated + ecosystem-scoped. Best-effort on a
  // public page: failures (no ecosystem context, not a member) are non-fatal.
  const { data: current } = useQuery<CurrentSubscription>({
    queryKey: ['subscriptions', 'current'],
    queryFn: getCurrentSubscription,
    enabled: isAuthenticated,
    staleTime: 60 * 1000,
    retry: false,
  })

  const hasYearlyPricing = useMemo(
    () => (tiers ?? []).some((t) => t.price_yearly_usd !== null),
    [tiers]
  )

  // Start Stripe Checkout for a tier and redirect to the hosted page.
  const startCheckout = useCallback(
    async (tier: SubscriptionTier, interval: BillingInterval) => {
      setBusyTierSlug(tier.slug)
      setActionError(null)
      try {
        const origin = window.location.origin
        const result = await createSubscriptionCheckout({
          tier_slug: tier.slug,
          billing_interval: interval,
          success_url: `${origin}/pricing?checkout=success`,
          cancel_url: `${origin}/pricing?checkout=cancelled`,
        })
        window.location.href = result.checkout_url
      } catch (err) {
        setActionError(
          errorDetail(
            err,
            'Could not start checkout. This plan may not be purchasable yet — please try again later or contact us.'
          )
        )
        setBusyTierSlug(null)
      }
    },
    []
  )

  // Open the Stripe billing portal (manage payment method / cancel / invoices).
  const openBillingPortal = useCallback(async () => {
    setPortalBusy(true)
    setActionError(null)
    try {
      const result = await createBillingPortal(`${window.location.origin}/pricing`)
      window.location.href = result.portal_url
    } catch (err) {
      setActionError(errorDetail(err, 'Could not open the billing portal. Please try again in a moment.'))
      setPortalBusy(false)
    }
  }, [])

  // Loading state
  if (isLoading) {
    return (
      <Box sx={{ minHeight: '60vh', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
        <Stack spacing={3} alignItems="center">
          <CircularProgress sx={{ color: 'var(--game-primary)' }} />
          <Typography sx={{ color: 'var(--game-text-muted)' }}>Loading plans…</Typography>
        </Stack>
      </Box>
    )
  }

  // Tier listing failed
  if (tiersError || !tiers) {
    return (
      <Box sx={{ minHeight: '60vh', display: 'flex', alignItems: 'center', justifyContent: 'center', px: 2 }}>
        <GameCard variant="elevated" size="lg">
          <Stack spacing={3} alignItems="center" sx={{ textAlign: 'center' }}>
            <Typography sx={{ fontFamily: '"Press Start 2P", monospace', fontSize: '0.9rem', color: 'var(--game-warning)' }}>
              PRICING UNAVAILABLE
            </Typography>
            <Typography sx={{ color: 'var(--game-text-secondary)', maxWidth: 420 }}>
              We couldn't load the subscription plans. Please try again.
            </Typography>
            <GameButton variant="primary" size="md" onClick={() => refetchTiers()}>
              RETRY
            </GameButton>
          </Stack>
        </GameCard>
      </Box>
    )
  }

  const effectiveInterval: BillingInterval = hasYearlyPricing ? billingInterval : 'monthly'
  const currentTierSlug = current?.has_subscription ? current.tier_slug : null
  const periodEnd = formatDate(current?.current_period_end ?? null)

  return (
    <Box sx={{ minHeight: '100vh', py: { xs: 3, md: 6 } }}>
      <Container maxWidth="lg">
        <Stack spacing={4}>
          {/* Header */}
          <Stack spacing={1.5} alignItems="center" sx={{ textAlign: 'center' }}>
            <Typography
              component="h1"
              sx={{
                fontFamily: '"Press Start 2P", monospace',
                fontSize: 'clamp(1.2rem, 4vw, 2rem)',
                color: 'var(--game-primary)',
                letterSpacing: '0.05em',
              }}
            >
              PRICING
            </Typography>
            <Typography sx={{ color: 'var(--game-text-secondary)', maxWidth: 560 }}>
              Pick the plan that fits your ecosystem. Upgrade, downgrade, or cancel any time
              through the billing portal.
            </Typography>
          </Stack>

          {/* Stripe Checkout return banners */}
          {checkoutResult === 'success' && (
            <GameAlert severity="success" title="Subscription activated" dismissible onClose={dismissCheckoutResult}>
              Thanks for subscribing! Your payment went through — it can take a moment for the
              new plan to show up here.
            </GameAlert>
          )}
          {checkoutResult === 'cancelled' && (
            <GameAlert severity="info" title="Checkout cancelled" dismissible onClose={dismissCheckoutResult}>
              No charge was made. You can pick a plan whenever you're ready.
            </GameAlert>
          )}

          {/* Checkout / portal errors */}
          {actionError && (
            <GameAlert severity="error" title="Something went wrong" dismissible onClose={() => setActionError(null)}>
              {actionError}
            </GameAlert>
          )}

          {/* Current plan summary (authenticated members with a subscription) */}
          {current?.has_subscription && (
            <GameCard variant="elevated" size="sm">
              <Stack
                direction={{ xs: 'column', sm: 'row' }}
                spacing={2}
                alignItems={{ xs: 'flex-start', sm: 'center' }}
                justifyContent="space-between"
              >
                <Stack spacing={0.5}>
                  <Stack direction="row" spacing={1} alignItems="center">
                    <Typography sx={{ color: 'var(--game-text-primary)', fontWeight: 600 }}>
                      Current plan: {current.tier_name ?? current.tier_slug}
                    </Typography>
                    {current.status && (
                      <GameChip
                        label={current.status.toUpperCase()}
                        size="small"
                        sx={{ fontSize: '0.6rem' }}
                      />
                    )}
                  </Stack>
                  <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                    {current.canceled_at
                      ? `Cancels at the end of the current period${periodEnd ? ` (${periodEnd})` : ''}.`
                      : periodEnd
                        ? `Renews ${current.billing_interval === 'yearly' ? 'yearly' : 'monthly'} — next billing date ${periodEnd}.`
                        : `Billed ${current.billing_interval === 'yearly' ? 'yearly' : 'monthly'}.`}
                  </Typography>
                </Stack>
                <GameButton
                  variant="secondary"
                  size="md"
                  loading={portalBusy}
                  disabled={portalBusy}
                  onClick={() => void openBillingPortal()}
                >
                  MANAGE BILLING
                </GameButton>
              </Stack>
            </GameCard>
          )}

          {/* Monthly / yearly toggle — only when at least one tier has yearly pricing */}
          {hasYearlyPricing && (
            <Box sx={{ display: 'flex', justifyContent: 'center' }}>
              <GameTabs
                tabs={INTERVAL_TABS}
                value={billingInterval}
                onChange={(value: string) => setBillingInterval(value as BillingInterval)}
                variant="pills"
                agentName="pricing-interval-tabs"
              />
            </Box>
          )}

          {/* Tier grid */}
          {tiers.length === 0 ? (
            <GameCard variant="ghost" size="md">
              <Typography sx={{ color: 'var(--game-text-secondary)', textAlign: 'center' }}>
                No subscription plans are available yet. Check back soon.
              </Typography>
            </GameCard>
          ) : (
            <Grid container spacing={3} justifyContent="center" alignItems="stretch">
              {tiers.map((tier) => {
                const isCurrent = !!currentTierSlug && tier.slug === currentTierSlug
                // Fall back to monthly when this tier has no yearly price.
                const tierInterval: BillingInterval =
                  effectiveInterval === 'yearly' && tier.price_yearly_usd === null
                    ? 'monthly'
                    : effectiveInterval
                const isFree = !tier.is_custom && tier.price_monthly_usd === null && tier.price_yearly_usd === null

                let ctaLabel: string
                let ctaDisabled = false
                let onCtaClick: (() => void) | undefined

                if (isCurrent) {
                  ctaLabel = 'CURRENT PLAN'
                  ctaDisabled = true
                } else if (tier.is_custom) {
                  // Custom/enterprise tiers aren't self-serve purchasable.
                  ctaLabel = 'CONTACT US'
                  ctaDisabled = true
                } else if (isFree) {
                  if (isAuthenticated) {
                    ctaLabel = 'INCLUDED'
                    ctaDisabled = true
                  } else {
                    ctaLabel = 'GET STARTED'
                    onCtaClick = () => navigate('/login')
                  }
                } else if (!isAuthenticated) {
                  ctaLabel = 'SIGN IN TO SUBSCRIBE'
                  onCtaClick = () => navigate('/login')
                } else {
                  ctaLabel = currentTierSlug ? 'SWITCH PLAN' : 'SUBSCRIBE'
                  onCtaClick = () => void startCheckout(tier, tierInterval)
                }

                return (
                  <Grid item xs={12} sm={6} md={3} key={tier.id}>
                    <PricingTierCard
                      tier={tier}
                      billingInterval={tierInterval}
                      isCurrent={isCurrent}
                      ctaLabel={ctaLabel}
                      ctaDisabled={ctaDisabled}
                      ctaBusy={busyTierSlug === tier.slug}
                      onCtaClick={onCtaClick}
                    />
                  </Grid>
                )
              })}
            </Grid>
          )}

          {/* Footnote */}
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', textAlign: 'center' }}
          >
            Payments are processed securely by Stripe. Prices in USD.
            {hasYearlyPricing && billingInterval === 'yearly'
              ? ' Plans without yearly pricing are shown at their monthly rate.'
              : ''}
          </Typography>
        </Stack>
      </Container>
    </Box>
  )
}
