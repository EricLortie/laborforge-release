/**
 * Donation Checkout Result — post-Stripe-Checkout return banner.
 *
 * The donation checkout service redirects back to the donate page with
 * `?status=success&session_id={CHECKOUT_SESSION_ID}` on payment, or
 * `?status=cancelled` when the donor backs out (see
 * modules/services/donation_checkout_service.py). This renders the matching
 * thank-you / no-charge message, using the ecosystem's configured
 * thank_you_title / thank_you_message when present.
 */
import React from 'react'
import CloseIcon from '@mui/icons-material/Close'
import HeartIcon from '@mui/icons-material/Favorite'
import { Box, IconButton, Stack, Typography, alpha } from '@mui/material'
import { motion } from '../game'

export type DonationCheckoutStatus = 'success' | 'cancelled'

export interface DonationCheckoutResultProps {
  status: DonationCheckoutStatus
  /** DonationConfig.thank_you_title (falls back to a generic title). */
  thankYouTitle?: string | null
  /** DonationConfig.thank_you_message (falls back to a generic message). */
  thankYouMessage?: string | null
  /** Clears the status/session_id query params. */
  onDismiss: () => void
}

const SUCCESS_COLOR = '#FFD700'
const CANCEL_COLOR = '#00F0FF'

export const DonationCheckoutResult: React.FC<DonationCheckoutResultProps> = ({
  status,
  thankYouTitle,
  thankYouMessage,
  onDismiss,
}) => {
  const isSuccess = status === 'success'
  const accent = isSuccess ? SUCCESS_COLOR : CANCEL_COLOR

  const title = isSuccess
    ? thankYouTitle || 'THANK YOU, PLAYER!'
    : 'CHECKOUT CANCELLED'
  const message = isSuccess
    ? thankYouMessage ||
      'Your donation went through — every coin keeps the machines running. A receipt is on its way if you left an email.'
    : 'No charge was made. The coin slot is still here whenever you’re ready.'

  return (
    <Box
      component={motion.div}
      initial={{ opacity: 0, y: -12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      role="status"
      sx={{
        position: 'relative',
        zIndex: 3,
        p: 3,
        borderRadius: '12px',
        border: `2px solid ${alpha(accent, 0.6)}`,
        background: 'rgba(0, 0, 0, 0.55)',
        boxShadow: `0 0 24px ${alpha(accent, 0.35)}`,
      }}
    >
      <IconButton
        aria-label="Dismiss"
        size="small"
        onClick={onDismiss}
        sx={{ position: 'absolute', top: 8, right: 8, color: 'var(--game-text-muted)' }}
      >
        <CloseIcon fontSize="small" />
      </IconButton>

      <Stack spacing={1.5} alignItems="center" sx={{ textAlign: 'center' }}>
        {isSuccess && (
          <HeartIcon sx={{ color: 'var(--game-error, #FF4040)', fontSize: 28 }} />
        )}
        <Typography
          sx={{
            fontFamily: '"Press Start 2P", monospace',
            fontSize: '0.8rem',
            color: accent,
            letterSpacing: '0.1em',
            textShadow: `0 0 10px ${alpha(accent, 0.5)}`,
          }}
        >
          {title}
        </Typography>
        <Typography
          sx={{
            color: 'var(--game-text-secondary)',
            maxWidth: 520,
            whiteSpace: 'pre-line',
          }}
        >
          {message}
        </Typography>
      </Stack>
    </Box>
  )
}

export default DonationCheckoutResult
