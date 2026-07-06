import TextIcon from '@mui/icons-material/ChatBubbleOutline'
import CloseIcon from '@mui/icons-material/Close'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import AvatarIcon from '@mui/icons-material/Face'
import InfoIcon from '@mui/icons-material/Info'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import MoreIcon from '@mui/icons-material/MoreVert'
import PrimaryIcon from '@mui/icons-material/Star'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { AgentAvatar } from '../avatar/AgentAvatar'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '../game'

/**
 * GameAgentHeader Component
 *
 * Minimal header for chat interfaces following ChatGPT/Claude patterns.
 * Shows only essential info: agent avatar, name, health status, and actions.
 */

// =============================================================================
// TYPES
// =============================================================================

export type HealthStatus = 'healthy' | 'degraded' | 'disabled'

/** Chat display mode */
export type ChatDisplayMode = 'text' | 'avatar'

/** Chat input mode for voice/text switching */
export type ChatInputModeType = 'text' | 'voice'

/**
 * UI surface declaration carried in `agent.settings.ui_surface`.
 *
 * Populated at seed time from the agent package manifest's
 * `ui_components` + `ui_action_policy` fields (see
 * `modules/import_package/models.py:AgentPackageManifest`). When
 * present, the chat tree enforces:
 *   - Only `ui://` resource URIs in `components[*].resource_uri` are
 *     rendered inline (others render as a "blocked by policy" placeholder).
 *   - Tool / prompt / synthetic_turn dispatches must pass the
 *     `action_policy` allow-lists before reaching `sendMessage`.
 *
 * Absence means the agent inherits platform DEFAULT-ALLOW behavior
 * (the chat renders any `_meta.ui` and dispatches any UI action).
 */
export interface AgentUIComponentDeclaration {
  name: string
  description?: string
  mcp_server: string
  resource_uri: string
  mime_type?: string
  surfaces?: Array<'chat' | 'panel' | 'modal' | 'discover'>
}

export interface AgentUIActionPolicy {
  allow_tool_calls?: string[]
  allow_prompts?: boolean
  require_confirmation?: string[]
  allow_synthetic_turns?: boolean
}

export interface AgentUISurface {
  components?: AgentUIComponentDeclaration[]
  action_policy?: AgentUIActionPolicy
}

export interface AgentInfo {
  id: number
  slug: string
  name: string
  display_name?: string
  avatar_url?: string
  /**
   * Procedural-avatar config (visualizer recipe, wireframe face_definition,
   * etc.) shipped by `_sanitize_agent`. The header's `<AgentAvatar>` reads
   * `colors.scheme` to pick the boring-avatars palette per tenant. Optional
   * for back-compat with callers that don't carry it yet — the avatar
   * falls back to the cyberpunk default in that case.
   */
  avatar_config?: unknown
  public_description?: string
  is_platform_agent?: boolean
  is_primary_agent?: boolean
  health_status?: HealthStatus
  health_reason?: string
  job_stack?: Array<{
    job_slug: string
    job_display_name: string
  }>
  ecosystem?: {
    slug: string
    name: string
  }
  /**
   * Declarative UI surface from the agent's package manifest. Optional
   * — when omitted the chat tree falls back to DEFAULT-ALLOW.
   */
  ui_surface?: AgentUISurface | null
  /**
   * Pass-through of the agent's settings JSONB. The chat tree reads
   * `settings.ui_surface` as a fallback when `ui_surface` isn't
   * promoted to the top level by the API caller — useful for the
   * authenticated `/api/agents/{id}` path that returns the full settings.
   */
  settings?: { ui_surface?: AgentUISurface | null; [key: string]: unknown } | null
}

export interface ConversationContext {
  id?: number
  message_count?: number
  token_count?: number
  context_limit?: number
  started_at?: string
}

