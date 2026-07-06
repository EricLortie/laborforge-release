import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import RateLimitIcon from '@mui/icons-material/BlockOutlined'
import CloseIcon from '@mui/icons-material/Close'
import ProviderIcon from '@mui/icons-material/CloudOff'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import MicOffIcon from '@mui/icons-material/MicOff'
import AuditIcon from '@mui/icons-material/Policy'
import RetryIcon from '@mui/icons-material/Refresh'
import TimeoutIcon from '@mui/icons-material/Timer'
import NetworkIcon from '@mui/icons-material/WifiOff'
import {
  Alert,
  Box,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  Snackbar,
  Typography,
  styled,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { ArtifactRenderer } from '../artifacts/ArtifactRenderer'
import { useLocation } from 'react-router-dom'
import { useVoiceSession, type VoiceSurface } from '../../contexts/VoiceSessionContext'
import { useAgentVisionCapability } from '../../hooks/useAgentVisionCapability'
import { useGameChatAttachments } from '../../hooks/useGameChatAttachments'
import { useComposerDraft } from '../../hooks/useComposerDraft'
import { useStickyEffort } from '../../hooks/useStickyEffort'
import { ChatA11yStatus } from '../common/ChatA11yStatus'
import EffortSelector from './EffortSelector'
import { convertToMCPTask, useConversationMCPTasks } from '../../hooks/useMCPTask'
import type { AgentModality, ConversationMCPTask } from '../../api'
import { useVoiceCapability } from '../../hooks/useVoiceCapability'
import type { ContextualArtifact } from '../../types/artifacts'
import { classifyChatError, type ClassifiedChatError } from '../../utils/chatErrorMessages'
import { buildResourceUrl } from '../../utils/resourceUrls'
import { getVoiceErrorDisplay } from '../../utils/voiceErrorDisplay'
import { GameButton, GameDialog } from '../game'
import { useMCPUI } from '../mcp'
import { ConversationLaunchpad } from './ConversationLaunchpad'
import { GameAgentDiscoveryPanel } from './GameAgentDiscoveryPanel'
import { GameAgentHeader, type AgentInfo, type ChatDisplayMode } from './GameAgentHeader'
import { GameAvatarLayout, type AvatarSize, type GameAvatarType } from './GameAvatarLayout'
import { GameChatInput } from './GameChatInput'
import { ChatSessionControls, ChatSessionHUD } from '../chat-session'
import OperatingModeSelector from './OperatingModeSelector'
import { GameContextBar } from './GameContextBar'
import { GameCuratorPanel } from './GameCuratorPanel'
import type { CuratorArtifact } from '../../types/mcp'
import { GameDropZone } from './GameDropZone'
import { GameElicitationDialog } from './GameElicitationDialog'
import { GameLiveKitVoiceModeView } from './GameLiveKitVoiceModeView'
import { GameMCPTaskProgress } from './GameMCPTaskProgress'
import { GameMessageList, type GameMessageListRef } from './GameMessageList'
import { GamePanelLayout, type LayoutMode, type PanelConfig } from './GamePanelLayout'
import { GameSessionEndedBanner } from './GameSessionEndedBanner'
import { GameToolExecutionCard, type ToolUsageDetail } from './GameToolExecutionCard'
import { GameInstinctCard } from './GameInstinctCard'
import { GameTypingIndicator, type TypingStyle } from './GameTypingIndicator'
import { GameVoiceErrorBoundary } from './GameVoiceErrorBoundary'
import { GameVoiceIndicator, type VoiceActivityState } from './GameVoiceIndicator'
import { GameVoiceInput } from './GameVoiceInput'
import { GameVoiceModeView, type VoiceInteractionMode, type VoiceModeState } from './GameVoiceModeView'
import { agentVisualizerStyle, agentVisualizerType } from './GameAudioVisualizer'
import { GameVoiceSettings, useVoiceSettings } from './GameVoiceSettings'
import { useGameChat } from './useGameChat'
import type { VoiceMode } from './useGameVoice'
import type { ConversationAuditStatus } from '../../types/chat'
import {
  UIActionProvider,
  buildPolicyGate,
  buildResourceGate,
  buildToolTriggerResolver,
  useChatUIActionDispatcher,
  type AgentUISurfaceLike,
} from '../../contexts/UIActionContext'
import { useToast } from '../ToastContext'
/**
 * GameChatContainer Component
 *
 * Full chat orchestrator that combines all game-chat components.
 * Handles the complete chat lifecycle with game theme styling.
 */




// =============================================================================
// ERROR DISPLAY HELPERS
// =============================================================================

/** Get icon and colors for classified error */
function getErrorDisplayConfig(classified: ClassifiedChatError): {
  icon: React.ReactNode
  color: string
  bgColor: string
  borderColor: string
} {
  switch (classified.iconHint) {
    case 'network':
      return {
        icon: <NetworkIcon sx={{ fontSize: '1rem' }} />,
        color: 'var(--game-warning, #ffaa00)',
        bgColor: 'rgba(255, 170, 0, 0.1)',
        borderColor: 'var(--game-warning, #ffaa00)',
      }
    case 'clock':
      return {
        icon: <TimeoutIcon sx={{ fontSize: '1rem' }} />,
        color: 'var(--game-warning, #ffaa00)',
        bgColor: 'rgba(255, 170, 0, 0.1)',
        borderColor: 'var(--game-warning, #ffaa00)',
      }
    case 'warning':
      return {
        icon: <RateLimitIcon sx={{ fontSize: '1rem' }} />,
        color: '#ff9800',
        bgColor: 'rgba(255, 152, 0, 0.1)',
        borderColor: '#ff9800',
      }
    case 'maintenance':
      return {
        icon: <ProviderIcon sx={{ fontSize: '1rem' }} />,
        color: 'var(--game-primary, #00f0ff)',
        bgColor: 'rgba(0, 240, 255, 0.1)',
        borderColor: 'var(--game-primary, #00f0ff)',
      }
    case 'error':
    default:
      return {
        icon: <ErrorIcon sx={{ fontSize: '1rem' }} />,
        color: 'var(--game-error, #ff5252)',
        bgColor: 'rgba(255, 82, 82, 0.1)',
        borderColor: 'var(--game-error, #ff5252)',
      }
  }
}

/** Chat input mode - text or voice */
export type ChatInputMode = 'text' | 'voice'
export type GameChatSurface =
  | 'full-chat'
  | 'sidebar-chat'
  | 'embedded'
  | 'landing'
  | 'phone-admin'
  | 'conversation-view'
  | 'other'
export type GameChatPresentationMode =
  | 'text'
  | 'avatar'
  | 'wireframe'
  | 'visualizer'
  | 'live2d'
  | 'podcast'
  | 'hud'
export type GameChatConversationBinding = 'create' | 'resumeBySlug' | 'resumeById' | 'readOnly'

export interface GameChatFeatureFlags {
  attachments?: boolean
  curator?: boolean
  artifacts?: boolean
  toolDialogs?: boolean
  debug?: boolean
  /**
   * Enable the right-panel agent discovery surface as an alternate to the
   * curator panel. When true and no curator artifacts are available, the panel
   * lets users browse and switch to other agents in the ecosystem.
   */
  agentDiscovery?: boolean
}

// =============================================================================
// TYPES
// =============================================================================

export interface GameChatContainerProps {
  /** Agent ID to chat with */
  agentId: number
  /** Agent information */
  agent: AgentInfo
  /** Ecosystem ID */
  ecosystemId?: number
  /** Whether to use public endpoints */
  usePublicEndpoint?: boolean
  /** User display name */
  userDisplayName?: string
  /** Initial conversation ID */
  initialConversationId?: number
  /** Called when conversation changes */
  onConversationIdChange?: (id: number | null) => void
  /** Called when a message is ready for downstream analysis */
  onMessageForAnalysis?: (content: string, sender: 'user' | 'agent') => void
  /** Called when close is clicked */
  onClose?: () => void
  /** Whether to show the header */
  showHeader?: boolean
  /** Whether to show the close button */
  showClose?: boolean
  /** Typing indicator style */
  typingIndicatorStyle?: TypingStyle
  /** Height of the container */
  height?: string | number
  /** Maximum height */
  maxHeight?: string | number
  /** Custom empty state */
  emptyState?: React.ReactNode
  /** Whether user is superadmin */
  isSuperadmin?: boolean
  /**
   * Voice input mode. Set to 'auto' (default) to show voice when available,
   * 'disabled' to hide voice, or a specific mode to force that mode.
   */
  voiceMode?: VoiceMode | 'auto' | 'disabled'
  /** Called when TTS audio starts playing */
  onTtsStart?: () => void
  /** Called when TTS audio finishes playing */
  onTtsEnd?: () => void
  /** Audio element reference for avatar sync */
  onAudioElement?: (element: HTMLAudioElement | null) => void
  /** Initial display mode (uncontrolled) */
  initialDisplayMode?: ChatDisplayMode
  /** Controlled display mode - if provided, component is controlled */
  displayMode?: ChatDisplayMode
  /** Called when display mode changes (for controlled mode) */
  onDisplayModeChange?: (mode: ChatDisplayMode) => void
  /** Whether avatar mode is available (auto-detected if not specified) */
  avatarModeAvailable?: boolean
  /** Avatar type override (auto-detected from agent config if not specified) */
  avatarType?: GameAvatarType
  /** Avatar size */
  avatarSize?: AvatarSize
  /** Ecosystem slug for navigation */
  ecosystemSlug?: string
  /** Initial layout mode for multi-panel view */
  initialLayoutMode?: LayoutMode
  /** Whether to show the curator panel */
  showCuratorPanel?: boolean
  /** Whether to show inline artifacts in messages */
  showInlineArtifacts?: boolean
  /** Curator artifacts to display (if managed externally) */
  curatorArtifacts?: CuratorArtifact[]
  /** Called when an artifact is clicked */
  onArtifactClick?: (artifact: ContextualArtifact) => void
  /** Called when layout mode changes */
  onLayoutModeChange?: (mode: LayoutMode) => void
  /** High-level chat surface contract for wrappers and launchers */
  surface?: GameChatSurface
  /** Presentation mode selected by the outer page shell */
  presentationMode?: GameChatPresentationMode
  /**
   * Forwarded from the composer's focus state (debounced). The host page uses
   * this to drive the mobile focus reflow via ChatFocusContext.
   */
  onComposerFocusChange?: (focused: boolean) => void
  /**
   * Desktop "immersive" (podcast / zen) layout. When true the container drops
   * secondary panels and centers the message column so the conversation owns
   * the surface. Sidebar/chrome collapse is handled by the host.
   */
  immersive?: boolean
  /** Conversation binding policy selected by the outer page shell */
  conversationBinding?: GameChatConversationBinding
  /** Feature toggles to trim capabilities without forking the container */
  featureFlags?: GameChatFeatureFlags
  /** Legacy voice surface hint retained for compatibility */
  voiceSurface?: VoiceSurface
  /** Chat route to return to from the persistent voice mini-player */
  voiceChatPath?: string
  /**
   * When true, the inline audit banner above the message list is not rendered
   * (host pages can surface audit state in their own chrome).
   */
  hideInlineAuditBanner?: boolean
  /** Called whenever conversation audit metadata changes (including initial and null). */
  onAuditStatusChange?: (status: ConversationAuditStatus | null) => void
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const ContainerWrapper = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  height: '100%',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
  borderRadius: '12px',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  overflow: 'hidden',
  position: 'relative',
})

