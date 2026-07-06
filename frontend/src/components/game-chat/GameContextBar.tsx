import React, { useMemo } from 'react'
import TimeIcon from '@mui/icons-material/AccessTime'
import ContentIcon from '@mui/icons-material/Article'
import CuratorIcon from '@mui/icons-material/AutoAwesome'
import ActionIcon from '@mui/icons-material/Bolt'
import EcosystemIcon from '@mui/icons-material/Business'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import ConversationIcon from '@mui/icons-material/Forum'
import InfoIcon from '@mui/icons-material/Info'
import MemoryIcon from '@mui/icons-material/Memory'
import AlertIcon from '@mui/icons-material/Notifications'
import UserIcon from '@mui/icons-material/Person'
import ThinkingIcon from '@mui/icons-material/Psychology'
import AgentIcon from '@mui/icons-material/SmartToy'
import MetricsIcon from '@mui/icons-material/Speed'
import TokenIcon from '@mui/icons-material/Token'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Avatar,
  AvatarGroup,
  Badge,
  Box,
  Collapse,
  Divider,
  IconButton,
  Typography,
  alpha,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { AgentInfo } from './GameAgentHeader'
import type { ConversationStats } from './useGameChat'
import type { ChatSessionHUD as ChatSessionHUDPayload } from '../../types/chatSessionHud'
import { ChatSessionHUD } from '../chat-session/ChatSessionHUD'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameChip, GameTooltip } from '../game'

/**
 * GameContextBar Component
 *
 * Dynamic context bar that displays relevant contextual information
 * based on ecosystem, agent, user, and conversation context.
 * Features real-time metrics, quick stats, and contextual actions.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface EcosystemContext {
  id: number
  name: string
  slug: string
  logo_url?: string
  description?: string
  agent_count?: number
  user_count?: number
  content_count?: number
  active_conversations?: number
}

export interface UserContext {
  id: number
  display_name: string
  avatar_url?: string
  role?: string
  ecosystem_role?: string
  memory_count?: number
  conversation_count?: number
}

export interface ConversationContext {
  id: number
  started_at?: string
  message_count?: number
  token_usage?: number
  context_limit?: number
  tools_used?: string[]
  memories_referenced?: number
  artifacts_generated?: number
}

export interface ContextBarStats {
  messageCount?: number
  tokenCount?: number
  tokenLimit?: number
  artifactCount?: number
  duration?: number
}

export interface GameContextBarProps {
  /** Ecosystem context */
  ecosystem?: EcosystemContext
  /** Agent context */
  agent?: AgentInfo
  /** User context */
  user?: UserContext
  /** Conversation context */
  conversation?: ConversationContext
  /** Conversation stats from useGameChat */
  conversationStats?: ConversationStats | null
  /** Unified session HUD payload (preferred over raw stats) */
  sessionHud?: ChatSessionHUDPayload | null
  sessionHudLoading?: boolean
  /** Stats object for quick access to common metrics */
  stats?: ContextBarStats
  /** Number of curator artifacts */
  artifactCount?: number
  /** Whether context is loading */
  isLoading?: boolean
  /** Bar position */
  position?: 'top' | 'bottom'
  /** Whether bar is collapsible */
  collapsible?: boolean
  /** Initial collapsed state */
  defaultCollapsed?: boolean
  /** Show detailed metrics */
  showMetrics?: boolean
  /** Show quick actions */
  showActions?: boolean
  /** Called when a context item is clicked */
  onContextClick?: (type: 'ecosystem' | 'agent' | 'user' | 'conversation', id: number) => void
  /** Called when curator panel toggle is clicked */
  onCuratorToggle?: () => void
  /** Whether curator panel is open */
  curatorPanelOpen?: boolean
  /** Compact mode */
  compact?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const BarContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $position: string; $compact: boolean }>(
  ({ $position, $compact }) => ({
    display: 'flex',
    flexDirection: 'column',
    background: 'linear-gradient(180deg, rgba(10, 25, 41, 0.98) 0%, rgba(10, 25, 41, 0.95) 100%)',
    borderTop: $position === 'bottom' ? '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))' : 'none',
    borderBottom: $position === 'top' ? '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))' : 'none',
    padding: $compact ? '6px 12px' : '10px 16px',
    position: 'relative',
    // Allow content to expand when expanded section is shown
    overflow: 'visible',

    // Subtle animated gradient
    '&::before': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: '-100%',
      right: '-100%',
      height: '1px',
      background: 'linear-gradient(90deg, transparent, var(--game-primary, #00f0ff), transparent)',
      animation: 'shimmer 3s ease-in-out infinite',
    },

    '@keyframes shimmer': {
      '0%': { transform: 'translateX(-50%)' },
      '100%': { transform: 'translateX(50%)' },
    },
  })
)

const MainRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '16px',
  flexWrap: 'wrap',
})

const ContextSection = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $clickable?: boolean }>(({ $clickable }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  padding: '4px 10px',
  borderRadius: '8px',
  background: 'rgba(0, 0, 0, 0.2)',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  cursor: $clickable ? 'pointer' : 'default',
  transition: 'all 0.2s ease',

  '&:hover': $clickable
    ? {
        borderColor: 'var(--game-primary, #00f0ff)',
        background: 'rgba(0, 240, 255, 0.05)',
      }
    : {},
}))

const ContextIcon = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $color?: string }>(({ $color = '#00f0ff' }) => ({
  width: '24px',
  height: '24px',
  borderRadius: '6px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: alpha($color, 0.15),
  color: $color,
  fontSize: '0.9rem',
}))

const ContextLabel = styled(Typography)({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  textTransform: 'uppercase',
  letterSpacing: '0.03em',
})

const ContextValue = styled(Typography)({
  fontSize: '0.8rem',
  fontFamily: 'var(--game-font-heading)',
  fontWeight: 600,
  color: 'var(--game-text-primary, #ffffff)',
})

const MetricBadge = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $color?: string; $glow?: boolean }>(({ $color = '#00f0ff', $glow }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  padding: '3px 8px',
  borderRadius: '12px',
  background: alpha($color, 0.1),
  border: `1px solid ${alpha($color, 0.3)}`,
  boxShadow: $glow ? `0 0 8px ${alpha($color, 0.3)}` : 'none',
}))

const MetricValue = styled(Typography)({
  fontSize: '0.75rem',
  fontWeight: 600,
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-primary, #ffffff)',
})

const MetricLabel = styled(Typography)({
  fontSize: '0.6rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
})

const Spacer = styled(Box)({
  flex: 1,
})

const ActionButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $active?: boolean }>(({ $active }) => ({
  padding: '6px',
  borderRadius: '8px',
  color: $active ? 'var(--game-primary, #00f0ff)' : 'var(--game-text-muted, #64748b)',
  background: $active ? 'rgba(0, 240, 255, 0.1)' : 'transparent',
  border: `1px solid ${$active ? 'var(--game-primary, #00f0ff)' : 'transparent'}`,
  transition: 'all 0.2s ease',
  '&:hover': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.1)',
  },
}))

const ExpandedSection = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
  marginTop: '10px',
  paddingTop: '12px',
  paddingBottom: '4px',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  flexWrap: 'wrap',
  // Ensure content has room to breathe
  minHeight: '50px',
})

const StatCard = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  padding: '8px 16px',
  borderRadius: '8px',
  background: 'rgba(0, 0, 0, 0.2)',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  minWidth: '80px',
})

const StatValue = styled(Typography)({
  fontSize: '1.1rem',
  fontWeight: 700,
  fontFamily: 'var(--game-font-display, var(--game-font-heading))',
  color: 'var(--game-text-primary, #ffffff)',
})

