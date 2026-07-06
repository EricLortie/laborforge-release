import React, { useMemo, useState } from 'react'
import CheckIcon from '@mui/icons-material/Check'
import CloseIcon from '@mui/icons-material/Close'
import EditIcon from '@mui/icons-material/Edit'
import PersonIcon from '@mui/icons-material/Person'
import SearchIcon from '@mui/icons-material/Search'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Avatar,
  Box,
  CircularProgress,
  Dialog,
  DialogContent,
  DialogTitle,
  IconButton,
  InputAdornment,
  TextField,
  Typography,
  styled
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import {
  AvailableContactAgent,
  PrimaryContactAgent,
  getAvailableContactAgents,
  removePrimaryContactAgent,
  setPrimaryContactAgent
} from '../../api'
import { GameButton } from './GameButton'
import { GamePanel } from './GamePanel'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '.'
/**
 * GameProfileContactSelector Component
 *
 * A video game-styled component for selecting the primary contact agent
 * for a user's public profile. Features agent cards with ecosystem info
 * and animated selection.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameProfileContactSelectorProps {
  userId: number
  currentContactAgent: PrimaryContactAgent | null
  onAgentChange?: (agent: PrimaryContactAgent | null) => void
  readOnly?: boolean
  glowColor?: string
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const ContactAgentCard = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $selected?: boolean; $glowColor: string }>(({
  $selected,
  $glowColor,
}) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '16px',
  padding: '16px',
  borderRadius: 'var(--game-radius-md)',
  background: $selected ? `${$glowColor}15` : 'color-mix(in srgb, var(--game-text-primary) 3%, transparent)',
  border: `1px solid ${$selected ? $glowColor : 'var(--game-border-subtle)'}`,
  cursor: 'pointer',
  transition: 'all var(--game-transition-fast) ease',

  '&:hover': {
    background: `${$glowColor}10`,
    borderColor: `${$glowColor}60`,
    transform: 'translateY(-2px)',
    boxShadow: `0 8px 24px ${$glowColor}20`,
  },
}))

const AgentAvatarWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  position: 'relative',
  width: 56,
  height: 56,
  borderRadius: '50%',
  background: `linear-gradient(135deg, ${$glowColor}30, ${$glowColor}10)`,
  padding: 2,

  '& .MuiAvatar-root': {
    width: '100%',
    height: '100%',
    border: `2px solid ${$glowColor}50`,
  },
}))

const AgentInfo = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const AgentName = styled(Typography)({
  fontFamily: '"Rajdhani", sans-serif',
  fontWeight: 600,
  fontSize: '1rem',
  color: 'var(--game-text-primary)',
  whiteSpace: 'nowrap',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
})

const EcosystemBadge = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  display: 'inline-flex',
  alignItems: 'center',
  gap: '4px',
  padding: '2px 8px',
  borderRadius: '4px',
  background: `${$glowColor}15`,
  border: `1px solid ${$glowColor}30`,
  fontSize: '0.75rem',
  color: $glowColor,
  fontFamily: '"Rajdhani", sans-serif',
  fontWeight: 500,
}))

const PersonaPreview = styled(Typography)({
  fontSize: '0.8rem',
  color: 'var(--game-text-muted)',
  marginTop: '4px',
  display: '-webkit-box',
  WebkitLineClamp: 2,
  WebkitBoxOrient: 'vertical',
  overflow: 'hidden',
  lineHeight: 1.4,
})

const SelectedIndicator = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: 28,
  height: 28,
  borderRadius: '50%',
  background: $glowColor,
  // Dark foreground for the checkmark over the bright accent background.
  // `--game-text-on-primary` resolves to a contrast-safe color when a
  // brand defines it; falls back to black for the default midnight preset.
  color: 'var(--game-text-on-primary, #000)',
  flexShrink: 0,
}))

const CurrentAgentDisplay = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string; $hasAgent: boolean }>(({
  $glowColor,
  $hasAgent,
}) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
  padding: '12px 16px',
  borderRadius: 'var(--game-radius-md)',
  background: $hasAgent ? `${$glowColor}08` : 'color-mix(in srgb, var(--game-text-primary) 3%, transparent)',
  border: `1px solid ${$hasAgent ? `${$glowColor}40` : 'var(--game-border-subtle)'}`,
}))

const NoAgentPlaceholder = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  color: 'var(--game-text-muted)',
  fontStyle: 'italic',
  fontSize: '0.875rem',
})

const StyledDialogTitle = styled(DialogTitle, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  borderBottom: '1px solid var(--game-border-subtle)',
  background: `linear-gradient(180deg, ${$glowColor}08 0%, transparent 100%)`,
  fontFamily: '"Rajdhani", "Orbitron", sans-serif',
}))

const SearchField = styled(TextField, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  marginBottom: '16px',
  '& .MuiOutlinedInput-root': {
    background: 'var(--game-surface-dark)',
    borderRadius: 'var(--game-radius-sm)',
    '& fieldset': {
      borderColor: 'var(--game-border-medium)',
    },
    '&:hover fieldset': {
      borderColor: `${$glowColor}50`,
    },
    '&.Mui-focused fieldset': {
      borderColor: $glowColor,
    },
  },
  '& .MuiInputBase-input': {
    color: 'var(--game-text-primary)',
    fontFamily: '"Rajdhani", sans-serif',
  },
}))

const AgentList = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '8px',
  maxHeight: '400px',
  overflowY: 'auto',
  paddingRight: '8px',

  '&::-webkit-scrollbar': {
    width: '6px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'var(--game-surface-dark)',
    borderRadius: '3px',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'color-mix(in srgb, var(--game-text-primary) 20%, transparent)',
    borderRadius: '3px',
    '&:hover': {
      background: 'color-mix(in srgb, var(--game-text-primary) 30%, transparent)',
    },
  },
})

const GroupHeader = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  fontFamily: '"Rajdhani", sans-serif',
  fontWeight: 600,
  fontSize: '0.875rem',
  color: $glowColor,
  textTransform: 'uppercase',
  letterSpacing: '0.1em',
  padding: '8px 0',
  marginTop: '8px',
  borderTop: '1px solid var(--game-border-subtle)',

  '&:first-of-type': {
    marginTop: 0,
    borderTop: 'none',
  },
}))

// =============================================================================
// COMPONENT
// =============================================================================

export function GameProfileContactSelector({
  userId,
  currentContactAgent,
  onAgentChange,
  readOnly = false,
  glowColor = 'var(--game-primary)',
}: GameProfileContactSelectorProps) {
  const [dialogOpen, setDialogOpen] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const queryClient = useQueryClient()

  // Fetch available agents
  const { data: availableData, isLoading } = useQuery({
    queryKey: ['availableContactAgents', userId],
    queryFn: () => getAvailableContactAgents(userId).then(res => res.data),
    enabled: dialogOpen,
  })

  // Set primary contact mutation
  const setAgentMutation = useMutation({
    mutationFn: (agentId: number) => setPrimaryContactAgent(userId, agentId),
    onSuccess: (response) => {
      queryClient.invalidateQueries({ queryKey: ['availableContactAgents', userId] })
      onAgentChange?.(response.data.primary_contact_agent)
      setDialogOpen(false)
    },
  })

  // Remove primary contact mutation
  const removeAgentMutation = useMutation({
    mutationFn: () => removePrimaryContactAgent(userId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['availableContactAgents', userId] })
      onAgentChange?.(null)
      setDialogOpen(false)
    },
  })

  // Filter and group agents by ecosystem
  const groupedAgents = useMemo(() => {
    if (!availableData?.agents) return {}

    const filtered = searchQuery
      ? availableData.agents.filter(agent =>
          agent.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
          agent.ecosystem_name.toLowerCase().includes(searchQuery.toLowerCase()) ||
          agent.slug.toLowerCase().includes(searchQuery.toLowerCase())
        )
      : availableData.agents

    return filtered.reduce((acc, agent) => {
      const key = agent.ecosystem_name
      if (!acc[key]) acc[key] = []
      acc[key].push(agent)
      return acc
    }, {} as Record<string, AvailableContactAgent[]>)
  }, [availableData?.agents, searchQuery])

  const handleSelectAgent = (agent: AvailableContactAgent) => {
    if (currentContactAgent?.id === agent.id) {
      removeAgentMutation.mutate()
    } else {
      setAgentMutation.mutate(agent.id)
    }
  }

  return (
    <>
      <GamePanel
        title="Primary Contact"
        subtitle="Agent who handles your communications"
        icon={<AgentIcon />}
        glowColor={glowColor}
        actions={
          !readOnly && (
            <GameTooltip title="Change contact agent">
              <IconButton
                size="small"
                onClick={() => setDialogOpen(true)}
                sx={{ color: 'var(--game-text-secondary)' }}
              >
                <EditIcon />
              </IconButton>
            </GameTooltip>
          )
        }
      >
        <CurrentAgentDisplay $glowColor={glowColor} $hasAgent={!!currentContactAgent}>
          {currentContactAgent ? (
            <>
              <AgentAvatarWrapper $glowColor={glowColor}>
                <Avatar src={currentContactAgent.avatar_url || undefined}>
                  {currentContactAgent.name[0]}
                </Avatar>
              </AgentAvatarWrapper>
              <AgentInfo>
                <AgentName>{currentContactAgent.name}</AgentName>
                <EcosystemBadge $glowColor={glowColor}>
                  {currentContactAgent.ecosystem_name}
                </EcosystemBadge>
              </AgentInfo>
            </>
          ) : (
            <NoAgentPlaceholder>
              <PersonIcon fontSize="small" />
              <span>No contact agent selected</span>
            </NoAgentPlaceholder>
          )}
        </CurrentAgentDisplay>
      </GamePanel>

      {/* Agent Selection Dialog */}
      <Dialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        maxWidth="sm"
        fullWidth
        PaperProps={{
          sx: {
            background: 'var(--game-surface-medium)',
            backdropFilter: 'blur(var(--game-blur-strong))',
            border: '1px solid var(--game-border-subtle)',
            borderRadius: 'var(--game-radius-lg)',
          },
        }}
      >
        <StyledDialogTitle $glowColor={glowColor}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <AgentIcon sx={{ color: glowColor }} />
            Select Contact Agent
          </Box>
          <IconButton
            onClick={() => setDialogOpen(false)}
            size="small"
            sx={{ color: 'var(--game-text-secondary)' }}
          >
            <CloseIcon />
          </IconButton>
        </StyledDialogTitle>

        <DialogContent sx={{ pt: 2 }}>
          <SearchField
            $glowColor={glowColor}
            placeholder="Search agents..."
            size="small"
            fullWidth
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon sx={{ color: 'var(--game-text-muted)' }} />
                </InputAdornment>
              ),
            }}
          />

          {isLoading ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
              <CircularProgress size={32} sx={{ color: glowColor }} />
            </Box>
          ) : (
            <AgentList>
              {/* Option to remove contact agent */}
              {currentContactAgent && (
                <ContactAgentCard
                  $glowColor={glowColor}
                  onClick={() => removeAgentMutation.mutate()}
                  whileHover={{ scale: 1.01 }}
                  whileTap={{ scale: 0.99 }}
                >
                  <Box
                    sx={{
                      width: 56,
                      height: 56,
                      borderRadius: '50%',
                      background: 'color-mix(in srgb, var(--game-text-primary) 5%, transparent)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <CloseIcon sx={{ color: 'var(--game-text-muted)' }} />
                  </Box>
                  <AgentInfo>
                    <AgentName sx={{ color: 'var(--game-text-secondary)' }}>
                      Remove Contact Agent
                    </AgentName>
                    <PersonaPreview>
                      Clear your primary contact agent selection
                    </PersonaPreview>
                  </AgentInfo>
                </ContactAgentCard>
              )}

              {/* Grouped agent list */}
              {Object.entries(groupedAgents).map(([ecosystemName, agents]) => (
                <React.Fragment key={ecosystemName}>
                  <GroupHeader $glowColor={glowColor}>{ecosystemName}</GroupHeader>
                  <AnimatePresence mode="popLayout">
                    {agents.map((agent) => {
                      const isSelected = currentContactAgent?.id === agent.id
                      return (
                        <ContactAgentCard
                          key={agent.id}
                          $selected={isSelected}
                          $glowColor={glowColor}
                          onClick={() => handleSelectAgent(agent)}
                          initial={{ opacity: 0, y: 10 }}
                          animate={{ opacity: 1, y: 0 }}
                          exit={{ opacity: 0, y: -10 }}
                          whileHover={{ scale: 1.01 }}
                          whileTap={{ scale: 0.99 }}
                        >
                          <AgentAvatarWrapper $glowColor={glowColor}>
                            <Avatar src={agent.avatar_url || undefined}>
                              {agent.name[0]}
                            </Avatar>
                          </AgentAvatarWrapper>
                          <AgentInfo>
                            <AgentName>{agent.name}</AgentName>
                            <EcosystemBadge $glowColor={glowColor}>
                              {agent.ecosystem_name}
                            </EcosystemBadge>
                            {agent.persona && (
                              <PersonaPreview>{agent.persona}</PersonaPreview>
                            )}
                          </AgentInfo>
                          {isSelected && (
                            <SelectedIndicator
                              $glowColor={glowColor}
                              initial={{ scale: 0 }}
                              animate={{ scale: 1 }}
                            >
                              <CheckIcon fontSize="small" />
                            </SelectedIndicator>
                          )}
                        </ContactAgentCard>
                      )
                    })}
                  </AnimatePresence>
                </React.Fragment>
              ))}

              {Object.keys(groupedAgents).length === 0 && !isLoading && (
                <Box sx={{ textAlign: 'center', py: 4, color: 'var(--game-text-muted)' }}>
                  <Typography variant="body2">
                    {searchQuery ? 'No agents match your search' : 'No agents available'}
                  </Typography>
                </Box>
              )}
            </AgentList>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}

export default GameProfileContactSelector
