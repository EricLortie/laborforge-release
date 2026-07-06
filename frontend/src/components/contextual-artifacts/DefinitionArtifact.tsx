import React from 'react'
import MenuBookIcon from '@mui/icons-material/MenuBook'
import { Box, Link, Typography } from '@mui/material'
import type { Artifact, DefinitionArtifact as DefinitionArtifactType } from '../../types/artifacts'
import { ArtifactCard } from './ArtifactCard'
/**
 * Definition Artifact Component
 * 
 * Displays term definitions with source attribution.
 * Used in podcast mode to show definitions for complex terms.
 */



interface DefinitionArtifactProps {
  artifact: Artifact | DefinitionArtifactType
  onExpandToModal?: () => void
  onExpandToPanel?: () => void
}

export const DefinitionArtifact: React.FC<DefinitionArtifactProps> = ({ 
  artifact,
  onExpandToModal,
  onExpandToPanel,
}) => {
  const { title, data, metadata } = artifact
  const term = data?.term || title || 'Term'
  const definition = data?.definition || data?.content || ''
  const source = data?.source || metadata?.source
  const sourceUrl = data?.source_url || metadata?.source_url

  return (
    <ArtifactCard
      artifactType="definition"
      title={term}
      subtitle="Definition"
      icon={<MenuBookIcon fontSize="small" />}
      openUrl={sourceUrl}
      onExpandToModal={onExpandToModal}
      onExpandToPanel={onExpandToPanel}
      accessLevel={(artifact as any).access_level}
      relevanceScore={(artifact as any).relevance_score}
      footer={
        source && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Typography variant="caption" color="text.secondary">
              Source:
            </Typography>
            {sourceUrl ? (
              <Link 
                href={sourceUrl} 
                target="_blank" 
                rel="noopener noreferrer"
                sx={{ fontSize: '0.7rem' }}
                onClick={(e) => e.stopPropagation()}
              >
                {source}
              </Link>
            ) : (
              <Typography variant="caption" color="text.secondary">
                {source}
              </Typography>
            )}
          </Box>
        )
      }
    >
      <Typography
        variant="body2"
        sx={{
          color: 'var(--game-text-secondary)',
          lineHeight: 1.6,
          fontSize: '0.8rem',
          display: '-webkit-box',
          WebkitLineClamp: 4,
          WebkitBoxOrient: 'vertical',
          overflow: 'hidden',
        }}
      >
        {definition}
      </Typography>
    </ArtifactCard>
  )
}

export default DefinitionArtifact
