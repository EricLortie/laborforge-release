import React from 'react'
import { Box } from '@mui/material'
import type { SxProps, Theme } from '@mui/material/styles'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../../utils/navigationLoading'
import { GameButton } from '../../game'
import { FollowButton, followGradientContainedButtonSx } from '../../social'
import type { CatalogCardAction } from '../composition/catalogCardTypes'
import { DiscoveryCardFooter } from './DiscoveryCardFooter'

const DEFAULT_ACTION_ROW_SX: SxProps<Theme> = {
  minHeight: 40,
  height: 40,
  maxHeight: 40,
  boxSizing: 'border-box',
  py: 0,
  fontSize: '0.75rem',
  textTransform: 'uppercase',
}

export interface DiscoveryCardActionsProps {
  actions: CatalogCardAction[]
  /** When set, chat actions call this instead of default navigation */
  onChat?: () => void
  /** Follow target for ecosystem follow CTAs */
  followTarget?: { type: 'ecosystem'; id: number }
  /** Explore / read navigation target */
  navigateTo?: string
  equalWidth?: boolean
  buttonSx?: SxProps<Theme>
}

/**
 * Renders declarative catalogue CTAs (chat, follow, explore, read, primary, secondary).
 */
export function DiscoveryCardActions({
  actions,
  onChat,
  followTarget,
  navigateTo,
  equalWidth = true,
  buttonSx = DEFAULT_ACTION_ROW_SX,
}: DiscoveryCardActionsProps) {
  const navigate = useNavigate()
  if (!actions.length) return null

  const handleNavigate = (to?: string) => {
    const target = to ?? navigateTo
    if (target) navigateWithIntent(navigate, target)
  }

  return (
    <DiscoveryCardFooter equalWidth={equalWidth}>
      {actions.map((action, index) => {
        const key = `${action.kind}-${action.label}-${index}`
        if (action.kind === 'follow' && followTarget) {
          return (
            <FollowButton
              key={key}
              targetType={followTarget.type}
              targetId={followTarget.id}
              size="small"
              fullWidth={equalWidth}
              sx={buttonSx}
            />
          )
        }
        if (action.kind === 'chat') {
          return (
            <GameButton
              key={key}
              variant="primary"
              size="sm"
              fullWidth={equalWidth}
              onClick={(e) => {
                e?.preventDefault()
                e?.stopPropagation()
                if (onChat) onChat()
                else handleNavigate()
              }}
              disabled={action.disabled}
              agentId={action.agentId}
              agentAction={action.agentAction ?? 'chat'}
              sx={followGradientContainedButtonSx}
            >
              {action.label}
            </GameButton>
          )
        }
        const variant = action.kind === 'secondary' ? 'secondary' : 'primary'
        return (
          <GameButton
            key={key}
            variant={variant}
            size="sm"
            fullWidth={equalWidth}
            onClick={(e) => {
              e?.preventDefault()
              e?.stopPropagation()
              handleNavigate()
            }}
            disabled={action.disabled}
            agentId={action.agentId}
            agentAction={action.agentAction}
            sx={buttonSx}
          >
            {action.label}
          </GameButton>
        )
      })}
    </DiscoveryCardFooter>
  )
}
