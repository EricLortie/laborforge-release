import React from 'react'
import { Box, Button, Chip, Paper, Tooltip, Typography } from '@mui/material'
import MoneyIcon from '@mui/icons-material/AttachMoney'
import InfoIcon from '@mui/icons-material/Info'
import LockIcon from '@mui/icons-material/Lock'

/**
 * PaymentGateCard
 *
 * Renders a single pay-gate moment inline in a chat message bubble.
 *
 * Two modes share one component:
 *
 * 1. **Placeholder (v1 launch default).** The card is purely
 *    informational: "This action would have cost $X.YY based on Y."
 *    The Acknowledge button is a no-op visual closure — the action
 *    already proceeded server-side. Used so the platform's pay-gate
 *    plumbing ships end-to-end *without* gating any user behaviour
 *    on payment.
 *
 * 2. **Real (Phase 2).** The card offers Continue / Cancel buttons
 *    that POST to ``/api/payment-gates/{request_id}/acknowledge``
 *    (or ``/cancel``). The acknowledge endpoint may itself trigger
 *    a Stripe Checkout redirect; this component doesn't care — it
 *    just hands the action up to a parent ``onAcknowledge`` /
 *    ``onCancel`` callback, defaulting to a fetch against the
 *    standard endpoint.
 *
 * Both modes get the same structured payload from the backend SSE
 * ``payment_gate`` event — the only differentiator is
 * ``placeholder_only`` on the gate dict.
 */

export interface PaymentGateData {
  type?: string
  request_id: string
  amount_cents: number
  currency_code: string
  description?: string | null
  basis?: string | null
  basis_detail?: string | null
  placeholder_only?: boolean
  status?: string
  tool_name?: string | null
  server_name?: string | null
  output_key?: string | null
  expires_at_iso?: string | null
  tags?: string[]
  tool_call_id?: string
  conversation_id?: number
}

export interface PaymentGateCardProps {
  gate: PaymentGateData
  /**
   * Optional override for the acknowledge action. When set, replaces
   * the default fetch to ``POST /api/payment-gates/{id}/acknowledge``.
   * Phase 2 callers may pass a Stripe-Checkout-redirect handler here.
   */
  onAcknowledge?: (gate: PaymentGateData) => void | Promise<void>
  /**
   * Optional override for the cancel action. Defaults to a fetch to
   * ``POST /api/payment-gates/{id}/cancel``.
   */
  onCancel?: (gate: PaymentGateData) => void | Promise<void>
}

const formatAmount = (cents: number, currency: string): string => {
  // Cents-and-currency-code shape. Intl.NumberFormat handles symbol
  // placement, decimal precision (JPY has none, USD has two), and
  // localization out of the box.
  const upper = (currency || 'usd').toUpperCase()
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency: upper,
    }).format((cents || 0) / 100)
  } catch {
    // Unknown currency code — fall back to a plain "N.NN CODE" render.
    return `${((cents || 0) / 100).toFixed(2)} ${upper}`
  }
}

