import { useMemo, useState } from 'react'
import FeaturedIcon from '@mui/icons-material/AutoAwesome'
import ChatIcon from '@mui/icons-material/Chat'
import StatusIcon from '@mui/icons-material/Circle'
import CloseIcon from '@mui/icons-material/Close'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import DotIcon from '@mui/icons-material/FiberManualRecord'
import AgentIcon from '@mui/icons-material/Person'
import RefreshIcon from '@mui/icons-material/Refresh'
import SearchIcon from '@mui/icons-material/Search'
import StarIcon from '@mui/icons-material/Star'
import {
  Box,
  Chip,
  CircularProgress,
  Collapse,
  IconButton,
  InputAdornment,
  TextField,
  Typography,
  alpha,
  styled
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { api } from '../../api'
import { listAgents, type AgentListItem } from '../../api/a2a'
import { SafeAvatar } from '../common'
import { logger } from '../../utils/logger'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameChip, GameTooltip } from '../game'

const log = logger.scope('GameAgentDiscoveryPanel')

/**
 * GameAgentDiscoveryPanel Component
 *
 * Game-themed agent discovery panel for browsing and starting
 * conversations with agents in the current ecosystem.
 */

// =============================================================================
// PRESENCE TYPES & HELPERS
// =============================================================================

interface AgentPresence {
  agent_id: number
  status: string
  mood?: string
  current_activity?: string
  open_to_chat: boolean
  last_seen_at?: string
}

interface AgentWithPresence {
  id: number
  slug: string
  name: string
  presence?: AgentPresence | null
}

const PRESENCE_COLORS: Record<string, string> = {
  available: '#22c55e',  // green
  social: '#3b82f6',     // blue
  exploring: '#a855f7',  // purple
  busy: '#f59e0b',       // amber
  away: '#64748b',       // gray
  unknown: '#64748b',    // gray
}

const PRESENCE_LABELS: Record<string, string> = {
  available: 'Available',
  social: 'Social',
  exploring: 'Exploring',
  busy: 'Busy',
  away: 'Away',
  unknown: 'Offline',
}

// =============================================================================
// TYPES
// =============================================================================

export interface GameAgentDiscoveryPanelProps {
  /** Ecosystem slug to fetch agents from */
  ecosystemSlug: string
  /** Currently selected agent ID (to highlight) */
  currentAgentId?: number
  /** Called when an agent is selected to chat */
  onSelectAgent?: (agent: AgentListItem) => void
  /** Called when panel is closed */
  onClose?: () => void
  /** Position of the panel */
  position?: 'left' | 'right'
  /** Panel width */
  size?: number | string
  /** Show panel header */
  showHeader?: boolean
  /** Compact mode */
  compact?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const PanelContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $position: string; $size: number | string }>(
  ({ $position, $size }) => ({
    display: 'flex',
    flexDirection: 'column',
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
    borderLeft: $position === 'right' ? '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))' : 'none',
    borderRight: $position === 'left' ? '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))' : 'none',
    width: typeof $size === 'number' ? `${$size}px` : $size,
    height: '100%',
    overflow: 'hidden',
    position: 'relative',

    '&::before': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: 0,
      right: 0,
      height: '100px',
      background: 'linear-gradient(180deg, rgba(0, 240, 255, 0.03) 0%, transparent 100%)',
      pointerEvents: 'none',
    },
  })
)

const PanelHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
  padding: '12px 16px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  background: 'rgba(0, 240, 255, 0.02)',
})

const HeaderIcon = styled(Box)({
  width: '32px',
  height: '32px',
  borderRadius: '8px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'linear-gradient(135deg, rgba(0, 240, 255, 0.15) 0%, rgba(0, 200, 255, 0.05) 100%)',
  border: '1px solid var(--game-primary, #00f0ff)',
  color: 'var(--game-primary, #00f0ff)',
  boxShadow: '0 0 10px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
})

const HeaderTitle = styled(Typography)({
  flex: 1,
  fontFamily: 'var(--game-font-heading)',
  fontWeight: 600,
  fontSize: '0.95rem',
  color: 'var(--game-text-primary, #ffffff)',
  letterSpacing: '0.02em',
})

const ActionButton = styled(IconButton)({
  padding: '6px',
  color: 'var(--game-text-muted, #64748b)',
  transition: 'all 0.2s ease',
  '&:hover': {
    color: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.1)',
  },
})

const SearchContainer = styled(Box)({
  padding: '8px 12px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
})

