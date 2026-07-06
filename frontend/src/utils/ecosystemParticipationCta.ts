import type { ParticipationState } from '../api/accessPolicy'

/**
 * Label for the hero access button on public ecosystem profiles.
 *
 * Avoids colliding with the sidebar's global "Explore" nav section — this
 * button is about workspace membership, not discovery browsing.
 */
export function resolveEcosystemHeroAccessLabel(options: {
  participationState?: ParticipationState | null
  canSelfJoin: boolean
  joining: boolean
}): string {
  const { participationState, canSelfJoin, joining } = options

  if (joining) return 'Joining...'
  if (participationState?.cta_label?.trim()) return participationState.cta_label.trim()
  if (canSelfJoin) return 'Join'
  if (participationState?.state === 'invite_only') return 'Invite only'
  if (participationState?.state === 'members_only') return 'Members only'
  if (participationState?.state === 'join') return 'Sign in to join'
  return 'Sign in'
}
