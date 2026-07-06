
/**
 * Contextual Artifacts Components
 * 
 * Components for displaying contextual artifacts in podcast mode.
 * These artifacts provide real-time context during voice conversations.
 * 
 * Features:
 * - Support for all app entity types (agents, ecosystems, conversations, etc.)
 * - Interactive actions (open in tab, modal, fill panel)
 * - Light/dark theme support with distinct styling per type
 * - Smooth animations and hover effects
 */

// Core components
export { ContextualArtifactRenderer } from './ContextualArtifactRenderer'
export { ContextualArtifactsColumn } from './ContextualArtifactsColumn'
export { ArtifactCard, ARTIFACT_COLORS } from './ArtifactCard'
export { ArtifactDetailPanel } from './ArtifactDetailPanel'

// Knowledge artifact components
export { DefinitionArtifact } from './DefinitionArtifact'
export { ContentLinkArtifact } from './ContentLinkArtifact'
export { KeywordMatchArtifact } from './KeywordMatchArtifact'
export { RelatedTopicArtifact } from './RelatedTopicArtifact'
export { ReferenceArtifact } from './ReferenceArtifact'

// App entity artifact components
export { AgentArtifact } from './AgentArtifact'
export { EcosystemArtifact } from './EcosystemArtifact'
export { ConversationArtifact } from './ConversationArtifact'
export { TaskArtifact } from './TaskArtifact'
