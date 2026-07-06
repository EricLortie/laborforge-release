import React, { forwardRef } from 'react'
import TopupCreditsIcon from '@mui/icons-material/AccountBalanceWallet'
import ContactOperatorIcon from '@mui/icons-material/AdminPanelSettings'
import RunSyncIcon from '@mui/icons-material/AutorenewRounded'
import ReconfigureIcon from '@mui/icons-material/Build'
import ClearCacheIcon from '@mui/icons-material/CleaningServices'
import ReenableIcon from '@mui/icons-material/PowerSettingsNew'
import RestartIcon from '@mui/icons-material/RestartAlt'
import ResetBreakerIcon from '@mui/icons-material/RotateLeft'
import { GameButton } from '.'
import type { GameButtonProps } from './GameButton'

/**
 * RecoveryActionInline — recovery-action button surface on a degraded entity.
 *
 * The point of this primitive is to let any degraded surface (an
 * agent card, an ecosystem detail page, an operator queue row) drop in
 * one of these and have the recovery button match the rest of the game
 * library while exposing one consistent vocabulary of recovery actions
 * across the platform.
 *
 * This PR ships the component shape only — no backend wiring. Phase 6.7
 * connects ``action`` keys to the actual recovery endpoints
 * (``record_probe_result``, ``DegradationActionService.reset_breaker``,
 * the credit top-up flow, etc.). Until then this is a UI primitive that
 * fires ``onClick``; integrations choose what that means.
 */

// =============================================================================
// TYPES
// =============================================================================

/**
 * Recovery action vocabulary.
 *
 * Each key maps to a known operator-facing recovery flow. Adding a new
 * value here is a deliberate decision — the goal is one canonical list,
 * not a free-form string field.
 *
 * Mapping (Phase 6.7 wiring targets):
 * - ``run_sync`` → kick a ``ProviderModelSnapshot`` catalog sync for the
 *   degraded provider (resolves ``providers.agent_model_catalog_missing``
 *   integrity failures).
 * - ``reset_breaker`` → close an open / half-open circuit breaker via
 *   ``ProviderHealthService`` (or surface the existing degradation
 *   recovery panel button).
 * - ``topup_credits`` → open the credit top-up flow for the ecosystem
 *   (resolves graceful-paused agents on credit-zero ecosystems).
 * - ``reenable`` → flip ``is_active=True`` on an entity that was paused
 *   by the integrity system, after the underlying issue is fixed.
 * - ``reconfigure`` → jump to the editor for an entity that needs a
 *   structural change (e.g. swap the model id on a broken agent).
 * - ``restart`` → restart a long-running worker / sidecar / scheduler.
 * - ``clear_cache`` → flush a per-ecosystem cache (e.g. credentials,
 *   provider catalog) that's gone stale.
 * - ``contact_operator`` → escalate to ``RequiresOperatorAction`` queue;
 *   not actually a recovery, but the right CTA when no auto-action
 *   exists.
 */
export type RecoveryActionKey =
  | 'run_sync'
  | 'reset_breaker'
  | 'topup_credits'
  | 'reenable'
  | 'reconfigure'
  | 'restart'
  | 'clear_cache'
  | 'contact_operator'

export type RecoveryActionSize = 'sm' | 'md' | 'lg'

export interface RecoveryActionInlineProps {
  /** Which recovery action this button represents */
  action: RecoveryActionKey
  /** Click handler — called when the user invokes the action */
  onClick?: () => void | Promise<void>
  /** Override the default button label */
  label?: string
  /** Override the default leading icon */
  icon?: React.ReactNode
  /** Loading state — disables the button and shows a spinner */
  loading?: boolean
  /** Disabled state */
  disabled?: boolean
  /** Size */
  size?: RecoveryActionSize
  /** Override the default visual variant. Defaults match action severity. */
  variant?: GameButtonProps['variant']
  /** Make the button full-width */
  fullWidth?: boolean
  /** Additional className */
  className?: string

  // Agent accessibility props
  agentId?: string
  agentAction?: string
}

// =============================================================================
// ACTION CONFIG
// =============================================================================

interface ActionConfig {
  /** Default visible label (verb-first, imperative) */
  label: string
  /** Default leading icon */
  icon: React.ComponentType<{ fontSize?: 'inherit' | 'small' | 'medium' | 'large' }>
  /** Default game-button variant — drives color tone */
  variant: GameButtonProps['variant']
}

const actionConfig: Record<RecoveryActionKey, ActionConfig> = {
  run_sync: {
    label: 'Run sync',
    icon: RunSyncIcon,
    variant: 'primary',
  },
  reset_breaker: {
    label: 'Reset breaker',
    icon: ResetBreakerIcon,
    variant: 'secondary',
  },
  topup_credits: {
    label: 'Top up credits',
    icon: TopupCreditsIcon,
    variant: 'primary',
  },
  reenable: {
    label: 'Re-enable',
    icon: ReenableIcon,
    variant: 'success',
  },
  reconfigure: {
    label: 'Reconfigure',
    icon: ReconfigureIcon,
    variant: 'secondary',
  },
  restart: {
    label: 'Restart',
    icon: RestartIcon,
    variant: 'secondary',
  },
  clear_cache: {
    label: 'Clear cache',
    icon: ClearCacheIcon,
    variant: 'ghost',
  },
  contact_operator: {
    label: 'Escalate to operator',
    icon: ContactOperatorIcon,
    variant: 'danger',
  },
}

// =============================================================================
// COMPONENT
// =============================================================================

export const RecoveryActionInline = forwardRef<
  HTMLButtonElement,
  RecoveryActionInlineProps
>(function RecoveryActionInline(
  {
    action,
    onClick,
    label,
    icon,
    loading = false,
    disabled = false,
    size = 'sm',
    variant,
    fullWidth = false,
    className,
    agentId,
    agentAction,
  },
  ref,
) {
  const config = actionConfig[action]
  const displayLabel = label ?? config.label
  const IconComponent = config.icon
  const startIcon = icon ?? <IconComponent fontSize="small" />

  return (
    <GameButton
      ref={ref}
      variant={variant ?? config.variant}
      size={size}
      loading={loading}
      disabled={disabled}
      fullWidth={fullWidth}
      startIcon={startIcon}
      onClick={onClick}
      className={className}
      agentId={agentId}
      agentAction={agentAction ?? action}
      agentContext={{ recoveryAction: action }}
      data-game-component="recovery-action-inline"
      data-action={action}
    >
      {displayLabel}
    </GameButton>
  )
})

export default RecoveryActionInline
