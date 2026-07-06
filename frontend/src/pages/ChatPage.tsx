import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import CenterFocusStrongIcon from '@mui/icons-material/CenterFocusStrong'
import CloseFullscreenIcon from '@mui/icons-material/CloseFullscreen'
import EditIcon from '@mui/icons-material/Edit'
import ViewSidebarIcon from '@mui/icons-material/ViewSidebar'
import {
  Box,
  Button,
  IconButton,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { getAgentModalities, getAgents, getContextualArtifacts, getPrimaryAgent, getSettings, type AgentModality } from '../api'
import { useRegisterAction } from '../hotkeys'
import AgentSelector from '../components/AgentSelector'
import AvatarChatLayout from '../components/avatar/AvatarChatLayout'
import ChatModeSelector, { type ChatMode } from '../components/chat/ChatModeSelector'
import { useEcosystem } from '../components/EcosystemProvider'
import GameChatContainer from '../components/game-chat/GameChatContainer'
import ConversationLaunchpad from '../components/game-chat/ConversationLaunchpad'
import type { AgentInfo } from '../components/game-chat/GameAgentHeader'
import LoadingSpinner from '../components/LoadingSpinner'
import PodcastChatLayout from '../components/podcast/PodcastChatLayout'
import { useChatFocus } from '../contexts/ChatFocusContext'
import { useSidebarChat } from '../contexts/SidebarChatContext'
import { useVoiceSession } from '../contexts/VoiceSessionContext'
import { useDebouncedCallback } from '../hooks/useDebouncedCallback'
import { useLive2DModel } from '../hooks/useLive2DModel'
import { getAgentAvatar, resolveAvatarType } from '../services/avatarApi'
import type { Artifact } from '../types/artifacts'
import { accumulateArtifacts, clearUnpinned, reorderPinnedFirst } from '../utils/contextualArtifacts'
import { NON_CHAT_AGENT_SLUGS, filterChatInvokableAgents } from '../utils/agents'
import { buildResourceUrl } from '../utils/resourceUrls'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { GameChip, GameTooltip } from '../components/game'

export default function ChatPage() {
  const ecosystem = useEcosystem()
  const { id: currentEcosystemId, loading: ecosystemLoading } = ecosystem
  const [searchParams] = useSearchParams()
  const { openChat } = useSidebarChat()
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const reduceMotion = useReducedMotion()
  const chatFocus = useChatFocus()
  // Mobile: composer focus drives the transient reflow (nav slides away,
  // toolbar collapses). Desktop: explicit immersive ("podcast / zen") toggle.
  const { isComposing, isImmersive } = chatFocus
  const immersiveActive = isImmersive && !isMobile

  const handleComposerFocusChange = useCallback(
    (focused: boolean) => {
      // The reflow is a mobile-only affordance; on desktop the composer simply
      // glows (its own :focus-within style) and immersive is opt-in.
      if (!isMobile) return
      chatFocus.setComposing(focused)
    },
    [isMobile, chatFocus],
  )

  // Esc leaves immersive mode — registered as a page-scoped hotkey action,
  // active only while immersive. allowInInput so it still fires from the composer.
  useRegisterAction(
    immersiveActive
      ? {
          id: 'exit-immersive',
          label: 'Exit immersive mode',
          scope: 'chat',
          defaultKeys: 'escape',
          allowInInput: true,
          run: () => chatFocus.exitImmersive(),
        }
      : null,
    [immersiveActive, chatFocus],
  )

  // Switching to a viewport where the active mode doesn't apply should settle
  // chrome back to rest rather than leave it half-reflowed.
  useEffect(() => {
    if (isMobile && isImmersive) chatFocus.exitImmersive()
    if (!isMobile && isComposing) chatFocus.setComposing(false)
  }, [isMobile, isImmersive, isComposing, chatFocus])
  
  const { data: agents = [], isLoading: loadingAgents, error: agentsError } = useQuery({
    queryKey: ['agents', currentEcosystemId],
    queryFn: () => getAgents().then(r => r.data),
    staleTime: 300000,
    refetchOnWindowFocus: false,
    refetchOnMount: false,
    enabled: !!currentEcosystemId,
    retry: (failureCount, error: any) => {
      if (failureCount < 3 && (
        error?.response?.status === 502 ||
        error?.response?.status === 503 ||
        error?.response?.status === 504 ||
        error?.code === 'ECONNABORTED'
      )) {
        return true
      }
      return false
    },
    retryDelay: (attemptIndex) => Math.min(1000 * 2 ** attemptIndex, 30000),
  })

  const { data: settings, isLoading: loadingSettings } = useQuery({
    queryKey: ['settings', currentEcosystemId],
    queryFn: () => getSettings().then(r => r.data),
    staleTime: 300000,
    refetchOnWindowFocus: false,
    refetchOnMount: false,
    enabled: !!currentEcosystemId,
    retry: 2,
    retryDelay: 1000,
  })

  const { data: primaryAgent, isLoading: loadingPrimaryAgent } = useQuery({
    queryKey: ['primary-agent', currentEcosystemId],
    queryFn: () => getPrimaryAgent(currentEcosystemId!).then(r => r.data),
    staleTime: 300000,
    refetchOnWindowFocus: false,
    refetchOnMount: false,
    enabled: !!currentEcosystemId,
    retry: 2,
    retryDelay: 1000,
  })

  const [agentId, setAgentId] = useState<number | undefined>(undefined)
  const initialChatModeFromParams = ((): ChatMode => {
    const mode = (searchParams.get('mode') || '').toLowerCase();
    if (mode === 'voice') return 'wireframe'; // voice maps to wireframe
    if (mode === 'wireframe') return 'wireframe';
    if (mode === 'podcast') return 'podcast';
    return 'text';
  })();

  const [chatMode, setChatMode] = useState<ChatMode>(initialChatModeFromParams)
  const [audioElement, setAudioElement] = useState<HTMLAudioElement | null>(null)
  const [activeConversationId, setActiveConversationId] = useState<number | null>(null)
  const voiceSession = useVoiceSession()
  const requestedAgentId = Number(searchParams.get('agent') || '')
  const requestedVoiceSurface = (searchParams.get('voice_surface') || '').trim().toLowerCase()
  // Did the user arrive with an EXPLICIT mode choice (a "Text Chat" / "Voice Chat"
  // button → ?mode=text|voice)? If so, honour it: the agent's launchpad
  // mode-selector empty-state is for the GENERIC "Chat with Agent" entry (no mode)
  // only. Without this guard the text composer renders first, then the async
  // `agentModalities` query resolves and the launchpad pops in over the chosen
  // mode — the reported "clicked text, then it shifted to the big re-select
  // buttons" jank.
  const explicitModeRequested = !!(searchParams.get('mode') || '').trim()
  const voiceSurface = requestedVoiceSurface === 'sidebar-chat' ? 'sidebar-chat' : 'full-chat'
  const persistedVoiceSession = voiceSession.activeSession
  const persistedVoiceConversationId =
    persistedVoiceSession &&
    !persistedVoiceSession.isPublic &&
    (!currentEcosystemId || persistedVoiceSession.ecosystemId === currentEcosystemId) &&
    (!requestedAgentId || persistedVoiceSession.agentId === requestedAgentId)
      ? persistedVoiceSession.conversationId
      : null
  const resolvedConversationId = activeConversationId ?? persistedVoiceConversationId
  
  // Contextual artifacts state for podcast mode. Artifacts ACCUMULATE across
  // turns (conversation memory) rather than replacing per message; pinned ones
  // survive Clear and the retention cap. See utils/contextualArtifacts.
  const [contextualArtifacts, setContextualArtifacts] = useState<Artifact[]>([])
  const [pinnedArtifactIds, setPinnedArtifactIds] = useState<Set<string>>(new Set())
  const pinnedIdsRef = useRef(pinnedArtifactIds)
  useEffect(() => { pinnedIdsRef.current = pinnedArtifactIds }, [pinnedArtifactIds])
  const [extractedKeywords, setExtractedKeywords] = useState<string[]>([])
  const [artifactsLoading, setArtifactsLoading] = useState<boolean>(false)
  const [artifactsError, setArtifactsError] = useState<string | null>(null)
  const [lastAnalyzedMessage, setLastAnalyzedMessage] = useState<string>('')
  
  // Handle audio element changes from VoiceInline
  const handleAudioElementChange = useCallback((element: HTMLAudioElement | null) => {
    setAudioElement(element)
  }, [])
  
  // Handle chat mode changes - wireframe, live2d, visualizer, and podcast are voice-first shells
  const handleChatModeChange = useCallback((mode: ChatMode) => {
    setChatMode(mode)
  }, [])
  
  // Fetch contextual artifacts for podcast mode (debounced to prevent rapid API calls)
  const fetchContextualArtifactsImpl = useCallback(async (messageContent: string) => {
    if (!currentEcosystemId || !messageContent) {
      return
    }

    setArtifactsLoading(true)

    try {
      const response = await getContextualArtifacts({
        message_content: messageContent,
        max_artifacts: 5,
        min_relevance: 0.65,
        agent_id: agentId,
        conversation_id: resolvedConversationId || undefined
      })

      if (response.success) {
        setContextualArtifacts(prev =>
          accumulateArtifacts<Artifact>(response.artifacts || [], prev, pinnedIdsRef.current)
        )
        setExtractedKeywords(response.keywords_extracted || [])
        setArtifactsError(null)
      }
    } catch (error: any) {
      console.error('Failed to fetch contextual artifacts:', error)
      // Surface a degraded state in the column instead of failing silently —
      // under load or provider degradation the analyze endpoint 503s.
      const status = error?.response?.status
      setArtifactsError(
        status === 503
          ? 'The platform is busy or the analysis provider is degraded.'
          : 'Analysis request failed.'
      )
    } finally {
      setArtifactsLoading(false)
    }
  }, [currentEcosystemId, agentId, resolvedConversationId])

  // Debounced version - waits 500ms after last call before fetching
  const debouncedFetchArtifacts = useDebouncedCallback(fetchContextualArtifactsImpl, 500)

  // Public interface that checks for duplicate content and triggers debounced fetch
  const fetchContextualArtifacts = useCallback((messageContent: string) => {
    if (!messageContent || messageContent === lastAnalyzedMessage) {
      return
    }
    setLastAnalyzedMessage(messageContent)
    debouncedFetchArtifacts(messageContent)
  }, [lastAnalyzedMessage, debouncedFetchArtifacts])
  
  // Clear contextual artifacts — keeps pinned items (the "Clear" action).
  const clearContextualArtifacts = useCallback(() => {
    setContextualArtifacts(prev => clearUnpinned(prev, pinnedIdsRef.current))
    setExtractedKeywords([])
    setLastAnalyzedMessage('')
    setArtifactsError(null)
  }, [])

  // Full reset (agent/conversation change) — also drops pins.
  const resetContextualArtifacts = useCallback(() => {
    setContextualArtifacts([])
    setPinnedArtifactIds(new Set())
    setExtractedKeywords([])
    setLastAnalyzedMessage('')
    setArtifactsError(null)
  }, [])

  // Toggle a pin; pinned artifacts survive Clear + the retention cap.
  const handleTogglePin = useCallback((artifactId: string) => {
    setPinnedArtifactIds(prev => {
      const next = new Set(prev)
      if (next.has(artifactId)) next.delete(artifactId)
      else next.add(artifactId)
      return next
    })
  }, [])

  // Reorder pinned-first for immediate feedback when pins change (no re-fetch).
  useEffect(() => {
    setContextualArtifacts(prev => reorderPinnedFirst(prev, pinnedArtifactIds))
  }, [pinnedArtifactIds])

  // Filter out background-only agents (e.g., Curator) that shouldn't be chat-invokable.
  const chatInvokableAgents = filterChatInvokableAgents(agents as any[])
  const selectedAgent = chatInvokableAgents.find(a => a.id === agentId)
  const isLoading = loadingAgents || loadingSettings || loadingPrimaryAgent
  // Hold the navigation overlay until this page's primary data is ready
  // (see routeLoadingStore / LOADING_OVERLAY_UNIFICATION_PLAN.md).
  useMarkRouteReady(isLoading)
  const error = agentsError
  const effectiveAgentId =
    agentId ?? (chatInvokableAgents.length > 0 ? chatInvokableAgents.reduce((min, a) => (a.id < min ? a.id : min), chatInvokableAgents[0].id) : undefined)
  const effectiveAgentName = selectedAgent?.name || 'Agent'

  // Check if agent has wireframe avatar configured
  const { data: agentAvatar } = useQuery({
    queryKey: ['agent-avatar', agentId, currentEcosystemId],
    queryFn: () => getAgentAvatar(agentId!, currentEcosystemId!),
    enabled: !!agentId && !!currentEcosystemId,
    staleTime: 300000,
    retry: false, // Don't retry on 404/422 - agent might not have avatar
  })

  const agentAvatarType = resolveAvatarType(agentAvatar)
  const wireframeEnabled = agentAvatarType === 'wireframe'
  const visualizerEnabled = agentAvatarType === 'visualizer'
  // Per-agent conversation start experience (chat UX Phase 4). Shares the
  // ConversationLaunchpad's query key so there's a single fetch. When the agent
  // isn't launchpad-mode, the empty state is left untouched (default behavior).
  const { data: agentModalities } = useQuery({
    queryKey: ['agent-modalities', effectiveAgentId, null],
    queryFn: () => getAgentModalities(effectiveAgentId!).then((r) => r.data),
    enabled: !!effectiveAgentId,
    staleTime: 60000,
    retry: false,
  })
  const useLaunchpad = agentModalities?.start_experience === 'launchpad'

  const handleLaunchpadSelect = useCallback((modality: AgentModality) => {
    // Voice modality switches the presentation shell; other picks just open the
    // composer. (Operating-mode wiring rides the existing PUT once registry
    // entries carry mode hints.)
    if (modality.presentation_mode === 'voice') {
      setChatMode('wireframe')
    }
  }, [])

  const gameChatAgent = useMemo<AgentInfo | null>(() => {
    if (!selectedAgent) return null
    return {
      id: selectedAgent.id,
      slug: String((selectedAgent as any).slug || selectedAgent.id),
      name: selectedAgent.name,
      display_name: (selectedAgent as any).display_name || selectedAgent.name,
      avatar_url: (selectedAgent as any).avatar_url,
      public_description: (selectedAgent as any).description || (selectedAgent as any).persona,
      is_platform_agent: selectedAgent.is_platform_agent,
      is_primary_agent: primaryAgent?.id === selectedAgent.id,
      health_status: selectedAgent.enabled ? 'healthy' : 'disabled',
      job_stack: (selectedAgent as any)?.job_stack,
      ecosystem: ecosystem.slug
        ? {
            slug: ecosystem.slug,
            name: ecosystem.name || ecosystem.slug,
          }
        : undefined,
    }
  }, [ecosystem.name, ecosystem.slug, primaryAgent?.id, selectedAgent])

  // Check if Live2D mode is available for this agent
  const { model: live2dModel } = useLive2DModel(
    selectedAgent ? {
      id: selectedAgent.id,
      name: selectedAgent.name,
      persona: (selectedAgent as any).persona,
      description: (selectedAgent as any).description,
      jobs: (selectedAgent as any)?.job_stack?.map((j: any) => j.job_display_name || j.job_slug),
    } : null,
    { ecosystemId: currentEcosystemId, skipApiLookup: !selectedAgent }
  )

  // Live2D is enabled if we have a model selected (auto-matched or configured)
  const live2dEnabled = !!live2dModel

  useEffect(() => {
    if (chatInvokableAgents.length === 0) return

    const agentParam = searchParams.get('agent')
    if (agentParam) {
      const idFromParam = parseInt(agentParam)
      if (chatInvokableAgents.some(a => a.id === idFromParam)) {
        if (agentId !== idFromParam) setAgentId(idFromParam)
        return
      }
    }

    if (agentId == null) {
      if (primaryAgent?.id && chatInvokableAgents.some(a => a.id === primaryAgent.id)) {
        setAgentId(primaryAgent.id)
        return
      }
      const defaultAgent = (settings as any)?.default_agent
      if (defaultAgent && chatInvokableAgents.some(a => a.id === Number(defaultAgent))) {
        setAgentId(Number(defaultAgent))
        return
      }
      const lowestId = chatInvokableAgents.reduce((min, a) => (a.id < min ? a.id : min), chatInvokableAgents[0].id)
      setAgentId(lowestId)
    }
  }, [chatInvokableAgents, agentId, primaryAgent?.id, (settings as any)?.default_agent, searchParams])

  useEffect(() => {
    const session = voiceSession.activeSession
    if (!session) return
    if (session.isPublic) return
    if (!currentEcosystemId || session.ecosystemId !== currentEcosystemId) return
    if (!effectiveAgentId || session.agentId !== effectiveAgentId) return

    setActiveConversationId((prev) => prev ?? session.conversationId)
  }, [currentEcosystemId, effectiveAgentId, voiceSession.activeSession])

  useEffect(() => {
    setActiveConversationId(null)
    resetContextualArtifacts()
    setAudioElement(null)
  }, [effectiveAgentId, resetContextualArtifacts])

  if (isLoading) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <LoadingSpinner message="Loading agents..." size="large" />
      </Box>
    )
  }

  if (error) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <Box sx={{ textAlign: 'center' }}>
          <Typography variant="h6" color="error" gutterBottom>
            Connection Error
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Unable to load agents. The server may be temporarily unavailable.
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Error: {error?.message || 'Unknown error'}
          </Typography>
        </Box>
      </Box>
    )
  }

  if (!chatInvokableAgents || chatInvokableAgents.length === 0) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <Box sx={{ textAlign: 'center' }}>
          <Typography variant="h6" color="text.secondary" gutterBottom>
            No agents available
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Please check your connection and try refreshing the page.
          </Typography>
        </Box>
      </Box>
    )
  }

  const handleMoveToSidebar = () => {
    if (!effectiveAgentId) return
    if (!resolvedConversationId) return
    openChat({ agentId: effectiveAgentId, agentName: effectiveAgentName, conversationId: resolvedConversationId })
  }

  const renderGameChat = (mode: ChatMode) => {
    if (!effectiveAgentId || !gameChatAgent) return null

    const presentationMode =
      mode === 'podcast'
        ? 'podcast'
        : mode === 'wireframe'
          ? 'wireframe'
          : mode === 'live2d'
            ? 'live2d'
            : mode === 'visualizer'
              ? 'visualizer'
              : mode === 'avatar'
                ? 'avatar'
                : 'text'

    return (
      <GameChatContainer
        key={`agent-${effectiveAgentId}-${mode}`}
        agentId={effectiveAgentId}
        agent={gameChatAgent}
        ecosystemId={currentEcosystemId}
        ecosystemSlug={ecosystem.slug}
        initialConversationId={resolvedConversationId || undefined}
        onConversationIdChange={setActiveConversationId}
        onMessageForAnalysis={
          mode === 'podcast'
            ? (content) => {
                fetchContextualArtifacts(content)
              }
            : undefined
        }
        onAudioElement={handleAudioElementChange}
        onComposerFocusChange={handleComposerFocusChange}
        immersive={immersiveActive && mode === 'text'}
        voiceMode="auto"
        voiceSurface={voiceSurface}
        surface={mode === 'text' ? voiceSurface : 'full-chat'}
        presentationMode={presentationMode}
        emptyState={useLaunchpad && effectiveAgentId && !explicitModeRequested ? (
          <ConversationLaunchpad
            agentId={effectiveAgentId}
            agentName={gameChatAgent?.display_name || effectiveAgentName}
            onSelect={handleLaunchpadSelect}
          />
        ) : undefined}
        conversationBinding={resolvedConversationId ? 'resumeById' : 'create'}
        featureFlags={{
          curator: mode !== 'podcast',
          artifacts: true,
          toolDialogs: true,
        }}
        showCuratorPanel={mode !== 'podcast'}
        showInlineArtifacts={true}
        initialDisplayMode="text"
        height="100%"
      />
    )
  }

  // Toolbar chrome steps out of the way when the chat takes center stage: on
  // mobile while composing (the bottom nav has slid away too), and on desktop
  // in immersive mode.
  const collapseToolbar = (isMobile && isComposing) || immersiveActive
  const motionTransition = reduceMotion ? { duration: 0 } : { duration: 0.28, ease: 'easeInOut' as const }

  return (
    <Box sx={{
      position: 'relative',
      height: '100%',
      minHeight: 0,
      display: 'flex',
      flexDirection: 'column',
      overflow: 'hidden',
      p: { xs: 1, sm: 2 },
      gap: { xs: 0.5, sm: 1 },
      // While composing the bottom nav is gone, so the chat reclaims that space.
      pb: { xs: isComposing ? 1 : '80px', md: 2 },
      transition: 'padding-bottom 0.28s ease, background 0.28s ease',
      // Immersive: a soft vignette frames the centered conversation column.
      ...(immersiveActive
        ? {
            background:
              'radial-gradient(ellipse at 50% 0%, color-mix(in srgb, var(--game-surface-medium) 40%, transparent) 0%, transparent 70%)',
          }
        : {}),
    }}>
      {/* Exit affordance for immersive mode (the toolbar — with its toggle — is
          hidden while immersive, so the way out lives here + Esc). */}
      {immersiveActive && (
        <Box sx={{ position: 'absolute', top: 12, right: 16, zIndex: 5 }}>
          <GameTooltip title="Exit immersive mode (Esc)">
            <IconButton
              size="small"
              onClick={() => chatFocus.exitImmersive()}
              aria-label="Exit immersive mode"
              sx={{
                bgcolor: 'background.paper',
                border: 1,
                borderColor: 'divider',
                '&:hover': { bgcolor: 'background.paper' },
              }}
            >
              <CloseFullscreenIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        </Box>
      )}

      {/* Compact Single-Row Toolbar — collapses out when the chat takes over. */}
      <AnimatePresence initial={false}>
      {!collapseToolbar && (
      <motion.div
        key="chat-toolbar"
        initial={{ height: 0, opacity: 0 }}
        animate={{ height: 'auto', opacity: 1 }}
        exit={{ height: 0, opacity: 0 }}
        transition={motionTransition}
        style={{ overflow: 'hidden', flexShrink: 0 }}
      >
      <Box sx={{
        display: 'flex',
        alignItems: 'center',
        gap: { xs: 0.5, sm: 1 },
        p: { xs: 1, sm: 1.5 },
        bgcolor: 'background.paper',
        borderRadius: 1,
        border: 1,
        borderColor: 'divider',
        flexWrap: { xs: 'wrap', md: 'nowrap' },
        overflow: 'hidden',
      }}>
        {/* Agent Selector */}
        <Box sx={{ minWidth: { xs: '100%', sm: 200, md: 250 }, maxWidth: { xs: '100%', md: 400 }, flex: { md: 1 } }}>
          <AgentSelector
            value={agentId}
            onChange={setAgentId}
            ecosystemId={currentEcosystemId}
            allowClear={false}
            primaryAgentId={primaryAgent?.id}
            excludeSlugs={[...NON_CHAT_AGENT_SLUGS]}
          />
        </Box>

        {/* Metadata Chips */}
        {selectedAgent && (
          <Box sx={{ 
            display: 'flex', 
            flexDirection: 'column',
            gap: 0.5,
            flex: 1,
            minWidth: 0,
          }}>
            {/* First row: System and Enabled pills */}
            <Box sx={{ 
              display: 'flex', 
              alignItems: 'center', 
              gap: 0.5,
              flexWrap: 'wrap'
            }}>
              <GameChip 
                label={selectedAgent.is_platform_agent ? 'Platform' : 'Custom'} 
                size="small" 
                variant="outlined"
                sx={{ fontSize: '0.75rem' }}
              />
              
              {primaryAgent?.id === selectedAgent.id && (
                <GameChip 
                  label="Primary" 
                  size="small" 
                  color="primary" 
                  variant="outlined"
                  sx={{ fontSize: '0.75rem' }}
                />
              )}
              
              <GameChip 
                label={selectedAgent.enabled ? 'Enabled' : 'Disabled'}
                size="small" 
                color={selectedAgent.enabled ? 'success' : 'default'}
                variant="outlined"
                sx={{ fontSize: '0.75rem' }}
              />

              {((selectedAgent as any).lifecycle_status || 'active') !== 'active' && (
                <GameChip
                  label={(() => {
                    const status = (selectedAgent as any).lifecycle_status || 'active'
                    const days = (selectedAgent as any).days_until_expiration as number | null | undefined
                    if (status === 'archived') return 'Archived'
                    if (status === 'archiving') return typeof days === 'number' ? `Archiving (${days}d)` : 'Archiving'
                    return String(status)
                  })()}
                  size="small"
                  color={((selectedAgent as any).lifecycle_status || 'active') === 'archived' ? 'warning' : 'info'}
                  variant="outlined"
                  sx={{ fontSize: '0.75rem' }}
                />
              )}
            </Box>
            
            {/* Second row: Provider/Model */}
            {selectedAgent.provider && selectedAgent.model && (
              <GameChip 
                label={`${selectedAgent.provider} · ${selectedAgent.model}`}
                size="small" 
                variant="outlined"
                sx={{ 
                  fontSize: '0.75rem',
                  alignSelf: 'flex-start'
                }}
              />
            )}
          </Box>
        )}

        {/* Chat Mode Selector */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <ChatModeSelector
            currentMode={chatMode}
            onModeChange={handleChatModeChange}
            avatarEnabled={selectedAgent?.avatar_enabled || false}
            live2dEnabled={false} // Hidden until Cubism 3/4 models available
            wireframeEnabled={wireframeEnabled}
            visualizerEnabled={visualizerEnabled}
            podcastEnabled={wireframeEnabled || visualizerEnabled} // Podcast works with any voice-capable avatar visual
            disabled={!effectiveAgentId}
            size="small"
            hideText={true}
          />
        </Box>

        {/* Actions */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, ml: 'auto' }}>
          {chatMode === 'text' && (
            <GameTooltip title="Immersive mode — center the conversation and clear the chrome">
              <IconButton
                size="small"
                onClick={() => chatFocus.enterImmersive()}
                disabled={!effectiveAgentId}
                aria-label="Enter immersive mode"
                sx={{ display: { xs: 'none', md: 'inline-flex' } }}
              >
                <CenterFocusStrongIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          )}
          <GameTooltip title={resolvedConversationId ? 'Move this conversation to sidebar chat' : 'Start chatting to enable sidebar move'}>
            <span>
              <IconButton
                size="small"
                onClick={handleMoveToSidebar}
                disabled={!effectiveAgentId || !resolvedConversationId}
                aria-label="Move to sidebar chat"
              >
                <ViewSidebarIcon fontSize="small" />
              </IconButton>
            </span>
          </GameTooltip>
          {selectedAgent && (
            (() => {
              const editUrl =
                buildResourceUrl('agent', (selectedAgent as any).slug || selectedAgent.id, ecosystem.slug, {
                  useSlug: !!(selectedAgent as any).slug,
                }) + '/edit'
              return (
                <>
                  <Button
                    component="a"
                    href={editUrl}
                    variant="outlined"
                    size="small"
                    startIcon={<EditIcon />}
                    sx={{
                      textTransform: 'none',
                      whiteSpace: 'nowrap',
                      display: { xs: 'none', sm: 'flex' },
                    }}
                  >
                    Edit
                  </Button>
                  <GameTooltip title="Edit Agent">
                    <IconButton
                      component="a"
                      href={editUrl}
                      size="small"
                      sx={{ display: { xs: 'flex', sm: 'none' } }}
                    >
                      <EditIcon fontSize="small" />
                    </IconButton>
                  </GameTooltip>
                </>
              )
            })()
          )}
        </Box>
      </Box>
      </motion.div>
      )}
      </AnimatePresence>

      {/* Messages area */}
      <Box sx={{ flex: 1, minHeight: 0, height: '100%' }}>
        {effectiveAgentId && gameChatAgent ? (
          <>
            {chatMode === 'text' && (
              renderGameChat('text')
            )}

            {chatMode === 'avatar' && (
              <AvatarChatLayout
                key={`agent-${effectiveAgentId}-avatar`}
                agentId={effectiveAgentId}
                ecosystemId={currentEcosystemId}
                audioElement={audioElement || undefined}
                chatMode="avatar"
              >
                {renderGameChat('avatar')}
              </AvatarChatLayout>
            )}

            {chatMode === 'wireframe' && (
              <AvatarChatLayout
                key={`agent-${effectiveAgentId}-wireframe`}
                agentId={effectiveAgentId}
                ecosystemId={currentEcosystemId}
                audioElement={audioElement || undefined}
                chatMode="wireframe"
              >
                {renderGameChat('wireframe')}
              </AvatarChatLayout>
            )}

            {chatMode === 'live2d' && (
              <AvatarChatLayout
                key={`agent-${effectiveAgentId}-live2d`}
                agentId={effectiveAgentId}
                ecosystemId={currentEcosystemId}
                audioElement={audioElement || undefined}
                chatMode="avatar"
                avatarType="live2d"
              >
                {renderGameChat('live2d')}
              </AvatarChatLayout>
            )}

            {chatMode === 'visualizer' && (
              <AvatarChatLayout
                key={`agent-${effectiveAgentId}-visualizer`}
                agentId={effectiveAgentId}
                ecosystemId={currentEcosystemId}
                audioElement={audioElement || undefined}
                chatMode="visualizer"
                avatarType="visualizer"
              >
                {renderGameChat('visualizer')}
              </AvatarChatLayout>
            )}

            {chatMode === 'podcast' && (
              <PodcastChatLayout
                key={`agent-${effectiveAgentId}-podcast`}
                agentId={effectiveAgentId}
                ecosystemId={currentEcosystemId}
                conversationId={resolvedConversationId || undefined}
                audioElement={audioElement || undefined}
                artifacts={contextualArtifacts}
                keywords={extractedKeywords}
                artifactsLoading={artifactsLoading}
                artifactsError={artifactsError}
                // Call the impl directly: fetchContextualArtifacts dedupes on
                // lastAnalyzedMessage, which made Refresh a no-op.
                onRefreshArtifacts={() => lastAnalyzedMessage && fetchContextualArtifactsImpl(lastAnalyzedMessage)}
                onClearArtifacts={clearContextualArtifacts}
                pinnedArtifactIds={pinnedArtifactIds}
                onTogglePin={handleTogglePin}
              >
                {renderGameChat('podcast')}
              </PodcastChatLayout>
            )}
          </>
        ) : agents.length > 0 ? (
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '100%', textAlign: 'center', p: 4 }}>
            <Typography variant="h5" gutterBottom>
              Welcome to Chat
            </Typography>
            <Typography variant="body1" color="text.secondary" sx={{ mb: 3 }}>
              Select an agent from the dropdown above to start a conversation.
            </Typography>
            <Typography variant="body2" color="text.secondary">
              You can also use the default model settings if no agent is selected.
            </Typography>
          </Box>
        ) : (
          <Typography variant="body1" color="error">
            No agents available. Please add an agent in settings.
          </Typography>
        )}
      </Box>

      {/* Hidden audio element for TTS */}
    </Box>
  )
}
