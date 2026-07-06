import React, { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import ChatBubbleOutlineIcon from '@mui/icons-material/ChatBubbleOutline'
import CodeIcon from '@mui/icons-material/Code'
import DescriptionOutlinedIcon from '@mui/icons-material/DescriptionOutlined'
import GroupsOutlinedIcon from '@mui/icons-material/GroupsOutlined'
import ImageOutlinedIcon from '@mui/icons-material/ImageOutlined'
import ImageSearchIcon from '@mui/icons-material/ImageSearch'
import MailOutlineIcon from '@mui/icons-material/MailOutline'
import MicNoneIcon from '@mui/icons-material/MicNone'
import PsychologyOutlinedIcon from '@mui/icons-material/PsychologyOutlined'
import SearchIcon from '@mui/icons-material/Search'
import TravelExploreIcon from '@mui/icons-material/TravelExplore'
import VideocamOutlinedIcon from '@mui/icons-material/VideocamOutlined'
import LockOutlinedIcon from '@mui/icons-material/LockOutlined'
import { Box, Typography } from '@mui/material'
import { getAgentModalities, getPublicAgentModalities, type AgentModality } from '../../api'
import { GameButton, GameCard } from '../game'

/**
 * ConversationLaunchpad
 *
 * The "how do you want to work with this agent?" start screen — a grid of big
 * GameTheme tiles derived from the agent's effective modalities
 * (`GET /api/agents/{id}/modalities`, which already intersects declared
 * capabilities with the runnable tool surface, so no dead tiles).
 *
 * Self-gating: it renders `fallback` (the normal composer empty state) unless
 * the agent's resolved `start_experience` is `launchpad` (or `force` is set).
 * Picking a tile hands the modality to `onSelect` (the page wires that to set
 * the operating/presentation mode) and dismisses to the composer.
 */
const TILE_ICONS: Record<string, React.ElementType> = {
  message: ChatBubbleOutlineIcon,
  microphone: MicNoneIcon,
  search: SearchIcon,
  telescope: TravelExploreIcon,
  photo: ImageOutlinedIcon,
  'photo-scan': ImageSearchIcon,
  video: VideocamOutlinedIcon,
  'file-text': DescriptionOutlinedIcon,
  code: CodeIcon,
  mail: MailOutlineIcon,
  users: GroupsOutlinedIcon,
  brain: PsychologyOutlinedIcon,
}

// Per-mode accent colors so each tile reads as its own distinct "room" rather
// than a row of identical cyan icons. These are mode-identity colors (a voice
// room is violet everywhere), intentionally fixed rather than brand-driven.
const TILE_ACCENTS: Record<string, string> = {
  message: '#00f0ff',
  microphone: '#7c4dff',
  search: '#378ADD',
  telescope: '#378ADD',
  photo: '#f59e0b',
  'photo-scan': '#f59e0b',
  video: '#ef4444',
  'file-text': '#10b981',
  code: '#06b6d4',
  mail: '#378ADD',
  users: '#10b981',
  brain: '#ec4899',
}
const DEFAULT_ACCENT = '#00f0ff'

// The foyer offers only the interaction modes a person actually picks to START a
// conversation — chat, voice, image, video. Everything else in the modality
// registry (memory, web search, deep research, documents, code, email,
// ask-a-panel, analyze-image) is a capability the agent exercises *within* a
// chat, not something you select up front ("I want a memory conversation" makes
// no sense). `start_mode` is the backend registry's flag; this key set is the
// fallback for payloads that predate it.
const START_MODE_KEYS = new Set(['chat', 'voice', 'generate_image', 'generate_video'])
const isStartMode = (m: AgentModality) => m.start_mode ?? START_MODE_KEYS.has(m.key)

export interface ConversationLaunchpadProps {
  agentId: number
  agentName?: string
  conversationSlug?: string
  /** Public (logged-out) surface: fetch viewer-gated modalities by slug so the
   *  launchpad works without auth. Non-public modes come back requires_auth. */
  agentSlug?: string
  publicMode?: boolean
  /** Called when the user picks an available modality tile. */
  onSelect: (modality: AgentModality) => void
  /** Rendered when the launchpad shouldn't show (text-mode agent, loading,
   *  error, or after a pick/dismiss). Usually the default empty state. */
  fallback?: React.ReactNode
  /** Show the launchpad regardless of the agent's `start_experience`. */
  force?: boolean
  /** Fires with whether the foyer is currently occupying the surface, so the
   *  parent can hide the composer while it stands alone. */
  onVisibilityChange?: (visible: boolean) => void
}

export function ConversationLaunchpad({
  agentId,
  agentName,
  conversationSlug,
  agentSlug,
  publicMode = false,
  onSelect,
  fallback = null,
  force = false,
  onVisibilityChange,
}: ConversationLaunchpadProps) {
  const [dismissed, setDismissed] = useState(false)

  const usePublic = publicMode && !!agentSlug
  const { data, isLoading, isError } = useQuery({
    queryKey: [
      'agent-modalities',
      usePublic ? `slug:${agentSlug}` : agentId,
      conversationSlug ?? null,
    ],
    queryFn: () =>
      (usePublic
        ? getPublicAgentModalities(agentSlug as string)
        : getAgentModalities(agentId, conversationSlug)
      ).then((r) => r.data),
    enabled: (usePublic ? !!agentSlug : !!agentId) && !dismissed,
    staleTime: 60_000,
  })

  // The launchpad shows only when it has a genuine multi-modality choice to
  // offer; otherwise it falls through to the composer's empty state. Computed as
  // a value (not an early return) so the visibility effect can run every render.
  const isLaunchpad = !!data && (force || data.start_experience === 'launchpad')
  const tiles = data ? data.modalities.filter((m) => m.enabled && isStartMode(m)) : []
  // Never a one-tile screen: a text-only agent falls through to the composer.
  const visible =
    !dismissed && !isLoading && !isError && !!data && isLaunchpad && tiles.length > 1

  // Tell the parent whether the foyer occupies the surface, so it can hide the
  // composer while the foyer stands alone (and restore it on pick / dismiss /
  // not-applicable / unmount).
  useEffect(() => {
    onVisibilityChange?.(visible)
  }, [visible, onVisibilityChange])
  useEffect(() => () => onVisibilityChange?.(false), [onVisibilityChange])

  if (!visible) return <>{fallback}</>

  const handlePick = (m: AgentModality) => {
    onSelect(m)
    setDismissed(true)
  }

  const handleLocked = () => {
    // Discoverable-but-locked tile: route the viewer to sign in.
    if (typeof window !== 'undefined') window.location.assign('/login')
  }

  return (
    <Box sx={{ p: 3, maxWidth: 720, mx: 'auto', width: '100%' }} data-testid="conversation-launchpad">
      <Typography
        variant="h6"
        sx={{ textAlign: 'center', mb: 0.5, color: 'var(--game-text-primary, #fff)' }}
      >
        How do you want to work{agentName ? ` with ${agentName}` : ''}?
      </Typography>
      <Typography
        variant="body2"
        sx={{ textAlign: 'center', mb: 3, color: 'var(--game-text-muted, #94a3b8)' }}
      >
        Pick a way to start — or just type below.
      </Typography>

      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
          gap: 2,
        }}
      >
        {tiles.map((m) => {
          const Icon = TILE_ICONS[m.icon] || AutoAwesomeIcon
          const accent = TILE_ACCENTS[m.icon] || DEFAULT_ACCENT
          const locked = !!m.requires_auth
          const activate = () => (locked ? handleLocked() : handlePick(m))
          return (
            <GameCard
              key={m.key}
              interactive
              onClick={activate}
              data-testid={`launchpad-tile-${m.key}`}
              role="button"
              tabIndex={0}
              onKeyDown={(e: React.KeyboardEvent) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault()
                  activate()
                }
              }}
              aria-label={locked ? `${m.label} — sign in to use` : m.label}
              sx={{ cursor: 'pointer', height: '100%', opacity: locked ? 0.55 : 1 }}
            >
              <Box
                sx={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  textAlign: 'center',
                  gap: 1,
                  p: 2.5,
                  minHeight: 132,
                }}
              >
                <Box
                  sx={{
                    position: 'relative',
                    width: 56,
                    height: 56,
                    borderRadius: '50%',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    bgcolor: `${accent}22`,
                  }}
                >
                  <Icon sx={{ fontSize: 30, color: accent }} />
                  {locked && (
                    <LockOutlinedIcon
                      sx={{
                        position: 'absolute',
                        bottom: -2,
                        right: -2,
                        fontSize: 16,
                        color: 'var(--game-text-muted, #94a3b8)',
                        bgcolor: 'var(--game-surface-dark, #0a1929)',
                        borderRadius: '50%',
                      }}
                    />
                  )}
                </Box>
                <Typography variant="subtitle1" sx={{ fontWeight: 600, color: 'var(--game-text-primary, #fff)' }}>
                  {m.label}
                </Typography>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted, #94a3b8)' }}>
                  {locked ? 'Sign in to use' : m.description || ''}
                </Typography>
              </Box>
            </GameCard>
          )
        })}
      </Box>

      <Box sx={{ display: 'flex', justifyContent: 'center', mt: 3 }}>
        <GameButton
          variant="ghost"
          size="sm"
          onClick={() => setDismissed(true)}
          data-testid="launchpad-dismiss"
          agentId="launchpad-dismiss"
          agentAction="dismiss"
        >
          Just type instead
        </GameButton>
      </Box>
    </Box>
  )
}

export default ConversationLaunchpad
