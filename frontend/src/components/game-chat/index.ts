
/**
 * Game Chat Components
 *
 * Game-themed chat UI components for LaborForge.
 * All components use CSS custom properties (--game-*) for consistent theming.
 *
 * Phase 1 Components:
 * - GameMessageBubble: Styled message bubble with user/agent/system variants
 * - GameChatInput: Styled input with file upload, voice, and @mentions
 * - GameMessageList: Scrollable message container with smart auto-scroll
 *
 * Phase 2 Components:
 * - GameAgentHeader: Agent info with status indicators and job badges
 * - GameToolExecutionCard: Animated tool execution feedback with expand/collapse
 * - GameTypingIndicator: Multiple animation styles for typing/thinking states
 *
 * Phase 3 Components:
 * - GameChatContainer: Full chat orchestrator with streaming integration
 * - useGameChat: State management hook for chat lifecycle
 *
 * Voice Components (Phase 1 Audio):
 * - useGameVoice: Voice state management hook wrapping VoiceService
 * - GameVoiceInput: Push-to-talk voice input button with audio level visualization
 */

// =============================================================================
// PHASE 1 COMPONENTS
// =============================================================================

export { GameMessageBubble } from './GameMessageBubble'
export type { GameMessageBubbleProps, MessageSender } from './GameMessageBubble'

export { GameMessageFeedback } from './GameMessageFeedback'

export { GameChatInput } from './GameChatInput'
export type { GameChatInputProps } from './GameChatInput'

export { GameMessageList } from './GameMessageList'
export type { GameMessageListProps, GameMessageListRef } from './GameMessageList'

export { GameTranscriptViewer, GameTranscriptMetaBar } from './GameTranscriptViewer'
export type { GameTranscriptViewerProps, GameTranscriptMetaBarProps } from './GameTranscriptViewer'

// =============================================================================
// PHASE 2 COMPONENTS
// =============================================================================

export { GameAgentHeader } from './GameAgentHeader'
export type {
  GameAgentHeaderProps,
  AgentInfo,
  ConversationContext,
  HealthStatus,
  ChatDisplayMode,
  ChatInputModeType,
} from './GameAgentHeader'

export { GameToolExecutionCard } from './GameToolExecutionCard'
export type {
  GameToolExecutionCardProps,
  ToolUsageDetail,
  ToolStatus,
} from './GameToolExecutionCard'

export { GameTypingIndicator } from './GameTypingIndicator'
export type {
  GameTypingIndicatorProps,
  TypingStyle,
} from './GameTypingIndicator'

// =============================================================================
// PHASE 3 COMPONENTS
// =============================================================================

export { GameChatContainer } from './GameChatContainer'
export type { GameChatContainerProps, ChatInputMode } from './GameChatContainer'

export { GameSessionEndedBanner } from './GameSessionEndedBanner'

export { useGameChat } from './useGameChat'
export type {
  GameChatConfig,
  UseGameChatReturn,
  ConversationStats,
} from './useGameChat'

// =============================================================================
// VOICE COMPONENTS (PHASE 1 AUDIO)
// =============================================================================

export { useGameVoice } from './useGameVoice'
export type {
  UseGameVoiceConfig,
  UseGameVoiceReturn,
  VoiceConnectionState,
  VoiceMode,
} from './useGameVoice'

// Re-export voice types for consumers
export type { VoiceToolUsage, VoiceProcessingStatus } from '../../services/voiceService'

export { GameVoiceInput } from './GameVoiceInput'
export type {
  GameVoiceInputProps,
  VoiceInputMode,
} from './GameVoiceInput'

export { GameVoiceIndicator } from './GameVoiceIndicator'
export type {
  GameVoiceIndicatorProps,
  VoiceActivityState,
} from './GameVoiceIndicator'

export { GameVoiceModeView } from './GameVoiceModeView'
export type {
  GameVoiceModeViewProps,
  VoiceModeState,
  VoiceInteractionMode,
} from './GameVoiceModeView'

export { GameAudioVisualizer } from './GameAudioVisualizer'
export type {
  GameAudioVisualizerProps,
  GameVisualizerStyle,
  GameVisualizerSize,
} from './GameAudioVisualizer'

export { GameLiveKitVoiceModeView } from './GameLiveKitVoiceModeView'
export type { GameLiveKitVoiceModeViewProps } from './GameLiveKitVoiceModeView'

export { GameAvatarLayout } from './GameAvatarLayout'
export type {
  GameAvatarLayoutProps,
  GameAvatarType,
  AvatarPosition,
  AvatarSize,
} from './GameAvatarLayout'

// =============================================================================
// PHASE 4 COMPONENTS (ADVANCED VOICE MODES)
// =============================================================================

