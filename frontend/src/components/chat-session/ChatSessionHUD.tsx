import AttachMoneyIcon from '@mui/icons-material/AttachMoney'
import InfoIcon from '@mui/icons-material/Info'
import RateLimitedIcon from '@mui/icons-material/Speed'
import TokenIcon from '@mui/icons-material/Token'
import { Box, LinearProgress, Typography } from '@mui/material'
import React, { useMemo } from 'react'
import type {
  ChatSessionHUD as ChatSessionHUDPayload,
  ChatSessionHUDCost,
} from '../../types/chatSessionHud'
import { GameChip, GameTooltip, GameStatusDot } from '../game'

export type ChatSessionHUDVariant = 'compact' | 'footer' | 'expanded'

export interface ChatSessionHUDProps {
  hud: ChatSessionHUDPayload | null
  isLoading?: boolean
  variant?: ChatSessionHUDVariant
  className?: string
}

function formatQuotaLabel(hud: ChatSessionHUDPayload): string {
  const { chat_quota: q } = hud
  if (q.rate_limited) return 'Rate limited'
  if (q.remaining != null && q.limit_per_hour > 0) {
    return `${q.remaining}/${q.limit_per_hour}`
  }
  if (q.policy === 'rate_limited' && q.limit_per_hour > 0) {
    return `${q.limit_per_hour}/hr`
  }
  return q.policy.replace(/_/g, ' ')
}

function quotaTooltip(hud: ChatSessionHUDPayload): string {
  const { chat_quota: q } = hud
  if (q.rate_limited) {
    const reset = q.resets_at ? ` Resets ${new Date(q.resets_at).toLocaleTimeString()}.` : ''
    return `Rate limit reached.${reset}`
  }
  const parts: string[] = []
  if (q.remaining != null) parts.push(`${q.remaining} messages remaining this hour`)
  if (q.limit_per_day > 0) parts.push(`${q.limit_per_day}/day cap`)
  return parts.length > 0 ? parts.join('. ') : 'Chat quota'
}

function formatCost(cost: ChatSessionHUDCost): string {
  const v = cost.total_cost_usd
  if (v == null) return '—'
  // A leading ~ when the figure isn't an exact metered total.
  const approx = cost.pricing_status === 'known' ? '' : '~'
  const formatted = v >= 0.01 ? `$${v.toFixed(2)}` : `$${v.toPrecision(2)}`
  return `${approx}${formatted}`
}

function costTooltip(cost: ChatSessionHUDCost): string {
  if (cost.total_cost_usd == null) return 'Conversation cost unavailable (no pricing for the models used).'
  const basis = cost.source === 'cost_records' ? 'metered' : 'estimated from token counts'
  const unpriced = cost.unknown_count > 0 ? ` ${cost.unknown_count} call(s) had no pricing.` : ''
  return `Conversation cost so far — ${basis} (${cost.pricing_status}).${unpriced}`
}

