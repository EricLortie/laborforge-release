import React from 'react'
import ExploreIcon from '@mui/icons-material/Explore'
import {
  Box,
  Typography
} from '@mui/material'
import type { Artifact, RelatedTopicArtifact as RelatedTopicArtifactType } from '../../types/artifacts'
import { ArtifactCard } from './ArtifactCard'
import { GameChip } from '../game'
/**
 * Related Topic Artifact Component
 * 
 * Displays related topics that the user might want to explore.
 * Used in podcast mode to suggest related areas of interest.
 */

interface RelatedTopicArtifactProps {
  artifact: Artifact | RelatedTopicArtifactType
  onExpandToModal?: () => void
  onExpandToPanel?: () => void
}

export const RelatedTopicArtifact: React.FC<RelatedTopicArtifactProps> = ({ 
  artifact,
  onExpandToModal,
  onExpandToPanel,
}) => {
  const { title, data, metadata } = artifact
  const topic = data?.topic || title || 'Related Topic'
  const description = data?.description || data?.content || ''
  const exploreUrl = data?.explore_url || metadata?.source_url
  const relatedTerms = data?.related_terms || []

  return (
    <ArtifactCard
      artifactType="related_topic"
      title={topic}
      subtitle="Related Topic"
      icon={<ExploreIcon fontSize="small" />}
      openUrl={exploreUrl}
      onExpandToModal={onExpandToModal}
      onExpandToPanel={onExpandToPanel}
      accessLevel={(artifact as any).access_level}
      relevanceScore={(artifact as any).relevance_score}
      footer={
        relatedTerms.length > 0 && (
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
            {relatedTerms.slice(0, 3).map((term: string, i: number) => (
              <GameChip
                key={i}
                label={term}
                size="small"
                sx={{
                  fontSize: '0.6rem',
                  height: 16,
                  bgcolor: 'var(--game-success-glow)',
                  color: 'var(--game-success)',
                }}
              />
            ))}
            {relatedTerms.length > 3 && (
              <GameChip
                label={`+${relatedTerms.length - 3}`}
                size="small"
                sx={{ fontSize: '0.6rem', height: 16 }}
              />
            )}
          </Box>
        )
      }
    >
      {/* Description */}
      {description && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            lineHeight: 1.5,
            fontSize: '0.8rem',
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >
          {description}
        </Typography>
      )}
    </ArtifactCard>
  )
}

export default RelatedTopicArtifact
