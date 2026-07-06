import React from 'react'
import FollowIcon from '@mui/icons-material/PersonAdd'
import UnfollowIcon from '@mui/icons-material/PersonRemove'
import type { SxProps, Theme } from '@mui/material/styles'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router-dom'
import { followActor, unfollowActor } from '../../api/social'
import { useSession } from '../SessionManager'
import { GameButton } from '../game'
import type { GameButtonSize } from '../game/GameButton'
import { useFollowSummary } from './useFollowSummary'

type FollowTargetType = 'user' | 'agent' | 'ecosystem'

interface FollowButtonProps {
  targetType: FollowTargetType
  targetId: number
  actingType?: 'user' | 'agent'
  actingId?: number
  label?: string
  size?: 'small' | 'medium' | 'large'
  fullWidth?: boolean
  disabled?: boolean
  onSummaryChange?: () => void
  /** Merged after built-in styles (e.g. shared footer height with `GameButton`). */
  sx?: SxProps<Theme>
}

const FOLLOW_BUTTON_THEME = {
  borderRadius: 2,
  borderFollowing: 'color-mix(in srgb, var(--game-primary) 35%, transparent)',
  borderHover: 'color-mix(in srgb, var(--game-primary) 45%, transparent)',
  bgFollowing: 'color-mix(in srgb, var(--game-surface-medium) 88%, transparent)',
  bgFollowingHover: 'color-mix(in srgb, var(--game-surface-light) 92%, transparent)',
  bgPrimary: 'linear-gradient(135deg, color-mix(in srgb, var(--game-primary) 96%, transparent), color-mix(in srgb, var(--game-secondary) 92%, transparent))',
  bgPrimaryHover: 'linear-gradient(135deg, color-mix(in srgb, var(--game-primary) 100%, transparent), color-mix(in srgb, var(--game-secondary) 96%, transparent))',
  shadowFollowing: '0 0 14px color-mix(in srgb, var(--game-primary) 18%, transparent)',
  shadowFollowingHover: '0 0 18px color-mix(in srgb, var(--game-primary) 24%, transparent)',
  shadowPrimary: '0 0 18px color-mix(in srgb, var(--game-primary) 26%, transparent)',
  shadowPrimaryHover: '0 0 22px color-mix(in srgb, var(--game-primary) 32%, transparent)',
} as const

function mapFollowButtonSize(size: FollowButtonProps['size']): GameButtonSize {
  if (size === 'large') return 'lg'
  if (size === 'medium') return 'md'
  return 'sm'
}

/** MUI `sx` for the default (not-yet-following) gradient Follow look — reuse for Chat on agent cards. */
export const followGradientContainedButtonSx: SxProps<Theme> = {
  borderRadius: FOLLOW_BUTTON_THEME.borderRadius,
  minWidth: 104,
  fontFamily: 'var(--game-font-heading)',
  fontWeight: 700,
  letterSpacing: '0.02em',
  textTransform: 'none',
  borderColor: 'transparent',
  background: FOLLOW_BUTTON_THEME.bgPrimary,
  color: 'var(--game-surface-dark)',
  boxShadow: FOLLOW_BUTTON_THEME.shadowPrimary,
  '&:hover': {
    borderColor: FOLLOW_BUTTON_THEME.borderHover,
    background: FOLLOW_BUTTON_THEME.bgPrimaryHover,
    boxShadow: FOLLOW_BUTTON_THEME.shadowPrimaryHover,
  },
}

export default function FollowButton({
  targetType,
  targetId,
  actingType = 'user',
  actingId,
  label,
  size = 'small',
  fullWidth = false,
  disabled = false,
  onSummaryChange,
  sx: sxProp,
}: FollowButtonProps) {
  const { isAuthenticated } = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()

  const queryKey = ['follow-summary', targetType, targetId, actingType, actingId]
  const summaryQuery = useFollowSummary(targetType, targetId, {
    acting_type: actingType,
    acting_id: actingId,
  })

  const mutation = useMutation({
    mutationFn: async () => {
      if (summaryQuery.data?.relationship?.is_following) {
        return unfollowActor({
          target_type: targetType,
          target_id: targetId,
          acting_type: actingType,
          acting_id: actingId,
        })
      }
      return followActor({
        target_type: targetType,
        target_id: targetId,
        acting_type: actingType,
        acting_id: actingId,
      })
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey })
      onSummaryChange?.()
    },
  })

  const handleClick = (event: React.MouseEvent<HTMLButtonElement>) => {
    event.preventDefault()
    event.stopPropagation()
    if (disabled || mutation.isPending) return
    if (!isAuthenticated) {
      navigate('/login', { state: { returnTo: location.pathname + location.search } })
      return
    }
    mutation.mutate()
  }

  const isFollowing = Boolean(summaryQuery.data?.relationship?.is_following)
  const pending = summaryQuery.data?.relationship?.status === 'pending'
  const buttonLabel = label || (pending ? 'Awaiting approval' : isFollowing ? 'Following' : 'Follow')
  const isLoading = mutation.isPending || summaryQuery.isLoading
  const gameSize = mapFollowButtonSize(size)

  return (
    <GameButton
      variant={isFollowing ? 'secondary' : 'primary'}
      size={gameSize}
      fullWidth={fullWidth}
      disabled={disabled || isLoading}
      loading={isLoading}
      startIcon={isFollowing ? <UnfollowIcon /> : <FollowIcon />}
      onClick={handleClick}
      sx={[
        {
          borderRadius: FOLLOW_BUTTON_THEME.borderRadius,
          minWidth: size === 'small' ? 104 : 120,
          fontFamily: 'var(--game-font-heading)',
          fontWeight: 700,
          letterSpacing: '0.02em',
          textTransform: 'none',
          borderColor: isFollowing ? FOLLOW_BUTTON_THEME.borderFollowing : 'transparent',
          background: isFollowing
            ? FOLLOW_BUTTON_THEME.bgFollowing
            : FOLLOW_BUTTON_THEME.bgPrimary,
          color: isFollowing ? 'var(--game-primary)' : 'var(--game-surface-dark)',
          boxShadow: isFollowing
            ? FOLLOW_BUTTON_THEME.shadowFollowing
            : FOLLOW_BUTTON_THEME.shadowPrimary,
          '&:hover': {
            borderColor: FOLLOW_BUTTON_THEME.borderHover,
            background: isFollowing
              ? FOLLOW_BUTTON_THEME.bgFollowingHover
              : FOLLOW_BUTTON_THEME.bgPrimaryHover,
            boxShadow: isFollowing
              ? FOLLOW_BUTTON_THEME.shadowFollowingHover
              : FOLLOW_BUTTON_THEME.shadowPrimaryHover,
          },
        },
        ...(sxProp ? (Array.isArray(sxProp) ? sxProp : [sxProp]) : []),
      ]}
    >
      {buttonLabel}
    </GameButton>
  )
}