const PaymentGateCard: React.FC<PaymentGateCardProps> = ({
  gate,
  onAcknowledge,
  onCancel,
}) => {
  const [busy, setBusy] = React.useState(false)
  const [decided, setDecided] = React.useState<string | null>(
    gate.status && gate.status !== 'pending' ? gate.status : null,
  )

  const placeholder = !!gate.placeholder_only
  const amount = formatAmount(gate.amount_cents || 0, gate.currency_code || 'usd')
  const basisDetail = gate.basis_detail || gate.basis || 'flat rate'

  // Hint shown above the buttons. Differs between placeholder and
  // real mode so the user knows what their click actually does.
  const subline = placeholder
    ? `This action would have cost ${amount} based on ${basisDetail}. No payment was taken.`
    : `Continue to pay ${amount}. Based on ${basisDetail}.`

  const defaultAcknowledge = async () => {
    if (!gate.request_id) return
    try {
      setBusy(true)
      const res = await fetch(
        `/api/payment-gates/${encodeURIComponent(gate.request_id)}/acknowledge`,
        {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json' },
        },
      )
      if (res.ok) {
        setDecided(
          placeholder ? 'placeholder_acknowledged' : 'paid',
        )
      } else {
        setDecided('errored')
      }
    } catch {
      setDecided('errored')
    } finally {
      setBusy(false)
    }
  }

  const defaultCancel = async () => {
    if (!gate.request_id) return
    try {
      setBusy(true)
      const res = await fetch(
        `/api/payment-gates/${encodeURIComponent(gate.request_id)}/cancel`,
        {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json' },
        },
      )
      if (res.ok) {
        setDecided('cancelled')
      } else {
        setDecided('errored')
      }
    } catch {
      setDecided('errored')
    } finally {
      setBusy(false)
    }
  }

  const handleAcknowledge = async () => {
    if (onAcknowledge) {
      await onAcknowledge(gate)
      setDecided(placeholder ? 'placeholder_acknowledged' : 'paid')
    } else {
      await defaultAcknowledge()
    }
  }

  const handleCancel = async () => {
    if (onCancel) {
      await onCancel(gate)
      setDecided('cancelled')
    } else {
      await defaultCancel()
    }
  }

  return (
    <Paper
      elevation={0}
      sx={{
        p: 1.5,
        mt: 1,
        border: '1px dashed',
        borderColor: placeholder ? 'info.main' : 'warning.main',
        borderRadius: 1.5,
        backgroundColor: placeholder
          ? 'rgba(2, 136, 209, 0.04)'
          : 'rgba(237, 108, 2, 0.05)',
      }}
      data-testid="payment-gate-card"
      data-placeholder={placeholder ? 'true' : 'false'}
      data-request-id={gate.request_id}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
        {placeholder ? (
          <InfoIcon fontSize="small" color="info" />
        ) : (
          <LockIcon fontSize="small" color="warning" />
        )}
        <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
          {placeholder ? 'Payment placeholder' : 'Payment required'}
        </Typography>
        <Chip
          size="small"
          icon={<MoneyIcon fontSize="small" />}
          label={amount}
          color={placeholder ? 'info' : 'warning'}
          sx={{ ml: 'auto' }}
        />
      </Box>

      {gate.description && (
        <Typography variant="body2" sx={{ mb: 0.5 }}>
          {gate.description}
        </Typography>
      )}

      <Typography
        variant="caption"
        color="text.secondary"
        sx={{ display: 'block', mb: 1 }}
      >
        {subline}
      </Typography>

      {/* Tool/provenance row — small, dense, audit-style. */}
      {(gate.tool_name || gate.server_name || gate.basis) && (
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 1 }}>
          {gate.tool_name && (
            <Tooltip title="MCP tool that fired this gate">
              <Chip
                size="small"
                variant="outlined"
                label={`tool: ${gate.tool_name}`}
              />
            </Tooltip>
          )}
          {gate.server_name && (
            <Tooltip title="MCP server hosting the tool">
              <Chip
                size="small"
                variant="outlined"
                label={gate.server_name}
              />
            </Tooltip>
          )}
          {gate.basis && (
            <Tooltip title="How the cost was computed">
              <Chip
                size="small"
                variant="outlined"
                label={`basis: ${gate.basis}`}
              />
            </Tooltip>
          )}
        </Box>
      )}

      {decided ? (
        <Typography
          variant="caption"
          color={decided === 'cancelled' ? 'text.disabled' : 'success.main'}
          sx={{ display: 'block' }}
        >
          {decided === 'placeholder_acknowledged'
            ? 'Acknowledged.'
            : decided === 'paid'
              ? 'Paid.'
              : decided === 'cancelled'
                ? 'Cancelled.'
                : decided === 'errored'
                  ? 'Could not record your choice.'
                  : `Status: ${decided}`}
        </Typography>
      ) : (
        <Box sx={{ display: 'flex', gap: 1 }}>
          <Button
            size="small"
            variant="contained"
            color={placeholder ? 'info' : 'warning'}
            onClick={handleAcknowledge}
            disabled={busy}
          >
            {placeholder ? 'Got it' : `Pay ${amount}`}
          </Button>
          {!placeholder && (
            <Button
              size="small"
              variant="outlined"
              onClick={handleCancel}
              disabled={busy}
            >
              Cancel
            </Button>
          )}
        </Box>
      )}
    </Paper>
  )
}

export default PaymentGateCard
