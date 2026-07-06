import React, { useCallback, useEffect, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import MoneyIcon from '@mui/icons-material/AttachMoney'
import SparkleIcon from '@mui/icons-material/AutoAwesome'
import BoltIcon from '@mui/icons-material/Bolt'
import BitcoinIcon from '@mui/icons-material/CurrencyBitcoin'
import CoffeeIcon from '@mui/icons-material/Coffee'
import CardIcon from '@mui/icons-material/CreditCard'
import HeartIcon from '@mui/icons-material/Favorite'
import GitHubIcon from '@mui/icons-material/GitHub'
import CoinIcon from '@mui/icons-material/LocalAtm'
import RocketIcon from '@mui/icons-material/RocketLaunch'
import StarsIcon from '@mui/icons-material/Stars'
import {
  Box,
  CircularProgress,
  Container,
  Divider,
  Grid,
  InputAdornment,
  Stack,
  TextField,
  Typography,
  alpha
} from '@mui/material'
import { keyframes, styled } from '@mui/material/styles'
import { LinkList } from '../components/links'
import { useQuery } from '@tanstack/react-query'
import {
  DonationTier as APIDonationTier,
  PaymentProvider as APIPaymentProvider,
  PublicCheckoutPayload,
  PublicDonationConfig,
  createCheckoutSession,
  getPublicConfig,
  trackEvent
} from '../api/donations'
import {
  GameButton,
  GameCard,
  GameChip,
  GameTabPanel,
  GameTabs,
  type GameTab,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import { CampaignProgress, CreditsCounter, CryptoAddressCard, DonateKeyCard, DonationCheckoutResult, DonorWall } from '../components/donations'
import { getKeyPoolStatus } from '../api/keyPool'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'

interface InsertTokensPageProps {
  /** When provided, fetches per-tenant donation config instead of platform-level. */
  ecosystemSlug?: string
}
/**
 * Insert Tokens Page
 *
 * Arcade-styled donation page with game theme aesthetics.
 * A simple "Insert Coin to Continue" screen for supporting the project.
 * Fetches configuration from the donations API.
 */

// =============================================================================
// ICON MAPPING
// =============================================================================

const iconMap: Record<string, React.ReactNode> = {
  coin: <CoinIcon />,
  bolt: <BoltIcon />,
  sparkle: <SparkleIcon />,
  rocket: <RocketIcon />,
  stars: <StarsIcon />,
  heart: <HeartIcon />,
  coffee: <CoffeeIcon />,
  money: <MoneyIcon />,
  github: <GitHubIcon />,
  card: <CardIcon />,
}

const getIcon = (iconName: string): React.ReactNode => {
  return iconMap[iconName.toLowerCase()] || <CoinIcon />
}

// =============================================================================
// ANIMATIONS
// =============================================================================

const neonFlicker = keyframes`
  0%, 100% { opacity: 1; text-shadow: 0 0 10px var(--game-warning), 0 0 20px var(--game-warning), 0 0 40px var(--game-warning); }
  41% { opacity: 1; }
  42% { opacity: 0.8; text-shadow: 0 0 5px var(--game-warning); }
  43% { opacity: 1; text-shadow: 0 0 10px var(--game-warning), 0 0 20px var(--game-warning), 0 0 40px var(--game-warning); }
  45% { opacity: 0.3; text-shadow: none; }
  46% { opacity: 1; text-shadow: 0 0 10px var(--game-warning), 0 0 20px var(--game-warning), 0 0 40px var(--game-warning); }
`

const coinSpin = keyframes`
  0% { transform: rotateY(0deg); }
  100% { transform: rotateY(360deg); }
`

const scanLine = keyframes`
  0% { transform: translateY(-100%); }
  100% { transform: translateY(100vh); }
`

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const ArcadeFrame = styled(Box)(({ theme }) => ({
  position: 'relative',
  padding: theme.spacing(4),
  background: `
    linear-gradient(135deg, rgba(20, 15, 35, 0.98) 0%, rgba(10, 8, 20, 0.98) 100%)
  `,
  borderRadius: '24px',
  border: '3px solid',
  borderImage: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-warning) 50%, var(--game-primary) 100%) 1',
  overflow: 'hidden',

  // CRT scan lines
  '&::before': {
    content: '""',
    position: 'absolute',
    inset: 0,
    background: `repeating-linear-gradient(
      0deg,
      transparent,
      transparent 2px,
      rgba(0, 0, 0, 0.1) 2px,
      rgba(0, 0, 0, 0.1) 4px
    )`,
    pointerEvents: 'none',
    zIndex: 1,
  },

  // Moving scan line
  '&::after': {
    content: '""',
    position: 'absolute',
    left: 0,
    right: 0,
    height: '4px',
    background: 'linear-gradient(180deg, transparent, rgba(0, 240, 255, 0.1), transparent)',
    animation: `${scanLine} 8s linear infinite`,
    pointerEvents: 'none',
    zIndex: 2,
  },
}))