export function ChatSessionHUD({
  hud,
  isLoading = false,
  variant = 'compact',
  className,
}: ChatSessionHUDProps) {
  const contextLine = useMemo(() => {
    if (!hud) {
      if (isLoading) return 'Estimating context…'
      return 'Context estimate unavailable'
    }
    const ctx = hud.context
    if (ctx.status === 'unavailable') return 'Context estimate unavailable'
    if (ctx.status === 'loading' || isLoading) return 'Estimating context…'
    return `${ctx.current_tokens.toLocaleString()}/${ctx.model_context_limit.toLocaleString()} tokens`
  }, [hud, isLoading])

  if (variant === 'footer') {
    return (
      <Typography
        component="span"
        variant="caption"
        color="text.secondary"
        data-testid="chat-session-hud"
        data-variant="footer"
        className={className}
        sx={{ fontFamily: 'monospace', fontSize: '0.7rem' }}
      >
        {contextLine}
      </Typography>
    )
  }

  if (!hud && !isLoading) {
    return null
  }

  if (variant === 'expanded' && hud) {
    const pct = Math.min(100, hud.context.usage_percentage)
    const warn = pct >= 80
    return (
      <Box
        data-testid="chat-session-hud"
        data-variant="expanded"
        className={className}
        sx={{ width: '100%' }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5 }}>
          <TokenIcon sx={{ fontSize: 16, color: warn ? 'warning.main' : 'primary.main' }} />
          <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
            {contextLine}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            ({pct.toFixed(1)}%)
          </Typography>
        </Box>
        <LinearProgress
          variant="determinate"
          value={pct}
          color={warn ? 'warning' : 'primary'}
          sx={{ height: 4, borderRadius: 1, mb: 1 }}
        />
        <Box sx={{ display: 'flex', gap: 2 }}>
          <Typography variant="caption" color="text.secondary">
            Tools: {hud.context.tools_count}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            Files: {hud.context.file_count}
          </Typography>
          {hud.capabilities.show_cost_metrics && hud.cost && hud.cost.total_cost_usd != null && (
            <GameTooltip title={costTooltip(hud.cost)}>
              <Typography variant="caption" color="text.secondary">
                Cost: {formatCost(hud.cost)}
              </Typography>
            </GameTooltip>
          )}
        </Box>
      </Box>
    )
  }

  // compact chips
  if (!hud) return null

  return (
    <Box
      data-testid="chat-session-hud"
      data-variant="compact"
      className={className}
      sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap' }}
    >
      {hud.capabilities.show_chat_quota && (
        <GameTooltip title={quotaTooltip(hud)}>
          <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5 }}>
            {hud.chat_quota.rate_limited && (
              <GameStatusDot tone="danger" pulse label="Rate limited" />
            )}
            <GameChip
            size="small"
            icon={
              hud.chat_quota.rate_limited ? (
                <RateLimitedIcon sx={{ fontSize: '14px !important' }} />
              ) : (
                <InfoIcon sx={{ fontSize: '14px !important' }} />
              )
            }
            label={formatQuotaLabel(hud)}
            color={hud.chat_quota.rate_limited ? 'error' : 'default'}
            sx={{
              height: 24,
              bgcolor: 'rgba(0, 240, 255, 0.08)',
              border: '1px solid var(--game-border-subtle)',
              '& .MuiChip-label': { px: 0.5, fontSize: '0.7rem' },
            }}
          />
          </Box>
        </GameTooltip>
      )}

      {hud.capabilities.show_context_meter && hud.context.status === 'ok' && (
        <GameTooltip title={`Context usage: ${hud.context.usage_percentage.toFixed(1)}%`}>
          <GameChip
            size="small"
            icon={<TokenIcon sx={{ fontSize: '14px !important' }} />}
            label={`${hud.context.usage_percentage.toFixed(0)}%`}
            sx={{
              height: 24,
              maxWidth: 72,
              bgcolor: 'rgba(0, 240, 255, 0.08)',
              border: '1px solid var(--game-border-subtle)',
              '& .MuiChip-label': { px: 0.5, fontSize: '0.7rem' },
            }}
          />
        </GameTooltip>
      )}

      {hud.capabilities.show_action_quota && hud.action_quota && (
        <GameTooltip title="Action points remaining for autonomous tool use">
          <GameChip
            size="small"
            label={`AP ${hud.action_quota.current_action_points}/${hud.action_quota.max_action_points}`}
            color={hud.action_quota.quota_exhausted ? 'warning' : 'default'}
            sx={{
              height: 24,
              '& .MuiChip-label': { px: 0.5, fontSize: '0.7rem' },
            }}
          />
        </GameTooltip>
      )}

      {hud.capabilities.show_cost_metrics && hud.cost && hud.cost.total_cost_usd != null && (
        <GameTooltip title={costTooltip(hud.cost)}>
          <GameChip
            size="small"
            icon={<AttachMoneyIcon sx={{ fontSize: '14px !important' }} />}
            label={formatCost(hud.cost)}
            sx={{
              height: 24,
              bgcolor: 'rgba(0, 240, 255, 0.08)',
              border: '1px solid var(--game-border-subtle)',
              '& .MuiChip-label': { px: 0.5, fontSize: '0.7rem' },
            }}
          />
        </GameTooltip>
      )}
    </Box>
  )
}

export default ChatSessionHUD
