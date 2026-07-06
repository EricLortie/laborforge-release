import React from 'react'
import { Alert, Box, Typography } from '@mui/material'
import { Artifact } from '../../types/artifacts'
import { ContentLinkArtifact } from '../contextual-artifacts/ContentLinkArtifact'
import { ContextualArtifactRenderer } from '../contextual-artifacts/ContextualArtifactRenderer'
import { DefinitionArtifact } from '../contextual-artifacts/DefinitionArtifact'
import { KeywordMatchArtifact } from '../contextual-artifacts/KeywordMatchArtifact'
import { ReferenceArtifact } from '../contextual-artifacts/ReferenceArtifact'
import { RelatedTopicArtifact } from '../contextual-artifacts/RelatedTopicArtifact'
import { ArtifactErrorBoundary } from './ArtifactErrorBoundary'
import { CardListArtifact } from './CardListArtifact'
import { ChartArtifact } from './ChartArtifact'
import { CodeArtifact } from './CodeArtifact'
import { ImageArtifact } from './ImageArtifact'
import { LiveViewportArtifact } from './LiveViewportArtifact'
import { StatusBriefArtifactContent } from './StatusBriefArtifact'
import { SummaryUpdateArtifact } from './SummaryUpdateArtifact'
import { SystemStatusArtifact } from './SystemStatusArtifact'
import { TableArtifact } from './TableArtifact'
import { ToolOutputArtifact } from './ToolOutputArtifact'
/**
 * Artifact Renderer - Main router for structured output artifacts
 * 
 * Routes artifacts to specialized component based on display_type.
 * Follows existing LaborForge component patterns from MessageRenderer.
 */



interface ArtifactRendererProps {
  artifacts: Artifact[]
  maxArtifacts?: number
}

/**
 * Main artifact renderer component.
 * 
 * Routes each artifact to its specialized component based on display_type.
 * Handles errors gracefully with fallback rendering.
 */
export const ArtifactRenderer: React.FC<ArtifactRendererProps> = ({ 
  artifacts, 
  maxArtifacts = 5 
}) => {
  if (!artifacts || artifacts.length === 0) {
    return null
  }

  // Limit number of artifacts to prevent performance issues
  const displayArtifacts = artifacts.slice(0, maxArtifacts)
  const hasMore = artifacts.length > maxArtifacts

  return (
    <Box sx={{ mt: 2, display: 'flex', flexDirection: 'column', gap: 2 }}>
      {displayArtifacts.map((artifact, index) => (
        <SingleArtifactRenderer 
          key={artifact.artifact_id || `artifact-${index}`} 
          artifact={artifact} 
        />
      ))}
      
      {hasMore && (
        <Typography variant="caption" color="text.secondary" sx={{ mt: 1, textAlign: 'center' }}>
          {artifacts.length - maxArtifacts} more artifact{artifacts.length - maxArtifacts !== 1 ? 's' : ''} not shown
        </Typography>
      )}
    </Box>
  )
}

/**
 * Renders a single artifact, routing to the appropriate component.
 * Wrapped in ErrorBoundary for React-level error handling.
 */
const SingleArtifactRenderer: React.FC<{ artifact: Artifact }> = ({ artifact }) => {
  return (
    <ArtifactErrorBoundary artifact={artifact}>
      {renderArtifactContent(artifact)}
    </ArtifactErrorBoundary>
  )
}

/**
 * Renders artifact content based on display_type.
 */
const renderArtifactContent = (artifact: Artifact) => {
  try {
    switch (artifact.display_type) {
      case 'table':
        return <TableArtifact artifact={artifact} />
      
      case 'chart':
        return <ChartArtifact artifact={artifact} />
      
      case 'code':
        return <CodeArtifact artifact={artifact} />
      
      case 'card_list':
        return <CardListArtifact artifact={artifact} />
      
      case 'tool_output':
        return <ToolOutputArtifact artifact={artifact} />
      
      case 'system_status':
        return <SystemStatusArtifact artifact={artifact} />

      case 'image':
        return <ImageArtifact artifact={artifact} />

      case 'live_viewport':
        return <LiveViewportArtifact artifact={artifact} />

      // Contextual artifact types (Curator)
      case 'definition':
        return <DefinitionArtifact artifact={artifact} />
      case 'content_link':
        return <ContentLinkArtifact artifact={artifact} />
      case 'reference':
        return <ReferenceArtifact artifact={artifact} />
      case 'keyword_match':
        return <KeywordMatchArtifact artifact={artifact} />
      case 'related_topic':
        return <RelatedTopicArtifact artifact={artifact} />

      case 'summary_update':
        return <SummaryUpdateArtifact artifact={artifact} />

      case 'status_brief':
        return <StatusBriefArtifactContent artifact={artifact as any} variant="inline" />

      // Future artifact types (Phase 3 extension)
      case 'video':
      case 'audio':
      case 'document':
      case 'timeline':
      case 'metrics':
      case 'form':
      case 'map':
        return <UnsupportedArtifact artifact={artifact} />

      // App-entity types the backend legitimately emits (Curator +
      // artifact_conversion). ContextualArtifactRenderer has dedicated cards
      // for agent/ecosystem/conversation/task and a generic card for the
      // rest — previously these fell through to the UnknownArtifact warning.
      case 'agent':
      case 'ecosystem':
      case 'conversation':
      case 'task':
      case 'document_ref':
      case 'summary':
      case 'memory':
      case 'workflow':
      case 'social_post':
      case 'analytics':
      case 'quick_action':
        return <ContextualArtifactRenderer artifacts={[artifact]} maxArtifacts={1} />

      default:
        return <UnknownArtifact artifact={artifact} />
    }
  } catch (error) {
    console.error('Error rendering artifact:', artifact, error)
    return <ErrorArtifact artifact={artifact} error={error as Error} />
  }
}

/**
 * Fallback for unsupported artifact types (planned but not yet implemented).
 */
const UnsupportedArtifact: React.FC<{ artifact: Artifact }> = ({ artifact }) => {
  return (
    <Alert severity="info" sx={{ mt: 1 }}>
      <Typography variant="subtitle2">{artifact.title}</Typography>
      <Typography variant="body2">
        Artifact type "{artifact.display_type}" is not yet supported.
        {artifact.description && ` ${artifact.description}`}
      </Typography>
    </Alert>
  )
}

/**
 * Fallback for unknown artifact types.
 */
const UnknownArtifact: React.FC<{ artifact: Artifact }> = ({ artifact }) => {
  return (
    <Alert severity="warning" sx={{ mt: 1 }}>
      <Typography variant="subtitle2">Unknown Artifact Type</Typography>
      <Typography variant="body2">
        Artifact "{artifact.title}" has unknown display type: {artifact.display_type}
      </Typography>
    </Alert>
  )
}

/**
 * Error fallback when artifact rendering fails.
 */
const ErrorArtifact: React.FC<{ artifact: Artifact; error: Error }> = ({ artifact, error }) => {
  return (
    <Alert severity="error" sx={{ mt: 1 }}>
      <Typography variant="subtitle2">Error Rendering Artifact</Typography>
      <Typography variant="body2">
        Failed to render "{artifact.title}": {error.message}
      </Typography>
    </Alert>
  )
}

export default ArtifactRenderer

