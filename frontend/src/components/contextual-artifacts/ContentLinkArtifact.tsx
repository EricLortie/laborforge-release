import React from 'react'
import ArticleIcon from '@mui/icons-material/Article'
import AudiotrackIcon from '@mui/icons-material/Audiotrack'
import DescriptionIcon from '@mui/icons-material/Description'
import ImageIcon from '@mui/icons-material/Image'
import InsertDriveFileIcon from '@mui/icons-material/InsertDriveFile'
import VideoLibraryIcon from '@mui/icons-material/VideoLibrary'
import {
  Box,
  Typography
} from '@mui/material'
import type { Artifact, ContentLinkArtifact as ContentLinkArtifactType } from '../../types/artifacts'
import { ResponsiveImage } from '../common/ResponsiveImage'
import { ArtifactCard } from './ArtifactCard'
import { GameChip } from '../game'
/**
 * Content Link Artifact Component
 * 
 * Displays links to related ecosystem content with previews.
 * Used in podcast mode to show relevant content.
 */

interface ContentLinkArtifactProps {
  artifact: Artifact | ContentLinkArtifactType
  onExpandToModal?: () => void
  onExpandToPanel?: () => void
}

const getContentIcon = (contentType?: string) => {
  switch (contentType?.toLowerCase()) {
    case 'article':
    case 'blog':
      return <ArticleIcon fontSize="small" />
    case 'image':
      return <ImageIcon fontSize="small" />
    case 'video':
      return <VideoLibraryIcon fontSize="small" />
    case 'audio':
      return <AudiotrackIcon fontSize="small" />
    case 'document':
      return <DescriptionIcon fontSize="small" />
    default:
      return <InsertDriveFileIcon fontSize="small" />
  }
}

export const ContentLinkArtifact: React.FC<ContentLinkArtifactProps> = ({ 
  artifact,
  onExpandToModal,
  onExpandToPanel,
}) => {
  const { title, data, metadata } = artifact
  const contentTitle = data?.content_title || title || 'Related Content'
  const preview = data?.content_preview || data?.content || ''
  const url = data?.url || metadata?.source_url || '#'
  const contentType = data?.content_type || metadata?.content_type
  const category = data?.category || metadata?.category
  const thumbnailUrl = data?.thumbnail_url

  return (
    <ArtifactCard
      artifactType="content_link"
      title={contentTitle}
      subtitle={contentType ? `${contentType.charAt(0).toUpperCase()}${contentType.slice(1)}` : 'Content'}
      icon={getContentIcon(contentType)}
      openUrl={url}
      onExpandToModal={onExpandToModal}
      onExpandToPanel={onExpandToPanel}
      accessLevel={(artifact as any).access_level}
      relevanceScore={(artifact as any).relevance_score}
      footer={
        category && (
          <GameChip
            label={category}
            size="small"
            sx={{
              fontSize: '0.65rem',
              height: 18,
              bgcolor: 'var(--game-info-glow)',
              color: 'var(--game-info)',
            }}
          />
        )
      }
    >
      <Box sx={{ display: 'flex', gap: 1.5 }}>
        {/* Thumbnail */}
        {thumbnailUrl && (
          <ResponsiveImage
            src={thumbnailUrl}
            alt=""
            defaultSize="thumb"
            srcSetSizes={['thumb', 'small', 'medium']}
            sizes="60px"
            boxProps={{
              sx: {
                width: 60,
                height: 60,
                borderRadius: 1,
                objectFit: 'cover',
                flexShrink: 0,
              },
            }}
            onError={(e: any) => {
              e.currentTarget.style.display = 'none'
            }}
          />
        )}
        
        {/* Preview text */}
        {preview && (
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-secondary)',
              lineHeight: 1.5,
              fontSize: '0.8rem',
              display: '-webkit-box',
              WebkitLineClamp: thumbnailUrl ? 3 : 2,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
          >
            {preview}
          </Typography>
        )}
      </Box>
    </ArtifactCard>
  )
}

export default ContentLinkArtifact