export interface GameAgentHeaderProps {
  /** Agent information */
  agent: AgentInfo
  /** Conversation context (optional) */
  conversation?: ConversationContext
  /** Whether to show the close button */
  showClose?: boolean
  /** Called when close is clicked */
  onClose?: () => void
  /** Whether to show the more menu button */
  showMoreMenu?: boolean
  /** Called when more menu is clicked */
  onMoreClick?: () => void
  /** Whether to show the info button */
  showInfo?: boolean
  /** Called when info is clicked */
  onInfoClick?: () => void
  /** Compact mode for smaller spaces */
  compact?: boolean
  /** Tighter padding and typography (use with compact, e.g. shared transcript chrome) */
  dense?: boolean
  /** Whether conversation is active/streaming */
  isActive?: boolean
  /** Current display mode (text or avatar) */
  displayMode?: ChatDisplayMode
  /** Called when display mode changes */
  onDisplayModeChange?: (mode: ChatDisplayMode) => void
  /** Whether avatar mode is available for this agent */
  avatarModeAvailable?: boolean
  /** Current chat input mode (text or voice) */
  chatInputMode?: ChatInputModeType
  /** Whether voice mode is available */
  voiceModeAvailable?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const HeaderContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{
  $compact: boolean
  $dense?: boolean
}>(({ $compact, $dense }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: $dense ? '8px' : $compact ? '10px' : '14px',
  padding: $dense ? '6px 10px' : $compact ? '10px 12px' : '14px 16px',
  background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.8))',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  position: 'relative',
  overflow: 'hidden',

  // Subtle animated gradient border at bottom
  '&::after': {
    content: '""',
    position: 'absolute',
    bottom: 0,
    left: 0,
    right: 0,
    height: '1px',
    background: 'linear-gradient(90deg, transparent, var(--game-primary, #00f0ff), transparent)',
    opacity: 0.5,
  },
}))

const AvatarContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $isPrimary: boolean; $isSystem: boolean; $healthStatus: HealthStatus }>(
  ({ $isPrimary, $isSystem, $healthStatus }) => ({
    position: 'relative',
    flexShrink: 0,

    // Animated border for special agents
    ...($isSystem && {
      '&::before': {
        content: '""',
        position: 'absolute',
        inset: '-3px',
        borderRadius: '50%',
        padding: '2px',
        background: 'linear-gradient(135deg, var(--game-primary, #00f0ff), var(--game-secondary, #7c4dff))',
        WebkitMask: 'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
        WebkitMaskComposite: 'xor',
        maskComposite: 'exclude',
        animation: 'borderRotate 4s linear infinite',
      },
    }),

    ...($isPrimary &&
      !$isSystem && {
        '&::before': {
          content: '""',
          position: 'absolute',
          inset: '-3px',
          borderRadius: '50%',
          padding: '2px',
          background: 'linear-gradient(135deg, var(--game-warning, #ffc107), var(--game-primary, #00f0ff))',
          WebkitMask: 'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
          WebkitMaskComposite: 'xor',
          maskComposite: 'exclude',
          animation: 'borderRotate 4s linear infinite',
        },
      }),

    '@keyframes borderRotate': {
      '0%': {
        transform: 'rotate(0deg)',
      },
      '100%': {
        transform: 'rotate(360deg)',
      },
    },
  })
)

/**
 * Wrapper box that carries the border + glow styling that used to live
 * on the `SafeAvatar` directly. We can't put these on `<AgentAvatar>`'s
 * outer Box without coupling the dispatcher's API to chat-surface
 * styling, so we wrap. Same visual outcome as before — circular border
 * + soft cyan glow — sized by `$dense` / `$compact`.
 */
const AvatarFrame = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{
  $compact: boolean
  $dense?: boolean
}>(({ $compact, $dense }) => {
  const size = $dense ? 32 : $compact ? 40 : 48
  return {
    width: size,
    height: size,
    borderRadius: '50%',
    overflow: 'hidden',
    border: '2px solid var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    boxShadow: '0 0 16px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
    flexShrink: 0,
  }
})

const InfoSection = styled(Box)({
  flex: 1,
  minWidth: 0,
  display: 'flex',
  flexDirection: 'column',
  gap: '4px',
})

const NameRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '6px',
  flexWrap: 'wrap',
})

const AgentName = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{
  $compact: boolean
  $dense?: boolean
}>(({ $compact, $dense }) => ({
  fontWeight: 700,
  fontSize: $dense ? '0.875rem' : $compact ? '0.95rem' : '1.1rem',
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
  lineHeight: 1.2,
}))

const StatusBadge = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: HealthStatus }>(({ $status }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  padding: '2px 6px',
  borderRadius: '4px',
  fontSize: '0.65rem',
  fontWeight: 600,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  fontFamily: 'var(--game-font-body)',
  background:
    $status === 'disabled'
      ? 'rgba(255, 82, 82, 0.15)'
      : $status === 'degraded'
      ? 'rgba(255, 193, 7, 0.15)'
      : 'rgba(0, 200, 83, 0.15)',
  color:
    $status === 'disabled'
      ? 'var(--game-error, #ff5252)'
      : $status === 'degraded'
      ? 'var(--game-warning, #ffc107)'
      : 'var(--game-success, #00c853)',
  '& svg': {
    fontSize: '0.8rem',
  },
}))

const ActionsContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  flexShrink: 0,
})

const ActionButton = styled(IconButton)({
  padding: '6px',
  color: 'var(--game-text-muted, #64748b)',
  '&:hover': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.1)',
  },
})

const ModeToggleButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $active: boolean }>(({ $active }) => ({
  padding: '6px',
  color: $active ? 'var(--game-primary, #00f0ff)' : 'var(--game-text-muted, #64748b)',
  background: $active ? 'rgba(0, 240, 255, 0.15)' : 'transparent',
  border: `1px solid ${$active ? 'var(--game-primary, #00f0ff)' : 'transparent'}`,
  borderRadius: '6px',
  transition: 'all 0.2s ease',
  '&:hover': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.1)',
    border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.3))',
  },
}))

const ActiveIndicator = styled(motion.div)({
  position: 'absolute',
  top: '50%',
  left: '4px',
  transform: 'translateY(-50%)',
  width: '4px',
  height: '24px',
  borderRadius: '2px',
  background: 'var(--game-primary, #00f0ff)',
  boxShadow: '0 0 8px var(--game-primary-glow, rgba(0, 240, 255, 0.5))',
})

const VoiceModeBadge = styled(motion.div)({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  padding: '3px 8px',
  borderRadius: '12px',
  fontSize: '0.7rem',
  fontWeight: 600,
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  fontFamily: 'var(--game-font-body)',
  background: 'rgba(16, 185, 129, 0.2)',
  color: 'var(--game-success, #10b981)',
  border: '1px solid rgba(16, 185, 129, 0.4)',
  '& svg': {
    fontSize: '0.85rem',
  },
})

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function getHealthStatusText(status: HealthStatus): string {
  switch (status) {
    case 'disabled':
      return 'Offline'
    case 'degraded':
      return 'Degraded'
    default:
      return 'Online'
  }
}

