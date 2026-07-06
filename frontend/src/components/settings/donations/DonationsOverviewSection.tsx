import { useNavigate } from 'react-router-dom'
import LaunchIcon from '@mui/icons-material/Launch'
import { Box, FormControlLabel, Grid, Switch, Typography } from '@mui/material'
import type { DonationStats } from '../../../api/donations'
import { AuthenticatedSectionCard } from '../../authenticated'
import { GameButton, GameChip } from '../../game'
import {
  type DonationLiveStatus,
  donationLiveStatusColor,
  donationLiveStatusLabel,
  getDonationPreviewPath,
} from './donationsUtils'

interface DonationsOverviewSectionProps {
  isEnabled: boolean
  liveStatus: DonationLiveStatus
  stats: DonationStats | undefined
  ecosystemSlug: string | null | undefined
  ecosystemId: number | null | undefined
  showStripeReadiness: boolean
  secretsSettingsPath: string
  onToggleEnabled: () => void
  togglePending: boolean
}

function StatTile({ label, value }: { label: string; value: string | number }) {
  return (
    <Box
      sx={{
        textAlign: 'center',
        py: 2,
        px: 1,
        borderRadius: 'var(--game-radius-md)',
        border: '1px solid var(--game-border-subtle)',
        bgcolor: 'var(--game-surface-medium)',
      }}
    >
      <Typography
        variant="h5"
        sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)' }}
      >
        {value}
      </Typography>
      <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
        {label}
      </Typography>
    </Box>
  )
}

export default function DonationsOverviewSection({
  isEnabled,
  liveStatus,
  stats,
  ecosystemSlug,
  ecosystemId,
  showStripeReadiness,
  secretsSettingsPath,
  onToggleEnabled,
  togglePending,
}: DonationsOverviewSectionProps) {
  const navigate = useNavigate()
  const previewPath = getDonationPreviewPath(ecosystemSlug, ecosystemId)

  return (
    <>
      <AuthenticatedSectionCard
        title="Donation page"
        description="Enable the public support page and preview how it appears to visitors."
        actions={
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
            <GameChip
              label={donationLiveStatusLabel(liveStatus)}
              size="small"
              color={donationLiveStatusColor(liveStatus)}
            />
            <GameButton
              variant="secondary"
              size="sm"
              startIcon={<LaunchIcon />}
              onClick={() => window.open(previewPath, '_blank', 'noopener,noreferrer')}
            >
              Preview
            </GameButton>
          </Box>
        }
      >
        <Box sx={{ display: 'flex', flexDirection: { xs: 'column', sm: 'row' }, justifyContent: 'space-between', gap: 2 }}>
          <Box sx={{ flex: 1 }}>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 1 }}>
              Public URL:{' '}
              <Typography component="span" sx={{ fontFamily: 'monospace', color: 'var(--game-text-primary)' }}>
                {previewPath}
              </Typography>
            </Typography>
            {liveStatus === 'not_payable' && (
              <Typography variant="body2" sx={{ color: 'var(--game-warning)' }}>
                Donations are enabled but no tier or payment method has a URL yet. Add payment links below to go live.
              </Typography>
            )}
            {liveStatus === 'disabled' && (
              <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                Enable the page, then configure tiers and payment methods with valid URLs.
              </Typography>
            )}
          </Box>
          <FormControlLabel
            control={
              <Switch
                checked={isEnabled}
                onChange={onToggleEnabled}
                disabled={togglePending}
              />
            }
            label={isEnabled ? 'Enabled' : 'Disabled'}
          />
        </Box>
      </AuthenticatedSectionCard>

      {stats && (
        <Grid container spacing={2} sx={{ mb: 3 }}>
          <Grid item xs={6} sm={3}>
            <StatTile label="Total events" value={stats.total_events} />
          </Grid>
          <Grid item xs={6} sm={3}>
            <StatTile label="Donations" value={stats.total_donations} />
          </Grid>
          <Grid item xs={6} sm={3}>
            <StatTile label="Total amount" value={`$${stats.total_amount.toFixed(2)}`} />
          </Grid>
          <Grid item xs={6} sm={3}>
            <StatTile label="Page views" value={stats.event_counts.page_view ?? 0} />
          </Grid>
        </Grid>
      )}

      {showStripeReadiness && (
        <AuthenticatedSectionCard
          title="Stripe checkout readiness"
          description="Dynamic Stripe Checkout uses platform secrets configured outside this page."
          sx={{ mb: 3 }}
        >
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 2 }}>
            To accept card payments through the platform Stripe account, set{' '}
            <Typography component="span" sx={{ fontFamily: 'monospace' }}>
              STRIPE_SECRET_KEY
            </Typography>{' '}
            and register the donation webhook at{' '}
            <Typography component="span" sx={{ fontFamily: 'monospace' }}>
              /api/webhooks/stripe/donation
            </Typography>
            . Tier and custom-amount buttons still need payment URLs unless checkout is wired on the public page.
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <GameButton
              variant="secondary"
              size="sm"
              onClick={() => navigate(secretsSettingsPath)}
            >
              Open secrets settings
            </GameButton>
          </Box>
        </AuthenticatedSectionCard>
      )}
    </>
  )
}