const StatLabel = styled(Typography)({
  fontSize: '0.6rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  textTransform: 'uppercase',
  letterSpacing: '0.03em',
})

const TokenBar = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $percentage: number; $warning: boolean }>(({ $percentage, $warning }) => ({
  height: '4px',
  borderRadius: '2px',
  background: 'rgba(0, 0, 0, 0.3)',
  flex: 1,
  minWidth: '60px',
  overflow: 'hidden',

  '&::after': {
    content: '""',
    display: 'block',
    height: '100%',
    width: `${Math.min($percentage, 100)}%`,
    borderRadius: '2px',
    background: $warning
      ? 'linear-gradient(90deg, #ffc107, #ff9800)'
      : 'linear-gradient(90deg, var(--game-primary, #00f0ff), #00bcd4)',
    transition: 'width 0.3s ease',
  },
}))

const SmallAvatar = styled(Avatar)({
  width: 22,
  height: 22,
  border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.3))',
  fontSize: '0.65rem',
})

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function formatNumber(num: number): string {
  if (num >= 1000000) return `${(num / 1000000).toFixed(1)}M`
  if (num >= 1000) return `${(num / 1000).toFixed(1)}K`
  return num.toString()
}

function formatDuration(startedAt: string): string {
  const start = new Date(startedAt)
  const now = new Date()
  const diffMs = now.getTime() - start.getTime()
  const diffMins = Math.floor(diffMs / 60000)

  if (diffMins < 1) return 'Just started'
  if (diffMins < 60) return `${diffMins}m`
  const hours = Math.floor(diffMins / 60)
  const mins = diffMins % 60
  return `${hours}h ${mins}m`
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameContextBar({
  ecosystem,
  agent,
  user,
  conversation,
  conversationStats,
  sessionHud,
  sessionHudLoading = false,
  stats,
  artifactCount = 0,
  isLoading = false,
  position = 'top',
  collapsible = true,
  defaultCollapsed = true,
  showMetrics = true,
  showActions = true,
  onContextClick,
  onCuratorToggle,
  curatorPanelOpen = false,
  compact = false,
}: GameContextBarProps) {
  const [isExpanded, setIsExpanded] = React.useState(!defaultCollapsed)

  // Use stats if provided, otherwise fall back to conversationStats/conversation
  const effectiveArtifactCount = stats?.artifactCount ?? artifactCount

  // Calculate token usage
  const tokenUsage = useMemo(() => {
    const current = stats?.tokenCount ?? conversationStats?.current_tokens ?? conversation?.token_usage ?? 0
    const limit = stats?.tokenLimit ?? conversationStats?.model_context_limit ?? conversation?.context_limit ?? 128000
    const percentage = (current / limit) * 100
    return { current, limit, percentage, warning: percentage > 80 }
  }, [stats, conversationStats, conversation])

  // Calculate context usage from stats
  const contextUsage = conversationStats?.context_usage_percentage

  return (
    <BarContainer
      $position={position}
      $compact={compact}
      initial={{ opacity: 0, y: position === 'top' ? -10 : 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
    >
      <MainRow>
        {/* Ecosystem Context */}
        {ecosystem && (
          <ContextSection
            $clickable={!!onContextClick}
            onClick={() => onContextClick?.('ecosystem', ecosystem.id)}
          >
            {ecosystem.logo_url ? (
              <SmallAvatar src={ecosystem.logo_url}>{ecosystem.name.charAt(0)}</SmallAvatar>
            ) : (
              <ContextIcon $color="#3f51b5">
                <EcosystemIcon sx={{ fontSize: '0.9rem' }} />
              </ContextIcon>
            )}
            <Box>
              <ContextLabel>Ecosystem</ContextLabel>
              <ContextValue>{ecosystem.name}</ContextValue>
            </Box>
          </ContextSection>
        )}

        {/* Agent Context */}
        {agent && (
          <ContextSection
            $clickable={!!onContextClick}
            onClick={() => onContextClick?.('agent', agent.id)}
          >
            {agent.avatar_url ? (
              <SmallAvatar src={agent.avatar_url}>{agent.name.charAt(0)}</SmallAvatar>
            ) : (
              <ContextIcon $color="#e91e63">
                <AgentIcon sx={{ fontSize: '0.9rem' }} />
              </ContextIcon>
            )}
            <Box>
              <ContextLabel>Agent</ContextLabel>
              <ContextValue>{agent.name}</ContextValue>
            </Box>
          </ContextSection>
        )}

        {/* Quick Metrics — delegate to ChatSessionHUD when available */}
        {showMetrics && compact && sessionHud && (
          <ChatSessionHUD hud={sessionHud} isLoading={sessionHudLoading} variant="compact" />
        )}

        {showMetrics && !compact && (
          <>
            {/* Token Usage */}
            <MetricBadge $color={tokenUsage.warning ? '#ffc107' : '#00f0ff'} $glow={tokenUsage.warning}>
              <TokenIcon sx={{ fontSize: '0.85rem' }} />
              <Box>
                <MetricValue>
                  {formatNumber(tokenUsage.current)} / {formatNumber(tokenUsage.limit)}
                </MetricValue>
                <TokenBar $percentage={tokenUsage.percentage} $warning={tokenUsage.warning} />
              </Box>
            </MetricBadge>

            {/* Message Count */}
            {conversation?.message_count !== undefined && (
              <MetricBadge>
                <ConversationIcon sx={{ fontSize: '0.85rem', color: 'var(--game-primary)' }} />
                <MetricValue>{conversation.message_count}</MetricValue>
                <MetricLabel>msgs</MetricLabel>
              </MetricBadge>
            )}

            {/* Artifacts */}
            {effectiveArtifactCount > 0 && (
              <MetricBadge $color="#4caf50">
                <CuratorIcon sx={{ fontSize: '0.85rem' }} />
                <MetricValue>{effectiveArtifactCount}</MetricValue>
                <MetricLabel>context</MetricLabel>
              </MetricBadge>
            )}

            {/* Duration */}
            {conversation?.started_at && (
              <MetricBadge>
                <TimeIcon sx={{ fontSize: '0.85rem', color: 'var(--game-text-muted)' }} />
                <MetricValue>{formatDuration(conversation.started_at)}</MetricValue>
              </MetricBadge>
            )}
          </>
        )}

        <Spacer />

        {/* Actions */}
        {showActions && (
          <>
            {/* Curator Panel Toggle */}
            {onCuratorToggle && (
              <GameTooltip title={curatorPanelOpen ? 'Hide curator panel' : 'Show curator panel'}>
                <ActionButton $active={curatorPanelOpen} onClick={onCuratorToggle}>
                  <Badge
                    badgeContent={effectiveArtifactCount}
                    color="primary"
                    max={99}
                    sx={{
                      '& .MuiBadge-badge': {
                        background: 'var(--game-primary)',
                        color: 'var(--game-surface-dark)',
                        fontSize: '0.6rem',
                        minWidth: '16px',
                        height: '16px',
                      },
                    }}
                  >
                    <CuratorIcon fontSize="small" />
                  </Badge>
                </ActionButton>
              </GameTooltip>
            )}

            {/* Expand/Collapse stats row */}
            {collapsible && (
              <GameTooltip title={isExpanded ? 'Hide stats' : 'Show more stats'}>
                <ActionButton onClick={() => setIsExpanded(!isExpanded)} $active={isExpanded}>
                  {isExpanded ? <CollapseIcon fontSize="small" /> : <ExpandIcon fontSize="small" />}
                </ActionButton>
              </GameTooltip>
            )}
          </>
        )}
      </MainRow>

      {/* Expanded Section */}
      <Collapse in={isExpanded}>
        <ExpandedSection>
          {/* Ecosystem Stats */}
          {ecosystem && (
            <>
              <StatCard>
                <StatValue>{ecosystem.agent_count || 0}</StatValue>
                <StatLabel>Agents</StatLabel>
              </StatCard>
              <StatCard>
                <StatValue>{ecosystem.user_count || 0}</StatValue>
                <StatLabel>Users</StatLabel>
              </StatCard>
              <StatCard>
                <StatValue>{ecosystem.content_count || 0}</StatValue>
                <StatLabel>Content</StatLabel>
              </StatCard>
            </>
          )}

          {/* Conversation Stats */}
          {sessionHud ? (
            <Box sx={{ flex: 1, minWidth: 200, px: 1 }}>
              <ChatSessionHUD hud={sessionHud} isLoading={sessionHudLoading} variant="expanded" />
            </Box>
          ) : conversationStats && (
            <>
              <Divider orientation="vertical" flexItem sx={{ borderColor: 'var(--game-border-subtle)' }} />
              <StatCard>
                <StatValue>{conversationStats.tools_count || 0}</StatValue>
                <StatLabel>Tools</StatLabel>
              </StatCard>
              <StatCard>
                <StatValue>{conversationStats.file_count || 0}</StatValue>
                <StatLabel>Files</StatLabel>
              </StatCard>
              {contextUsage !== undefined && (
                <StatCard>
                  <StatValue>{Math.round(contextUsage)}%</StatValue>
                  <StatLabel>Context</StatLabel>
                </StatCard>
              )}
            </>
          )}

          {/* User Context */}
          {user && (
            <>
              <Divider orientation="vertical" flexItem sx={{ borderColor: 'var(--game-border-subtle)' }} />
              <ContextSection>
                {user.avatar_url ? (
                  <SmallAvatar src={user.avatar_url}>{user.display_name.charAt(0)}</SmallAvatar>
                ) : (
                  <ContextIcon $color="#9c27b0">
                    <UserIcon sx={{ fontSize: '0.9rem' }} />
                  </ContextIcon>
                )}
                <Box>
                  <ContextLabel>{user.ecosystem_role || 'User'}</ContextLabel>
                  <ContextValue>{user.display_name}</ContextValue>
                </Box>
              </ContextSection>
              {user.memory_count !== undefined && user.memory_count > 0 && (
                <MetricBadge $color="#673ab7">
                  <MemoryIcon sx={{ fontSize: '0.85rem' }} />
                  <MetricValue>{user.memory_count}</MetricValue>
                  <MetricLabel>memories</MetricLabel>
                </MetricBadge>
              )}
            </>
          )}

          {/* Tools Used */}
          {conversation?.tools_used && conversation.tools_used.length > 0 && (
            <>
              <Divider orientation="vertical" flexItem sx={{ borderColor: 'var(--game-border-subtle)' }} />
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <ActionIcon sx={{ fontSize: '0.9rem', color: 'var(--game-text-muted)' }} />
                <Typography
                  variant="caption"
                  sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}
                >
                  Tools:
                </Typography>
                {conversation.tools_used.slice(0, 4).map((tool, i) => (
                  <GameChip
                    key={i}
                    label={tool}
                    size="small"
                    sx={{
                      height: '18px',
                      fontSize: '0.6rem',
                      background: 'rgba(0, 240, 255, 0.1)',
                      border: '1px solid rgba(0, 240, 255, 0.2)',
                      color: 'var(--game-text-secondary)',
                    }}
                  />
                ))}
                {conversation.tools_used.length > 4 && (
                  <GameChip
                    label={`+${conversation.tools_used.length - 4}`}
                    size="small"
                    sx={{
                      height: '18px',
                      fontSize: '0.6rem',
                      background: 'rgba(100, 116, 139, 0.2)',
                      color: 'var(--game-text-muted)',
                    }}
                  />
                )}
              </Box>
            </>
          )}
        </ExpandedSection>
      </Collapse>
    </BarContainer>
  )
}

export default GameContextBar