const NeonText = styled(Typography)(({ theme }) => ({
  fontFamily: '"Press Start 2P", "Orbitron", monospace',
  fontSize: 'clamp(1.5rem, 5vw, 3rem)',
  color: 'var(--game-warning)',
  textAlign: 'center',
  animation: `${neonFlicker} 3s ease-in-out infinite`,
  letterSpacing: '0.1em',
  textTransform: 'uppercase',
  position: 'relative',
  zIndex: 3,
}))

const Coin = styled(motion.div)<{ $size?: 'sm' | 'md' | 'lg'; $color?: string }>(({ $size = 'md', $color = '#FFD700' }) => {
  const sizes = { sm: 32, md: 48, lg: 64 }
  const size = sizes[$size]

  return {
    width: size,
    height: size,
    borderRadius: '50%',
    background: `linear-gradient(135deg, ${$color} 0%, ${alpha($color, 0.7)} 50%, ${$color} 100%)`,
    border: `3px solid ${alpha($color, 0.8)}`,
    boxShadow: `
      inset 0 -4px 8px rgba(0, 0, 0, 0.3),
      inset 0 4px 8px rgba(255, 255, 255, 0.3),
      0 4px 12px rgba(0, 0, 0, 0.4)
    `,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    fontSize: size * 0.4,
    fontWeight: 'bold',
    color: alpha($color, 0.3),
    fontFamily: '"Press Start 2P", monospace',
    perspective: '100px',
    transformStyle: 'preserve-3d',
  }
})

const TokenCard = styled(GameCard)<{ $tierColor: string }>(({ $tierColor }) => ({
  position: 'relative',
  cursor: 'pointer',
  transition: 'all 0.3s ease',

  '&:hover': {
    transform: 'translateY(-8px) scale(1.02)',
    boxShadow: `0 0 30px ${alpha($tierColor, 0.5)}, 0 20px 40px rgba(0, 0, 0, 0.4)`,

    '& .coin-icon': {
      animation: `${coinSpin} 0.8s ease-in-out`,
    },
  },
}))

const CoinSlot = styled(Box)(({ theme }) => ({
  width: '80px',
  height: '12px',
  background: 'linear-gradient(180deg, #1a1a2e 0%, #0a0a15 100%)',
  borderRadius: '6px',
  border: '2px solid rgba(255, 215, 0, 0.4)',
  boxShadow: 'inset 0 2px 4px rgba(0, 0, 0, 0.8)',
  position: 'relative',

  '&::before': {
    content: '""',
    position: 'absolute',
    top: '50%',
    left: '50%',
    transform: 'translate(-50%, -50%)',
    width: '60%',
    height: '4px',
    background: 'linear-gradient(90deg, transparent, rgba(255, 215, 0, 0.3), transparent)',
    borderRadius: '2px',
  },
}))

const CustomAmountInput = styled(TextField)(({ theme }) => ({
  '& .MuiOutlinedInput-root': {
    fontFamily: '"Orbitron", sans-serif',
    fontSize: '1.2rem',
    color: 'var(--game-text-primary)',
    background: 'rgba(0, 0, 0, 0.4)',
    borderRadius: '8px',
    '& fieldset': {
      borderColor: 'var(--game-border-medium)',
    },
    '&:hover fieldset': {
      borderColor: 'var(--game-primary)',
    },
    '&.Mui-focused fieldset': {
      borderColor: 'var(--game-primary)',
    },
  },
  '& .MuiInputAdornment-root': {
    color: 'var(--game-text-secondary)',
  },
}))

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

