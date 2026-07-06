import React from 'react'
import GroupIcon from '@mui/icons-material/Group'
import LockIcon from '@mui/icons-material/Lock'
import PublicIcon from '@mui/icons-material/Public'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import {
  Box,
  Typography
} from '@mui/material'
import type { EcosystemArtifact as EcosystemArtifactType } from '../../types/artifacts'
import { SafeAvatar } from '../common/SafeAvatar'
import { ArtifactCard } from './ArtifactCard'
import { GameChip } from '../game'
/**
 * EcosystemArtifact - Displays an ecosystem reference in the contextual artifacts panel
 */

interface EcosystemArtifactProps {
  artifact: EcosystemArtifactType
  onExpandToPanel?: () => void
  onExpandToModal?: () => void
}

export const EcosystemArtifact: React.FC<EcosystemArtifactProps> = ({
  artifact,
  onExpandToPanel,
  onExpandToModal,
}) => {
  const { data } = artifact
  
  const ecosystemUrl = `/ecosystem/${data.ecosystem_slug}`
  
  return (
    <ArtifactCard
      artifactType="ecosystem"
      title={data.ecosystem_name}
      subtitle="Ecosystem"
      icon={
        data.logo_url ? (
          <SafeAvatar
            src={data.logo_url}
            alt={data.ecosystem_name}
            variant_size="thumb"
            sx={{ width: 24, height: 24 }}
          />
        ) : (
          <PublicIcon fontSize="small" />
        )
      }
      openUrl={ecosystemUrl}
      onExpandToPanel={onExpandToPanel}
      onExpandToModal={onExpandToModal}
      accessLevel={artifact.access_level}
      relevanceScore={artifact.relevance_score}
      footer={
        <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
          {data.member_count !== undefined && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <GroupIcon sx={{ fontSize: 14, color: 'text.secondary' }} />
              <Typography variant="caption" color="text.secondary">
                {data.member_count} members
              </Typography>
            </Box>
          )}
          {data.agent_count !== undefined && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <SmartToyIcon sx={{ fontSize: 14, color: 'text.secondary' }} />
              <Typography variant="caption" color="text.secondary">
                {data.agent_count} agents
              </Typography>
            </Box>
          )}
        </Box>
      }
    >
      {/* Description */}
      {data.description && (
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
            mb: 1,
          }}
        >
          {data.description}
        </Typography>
      )}

      {/* Visibility badge */}
      <GameChip
        icon={data.is_public ? <PublicIcon sx={{ fontSize: 12 }} /> : <LockIcon sx={{ fontSize: 12 }} />}
        label={data.is_public ? 'Public' : 'Private'}
        size="small"
        sx={{
          height: 20,
          fontSize: '0.65rem',
          bgcolor: data.is_public ? 'var(--game-success-glow)' : 'var(--game-surface-light)',
          color: data.is_public ? 'var(--game-success)' : 'var(--game-text-muted)',
        }}
      />
    </ArtifactCard>
  )
}

export default EcosystemArtifact