const StyledTextField = styled(TextField)({
  '& .MuiOutlinedInput-root': {
    background: 'rgba(0, 0, 0, 0.2)',
    borderRadius: '8px',
    fontSize: '0.85rem',
    '& fieldset': {
      borderColor: 'var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
    },
    '&:hover fieldset': {
      borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    },
    '&.Mui-focused fieldset': {
      borderColor: 'var(--game-primary, #00f0ff)',
      borderWidth: '1px',
    },
  },
  '& .MuiOutlinedInput-input': {
    padding: '8px 12px',
    color: 'var(--game-text-primary, #ffffff)',
    '&::placeholder': {
      color: 'var(--game-text-muted, #64748b)',
    },
  },
})

const ContentArea = styled(Box)({
  flex: 1,
  overflow: 'auto',
  padding: '12px',
  display: 'flex',
  flexDirection: 'column',
  gap: '8px',

  '&::-webkit-scrollbar': {
    width: '6px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    borderRadius: '3px',
    '&:hover': {
      background: 'var(--game-primary, #00f0ff)',
    },
  },
})

const AgentCard = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $selected?: boolean; $compact?: boolean }>(
  ({ $selected, $compact }) => ({
    display: 'flex',
    alignItems: 'flex-start',
    gap: $compact ? '8px' : '12px',
    padding: $compact ? '8px' : '12px',
    borderRadius: '10px',
    background: $selected
      ? 'rgba(0, 240, 255, 0.1)'
      : 'var(--game-surface-medium, rgba(15, 30, 50, 0.6))',
    border: `1px solid ${$selected ? 'var(--game-primary, #00f0ff)' : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'}`,
    cursor: 'pointer',
    transition: 'all 0.2s ease',

    '&:hover': {
      background: 'rgba(0, 240, 255, 0.08)',
      borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
      transform: 'translateX(2px)',
    },
  })
)

const AgentAvatar = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $compact?: boolean }>(({ $compact }) => ({
  width: $compact ? '32px' : '40px',
  height: $compact ? '32px' : '40px',
  borderRadius: '10px',
  overflow: 'hidden',
  flexShrink: 0,
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.2))',
}))

const AgentInfo = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const AgentName = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $compact?: boolean }>(({ $compact }) => ({
  fontFamily: 'var(--game-font-heading)',
  fontWeight: 600,
  fontSize: $compact ? '0.85rem' : '0.9rem',
  color: 'var(--game-text-primary, #ffffff)',
  display: 'flex',
  alignItems: 'center',
  gap: '6px',
}))

const AgentDescription = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.75rem',
  color: 'var(--game-text-secondary, #94a3b8)',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  display: '-webkit-box',
  WebkitLineClamp: 2,
  WebkitBoxOrient: 'vertical',
  marginTop: '4px',
})

const AgentTags = styled(Box)({
  display: 'flex',
  flexWrap: 'wrap',
  gap: '4px',
  marginTop: '6px',
})

const TagChip = styled(Chip)({
  height: '18px',
  fontSize: '0.65rem',
  fontFamily: 'var(--game-font-body)',
  background: 'rgba(0, 240, 255, 0.08)',
  border: '1px solid rgba(0, 240, 255, 0.15)',
  color: 'var(--game-text-muted, #64748b)',
  '& .MuiChip-label': {
    padding: '0 6px',
  },
})

const ChatButton = styled(IconButton)({
  padding: '6px',
  borderRadius: '8px',
  background: 'rgba(0, 240, 255, 0.1)',
  border: '1px solid var(--game-primary, #00f0ff)',
  color: 'var(--game-primary, #00f0ff)',
  transition: 'all 0.2s ease',

  '&:hover': {
    background: 'var(--game-primary, #00f0ff)',
    color: 'var(--game-surface-dark, #0a1929)',
    boxShadow: '0 0 12px var(--game-primary-glow, rgba(0, 240, 255, 0.4))',
  },
})

const EmptyState = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '32px 16px',
  textAlign: 'center',
  color: 'var(--game-text-muted, #64748b)',
})

const LoadingState = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '32px 16px',
  gap: '12px',
})

const PresenceIndicator = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: string }>(({ $status }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  '& .status-dot': {
    width: '8px',
    height: '8px',
    borderRadius: '50%',
    backgroundColor: PRESENCE_COLORS[$status] || PRESENCE_COLORS.unknown,
    boxShadow: `0 0 6px ${PRESENCE_COLORS[$status] || PRESENCE_COLORS.unknown}`,
  },
}))

const PresenceText = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.7rem',
  color: 'var(--game-text-muted, #64748b)',
  fontStyle: 'italic',
  marginTop: '2px',
})

// =============================================================================
// COMPONENT
// =============================================================================

