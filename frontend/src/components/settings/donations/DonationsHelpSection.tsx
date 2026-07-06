import React from 'react'
import { Typography } from '@mui/material'
import { AuthenticatedSectionCard } from '../../authenticated'
import { GameAccordion } from '../../game'

export default function DonationsHelpSection() {
  return (
    <AuthenticatedSectionCard title="Operator notes" sx={{ mb: 3 }}>
      <GameAccordion label="How donations work on LaborForge" defaultExpanded={false}>
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 1.5 }}>
          Tenant ecosystems should use external payment URLs (Ko-fi, GitHub Sponsors, PayPal, or a
          Stripe Payment Link under the tenant&apos;s own account). The public page sends donors
          directly to those links.
        </Typography>
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 1.5 }}>
          The platform admin ecosystem can additionally use dynamic Stripe Checkout when{' '}
          <Typography component="span" sx={{ fontFamily: 'monospace' }}>
            STRIPE_SECRET_KEY
          </Typography>{' '}
          and the donation webhook are configured via secrets settings. See{' '}
          <Typography component="span" sx={{ fontFamily: 'monospace' }}>
            docs/runbooks/STRIPE_KEY_ROTATION.md
          </Typography>{' '}
          and{' '}
          <Typography component="span" sx={{ fontFamily: 'monospace' }}>
            docs/runbooks/DONATION_OPS.md
          </Typography>{' '}
          in the repository for operator workflows.
        </Typography>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
          Tier clicks and custom amounts require a payment URL today unless the public page is wired
          to the checkout API.
        </Typography>
      </GameAccordion>
    </AuthenticatedSectionCard>
  )
}
