import React, { useCallback, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import PushPinIcon from '@mui/icons-material/PushPin'
import PushPinOutlinedIcon from '@mui/icons-material/PushPinOutlined'
import {
  Alert,
  Box,
  DialogContent,
  Fade,
  IconButton,
  Skeleton,
  Typography
} from '@mui/material'
import { GameDialog, GameTooltip } from '../game'
import type { Artifact, ContextualArtifact } from '../../types/artifacts'
import { AgentArtifact } from './AgentArtifact'
import { ArtifactCard } from './ArtifactCard'
import { ArtifactDetailPanel } from './ArtifactDetailPanel'
import { ContentLinkArtifact } from './ContentLinkArtifact'
import { ConversationArtifact } from './ConversationArtifact'
import { DefinitionArtifact } from './DefinitionArtifact'
import { EcosystemArtifact } from './EcosystemArtifact'
import { KeywordMatchArtifact } from './KeywordMatchArtifact'
import { ReferenceArtifact } from './ReferenceArtifact'
import { RelatedTopicArtifact } from './RelatedTopicArtifact'
import { TaskArtifact } from './TaskArtifact'
/**
 * Contextual Artifact Renderer
 * 
 * Routes contextual artifacts to specialized components based on display_type.
 * Used in podcast mode to render the contextual artifacts sidebar.
 * 
 * Features:
 * - Support for all app entity types (agents, ecosystems, conversations, etc.)
 * - Interactive actions (open in tab, modal, fill panel)
 * - Light/dark theme support
 * - Smooth animations
 */



interface ContextualArtifactRendererProps {
  artifacts: Artifact[]
  isLoading?: boolean
  maxArtifacts?: number
  ecosystemSlug?: string
  /** Callback when an artifact should fill the panel */
  onFillPanel?: (artifact: ContextualArtifact) => void
  /** Ids of pinned artifacts — rendered with a filled pin overlay */
  pinnedArtifactIds?: ReadonlySet<string>
  /** Toggle a pin by artifact id; when provided, a pin control overlays each card */
  onTogglePin?: (artifactId: string) => void
}

/**
 * Main contextual artifact renderer component.
 * 
 * Routes each artifact to its specialized component based on display_type.
 * Handles loading states, error fallbacks, and interactive modals.
 */
export const ContextualArtifactRenderer: React.FC<ContextualArtifactRendererProps> = ({
  artifacts,
  isLoading = false,
  maxArtifacts = 10,
  ecosystemSlug,
  onFillPanel,
  pinnedArtifactIds,
  onTogglePin,
}) => {
  const [modalArtifact, setModalArtifact] = useState<ContextualArtifact | null>(null)
  
  const handleExpandToModal = useCallback((artifact: ContextualArtifact) => {
    setModalArtifact(artifact)
  }, [])
  
  const handleCloseModal = useCallback(() => {
    setModalArtifact(null)
  }, [])
  
  const handleExpandToPanel = useCallback((artifact: ContextualArtifact) => {
    onFillPanel?.(artifact)
  }, [onFillPanel])
  
  // Show loading skeletons
  if (isLoading) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        {[1, 2, 3].map((i) => (
          <Skeleton 
            key={i}
            variant="rounded" 
            height={100} 
            sx={{ borderRadius: 2 }}
          />
        ))}
      </Box>
    )
  }

  if (!artifacts || artifacts.length === 0) {
    return null
  }

  // Limit number of artifacts
  const displayArtifacts = artifacts.slice(0, maxArtifacts)
  const hasMore = artifacts.length > maxArtifacts

  return (
    <>
      <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
        {displayArtifacts.map((artifact, index) => {
          const artifactId = artifact.artifact_id || `artifact-${index}`
          const isPinned = pinnedArtifactIds?.has(artifactId) ?? false
          return (
            <Fade key={artifactId} in timeout={200 + index * 50}>
              {/* position: relative anchors the pin overlay so we don't have to
                  thread pin props through all ~15 artifact-type components. */}
              <Box sx={{ position: 'relative' }}>
                {onTogglePin && (
                  <GameTooltip title={isPinned ? 'Unpin (allow clearing)' : 'Pin to keep when context clears'}>
                    <IconButton
                      size="small"
                      onClick={(e) => { e.stopPropagation(); onTogglePin(artifactId) }}
                      aria-label={isPinned ? 'Unpin artifact' : 'Pin artifact'}
                      sx={{
                        position: 'absolute',
                        top: 4,
                        right: 4,
                        zIndex: 2,
                        p: 0.25,
                        color: isPinned ? 'var(--game-primary)' : 'var(--game-text-muted)',
                        opacity: isPinned ? 1 : 0.55,
                        '&:hover': { opacity: 1, color: 'var(--game-primary)' },
                      }}
                    >
                      {isPinned
                        ? <PushPinIcon sx={{ fontSize: 15 }} />
                        : <PushPinOutlinedIcon sx={{ fontSize: 15 }} />}
                    </IconButton>
                  </GameTooltip>
                )}
                <SingleContextualArtifact
                  artifact={artifact as ContextualArtifact}
                  ecosystemSlug={ecosystemSlug}
                  onExpandToModal={() => handleExpandToModal(artifact as ContextualArtifact)}
                  onExpandToPanel={() => handleExpandToPanel(artifact as ContextualArtifact)}
                />
              </Box>
            </Fade>
          )
        })}
        
        {hasMore && (
          <Typography 
            variant="caption" 
            color="text.secondary" 
            sx={{ textAlign: 'center', mt: 1, py: 1 }}
          >
            +{artifacts.length - maxArtifacts} more
          </Typography>
        )}
      </Box>
      
      {/* Modal for expanded artifact view */}
      <GameDialog compat
        open={Boolean(modalArtifact)}
        onClose={handleCloseModal}
        maxWidth="sm"
        fullWidth
        PaperProps={{
          sx: {
            borderRadius: 'var(--game-radius-lg)',
            maxHeight: '80vh',
            background: 'var(--game-surface-medium)',
            color: 'var(--game-text-primary)',
            border: '1px solid var(--game-border-medium)',
            backgroundImage: 'none',
          }
        }}
        slotProps={{
          backdrop: {
            sx: {
              background: 'rgba(0, 0, 0, 0.6)',
              backdropFilter: 'blur(var(--game-blur-strong, 20px))',
            },
          },
        }}
      >
        {modalArtifact && (
          <>
            <Box
              sx={{
                position: 'absolute',
                top: 8,
                right: 8,
                zIndex: 1,
              }}
            >
              <IconButton
                onClick={handleCloseModal}
                size="small"
                sx={{
                  color: 'var(--game-text-muted)',
                  '&:hover': { color: 'var(--game-primary)' },
                }}
              >
                <CloseIcon />
              </IconButton>
            </Box>
            <DialogContent sx={{ p: 0 }}>
              <ArtifactDetailPanel
                artifact={modalArtifact}
                onClose={handleCloseModal}
                ecosystemSlug={ecosystemSlug}
              />
            </DialogContent>
          </>
        )}
      </GameDialog>
    </>
  )
}