/**
 * GameVoicePreview is intentionally exported but not yet wired into
 * GameChatContainer. It needs voiceService to expose a buffered recording
 * path (today it streams chunks live and `stopRecording` doesn't return a
 * Blob). Full implementation plan, including the audioCapture tee, the
 * useGameVoice surface, and the validation checklist:
 *   docs/architecture/GAME_VOICE_PREVIEW_PLAN.md
 * Pick this up when LLM credits are available to round-trip the buffered
 * path against the streaming path.
 */
export { GameVoicePreview } from './GameVoicePreview'
export type { GameVoicePreviewProps } from './GameVoicePreview'

export { GameVoiceSettings, useVoiceSettings, DEFAULT_VOICE_SETTINGS } from './GameVoiceSettings'
export type {
  GameVoiceSettingsProps,
  VoiceSettings,
  VoiceInputPreference,
  VisualPreference,
} from './GameVoiceSettings'

export { GameVoiceModeSwitcher } from './GameVoiceModeSwitcher'
export type { GameVoiceModeSwitcherProps } from './GameVoiceModeSwitcher'

export { GameVoiceErrorBoundary } from './GameVoiceErrorBoundary'
export type { GameVoiceErrorBoundaryProps } from './GameVoiceErrorBoundary'

// =============================================================================
// MCP 2025-11-25 COMPONENTS
// =============================================================================

export { GameMCPTaskProgress, GameMCPTaskList } from './GameMCPTaskProgress'
export type {
  GameMCPTaskProgressProps,
  GameMCPTaskListProps,
} from './GameMCPTaskProgress'

export { GameElicitationDialog } from './GameElicitationDialog'
export type { GameElicitationDialogProps } from './GameElicitationDialog'

// =============================================================================
// MULTI-PANEL & CURATOR COMPONENTS
// =============================================================================

export { GamePanelLayout } from './GamePanelLayout'
export type {
  GamePanelLayoutProps,
  LayoutMode,
  PanelPosition,
  PanelConfig,
} from './GamePanelLayout'

export { GameCuratorPanel } from './GameCuratorPanel'
export type {
  GameCuratorPanelProps,
  ArtifactCategory,
} from './GameCuratorPanel'
// CuratorArtifact's canonical home is the MCP types module — re-export it
// from this barrel so consumers don't have to know the deeper module path.
export type { CuratorArtifact } from '../../types/mcp'

export { GameAgentDiscoveryPanel } from './GameAgentDiscoveryPanel'
export type { GameAgentDiscoveryPanelProps } from './GameAgentDiscoveryPanel'

export { GameContextBar } from './GameContextBar'
// `ConversationContext` is already exported above from `./GameAgentHeader`;
// don't re-export the GameContextBar variant to avoid a duplicate identifier.
export type {
  GameContextBarProps,
  ContextBarStats,
  EcosystemContext,
  UserContext,
} from './GameContextBar'

export { GameMediaRenderer } from './GameMediaRenderer'
export type {
  GameMediaRendererProps,
  MediaItem,
  MediaType,
} from './GameMediaRenderer'

export { GameArtifactCard } from './GameArtifactCard'
export type {
  GameArtifactCardProps,
} from './GameArtifactCard'

export { GameApprovalCard } from './GameApprovalCard'
export type { GameApprovalCardProps } from './GameApprovalCard'

// =============================================================================
// RE-EXPORTS FOR CONVENIENCE
// =============================================================================

// Re-export the Message type for consumers
export type { Message } from '../../types/chat'

// Re-export voice capability hook
export { useVoiceCapability, useHasVoiceCapability } from '../../hooks/useVoiceCapability'
export type {
  VoiceCapability,
  VoiceModeType,
  RealtimeProvider,
  UseVoiceCapabilityOptions,
} from '../../hooks/useVoiceCapability'

// =============================================================================
// ATTACHMENT COMPONENTS
// =============================================================================

export { GameAttachmentPreview } from './GameAttachmentPreview'
export type { GameAttachmentPreviewProps } from './GameAttachmentPreview'

export { GameAttachmentBar } from './GameAttachmentBar'
export type { GameAttachmentBarProps } from './GameAttachmentBar'

export { GameDropZone } from './GameDropZone'
export type { GameDropZoneProps } from './GameDropZone'

// Re-export attachment hooks
export { useAgentVisionCapability, useHasVisionCapability } from '../../hooks/useAgentVisionCapability'
export type {
  VisionCapability,
  VisionCapabilityResponse,
  UseAgentVisionCapabilityOptions,
} from '../../hooks/useAgentVisionCapability'

export { useGameChatAttachments } from '../../hooks/useGameChatAttachments'
export type {
  PendingAttachment,
  MessageAttachment,
  AttachmentStatus,
  AttachmentContentType,
  UseGameChatAttachmentsOptions,
  UseGameChatAttachmentsReturn,
} from '../../hooks/useGameChatAttachments'

// Re-export animations from game components for consistency
export {
  motion,
  AnimatePresence,
  staggerContainerVariants,
  staggerItemVariants,
  fadeVariants,
} from '../game'