function getHealthStatusIcon(status: HealthStatus) {
  switch (status) {
    case 'disabled':
      return <ErrorIcon />
    case 'degraded':
      return <WarningIcon />
    default:
      return null
  }
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameAgentHeader({
  agent,
  conversation,
  showClose = false,
  onClose,
  showMoreMenu = false,
  onMoreClick,
  showInfo = false,
  onInfoClick,
  compact = false,
  dense = false,
  isActive = false,
  displayMode = 'text',
  onDisplayModeChange,
  avatarModeAvailable = false,
  chatInputMode = 'text',
  voiceModeAvailable = false,
}: GameAgentHeaderProps) {
  const healthStatus = agent.health_status || 'healthy'
  const displayName = agent.display_name || agent.name
  const showStatusBadge = healthStatus !== 'healthy'
  const isVoiceMode = chatInputMode === 'voice'
  const effectiveCompact = compact || dense

  return (
    <HeaderContainer
      $compact={effectiveCompact}
      $dense={dense}
      initial={{ opacity: 0, y: -10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
    >
      {/* Active indicator */}
      {isActive && (
        <ActiveIndicator
          initial={{ scaleY: 0 }}
          animate={{ scaleY: 1 }}
          transition={{ duration: 0.2 }}
        />
      )}

      {/* Avatar — wired through the AgentAvatar dispatcher so the
          per-tenant boring-avatars palette (PR #502 / PR #504 wiring)
          flows into the chat header alongside discovery cards. The
          surrounding AvatarContainer keeps the system/primary
          animated borders; AvatarFrame keeps the cyan border + glow
          the old SafeAvatar wore inline. */}
      <AvatarContainer
        $isPrimary={!!agent.is_primary_agent}
        $isSystem={!!agent.is_platform_agent}
        $healthStatus={healthStatus}
      >
        <AvatarFrame $compact={effectiveCompact} $dense={dense}>
          <AgentAvatar
            agent={{
              id: agent.id,
              slug: agent.slug,
              name: agent.name,
              display_name: agent.display_name,
              avatar_url: agent.avatar_url,
              avatar_config: agent.avatar_config as any,
            }}
            size={dense ? 32 : effectiveCompact ? 40 : 48}
            intent="identity"
            alt={displayName}
          />
        </AvatarFrame>
      </AvatarContainer>

      {/* Info Section - Simplified to just name and status */}
      <InfoSection>
        <NameRow>
          <AgentName $compact={effectiveCompact} $dense={dense}>
            {displayName}
          </AgentName>

          {agent.is_primary_agent && (
            <GameTooltip title="Primary agent">
              <PrimaryIcon sx={{ fontSize: '1rem', color: 'var(--game-warning, #ffc107)' }} />
            </GameTooltip>
          )}

          {showStatusBadge && (
            <GameTooltip title={agent.health_reason || getHealthStatusText(healthStatus)}>
              <StatusBadge $status={healthStatus}>
                {getHealthStatusIcon(healthStatus)}
                {getHealthStatusText(healthStatus)}
              </StatusBadge>
            </GameTooltip>
          )}

          {/* Voice mode indicator */}
          <AnimatePresence>
            {isVoiceMode && (
              <VoiceModeBadge
                key="voice-badge"
                initial={{ opacity: 0, scale: 0.8 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.8 }}
              >
                <MicIcon />
                Voice
              </VoiceModeBadge>
            )}
          </AnimatePresence>
        </NameRow>
      </InfoSection>

      {/* Actions */}
      <ActionsContainer>
        {/* Avatar mode toggle */}
        {avatarModeAvailable && onDisplayModeChange && (
          <GameTooltip title={displayMode === 'avatar' ? 'Switch to text mode' : 'Switch to avatar mode'}>
            <ModeToggleButton
              size="small"
              $active={displayMode === 'avatar'}
              onClick={() => onDisplayModeChange(displayMode === 'avatar' ? 'text' : 'avatar')}
            >
              {displayMode === 'avatar' ? (
                <TextIcon fontSize="small" />
              ) : (
                <AvatarIcon fontSize="small" />
              )}
            </ModeToggleButton>
          </GameTooltip>
        )}

        {showInfo && onInfoClick && (
          <GameTooltip title="Agent info">
            <ActionButton size="small" onClick={onInfoClick}>
              <InfoIcon fontSize="small" />
            </ActionButton>
          </GameTooltip>
        )}

        {showMoreMenu && onMoreClick && (
          <GameTooltip title="More options">
            <ActionButton size="small" onClick={onMoreClick}>
              <MoreIcon fontSize="small" />
            </ActionButton>
          </GameTooltip>
        )}

        {showClose && onClose && (
          <GameTooltip title="Close chat">
            <ActionButton size="small" onClick={onClose}>
              <CloseIcon fontSize="small" />
            </ActionButton>
          </GameTooltip>
        )}
      </ActionsContainer>
    </HeaderContainer>
  )
}

export default GameAgentHeader