const MessagesSection = styled(Box)({
  flex: 1,
  minHeight: 0,
  display: 'flex',
  flexDirection: 'column',
  position: 'relative',
})

const InputSection = styled(Box)({
  flexShrink: 0,
  padding: '12px 16px 16px',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
})

const ErrorBanner = styled(motion.div)({
  padding: '8px 16px',
  background: 'rgba(255, 82, 82, 0.1)',
  borderBottom: '1px solid var(--game-error, #ff5252)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: '12px',
})

const ErrorText = styled(Typography)({
  color: 'var(--game-error, #ff5252)',
  fontSize: '0.85rem',
  fontFamily: 'var(--game-font-body)',
})

const VoiceErrorBanner = styled(motion.div)({
  padding: '6px 16px',
  background: 'rgba(255, 170, 0, 0.1)',
  borderBottom: '1px solid var(--game-warning, #ffaa00)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: '12px',
})

const VoiceErrorText = styled(Typography)({
  color: 'var(--game-warning, #ffaa00)',
  fontSize: '0.8rem',
  fontFamily: 'var(--game-font-body)',
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
})

const AuditBanner = styled(motion.div)({
  padding: '6px 16px',
  background: 'rgba(0, 240, 255, 0.08)',
  borderBottom: '1px solid var(--game-primary, #00f0ff)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: '12px',
})

const AuditBannerText = styled(Typography)({
  color: 'var(--game-primary, #00f0ff)',
  fontSize: '0.8rem',
  fontFamily: 'var(--game-font-body)',
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
})

const ToolUsageDialog = styled(Dialog)({
  '& .MuiDialog-paper': {
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
    border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    borderRadius: '12px',
    maxWidth: '600px',
    width: '100%',
  },
})

const DialogHeader = styled(DialogTitle)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '16px 20px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
})

const DialogBody = styled(DialogContent)({
  padding: '16px 20px',
  maxHeight: '60vh',
  overflow: 'auto',
  '&::-webkit-scrollbar': {
    width: '8px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    borderRadius: '4px',
  },
})

const ReasoningContent = styled(Box)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.9rem',
  lineHeight: 1.6,
  color: 'var(--game-text-secondary, #a0aec0)',
  whiteSpace: 'pre-wrap',
  wordBreak: 'break-word',
})

// =============================================================================
// COMPONENT
// =============================================================================