// Generate a session ID for anonymous tracking
const getSessionId = (): string => {
  let sessionId = sessionStorage.getItem('donation_session_id')
  if (!sessionId) {
    sessionId = `sess_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`
    sessionStorage.setItem('donation_session_id', sessionId)
  }
  return sessionId
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export default function InsertTokensPage({ ecosystemSlug: ecosystemSlugProp }: InsertTokensPageProps = {}) {
  const [droppingCoin, setDroppingCoin] = useState<number | null>(null)
  const [customAmount, setCustomAmount] = useState<string>('')
  const [konamiActive, setKonamiActive] = useState(false)
  const [konamiIndex, setKonamiIndex] = useState(0)

  // Resolve ecosystem slug from props OR /discover/:ecosystemSlug/support route param.
  // Empty/undefined → platform-level (admin ecosystem fallback in API).
  const routeParams = useParams<{ ecosystemSlug?: string; slug?: string }>()
  const ecosystemSlug = ecosystemSlugProp ?? routeParams.ecosystemSlug ?? routeParams.slug

  // Platform donate surface (admin ecosystem) vs a tenant page. Dynamic Stripe
  // Checkout runs for the PLATFORM only (launch guardrail) — tenant donations
  // route to their own external payment_url until per-tenant Stripe lands.
  const isPlatform = !ecosystemSlug || ecosystemSlug === 'admin'
  const [checkoutBusy, setCheckoutBusy] = useState(false)
  const [checkoutError, setCheckoutError] = useState<string | null>(null)

  // Konami code: ↑↑↓↓←→←→BA
  const konamiCode = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'KeyB', 'KeyA']

  // Fetch donation config from API
  const { data: donationConfig, isLoading, error } = useQuery<PublicDonationConfig | null>({
    queryKey: ['donations', 'public-config', ecosystemSlug ?? null],
    queryFn: () => getPublicConfig(ecosystemSlug),
    staleTime: 5 * 60 * 1000, // 5 minutes
    retry: 2,
  })
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  usePublicPageSeo({
    title: 'Donate',
    description:
      'Support LaborForge — fund infrastructure and LLM tokens with a card, donate a spare API key to the shared pool, or send crypto directly.',
  })

  // Page-level key-pool status — gates whether the "Key" tab appears. Shares
  // DonateKeyCard's query key, so this does not double-fetch.
  const { data: keyPoolStatus } = useQuery({
    queryKey: ['key-pool', 'status', ecosystemSlug ?? null],
    queryFn: () => getKeyPoolStatus(ecosystemSlug),
    staleTime: 5 * 60 * 1000,
    retry: 1,
  })

  // Which contribution method is shown. Deep-linkable via ?tab=money|key|crypto.
  const [searchParams, setSearchParams] = useSearchParams()
  const [activeTab, setActiveTab] = useState<string>(searchParams.get('tab') || 'money')

  // Post-checkout return from Stripe. The checkout service redirects back to
  // this page with ?status=success&session_id=... or ?status=cancelled (see
  // modules/services/donation_checkout_service.py).
  const rawStatus = searchParams.get('status')
  const checkoutStatus: 'success' | 'cancelled' | null =
    rawStatus === 'success' ? 'success'
    : rawStatus === 'cancelled' || rawStatus === 'canceled' ? 'cancelled'
    : null
  const dismissCheckoutStatus = useCallback(() => {
    const next = new URLSearchParams(searchParams)
    next.delete('status')
    next.delete('session_id')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams])

  // Track the checkout return once (settlement itself is recorded by the
  // Stripe webhook — this is just funnel analytics).
  useEffect(() => {
    if (!checkoutStatus) return
    trackEvent(
      {
        event_type: checkoutStatus === 'success' ? 'checkout_success' : 'checkout_cancelled',
        session_id: getSessionId(),
      },
      ecosystemSlug,
    ).catch(() => {})
  }, [checkoutStatus, ecosystemSlug])

  // Track page view on mount
  useEffect(() => {
    trackEvent(
      {
        event_type: 'page_view',
        session_id: getSessionId(),
        referrer: document.referrer || undefined,
      },
      ecosystemSlug,
    ).catch(() => {
      // Silent fail - analytics shouldn't break the page
    })
  }, [ecosystemSlug])

  // Konami code handler
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.code === konamiCode[konamiIndex]) {
        const nextIndex = konamiIndex + 1
        if (nextIndex === konamiCode.length) {
          setKonamiActive(true)
          setKonamiIndex(0)
        } else {
          setKonamiIndex(nextIndex)
        }
      } else {
        setKonamiIndex(0)
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [konamiIndex])

  // Create a Stripe Checkout session and redirect the browser to the hosted
  // page. Used for the platform donate surface when a tier/amount has no
  // external payment_url. Stripe POSTs to /api/webhooks/stripe/donation on
  // settlement.
  const startCheckout = useCallback(async (payload: PublicCheckoutPayload) => {
    setCheckoutBusy(true)
    setCheckoutError(null)
    try {
      // Return to this exact page after Stripe (covers /donate and the
      // /discover/:slug/donate variants). The backend rejects foreign hosts
      // and falls back to its own default landing, so this is best-effort.
      const returnBase = `${window.location.origin}${window.location.pathname}`
      const result = await createCheckoutSession(
        {
          success_url: `${returnBase}?status=success&session_id={CHECKOUT_SESSION_ID}`,
          cancel_url: `${returnBase}?status=cancelled`,
          ...payload,
        },
        ecosystemSlug,
      )
      window.location.href = result.checkout_url
    } catch {
      setCheckoutError('Could not start checkout. Please try again in a moment.')
      setCheckoutBusy(false)
    }
  }, [ecosystemSlug])

  const handleTierClick = useCallback((tier: APIDonationTier) => {
    setDroppingCoin(tier.id)
    setCheckoutError(null)

    // Track the click
    trackEvent(
      {
        event_type: 'tier_click',
        tier_id: tier.id,
        session_id: getSessionId(),
      },
      ecosystemSlug,
    ).catch(() => {})

    // Route to payment after the coin-drop animation.
    setTimeout(() => {
      setDroppingCoin(null)
      // 1) An explicit external Payment Link / Ko-fi URL always wins.
      if (tier.payment_url) {
        window.open(tier.payment_url, '_blank', 'noopener,noreferrer')
        return
      }
      // 2) Platform only: fall back to dynamic Stripe Checkout.
      if (isPlatform) {
        void startCheckout({ tier_slug: tier.slug })
        return
      }
      // 3) Tenant tier with no link configured yet.
      setCheckoutError('This option isn’t available yet — try another below.')
    }, 800)
  }, [ecosystemSlug, isPlatform, startCheckout])

  const handleProviderClick = useCallback((provider: APIPaymentProvider, amount?: number) => {
    // Track the click
    trackEvent(
      {
        event_type: 'provider_click',
        provider_id: provider.id,
        session_id: getSessionId(),
        event_metadata: amount ? { custom_amount: amount } : undefined,
      },
      ecosystemSlug,
    ).catch(() => {})

    if (provider.payment_url) {
      // If custom amount, try to append to URL if provider supports it
      let url = provider.payment_url
      if (amount && amount > 0) {
        // Ko-fi and similar platforms often support amount query params
        const separator = url.includes('?') ? '&' : '?'
        url = `${url}${separator}amount=${amount}`
      }
      window.open(url, '_blank', 'noopener,noreferrer')
    }
  }, [ecosystemSlug])

  const handleCustomAmountSubmit = useCallback(() => {
    const amount = parseFloat(customAmount)
    if (isNaN(amount) || amount < 1) return

    trackEvent(
      {
        event_type: 'custom_amount_click',
        session_id: getSessionId(),
        event_metadata: { amount },
      },
      ecosystemSlug,
    ).catch(() => {})

    // Platform: dynamic Stripe Checkout with the custom amount.
    if (isPlatform) {
      void startCheckout({ amount_cents: Math.round(amount * 100) })
      return
    }
    // Tenant: hand off to the first external provider that takes an amount param.
    const external = (donationConfig?.providers || []).find((p) => p.payment_url)
    if (external?.payment_url) {
      const url = external.payment_url
      const separator = url.includes('?') ? '&' : '?'
      window.open(`${url}${separator}amount=${amount}`, '_blank', 'noopener,noreferrer')
    } else {
      setCheckoutError('Custom amounts aren’t available yet.')
    }
  }, [customAmount, donationConfig, ecosystemSlug, isPlatform, startCheckout])

  // Loading state
  if (isLoading) {
    return (
      <Box sx={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'radial-gradient(ellipse at center, rgba(20, 15, 40, 1) 0%, rgba(5, 3, 15, 1) 100%)',
      }}>
        <Stack spacing={3} alignItems="center">
          <CircularProgress sx={{ color: 'var(--game-primary)' }} />
          <Typography sx={{ fontFamily: '"Press Start 2P", monospace', fontSize: '0.7rem', color: 'var(--game-text-muted)' }}>
            LOADING...
          </Typography>
        </Stack>
      </Box>
    )
  }

  // Error or disabled state
  if (error || !donationConfig) {
    return (
      <Box sx={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'radial-gradient(ellipse at center, rgba(20, 15, 40, 1) 0%, rgba(5, 3, 15, 1) 100%)',
      }}>
        <GameCard variant="elevated" size="lg">
          <Stack spacing={3} alignItems="center" sx={{ textAlign: 'center' }}>
            <Typography sx={{ fontFamily: '"Press Start 2P", monospace', fontSize: '1rem', color: 'var(--game-warning)' }}>
              SYSTEM OFFLINE
            </Typography>
            <Typography sx={{ color: 'var(--game-text-secondary)', maxWidth: 400 }}>
              The donation system is currently unavailable. Please check back later.
            </Typography>
          </Stack>
        </GameCard>
      </Box>
    )
  }

  const { config, tiers, providers } = donationConfig
  // Launch renders one-time tiers only (recurring donations deferred — see
  // docs/architecture/PAYMENTS_GO_LIVE_PLAN.md decision D5).
  const visibleTiers = tiers.filter((t) => (t.recurrence_interval ?? 'once') === 'once')
  // The "support via" row is for external links; a provider with no payment_url
  // (e.g. the platform Stripe row, which drives the tier buttons instead) can't
  // be opened — don't render a dead button for it.
  const externalProviders = providers.filter((p) => p.payment_url)

  // Tabs are the "ways to give". Money is always present; Key only when the
  // ecosystem's donated-key pool is enabled. (Crypto is added in the next slice.)
  const keyPoolEnabled = !!keyPoolStatus?.enabled
  const cryptoAddresses = donationConfig.crypto_addresses ?? []
  // Ecosystem "ways to support" links (Ko-fi, Patreon, Open Collective, …),
  // modeled as entity_links and rendered via the shared LinkList.
  const supportLinks = donationConfig.support_links ?? []
  const contributionTabs: GameTab[] = [
    { value: 'money', label: 'Money', icon: <CoinIcon /> },
    ...(keyPoolEnabled ? [{ value: 'key', label: 'LLM Key', icon: <BoltIcon /> }] : []),
    ...(cryptoAddresses.length > 0 ? [{ value: 'crypto', label: 'Crypto', icon: <BitcoinIcon /> }] : []),
  ]

  return (
    <Box sx={{
      minHeight: '100vh',
      py: { xs: 2, md: 4 },
      background: 'radial-gradient(ellipse at center, rgba(20, 15, 40, 1) 0%, rgba(5, 3, 15, 1) 100%)',
    }}>
      <Container maxWidth="lg">
        <Stack spacing={4} alignItems="center">
          {/* Arcade Cabinet Frame */}
          <ArcadeFrame
            component={motion.div}
            initial={{ opacity: 0, y: 30 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6 }}
            sx={{ width: '100%' }}
          >
            {/* Header with flashing INSERT COIN */}
            <Stack spacing={3} alignItems="center" sx={{ mb: 4, position: 'relative', zIndex: 3 }}>
              {/* Decorative coins */}
              <Stack direction="row" spacing={2} sx={{ mb: 2 }}>
                {[0, 1, 2].map((i) => (
                  <Coin
                    key={i}
                    $size="sm"
                    $color={config.theme_color || '#FFD700'}
                    initial={{ y: -100, opacity: 0, rotate: 0 }}
                    animate={{ y: 0, opacity: 1, rotate: 720 }}
                    transition={{ delay: 0.3 + i * 0.15, duration: 0.8, type: 'spring' }}
                  />
                ))}
              </Stack>

              <NeonText>{config.header_text}</NeonText>

              <CoinSlot />

              {/* Arcade subheader — "INSERT COINS … TO CONTINUE" */}
              <Box sx={{ textAlign: 'center' }}>
                <Typography
                  sx={{
                    fontFamily: '"Press Start 2P", monospace',
                    fontSize: '0.85rem',
                    color: 'var(--game-primary)',
                    letterSpacing: '0.2em',
                  }}
                >
                  TO CONTINUE
                </Typography>
                {config.show_countdown && (
                  <Typography
                    component={motion.div}
                    animate={{ opacity: [1, 0.3, 1] }}
                    transition={{ duration: 1.5, repeat: Infinity }}
                    sx={{
                      fontFamily: '"Press Start 2P", monospace',
                      fontSize: '0.6rem',
                      color: 'var(--game-text-muted)',
                      mt: 1,
                    }}
                  >
                    9... 8... 7...
                  </Typography>
                )}
              </Box>

              {config.subheader_text && (
                <Typography
                  variant="h6"
                  sx={{
                    color: 'var(--game-text-secondary)',
                    fontFamily: '"Rajdhani", sans-serif',
                    textAlign: 'center',
                    letterSpacing: '0.05em',
                    maxWidth: '600px',
                  }}
                >
                  {config.subheader_text}
                </Typography>
              )}

              {/* Live credits remaining (platform burn rate / tenant raised total).
                  Toggleable via DonationConfig.show_credit_counter. */}
              {config.show_credit_counter && (
                <CreditsCounter ecosystemSlug={ecosystemSlug} />
              )}
            </Stack>

            {/* Post-checkout thank-you / cancelled banner (?status=success|cancelled) */}
            {checkoutStatus && (
              <Box sx={{ mt: 2, mb: 3, position: 'relative', zIndex: 3 }}>
                <DonationCheckoutResult
                  status={checkoutStatus}
                  thankYouTitle={config.thank_you_title}
                  thankYouMessage={config.thank_you_message}
                  onDismiss={dismissCheckoutStatus}
                />
              </Box>
            )}

            {/* Active campaign progress bar (auto-loads first active campaign for this ecosystem) */}
            <Box sx={{ mt: 2, mb: 3, position: 'relative', zIndex: 3 }}>
              <CampaignProgress ecosystemSlug={ecosystemSlug} />
            </Box>

            {/* Checkout error (Stripe session couldn't be created, option unavailable, etc.) */}
            {!!checkoutError && (
              <Box sx={{ textAlign: 'center', mb: 2, position: 'relative', zIndex: 3 }}>
                <Typography
                  sx={{
                    fontFamily: '"Rajdhani", sans-serif',
                    color: 'var(--game-warning)',
                    fontSize: '0.95rem',
                  }}
                >
                  {checkoutError}
                </Typography>
              </Box>
            )}

            {/* Ways to give — tabbed contribution methods */}
            <Box sx={{ mb: 3, position: 'relative', zIndex: 3 }}>
              <GameTabs
                tabs={contributionTabs}
                value={activeTab}
                onChange={setActiveTab}
                variant="pills"
                fullWidth
                glowColor={config.theme_color || undefined}
                agentName="contribution-method-tabs"
              />
            </Box>

            <GameTabPanel value="money" selectedValue={activeTab}>
            {/* Donation Tiers */}
            <Box
              component={motion.div}
              variants={staggerContainerVariants}
              initial="hidden"
              animate="visible"
              sx={{ position: 'relative', zIndex: 3 }}
            >
              <Grid container spacing={2} justifyContent="center">
                {visibleTiers.map((tier) => (
                  <Grid item xs={12} sm={6} md={3} key={tier.id}>
                    <motion.div variants={staggerItemVariants}>
                      <TokenCard
                        $tierColor={tier.color}
                        variant="elevated"
                        size="md"
                        glowColor={tier.color}
                        glowIntensity={tier.is_popular ? 'intense' : 'subtle'}
                        animatedBorder={tier.is_popular}
                        onClick={() => handleTierClick(tier)}
                        sx={{
                          height: '100%',
                          display: 'flex',
                          flexDirection: 'column',
                        }}
                      >
                        {/* Popular badge */}
                        {tier.is_popular && (
                          <GameChip
                            label="POPULAR"
                            size="small"
                            sx={{
                              position: 'absolute',
                              top: -10,
                              right: 10,
                              background: `linear-gradient(135deg, ${tier.color} 0%, ${alpha(tier.color, 0.7)} 100%)`,
                              color: '#000',
                              fontFamily: '"Press Start 2P", monospace',
                              fontSize: '0.5rem',
                              fontWeight: 'bold',
                              zIndex: 4,
                            }}
                          />
                        )}

                        <Stack spacing={2} alignItems="center" sx={{ flex: 1, pt: tier.is_popular ? 1 : 0 }}>
                          {/* Animated coin */}
                          <Box sx={{ position: 'relative' }}>
                            <Coin
                              className="coin-icon"
                              $size="lg"
                              $color={tier.color}
                              initial={droppingCoin === tier.id ? { y: -50, opacity: 0 } : {}}
                              animate={droppingCoin === tier.id ? { y: 0, opacity: 1 } : {}}
                              transition={{ type: 'spring', stiffness: 300 }}
                            >
                              {getIcon(tier.icon)}
                            </Coin>
                          </Box>

                          {/* Tier info */}
                          <Typography
                            sx={{
                              fontFamily: '"Press Start 2P", monospace',
                              fontSize: '0.65rem',
                              color: tier.color,
                              textAlign: 'center',
                              textShadow: `0 0 10px ${alpha(tier.color, 0.5)}`,
                            }}
                          >
                            {tier.name}
                          </Typography>

                          <Typography
                            sx={{
                              fontFamily: '"Orbitron", sans-serif',
                              fontSize: '1.8rem',
                              fontWeight: 'bold',
                              color: 'var(--game-text-primary)',
                            }}
                          >
                            ${tier.amount}
                          </Typography>

                          {tier.description && (
                            <Typography
                              variant="body2"
                              sx={{
                                color: 'var(--game-text-secondary)',
                                textAlign: 'center',
                                fontSize: '0.8rem',
                              }}
                            >
                              {tier.description}
                            </Typography>
                          )}
                        </Stack>
                      </TokenCard>
                    </motion.div>
                  </Grid>
                ))}
              </Grid>
            </Box>

            {/* Custom Amount Section */}
            <Box sx={{ mt: 4, position: 'relative', zIndex: 3 }}>
              <Divider sx={{ mb: 3, borderColor: 'var(--game-border-subtle)' }} />

              <Stack spacing={2} alignItems="center">
                <Typography
                  sx={{
                    fontFamily: '"Press Start 2P", monospace',
                    fontSize: '0.6rem',
                    color: 'var(--game-text-muted)',
                    textAlign: 'center',
                  }}
                >
                  OR CHOOSE YOUR OWN AMOUNT
                </Typography>

                <Stack direction="row" spacing={2} alignItems="center">
                  <CustomAmountInput
                    type="number"
                    placeholder="10"
                    value={customAmount}
                    onChange={(e) => setCustomAmount(e.target.value)}
                    InputProps={{
                      startAdornment: <InputAdornment position="start">$</InputAdornment>,
                    }}
                    inputProps={{ min: 1, step: 1 }}
                    sx={{ width: 120 }}
                  />
                  <GameButton
                    variant="primary"
                    size="md"
                    onClick={handleCustomAmountSubmit}
                    loading={checkoutBusy}
                    disabled={!customAmount || parseFloat(customAmount) < 1 || checkoutBusy}
                  >
                    DONATE
                  </GameButton>
                </Stack>
              </Stack>
            </Box>

            {/* Other ways to support: entity_link crowdfunding/tip links
                (rendered as cards) + any legacy external PaymentProvider links. */}
            {(supportLinks.length > 0 || externalProviders.length > 0) && (
              <>
                <Divider sx={{ my: 4, borderColor: 'var(--game-border-subtle)', position: 'relative', zIndex: 3 }} />

                <Box sx={{ position: 'relative', zIndex: 3 }}>
                  <Typography
                    sx={{
                      fontFamily: '"Press Start 2P", monospace',
                      fontSize: '0.6rem',
                      color: 'var(--game-text-muted)',
                      textAlign: 'center',
                      mb: 2,
                    }}
                  >
                    SUPPORT VIA
                  </Typography>

                  {supportLinks.length > 0 && (
                    <Box sx={{ maxWidth: 480, mx: 'auto', mb: externalProviders.length > 0 ? 2 : 0 }}>
                      <LinkList links={supportLinks} mode="cards" />
                    </Box>
                  )}

                  {externalProviders.length > 0 && (
                    <Stack
                      direction={{ xs: 'column', sm: 'row' }}
                      spacing={2}
                      justifyContent="center"
                      alignItems="center"
                    >
                      {externalProviders.map((provider) => (
                        <GameButton
                          key={provider.id}
                          variant="secondary"
                          size="md"
                          startIcon={getIcon(provider.icon || 'card')}
                          glowColor={provider.color || undefined}
                          onClick={() => handleProviderClick(provider)}
                        >
                          {provider.button_text || provider.name}
                        </GameButton>
                      ))}
                    </Stack>
                  )}
                </Box>
              </>
            )}

            </GameTabPanel>

            <GameTabPanel value="key" selectedValue={activeTab}>
              {/* Donate-a-key — power the shared LLM fallback pool. Self-gates on
                  the ecosystem's donated_keys toggle; renders nothing when off. */}
              <DonateKeyCard ecosystemSlug={ecosystemSlug} />
            </GameTabPanel>

            <GameTabPanel value="crypto" selectedValue={activeTab}>
              <Stack spacing={2} sx={{ position: 'relative', zIndex: 3 }}>
                <Typography
                  sx={{
                    fontFamily: '"Rajdhani", sans-serif',
                    color: 'var(--game-text-secondary)',
                    textAlign: 'center',
                  }}
                >
                  Send directly — no card, no middleman. Goes straight to the project wallet.
                </Typography>
                {cryptoAddresses.map((addr) => (
                  <CryptoAddressCard
                    key={addr.id}
                    name={addr.name}
                    walletAddress={addr.wallet_address}
                    qrCodeUri={addr.qr_code_uri}
                    chain={addr.wallet_chain}
                    color={addr.color}
                  />
                ))}
              </Stack>
            </GameTabPanel>

            {/* High-score donor wall — only renders when there are public donors */}
            <Box sx={{ mt: 4, position: 'relative', zIndex: 3 }}>
              <DonorWall ecosystemSlug={ecosystemSlug} order="amount" limit={20} />
            </Box>
          </ArcadeFrame>

          {/* About section */}
          <GameCard
            variant="ghost"
            size="sm"
            component={motion.div}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 0.8 }}
          >
            <Stack spacing={2} alignItems="center" sx={{ textAlign: 'center' }}>
              <Stack direction="row" spacing={1} alignItems="center">
                <HeartIcon sx={{ color: 'var(--game-error)', fontSize: 20 }} />
                <Typography
                  sx={{
                    fontFamily: '"Rajdhani", sans-serif',
                    fontWeight: 600,
                    color: 'var(--game-text-primary)',
                  }}
                >
                  About This Project
                </Typography>
              </Stack>

              {config.disclaimer_text && (
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-secondary)',
                    maxWidth: '600px',
                    lineHeight: 1.6,
                    whiteSpace: 'pre-line',
                  }}
                >
                  {config.disclaimer_text}
                </Typography>
              )}

              <Typography
                variant="caption"
                sx={{
                  color: 'var(--game-text-muted)',
                  fontStyle: 'italic',
                }}
              >
                Thank you for supporting open AI experimentation.
              </Typography>

              {/* Easter egg hint */}
              <Typography
                component={motion.div}
                initial={{ opacity: 0 }}
                animate={{ opacity: konamiActive ? 1 : 0.5 }}
                transition={{ delay: 2 }}
                sx={{
                  fontFamily: '"Press Start 2P", monospace',
                  fontSize: '0.5rem',
                  color: konamiActive ? 'var(--game-warning)' : 'var(--game-text-muted)',
                  mt: 2,
                }}
              >
                {konamiActive ? '30 EXTRA LIVES!' : '\u2191\u2191\u2193\u2193\u2190\u2192\u2190\u2192BA START'}
              </Typography>
            </Stack>
          </GameCard>
        </Stack>
      </Container>
    </Box>
  )
}
