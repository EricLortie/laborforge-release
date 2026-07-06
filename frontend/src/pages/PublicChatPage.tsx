import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import CenterFocusStrongIcon from '@mui/icons-material/CenterFocusStrong'
import ChatIcon from '@mui/icons-material/Chat'
import CloseFullscreenIcon from '@mui/icons-material/CloseFullscreen'
import InfoIcon from '@mui/icons-material/Info'
import LoginIcon from '@mui/icons-material/Login'
import SignUpIcon from '@mui/icons-material/PersonAdd'
import AuditIcon from '@mui/icons-material/Policy'
import RefreshIcon from '@mui/icons-material/Refresh'
import SearchIcon from '@mui/icons-material/Search'
import AgentIcon from '@mui/icons-material/SmartToy'
import WarningIcon from '@mui/icons-material/Warning'
import {
  Box,
  Container,
  DialogActions,
  DialogContent,
  DialogContentText,
  DialogTitle,
  Divider,
  Grid,
  IconButton,
  InputAdornment,
  Skeleton,
  TextField,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { AnimatePresence, useReducedMotion } from 'framer-motion'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, createPublicConversation, getContextualArtifacts } from '../api'
import { useChatSessionHUD } from '../hooks/useChatSessionHUD'
import { useDebouncedCallback } from '../hooks/useDebouncedCallback'
import PodcastChatLayout from '../components/podcast/PodcastChatLayout'
import { accumulateArtifacts, clearUnpinned, reorderPinnedFirst } from '../utils/contextualArtifacts'
import type { Artifact } from '../types/artifacts'
import ChatModeSelector, { type ChatMode } from '../components/chat/ChatModeSelector'
import { ChatSessionHUD } from '../components/chat-session'
import { SafeAvatar } from '../components/common/SafeAvatar'
import { PublicErrorState } from '../components/common'
import { PublicAgentCard } from '../components/discovery/PublicAgentCard'
import {
  GameAlert,
  GameButton,
  GameCard,
  GameChip,
  GameDialog,
  GameLearnMoreLink,
  GameTextField,
  GameTooltip,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import { GameChatContainer, type AgentInfo } from '../components/game-chat'
import { GameErrorAlert } from '../components/game-chat/GameErrorAlert'
import { useChatFocus } from '../contexts/ChatFocusContext'
import { useSession } from '../components/SessionManager'
import { useGuestSession } from '../hooks/useGuestSession'
import { getAgentAvatar, resolveAvatarType } from '../services/avatarApi'
import { filterAndSortPublicAgents, type PublicAgentDirectoryTypeFilter } from '../utils/publicAgentDirectory'
import { decodePublicChatContext } from '../utils/publicChatEntrypoints'
import { navigateWithIntent } from '../utils/navigationLoading'
import { buildResourceUrl } from '../utils/resourceUrls'
import { ABOUT_PROJECT_URL } from '../constants/aboutProject'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta, generatePublicChatMeta } from '../utils/seo'
import type { ConversationAuditStatus } from '../types/chat'
import { useWebMCP } from '../webmcp'
/**
 * PublicChatPage
 * 
 * A public-facing chat interface that reuses the full internal chat components,
 * including voice chat, push-to-talk, wireframe avatars, and all other modalities.
 * 
 * Supports both guest and authenticated users with different rate limits.
 * 
 * Routes:
 * - /discover/agents/:agentSlug - Chat with a specific agent
 * - /discover/agents - Agent directory + chat entrypoint
 */

// Chat components

// Game-themed chat components

interface PublicAgent {
  id: number;
  slug: string;
  name: string;
  display_name?: string;
  public_description?: string;
  persona?: string;
  avatar_url?: string;
  chat_enabled: boolean;
  can_chat?: boolean;
  chat_unavailable_reason?: string;
  chat_degraded?: boolean;
  chat_degraded_reason?: string | null;
  chat_policy?: string;
  chat_rate_limits?: { per_hour?: number; per_day?: number };
  is_platform_agent?: boolean;
  provider?: string;
  model?: string;
  avatar_enabled?: boolean;
  job_stack?: Array<{
    job_install_id: number
    stack_order: number
    job_slug: string
    job_display_name: string
    job_version?: string | null
    scheduled_tasks_enabled_count?: number
    next_scheduled_run_at?: string | null
  }>
  scheduled_tasks_enabled_count?: number
  next_scheduled_run_at?: string | null
  ecosystem?: {
    id: number;
    slug: string;
    name: string;
  };
}

interface ConversationResponse {
  conversation_id: number;
  agent_id: number;
  agent_name: string;
  ecosystem_id: number;
  ws_url?: string;
}

interface PublicAgentsResponse {
  total: number;
  skip: number;
  limit: number;
  results: PublicAgent[];
}

/** Best-effort parse of POST /api/public/agents/:id/chat errors (503 JSON, 429, validation). */
function extractPublicChatInitError(err: unknown): { message: string; isRateLimit: boolean } {
  const ax = err as { message?: string; response?: { status?: number; data?: Record<string, unknown> } }
  const status = ax?.response?.status
  const data = ax?.response?.data
  let message = ""
  if (data && typeof data === "object") {
    const m = data.message
    if (typeof m === "string" && m.trim()) message = m.trim()
    const d = data.detail
    if (!message) {
      if (typeof d === "string" && d.trim()) message = d.trim()
      else if (Array.isArray(d) && d[0] && typeof (d[0] as { msg?: string }).msg === "string")
        message = String((d[0] as { msg: string }).msg).trim()
      else if (d && typeof d === "object" && typeof (d as { message?: string }).message === "string")
        message = (d as { message: string }).message.trim()
    }
  }
  if (!message && typeof ax?.message === "string" && ax.message.trim()) message = ax.message.trim()
  if (!message) message = "Failed to start chat"
  const isRateLimit =
    status === 429 || /rate limit|too many/i.test(message)
  return { message, isRateLimit }
}