interface SingleArtifactProps {
  artifact: ContextualArtifact
  ecosystemSlug?: string
  onExpandToModal?: () => void
  onExpandToPanel?: () => void
}

/**
 * Renders a single contextual artifact based on its display_type.
 */
const SingleContextualArtifact: React.FC<SingleArtifactProps> = ({ 
  artifact, 
  ecosystemSlug,
  onExpandToModal,
  onExpandToPanel,
}) => {
  try {
    switch (artifact.display_type) {
      case 'definition':
        return (
          <DefinitionArtifact 
            artifact={artifact}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      case 'content_link':
        return (
          <ContentLinkArtifact 
            artifact={artifact}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      case 'keyword_match':
        return (
          <KeywordMatchArtifact 
            artifact={artifact}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      case 'related_topic':
        return (
          <RelatedTopicArtifact 
            artifact={artifact}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      case 'reference':
        return (
          <ReferenceArtifact 
            artifact={artifact}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      // App entity artifacts
      case 'agent':
        return (
          <AgentArtifact 
            artifact={artifact}
            ecosystemSlug={ecosystemSlug}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      case 'ecosystem':
        return (
          <EcosystemArtifact 
            artifact={artifact}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      case 'conversation':
        return (
          <ConversationArtifact 
            artifact={artifact}
            ecosystemSlug={ecosystemSlug}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      case 'task':
        return (
          <TaskArtifact 
            artifact={artifact}
            ecosystemSlug={ecosystemSlug}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
      
      default:
        // For unknown types, try to render as a generic contextual artifact
        return (
          <GenericContextualArtifact 
            artifact={artifact}
            onExpandToModal={onExpandToModal}
            onExpandToPanel={onExpandToPanel}
          />
        )
    }
  } catch (error) {
    console.error('Error rendering contextual artifact:', artifact, error)
    return <ErrorArtifact artifact={artifact} />
  }
}

/**
 * Generic fallback for unrecognized contextual artifacts.
 */
const GenericContextualArtifact: React.FC<SingleArtifactProps> = ({
  artifact,
  onExpandToModal,
  onExpandToPanel,
}) => {
  return (
    <ArtifactCard
      artifactType="keyword_match"
      title={artifact.title || 'Related Content'}
      subtitle={artifact.display_type.replace(/_/g, ' ')}
      onExpandToModal={onExpandToModal}
      onExpandToPanel={onExpandToPanel}
      accessLevel={(artifact as any).access_level}
      relevanceScore={(artifact as any).relevance_score}
    >
      {artifact.description && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            fontSize: '0.8rem',
            display: '-webkit-box',
            WebkitLineClamp: 3,
            WebkitBoxOrient: 'vertical',
            overflow: 'hidden',
          }}
        >
          {artifact.description}
        </Typography>
      )}
    </ArtifactCard>
  )
}

/**
 * Error fallback when artifact rendering fails.
 */
const ErrorArtifact: React.FC<{ artifact: Artifact }> = ({ artifact }) => {
  return (
    <Alert severity="warning" sx={{ borderRadius: 2, py: 1 }}>
      <Typography variant="body2" fontSize="0.8rem">
        Could not display: {artifact.title || 'Unknown artifact'}
      </Typography>
    </Alert>
  )
}

export default ContextualArtifactRenderer
