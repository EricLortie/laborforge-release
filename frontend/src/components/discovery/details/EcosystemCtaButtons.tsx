import React from 'react'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import ArticleIcon from '@mui/icons-material/Article'
import ChatIcon from '@mui/icons-material/ChatBubbleOutline'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import type { SxProps, Theme } from '@mui/material'
import { Box } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../../utils/navigationLoading'
import { GameButton } from '../../game'

/**
 * Per-ecosystem call-to-action buttons (the public-facing render of
 * `ecosystem.cta_buttons`, resolved + visibility-filtered server-side).
 *
 * Presentational + self-routing for the placement-independent action types
 * (`url`, `route`); `chat` and `tab` are delegated to the host via callbacks
 * because they need page context (primary-agent resolution / apex routing /
 * tab state). Filters by `placement` so one config payload can feed the header,
 * tab headers, etc. — pass the same `buttons` with a different `placement`.
 */

export interface EcosystemCtaAction {
  type: 'chat' | 'url' | 'route' | 'tab'
  /** chat: target a specific agent (else the ecosystem's primary agent). */
  agent_slug?: string
  /** chat: open in voice mode. */
  mode?: 'text' | 'voice'
  /** url: external destination (http/https only — validated server-side). */
  url?: string
  target?: '_blank' | '_self'
  /** route: internal SPA path. */
  path?: string
  /** tab: a tab id on the same profile. */
  tab?: string
}

export interface EcosystemCtaButton {
  id: string
  label: string
  action: EcosystemCtaAction
  icon?: string | null
  variant?: 'primary' | 'secondary'
  /** Which profile surface the button belongs to. Defaults to `header`. */
  placement?: string
}

export interface EcosystemCtaButtonsProps {
  buttons: EcosystemCtaButton[]
  /** Render only buttons configured for this surface. */
  placement: string
  /** Resolve a `chat` action (primary-agent + apex routing live on the page). */
  onChat?: (action: EcosystemCtaAction) => void
  /** Resolve a `tab` action (tab state lives on the page). */
  onTab?: (tab: string) => void
  sx?: SxProps<Theme>
}

const NAMED_ICONS: Record<string, React.ElementType> = {
  chat: ChatIcon,
  message: ChatIcon,
  link: OpenInNewIcon,
  external: OpenInNewIcon,
  play: PlayArrowIcon,
  live: PlayArrowIcon,
  doc: ArticleIcon,
  article: ArticleIcon,
  arrow: ArrowForwardIcon,
}

function iconFor(button: EcosystemCtaButton): React.ReactNode {
  const named = button.icon ? NAMED_ICONS[button.icon] : undefined
  const Fallback =
    button.action.type === 'chat'
      ? ChatIcon
      : button.action.type === 'url'
        ? OpenInNewIcon
        : ArrowForwardIcon
  const Icon = named || Fallback
  return <Icon sx={{ fontSize: 18 }} />
}

export function EcosystemCtaButtons({
  buttons,
  placement,
  onChat,
  onTab,
  sx,
}: EcosystemCtaButtonsProps) {
  const navigate = useNavigate()
  const visible = buttons.filter((b) => (b.placement ?? 'header') === placement)
  if (visible.length === 0) return null

  const activate = (button: EcosystemCtaButton) => {
    const a = button.action
    switch (a.type) {
      case 'chat':
        onChat?.(a)
        return
      case 'tab':
        if (a.tab) onTab?.(a.tab)
        return
      case 'route':
        if (a.path) navigateWithIntent(navigate, a.path)
        return
      case 'url':
        if (a.url) {
          if (a.target === '_self') window.location.assign(a.url)
          else window.open(a.url, '_blank', 'noopener,noreferrer')
        }
        return
    }
  }

  return (
    <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center', ...sx }}>
      {visible.map((button) => (
        <GameButton
          key={button.id}
          variant={button.variant === 'primary' ? 'primary' : 'secondary'}
          size="sm"
          startIcon={iconFor(button)}
          onClick={() => activate(button)}
          agentId={`ecosystem-cta-${button.id}`}
          agentAction="ecosystem-cta"
        >
          {button.label}
        </GameButton>
      ))}
    </Box>
  )
}

export default EcosystemCtaButtons