export function PublicChatPage() {
  const { agentSlug, ecosystemSlug } = useParams<{ agentSlug: string; ecosystemSlug?: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const { isAuthenticated, user } = useSession();
  const { displayName: guestDisplayName, trackConversation, conversationCount, hasData } = useGuestSession();
  
  // State
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [showAuthPrompt, setShowAuthPrompt] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rateLimitWarning, setRateLimitWarning] = useState<string | null>(null);
  const [auditStatus, setAuditStatus] = useState<ConversationAuditStatus | null>(null);
  const [agentSearch, setAgentSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState<PublicAgentDirectoryTypeFilter>('all')
  const [onlyChatNow, setOnlyChatNow] = useState<boolean>(false)
  
  // Chat mode state (text, avatar, wireframe, podcast)
  const initialChatModeFromParams = ((): ChatMode => {
    const mode = (searchParams.get('mode') || '').trim().toLowerCase()
    // For consistency with authenticated chat, `mode=voice` maps to wireframe (voice-first).
    if (mode === 'voice') return 'wireframe'
    if (mode === 'wireframe') return 'wireframe'
    if (mode === 'avatar') return 'avatar'
    if (mode === 'podcast') return 'podcast'
    return 'text'
  })()
  const [chatMode, setChatMode] = useState<ChatMode>(initialChatModeFromParams);
  const [audioElement, setAudioElement] = useState<HTMLAudioElement | null>(null);
  const [forceVoiceEnabled, setForceVoiceEnabled] = useState<boolean>(false);

  // Dynamic focus / immersive chrome — mirrors the authenticated ChatPage so
  // public and authenticated chat behave the same. Mobile: composer focus drives
  // a transient reflow (dock slides away, toolbar collapses). Desktop: an explicit
  // immersive ("podcast / zen") toggle centers the conversation and clears chrome.
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const reduceMotion = useReducedMotion();
  const chatFocus = useChatFocus();
  const { isComposing, isImmersive } = chatFocus;
  const immersiveActive = isImmersive && !isMobile;

  const handleComposerFocusChange = useCallback(
    (focused: boolean) => {
      // Mobile-only transient reflow; on desktop the composer just glows.
      if (!isMobile) return;
      chatFocus.setComposing(focused);
    },
    [isMobile, chatFocus],
  );

  // Esc leaves immersive mode.
  useEffect(() => {
    if (!immersiveActive) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') chatFocus.exitImmersive();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [immersiveActive, chatFocus]);

  // Switching to a viewport where the active mode doesn't apply should settle
  // chrome back to rest rather than leave it half-reflowed.
  useEffect(() => {
    if (isMobile && isImmersive) chatFocus.exitImmersive();
    if (!isMobile && isComposing) chatFocus.setComposing(false);
  }, [isMobile, isImmersive, isComposing, chatFocus]);

  const { hud: sessionHud, isLoading: sessionHudLoading } = useChatSessionHUD({
    conversationId,
    usePublicEndpoint: true,
    enabled: !!conversationId,
  })

  // Get agent slug from URL params or search params
  const effectiveAgentSlug = agentSlug || searchParams.get('agent');
  const guestVisibilityParam = (searchParams.get('guest_visibility') || '').trim().toLowerCase();
  const guestVisibility = (guestVisibilityParam === 'public' || guestVisibilityParam === 'private')
    ? (guestVisibilityParam as 'public' | 'private')
    : undefined;
  const requestedVoiceSurface = (searchParams.get('voice_surface') || '').trim().toLowerCase();
  const voiceSurface = requestedVoiceSurface === 'sidebar-chat' ? 'sidebar-chat' : 'full-chat';

  // Optional, page-provided chat context (e.g., "Talk to author" on content pages)
  const encodedCtx = searchParams.get('ctx')
  const decodedCtx = decodePublicChatContext(encodedCtx)
  // Ecosystem slug from URL or from agent data (populated after fetch)
  const effectiveEcosystemSlug = ecosystemSlug || searchParams.get('ecosystem');

  // Agent selector list (only when no agent selected)
  const { data: publicAgentsResp, isLoading: loadingPublicAgents } = useQuery<PublicAgentsResponse>({
    queryKey: ['public-chat-agents', agentSearch],
    queryFn: async () => {
      const response = await api.get('/api/public/agents', {
        params: {
          limit: 60,
          skip: 0,
          sort_by: 'popular',
          chat_enabled: true,
          search: agentSearch || undefined,
        }
      });
      return response.data as PublicAgentsResponse;
    },
    enabled: !effectiveAgentSlug,
    staleTime: 30_000,
  });

  // Fetch agent information from public API
  const { data: agent, isLoading: agentLoading, error: agentError } = useQuery<PublicAgent>({
    queryKey: ['public-agent', effectiveAgentSlug],
    queryFn: async () => {
      const response = await api.get(`/api/public/agents/${effectiveAgentSlug}`);
      return response.data;
    },
    enabled: !!effectiveAgentSlug,
    retry: 1
  });
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(agentLoading);
  useWebMCP('agent-detail', { ecosystemSlug: agent?.ecosystem?.slug })

  // Check if agent has wireframe avatar configured
  const { data: agentAvatar } = useQuery({
    queryKey: ['public-agent-avatar', agent?.id, agent?.ecosystem?.id],
    queryFn: () => getAgentAvatar(agent!.id, agent!.ecosystem!.id),
    enabled: !!agent?.id && !!agent?.ecosystem?.id,
    staleTime: 300000,
    retry: false,
  });

  const agentAvatarType = resolveAvatarType(agentAvatar);
  const wireframeEnabled = agentAvatarType === 'wireframe';
  const visualizerEnabled = agentAvatarType === 'visualizer';

  // Contextual artifacts for podcast mode (mirrors ChatPage). The analyze
  // endpoint requires an authenticated user, so anonymous visitors get the
  // podcast layout with the column's empty state instead of live artifacts.
  // Artifacts accumulate across turns (conversation memory); pinned ones
  // survive Clear + the retention cap. See utils/contextualArtifacts.
  const [contextualArtifacts, setContextualArtifacts] = useState<Artifact[]>([]);
  const [pinnedArtifactIds, setPinnedArtifactIds] = useState<Set<string>>(new Set());
  const pinnedIdsRef = useRef(pinnedArtifactIds);
  useEffect(() => { pinnedIdsRef.current = pinnedArtifactIds; }, [pinnedArtifactIds]);
  const [extractedKeywords, setExtractedKeywords] = useState<string[]>([]);
  const [artifactsLoading, setArtifactsLoading] = useState<boolean>(false);
  const [artifactsError, setArtifactsError] = useState<string | null>(null);
  const [lastAnalyzedMessage, setLastAnalyzedMessage] = useState<string>('');

  const fetchContextualArtifactsImpl = useCallback(async (messageContent: string) => {
    if (!isAuthenticated || !agent?.ecosystem?.id || !messageContent) {
      return;
    }
    setArtifactsLoading(true);
    try {
      const response = await getContextualArtifacts({
        message_content: messageContent,
        max_artifacts: 5,
        min_relevance: 0.65,
        agent_id: agent?.id,
        conversation_id: conversationId || undefined,
      });
      if (response.success) {
        setContextualArtifacts(prev =>
          accumulateArtifacts<Artifact>(response.artifacts || [], prev, pinnedIdsRef.current)
        );
        setExtractedKeywords(response.keywords_extracted || []);
        setArtifactsError(null);
      }
    } catch (error: any) {
      console.error('Failed to fetch contextual artifacts:', error);
      const status = error?.response?.status;
      setArtifactsError(
        status === 503
          ? 'The platform is busy or the analysis provider is degraded.'
          : 'Analysis request failed.'
      );
    } finally {
      setArtifactsLoading(false);
    }
  }, [isAuthenticated, agent?.ecosystem?.id, agent?.id, conversationId]);

  const debouncedFetchArtifacts = useDebouncedCallback(fetchContextualArtifactsImpl, 500);

  const fetchContextualArtifacts = useCallback((messageContent: string) => {
    if (!messageContent || messageContent === lastAnalyzedMessage) {
      return;
    }
    setLastAnalyzedMessage(messageContent);
    debouncedFetchArtifacts(messageContent);
  }, [lastAnalyzedMessage, debouncedFetchArtifacts]);

  // Clear keeps pinned artifacts (the "Clear" action).
  const clearContextualArtifacts = useCallback(() => {
    setContextualArtifacts(prev => clearUnpinned(prev, pinnedIdsRef.current));
    setExtractedKeywords([]);
    setLastAnalyzedMessage('');
    setArtifactsError(null);
  }, []);

  const handleTogglePin = useCallback((artifactId: string) => {
    setPinnedArtifactIds(prev => {
      const next = new Set(prev);
      if (next.has(artifactId)) next.delete(artifactId);
      else next.add(artifactId);
      return next;
    });
  }, []);

  // Reorder pinned-first for immediate feedback when pins change.
  useEffect(() => {
    setContextualArtifacts(prev => reorderPinnedFirst(prev, pinnedArtifactIds));
  }, [pinnedArtifactIds]);

  const isAuditEnabled = Boolean(auditStatus?.enabled)
  const auditStateLabel = auditStatus?.status || 'active'

  const auditProfileUrl = useMemo(() => {
    if (!auditStatus?.enabled) return '/discover/agent/auditor'
    const auditorRef = auditStatus.resource_refs?.auditor
    const guardRef = auditStatus.resource_refs?.guard
    const slug = (auditorRef?.slug || guardRef?.slug) as string | undefined
    const eco = agent?.ecosystem?.slug
    if (eco && slug) {
      return buildResourceUrl('agent', slug, eco, { useSlug: true })
    }
    return (
      auditorRef?.urlPath ||
      auditorRef?.profile_url ||
      guardRef?.urlPath ||
      guardRef?.profile_url ||
      '/discover/agent/auditor'
    )
  }, [auditStatus, agent?.ecosystem?.slug])

  const auditTooltip = useMemo(() => {
    if (!auditStatus?.enabled) return ''
    const label = auditStatus.status || 'active'
    if (auditStatus.restriction?.active) {
      return `This conversation is being audited (${label}) — ${auditStatus.restriction?.reason || 'paused for review'}. Click to view the auditor.`
    }
    return `This conversation is being audited (${label}). Click to view the auditor.`
  }, [auditStatus])

  // Handle audio element changes from VoiceInline
  const handleAudioElementChange = useCallback((element: HTMLAudioElement | null) => {
    setAudioElement(element);
  }, []);

  // When wireframe or visualizer mode is selected, force voice to be enabled
  useEffect(() => {
    if (chatMode === 'wireframe' || chatMode === 'visualizer') {
      setForceVoiceEnabled(true);
    } else {
      setForceVoiceEnabled(false);
    }
  }, [chatMode]);

  // Handle chat mode changes - wireframe, visualizer, and podcast are voice-first
  const handleChatModeChange = useCallback((mode: ChatMode) => {
    if (mode === 'wireframe' || mode === 'visualizer' || mode === 'podcast') {
      setChatMode(mode);
      setForceVoiceEnabled(true);
    } else {
      setChatMode(mode);
      setForceVoiceEnabled(false);
    }
  }, []);

  const pageMeta = useMemo(() => {
    if (agent) {
      return generatePublicChatMeta({
        name: agent.name,
        slug: agent.slug,
        public_description: agent.public_description,
        persona: agent.persona,
        avatar_url: agent.avatar_url,
      })
    }
    return generateDiscoverHubMeta({ path: '/discover/agents' })
  }, [agent])
  usePublicPageSeo(pageMeta)

  // Initialize conversation when agent is loaded
  const initConversation = useMutation({
    mutationFn: async (agentId: number) => {
      const response = await createPublicConversation(agentId, {
        source: decodedCtx?.source || 'public_chat_page',
        // If context provides the origin URL, prefer that (it’s what we want the agent to see).
        source_url: decodedCtx?.source_url || window.location.pathname,
        source_component: decodedCtx?.source_component || 'PublicChatPage',
        source_description: decodedCtx?.source_description,
        origin: decodedCtx?.origin || 'user_initiated',
        modality: 'text',
        surface: 'public_chat_page',
        audience: 'public',
        transport: 'http+sse',
        guest_visibility: guestVisibility,
        extra: {
          ...(decodedCtx?.extra || {}),
          // Always include where the chat actually started (this page)
          chat_entry_url: window.location.pathname + window.location.search,
          ui_surface: 'public_chat',
        },
      })
      return response.data as ConversationResponse;
    },
    onSuccess: async (data) => {
      setConversationId(data.conversation_id);
      // Track conversation for guest session (for account linking on signup)
      if (!isAuthenticated) {
        try {
          await trackConversation(data.conversation_id);
        } catch (e) {
          // Silent fail - tracking is optional
        }
      }
    },
    onError: (err: unknown) => {
      const { message, isRateLimit } = extractPublicChatInitError(err)
      if (isRateLimit) {
        setRateLimitWarning(
          "You have reached your chat limit. Please try again later or sign in for higher limits."
        )
      } else {
        setError(message)
      }
    }
  });

  // Auto-initialize conversation when agent is loaded and chat is allowed
  useEffect(() => {
    if (agent && (agent.chat_enabled || agent.can_chat) && !conversationId && !initConversation.isPending) {
      initConversation.mutate(agent.id);
    }
  }, [agent, conversationId, initConversation.isPending]);

  // Support a simple URL-triggered reset for the public chat submenu ("New chat")
  useEffect(() => {
    const wantsNew = searchParams.get('new_chat') === '1'
    if (!wantsNew) return
    if (!agent || !agent.id) return
    if (initConversation.isPending) return

    setConversationId(null)
    setError(null)
    setRateLimitWarning(null)
    initConversation.mutate(agent.id)

    // Remove the flag (replace history)
    setSearchParams((prev) => {
      const p = new URLSearchParams(prev)
      p.delete('new_chat')
      return p
    }, { replace: true })
  }, [searchParams, agent?.id])

  useEffect(() => {
    setAuditStatus(null)
  }, [conversationId])

  // Start fresh conversation
  const handleNewChat = () => {
    setConversationId(null);
    setError(null);
    setRateLimitWarning(null);
    if (agent) {
      initConversation.mutate(agent.id);
    }
  };

  // Navigate back
  const handleBack = () => {
    if (agent?.ecosystem) {
      navigateWithIntent(navigate, `/discover/ecosystem/${agent.ecosystem.slug}`);
    } else {
      navigateWithIntent(navigate, '/discover');
    }
  };

  // No agent selected
  if (!effectiveAgentSlug) {
    const agentsRaw = (publicAgentsResp?.results || []) as any[];
    const agents = filterAndSortPublicAgents(agentsRaw as any, {
      search: agentSearch,
      type: typeFilter,
      onlyChatNow,
    }) as any[];

    return (
      <Container maxWidth="xl" sx={{ py: 3 }}>
        <Grid container spacing={2} sx={{ mb: 2 }}>
          {/* Header */}
          <Grid item xs={12} md={6}>
            <GameCard
              variant="default"
              size="md"
              component={motion.div}
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.3 }}
              sx={{ p: 2, height: '100%' }}
              data-agent-section="header"
            >
              <Typography
                variant="h4"
                sx={{
                  fontWeight: 800,
                  lineHeight: 1.15,
                  fontFamily: 'var(--game-font-heading)',
                  color: 'var(--game-text-primary)',
                  textShadow: '0 0 20px var(--game-primary-glow)',
                  mb: 1,
                }}
              >
                Agents
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)' }}>
                Meet the agents. Each has a role, a personality, and work to do.
              </Typography>
            </GameCard>
          </Grid>

          {/* Controls (right half) */}
          <Grid item xs={12} md={6}>
            <GameCard
              variant="default"
              size="md"
              component={motion.div}
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.3, delay: 0.1 }}
              sx={{ p: 2 }}
              data-agent-section="controls"
            >
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 1, alignItems: 'center' }}>
                {/* Agent type filters */}
                <GameChip
                  label="All"
                  size="small"
                  onClick={() => setTypeFilter('all')}
                  sx={{
                    bgcolor: typeFilter === 'all' ? 'var(--game-primary)' : 'transparent',
                    color: typeFilter === 'all' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                    fontWeight: 600,
                    '&:hover': { bgcolor: typeFilter === 'all' ? 'var(--game-primary)' : 'rgba(0, 240, 255, 0.1)' },
                  }}
                />
                <GameChip
                  label="Platform"
                  size="small"
                  onClick={() => setTypeFilter('system')}
                  sx={{
                    bgcolor: typeFilter === 'system' ? 'var(--game-primary)' : 'transparent',
                    color: typeFilter === 'system' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                    fontWeight: 600,
                    '&:hover': { bgcolor: typeFilter === 'system' ? 'var(--game-primary)' : 'rgba(0, 240, 255, 0.1)' },
                  }}
                />
                <GameChip
                  label="Non-system"
                  size="small"
                  onClick={() => setTypeFilter('non_system')}
                  sx={{
                    bgcolor: typeFilter === 'non_system' ? 'var(--game-primary)' : 'transparent',
                    color: typeFilter === 'non_system' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                    fontWeight: 600,
                    '&:hover': { bgcolor: typeFilter === 'non_system' ? 'var(--game-primary)' : 'rgba(0, 240, 255, 0.1)' },
                  }}
                />
                {/* Separator between type filters and availability filter */}
                <Divider orientation="vertical" flexItem sx={{ mx: 0.5, borderColor: 'var(--game-border-subtle)' }} />
                {/* Availability filter - distinct from type filters */}
                <GameChip
                  label="Available now"
                  size="small"
                  variant={onlyChatNow ? 'filled' : 'outlined'}
                  onClick={() => setOnlyChatNow((v) => !v)}
                  icon={<ChatIcon sx={{ fontSize: 14 }} />}
                  sx={{
                    bgcolor: onlyChatNow ? 'var(--game-success)' : 'transparent',
                    color: onlyChatNow ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                    borderColor: 'var(--game-border-medium)',
                    fontWeight: 600,
                    '& .MuiChip-icon': { color: onlyChatNow ? 'var(--game-surface-dark)' : 'var(--game-success)' },
                    '&:hover': { bgcolor: onlyChatNow ? 'var(--game-success)' : 'rgba(0, 240, 255, 0.1)' },
                  }}
                />
              </Box>
              <GameTextField
                fullWidth
                gameVariant="search"
                placeholder="Search agents..."
                value={agentSearch}
                onChange={(e) => setAgentSearch(e.target.value)}
              />
            </GameCard>
          </Grid>
        </Grid>

        {loadingPublicAgents ? (
          <Box sx={{ py: 4 }}>
            <Skeleton variant="rectangular" height={120} sx={{ mb: 2, borderRadius: 2 }} />
            <Skeleton variant="rectangular" height={120} sx={{ mb: 2, borderRadius: 2 }} />
            <Skeleton variant="rectangular" height={120} sx={{ borderRadius: 2 }} />
          </Box>
        ) : agents.length === 0 ? (
          <GameAlert severity="info" sx={{ mb: 2 }}>
            No public chat-enabled agents found. This usually means agents are not marked as listed/public (Agent.listed + Agent.access_level) or chat is disabled (Agent.chat_policy).
          </GameAlert>
        ) : (
          <Grid container spacing={2}>
            {agents.map((a) => (
              <Grid item xs={12} md={6} lg={4} key={a.id}>
                <PublicAgentCard
                  agent={a as any}
                  ecosystemSlug={a.ecosystem?.slug || 'unknown'}
                  ecosystemCanInteract={true}
                  isAuthenticated={isAuthenticated}
                  onChatClick={(agentSlug) => navigateWithIntent(navigate, `/discover/agents/${agentSlug}`)}
                  showEcosystem={true}
                />
              </Grid>
            ))}
          </Grid>
        )}
      </Container>
    );
  }

  // Loading state
  if (agentLoading) {
    return (
      <Container maxWidth="xl" sx={{ py: 2 }}>
        <Skeleton variant="rectangular" height={80} sx={{ mb: 2, borderRadius: 2 }} />
        <Skeleton variant="rectangular" height={500} sx={{ borderRadius: 2 }} />
      </Container>
    );
  }

  // Error state — initial agent load only (chat/runtime errors keep GameErrorAlert below)
  if (agentError || !agent) {
    return (
      <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
        <PublicErrorState
          error={agentError}
          resourceLabel="agent"
          actions={[
            {
              key: 'discover',
              label: 'Back to Discover',
              onClick: () => navigateWithIntent(navigate, '/discover'),
              startIcon: <BackIcon />,
              variant: 'contained',
            },
          ]}
        />
      </Container>
    );
  }

  // Agent doesn't support chat
  if (!agent.chat_enabled && !agent.can_chat) {
    return (
      <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
        <GameButton
          variant="ghost"
          size="sm"
          startIcon={<BackIcon />}
          onClick={handleBack}
          agentId="back"
          agentAction="navigate"
          sx={{ mb: 2 }}
        >
          Back
        </GameButton>
        {(() => {
          // A first-time visitor hitting a depleted per-IP rate bucket on an
          // otherwise-healthy agent sees "Chat Not Available — You've reached
          // the chat limit", while the agent profile they came from shows
          // Healthy / Listed / Rate limited 20/hr · 200/day at the same
          // time. The two states are reconcilable (chat_policy is the policy;
          // the depletion is just this session's bucket) but the bare
          // "Chat Not Available" framing reads as agent-is-broken. Detect
          // the rate-limit shape of the server-supplied reason and surface a
          // richer paragraph that names what's actually depleted. F1 in the
          // 2026-06-03 chat-frontend friction audit.
          const rawReason = agent.chat_unavailable_reason || ''
          const reasonText = rawReason.toLowerCase()
          const isRateLimitShape = /(rate.?limit|chat limit|too many|too frequent|quota|please try again later)/i.test(reasonText)
          // The backbone-down hard-pause arrives as raw telemetry, e.g. "Chat is
          // paused (system): Critical: Average health score of configured LLM
          // providers (0-1)". That's the basement-budget reality, not a crash —
          // swap it for humane copy and point at the explainer rather than
          // leaking health-score internals to a first-time visitor.
          const isSystemPauseShape =
            !isRateLimitShape &&
            /(paused|health score|provider|degrad|backbone|\bllm\b|model (is )?unavailable|credit)/i.test(reasonText)
          const isDepleted = Boolean((agent as { rate_limit_depleted?: boolean }).rate_limit_depleted ?? agent.rate_limited)
          const resetsAt = (agent as { rate_limit_resets_at?: string }).rate_limit_resets_at
          const resetLine = resetsAt
            ? ` Resets around ${new Date(resetsAt).toLocaleTimeString()}.`
            : ''
          const title = isRateLimitShape
            ? 'Chat is rate-limited right now'
            : isSystemPauseShape
              ? 'Chat is resting right now'
              : 'Chat Not Available'
          const body = isRateLimitShape
            ? isDepleted
              ? `Your session's request bucket for ${agent.name} is full (${agent.chat_rate_limits?.per_hour ?? 'hourly'} policy). The agent is otherwise healthy — this is a per-visitor limit, not a platform outage.${resetLine}`
              : `${agent.name} uses rate-limited public chat (${agent.chat_rate_limits?.per_hour ?? 'hourly'}/hr).${resetLine}`
            : isSystemPauseShape
              ? `${agent.name}'s chat is paused while the platform's shared AI backbone is offline. LaborForge is a self-funded art project on a basement budget — when model credits run low, agents rest instead of failing silently. Chat returns when the backbone does.`
              : (rawReason || `${agent.name} doesn't have public chat enabled at this time.`)
          return (
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <WarningIcon sx={{ fontSize: 64, color: 'var(--game-warning)', mb: 2 }} />
          <Typography
            variant="h5"
            gutterBottom
            sx={{
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
            }}
          >
            {title}
          </Typography>
          <Typography variant="body1" paragraph sx={{ color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)' }}>
            {body}
          </Typography>
          {isSystemPauseShape && (
            <Box sx={{ mb: 2 }}>
              <GameLearnMoreLink to={ABOUT_PROJECT_URL} size="md" agentAction="about-project">
                Learn more
              </GameLearnMoreLink>
            </Box>
          )}
          <GameButton
            variant="secondary"
            onClick={() => navigateWithIntent(navigate, `/discover/agent/${agent.slug}`)}
            agentId="view-agent-details"
            agentAction="navigate"
          >
            View Agent Details
          </GameButton>
        </GameCard>
          )
        })()}
      </Container>
    );
  }

  return (
    <Box sx={{
      display: 'flex',
      flexDirection: 'column',
      // PublicLayout's `main` is a fixed-height scroll container. This page is a "chat app"
      // surface and should fill that height so GameChatContainer's internal scroll works reliably.
      height: '100%',
      minHeight: 0,
      p: { xs: 1, sm: 2 },
      gap: { xs: 0.5, sm: 1 },
      // Note: PublicLayout already adds bottom padding for mobile nav, don't duplicate it here
      overflow: 'hidden',
      position: 'relative',
      transition: 'background 0.28s ease',
      // Immersive: a soft vignette frames the centered conversation column.
      ...(immersiveActive
        ? {
            background:
              'radial-gradient(ellipse at 50% 0%, color-mix(in srgb, var(--game-surface-medium) 40%, transparent) 0%, transparent 70%)',
          }
        : {}),
    }}>
      {/* Immersive exit affordance — the toolbar (with its toggle) is hidden while
          immersive, so the way out lives here + Esc. */}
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

      {/* Single compact toolbar + slim status strip (avoids tall stacked cards on mobile).
          Collapses out when the chat takes over: mobile composing or desktop immersive. */}
      <AnimatePresence initial={false}>
      {!((isMobile && isComposing) || immersiveActive) && (
      <motion.div
        key="public-chat-toolbar"
        initial={{ height: 0, opacity: 0 }}
        animate={{ height: 'auto', opacity: 1 }}
        exit={{ height: 0, opacity: 0 }}
        transition={reduceMotion ? { duration: 0 } : { duration: 0.28, ease: 'easeInOut' as const }}
        style={{ overflow: 'hidden', flexShrink: 0 }}
      >
      <GameCard
        variant="default"
        size="sm"
        sx={{
          display: 'flex',
          flexDirection: 'column',
          flexShrink: 0,
          gap: (error || rateLimitWarning || agent?.chat_degraded) ? 0.75 : 0,
          p: { xs: 0.75, sm: 1 },
        }}
        data-agent-section="chat-header"
      >
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: { xs: 0.5, sm: 1 },
            flexWrap: 'nowrap',
            minHeight: 40,
          }}
        >
          <GameTooltip title="Back">
            <IconButton onClick={handleBack} size="small" sx={{ color: 'var(--game-primary)', flexShrink: 0 }}>
              <BackIcon fontSize="small" />
            </IconButton>
          </GameTooltip>

          <SafeAvatar
            src={agent.avatar_url}
            alt={agent.name}
            variant_size="thumb"
            sx={{
              width: { xs: 34, sm: 38 },
              height: { xs: 34, sm: 38 },
              flexShrink: 0,
              bgcolor: 'var(--game-primary)',
              border: '2px solid var(--game-primary-dim)',
              boxShadow: '0 0 8px var(--game-primary-glow)',
            }}
          >
            <AgentIcon sx={{ fontSize: '1.1rem' }} />
          </SafeAvatar>

          <Box sx={{ minWidth: 0, flex: 1, alignSelf: 'stretch', display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
            <Typography
              variant="subtitle2"
              sx={{
                fontWeight: 600,
                lineHeight: 1.15,
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
              }}
              noWrap
            >
              {agent.display_name || agent.name}
            </Typography>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, minWidth: 0 }}>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }} noWrap>
                {agent.ecosystem?.name || 'Public Agent'}
              </Typography>
              {agent.is_platform_agent && (
                <GameChip
                  label="Platform"
                  size="small"
                  variant="outlined"
                  sx={{
                    height: 16,
                    fontSize: '0.6rem',
                    borderColor: 'var(--game-border-medium)',
                    color: 'var(--game-text-secondary)',
                    flexShrink: 0,
                  }}
                />
              )}
            </Box>
          </Box>

          {/* Divider: agent identity (left) | session controls (right) */}
          <Box sx={{ width: '1px', alignSelf: 'stretch', my: 0.25, bgcolor: 'var(--game-border-subtle)', flexShrink: 0 }} />

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.25, flexShrink: 0 }}>
            <ChatModeSelector
              currentMode={chatMode}
              onModeChange={handleChatModeChange}
              avatarEnabled={agent.avatar_enabled || false}
              wireframeEnabled={wireframeEnabled}
              visualizerEnabled={visualizerEnabled}
              podcastEnabled={wireframeEnabled || visualizerEnabled}
              disabled={!agent.id || !conversationId}
              size="small"
              hideText={true}
            />
          </Box>

          {chatMode === 'text' && (
            <GameTooltip title="Immersive mode — center the conversation and clear the chrome">
              <IconButton
                size="small"
                onClick={() => chatFocus.enterImmersive()}
                disabled={!agent.id || !conversationId}
                aria-label="Enter immersive mode"
                sx={{ color: 'var(--game-primary)', display: { xs: 'none', md: 'inline-flex' }, flexShrink: 0 }}
              >
                <CenterFocusStrongIcon fontSize="small" />
              </IconButton>
            </GameTooltip>
          )}

          <GameTooltip title="New conversation">
            <IconButton onClick={handleNewChat} size="small" sx={{ color: 'var(--game-primary)', flexShrink: 0 }}>
              <RefreshIcon fontSize="small" />
            </IconButton>
          </GameTooltip>

          {!isAuthenticated && conversationId && (
            <ChatSessionHUD
              hud={sessionHud}
              isLoading={sessionHudLoading}
              variant="compact"
            />
          )}

          {!isAuthenticated && !conversationId && (
            <GameTooltip
              title={
                <Box component="span" sx={{ display: 'block', maxWidth: 260 }}>
                  Chatting as {guestDisplayName}. Limit {agent.chat_rate_limits?.per_hour || 10} messages per hour.
                  {hasData && conversationCount > 0 && (
                    <> {conversationCount} conversation{conversationCount !== 1 ? 's' : ''} in this guest session.</>
                  )}
                </Box>
              }
            >
              <GameChip
                size="small"
                icon={<InfoIcon sx={{ fontSize: '14px !important' }} />}
                label={`${agent.chat_rate_limits?.per_hour || 10}/hr`}
                sx={{
                  height: 24,
                  maxWidth: { xs: 72, sm: 88 },
                  flexShrink: 0,
                  bgcolor: 'rgba(0, 240, 255, 0.08)',
                  border: '1px solid var(--game-border-subtle)',
                  '& .MuiChip-label': { px: 0.5, fontSize: '0.7rem' },
                }}
              />
            </GameTooltip>
          )}
          {isAuditEnabled && (
            <GameTooltip title={auditTooltip}>
              <GameChip
                size="small"
                icon={<AuditIcon sx={{ fontSize: '14px !important', color: 'var(--game-primary)' }} />}
                label={auditStateLabel}
                onClick={() => window.open(auditProfileUrl, '_blank', 'noopener,noreferrer')}
                sx={{
                  height: 24,
                  maxWidth: { xs: 88, sm: 120 },
                  flexShrink: 0,
                  cursor: 'pointer',
                  bgcolor: 'rgba(0, 240, 255, 0.08)',
                  border: '1px solid var(--game-primary-dim)',
                  '& .MuiChip-label': { px: 0.5, fontSize: '0.7rem', textTransform: 'capitalize' },
                }}
              />
            </GameTooltip>
          )}

          {!isAuthenticated && (
            <>
              <GameButton
                variant="secondary"
                size="sm"
                startIcon={<LoginIcon sx={{ fontSize: 18 }} />}
                onClick={() => setShowAuthPrompt(true)}
                agentId="sign-in-header"
                agentAction="login"
                sx={{ display: { xs: 'none', sm: 'inline-flex' }, flexShrink: 0, py: 0.5, minHeight: 32 }}
              >
                Sign In
              </GameButton>
              <GameTooltip title="Sign in">
                <IconButton
                  onClick={() => setShowAuthPrompt(true)}
                  size="small"
                  sx={{ color: 'var(--game-primary)', display: { xs: 'inline-flex', sm: 'none' }, flexShrink: 0 }}
                  aria-label="Sign in"
                >
                  <LoginIcon fontSize="small" />
                </IconButton>
              </GameTooltip>
            </>
          )}
        </Box>

        {/* One banner at a time, by priority: a hard error (most urgent) →
            rate-limit (blocks sending) → degraded backbone (informational).
            Avoids the old stack of competing bars eating the viewport. */}
        {error ? (
          <GameErrorAlert
            error={error}
            isAuthenticated={isAuthenticated}
            variant="inline"
            onDismiss={() => setError(null)}
            showTechnicalDetails={isAuthenticated}
          />
        ) : rateLimitWarning ? (
          <GameAlert
            severity="warning"
            onClose={() => setRateLimitWarning(null)}
            sx={{ py: 0.25, alignItems: 'center' }}
          >
            <Box sx={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 0.5, width: '100%' }}>
              <Typography variant="caption" sx={{ flex: 1, minWidth: 0 }}>
                {rateLimitWarning}
              </Typography>
              {!isAuthenticated && (
                <GameButton variant="ghost" size="sm" onClick={() => setShowAuthPrompt(true)} sx={{ flexShrink: 0 }}>
                  Sign in
                </GameButton>
              )}
            </Box>
          </GameAlert>
        ) : agent?.chat_degraded ? (
          <GameAlert severity="warning" sx={{ py: 0.25, alignItems: 'center' }}>
            <Typography variant="caption">
              {agent.chat_degraded_reason ||
                'The AI backend is temporarily unavailable — replies may fail or be delayed.'}
              {' '}
              <GameLearnMoreLink to={ABOUT_PROJECT_URL} agentAction="about-project">
                Learn more
              </GameLearnMoreLink>
            </Typography>
          </GameAlert>
        ) : null}
      </GameCard>
      </motion.div>
      )}
      </AnimatePresence>

      {/* Chat Area - Unified GameChatContainer for all modes */}
      <Box sx={{
        flex: 1,
        minHeight: 0,
        // flex:1 + minHeight:0 gives definite height from flex parent; no need for height:100%
        // Game-themed container styling
        bgcolor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.5))',
        borderRadius: { xs: 1, sm: 2 },
        border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
        overflow: 'hidden',
      }}>
        {conversationId && agent.id ? (() => {
          const publicGameChat = (
          <GameChatContainer
            key={`public-agent-${agent.id}-${chatMode}-${conversationId}`}
            agentId={agent.id}
            agent={{
              id: agent.id,
              slug: agent.slug,
              name: agent.name,
              display_name: agent.display_name,
              avatar_url: agent.avatar_url,
              // Same fix as PR #504 — the chat header's `<AgentAvatar>`
              // needs `avatar_config.colors.scheme` to pick the
              // per-tenant boring-avatars palette. Without this, the
              // chat avatar collapses to the cyberpunk default no
              // matter which ecosystem the agent belongs to.
              avatar_config: (agent as any).avatar_config,
              public_description: agent.public_description,
              is_platform_agent: agent.is_platform_agent,
              job_stack: agent.job_stack?.map(j => ({
                job_slug: j.job_slug,
                job_display_name: j.job_display_name,
              })),
              ecosystem: agent.ecosystem ? {
                slug: agent.ecosystem.slug,
                name: agent.ecosystem.name,
              } : undefined,
            }}
            ecosystemId={agent.ecosystem?.id}
            usePublicEndpoint={true}
            userDisplayName={isAuthenticated ? (user?.first_name || user?.username || 'You') : guestDisplayName}
            initialConversationId={conversationId || undefined}
            onConversationIdChange={(id) => {
              if (id) setConversationId(id);
            }}
            showHeader={false}
            height="100%"
            typingIndicatorStyle="scanner"
            // Controlled display mode - syncs with header ChatModeSelector
            // Map chatMode (text/avatar/wireframe/visualizer/podcast) to displayMode
            // (text/avatar). Podcast keeps the text transcript in the center column;
            // presentationMode below tells the container to use podcast voice layout.
            displayMode={chatMode === 'text' || chatMode === 'podcast' ? 'text' : 'avatar'}
            presentationMode={chatMode === 'podcast' ? 'podcast' : undefined}
            onMessageForAnalysis={
              chatMode === 'podcast' && isAuthenticated
                ? (content) => fetchContextualArtifacts(content)
                : undefined
            }
            onDisplayModeChange={(mode) => {
              // Map displayMode back to chatMode
              // When switching to 'text', use text mode
              // When switching to 'avatar', preserve current avatar type or default to wireframe
              if (mode === 'text') {
                handleChatModeChange('text');
              } else {
                // If already in an avatar mode, keep it; otherwise default to wireframe
                if (chatMode === 'text') {
                  handleChatModeChange(wireframeEnabled ? 'wireframe' : visualizerEnabled ? 'visualizer' : 'avatar');
                }
              }
            }}
            avatarType={
              chatMode === 'wireframe' ? 'wireframe' :
              chatMode === 'visualizer' ? 'visualizer' :
              chatMode === 'avatar' ? 'auto' :
              'auto'
            }
            avatarModeAvailable={wireframeEnabled || visualizerEnabled || agent.avatar_enabled}
            voiceMode="auto"
            onAudioElement={handleAudioElementChange}
            // Curator panel carries contextual artifacts in standard modes;
            // podcast mode replaces it with the ContextualArtifactsColumn.
            showCuratorPanel={chatMode !== 'podcast'}
            voiceSurface={voiceSurface}
            ecosystemSlug={agent.ecosystem?.slug}
            hideInlineAuditBanner
            onAuditStatusChange={setAuditStatus}
            onComposerFocusChange={handleComposerFocusChange}
            immersive={immersiveActive && chatMode === 'text'}
          />
          );

          if (chatMode === 'podcast' && agent.ecosystem?.id) {
            return (
              <PodcastChatLayout
                key={`public-agent-${agent.id}-podcast-layout`}
                agentId={agent.id}
                ecosystemId={agent.ecosystem.id}
                conversationId={conversationId || undefined}
                audioElement={audioElement || undefined}
                artifacts={contextualArtifacts}
                keywords={extractedKeywords}
                artifactsLoading={artifactsLoading}
                artifactsError={artifactsError}
                onRefreshArtifacts={() => lastAnalyzedMessage && fetchContextualArtifactsImpl(lastAnalyzedMessage)}
                onClearArtifacts={clearContextualArtifacts}
                pinnedArtifactIds={pinnedArtifactIds}
                onTogglePin={handleTogglePin}
              >
                {publicGameChat}
              </PodcastChatLayout>
            );
          }
          return publicGameChat;
        })() : initConversation.isPending ? (
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '100%', gap: 2 }}>
            <Skeleton
              variant="circular"
              width={64}
              height={64}
              sx={{ bgcolor: 'var(--game-surface-medium)' }}
            />
            <Typography
              variant="body1"
              sx={{
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-body)',
              }}
            >
              Starting conversation with {agent.name}...
            </Typography>
          </Box>
        ) : (
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', height: '100%', textAlign: 'center', p: 4 }}>
            <ChatIcon sx={{ fontSize: 48, color: 'var(--game-primary-dim)', mb: 2 }} />
            <Typography
              variant="body1"
              sx={{
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-body)',
              }}
            >
              Ready to start a conversation with {agent.name}
            </Typography>
            <GameButton
              variant="primary"
              onClick={() => initConversation.mutate(agent.id)}
              agentId="start-chat"
              agentAction="start-conversation"
              sx={{ mt: 2 }}
              disabled={initConversation.isPending}
            >
              Start Chat
            </GameButton>
          </Box>
        )}
      </Box>

      {/* Auth prompt dialog */}
      <GameDialog compat
        open={showAuthPrompt}
        onClose={() => setShowAuthPrompt(false)}
        maxWidth="sm"
        fullWidth
        PaperProps={{
          sx: {
            bgcolor: 'var(--game-surface-dark)',
            border: '1px solid var(--game-border-medium)',
            boxShadow: '0 0 30px var(--game-primary-glow)',
          },
        }}
      >
        <DialogTitle
          sx={{
            fontFamily: 'var(--game-font-heading)',
            color: 'var(--game-text-primary)',
            fontWeight: 700,
          }}
        >
          Sign In
        </DialogTitle>
        <DialogContent>
          <DialogContentText
            sx={{
              mb: 2,
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
            }}
          >
            Sign in to unlock:
          </DialogContentText>
          <Box
            component="ul"
            sx={{
              pl: 2,
              m: 0,
              '& li': {
                color: 'var(--game-text-secondary)',
                mb: 0.5,
                '&::marker': { color: 'var(--game-primary)' },
              },
            }}
          >
            <li>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Higher message limits (50+ per hour)</Typography>
            </li>
            <li>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Save and resume conversations</Typography>
            </li>
            <li>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Voice chat and push-to-talk features</Typography>
            </li>
            <li>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Access to more agents and ecosystems</Typography>
            </li>
            <li>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Conversation history</Typography>
            </li>
          </Box>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2, gap: 1 }}>
          <GameButton
            variant="ghost"
            onClick={() => setShowAuthPrompt(false)}
            agentId="continue-as-guest"
            agentAction="dismiss"
          >
            Continue as {guestDisplayName}
          </GameButton>
          <GameButton
            variant="primary"
            startIcon={<LoginIcon />}
            onClick={() => navigateWithIntent(navigate, '/login', { state: { returnTo: window.location.pathname } })}
            agentId="dialog-sign-in"
            agentAction="login"
          >
            Sign In
          </GameButton>
        </DialogActions>
      </GameDialog>
    </Box>
  );
}

export default PublicChatPage;