export function GameAgentDiscoveryPanel({
  ecosystemSlug,
  currentAgentId,
  onSelectAgent,
  onClose,
  position = 'left',
  size = 320,
  showHeader = true,
  compact = false,
}: GameAgentDiscoveryPanelProps) {
  const [searchQuery, setSearchQuery] = useState('')
  const [isCollapsed, setIsCollapsed] = useState(false)

  // Fetch agents from ADP API
  const {
    data: agentsData,
    isLoading,
    isError,
    refetch,
  } = useQuery({
    queryKey: ['adp-agents', ecosystemSlug, searchQuery],
    queryFn: () => listAgents({ ecosystem: ecosystemSlug, search: searchQuery || undefined }),
    staleTime: 30000, // 30 seconds
  })

  const agents = agentsData?.agents || []

  // Fetch presence data from discovery API
  const { data: presenceData } = useQuery({
    queryKey: ['agents-with-presence', ecosystemSlug],
    queryFn: async () => {
      try {
        const response = await api.get<AgentWithPresence[]>('/api/discovery/agents/with-presence')
        return response.data
      } catch (error) {
        log.warn('Failed to fetch presence data:', error)
        return []
      }
    },
    staleTime: 15000, // 15 seconds - refresh presence more frequently
    enabled: agents.length > 0,
  })

  // Create a map of agent_id -> presence for quick lookup
  const presenceMap = useMemo(() => {
    const map = new Map<number, AgentPresence>()
    if (presenceData) {
      for (const agent of presenceData) {
        if (agent.presence) {
          map.set(agent.id, agent.presence)
        }
      }
    }
    return map
  }, [presenceData])

  // Filter and sort agents
  const filteredAgents = useMemo(() => {
    let result = [...agents]

    // Sort: featured first, then alphabetically
    result.sort((a, b) => {
      // Featured agents first (check metadata)
      const aFeatured = a.metadata?.featured || false
      const bFeatured = b.metadata?.featured || false
      if (aFeatured !== bFeatured) return bFeatured ? 1 : -1

      // Then alphabetically by name
      return (a.name || a.id).localeCompare(b.name || b.id)
    })

    return result
  }, [agents])

  // Handle agent selection
  const handleSelectAgent = (agent: AgentListItem) => {
    onSelectAgent?.(agent)
  }

  // Loading state
  if (isLoading) {
    return (
      <PanelContainer
        $position={position}
        $size={size}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
      >
        {showHeader && (
          <PanelHeader>
            <HeaderIcon>
              <AgentIcon fontSize="small" />
            </HeaderIcon>
            <HeaderTitle>Agents</HeaderTitle>
          </PanelHeader>
        )}
        <LoadingState>
          <CircularProgress
            size={24}
            sx={{ color: 'var(--game-primary, #00f0ff)' }}
          />
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}
          >
            Discovering agents...
          </Typography>
        </LoadingState>
      </PanelContainer>
    )
  }

  // Error state
  if (isError) {
    return (
      <PanelContainer
        $position={position}
        $size={size}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
      >
        {showHeader && (
          <PanelHeader>
            <HeaderIcon>
              <AgentIcon fontSize="small" />
            </HeaderIcon>
            <HeaderTitle>Agents</HeaderTitle>
            {onClose && (
              <ActionButton onClick={onClose} size="small">
                <CloseIcon fontSize="small" />
              </ActionButton>
            )}
          </PanelHeader>
        )}
        <EmptyState>
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-error, #ff5252)', fontFamily: 'var(--game-font-body)' }}
          >
            Failed to load agents
          </Typography>
          <ActionButton onClick={() => refetch()} sx={{ mt: 1 }}>
            <RefreshIcon fontSize="small" />
          </ActionButton>
        </EmptyState>
      </PanelContainer>
    )
  }

  return (
    <PanelContainer
      $position={position}
      $size={size}
      initial={{ opacity: 0, x: position === 'left' ? -20 : 20 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ duration: 0.2 }}
    >
      {/* Header */}
      {showHeader && (
        <PanelHeader>
          <HeaderIcon>
            <AgentIcon fontSize="small" />
          </HeaderIcon>
          <HeaderTitle>
            Agents
            {filteredAgents.length > 0 && (
              <GameChip
                label={filteredAgents.length}
                size="small"
                sx={{
                  ml: 1,
                  height: '18px',
                  fontSize: '0.7rem',
                  background: 'rgba(0, 240, 255, 0.15)',
                  color: 'var(--game-primary)',
                  '& .MuiChip-label': { px: 1 },
                }}
              />
            )}
          </HeaderTitle>
          <GameTooltip title="Refresh">
            <ActionButton onClick={() => refetch()} size="small">
              <RefreshIcon fontSize="small" />
            </ActionButton>
          </GameTooltip>
          <ActionButton onClick={() => setIsCollapsed(!isCollapsed)} size="small">
            {isCollapsed ? <ExpandIcon fontSize="small" /> : <CollapseIcon fontSize="small" />}
          </ActionButton>
          {onClose && (
            <ActionButton onClick={onClose} size="small">
              <CloseIcon fontSize="small" />
            </ActionButton>
          )}
        </PanelHeader>
      )}

      <Collapse in={!isCollapsed}>
        {/* Search */}
        <SearchContainer>
          <StyledTextField
            size="small"
            fullWidth
            placeholder="Search agents..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon sx={{ fontSize: '1rem', color: 'var(--game-text-muted)' }} />
                </InputAdornment>
              ),
            }}
          />
        </SearchContainer>

        {/* Agent List */}
        <ContentArea>
          {filteredAgents.length === 0 ? (
            <EmptyState>
              <Typography
                variant="body2"
                sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}
              >
                {searchQuery ? 'No agents match your search' : 'No agents available'}
              </Typography>
            </EmptyState>
          ) : (
            <AnimatePresence>
              {filteredAgents.map((agent) => {
                const agentId = agent.metadata?.agent_id
                const isSelected = agentId === currentAgentId
                const isFeatured = agent.metadata?.featured
                const capabilities = agent.capabilities || []

                // Get presence for this agent
                const presence = agentId ? presenceMap.get(agentId) : undefined
                const presenceStatus = presence?.status || 'unknown'
                const presenceLabel = PRESENCE_LABELS[presenceStatus] || 'Offline'
                const presenceMood = presence?.mood
                const presenceActivity = presence?.current_activity

                return (
                  <AgentCard
                    key={agent.id}
                    $selected={isSelected}
                    $compact={compact}
                    onClick={() => handleSelectAgent(agent)}
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: -10 }}
                    transition={{ duration: 0.15 }}
                    whileHover={{ scale: 1.01 }}
                    whileTap={{ scale: 0.99 }}
                  >
                    <AgentAvatar $compact={compact}>
                      <SafeAvatar
                        src={agent.metadata?.avatar_url}
                        alt={agent.name}
                        sx={{ width: '100%', height: '100%' }}
                      >
                        {agent.name?.charAt(0) || 'A'}
                      </SafeAvatar>
                    </AgentAvatar>

                    <AgentInfo>
                      <AgentName $compact={compact}>
                        {agent.name}
                        {/* Presence status indicator */}
                        <GameTooltip title={presenceMood || presenceLabel}>
                          <PresenceIndicator $status={presenceStatus}>
                            <Box className="status-dot" />
                          </PresenceIndicator>
                        </GameTooltip>
                        {isFeatured && (
                          <GameTooltip title="Featured agent">
                            <StarIcon
                              sx={{
                                fontSize: '0.9rem',
                                color: 'var(--game-warning, #ffaa00)',
                              }}
                            />
                          </GameTooltip>
                        )}
                      </AgentName>

                      {/* Show presence activity/mood if available */}
                      {!compact && (presenceMood || presenceActivity) && (
                        <PresenceText>
                          {presenceActivity || presenceMood}
                        </PresenceText>
                      )}

                      {!compact && agent.description && (
                        <AgentDescription>{agent.description}</AgentDescription>
                      )}

                      {!compact && capabilities.length > 0 && (
                        <AgentTags>
                          {capabilities.slice(0, 3).map((cap) => (
                            <TagChip key={cap} label={cap} size="small" />
                          ))}
                          {capabilities.length > 3 && (
                            <TagChip label={`+${capabilities.length - 3}`} size="small" />
                          )}
                        </AgentTags>
                      )}
                    </AgentInfo>

                    <GameTooltip title={presence?.open_to_chat === false ? 'Not available for chat' : 'Start chat'}>
                      <ChatButton
                        size="small"
                        onClick={(e) => {
                          e.stopPropagation()
                          handleSelectAgent(agent)
                        }}
                        sx={{
                          opacity: presence?.open_to_chat === false ? 0.5 : 1,
                        }}
                      >
                        <ChatIcon sx={{ fontSize: compact ? '0.9rem' : '1rem' }} />
                      </ChatButton>
                    </GameTooltip>
                  </AgentCard>
                )
              })}
            </AnimatePresence>
          )}
        </ContentArea>
      </Collapse>
    </PanelContainer>
  )
}

export default GameAgentDiscoveryPanel
