import React from 'react'
import CircleIcon from '@mui/icons-material/Circle'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import VerifiedIcon from '@mui/icons-material/Verified'
import {
  Box,
  Typography
} from '@mui/material'
import type { AgentArtifact as AgentArtifactType } from '../../types/artifacts'
import { SafeAvatar } from '../common/SafeAvatar'
import { ArtifactCard } from './ArtifactCard'
import { GameChip } from '../game'
import { buildPublicAgentProfilePath } from '../../utils/publicChatRoutes'
/**
 * AgentArtifact - Displays an agent reference in the contextual artifacts panel
 */

interface AgentArtifactProps {
  artifact: AgentArtifactType
  onExpandToPanel?: () => void
  onExpandToModal?: () => void
  ecosystemSlug?: string
}

export const AgentArtifact: React.FC<AgentArtifactProps> = ({
  artifact,
  onExpandToPanel,
  onExpandToModal,
  ecosystemSlug,
}) => {
  const { data } = artifact
  
  const agentUrl = ecosystemSlug
    ? `/ecosystem/${ecosystemSlug}/agents/${data.agent_slug}`
    : buildPublicAgentProfilePath(data.agent_slug)
  
  return (
    <ArtifactCard
      artifactType="agent"
      title={data.agent_name}
      subtitle={data.ecosystem_name || 'Agent'}
      icon={
        data.avatar_url ? (
          <SafeAvatar
            src={data.avatar_url}
            alt={data.agent_name}
            variant_size="thumb"
            sx={{ width: 24, height: 24 }}
          />
        ) : (
          <SmartToyIcon fontSize="small" />
        )
      }
      openUrl={agentUrl}
      onExpandToPanel={onExpandToPanel}
      onExpandToModal={onExpandToModal}
      accessLevel={artifact.access_level}
      relevanceScore={artifact.relevance_score}
      footer={
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          {data.is_platform_agent && (
            <GameChip
              icon={<VerifiedIcon sx={{ fontSize: 12 }} />}
              label="Platform"
              size="small"
              sx={{
                height: 20,
                fontSize: '0.65rem',
                bgcolor: 'var(--game-primary-glow)',
                color: 'var(--game-primary)',
              }}
            />
          )}
          <GameChip
            icon={
              <CircleIcon
                sx={{
                  fontSize: 8,
                  color: data.is_available ? 'var(--game-success)' : 'var(--game-text-muted)',
                }}
              />
            }
            label={data.is_available ? 'Available' : 'Busy'}
            size="small"
            sx={{ height: 20, fontSize: '0.65rem' }}
          />
        </Box>
      }
    >
      {/* Persona preview */}
      {data.persona && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            fontSize: '0.8rem',
            lineHeight: 1.5,
            display: '-webkit-box',
            WebkitLineClamp: 3,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
            mb: 1.5,
          }}
        >
          {data.persona}
        </Typography>
      )}

      {/* Capabilities */}
      {data.capabilities && data.capabilities.length > 0 && (
        <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
          {data.capabilities.slice(0, 4).map((cap, i) => (
            <GameChip
              key={i}
              label={cap.replace(/_/g, ' ')}
              size="small"
              sx={{
                height: 18,
                fontSize: '0.6rem',
                bgcolor: 'var(--game-info-glow)',
                color: 'var(--game-text-secondary)',
              }}
            />
          ))}
          {data.capabilities.length > 4 && (
            <GameChip
              label={`+${data.capabilities.length - 4}`}
              size="small"
              sx={{ height: 18, fontSize: '0.6rem' }}
            />
          )}
        </Box>
      )}
    </ArtifactCard>
  )
}

export default AgentArtifact
