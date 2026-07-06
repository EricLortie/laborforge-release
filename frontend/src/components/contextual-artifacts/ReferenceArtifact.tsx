import React from 'react'
import FormatQuoteIcon from '@mui/icons-material/FormatQuote'
import { Typography } from '@mui/material'
import type { Artifact, ReferenceArtifact as ReferenceArtifactType } from '../../types/artifacts'
import { ArtifactCard } from './ArtifactCard'
/**
 * Reference Artifact Component
 * 
 * Displays academic or technical references with citations.
 * Used in podcast mode to show source references.
 */



interface ReferenceArtifactProps {
  artifact: Artifact | ReferenceArtifactType
  onExpandToModal?: () => void
  onExpandToPanel?: () => void
}

export const ReferenceArtifact: React.FC<ReferenceArtifactProps> = ({ 
  artifact,
  onExpandToModal,
  onExpandToPanel,
}) => {
  const { title, data, metadata } = artifact
  const citation = data?.citation || data?.content || ''
  const sourceTitle = data?.source_title || title || 'Reference'
  const sourceUrl = data?.source_url || metadata?.source_url
  const author = data?.author || metadata?.author
  const date = data?.date || metadata?.date
  const publication = data?.publication

  // Build subtitle from author, date, publication
  const subtitleParts = [author, date, publication].filter(Boolean)
  const subtitle = subtitleParts.length > 0 ? subtitleParts.join(' • ') : 'Reference'

  return (
    <ArtifactCard
      artifactType="reference"
      title={sourceTitle}
      subtitle={subtitle}
      icon={<FormatQuoteIcon fontSize="small" />}
      openUrl={sourceUrl}
      onExpandToModal={onExpandToModal}
      onExpandToPanel={onExpandToPanel}
      accessLevel={(artifact as any).access_level}
      relevanceScore={(artifact as any).relevance_score}
    >
      {/* Citation / Quote */}
      {citation && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            lineHeight: 1.5,
            fontStyle: 'italic',
            fontSize: '0.8rem',
            pl: 1.5,
            borderLeft: '2px solid var(--game-secondary)',
            display: '-webkit-box',
            WebkitLineClamp: 3,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >
          "{citation}"
        </Typography>
      )}
    </ArtifactCard>
  )
}

export default ReferenceArtifact
