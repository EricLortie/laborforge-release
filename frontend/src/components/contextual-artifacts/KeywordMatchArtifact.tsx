import React from 'react'
import SearchIcon from '@mui/icons-material/Search'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import {
  Box,
  LinearProgress,
  Typography
} from '@mui/material'
import type { Artifact, KeywordMatchArtifact as KeywordMatchArtifactType } from '../../types/artifacts'
import { ArtifactCard } from './ArtifactCard'
import { GameChip } from '../game'
/**
 * Keyword Match Artifact Component
 * 
 * Displays semantic matches from vector search with highlighted keywords.
 * Used in podcast mode to show relevant content snippets.
 */

interface KeywordMatchArtifactProps {
  artifact: Artifact | KeywordMatchArtifactType
  onExpandToModal?: () => void
  onExpandToPanel?: () => void
}

// Highlight matched keywords in text
const highlightKeywords = (text: string, keywords: string[]): React.ReactNode => {
  if (!keywords || keywords.length === 0) return text

  const pattern = new RegExp(`(${keywords.map(k => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi')
  const parts = text.split(pattern)

  return parts.map((part, i) => {
    const isMatch = keywords.some(k => k.toLowerCase() === part.toLowerCase())
    return isMatch ? (
      <Box
        key={i}
        component="span"
        sx={{
          bgcolor: 'var(--game-warning-glow)',
          color: 'var(--game-warning)',
          px: 0.5,
          borderRadius: 0.5,
          fontWeight: 600
        }}
      >
        {part}
      </Box>
    ) : (
      <span key={i}>{part}</span>
    )
  })
}

export const KeywordMatchArtifact: React.FC<KeywordMatchArtifactProps> = ({ 
  artifact,
  onExpandToModal,
  onExpandToPanel,
}) => {
  const { title, data, metadata } = artifact
  const documentTitle = data?.document_title || title || 'Document'
  const preview = data?.content_preview || data?.content || ''
  const matchedKeywords = data?.matched_keywords || metadata?.matched_keywords || []
  const similarityScore = data?.similarity_score || (artifact as any).relevance_score || 0
  const sourceUrl = data?.source_url || metadata?.source_url

  // Convert similarity score to percentage
  const relevancePercent = Math.round(similarityScore * 100)

  return (
    <ArtifactCard
      artifactType="keyword_match"
      title={documentTitle}
      subtitle={`${relevancePercent}% match`}
      icon={<SearchIcon fontSize="small" />}
      openUrl={sourceUrl}
      onExpandToModal={onExpandToModal}
      onExpandToPanel={onExpandToPanel}
      accessLevel={(artifact as any).access_level}
      relevanceScore={similarityScore}
      footer={
        matchedKeywords.length > 0 && (
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
            {matchedKeywords.slice(0, 4).map((keyword: string, i: number) => (
              <GameChip
                key={i}
                label={keyword}
                size="small"
                sx={{
                  fontSize: '0.6rem',
                  height: 16,
                  bgcolor: 'var(--game-warning-glow)',
                  color: 'var(--game-warning)',
                  fontWeight: 500
                }}
              />
            ))}
            {matchedKeywords.length > 4 && (
              <GameChip
                label={`+${matchedKeywords.length - 4}`}
                size="small"
                sx={{ fontSize: '0.6rem', height: 16 }}
              />
            )}
          </Box>
        )
      }
    >
      {/* Content Preview with highlighted keywords */}
      {preview && (
        <Box sx={{ mb: 1 }}>
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-secondary)',
              lineHeight: 1.5,
              fontSize: '0.8rem',
              display: '-webkit-box',
              WebkitLineClamp: 3,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
          >
            {highlightKeywords(preview, matchedKeywords)}
          </Typography>
        </Box>
      )}

      {/* Relevance bar */}
      <LinearProgress
        variant="determinate"
        value={relevancePercent}
        sx={{
          height: 3,
          borderRadius: 1,
          bgcolor: 'var(--game-warning-glow)',
          '& .MuiLinearProgress-bar': {
            bgcolor: similarityScore > 0.8 ? 'var(--game-success)' :
                     similarityScore > 0.6 ? 'var(--game-warning)' : 'var(--game-danger)',
            borderRadius: 1,
          }
        }}
      />
    </ArtifactCard>
  )
}

export default KeywordMatchArtifact
