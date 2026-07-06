import React from 'react'
import JudgeIcon from '@mui/icons-material/Gavel'
import PersonIcon from '@mui/icons-material/Person'
import BotIcon from '@mui/icons-material/SmartToy'
import OrchestratorIcon from '@mui/icons-material/SupervisedUserCircle'
import {
  Avatar,
  AvatarGroup,
  Box,
  Paper,
  Typography
} from '@mui/material'

import { GameChip, GameTooltip } from '../game'
interface Participant {
  type: 'user' | 'agent' | 'system'
  id: number
  name: string
  display_name?: string
  persona?: string
  role?: string
  provider?: string
  model?: string
}

interface ConversationParticipantsProps {
  participants: Participant[]
  conversationType?: string
  orchestrationMode?: string
  variant?: 'compact' | 'detailed'
  maxDisplay?: number
}

export const ConversationParticipants: React.FC<ConversationParticipantsProps> = ({
  participants,
  conversationType = 'user-agent',
  orchestrationMode,
  variant = 'compact',
  maxDisplay = 5
}) => {
  // Don't show for standard user-agent conversations
  if (conversationType === 'user-agent' || !participants || participants.length === 0) {
    return null
  }

  const getParticipantIcon = (participant: Participant) => {
    if (participant.type === 'user') {
      return <PersonIcon sx={{ fontSize: 18 }} />
    }
    
    // Check role for system agents
    if (participant.role === 'orchestrator' || participant.role === 'supervisor') {
      return <OrchestratorIcon sx={{ fontSize: 18 }} />
    }
    
    if (participant.role === 'judge') {
      return <JudgeIcon sx={{ fontSize: 18 }} />
    }
    
    return <BotIcon sx={{ fontSize: 18 }} />
  }

  const getParticipantColor = (participant: Participant) => {
    if (participant.type === 'user') return 'primary'
    if (participant.role === 'orchestrator' || participant.role === 'supervisor') return 'secondary'
    if (participant.role === 'judge') return 'warning'
    return 'default'
  }

  const getParticipantTooltip = (participant: Participant) => {
    const lines = [
      participant.display_name || participant.name,
      participant.persona,
      participant.model ? `${participant.provider}:${participant.model}` : null
    ].filter(Boolean)
    
    return lines.join('\n')
  }

  if (variant === 'compact') {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
        <Typography variant="caption" sx={{ color: 'text.secondary' }}>
          {conversationType === 'supervised-group' && 'Team Conversation'}
          {conversationType === 'network-group' && 'Network Conversation'}
          {conversationType === 'mixed-group' && 'Group Conversation'}
        </Typography>
        
        <AvatarGroup max={maxDisplay} sx={{ '& .MuiAvatar-root': { width: 28, height: 28, fontSize: 14 } }}>
          {participants.map((p) => (
            <GameTooltip key={`${p.type}-${p.id}`} title={getParticipantTooltip(p)} arrow>
              <Avatar
                sx={{
                  bgcolor: p.type === 'user' ? 'primary.main' : 
                           p.role === 'orchestrator' ? 'secondary.main' :
                           p.role === 'judge' ? 'warning.main' : 'grey.600'
                }}
              >
                {getParticipantIcon(p)}
              </Avatar>
            </GameTooltip>
          ))}
        </AvatarGroup>
        
        {orchestrationMode && (
          <GameChip
            label={orchestrationMode}
            size="small"
            variant="outlined"
            sx={{ height: 24, fontSize: '0.7rem' }}
          />
        )}
      </Box>
    )
  }

  // Detailed variant
  return (
    <Paper sx={{ p: 2, mb: 2 }} elevation={1}>
      <Typography variant="subtitle2" sx={{ mb: 1.5, fontWeight: 600 }}>
        Conversation Participants
      </Typography>
      
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
        {participants.map((p) => (
          <Box
            key={`${p.type}-${p.id}`}
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 1.5,
              p: 1,
              borderRadius: 1,
              bgcolor: 'background.default'
            }}
          >
            <Avatar
              sx={{
                width: 36,
                height: 36,
                bgcolor: p.type === 'user' ? 'primary.main' : 
                         p.role === 'orchestrator' ? 'secondary.main' :
                         p.role === 'judge' ? 'warning.main' : 'grey.600'
              }}
            >
              {getParticipantIcon(p)}
            </Avatar>
            
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography variant="body2" sx={{ fontWeight: 500 }}>
                {p.display_name || p.name}
              </Typography>
              {p.persona && (
                <Typography variant="caption" sx={{ color: 'text.secondary', display: 'block' }}>
                  {p.persona}
                </Typography>
              )}
              {p.model && (
                <Typography variant="caption" sx={{ color: 'text.secondary', display: 'block' }}>
                  {p.provider}:{p.model}
                </Typography>
              )}
            </Box>
            
            {p.role && p.role !== 'participant' && (
              <GameChip
                label={p.role}
                size="small"
                color={getParticipantColor(p)}
                variant="outlined"
                sx={{ textTransform: 'capitalize' }}
              />
            )}
          </Box>
        ))}
      </Box>
      
      {conversationType && (
        <Box sx={{ mt: 2, pt: 2, borderTop: 1, borderColor: 'divider' }}>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            <GameChip
              label={conversationType.replace('-', ' ')}
              size="small"
              variant="filled"
              sx={{ textTransform: 'capitalize' }}
            />
            {orchestrationMode && (
              <GameChip
                label={`${orchestrationMode} mode`}
                size="small"
                variant="outlined"
                sx={{ textTransform: 'capitalize' }}
              />
            )}
          </Box>
        </Box>
      )}
    </Paper>
  )
}

export default ConversationParticipants

