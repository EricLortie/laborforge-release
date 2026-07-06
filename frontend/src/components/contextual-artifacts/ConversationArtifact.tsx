import React from 'react'
import AccessTimeIcon from '@mui/icons-material/AccessTime'
import ChatBubbleOutlineIcon from '@mui/icons-material/ChatBubbleOutline'
import {
  Box,
  Typography
} from '@mui/material'
import type { ConversationArtifact as ConversationArtifactType } from '../../types/artifacts'
import { SafeAvatar } from '../common/SafeAvatar'
import { ArtifactCard } from './ArtifactCard'
import { GameChip } from '../game'
/**
 * ConversationArtifact - Displays a conversation reference in the contextual artifacts panel
 */

interface ConversationArtifactProps {
  artifact: ConversationArtifactType
  onExpandToPanel?: () => void
  onExpandToModal?: () => void
  ecosystemSlug?: string
}

export const ConversationArtifact: React.FC<ConversationArtifactProps> = ({
  artifact,
  onExpandToPanel,
  onExpandToModal,
  ecosystemSlug,
}) => {
  const { data } = artifact
  
  const conversationUrl = ecosystemSlug
    ? `/ecosystem/${ecosystemSlug}/conversations/${data.conversation_id}`
    : `/conversations/${data.conversation_id}`
  
  // Format date
  const formatDate = (dateStr: string) => {
    const date = new Date(dateStr)
    const now = new Date()
    const diffMs = now.getTime() - date.getTime()
    const diffMins = Math.floor(diffMs / 60000)
    const diffHours = Math.floor(diffMs / 3600000)
    const diffDays = Math.floor(diffMs / 86400000)
    
    if (diffMins < 1) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    if (diffHours < 24) return `${diffHours}h ago`
    if (diffDays < 7) return `${diffDays}d ago`
    return date.toLocaleDateString()
  }
  
  return (
    <ArtifactCard
      artifactType="conversation"
      title={data.title || `Chat with ${data.agent_name}`}
      subtitle={`with ${data.agent_name}`}
      icon={
        data.agent_avatar_url ? (
          <SafeAvatar
            src={data.agent_avatar_url}
            alt={data.agent_name}
            variant_size="thumb"
            sx={{ width: 24, height: 24 }}
          />
        ) : (
          <ChatBubbleOutlineIcon fontSize="small" />
        )
      }
      openUrl={conversationUrl}
      onExpandToPanel={onExpandToPanel}
      onExpandToModal={onExpandToModal}
      accessLevel={artifact.access_level}
      relevanceScore={artifact.relevance_score}
      footer={
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <ChatBubbleOutlineIcon sx={{ fontSize: 12, color: 'text.secondary' }} />
            <Typography variant="caption" color="text.secondary">
              {data.message_count} messages
            </Typography>
          </Box>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <AccessTimeIcon sx={{ fontSize: 12, color: 'text.secondary' }} />
            <Typography variant="caption" color="text.secondary">
              {formatDate(data.created_at)}
            </Typography>
          </Box>
        </Box>
      }
    >
      {/* Last message preview */}
      {data.last_message_preview && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            fontSize: '0.8rem',
            lineHeight: 1.5,
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
            fontStyle: 'italic',
            mb: 1,
          }}
        >
          "{data.last_message_preview}"
        </Typography>
      )}

      {/* Status */}
      <GameChip
        label={data.status === 'active' ? 'Active' : 'Archived'}
        size="small"
        sx={{
          height: 18,
          fontSize: '0.6rem',
          bgcolor: data.status === 'active' ? 'var(--game-success-glow)' : 'var(--game-surface-light)',
          color: data.status === 'active' ? 'var(--game-success)' : 'var(--game-text-muted)',
        }}
      />
    </ArtifactCard>
  )
}

export default ConversationArtifact
