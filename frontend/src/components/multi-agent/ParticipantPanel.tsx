import React, { useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import GroupIcon from '@mui/icons-material/Group'
import {
  AccordionDetails,
  AccordionSummary,
  Avatar,
  Badge,
  Box,
  Divider,
  Fab,
  List,
  ListItem,
  ListItemAvatar,
  ListItemText,
  Paper,
  SwipeableDrawer,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { CardMetricRow } from '../card'
import { GameAccordion, GameChip } from '../game'

export interface Participant {
  id: number
  type: 'user' | 'agent' | 'system'
  name: string
  role?: string
  expertise?: string
  color?: string
  icon?: string
  isActive?: boolean
  messageCount?: number
  capabilities?: string[] // Used to surface agent jobs/capability badges in roster
}

export interface ConversationState {
  phase?: string
  turnCount?: number
  maxTurns?: number
  nextSpeaker?: Participant
  status?: string
}

export interface ConversationRules {
  max_turns?: number
  routing_strategy?: string
  allow_agent_handoff?: boolean
  require_consensus?: boolean
  max_agent_responses_per_message?: number
  [key: string]: any
}

export interface ParticipantPanelProps {
  participants: Participant[]
  currentState: ConversationState
  conversationRules?: ConversationRules
  conversationType?: string
  orchestrationMode?: string
  leftOffset?: number
  isMainSidebar?: boolean
}

// Color palette for agents (same as AgentMessageBubble)
const AGENT_COLORS = [
  '#1976d2', '#2e7d32', '#ed6c02', '#9c27b0', '#d32f2f',
  '#0288d1', '#f57c00', '#5e35b1', '#00897b', '#c62828'
]

const getAgentColor = (agentId: number): string => {
  return AGENT_COLORS[agentId % AGENT_COLORS.length]
}

const ParticipantPanel: React.FC<ParticipantPanelProps> = ({
  participants,
  currentState,
  conversationRules,
  conversationType,
  orchestrationMode,
  leftOffset = 0,
  isMainSidebar = false
}) => {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const [mobileDrawerOpen, setMobileDrawerOpen] = useState(false)
  const [rulesExpanded, setRulesExpanded] = useState(false)

  // Panel content (same for desktop and mobile)
  const panelContent = (
    <Box sx={{ height: '100%', display: 'flex', flexDirection: 'column' }}>
      {/* Current State Card */}
      <Paper
        sx={{
          p: 2,
          mb: 2,
          bgcolor: 'var(--game-primary-glow)',
          border: '1px solid var(--game-primary)',
        }}
        elevation={0}
      >
        <Typography variant="subtitle2" fontWeight="bold" gutterBottom color="primary.dark">
          Current State
        </Typography>

        <CardMetricRow
          metrics={[
            ...(currentState.phase
              ? [{ label: 'Phase', value: currentState.phase }]
              : []),
            ...(currentState.turnCount !== undefined && currentState.maxTurns !== undefined
              ? [{
                  label: 'Turn',
                  value: `${currentState.turnCount}/${currentState.maxTurns}`
                }]
              : [])
          ]}
        />

        {/* Next Speaker */}
        {currentState.nextSpeaker && (
          <Box sx={{ mt: 1.5 }}>
            <Typography variant="caption" color="text.secondary" gutterBottom>
              Next Speaker:
            </Typography>
            <GameChip
              avatar={
                <Avatar
                  sx={{
                    bgcolor: currentState.nextSpeaker.color || getAgentColor(currentState.nextSpeaker.id),
                    width: 24,
                    height: 24,
                    fontSize: '0.75rem'
                  }}
                >
                  {currentState.nextSpeaker.icon || currentState.nextSpeaker.name[0]}
                </Avatar>
              }
              label={currentState.nextSpeaker.name}
              color="primary"
              sx={{ mt: 0.5, fontWeight: 'bold' }}
            />
          </Box>
        )}
      </Paper>

      {/* Participants List */}
      <Box sx={{ flexGrow: 1, overflow: 'auto' }}>
        <Typography variant="subtitle2" fontWeight="bold" gutterBottom sx={{ px: 1 }}>
          Participants ({participants.length})
        </Typography>

        <List dense>
          {participants.map((participant) => {
            const color = participant.color || getAgentColor(participant.id)
            const isActive = participant.isActive || false

            return (
              <ListItem
                key={`${participant.type}-${participant.id}`}
                sx={{
                  borderLeft: 4,
                  borderColor: isActive ? color : 'transparent',
                  bgcolor: isActive ? 'action.hover' : 'transparent',
                  mb: 0.5,
                  borderRadius: 1,
                  transition: 'all 0.2s'
                }}
              >
                <ListItemAvatar>
                  <Badge
                    badgeContent={isActive ? '●' : '○'}
                    color={isActive ? 'success' : 'default'}
                    overlap="circular"
                    anchorOrigin={{
                      vertical: 'bottom',
                      horizontal: 'right'
                    }}
                  >
                    <Avatar
                      sx={{
                        bgcolor: color,
                        width: 40,
                        height: 40,
                        opacity: isActive ? 1 : 0.6
                      }}
                    >
                      {participant.icon || participant.name[0].toUpperCase()}
                    </Avatar>
                  </Badge>
                </ListItemAvatar>

                <ListItemText
                  primary={
                    <Typography variant="body2" fontWeight={isActive ? 'bold' : 'medium'}>
                      {participant.name}
                    </Typography>
                  }
                  secondary={
                    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5, mt: 0.5 }}>
                      {participant.role && (
                        <GameChip
                          label={participant.role}
                          size="small"
                          sx={{ height: 18, fontSize: '0.65rem', width: 'fit-content' }}
                        />
                      )}
                      {participant.capabilities && participant.capabilities.length > 0 && (
                        <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
                          {participant.capabilities.slice(0, 2).map((c) => (
                            <GameChip
                              key={c}
                              label={c}
                              size="small"
                              variant="outlined"
                              sx={{ height: 18, fontSize: '0.65rem' }}
                            />
                          ))}
                          {participant.capabilities.length > 2 && (
                            <GameChip
                              label={`+${participant.capabilities.length - 2}`}
                              size="small"
                              variant="outlined"
                              sx={{ height: 18, fontSize: '0.65rem' }}
                            />
                          )}
                        </Box>
                      )}
                      {participant.expertise && (
                        <Typography variant="caption" color="text.secondary">
                          {participant.expertise}
                        </Typography>
                      )}
                    </Box>
                  }
                />

                {/* Message Count */}
                {participant.messageCount !== undefined && (
                  <Box sx={{ textAlign: 'right' }}>
                    <Typography variant="caption" color="text.secondary">
                      {participant.messageCount}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" display="block">
                      msgs
                    </Typography>
                  </Box>
                )}
              </ListItem>
            )
          })}
        </List>
      </Box>

      {/* Conversation Rules Accordion */}
      {conversationRules && Object.keys(conversationRules).length > 0 && (
        <GameAccordion compat
          expanded={rulesExpanded}
          onChange={() => setRulesExpanded(!rulesExpanded)}
          sx={{ mt: 'auto' }}
        >
          <AccordionSummary expandIcon={<ExpandMoreIcon />}>
            <Typography variant="caption" fontWeight="bold">
              Conversation Rules
            </Typography>
          </AccordionSummary>
          <AccordionDetails>
            <Box component="ul" sx={{ pl: 2, m: 0 }}>
              {conversationRules.max_turns && (
                <Typography variant="body2" component="li">
                  Max turns: {conversationRules.max_turns}
                </Typography>
              )}
              {conversationRules.routing_strategy && (
                <Typography variant="body2" component="li">
                  Strategy: {conversationRules.routing_strategy}
                </Typography>
              )}
              {conversationRules.allow_agent_handoff !== undefined && (
                <Typography variant="body2" component="li">
                  Allow handoff: {conversationRules.allow_agent_handoff ? 'Yes' : 'No'}
                </Typography>
              )}
              {conversationRules.require_consensus !== undefined && (
                <Typography variant="body2" component="li">
                  Require consensus: {conversationRules.require_consensus ? 'Yes' : 'No'}
                </Typography>
              )}
              {conversationRules.max_agent_responses_per_message && (
                <Typography variant="body2" component="li">
                  Max agent responses: {conversationRules.max_agent_responses_per_message}
                </Typography>
              )}
            </Box>
          </AccordionDetails>
        </GameAccordion>
      )}

      {/* Mode Badges */}
      <Box sx={{ mt: 2, display: 'flex', gap: 1, flexWrap: 'wrap', px: 1 }}>
        {conversationType && (
          <GameChip
            label={conversationType}
            size="small"
            variant="outlined"
            color="primary"
          />
        )}
        {orchestrationMode && (
          <GameChip
            label={orchestrationMode}
            size="small"
            variant="outlined"
            color="secondary"
          />
        )}
      </Box>
    </Box>
  )

  // Mobile: Swipeable Drawer
  if (isMobile) {
    return (
      <>
        {/* Floating Action Button to open drawer */}
        <Fab
          color="primary"
          onClick={() => setMobileDrawerOpen(true)}
          sx={{
            position: 'fixed',
            bottom: 88, // Above bottom nav (72px) + margin
            right: 16,
            zIndex: 1000
          }}
          aria-label="Show participants"
        >
          <GroupIcon />
        </Fab>

        {/* Swipeable Drawer */}
        <SwipeableDrawer
          anchor="right"
          open={mobileDrawerOpen}
          onClose={() => setMobileDrawerOpen(false)}
          onOpen={() => setMobileDrawerOpen(true)}
          PaperProps={{
            sx: {
              width: '80vw',
              maxWidth: 400,
              pb: 'max(0px, env(safe-area-inset-bottom))'
            }
          }}
        >
          {/* Header with close button */}
          <Box
            sx={{
              p: 2,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              borderBottom: 1,
              borderColor: 'divider'
            }}
          >
            <Typography variant="h6" fontWeight="bold">
              Participants
            </Typography>
            <GameChip
              icon={<CloseIcon />}
              label="Close"
              onClick={() => setMobileDrawerOpen(false)}
              size="small"
              clickable
            />
          </Box>

          <Box sx={{ p: 2, height: 'calc(100% - 72px)', overflow: 'auto' }}>
            {panelContent}
          </Box>
        </SwipeableDrawer>
      </>
    )
  }

  // Desktop: Fixed-width panel (not floating)
  return (
    <Paper
      sx={{
        width: 320,
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        borderLeft: 1,
        borderColor: 'divider',
        borderRadius: 0,
        bgcolor: 'background.paper',
        overflow: 'hidden'
      }}
      elevation={0}
    >
      {/* Header */}
      <Box
        sx={{
          p: 2,
          borderBottom: 1,
          borderColor: 'divider'
        }}
      >
        <Typography variant="h6" fontWeight="bold">
          Participants
        </Typography>
      </Box>

      {/* Content */}
      <Box sx={{ p: 2, flexGrow: 1, overflow: 'auto' }}>
        {panelContent}
      </Box>
    </Paper>
  )
}

export default ParticipantPanel

