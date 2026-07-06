import React from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import AssignmentIcon from '@mui/icons-material/Assignment'
import ChatBubbleOutlineIcon from '@mui/icons-material/ChatBubbleOutline'
import CloseIcon from '@mui/icons-material/Close'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PublicIcon from '@mui/icons-material/Public'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import {
  Avatar,
  Box,
  Button,
  IconButton,
  Link,
  Paper,
  Typography,
  alpha
} from '@mui/material'
import type { ContextualArtifact } from '../../types/artifacts'
import { buildPublicAgentProfilePath } from '../../utils/publicChatRoutes'
import { ARTIFACT_COLORS, type ArtifactColorType } from './ArtifactCard'
import { GameChip } from '../game'
/**
 * ArtifactDetailPanel - Expanded view of an artifact in the curator panel
 * 
 * Displays full artifact content when user clicks "View in panel"
 * Includes close button to return to artifact list
 */

interface ArtifactDetailPanelProps {
  artifact: ContextualArtifact
  onClose: () => void
  ecosystemSlug?: string
}

export const ArtifactDetailPanel: React.FC<ArtifactDetailPanelProps> = ({
  artifact,
  onClose,
  ecosystemSlug,
}) => {
  const artifactType = artifact.display_type as ArtifactColorType
  const colors = ARTIFACT_COLORS[artifactType] || ARTIFACT_COLORS.keyword_match

  const accentColor = colors.accent
  const headerBg = alpha(accentColor, 0.08)
  
  // Get icon based on artifact type
  const getIcon = () => {
    switch (artifact.display_type) {
      case 'agent':
        return <SmartToyIcon />
      case 'ecosystem':
        return <PublicIcon />
      case 'conversation':
        return <ChatBubbleOutlineIcon />
      case 'task':
        return <AssignmentIcon />
      case 'definition':
        return <MenuBookIcon />
      default:
        return null
    }
  }
  
  // Get URL for artifact
  const getArtifactUrl = (): string | null => {
    const { data } = artifact as any
    switch (artifact.display_type) {
      case 'agent':
        return ecosystemSlug
          ? `/ecosystem/${ecosystemSlug}/agents/${data.agent_slug}`
          : buildPublicAgentProfilePath(data.agent_slug)
      case 'ecosystem':
        return `/ecosystem/${data.ecosystem_slug}`
      case 'conversation':
        return ecosystemSlug
          ? `/ecosystem/${ecosystemSlug}/conversations/${data.conversation_id}`
          : `/conversations/${data.conversation_id}`
      case 'task':
        return ecosystemSlug
          ? `/ecosystem/${ecosystemSlug}/tasks/${data.task_id}`
          : `/tasks/${data.task_id}`
      case 'content_link':
        return data.url
      default:
        return artifact.source_url || null
    }
  }
  
  const artifactUrl = getArtifactUrl()
  
  // Render content based on artifact type
  const renderContent = () => {
    const { data } = artifact as any
    
    switch (artifact.display_type) {
      case 'agent':
        return (
          <Box>
            {/* Agent avatar and name */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 3 }}>
              <Avatar
                src={data.avatar_url}
                sx={{ width: 64, height: 64, bgcolor: accentColor }}
              >
                <SmartToyIcon sx={{ fontSize: 32 }} />
              </Avatar>
              <Box>
                <Typography variant="h6" fontWeight={600}>
                  {data.agent_name}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {data.ecosystem_name || 'Agent'}
                </Typography>
              </Box>
            </Box>
            
            {/* Persona */}
            {data.persona && (
              <Box sx={{ mb: 3 }}>
                <Typography variant="subtitle2" fontWeight={600} gutterBottom>
                  About
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {data.persona}
                </Typography>
              </Box>
            )}
            
            {/* Capabilities */}
            {data.capabilities && data.capabilities.length > 0 && (
              <Box sx={{ mb: 3 }}>
                <Typography variant="subtitle2" fontWeight={600} gutterBottom>
                  Capabilities
                </Typography>
                <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                  {data.capabilities.map((cap: string, i: number) => (
                    <GameChip key={i} label={cap.replace(/_/g, ' ')} size="small" />
                  ))}
                </Box>
              </Box>
            )}
          </Box>
        )
      
      case 'ecosystem':
        return (
          <Box>
            {/* Ecosystem logo and name */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 3 }}>
              <Avatar
                src={data.logo_url}
                sx={{ width: 64, height: 64, bgcolor: accentColor }}
              >
                <PublicIcon sx={{ fontSize: 32 }} />
              </Avatar>
              <Box>
                <Typography variant="h6" fontWeight={600}>
                  {data.ecosystem_name}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Ecosystem
                </Typography>
              </Box>
            </Box>
            
            {/* Description */}
            {data.description && (
              <Box sx={{ mb: 3 }}>
                <Typography variant="subtitle2" fontWeight={600} gutterBottom>
                  Description
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {data.description}
                </Typography>
              </Box>
            )}
            
            {/* Stats */}
            <Box sx={{ display: 'flex', gap: 3 }}>
              {data.member_count !== undefined && (
                <Box>
                  <Typography variant="h5" fontWeight={600}>
                    {data.member_count}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    Members
                  </Typography>
                </Box>
              )}
              {data.agent_count !== undefined && (
                <Box>
                  <Typography variant="h5" fontWeight={600}>
                    {data.agent_count}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    Agents
                  </Typography>
                </Box>
              )}
            </Box>
          </Box>
        )
      
      case 'conversation':
        return (
          <Box>
            <Typography variant="h6" fontWeight={600} gutterBottom>
              {data.title || `Conversation with ${data.agent_name}`}
            </Typography>
            
            {/* Agent info */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 3 }}>
              <Avatar src={data.agent_avatar_url} sx={{ width: 32, height: 32 }}>
                <SmartToyIcon fontSize="small" />
              </Avatar>
              <Typography variant="body2">
                with <strong>{data.agent_name}</strong>
              </Typography>
            </Box>
            
            {/* Last message */}
            {data.last_message_preview && (
              <Paper
                variant="outlined"
                sx={{ p: 2, mb: 2, borderRadius: 2, bgcolor: alpha(accentColor, 0.05) }}
              >
                <Typography variant="body2" fontStyle="italic">
                  "{data.last_message_preview}"
                </Typography>
              </Paper>
            )}
            
            {/* Stats */}
            <Box sx={{ display: 'flex', gap: 2 }}>
              <GameChip label={`${data.message_count} messages`} size="small" />
              <GameChip 
                label={data.status} 
                size="small"
                color={data.status === 'active' ? 'success' : 'default'}
              />
            </Box>
          </Box>
        )
      
      case 'definition':
        return (
          <Box>
            <Typography variant="h6" fontWeight={600} gutterBottom>
              {data.term}
            </Typography>
            
            {data.pronunciation && (
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2, fontStyle: 'italic' }}>
                {data.pronunciation}
              </Typography>
            )}
            
            <Typography variant="body1" paragraph>
              {data.definition}
            </Typography>
            
            {data.examples && data.examples.length > 0 && (
              <Box sx={{ mt: 2 }}>
                <Typography variant="subtitle2" fontWeight={600} gutterBottom>
                  Examples
                </Typography>
                {data.examples.map((example: string, i: number) => (
                  <Typography 
                    key={i} 
                    variant="body2" 
                    color="text.secondary"
                    sx={{ pl: 2, borderLeft: '2px solid', borderColor: accentColor, mb: 1 }}
                  >
                    {example}
                  </Typography>
                ))}
              </Box>
            )}
            
            {data.source && (
              <Typography variant="caption" color="text.secondary" sx={{ mt: 2, display: 'block' }}>
                Source: {data.source_url ? (
                  <Link href={data.source_url} target="_blank" rel="noopener">
                    {data.source}
                  </Link>
                ) : data.source}
              </Typography>
            )}
          </Box>
        )
      
      default:
        return (
          <Box>
            <Typography variant="h6" fontWeight={600} gutterBottom>
              {artifact.title}
            </Typography>
            {artifact.description && (
              <Typography variant="body1" color="text.secondary">
                {artifact.description}
              </Typography>
            )}
            {/* Render data as formatted content */}
            {artifact.data && (
              <Box sx={{ mt: 2 }}>
                {Object.entries(artifact.data).map(([key, value]) => (
                  <Box key={key} sx={{ mb: 1 }}>
                    <Typography variant="caption" color="text.secondary" sx={{ textTransform: 'capitalize' }}>
                      {key.replace(/_/g, ' ')}
                    </Typography>
                    <Typography variant="body2">
                      {typeof value === 'string' ? value : JSON.stringify(value)}
                    </Typography>
                  </Box>
                ))}
              </Box>
            )}
          </Box>
        )
    }
  }
  
  return (
    <Box
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        bgcolor: 'var(--game-surface-medium)',
        color: 'var(--game-text-primary)',
      }}
    >
      {/* Header */}
      <Box
        sx={{
          p: 2,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: '1px solid var(--game-border-subtle)',
          bgcolor: headerBg,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <IconButton onClick={onClose} size="small">
            <ArrowBackIcon />
          </IconButton>
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              width: 32,
              height: 32,
              borderRadius: 1,
              bgcolor: alpha(accentColor, 0.1),
              color: accentColor,
            }}
          >
            {getIcon()}
          </Box>
          <Typography variant="subtitle2" fontWeight={600} sx={{ textTransform: 'capitalize' }}>
            {artifact.display_type.replace(/_/g, ' ')}
          </Typography>
        </Box>
        
        <IconButton onClick={onClose} size="small">
          <CloseIcon />
        </IconButton>
      </Box>
      
      {/* Content */}
      <Box sx={{ flex: 1, overflow: 'auto', p: 3 }}>
        {renderContent()}
      </Box>
      
      {/* Footer actions */}
      {artifactUrl && (
        <Box
          sx={{
            p: 2,
            borderTop: '1px solid var(--game-border-subtle)',
            display: 'flex',
            gap: 1,
          }}
        >
          <Button
            variant="contained"
            fullWidth
            endIcon={<OpenInNewIcon />}
            onClick={() => window.open(artifactUrl, '_blank')}
            sx={{
              bgcolor: accentColor,
              color: '#0a0a0f',
              '&:hover': { bgcolor: alpha(accentColor, 0.9) },
            }}
          >
            Open
          </Button>
        </Box>
      )}
    </Box>
  )
}

export default ArtifactDetailPanel