export function GameChatContainer({
  agentId,
  agent,
  ecosystemId,
  usePublicEndpoint = false,
  userDisplayName,
  initialConversationId,
  onConversationIdChange,
  onMessageForAnalysis,
  onClose,
  showHeader = true,
  showClose = false,
  typingIndicatorStyle = 'dots',
  height = '100%',
  maxHeight,
  emptyState,
  isSuperadmin = false,
  voiceMode = 'auto',
  onTtsStart,
  onTtsEnd,
  onAudioElement,
  initialDisplayMode = 'text',
  displayMode: displayModeProp,
  onDisplayModeChange,
  avatarModeAvailable: avatarModeAvailableProp,
  avatarType = 'auto',
  avatarSize = 'md',
  ecosystemSlug,
  initialLayoutMode = 'sidebar-right',
  showCuratorPanel = true,
  showInlineArtifacts = true,
  curatorArtifacts: externalCuratorArtifacts,
  onArtifactClick,
  onLayoutModeChange,
  surface,
  presentationMode,
  onComposerFocusChange,
  immersive = false,
  conversationBinding = 'create',
  featureFlags,
  voiceSurface = 'full-chat',
  voiceChatPath,
  hideInlineAuditBanner = false,
  onAuditStatusChange,
}: GameChatContainerProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const location = useLocation()
  const voiceSession = useVoiceSession()
  const messageListRef = useRef<GameMessageListRef>(null)
  const transcriptSeqRef = useRef(0)
  const responseSeqRef = useRef(0)
  const [inputValue, setInputValue] = useState('')

  // Display mode - supports both controlled and uncontrolled usage
  const [internalDisplayMode, setInternalDisplayMode] = useState<ChatDisplayMode>(
    displayModeProp ?? initialDisplayMode
  )
  // Use prop if provided (controlled), otherwise internal state (uncontrolled)
  const displayMode = displayModeProp ?? internalDisplayMode
  // Wrapper to handle both controlled and uncontrolled mode changes
  const setDisplayMode = useCallback((mode: ChatDisplayMode) => {
    if (displayModeProp === undefined) {
      setInternalDisplayMode(mode)
    }
    onDisplayModeChange?.(mode)
  }, [displayModeProp, onDisplayModeChange])

  const effectiveSurface: VoiceSurface = useMemo(() => {
    if (surface === 'sidebar-chat') return 'sidebar-chat'
    if (surface === 'landing') return 'landing'
    return voiceSurface
  }, [surface, voiceSurface])
  const effectivePresentationMode = presentationMode ?? (displayMode === 'avatar' ? 'avatar' : 'text')
  // Immersive (podcast/zen) clears secondary panels — the conversation column
  // stands alone and centered.
  const effectiveShowCuratorPanel = (featureFlags?.curator ?? showCuratorPanel) && !immersive
  const effectiveShowInlineArtifacts = featureFlags?.artifacts ?? showInlineArtifacts
  const effectiveShowToolDialogs = featureFlags?.toolDialogs ?? true
  const effectiveDebugEnabled = featureFlags?.debug ?? isSuperadmin
  const attachmentsEnabled = featureFlags?.attachments ?? true
  const agentDiscoveryEnabled = (featureFlags?.agentDiscovery ?? false) && !!ecosystemSlug
  const isReadOnlyBinding = conversationBinding === 'readOnly'

  const [layoutMode, setLayoutMode] = useState<LayoutMode>(isMobile ? 'focus' : initialLayoutMode)
  const [curatorPanelOpen, setCuratorPanelOpen] = useState(!isMobile && effectiveShowCuratorPanel)

  // Chat input mode: 'text' or 'voice'
  // Automatically switches to 'voice' when voice connects
  const [chatInputMode, setChatInputMode] = useState<ChatInputMode>('text')

  // Voice settings (persisted per-ecosystem in localStorage)
  const [voiceSettings, setVoiceSettings] = useVoiceSettings(ecosystemId)
  const [voiceSettingsOpen, setVoiceSettingsOpen] = useState(false)
  // Whether the foyer (ConversationLaunchpad) is currently occupying the surface
  // — while true we hide the composer so the mode picker stands alone.
  const [launchpadVisible, setLaunchpadVisible] = useState(false)

  // Podcast presentation mode — drives the dual-channel visualizer layout in
  // both voice backends. Driven by the page-level presentationMode prop so a
  // host page can pick "podcast" without forcing the user into voice mode.
  const podcastModeRequested = presentationMode === 'podcast'

  // Track current transcript and response for voice mode display
  const [currentVoiceTranscript, setCurrentVoiceTranscript] = useState('')
  const [currentVoiceResponse, setCurrentVoiceResponse] = useState('')

  // Voice error state - displayed separately from chat errors
  const [voiceError, setVoiceError] = useState<string | null>(null)

  // MCP UI state for elicitations and async tasks
  const mcpUI = useMCPUI()
  const currentElicitation = mcpUI.state.currentElicitation

  // Check voice capability for this agent/ecosystem
  const voiceCapability = useVoiceCapability({
    agentId,
    agentSlug: agent.slug,
    ecosystemId,
    skip: voiceMode === 'disabled', // Skip API call if voice is explicitly disabled
    isPublic: usePublicEndpoint,
  })

  // Check vision capability for this agent
  const visionCapability = useAgentVisionCapability({
    agentId,
    agentSlug: agent.slug,
    isPublic: usePublicEndpoint,
  })

  // Determine if voice should be enabled
  // - 'disabled': never show voice
  // - 'auto': show if voice capability is available
  // - specific mode: show if voice capability is available
  const voiceEnabled = voiceMode !== 'disabled' && voiceCapability.enabled

  // Determine which voice backend to use
  // Priority: LiveKit (if available) > WebSocket. Narrows the capability's
  // VoiceBackendType (which includes 'legacy') to the two backends the voice
  // session context actually supports — VoiceSessionRequest.backend.
  const useVoiceBackend: 'livekit' | 'websocket' = (() => {
    if (!voiceEnabled) return 'websocket'
    if (voiceCapability.livekitAvailable || voiceCapability.voiceBackend === 'livekit') {
      return 'livekit'
    }
    // Capability backend is 'legacy' | 'websocket' here — both fall through to WS.
    return 'websocket'
  })()

  // Determine the effective voice mode to use (for WebSocket mode only).
  // Priority: explicit `voiceMode` prop > persisted user preference > capability
  // auto-detection. We coerce the persisted preference (which has a third
  // 'realtime' value) to the legacy VoiceMode type used by useGameVoice.
  const effectiveVoiceMode: VoiceMode = (() => {
    if (!voiceEnabled) return 'push-to-talk' // Default, won't be used
    if (useVoiceBackend === 'livekit') return 'push-to-talk' // LiveKit doesn't use this
    // `voiceEnabled` already proved `voiceMode !== 'disabled'`, so we only
    // need to guard against the 'auto' branch here.
    if (voiceMode !== 'auto') return voiceMode
    if (voiceSettings.inputMode === 'realtime' && voiceCapability.realtimeAvailable) return 'realtime'
    if (voiceSettings.inputMode === 'click-to-send') return 'click-to-send'
    if (voiceSettings.inputMode === 'push-to-talk') return 'push-to-talk'
    if (voiceCapability.realtimeAvailable) return 'realtime'
    return 'push-to-talk'
  })()

  // Determine if avatar mode is available
  // Avatar mode requires voice to be enabled (for lip-sync)
  const avatarModeAvailable = avatarModeAvailableProp !== undefined
    ? avatarModeAvailableProp
    : voiceEnabled

  // Chat state
  const {
    messages,
    isLoading,
    isStreaming,
    transientArtifact,
    isSummarizing,
    auditStatus,
    error,
    conversationId,
    conversationSlug,
    conversationStats,
    sessionHud,
    sessionHudLoading,
    refetchSessionHud,
    sessionStatus,
    sessionEndReason,
    sessionEndMessage,
    sendMessage,
    clearError,
    resetConversation,
    retryLastMessage,
    editAndResend,
    cancelStreaming,
    toolUsageDetails,
    setToolUsageDetails,
    reasoningContent,
    setReasoningContent,
    addVoiceMessage,
    curatorArtifacts: hookCuratorArtifacts,
    addCuratorArtifact,
    removeCuratorArtifact,
    clearCuratorArtifacts,
  } = useGameChat({
    agentId,
    agent,
    ecosystemId,
    usePublicEndpoint,
    userDisplayName,
    initialConversationId,
    onConversationIdChange,
    onMessageForAnalysis,
  })

  useEffect(() => {
    onAuditStatusChange?.(auditStatus)
  }, [auditStatus, onAuditStatusChange])

  const displayAgent = useMemo<AgentInfo>(() => ({
    ...agent,
    health_status: sessionHud?.agent.health_status ?? agent.health_status,
    health_reason: sessionHud?.agent.health_reason ?? agent.health_reason,
  }), [agent, sessionHud])

  useEffect(() => {
    if (conversationId) {
      void refetchSessionHud()
    }
  }, [voiceSession.isConnected, voiceSession.connectionState, conversationId, refetchSessionHud])

  // Chat-bound dispatcher for actions emitted by inline UI artifacts
  // (Remote-DOM components, sandboxed HTML). `tool` and `prompt` actions
  // become real conversation turns via sendMessage; `notify` becomes a
  // toast. Form-modal submits route through a window event picked up below.
  const { showToast } = useToast()

  // Source the agent's declarative UI surface — populated at seed time
  // from the AgentPackageManifest's `ui_components` + `ui_action_policy`
  // fields (see modules/services/agent_package_service.py and
  // modules/import_package/models.py:AgentPackageManifest). The container
  // accepts both the top-level field promoted by the public agent payload
  // and the raw settings JSONB returned from authenticated endpoints; the
  // former wins when both are present.
  const agentUISurface = useMemo<AgentUISurfaceLike | null>(() => {
    const promoted = (agent as { ui_surface?: AgentUISurfaceLike | null }).ui_surface
    if (promoted) return promoted
    const settings = (agent as { settings?: { ui_surface?: AgentUISurfaceLike | null } | null }).settings
    return settings?.ui_surface ?? null
  }, [agent])

  const resourceGate = useMemo(
    () => buildResourceGate(agentUISurface),
    [agentUISurface],
  )
  const policyGate = useMemo(
    () => buildPolicyGate(agentUISurface),
    [agentUISurface],
  )
  // Tool-result trigger resolver: when a tool result lacks its own
  // `_meta.ui`, MessageRenderer asks this resolver if any of the
  // agent's declared `ui_components.triggers.tool_results_matching`
  // entries match — if so, the component's `resource_uri` is
  // synthesized as the meta. This is the zero-tenant-code path for
  // tying tools to inline UI.
  const toolTriggerResolver = useMemo(
    () => buildToolTriggerResolver(agentUISurface),
    [agentUISurface],
  )

  const uiActionDispatcher = useChatUIActionDispatcher({
    sendMessage,
    showToast: (msg, level) =>
      showToast(msg, (level || 'info') as any),
    policyGate,
  })

  // Bridge CustomFieldFormModal submissions into the conversation. The modal
  // is mounted globally inside MCPUIProvider (outside this tree), so it
  // can't reach UIActionContext directly — it emits a window event and we
  // dispatch a synthetic_turn from here, where sendMessage is in scope.
  useEffect(() => {
    const handler = (event: Event) => {
      const ce = event as CustomEvent<{
        title?: string
        entity_type?: string
        entity_id?: number
        summary: string
        values: Record<string, unknown>
        field_labels: Record<string, string>
      }>
      const detail = ce.detail
      if (!detail || !detail.summary) return
      void uiActionDispatcher({
        type: 'synthetic_turn',
        payload: {
          summary: detail.summary,
          kind: 'form_response',
          data: {
            entity_type: detail.entity_type,
            entity_id: detail.entity_id,
            title: detail.title,
            values: detail.values,
            field_labels: detail.field_labels,
          },
        },
      })
    }
    window.addEventListener('agent-form-submitted', handler as EventListener)
    return () => {
      window.removeEventListener('agent-form-submitted', handler as EventListener)
    }
  }, [uiActionDispatcher])

  // Persist the in-progress draft per conversation so a refresh / navigate-away
  // doesn't lose it; restored on mount, cleared when the composer empties on send.
  useComposerDraft(conversationId, inputValue, setInputValue)

  // "Brain ladder" effort for the next reply — sticky per conversation, default mid.
  const [effort, setEffort] = useStickyEffort(conversationId)

  // Attachment management for vision-enabled chat
  const attachments = useGameChatAttachments({
    ecosystemId,
    conversationId: conversationId || undefined,
    agentId,
    // Always allow text/plain alongside the vision image formats so a large
    // pasted-text blob (converted to a synthetic "Pasted text" file by the
    // composer) is accepted regardless of whether the model has vision. When
    // no vision formats are configured, `undefined` falls back to the hook's
    // default allowlist, which already includes text/plain.
    allowedTypes: visionCapability.supportedFormats.length > 0
      ? [...visionCapability.supportedFormats, 'text/plain']
      : undefined,
    // Tell the user WHY a dropped/picked file didn't attach instead of the old
    // silent console.warn (Windows .md/.csv with empty MIME used to just vanish).
    onReject: (rejections) => {
      if (rejections.length === 1) {
        const r = rejections[0]
        showToast(r.file ? `${r.file} ${r.reason} — not attached.` : r.reason, 'warning')
      } else {
        const named = rejections.map((r) => r.file).filter(Boolean).join(', ')
        showToast(`${rejections.length} files weren't attached${named ? ` (${named})` : ''}.`, 'warning')
      }
    },
  })

  // Poll for conversation-scoped MCP tasks (Curator progress, etc.)
  // This syncs the polled tasks with the MCPUIProvider state
  const { tasks: polledTasks } = useConversationMCPTasks({
    conversationId,
    enabled: !usePublicEndpoint && conversationId !== null,
    pollInterval: 3000,
    activeOnly: true,
    onTasksUpdate: useCallback((tasks: ConversationMCPTask[]) => {
      // Sync polled tasks to MCPUIProvider for consistent state management
      tasks.forEach((task: ConversationMCPTask) => {
        mcpUI.updateTask(convertToMCPTask(task))
      })
    }, [mcpUI]),
  })

  // Combine MCPUIProvider tasks with polled tasks for display
  const activeTasks = useMemo(() => {
    // Use polled tasks if available, otherwise fall back to provider state
    if (polledTasks.length > 0) {
      return polledTasks
        .filter(t => t.state === 'working' || t.state === 'input_required')
        .map(convertToMCPTask)
    }
    return Array.from(mcpUI.state.activeTasks.values()).filter(
      (t) => t.status === 'working' || t.status === 'input_required'
    )
  }, [polledTasks, mcpUI.state.activeTasks])

  const resolvedVoiceChatPath = voiceChatPath || `${location.pathname}${location.search}`
  const voiceSessionRequest = useMemo(() => {
    if (!voiceEnabled || !conversationId || !ecosystemId) {
      return null
    }
    return {
      backend: useVoiceBackend,
      agentId,
      agentName: agent.display_name || agent.name,
      conversationId,
      ecosystemId,
      ecosystemSlug: ecosystemSlug || agent.ecosystem?.slug,
      agentSlug: agent.slug,
      agentAvatarUrl: agent.avatar_url ?? null,
      isPublic: usePublicEndpoint,
      chatPath: resolvedVoiceChatPath,
      surface: effectiveSurface,
    } as const
  }, [
    voiceEnabled,
    conversationId,
    ecosystemId,
    useVoiceBackend,
    agentId,
    agent.display_name,
    agent.name,
    ecosystemSlug,
    agent.ecosystem?.slug,
    agent.slug,
    agent.avatar_url,
    usePublicEndpoint,
    resolvedVoiceChatPath,
    effectiveSurface,
  ])
  const voiceSessionMatches = voiceSessionRequest
    ? voiceSession.matchesSession(voiceSessionRequest)
    : false
  const activeLiveKit = voiceSessionMatches && useVoiceBackend === 'livekit'
  const activeWebsocket = voiceSessionMatches && useVoiceBackend !== 'livekit'

  useEffect(() => {
    transcriptSeqRef.current = voiceSession.transcriptEvent.seq
    responseSeqRef.current = voiceSession.responseEvent.seq
  }, [voiceSessionMatches])

  useEffect(() => {
    if (!activeWebsocket) return
    if (voiceSession.transcriptEvent.seq === transcriptSeqRef.current) return
    transcriptSeqRef.current = voiceSession.transcriptEvent.seq
    const text = voiceSession.transcriptEvent.text
    setCurrentVoiceTranscript(text)
    if (text && addVoiceMessage) {
      addVoiceMessage(text, 'user')
      messageListRef.current?.enableAutoScroll()
    }
  }, [activeWebsocket, addVoiceMessage, voiceSession.transcriptEvent])

  useEffect(() => {
    if (!activeWebsocket) return
    if (voiceSession.responseEvent.seq === responseSeqRef.current) return
    responseSeqRef.current = voiceSession.responseEvent.seq
    const text = voiceSession.responseEvent.text
    setCurrentVoiceResponse(text)
    setCurrentVoiceTranscript('')
    if (text && addVoiceMessage) {
      addVoiceMessage(text, 'agent')
      messageListRef.current?.enableAutoScroll()
    }
  }, [activeWebsocket, addVoiceMessage, voiceSession.responseEvent])

  useEffect(() => {
    if ((activeLiveKit || activeWebsocket) && voiceSession.error) {
      setVoiceError(voiceSession.error)
      return
    }
    setVoiceError(null)
  }, [activeLiveKit, activeWebsocket, voiceSession.error])
  const voiceErrorDisplay = getVoiceErrorDisplay(voiceError)
  const sessionVoiceErrorDisplay = getVoiceErrorDisplay(voiceSession.error)

  // Auto-switch to voice mode when voice connects, and back to text when disconnects
  // Handle both WebSocket and LiveKit backends
  useEffect(() => {
    const isConnected = activeLiveKit
      ? voiceSession.isConnected
      : activeWebsocket
        ? voiceSession.connectionState === 'connected'
        : false
    const isDisconnected = activeLiveKit
      ? !voiceSession.isConnected && !voiceSession.isConnecting
      : activeWebsocket
        ? voiceSession.connectionState === 'disconnected' || voiceSession.connectionState === 'error'
        : true

    if (isConnected) {
      setChatInputMode('voice')
      // Clear any previous transcript/response
      setCurrentVoiceTranscript('')
      setCurrentVoiceResponse('')
    } else if (isDisconnected && chatInputMode === 'voice') {
      // Only switch back if we were in voice mode
      setChatInputMode('text')
    }
  }, [
    activeLiveKit,
    activeWebsocket,
    chatInputMode,
    voiceSession.connectionState,
    voiceSession.isConnected,
    voiceSession.isConnecting,
  ])

  // Pass audio element to parent for avatar sync
  React.useEffect(() => {
    if (onAudioElement) {
      onAudioElement(activeWebsocket ? voiceSession.audioElement : null)
    }
  }, [activeWebsocket, onAudioElement, voiceSession.audioElement])

  // Curator artifacts - use external if provided, otherwise from hook
  const curatorArtifacts = externalCuratorArtifacts ?? hookCuratorArtifacts

  // Handle layout mode change
  const handleLayoutModeChange = useCallback((mode: LayoutMode) => {
    setLayoutMode(mode)
    onLayoutModeChange?.(mode)
  }, [onLayoutModeChange])

  // Handle curator panel toggle
  const handleCuratorPanelToggle = useCallback(() => {
    setCuratorPanelOpen(prev => !prev)
  }, [])

  // Handle artifact click from curator panel or messages. Both `CuratorArtifact`
  // (mcp shape) and `ContextualArtifact` (artifacts.ts shape) share enough
  // structure (artifact_id, display_type, title, data) that we can pass them
  // through the same external callback. We do a defensive cast so the legacy
  // host-page handler still receives a ContextualArtifact-compatible object.
  const handleArtifactClick = useCallback((artifact: ContextualArtifact | CuratorArtifact) => {
    onArtifactClick?.(artifact as ContextualArtifact)
  }, [onArtifactClick])

  // Handle artifact action from curator panel. Accepts both CuratorArtifact
  // (mcp shape) and ContextualArtifact since the panel emits the union.
  const handleArtifactAction = useCallback((action: any, artifact: CuratorArtifact | ContextualArtifact) => {
    if (action.action === 'copy') {
      navigator.clipboard.writeText(JSON.stringify(artifact.data, null, 2))
    } else if (action.action === 'open' && action.url) {
      window.open(action.url, '_blank')
    }
    // Custom actions would be handled via onArtifactClick
  }, [])

  // Approval-request artifacts post their decision through GameApprovalCard's
  // own /api/conversations/{id}/resume call. This handler removes the resolved
  // artifact from the curator panel so it doesn't linger after the user acts.
  const handleApprovalDecision = useCallback(
    (artifact: { artifact_id: string }, _approved: boolean, _reason?: string) => {
      removeCuratorArtifact(artifact.artifact_id)
    },
    [removeCuratorArtifact],
  )

  // Handle send
  const handleSend = useCallback(
    async (
      message: string,
      extras?: { commands?: import('../../api/chatCommands').MessageCommandRef[] },
    ) => {
      setInputValue('')
      messageListRef.current?.enableAutoScroll()

      // Get uploaded attachments metadata and send with message
      const uploadedAttachments = attachments.getUploadedMetadata()
      const hasCommands = !!extras?.commands && extras.commands.length > 0
      const sendExtras =
        hasCommands || effort !== 'mid'
          ? { commands: extras?.commands, effort }
          : undefined
      await sendMessage(
        message,
        uploadedAttachments.length > 0 ? uploadedAttachments : undefined,
        sendExtras,
      )

      // Clear attachments after sending
      attachments.clearAttachments()
    },
    [sendMessage, attachments, effort],
  )

  // Handle tool usage click
  const handleToolUsageClick = useCallback((details: any[]) => {
    setToolUsageDetails(details as ToolUsageDetail[])
  }, [setToolUsageDetails])

  // Handle reasoning click
  const handleReasoningClick = useCallback((reasoning: string) => {
    setReasoningContent(reasoning)
  }, [setReasoningContent])

  // Compute voice activity state for indicator
  const getVoiceActivityState = useCallback((): VoiceActivityState => {
    if (activeWebsocket && sessionVoiceErrorDisplay?.kind === 'agent_unavailable') return 'warning'
    if (activeWebsocket && sessionVoiceErrorDisplay?.kind === 'transport_error') return 'error'
    if (activeWebsocket && voiceSession.connectionState === 'connecting') return 'connecting'
    if (activeWebsocket && voiceSession.isProcessing) return 'processing'
    if (activeWebsocket && voiceSession.isRecording) return 'listening'
    if (activeWebsocket && voiceSession.isSpeaking) return 'speaking'
    if (activeWebsocket && voiceSession.connectionState === 'connected') return 'idle'
    return 'idle'
  }, [
    activeWebsocket,
    voiceSession.connectionState,
    sessionVoiceErrorDisplay,
    voiceSession.isProcessing,
    voiceSession.isRecording,
    voiceSession.isSpeaking,
  ])

  const voiceActivityState = getVoiceActivityState()

  // Compute voice mode state for the new voice mode view
  const getVoiceModeState = useCallback((): VoiceModeState => {
    if (activeWebsocket && sessionVoiceErrorDisplay?.kind === 'transport_error') return 'error'
    if (activeWebsocket && voiceSession.isSpeaking) return 'speaking'
    if (activeWebsocket && voiceSession.isProcessing) return 'processing'
    if (activeWebsocket && voiceSession.isRecording) return 'recording'
    return 'ready'
  }, [activeWebsocket, sessionVoiceErrorDisplay, voiceSession.isProcessing, voiceSession.isRecording, voiceSession.isSpeaking])

  const voiceModeState = getVoiceModeState()

  // Determine voice interaction mode based on voice mode setting
  const voiceInteractionMode: VoiceInteractionMode = effectiveVoiceMode === 'push-to-talk'
    ? 'push-to-talk'
    : 'click-to-talk'

  // Show voice indicator when voice is active (not just idle)
  const showVoiceIndicator = voiceEnabled && activeWebsocket && voiceSession.connectionState === 'connected' && (
    voiceSession.isRecording || voiceSession.isProcessing || voiceSession.isSpeaking || !!voiceSession.error
  )

  // Check if session is active (can send messages)
  const isSessionActive = sessionStatus === 'active'
  const isAuditEnabled = Boolean(auditStatus?.enabled)
  const auditStateLabel = auditStatus?.status || 'active'
  const auditorRef = auditStatus?.resource_refs?.auditor
  const guardRef = auditStatus?.resource_refs?.guard
  const auditProfileUrl =
    (ecosystemSlug && (auditorRef?.slug || guardRef?.slug)
      ? buildResourceUrl(
          'agent',
          (auditorRef?.slug || guardRef?.slug) as string,
          ecosystemSlug,
          { useSlug: true }
        )
      : undefined) ||
    auditorRef?.urlPath ||
    auditorRef?.profile_url ||
    guardRef?.urlPath ||
    guardRef?.profile_url ||
    '/discover/agent/auditor'
  const auditText = auditStatus?.restriction?.active
    ? `This conversation is being audited (${auditStateLabel}) — ${auditStatus?.restriction?.reason || 'paused for review'}.`
    : `This conversation is being audited (${auditStateLabel}).`

  // Custom typing indicator
  const typingIndicator = (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
      <GameTypingIndicator
        style={typingIndicatorStyle}
        agentName={agent.display_name || agent.name}
        size="sm"
        showName={false}
      />
      {/* Transient status artifact (e.g. LLM queue status) shown during the
          wait; cleared by the streaming handler when content arrives. */}
      {transientArtifact && (
        <Box sx={{ maxWidth: 440 }}>
          <ArtifactRenderer artifacts={[transientArtifact]} />
        </Box>
      )}
    </Box>
  )

  // Plain empty state — the launchpad's fallback for text-only agents.
  const plainEmptyState = (
    <Box
      sx={{
        textAlign: 'center',
        p: 4,
        color: 'var(--game-text-muted)',
      }}
    >
      <Typography
        variant="h6"
        sx={{
          fontFamily: 'var(--game-font-heading)',
          color: 'var(--game-text-primary)',
          mb: 1,
        }}
      >
        Chat with {agent.display_name || agent.name}
      </Typography>
      <Typography
        variant="body2"
        sx={{
          fontFamily: 'var(--game-font-body)',
          color: 'var(--game-text-secondary)',
          mb: 2,
        }}
      >
        {agent.public_description || 'Start a conversation to get started.'}
      </Typography>
    </Box>
  )

  // The launchpad is the default chat-start on every surface (public + private).
  // It self-gates: text-only agents fall through to plainEmptyState. On a public
  // surface it fetches viewer-gated modalities by slug (anonymous-safe), so the
  // logged-out discover chat gets the same start UX, with non-public modes shown
  // locked. Pages may still pass an explicit `emptyState` to override this.
  const handleLaunchpadSelect = (m: AgentModality) => {
    if (m.presentation_mode === 'voice') {
      setDisplayMode('avatar')
    }
  }

  const defaultEmptyState = (
    <ConversationLaunchpad
      agentId={agent.id}
      agentSlug={agent.slug}
      agentName={agent.display_name || agent.name}
      publicMode={usePublicEndpoint}
      onSelect={handleLaunchpadSelect}
      onVisibilityChange={setLaunchpadVisible}
      fallback={plainEmptyState}
    />
  )

  return (
    <UIActionProvider dispatch={uiActionDispatcher} resourceGate={resourceGate} resolveToolTrigger={toolTriggerResolver}>
    <GameDropZone
      onDrop={attachmentsEnabled && visionCapability.hasVision ? attachments.addFiles : undefined}
      disabled={!attachmentsEnabled || !visionCapability.hasVision || !isSessionActive || isReadOnlyBinding}
      accept={visionCapability.supportedFormats.length > 0 ? visionCapability.supportedFormats : ['image/*']}
      dropMessage="Drop images to analyze"
    >
      {/* Polite SR-only announcement of the response lifecycle (not the token
          stream — that would re-announce every token). */}
      <ChatA11yStatus busy={isStreaming || isLoading} />
      <ContainerWrapper
        sx={{
          height,
          maxHeight,
          ...(surface === 'sidebar-chat'
            ? {
                border: 'none',
                borderRadius: 0,
                boxShadow: 'none',
              }
            : {}),
          // Immersive: center the conversation in a readable column so the
          // freed horizontal space reads as deliberate framing, not emptiness.
          ...(immersive
            ? {
                maxWidth: 920,
                width: '100%',
                mx: 'auto',
                transition: 'max-width 0.3s ease',
              }
            : {}),
        }}
      >
        {/* Header - Minimal: avatar, name, actions only */}
      {showHeader && (
        <GameAgentHeader
          agent={displayAgent}
          showClose={showClose}
          onClose={onClose}
          isActive={isStreaming || isLoading}
          compact={false}
          displayMode={effectivePresentationMode === 'avatar' ? 'avatar' : displayMode}
          onDisplayModeChange={setDisplayMode}
          avatarModeAvailable={avatarModeAvailable}
          chatInputMode={chatInputMode}
          voiceModeAvailable={voiceEnabled}
        />
      )}

      {showHeader && isMobile && conversationId && (
        <Box sx={{ px: 1.5, py: 0.5, display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap' }}>
          <ChatSessionHUD hud={sessionHud} isLoading={sessionHudLoading} variant="compact" />
        </Box>
      )}

      {surface === 'sidebar-chat' && conversationId && (
        <Box sx={{ px: 1, py: 0.5, display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <ChatSessionHUD hud={sessionHud} isLoading={sessionHudLoading} variant="compact" />
        </Box>
      )}

      {/* Error banner with type-specific styling and user-appropriate messages.
          Suppressed when an inline error bubble is already present in the
          messages list — that path (useGameChat.onError emitting a
          metadata.error message) gives the user a single error shown in the
          natural spot where the agent's reply would have been, with retry
          buttons attached directly to the bubble. */}
      {(() => {
        // Compute once outside the AnimatePresence so we can short-circuit.
        const lastMessage = messages.length > 0 ? messages[messages.length - 1] : null
        const hasInlineErrorBubble = !!(
          lastMessage &&
          lastMessage.sender === 'agent' &&
          lastMessage.metadata?.error
        )
        return (
      <AnimatePresence>
        {error && !hasInlineErrorBubble && (() => {
          // Classify error and get appropriate message for user context.
          // usePublicEndpoint=true means unauthenticated public user — they
          // get the minimal message; authed users get the standard message.
          const isAuthenticated = !usePublicEndpoint
          const classified = classifyChatError(error, {
            userRole: isAuthenticated ? 'member' : 'public',
            isAuthenticated,
          })
          const displayConfig = getErrorDisplayConfig(classified)
          const displayMessage = isAuthenticated ? classified.standardMessage : classified.minimalMessage

          return (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ duration: 0.2 }}
              style={{
                padding: '10px 16px',
                background: displayConfig.bgColor,
                borderBottom: `1px solid ${displayConfig.borderColor}`,
                display: 'flex',
                flexDirection: 'column',
                gap: '8px',
              }}
            >
              <Box sx={{
                display: 'flex',
                alignItems: 'flex-start',
                justifyContent: 'space-between',
                gap: '12px',
              }}>
                <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, color: displayConfig.color, flex: 1 }}>
                  <Box sx={{ mt: 0.25 }}>{displayConfig.icon}</Box>
                  <Box>
                    <Typography
                      sx={{
                        color: displayConfig.color,
                        fontSize: '0.85rem',
                        fontFamily: 'var(--game-font-body)',
                        lineHeight: 1.4,
                      }}
                    >
                      {displayMessage}
                    </Typography>
                    {/* Show technical details for authenticated users if available */}
                    {isAuthenticated && classified.technicalDetails && (
                      <Typography
                        sx={{
                          color: 'var(--game-text-muted)',
                          fontSize: '0.7rem',
                          fontFamily: 'var(--game-font-body)',
                          mt: 0.5,
                          opacity: 0.8,
                        }}
                      >
                        {classified.technicalDetails}
                      </Typography>
                    )}
                  </Box>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexShrink: 0 }}>
                  {classified.showRetry && (
                    <GameButton
                      variant="ghost"
                      size="sm"
                      onClick={retryLastMessage}
                    >
                      <RetryIcon sx={{ fontSize: '1rem', mr: 0.5 }} />
                      Retry
                    </GameButton>
                  )}
                  <GameButton
                    variant="ghost"
                    size="sm"
                    onClick={resetConversation}
                  >
                    New Chat
                  </GameButton>
                  <IconButton
                    size="small"
                    onClick={clearError}
                    sx={{ color: displayConfig.color }}
                  >
                    <CloseIcon fontSize="small" />
                  </IconButton>
                </Box>
              </Box>
            </motion.div>
          )
        })()}
      </AnimatePresence>
        )
      })()}

      {/* Voice error banner - separate from chat errors */}
      <AnimatePresence>
        {voiceError && voiceErrorDisplay && (
          <VoiceErrorBanner
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
          >
            <VoiceErrorText>
              <MicOffIcon sx={{ fontSize: '1rem' }} />
              {voiceErrorDisplay.label}: {voiceErrorDisplay.message}
            </VoiceErrorText>
            <IconButton
              size="small"
              onClick={() => setVoiceError(null)}
              sx={{ color: voiceErrorDisplay.tone === 'warning' ? 'var(--game-warning, #ffaa00)' : 'var(--game-error, #ff5252)' }}
            >
              <CloseIcon fontSize="small" />
            </IconButton>
          </VoiceErrorBanner>
        )}
      </AnimatePresence>

      <AnimatePresence>
        {isAuditEnabled && !hideInlineAuditBanner && (
          <AuditBanner
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
          >
            <AuditBannerText>
              <AuditIcon sx={{ fontSize: '1rem' }} />
              {auditText}
            </AuditBannerText>
            <GameButton
              variant="ghost"
              size="sm"
              onClick={() => window.open(auditProfileUrl, '_blank', 'noopener,noreferrer')}
            >
              View auditor
            </GameButton>
          </AuditBanner>
        )}
        {/* Compact context bar — surface stats, curator toggle, and quick context.
            Hidden in sidebar-chat surface where the host already provides chrome,
            and on mobile where vertical space is too precious for an extra bar. */}
        {showHeader && surface !== 'sidebar-chat' && conversationId && (
          <GameContextBar
            agent={displayAgent}
            conversationStats={conversationStats}
            sessionHud={sessionHud}
            sessionHudLoading={sessionHudLoading}
            stats={{
              messageCount: messages.length,
              tokenCount: conversationStats?.current_tokens,
              tokenLimit: conversationStats?.model_context_limit,
              artifactCount: curatorArtifacts.length,
            }}
            artifactCount={curatorArtifacts.length}
            position="top"
            collapsible
            defaultCollapsed
            showMetrics
            onCuratorToggle={effectiveShowCuratorPanel ? handleCuratorPanelToggle : undefined}
            curatorPanelOpen={curatorPanelOpen}
            compact
          />
        )}
      </AnimatePresence>

      {/* Main content area with panel layout */}
      <GamePanelLayout
        mode={layoutMode}
        onModeChange={handleLayoutModeChange}
        showModeToggle={false}  // Disabled - only one panel (curator) is used, toggle is in context bar
        gap={0}
        rightPanel={(() => {
          // Curator artifacts take priority — they're conversation-scoped and
          // disappear when the agent stops producing them. Agent discovery is
          // the fallback surface for when there's nothing to curate but the
          // user might want to switch agents.
          if (effectiveShowCuratorPanel && curatorPanelOpen && curatorArtifacts.length > 0) {
            return {
              position: 'right' as const,
              content: (
                <GameCuratorPanel
                  artifacts={curatorArtifacts}
                  onArtifactClick={handleArtifactClick}
                  onAction={handleArtifactAction}
                  ecosystemSlug={ecosystemSlug}
                  onClose={() => setCuratorPanelOpen(false)}
                />
              ),
              size: 340,
              collapsible: true,
              defaultCollapsed: false,
              id: 'curator',
            } satisfies PanelConfig
          }
          if (agentDiscoveryEnabled && curatorPanelOpen && ecosystemSlug) {
            return {
              position: 'right' as const,
              content: (
                <GameAgentDiscoveryPanel
                  ecosystemSlug={ecosystemSlug}
                  currentAgentId={agentId}
                  onClose={() => setCuratorPanelOpen(false)}
                />
              ),
              size: 320,
              collapsible: true,
              defaultCollapsed: false,
              id: 'agent-discovery',
            } satisfies PanelConfig
          }
          return undefined
        })()}
      >
        {/* Messages - with optional avatar layout */}
        {displayMode === 'avatar' && ecosystemId ? (
          <MessagesSection>
            <GameAvatarLayout
              agentId={agentId}
              ecosystemId={ecosystemId}
              avatarType={avatarType}
              visualizerStyle={agentVisualizerStyle(agent.id)}
              visualizerType={agentVisualizerType(agent.id)}
              audioElement={activeWebsocket ? voiceSession.audioElement : null}
              isActive={
                // WebSocket voice: use speaking/recording state
                // LiveKit voice: active when connected and not muted
                useVoiceBackend === 'livekit'
                  ? (activeLiveKit && voiceSession.isConnected && !voiceSession.isMuted)
                  : (activeWebsocket && (voiceSession.isSpeaking || voiceSession.isRecording))
              }
              size={avatarSize}
              glow={true}
            >
              <GameMessageList
                ref={messageListRef}
                messages={messages}
                agentName={agent.display_name || agent.name}
                agentAvatarUrl={agent.avatar_url}
                userDisplayName={userDisplayName}
                showToolUsage={true}
                onToolUsageClick={handleToolUsageClick}
                onReasoningClick={handleReasoningClick}
                isStreaming={isStreaming}
                typingIndicator={typingIndicator}
                isSuperadmin={effectiveDebugEnabled}
                emptyState={emptyState || defaultEmptyState}
                showInlineArtifacts={effectiveShowInlineArtifacts}
                onArtifactClick={handleArtifactClick}
                onApprovalDecision={handleApprovalDecision}
                ecosystemSlug={ecosystemSlug}
                onRetry={retryLastMessage}
                onCancel={cancelStreaming}
                onRegenerate={retryLastMessage}
                onEditMessage={editAndResend}
              />
            </GameAvatarLayout>
          </MessagesSection>
        ) : (
          <MessagesSection>
            <GameMessageList
              ref={messageListRef}
              messages={messages}
              agentName={agent.display_name || agent.name}
              agentAvatarUrl={agent.avatar_url}
              userDisplayName={userDisplayName}
              showToolUsage={true}
              onToolUsageClick={handleToolUsageClick}
              onReasoningClick={handleReasoningClick}
              isStreaming={isStreaming}
              typingIndicator={typingIndicator}
              isSuperadmin={effectiveDebugEnabled}
              emptyState={emptyState || defaultEmptyState}
              showInlineArtifacts={effectiveShowInlineArtifacts}
              onArtifactClick={handleArtifactClick}
              onApprovalDecision={handleApprovalDecision}
              ecosystemSlug={ecosystemSlug}
              onRetry={retryLastMessage}
              onCancel={cancelStreaming}
              onRegenerate={retryLastMessage}
              onEditMessage={editAndResend}
            />
          </MessagesSection>
        )}
      </GamePanelLayout>

      {/* Voice activity indicator (floating) - only show in text mode during connection */}
      <AnimatePresence>
        {showVoiceIndicator && chatInputMode === 'text' && (
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            style={{
              position: 'absolute',
              bottom: 100,
              right: 16,
              zIndex: 10,
            }}
          >
            <GameVoiceIndicator
              state={voiceActivityState}
              audioLevel={voiceSession.audioLevel}
              latency={null}
              error={voiceSession.error}
              label={sessionVoiceErrorDisplay?.label}
              showAudioLevel={true}
              showLatency={false}
              position="floating"
              size="md"
            />
          </motion.div>
        )}
      </AnimatePresence>

      {/* Session ended banner */}
      <Box sx={{ flexShrink: 0 }}>
        <AnimatePresence>
          {!isSessionActive && (
            <GameSessionEndedBanner
              sessionStatus={sessionStatus}
              endReason={sessionEndReason}
              message={sessionEndMessage}
              onStartNewConversation={resetConversation}
              canStartNew={true}
            />
          )}
        </AnimatePresence>
      </Box>

      {/* Input Section — hidden while the foyer (launchpad) occupies the surface
          so the mode picker stands alone; restored once a mode is picked. */}
      {!launchpadVisible && (
      <AnimatePresence mode="wait">
        {chatInputMode === 'voice' && useVoiceBackend === 'livekit' && activeLiveKit && voiceSession.isConnected ? (
          // LiveKit Voice Mode UI
          <motion.div
            key="livekit-voice-mode"
            style={{ flexShrink: 0 }}
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            transition={{ duration: 0.2 }}
          >
            <GameVoiceErrorBoundary
              size={isMobile ? 'compact' : 'standard'}
              onRetry={() => {
                void voiceSession.retry()
              }}
            >
              <GameLiveKitVoiceModeView
                agentName={agent.display_name || agent.name}
                isMuted={voiceSession.isMuted}
                isAgentSpeaking={voiceSession.isSpeaking}
                onToggleMute={voiceSession.toggleMute}
                onDisconnect={() => {
                  void voiceSession.disconnect()
                  setChatInputMode('text')
                }}
                onSwitchToText={() => {
                  void voiceSession.disconnect()
                  setChatInputMode('text')
                }}
                size={isMobile ? 'compact' : 'full'}
                error={voiceSession.error || undefined}
                layout={podcastModeRequested ? 'podcast' : 'standard'}
                audioData={voiceSession.liveKitAudioData}
                visualizerStyle={agentVisualizerStyle(agent.id)}
                agentAvatarUrl={agent.avatar_url || undefined}
                onOpenSettings={() => setVoiceSettingsOpen(true)}
              />
            </GameVoiceErrorBoundary>
          </motion.div>
        ) : chatInputMode === 'voice' && useVoiceBackend !== 'livekit' && activeWebsocket && voiceSession.connectionState === 'connected' ? (
          // WebSocket Voice Mode UI
          <motion.div
            key="websocket-voice-mode"
            style={{ flexShrink: 0 }}
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            transition={{ duration: 0.2 }}
          >
            <GameVoiceErrorBoundary
              size={isMobile ? 'compact' : 'standard'}
              onRetry={() => {
                void voiceSession.retry()
              }}
            >
              <GameVoiceModeView
                state={voiceModeState}
                interactionMode={voiceInteractionMode}
                audioLevel={voiceSession.audioLevel}
                error={voiceSession.error}
                agentName={agent.display_name || agent.name}
                onStartRecording={voiceSession.startRecording}
                onStopRecording={voiceSession.stopRecording}
                onDisconnect={() => {
                  void voiceSession.disconnect()
                }}
                onSwitchToText={() => {
                  void voiceSession.disconnect()
                  setChatInputMode('text')
                }}
                currentTranscript={currentVoiceTranscript}
                currentResponse={currentVoiceResponse}
                pushToTalkKey={voiceSettings.pushToTalkKey || ' '}
                size={isMobile ? 'compact' : 'full'}
                layout={podcastModeRequested ? 'podcast' : 'standard'}
                agentAudioElement={voiceSession.audioElement}
                visualizerStyle={agentVisualizerStyle(agent.id)}
                agentAvatarUrl={agent.avatar_url || undefined}
                // Identity-tier inputs for the disc's `<AgentAvatar>`.
                // Without these the voice modal falls back to legacy
                // URL-or-icon rendering; with them it inherits the same
                // per-tenant boring-avatars palette as the chat header.
                agentId={agent.id}
                agentSlug={(agent as any).slug}
                agentAvatarConfig={(agent as any).avatar_config}
                toolUsages={voiceSession.toolUsages}
                processingStatus={voiceSession.processingStatus}
                statusMessage={voiceSession.statusMessage}
                onOpenSettings={() => setVoiceSettingsOpen(true)}
              />
            </GameVoiceErrorBoundary>
          </motion.div>
        ) : (
          // Text Mode UI
          <motion.div
            key="text-mode"
            style={{ flexShrink: 0 }}
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            transition={{ duration: 0.2 }}
          >
            <InputSection
              sx={
                surface === 'sidebar-chat'
                  ? {
                      px: 1,
                      py: 1,
                      pt: 1,
                    }
                  : undefined
              }
            >
              <GameChatInput
                value={inputValue}
                onChange={setInputValue}
                onSend={handleSend}
                onFocusChange={onComposerFocusChange}
                // `error` is recoverable state ("last message failed") — not
                // session-dead state. Keeping it in the disabled condition
                // creates a lockout: a stream error sets `error`, the input
                // becomes disabled, and the user has no way to unstick it
                // because the X-to-clear button on the top banner is hidden
                // whenever an inline error bubble is showing. Send-attempts
                // already clear `error` on entry (useGameChat.ts ~L665), so
                // the natural retry pathway just works once we let the user
                // type again. Session-terminal conditions (session ended,
                // read-only binding) remain in the disabled set.
                disabled={!isSessionActive || isReadOnlyBinding}
                isLoading={isLoading}
                isStreaming={isStreaming}
                // Turns the composer's Send into a Stop while a response is
                // in-flight, wired to the same cancel used by the transcript.
                onStop={cancelStreaming}
                isSummarizing={isSummarizing}
                density={surface === 'sidebar-chat' ? 'compact' : 'default'}
                placeholder={
                  isReadOnlyBinding
                    ? 'Read-only conversation'
                    : !isSessionActive
                      ? 'Session ended'
                      : surface === 'sidebar-chat'
                        ? `Message ${agent.display_name || agent.name}… (Shift+Enter for newline)`
                        : `Message ${agent.display_name || agent.name}...`
                }
                ecosystemId={ecosystemId}
                agentId={agentId}
                conversationId={conversationId || undefined}
                conversationSlug={
                  // useGameChat only learns the slug when IT creates the conversation.
                  // For adopted/existing conversations (sidebar reattachment, etc.)
                  // we only have the integer id — pass it as the key; the backend
                  // accepts slug-or-id at the {slug} path param.
                  conversationSlug || (conversationId ? String(conversationId) : undefined)
                }
                tokenCount={conversationStats?.current_tokens}
                contextLimit={conversationStats?.model_context_limit}
                contextFooterSlot={
                  <ChatSessionHUD
                    hud={sessionHud}
                    isLoading={sessionHudLoading}
                    variant="footer"
                  />
                }
                contextFooterLoading={sessionHudLoading}
                // Vision/image attachment props (route inline into a
                // vision-capable model on this turn).
                showImageAttachButton={attachmentsEnabled && visionCapability.hasVision}
                attachments={attachments.attachments}
                onFilesSelected={attachments.addFiles}
                onRemoveAttachment={attachments.removeAttachment}
                onRetryAttachment={attachments.retryUpload}
                isUploadingAttachments={attachments.isUploading}
                supportedFormats={visionCapability.supportedFormats}
                // General file attachments (PDFs, DOCX, XLSX, plain text).
                // ChatFileService inside the input POSTs each file to
                // /api/content with conversation_id; the backend extracts
                // synchronously, persists a Content row scoped to this
                // conversation (search_tier='conversation'), and queues
                // background vectorization. The callback here receives
                // post-upload metadata so the parent can track / surface;
                // for now we just log — the file is already persisted and
                // available to the agent's next turn via RAG / search by
                // conversation_id.
                onFileUpload={async (uploaded) => {
                  console.info(
                    '[chat-upload] %d file(s) attached to conversation %s:',
                    uploaded.length, conversationId, uploaded
                  )
                }}
                modeSlot={
                  isReadOnlyBinding ? undefined : (
                    <Box sx={{ display: 'flex', gap: '6px', alignItems: 'center', flexWrap: 'wrap' }}>
                      {/* Brain-ladder effort — client-side, so it shows even before a
                          conversation exists (applies to the next reply). */}
                      <EffortSelector value={effort} onChange={setEffort} disabled={!isSessionActive} />
                      {conversationSlug || conversationId ? (
                        <OperatingModeSelector
                          conversationSlug={conversationSlug || String(conversationId)}
                          disabled={!isSessionActive}
                        />
                      ) : null}
                    </Box>
                  )
                }
                voiceSlot={
                  voiceEnabled ? (
                    // One clean voice affordance in the composer. The push-to-talk /
                    // hands-free switch and voice settings live in the voice room,
                    // not bolted onto the text composer.
                    <GameVoiceInput
                        connectionState={
                          useVoiceBackend === 'livekit'
                            ? (activeLiveKit
                                ? (voiceSession.isConnecting ? 'connecting' : voiceSession.isConnected ? 'connected' : 'disconnected')
                                : 'disconnected')
                            : activeWebsocket
                              ? voiceSession.connectionState
                              : 'disconnected'
                        }
                        isRecording={useVoiceBackend === 'livekit' ? false : activeWebsocket ? voiceSession.isRecording : false}
                        isProcessing={useVoiceBackend === 'livekit' ? false : activeWebsocket ? voiceSession.isProcessing : false}
                        audioLevel={useVoiceBackend === 'livekit' ? 0 : activeWebsocket ? voiceSession.audioLevel : 0}
                        error={voiceSessionMatches ? voiceSession.error : null}
                        mode={effectiveVoiceMode === 'push-to-talk' ? 'push-to-talk' : 'click-to-send'}
                        onStartRecording={voiceSession.startRecording}
                        onStopRecording={voiceSession.stopRecording}
                        onConnect={() => {
                          if (voiceSessionRequest) {
                            void voiceSession.startSession(voiceSessionRequest)
                          }
                        }}
                        // See sibling rationale on GameChatInput's disabled
                        // above — `error` is recoverable and shouldn't block
                        // retry via voice any more than it blocks retry via
                        // text. Voice has its own error state (passed via
                        // the `error` prop) and is governed by isLoading
                        // and session-terminal conditions.
                        disabled={isLoading || voiceCapability.isLoading || !isSessionActive || isReadOnlyBinding}
                        size={surface === 'sidebar-chat' ? 'small' : 'medium'}
                        tooltip={
                          voiceCapability.isLoading
                            ? 'Checking voice availability...'
                            : useVoiceBackend === 'livekit'
                              ? 'Start LiveKit voice chat'
                              : undefined
                        }
                        enableKeyboardShortcut={useVoiceBackend !== 'livekit' && effectiveVoiceMode === 'push-to-talk' && voiceSettings.enableShortcuts}
                        shortcutKey={voiceSettings.pushToTalkKey || ' '}
                      />
                  ) : undefined
                }
              />
            </InputSection>
          </motion.div>
        )}
      </AnimatePresence>
      )}

      {/* MCP Async Task Progress (floating) */}
      <AnimatePresence>
        {activeTasks.length > 0 && (
          <motion.div
            initial={{ opacity: 0, x: 20 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: 20 }}
            style={{
              position: 'absolute',
              top: showHeader ? 80 : 16,
              right: 16,
              zIndex: 10,
              maxWidth: 280,
            }}
          >
            {activeTasks.slice(0, 2).map((task) => (
              <GameMCPTaskProgress
                key={task.taskId}
                taskId={task.taskId}
                state={task.status}
                progress={task.progress !== undefined ? task.progress * 100 : undefined}
                message={task.message}
                variant="floating"
                compact
              />
            ))}
          </motion.div>
        )}
      </AnimatePresence>

      {/* MCP Elicitation Dialog */}
      <GameElicitationDialog
        open={!!currentElicitation}
        request={currentElicitation}
        onSubmit={(data) => {
          if (currentElicitation) {
            mcpUI.completeElicitation(currentElicitation.elicitationId, data)
          }
        }}
        onCancel={() => {
          if (currentElicitation) {
            mcpUI.cancelElicitation(currentElicitation.elicitationId)
          }
        }}
      />

      {/* Tool Usage Dialog */}
      <ToolUsageDialog
        open={effectiveShowToolDialogs && !!toolUsageDetails && toolUsageDetails.length > 0}
        onClose={() => setToolUsageDetails(null)}
        maxWidth="sm"
        fullWidth
      >
        <DialogHeader>
          <Typography variant="h6" sx={{ fontWeight: 600 }}>
            Tool Usage ({toolUsageDetails?.length || 0})
          </Typography>
          <IconButton
            onClick={() => setToolUsageDetails(null)}
            sx={{ color: 'var(--game-text-muted)' }}
          >
            <CloseIcon />
          </IconButton>
        </DialogHeader>
        <DialogBody>
          {toolUsageDetails?.map((tool, index) =>
            tool.tool_name === 'consult_instinct' ? (
              // Bespoke verdict-forward render for Instinct (reflex) calls.
              <GameInstinctCard
                key={`${tool.tool_name}-${index}`}
                tool={tool}
                defaultExpanded={toolUsageDetails.length === 1}
              />
            ) : (
              <GameToolExecutionCard
                key={`${tool.tool_name}-${index}`}
                tool={tool}
                defaultExpanded={toolUsageDetails.length === 1}
                compact={false}
              />
            ),
          )}
        </DialogBody>
        <DialogActions sx={{ p: 2, borderTop: '1px solid var(--game-border-subtle)' }}>
          <GameButton
            variant="secondary"
            size="sm"
            onClick={() => setToolUsageDetails(null)}
          >
            Close
          </GameButton>
        </DialogActions>
      </ToolUsageDialog>

      {/* Reasoning Dialog */}
      <ToolUsageDialog
        open={effectiveShowToolDialogs && !!reasoningContent}
        onClose={() => setReasoningContent(null)}
        maxWidth="sm"
        fullWidth
      >
        <DialogHeader>
          <Typography variant="h6" sx={{ fontWeight: 600 }}>
            Agent Reasoning
          </Typography>
          <IconButton
            onClick={() => setReasoningContent(null)}
            sx={{ color: 'var(--game-text-muted)' }}
          >
            <CloseIcon />
          </IconButton>
        </DialogHeader>
        <DialogBody>
          <ReasoningContent>{reasoningContent}</ReasoningContent>
        </DialogBody>
        <DialogActions sx={{ p: 2, borderTop: '1px solid var(--game-border-subtle)' }}>
          <GameButton
            variant="secondary"
            size="sm"
            onClick={() => setReasoningContent(null)}
          >
            Close
          </GameButton>
        </DialogActions>
      </ToolUsageDialog>

      {/* Voice Settings Dialog */}
      <GameDialog compat
        open={voiceSettingsOpen}
        onClose={() => setVoiceSettingsOpen(false)}
        maxWidth="sm"
        fullWidth
        PaperProps={{
          sx: {
            background: 'transparent',
            boxShadow: 'none',
          },
        }}
      >
        <GameVoiceSettings
          settings={voiceSettings}
          onSettingsChange={setVoiceSettings}
          availableModes={['push-to-talk', 'click-to-send']}
          realtimeAvailable={voiceCapability.realtimeAvailable}
          avatarAvailable={avatarModeAvailable}
          defaultExpanded
        />
      </GameDialog>
      </ContainerWrapper>
    </GameDropZone>
    </UIActionProvider>
  )
}

export default GameChatContainer
