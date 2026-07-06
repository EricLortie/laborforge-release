import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import BugReportIcon from '@mui/icons-material/BugReport'
import BuildIcon from '@mui/icons-material/Build'
import ChatIcon from '@mui/icons-material/Chat'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import DownloadIcon from '@mui/icons-material/Download'
import MessageIcon from '@mui/icons-material/Message'
import PauseIcon from '@mui/icons-material/Pause'
import PersonIcon from '@mui/icons-material/Person'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import PsychologyIcon from '@mui/icons-material/Psychology'
import ScheduleIcon from '@mui/icons-material/Schedule'
import SmsIcon from '@mui/icons-material/Sms'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  LinearProgress,
  MenuItem,
  Paper,
  Select,
  Snackbar,
  Stack,
  Typography
} from '@mui/material'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  ActivityControlEffectiveResponse,
  ConversationDetailResponse,
  ConversationShareRequest,
  Message,
  api,
  checkCanContinueConversation,
  cloneConversation,
  createConversationShare,
  getActivityControlEffective,
  getConversationDetails,
  getConversationMessagesWindow,
  revokeConversationShare,
  setConversationExecutionPause
} from '../api'
import { ArtifactRenderer } from '../components/artifacts/ArtifactRenderer'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { AgentDiscoveryToolCard as ADPToolCard } from '../components/chat/AgentDiscoveryToolCard'
import MarkdownRenderer from '../components/chat/MarkdownRenderer'
import { DiscoveryPageHeader } from '../components/common'
import { GameButton, GameChip, GameDialog, GameTextField, GameTooltip } from '../components/game'
import { useEcosystem } from '../components/EcosystemProvider'
import GameChatContainer from '../components/game-chat/GameChatContainer'
import type { AgentInfo as GameChatAgentInfo } from '../components/game-chat/GameAgentHeader'
import { MultiAgentConversationView } from '../components/multi-agent'
import { useSession } from '../components/SessionManager'
import SummarizationButton from '../components/SummarizationButton'
import { formatDateTime, formatMessageTime as canonicalFormatMessageTime } from '../utils/dateTime'
import { buildResourceUrl } from '../utils/resourceUrls'

export default function ConversationViewerPage() {
  const { conversationSlug } = useParams<{ conversationSlug: string }>()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { slug } = useEcosystem()
  const { user } = useSession()
  console.log('Current user:', user)
  const [conversation, setConversation] = useState<ConversationDetailResponse | null>(null)
  const [loadedMessages, setLoadedMessages] = useState<Message[]>([])
  const [messagesMeta, setMessagesMeta] = useState<{
    total_count: number
    has_older: boolean
    has_newer: boolean
    oldest_message_id?: number | null
    newest_message_id?: number | null
  } | null>(null)
  const [messagesLoading, setMessagesLoading] = useState(false)
  const [messagesLoadingDirection, setMessagesLoadingDirection] = useState<'older' | 'newer' | null>(null)
  const [canContinue, setCanContinue] = useState<boolean>(false)
  const [loading, setLoading] = useState(true)
  const [cloning, setCloning] = useState(false)
  const [cloneError, setCloneError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [shareDialogOpen, setShareDialogOpen] = useState(false)
  const [shareForm, setShareForm] = useState<ConversationShareRequest>({ visibility: 'unlisted' })
  const [shareLoading, setShareLoading] = useState(false)
  const [shareError, setShareError] = useState<string | null>(null)
  const [shareSuccessMessage, setShareSuccessMessage] = useState<string | null>(null)
  const [copyFeedback, setCopyFeedback] = useState<string | null>(null)
  const [debugMessageId, setDebugMessageId] = useState<number | null>(null)
  const [highlightMessageId, setHighlightMessageId] = useState<number | null>(null)
  const [exporting, setExporting] = useState(false)
  const [exportFormat, setExportFormat] = useState<'markdown' | 'json'>('markdown')
  const [activityControl, setActivityControl] = useState<ActivityControlEffectiveResponse | null>(null)
  const [activityControlLoading, setActivityControlLoading] = useState(false)
  const summarizationArtifact = React.useMemo(() => {
    const s = (conversation as any)?.conversation_metadata?.summarization
    const a = s?.update_artifact
    return a ? [a] : []
  }, [conversation])
  const auditStatus = React.useMemo(() => {
    return (conversation as any)?.conversation_metadata?.audit || null
  }, [conversation])
  const provenanceContext = React.useMemo(() => {
    const meta = (conversation as { conversation_metadata?: { conversation_context?: Record<string, unknown> } })
      ?.conversation_metadata
    const ctx = meta?.conversation_context
    return ctx && typeof ctx === 'object' ? ctx : null
  }, [conversation])
  const auditAuditorRef = auditStatus?.resource_refs?.auditor
  const auditGuardRef = auditStatus?.resource_refs?.guard
  const auditProfileUrl =
    (slug && (auditAuditorRef?.slug || auditGuardRef?.slug)
      ? buildResourceUrl(
          'agent',
          (auditAuditorRef?.slug || auditGuardRef?.slug) as string,
          slug,
          { useSlug: true }
        )
      : undefined) ||
    auditAuditorRef?.urlPath ||
    auditAuditorRef?.profile_url ||
    auditGuardRef?.urlPath ||
    auditGuardRef?.profile_url ||
    '/discover/agent/auditor'

  const topSentinelRef = useRef<HTMLDivElement | null>(null)
  const bottomSentinelRef = useRef<HTMLDivElement | null>(null)
  const autoLoadingRef = useRef<{ older: boolean; newer: boolean }>({ older: false, newer: false })
  const MAX_LOADED_MESSAGES = 600

  const preserveViewportAnchor = useCallback((anchorMessageId: number, beforeTop: number) => {
    requestAnimationFrame(() => {
      const el = document.getElementById(`message-${anchorMessageId}`)
      if (!el) return
      const afterTop = el.getBoundingClientRect().top
      const delta = afterTop - beforeTop
      if (Math.abs(delta) > 1) {
        window.scrollBy({ top: delta, left: 0, behavior: 'auto' as ScrollBehavior })
      }
    })
  }, [])

  const loadOlderMessages = async (opts?: { preserveScroll?: boolean }) => {
    if (!conversationSlug) return
    if (messagesLoading) return
    if (!messagesMeta?.has_older) return
    const beforeId = messagesMeta.oldest_message_id ?? loadedMessages[0]?.id
    if (!beforeId) return

    const preserveScroll = opts?.preserveScroll !== false
    const firstLoadedId = loadedMessages[0]?.id
    const firstEl = preserveScroll && firstLoadedId ? document.getElementById(`message-${firstLoadedId}`) : null
    const beforeTop = firstEl ? firstEl.getBoundingClientRect().top : 0
    try {
      setMessagesLoading(true)
      setMessagesLoadingDirection('older')
      const res = await getConversationMessagesWindow(conversationSlug, {
        limit: 100,
        before_message_id: beforeId,
      })
      const incoming = res.items || []
      if (incoming.length === 0) {
        setMessagesMeta((prev) =>
          prev ? { ...prev, has_older: false, total_count: res.total_count } : prev
        )
        return
      }
      setLoadedMessages((prev) => {
        const seen = new Set(prev.map((m) => m.id))
        const merged = [...incoming.filter((m) => !seen.has(m.id)), ...prev]
        if (merged.length <= MAX_LOADED_MESSAGES) return merged
        // Trim from the opposite end (newer side) to avoid unbounded DOM/memory
        return merged.slice(0, MAX_LOADED_MESSAGES)
      })
      setMessagesMeta((prev) => {
        const nextOldest = res.oldest_message_id ?? (incoming[0]?.id ?? prev?.oldest_message_id)
        const nextNewest = prev?.newest_message_id
        return prev
          ? {
              ...prev,
              total_count: res.total_count,
              has_older: res.has_older,
              oldest_message_id: nextOldest,
              // If we trimmed newer messages, we must allow re-loading them.
              has_newer: prev.has_newer || true,
              newest_message_id: nextNewest,
            }
          : {
              total_count: res.total_count,
              has_older: res.has_older,
              has_newer: res.has_newer,
              oldest_message_id: nextOldest,
              newest_message_id: prev?.newest_message_id,
            }
      })
      if (preserveScroll && firstLoadedId && firstEl) {
        preserveViewportAnchor(firstLoadedId, beforeTop)
      }
    } finally {
      setMessagesLoading(false)
      setMessagesLoadingDirection(null)
    }
  }

  const loadNewerMessages = async () => {
    if (!conversationSlug) return
    if (messagesLoading) return
    if (!messagesMeta?.has_newer) return
    const afterId = messagesMeta.newest_message_id ?? loadedMessages[loadedMessages.length - 1]?.id
    if (!afterId) return
    try {
      setMessagesLoading(true)
      setMessagesLoadingDirection('newer')
      const res = await getConversationMessagesWindow(conversationSlug, {
        limit: 100,
        after_message_id: afterId,
      })
      const incoming = res.items || []
      if (incoming.length === 0) {
        setMessagesMeta((prev) =>
          prev ? { ...prev, has_newer: false, total_count: res.total_count } : prev
        )
        return
      }
      setLoadedMessages((prev) => {
        const seen = new Set(prev.map((m) => m.id))
        const merged = [...prev, ...incoming.filter((m) => !seen.has(m.id))]
        if (merged.length <= MAX_LOADED_MESSAGES) return merged
        // Trim from the opposite end (older side) to avoid unbounded DOM/memory
        return merged.slice(Math.max(0, merged.length - MAX_LOADED_MESSAGES))
      })
      setMessagesMeta((prev) => {
        const nextNewest = res.newest_message_id ?? (incoming[incoming.length - 1]?.id ?? prev?.newest_message_id)
        return prev
          ? {
              ...prev,
              total_count: res.total_count,
              has_newer: res.has_newer,
              newest_message_id: nextNewest,
              // If we trimmed older messages, we must allow re-loading them.
              has_older: prev.has_older || true,
            }
          : {
              total_count: res.total_count,
              has_older: res.has_older,
              has_newer: res.has_newer,
              oldest_message_id: prev?.oldest_message_id,
              newest_message_id: nextNewest,
            }
      })
    } finally {
      setMessagesLoading(false)
      setMessagesLoadingDirection(null)
    }
  }

  const handleExportConversation = async () => {
    if (!conversationSlug) return
    try {
      setExporting(true)
      const params = new URLSearchParams()
      params.append('format', exportFormat)
      params.append('include_messages', 'true')
      params.append('include_mcp_tool_call_logs', 'true')
      params.append('include_message_debug_fields', 'true')
      params.append('include_diagnostic_logs', 'true')
      params.append('diagnostic_log_limit', '500')

      const response = await api.get(`/api/conversations/${conversationSlug}/export?${params.toString()}`, {
        responseType: 'blob'
      })

      const extension = exportFormat === 'json' ? 'json' : 'md'
      const filename = `conversation_${conversationSlug}_export_${new Date().toISOString().slice(0, 10)}.${extension}`
      const blob = new Blob([response.data], {
        type: exportFormat === 'json' ? 'application/json' : 'text/markdown'
      })
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      window.URL.revokeObjectURL(url)
    } catch (err: any) {
      console.error('Export failed:', err)
      setError(err?.message || 'Failed to export conversation')
    } finally {
      setExporting(false)
    }
  }

  // Auto-load on scroll using IntersectionObserver (gold-standard for large chats)
  const canAutoLoadOlder = useMemo(
    () => Boolean(messagesMeta?.has_older) && !messagesLoading && loadedMessages.length > 0,
    [messagesMeta?.has_older, messagesLoading, loadedMessages.length]
  )
  const canAutoLoadNewer = useMemo(
    () => Boolean(messagesMeta?.has_newer) && !messagesLoading && loadedMessages.length > 0,
    [messagesMeta?.has_newer, messagesLoading, loadedMessages.length]
  )

  useEffect(() => {
    const topEl = topSentinelRef.current
    const bottomEl = bottomSentinelRef.current
    if (!topEl || !bottomEl) return

    // Prefetch before reaching the edges for seamless scrolling.
    // Scale with viewport height but keep within reasonable bounds.
    const marginPx = Math.max(600, Math.min(1600, Math.round(window.innerHeight * 1.25)))

    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (!e.isIntersecting) continue
          if (e.target === topEl && canAutoLoadOlder && !autoLoadingRef.current.older) {
            autoLoadingRef.current.older = true
            void loadOlderMessages({ preserveScroll: true }).finally(() => {
              autoLoadingRef.current.older = false
            })
          }
          if (e.target === bottomEl && canAutoLoadNewer && !autoLoadingRef.current.newer) {
            autoLoadingRef.current.newer = true
            void loadNewerMessages().finally(() => {
              autoLoadingRef.current.newer = false
            })
          }
        }
      },
      {
        root: null, // viewport
        // Trigger well before hitting the edges to make scrolling feel seamless.
        rootMargin: `${marginPx}px 0px ${marginPx}px 0px`,
        threshold: 0,
      }
    )

    io.observe(topEl)
    io.observe(bottomEl)
    return () => io.disconnect()
  }, [canAutoLoadOlder, canAutoLoadNewer, loadOlderMessages])

  useEffect(() => {
    if (!conversationSlug) return

    const loadConversation = async () => {
      try {
        setLoading(true)
        setError(null)
        
        console.log('Loading conversation:', conversationSlug)
        
        // Load conversation details WITHOUT full message history (large convos)
        const data = await api.get<ConversationDetailResponse>(`/api/conversations/${conversationSlug}/details`, {
          params: { include_messages: false },
        }).then(r => r.data)
        setConversation(data)

        // Load a window of messages (latest, or around messageId if deep-linked)
        const messageIdParam = searchParams.get('messageId')
        const anchorMessageId = messageIdParam ? Number(messageIdParam) : undefined
        const windowRes = await getConversationMessagesWindow(conversationSlug, {
          limit: 200,
          anchor_message_id: Number.isFinite(anchorMessageId as any) ? (anchorMessageId as number) : undefined,
        })
        setLoadedMessages(windowRes.items || [])
        setMessagesMeta({
          total_count: windowRes.total_count,
          has_older: windowRes.has_older,
          has_newer: windowRes.has_newer,
          oldest_message_id: windowRes.oldest_message_id,
          newest_message_id: windowRes.newest_message_id,
        })
        
        console.log('Conversation loaded, checking can continue...')

        // Check if user can continue the conversation. Non-fatal: a failure
        // here must not blank the transcript we just loaded — fall back to
        // read-only viewing.
        try {
          const canContinueData = await checkCanContinueConversation(conversationSlug)
          console.log('Can continue data:', canContinueData)
          setCanContinue(canContinueData.can_continue)
        } catch (err) {
          console.warn('can-continue check failed, viewing read-only:', err)
          setCanContinue(false)
        }

      } catch (err: any) {
        console.error('Error loading conversation:', err)
        setError(err.message || 'Failed to load conversation')
      } finally {
        setLoading(false)
      }
    }

    loadConversation()

    // Set up polling for real-time updates (every 5 seconds)
    const pollInterval = setInterval(async () => {
      try {
        // Refresh metadata only (avoid loading all messages)
        const updated = await api.get<ConversationDetailResponse>(`/api/conversations/${conversationSlug}/details`, {
          params: { include_messages: false },
        }).then(r => r.data)
        if (updated.message_count !== conversation?.message_count) {
          setConversation(updated)
        }
      } catch (err) {
        // Silently fail polling - don't disrupt user experience
        console.warn('Polling failed:', err)
      }
    }, 5000) // Poll every 5 seconds

    return () => {
      clearInterval(pollInterval)
    }
  }, [conversationSlug, conversation?.message_count])

  // Deep-link: scroll to a specific message in this conversation
  useEffect(() => {
    if (!conversationSlug || !loadedMessages?.length) return
    const messageIdParam = searchParams.get('messageId')
    if (!messageIdParam) return
    const messageId = Number(messageIdParam)
    if (!Number.isFinite(messageId)) return

    // Highlight for visibility
    setHighlightMessageId(messageId)
    const t = setTimeout(() => setHighlightMessageId(null), 4000)

    // Scroll after paint
    const id = `message-${messageId}`
    const raf = requestAnimationFrame(() => {
      const el = document.getElementById(id)
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }
    })

    return () => {
      clearTimeout(t)
      cancelAnimationFrame(raf)
    }
  }, [conversationSlug, loadedMessages?.length, searchParams])

  useEffect(() => {
    if (!copyFeedback) return
    const timer = setTimeout(() => setCopyFeedback(null), 3000)
    return () => clearTimeout(timer)
  }, [copyFeedback])

  useEffect(() => {
    if (!shareSuccessMessage) return
    const timer = setTimeout(() => setShareSuccessMessage(null), 4000)
    return () => clearTimeout(timer)
  }, [shareSuccessMessage])

  const refreshConversation = async () => {
    if (!conversationSlug) return
    try {
      const updated = await getConversationDetails(conversationSlug)
      setConversation(updated)
      try {
        setActivityControlLoading(true)
        const ac = await getActivityControlEffective({ conversation_id: updated.id }).then(r => r.data)
        setActivityControl(ac)
      } catch {
        setActivityControl(null)
      } finally {
        setActivityControlLoading(false)
      }
    } catch (err) {
      console.error('Error refreshing conversation:', err)
    }
  }

  const toggleExecutionPause = async () => {
    if (!conversationSlug || !conversation) return
    const pausedNext = !Boolean((conversation as any).execution_paused)
    const reason = pausedNext ? (window.prompt('Pause reason (optional):') || '').trim() : ''
    try {
      await setConversationExecutionPause(conversationSlug, { paused: pausedNext, reason })
      await refreshConversation()
    } catch (err: any) {
      console.error('Failed to toggle execution pause:', err)
      const message = err?.response?.data?.detail || err?.message || 'Failed to update execution pause'
      setError(message)
    }
  }

  const openShareDialog = () => {
    if (!conversation) return
    const allowedVisibilities: ConversationShareRequest['visibility'][] = ['unlisted', 'authenticated', 'public']
    const defaultVisibility = allowedVisibilities.includes(conversation.visibility as ConversationShareRequest['visibility'])
      ? (conversation.visibility as ConversationShareRequest['visibility'])
      : 'unlisted'
    const expiresHours = conversation.share_link_expires_at
      ? Math.max(1, Math.ceil((new Date(conversation.share_link_expires_at).getTime() - Date.now()) / (1000 * 60 * 60)))
      : undefined

    setShareForm({
      visibility: defaultVisibility,
      expires_in_hours: expiresHours,
      password: ''
    })
    setShareError(null)
    setShareDialogOpen(true)
  }

  const handleShareSubmit = async () => {
    if (!conversation) return
    try {
      setShareLoading(true)
      setShareError(null)

      const payload: ConversationShareRequest = {
        visibility: shareForm.visibility,
        expires_in_hours: shareForm.expires_in_hours && !Number.isNaN(shareForm.expires_in_hours)
          ? shareForm.expires_in_hours
          : undefined,
        password: shareForm.password && shareForm.password.trim().length > 0
          ? shareForm.password.trim()
          : undefined
      }

      await createConversationShare(conversationSlug!, payload)
      setShareDialogOpen(false)
      setShareSuccessMessage('Share settings updated successfully.')
      await refreshConversation()
    } catch (err: any) {
      const message = err?.response?.data?.detail || err?.message || 'Failed to update share settings.'
      setShareError(message)
    } finally {
      setShareLoading(false)
    }
  }

  const handleDisableShare = async () => {
    if (!conversation) return
    try {
      setShareLoading(true)
      await revokeConversationShare(conversationSlug!)
      setShareSuccessMessage('Sharing disabled for this conversation.')
      await refreshConversation()
    } catch (err: any) {
      const message = err?.response?.data?.detail || err?.message || 'Failed to disable sharing.'
      setShareError(message)
    } finally {
      setShareLoading(false)
    }
  }

  const handleCopyShareLink = async () => {
    if (!conversation?.share_link_token) return
    const shareLink = `${window.location.origin}/share/conversation/${conversation.share_link_token}`
    try {
      await navigator.clipboard.writeText(shareLink)
      setCopyFeedback('Share link copied to clipboard')
    } catch (err) {
      console.warn('Clipboard write failed:', err)
      setCopyFeedback('Unable to copy automatically. Please copy the link manually.')
    }
  }

  const formatVisibilityLabel = (value: string) =>
    value.replace(/[-_]/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase())

  // Read-only viewer renders full local datetimes (date context isn't
  // implicit on a permalink), so transcript mode is the right fit.
  const formatMessageTime = (timestamp: string) =>
    canonicalFormatMessageTime(timestamp, 'transcript')

  const renderMessage = (message: Message, index: number) => {
    const metadata = message.metadata || {}
    const isAgentConversation = conversation?.conversation_type === 'agent-agent'
    const senderInfoType = (message as any)?.sender_info?.type
    const senderInfoDisplayName = (message as any)?.sender_info?.display_name
    const conversationAgentName =
      (conversation as any)?.agent?.name || (conversation as any)?.agent_name || (conversation as any)?.agentName || null
    
    // DEBUG: Log tool usage details
    if (metadata.tool_usage_details) {
      console.log(`[DEBUG] Message ${message.id} has tool_usage_details:`, metadata.tool_usage_details)
    } else {
      console.log(`[DEBUG] Message ${message.id} NO tool_usage_details. Metadata keys:`, Object.keys(metadata))
    }
    
    // Determine sender information
    let senderName = 'Unknown'
    let senderIcon = <PersonIcon fontSize="small" />
    let senderColor: 'primary' | 'secondary' | 'success' | 'warning' = 'primary'
    let backgroundColor = 'background.paper'
    let borderColor = 'divider'
    
    // Check for system messages first (applies to all conversation types)
    // Prefer sender_info when present (API-enriched) to avoid mislabeling scheduled/task prompts as "User".
    if (senderInfoType === 'system' || message.role === 'system' || message.sender === 'system') {
      senderName = 'System'
      senderIcon = <BuildIcon fontSize="small" />
      senderColor = 'warning'
      backgroundColor = 'warning.50'
      borderColor = 'warning.200'
    } else if (isAgentConversation) {
      // Agent-agent conversation
      if (message.sender === 'agent' || message.sender_type === 'agent') {
        // Prioritize source_agent.name, then try to find from conversation context
        senderName =
          senderInfoDisplayName
          || message.source_agent?.name 
          || (message.source_agent_id === conversation?.agent_id ? conversationAgentName : null)
          || conversationAgentName
          || 'Agent'
        senderIcon = <PsychologyIcon fontSize="small" />
        senderColor = message.source_agent_id === conversation?.agent_id ? 'secondary' : 'success'
        backgroundColor = message.source_agent_id === conversation?.agent_id ? 'secondary.50' : 'success.50'
        borderColor = message.source_agent_id === conversation?.agent_id ? 'secondary.200' : 'success.200'
      }
    } else {
      // User-agent conversation (original behavior)
      const isUser = message.role === 'user' || message.sender === 'user'
      if (isUser) {
        senderName = senderInfoDisplayName || conversation?.created_by_username || 'User'
        senderIcon = <PersonIcon fontSize="small" />
        senderColor = 'primary'
        backgroundColor = 'primary.50'
        borderColor = 'primary.200'
      } else {
        // Agent message - get actual agent name from multiple sources
        // Priority: routed_agent > source_agent > conversation.agent
        if (metadata.routed_agent?.agent_name) {
          senderName = metadata.routed_agent.agent_name
        } else if (message.source_agent?.name) {
          senderName = message.source_agent.name
        } else if (conversationAgentName) {
          senderName = conversationAgentName
        } else {
          senderName = 'Agent'
        }
        senderIcon = <PsychologyIcon fontSize="small" />
        senderColor = 'secondary'
        backgroundColor = 'background.paper'
        borderColor = 'divider'
      }
    }
    
    // Extract routing info for debug badge
    const routingInfo = metadata.routed_agent
    
    const isHighlighted = highlightMessageId != null && message.id === highlightMessageId

    return (
      <Box
        key={message.id}
        id={`message-${message.id}`}
        data-message-id={message.id}
        sx={{
          mb: 2.5,
          scrollMarginTop: 96,
          ...(isHighlighted
            ? {
                outline: '2px solid',
                outlineColor: 'primary.main',
                borderRadius: 2,
              }
            : {}),
        }}
      >
        <Card sx={{ 
          backgroundColor,
          border: '1px solid',
          borderColor,
          borderRadius: 2,
          transition: 'box-shadow 0.2s ease',
          '&:hover': {
            boxShadow: 2
          }
        }}>
          <CardContent sx={{ p: 2.5, '&:last-child': { pb: 2.5 } }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1.5, flexWrap: 'wrap' }}>
              {React.cloneElement(senderIcon, { color: senderColor })}
              <Typography variant="subtitle1" fontWeight="600">
                {senderName}
              </Typography>
              {isAgentConversation && message.target_agent && (
                <>
                  <Typography variant="caption" color="textSecondary">
                    ?
                  </Typography>
                  <Typography variant="caption" color="textSecondary">
                    {message.target_agent.name}
                  </Typography>
                </>
              )}
              {routingInfo && (
                <GameChip
                  label={`🔀 @${routingInfo.agent_slug}`}
                  size="small"
                  color="info"
                  variant="outlined"
                  sx={{ 
                    height: 20, 
                    fontSize: '0.7rem',
                    fontWeight: 600,
                  }}
                  title={`Routed via @mention: ${routingInfo.agent_name} (ID: ${routingInfo.agent_id}) responded instead of ${conversation?.agent?.name} (ID: ${routingInfo.original_agent_id})`}
                />
              )}
              <Typography variant="caption" color="textSecondary">
                {formatMessageTime(message.created_at)}
              </Typography>
              <IconButton
                size="small"
                onClick={() => setDebugMessageId(message.id)}
                sx={{ ml: 'auto' }}
                title="Debug: View message data"
              >
                <BugReportIcon fontSize="small" />
              </IconButton>
            </Box>
            
            {/* Error Detection: check explicit error metadata AND the "agent said nothing" failure mode */}
            {(() => {
              const trimmed = (message.content || '').trim()
              const isEmptyLike = trimmed.length === 0 || trimmed === '.' || trimmed === '...' || trimmed === '…'
              const isExplicitError =
                Boolean(message.metadata?.error) ||
                message.content?.startsWith('⚠️') ||
                message.content?.startsWith('❌') ||
                message.content?.startsWith('🔐') ||
                message.content?.includes('**Rate Limit Reached**') ||
                message.content?.includes('**Error**')
              return isEmptyLike || isExplicitError
            })() ? (
              <Alert 
                severity="error" 
                sx={{ 
                  mt: 1,
                  '& .MuiAlert-message': {
                    whiteSpace: 'pre-wrap',
                    width: '100%'
                  }
                }}
                icon={false}
              >
                <Typography variant="body1" sx={{ whiteSpace: 'pre-wrap' }}>
                  {(message.content || '').trim()
                    ? message.content
                    : '[ERROR] Agent returned empty output. Please retry. This should have a corresponding log entry.'}
                </Typography>
                {message.metadata?.error_type && (
                  <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
                    Error Type: {message.metadata.error_type}
                  </Typography>
                )}
              </Alert>
            ) : (
              <Box>
                <MarkdownRenderer content={message.content || ''} />
              </Box>
            )}

            {/* Tool Usage - Enhanced for ADP */}
            {metadata.tool_usage_details && metadata.tool_usage_details.length > 0 ? (
              // Enhanced ADP tool display
              metadata.tool_usage_details.map((toolDetail: any, idx: number) => {
                const isADPTool = toolDetail.tool_name && (
                  toolDetail.tool_name.includes('adp') ||
                  toolDetail.tool_name.includes('search_agents') ||
                  toolDetail.tool_name.includes('list_ecosystem_agents') ||
                  toolDetail.tool_name.includes('get_agent_details')
                );
                
                if (isADPTool) {
                  return <ADPToolCard key={idx} toolCall={toolDetail} />;
                } else {
                  // Standard tool usage display for non-ADP tools
                  return (
                    <Box key={idx} sx={{ mt: 2, p: 1, backgroundColor: 'action.hover', borderRadius: 1 }}>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                        <BuildIcon fontSize="small" color="action" />
                        <Typography variant="subtitle2" fontWeight="medium">
                          Tool: {toolDetail.tool_name}
                        </Typography>
                      </Box>
                      <Typography variant="body2" fontFamily="monospace" sx={{ fontSize: '0.8rem' }}>
                        {JSON.stringify(toolDetail, null, 2)}
                      </Typography>
                    </Box>
                  );
                }
              })
            ) : metadata.tool_usage ? (
              // Fallback for old format
              <Box sx={{ mt: 2, p: 1, backgroundColor: 'action.hover', borderRadius: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                  <BuildIcon fontSize="small" color="action" />
                  <Typography variant="subtitle2" fontWeight="medium">
                    Tool Usage
                  </Typography>
                </Box>
                <Typography variant="body2" fontFamily="monospace" sx={{ fontSize: '0.8rem' }}>
                  {metadata.tool_usage}
                </Typography>
              </Box>
            ) : null}

            {/* Reasoning */}
            {metadata.reasoning && (
              <Box sx={{ mt: 2, p: 1, backgroundColor: 'warning.50', borderRadius: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                  <PsychologyIcon fontSize="small" color="warning" />
                  <Typography variant="subtitle2" fontWeight="medium">
                    Reasoning
                  </Typography>
                </Box>
                <Typography variant="body2" sx={{ fontSize: '0.9rem' }}>
                  {metadata.reasoning}
                </Typography>
              </Box>
            )}

            {/* Performance Metrics */}
            {metadata.tokens_used && (
              <Box sx={{ mt: 1 }}>
                <GameChip 
                  label={`${metadata.tokens_used} tokens`} 
                  size="small" 
                  variant="outlined"
                />
              </Box>
            )}
          </CardContent>
        </Card>
      </Box>
    )
  }

  const handleCloneConversation = async () => {
    if (!conversation) return
    
    setCloning(true)
    setCloneError(null)
    
    try {
      // Address the conversation by the route param: the /details payload
      // omits `slug`, so `conversation.slug` is undefined (same root cause as PR #1003).
      const result = await cloneConversation(conversationSlug!)
      // Navigate to the new cloned conversation
      navigate(buildResourceUrl('conversation', result.new_conversation_slug, slug))
    } catch (error) {
      console.error('Error cloning conversation:', error)
      setCloneError('Failed to clone conversation. Please try again.')
    } finally {
      setCloning(false)
    }
  }

  // Check if this is a system/scheduled conversation (not user-initiated)
  const isSystemConversation = 
    conversation?.conversation_type === 'agent_task' ||
    conversation?.conversation_type === 'conversation_analysis' ||
    conversation?.conversation_metadata?.scheduled_run === true ||
    conversation?.conversation_metadata?.source === 'agent_task_executor'

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 3 }}>
        <CircularProgress />
      </Box>
    )
  }

  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
        <Button
          variant="outlined"
          startIcon={<ArrowBackIcon />}
          onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + '/conversations')}
        >
          Back to Conversations
        </Button>
      </Box>
    )
  }

  if (!conversation) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="warning">
          Conversation not found
        </Alert>
        <Button
          variant="outlined"
          startIcon={<ArrowBackIcon />}
          onClick={() => navigate(buildResourceUrl('ecosystem', slug, slug) + '/conversations')}
          sx={{ mt: 2 }}
        >
          Back to Conversations
        </Button>
      </Box>
    )
  }

  // Check if this is a multi-agent conversation
  const isMultiAgent = conversation.conversation_type && 
    ['supervised-group', 'network-group', 'mixed-group', 'agent-agent'].includes(conversation.conversation_type)

  const isSmsConversation = conversation.conversation_type === 'sms'

  // If multi-agent conversation, use specialized view
  if (isMultiAgent) {
    return (
      <>
      <Box sx={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', bgcolor: 'background.default' }}>
        <Paper 
          elevation={0}
          sx={{ 
            p: 2, 
            borderBottom: 1, 
            borderColor: 'divider',
            borderRadius: 0,
            bgcolor: 'background.paper'
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <IconButton onClick={() => navigate(`/ecosystem/${slug}/conversations`)}>
              <ArrowBackIcon />
            </IconButton>
            <Box sx={{ flex: 1 }}>
              <Typography variant="h6" fontWeight="600">
                {conversation.display_name || conversation.title || `Conversation #${conversation.id}`}
              </Typography>
              {conversation.agent && (
                <Typography variant="body2" color="text.secondary">
                  Primary: {conversation.agent.name}
                </Typography>
              )}
            </Box>
            <Box sx={{ display: 'flex', gap: 1 }}>
              <GameChip 
                label={conversation.conversation_type?.replace(/-/g, ' ')} 
                color="primary" 
                size="small"
                sx={{ fontWeight: 500 }}
              />
              {conversation.orchestration_mode && (
                <GameChip 
                  label={conversation.orchestration_mode} 
                  color="secondary"
                  size="small"
                  variant="outlined"
                />
              )}
            </Box>
          </Box>
          {summarizationArtifact.length > 0 && (
            <Box sx={{ mt: 2 }}>
              <ArtifactRenderer artifacts={summarizationArtifact as any} maxArtifacts={1} />
            </Box>
          )}
          {auditStatus?.enabled && (
            <Alert
              severity={auditStatus?.status === 'restricted' ? 'warning' : 'info'}
              sx={{ mt: 2 }}
              action={
                <Button
                  size="small"
                  href={auditProfileUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  View auditor
                </Button>
              }
            >
              {auditStatus?.restriction?.active
                ? `This conversation is being audited (${auditStatus?.status || 'monitoring'}) — ${auditStatus?.restriction?.reason || 'paused for review'}.`
                : `This conversation is being audited (${auditStatus?.status || 'active'}).`}
            </Alert>
          )}
        </Paper>
        <Box sx={{ flex: 1, minHeight: 0 }}>
          <MultiAgentConversationView
            conversation={conversation}
            messages={loadedMessages || []}
            loading={loading}
            error={error}
            canSend={canContinue || Boolean(user?.is_superuser)}
            conversationSlug={conversationSlug}
          />
        </Box>
        <AuthenticatedSectionCard
          title="Sharing"
          description="Manage public or unlisted sharing for this conversation."
          sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}
        >
          <Stack direction="column" spacing={2}>
            <Box>
              <Typography variant="h6" gutterBottom>
                Sharing
              </Typography>
              {conversation.share_link_token ? (
                <Box>
                  <Typography variant="body2" color="text.secondary">
                    Visibility: {formatVisibilityLabel(conversation.visibility ?? conversation.access_level ?? 'unlisted')}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    Expires: {conversation.share_link_expires_at ? formatDateTime(conversation.share_link_expires_at) : 'No expiration'}
                  </Typography>
                  <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                    {conversation.share_link_password_required ? 'Password required' : 'No password required'}
                  </Typography>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                    <GameTooltip title={`${window.location.origin}/share/conversation/${conversation.share_link_token}`}>
                      <Typography
                        variant="body2"
                        sx={{
                          flex: 1,
                          minWidth: 0,
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {`${window.location.origin}/share/conversation/${conversation.share_link_token}`}
                      </Typography>
                    </GameTooltip>
                    <GameTooltip title="Copy share link">
                      <IconButton size="small" onClick={handleCopyShareLink}>
                        <ContentCopyIcon fontSize="small" />
                      </IconButton>
                    </GameTooltip>
                  </Box>
                </Box>
              ) : (
                <Typography variant="body2" color="text.secondary">
                  This conversation is private. Generate a share link to allow others to view it.
                </Typography>
              )}
            </Box>
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              <GameButton variant="primary" size="sm" onClick={openShareDialog} disabled={shareLoading} agentId="share-open-dialog-ma" agentAction="open">
                {conversation.share_link_token ? 'Update Share Settings' : 'Share Conversation'}
              </GameButton>
              {conversation.share_link_token && (
                <GameButton
                  variant="secondary"
                  size="sm"
                  onClick={handleDisableShare}
                  disabled={shareLoading}
                  agentId="share-disable-ma"
                  agentAction="disable"
                  sx={{ color: 'var(--game-error)', borderColor: 'var(--game-error)' }}
                >
                  Disable Sharing
                </GameButton>
              )}
            </Stack>
          </Stack>
        </AuthenticatedSectionCard>
      </Box>
      <GameDialog compat
        open={shareDialogOpen}
        onClose={() => setShareDialogOpen(false)}
        maxWidth="sm"
        fullWidth
        PaperProps={{
          sx: {
            background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
            border: '1px solid var(--game-border-subtle)',
            borderRadius: 2,
          },
        }}
      >
        <DialogTitle
          sx={{
            fontFamily: 'var(--game-font-heading)',
            color: 'var(--game-text-primary)',
          }}
        >
          Share conversation
        </DialogTitle>
        <DialogContent>
          {shareError && (
            <Alert severity="error" sx={{ mb: 2 }}>
              {shareError}
            </Alert>
          )}
          <Stack spacing={2} sx={{ mt: 1 }}>
            <FormControl fullWidth>
              <InputLabel id="share-vis-ma">Visibility</InputLabel>
              <Select
                labelId="share-vis-ma"
                label="Visibility"
                value={shareForm.visibility}
                onChange={(e) =>
                  setShareForm((prev) => ({ ...prev, visibility: e.target.value as ConversationShareRequest['visibility'] }))
                }
              >
                <MenuItem value="unlisted">Unlisted (anyone with link)</MenuItem>
                <MenuItem value="authenticated">Authenticated users</MenuItem>
                <MenuItem value="public">Public</MenuItem>
              </Select>
            </FormControl>
            <GameTextField
              label="Expires in hours (optional)"
              type="number"
              fullWidth
              value={shareForm.expires_in_hours ?? ''}
              onChange={(e) =>
                setShareForm((prev) => ({
                  ...prev,
                  expires_in_hours: e.target.value === '' ? undefined : Number(e.target.value),
                }))
              }
            />
            <GameTextField
              label="Password (optional)"
              type="password"
              fullWidth
              value={shareForm.password ?? ''}
              onChange={(event) => setShareForm((prev) => ({ ...prev, password: event.target.value }))}
              helperText="Set a password to restrict access."
            />
          </Stack>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2, gap: 1 }}>
          <GameButton variant="ghost" size="sm" onClick={() => setShareDialogOpen(false)} disabled={shareLoading} agentId="share-cancel-ma" agentAction="cancel">
            Cancel
          </GameButton>
          <GameButton variant="primary" size="sm" onClick={handleShareSubmit} disabled={shareLoading} agentId="share-save-ma" agentAction="save">
            {shareLoading ? 'Saving...' : 'Save'}
          </GameButton>
        </DialogActions>
      </GameDialog>
      </>
    )
  }

  // If user can continue, show interactive chat
  if (canContinue) {
    const agentInfo: GameChatAgentInfo = {
      id: conversation.agent_id,
      slug: String((conversation.agent as any)?.slug || conversation.agent_id),
      name: conversation.agent?.name || 'Agent',
      display_name: (conversation.agent as any)?.display_name || conversation.agent?.name || 'Agent',
      avatar_url: (conversation.agent as any)?.avatar_url,
      public_description: (conversation.agent as any)?.description || (conversation.agent as any)?.persona,
      job_stack: (conversation.agent as any)?.job_stack,
      ecosystem: slug ? { slug, name: slug } : undefined,
    }
    return (
      <Box sx={{ p: 3, display: 'flex', flexDirection: 'column', bgcolor: 'background.default' }}>
        <Paper 
          elevation={0}
          sx={{ 
            p: 2, 
            borderBottom: 1, 
            borderColor: 'divider',
            borderRadius: 0,
            bgcolor: 'background.paper'
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <IconButton onClick={() => navigate(`/ecosystem/${slug}/conversations`)}>
              <ArrowBackIcon />
            </IconButton>
            <Box sx={{ flex: 1 }}>
              <Typography variant="h6" fontWeight="600">
                {conversation.display_name || conversation.title || `Conversation #${conversation.id}`}
              </Typography>
              {conversation.agent && (
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <PsychologyIcon fontSize="small" color="secondary" />
                  <Typography variant="body2" color="text.secondary">
                    {conversation.agent.name}
                  </Typography>
                </Box>
              )}
            </Box>
            <GameChip 
              label="Interactive" 
              color="success" 
              size="small"
              sx={{ fontWeight: 500 }}
            />
            {isSmsConversation && (
              <GameChip
                label="SMS"
                icon={<SmsIcon />}
                color="success"
                size="small"
                variant="outlined"
                sx={{ fontWeight: 500 }}
              />
            )}
          </Box>
          {summarizationArtifact.length > 0 && (
            <Box sx={{ mt: 2 }}>
              <ArtifactRenderer artifacts={summarizationArtifact as any} maxArtifacts={1} />
            </Box>
          )}
          {auditStatus?.enabled && (
            <Alert
              severity={auditStatus?.status === 'restricted' ? 'warning' : 'info'}
              sx={{ mt: 2 }}
              action={
                <Button
                  size="small"
                  href={auditProfileUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  View auditor
                </Button>
              }
            >
              {auditStatus?.restriction?.active
                ? `This conversation is being audited (${auditStatus?.status || 'monitoring'}) — ${auditStatus?.restriction?.reason || 'paused for review'}.`
                : `This conversation is being audited (${auditStatus?.status || 'active'}).`}
            </Alert>
          )}
        </Paper>
        <Box sx={{ minHeight: '70vh' }}>
          <GameChatContainer
            key={`conversation-viewer-${conversation.id}`}
            agentId={conversation.agent_id}
            agent={agentInfo}
            ecosystemId={conversation.ecosystem_id}
            ecosystemSlug={slug}
            initialConversationId={conversation.id}
            surface="conversation-view"
            presentationMode="text"
            conversationBinding="resumeById"
            featureFlags={{ curator: true, artifacts: true, toolDialogs: true }}
            height="70vh"
            maxHeight="75vh"
          />
        </Box>
      </Box>
    )
  }

  // If user cannot continue, show read-only view
  return (
    <>
      <Box sx={{ p: 3 }}>
      {shareSuccessMessage && (
        <Alert severity="success" sx={{ mb: 2 }} onClose={() => setShareSuccessMessage(null)}>
          {shareSuccessMessage}
        </Alert>
      )}
      {copyFeedback && (
        <Alert severity="info" sx={{ mb: 2 }} onClose={() => setCopyFeedback(null)}>
          {copyFeedback}
        </Alert>
      )}

      {/* Clone Error */}
      {cloneError && (
        <Alert severity="error" sx={{ mb: 3 }}>
          {cloneError}
        </Alert>
      )}

      <DiscoveryPageHeader
        title={conversation.display_name || conversation.title || `Conversation #${conversation.id}`}
        description={
          conversation.agent?.persona
            ? `${conversation.agent.name} — ${conversation.agent.persona.length > 80 ? conversation.agent.persona.substring(0, 80) + '...' : conversation.agent.persona}`
            : conversation.agent?.name || 'Conversation detail view'
        }
        breadcrumbs={[
          { label: 'Conversations', href: `/ecosystem/${slug}/conversations` },
          { label: 'Conversation Detail' },
        ]}
        actions={
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
            <Button
              variant="outlined"
              size="small"
              startIcon={<ArrowBackIcon />}
              onClick={() => navigate(`/ecosystem/${slug}/conversations`)}
            >
              Back
            </Button>
            <Button
              variant="outlined"
              size="small"
              startIcon={Boolean((conversation as any).execution_paused) ? <PlayArrowIcon /> : <PauseIcon />}
              onClick={toggleExecutionPause}
              title="Pause or resume autonomous execution for this conversation"
            >
              {Boolean((conversation as any).execution_paused) ? 'Resume Execution' : 'Pause Execution'}
            </Button>
            <FormControl size="small" sx={{ minWidth: 140 }}>
              <InputLabel>Export</InputLabel>
              <Select
                value={exportFormat}
                label="Export"
                onChange={(e) => setExportFormat(e.target.value as any)}
              >
                <MenuItem value="markdown">Markdown</MenuItem>
                <MenuItem value="json">JSON</MenuItem>
              </Select>
            </FormControl>
            <Button
              variant="outlined"
              startIcon={exporting ? <CircularProgress size={16} color="inherit" /> : <DownloadIcon />}
              onClick={handleExportConversation}
              disabled={exporting}
              size="small"
              title="Export this conversation with full diagnostics"
            >
              {exporting ? 'Exporting...' : 'Export'}
            </Button>
            {conversation.id && (
              <SummarizationButton
                conversationId={conversation.id}
                size="small"
              />
            )}
          </Box>
        }
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap' }}>
          <GameChip 
            label={conversation.status} 
            color={conversation.status === 'active' ? 'success' : 'default'}
            size="small"
            sx={{ fontWeight: 500 }}
          />
          {Boolean((conversation as any).execution_paused) && (
            <GameChip
              label="Execution Paused"
              color="warning"
              size="small"
              variant="filled"
            />
          )}
          {conversation.conversation_type && conversation.conversation_type !== 'user-agent' && (
            <GameChip 
              label={conversation.conversation_type === 'sms' ? 'SMS' : conversation.conversation_type.replace(/-/g, ' ')}
              icon={conversation.conversation_type === 'sms' ? <SmsIcon /> : <PsychologyIcon />}
              color={conversation.conversation_type === 'sms' ? 'success' : 'secondary'}
              size="small"
              variant="outlined"
            />
          )}
          <Typography variant="body2" color="text.secondary">
            {conversation.message_count} messages • {formatMessageTime(conversation.created_at)}
            {conversation.created_by_username ? ` • Started by ${conversation.created_by_username}` : ''}
          </Typography>
        </Box>
      </DiscoveryPageHeader>

      {/* Activity Control (effective) */}
      <AuthenticatedSectionCard
        title="Activity Control"
        description="Effective runtime control state for this conversation."
        sx={{ mb: 2 }}
      >
        {activityControlLoading ? (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <LinearProgress sx={{ flex: 1, maxWidth: 260 }} />
            <Typography variant="caption" color="text.secondary">
              Loading...
            </Typography>
          </Box>
        ) : activityControl?.decisions ? (
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
            {Object.entries(activityControl.decisions).map(([k, v]: any) => (
              <GameChip
                key={k}
                size="small"
                variant="outlined"
                label={v.allowed ? `${k}: allowed` : `${k}: blocked (${v.scope})`}
                color={v.allowed ? 'success' : 'warning'}
              />
            ))}
          </Box>
        ) : (
          <Typography variant="body2" color="text.secondary">
            Effective activity state unavailable.
          </Typography>
        )}
      </AuthenticatedSectionCard>

      {/* Provenance (operator forensic context) */}
      <AuthenticatedSectionCard
        title="Provenance"
        description="How this conversation was created and whether it is exposed publicly."
        sx={{ mb: 2 }}
      >
        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mb: 1 }}>
          {provenanceContext?.source ? (
            <GameChip
              label={`Source: ${String(provenanceContext.source).replace(/_/g, ' ')}`}
              size="small"
              variant={provenanceContext.source === 'public_chat_page' ? 'filled' : 'outlined'}
              color={provenanceContext.source === 'public_chat_page' ? 'primary' : 'default'}
            />
          ) : (
            <GameChip label="Source: unknown" size="small" variant="outlined" />
          )}
          {provenanceContext?.audience ? (
            <GameChip
              label={`Audience: ${String(provenanceContext.audience).replace(/_/g, ' ')}`}
              size="small"
              variant="outlined"
            />
          ) : null}
          <GameChip
            label={`Directory listed: ${conversation.public_directory_listed ? 'yes' : 'no'}`}
            size="small"
            variant="outlined"
            color={conversation.public_directory_listed ? 'success' : 'default'}
          />
          <GameChip
            label={`Access: ${conversation.access_level || conversation.visibility || 'private'}`}
            size="small"
            variant="outlined"
          />
          {conversation.share_link_token ? (
            <GameChip label="Share link active" size="small" color="info" />
          ) : (
            <GameChip label="No share link" size="small" variant="outlined" />
          )}
        </Box>
        {conversation.share_link_expires_at && (
          <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
            Share expires: {formatDateTime(conversation.share_link_expires_at)}
          </Typography>
        )}
      </AuthenticatedSectionCard>

      {/* Messages */}
      <AuthenticatedSectionCard
        title="Conversation History"
        description={`${loadedMessages.length} loaded / ${conversation.message_count} total messages.`}
      >
        
        {loadedMessages.length === 0 ? (
          <Paper sx={{ p: 4, textAlign: 'center', bgcolor: 'action.hover', borderRadius: 2 }}>
            <MessageIcon sx={{ fontSize: 48, color: 'text.disabled', mb: 2 }} />
            <Typography color="text.secondary" variant="body1">
              No messages loaded
            </Typography>
          </Paper>
        ) : (
        <Box>
          {/* Auto-load sentinel (top) */}
          <Box ref={topSentinelRef} sx={{ height: 48 }} />
          {messagesLoading && messagesLoadingDirection === 'older' && (
            <Box sx={{ position: 'sticky', top: 0, zIndex: 1, mb: 1 }}>
              <LinearProgress />
            </Box>
          )}

          {messagesMeta?.has_older && (
            <Box sx={{ display: 'flex', justifyContent: 'center', mb: 2 }}>
              <Button variant="outlined" onClick={loadOlderMessages} disabled={messagesLoading}>
                {messagesLoading ? 'Loading...' : 'Load older messages'}
              </Button>
            </Box>
          )}

          {loadedMessages.map((message, index) => renderMessage(message, index))}

          {messagesMeta?.has_newer && (
            <Box sx={{ display: 'flex', justifyContent: 'center', mt: 2 }}>
              <Button variant="outlined" onClick={loadNewerMessages} disabled={messagesLoading}>
                {messagesLoading ? 'Loading...' : 'Load newer messages'}
              </Button>
            </Box>
          )}
          {messagesLoading && messagesLoadingDirection === 'newer' && (
            <Box sx={{ position: 'sticky', bottom: 0, zIndex: 1, mt: 1 }}>
              <LinearProgress />
            </Box>
          )}

          {/* Auto-load sentinel (bottom) */}
          <Box ref={bottomSentinelRef} sx={{ height: 48 }} />
            
            {/* Clone Button - Only show for user-initiated conversations */}
            {!isSystemConversation && (
              <Box sx={{ 
                pt: 4, 
                mt: 3,
                display: 'flex',
                justifyContent: 'center',
                alignItems: 'center',
                flexDirection: 'column',
                gap: 2
              }}>
                <Button
                  variant="contained"
                  startIcon={<ContentCopyIcon />}
                  onClick={handleCloneConversation}
                  disabled={cloning}
                  size="large"
                  sx={{ 
                    backgroundColor: 'primary.main',
                    color: 'primary.contrastText',
                    px: 4,
                    py: 1.5,
                    fontSize: '1.1rem',
                    fontWeight: 'medium',
                    borderRadius: 2,
                    boxShadow: 2,
                    '&:hover': {
                      backgroundColor: 'primary.dark',
                      boxShadow: 4,
                      transform: 'translateY(-1px)',
                    },
                    '&:disabled': {
                      backgroundColor: 'action.disabledBackground',
                      color: 'action.disabled',
                      transform: 'none',
                    }
                  }}
                >
                  {cloning ? 'Creating Copy...' : 'Continue This Conversation'}
                </Button>
                <Typography variant="body2" color="textSecondary" textAlign="center">
                  Create a new conversation with all messages from this one
                </Typography>
              </Box>
            )}
          </Box>
        )}
      </AuthenticatedSectionCard>

      {/* Sharing (moved to bottom to keep the conversation usable) */}
      <AuthenticatedSectionCard
        title="Sharing"
        description="Manage public or unlisted sharing for this conversation."
        sx={{ mt: 3 }}
      >
        <Stack direction="column" spacing={2}>
          <Box>
            <Typography variant="h6" gutterBottom>
              Sharing
            </Typography>
            {conversation.share_link_token ? (
              <Box>
                <Typography variant="body2" color="text.secondary">
                  Visibility: {formatVisibilityLabel(conversation.visibility)}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Expires: {conversation.share_link_expires_at ? formatDateTime(conversation.share_link_expires_at) : 'No expiration'}
                </Typography>
                <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
                  {conversation.share_link_password_required ? 'Password required' : 'No password required'}
                </Typography>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                  <GameTooltip title={`${window.location.origin}/share/conversation/${conversation.share_link_token}`}>
                    <Typography
                      variant="body2"
                      sx={{
                        flex: 1,
                        minWidth: 0,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {`${window.location.origin}/share/conversation/${conversation.share_link_token}`}
                    </Typography>
                  </GameTooltip>
                  <GameTooltip title="Copy share link">
                    <IconButton size="small" onClick={handleCopyShareLink}>
                      <ContentCopyIcon fontSize="small" />
                    </IconButton>
                  </GameTooltip>
                </Box>
              </Box>
            ) : (
              <Typography variant="body2" color="text.secondary">
                This conversation is private. Generate a share link to allow others to view it.
              </Typography>
            )}
          </Box>

          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            <GameButton variant="primary" size="sm" onClick={openShareDialog} disabled={shareLoading} agentId="share-open-dialog" agentAction="open">
              {conversation.share_link_token ? 'Update Share Settings' : 'Share Conversation'}
            </GameButton>
            {conversation.share_link_token && (
              <GameButton
                variant="secondary"
                size="sm"
                onClick={handleDisableShare}
                disabled={shareLoading}
                agentId="share-disable"
                agentAction="disable"
                sx={{ color: 'var(--game-error)', borderColor: 'var(--game-error)' }}
              >
                Disable Sharing
              </GameButton>
            )}
          </Stack>
        </Stack>
      </AuthenticatedSectionCard>
    </Box>
    <GameDialog compat
      open={shareDialogOpen}
      onClose={() => setShareDialogOpen(false)}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
          border: '1px solid var(--game-border-subtle)',
          borderRadius: 2,
        },
      }}
    >
      <DialogTitle
        sx={{
          fontFamily: 'var(--game-font-heading)',
          color: 'var(--game-text-primary)',
          textShadow: '0 0 12px var(--game-primary-glow)',
        }}
      >
        Share conversation
      </DialogTitle>
      <DialogContent>
        {shareError && (
          <Alert
            severity="error"
            sx={{
              mb: 2,
              bgcolor: 'rgba(255, 82, 82, 0.1)',
              border: '1px solid var(--game-error)',
              color: 'var(--game-text-secondary)',
              '& .MuiAlert-icon': { color: 'var(--game-error)' },
            }}
          >
            {shareError}
          </Alert>
        )}
        <FormControl
          fullWidth
          sx={{
            mb: 2,
            '& .MuiOutlinedInput-notchedOutline': { borderColor: 'var(--game-border-medium)' },
            '& .MuiInputLabel-root': { color: 'var(--game-text-muted)' },
            '& .MuiSelect-icon': { color: 'var(--game-primary)' },
          }}
        >
          <InputLabel id="share-visibility-label">Visibility</InputLabel>
          <Select
            labelId="share-visibility-label"
            value={shareForm.visibility}
            label="Visibility"
            onChange={(event) => setShareForm(prev => ({ ...prev, visibility: event.target.value as ConversationShareRequest['visibility'] }))}
          >
            <MenuItem value="unlisted">Unlisted (link only)</MenuItem>
            <MenuItem value="authenticated">Authenticated users</MenuItem>
            <MenuItem value="public">Public</MenuItem>
          </Select>
        </FormControl>
        <GameTextField
          label="Expires in (hours)"
          type="number"
          fullWidth
          value={shareForm.expires_in_hours ?? ''}
          onChange={(event) => {
            const value = parseInt(event.target.value, 10)
            setShareForm(prev => ({
              ...prev,
              expires_in_hours: Number.isNaN(value) ? undefined : value
            }))
          }}
          sx={{ mb: 2 }}
          inputProps={{ min: 1, max: 168 }}
          helperText="Leave empty for no expiration (up to 7 days)."
        />
        <GameTextField
          label="Password (optional)"
          type="password"
          fullWidth
          value={shareForm.password ?? ''}
          onChange={(event) => setShareForm(prev => ({ ...prev, password: event.target.value }))}
          helperText="Set a password to restrict access."
        />
      </DialogContent>
      <DialogActions sx={{ px: 3, pb: 2, gap: 1 }}>
        <GameButton variant="ghost" size="sm" onClick={() => setShareDialogOpen(false)} disabled={shareLoading} agentId="share-cancel" agentAction="cancel">
          Cancel
        </GameButton>
        <GameButton variant="primary" size="sm" onClick={handleShareSubmit} disabled={shareLoading} agentId="share-save" agentAction="save">
          {shareLoading ? 'Saving...' : 'Save'}
        </GameButton>
      </DialogActions>
    </GameDialog>
    
    {/* Debug Dialog - Shows all message data */}
    <GameDialog compat 
      open={debugMessageId !== null} 
      onClose={() => setDebugMessageId(null)} 
      maxWidth="md" 
      fullWidth
    >
      <DialogTitle>
        Debug: Message Data (ID: {debugMessageId})
      </DialogTitle>
      <DialogContent>
        {debugMessageId && loadedMessages && (() => {
          const message = loadedMessages.find(m => m.id === debugMessageId)
          if (!message) return <Typography>Message not found</Typography>
          
          return (
            <Box>
              <Typography variant="h6" gutterBottom>Database Fields</Typography>
              <Paper sx={{ p: 2, mb: 2, bgcolor: 'action.hover' }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace', fontSize: '0.85rem' }}>
                  {JSON.stringify({
                    id: message.id,
                    conversation_id: message.conversation_id,
                    role: message.role,
                    sender: message.sender,
                    sender_type: message.sender_type,
                    sender_id: message.sender_id,
                    created_at: message.created_at,
                    content_preview: message.content?.substring(0, 100) + '...',
                  }, null, 2)}
                </Typography>
              </Paper>
              
              <Typography variant="h6" gutterBottom>Metadata</Typography>
              <Paper sx={{ p: 2, mb: 2, bgcolor: message.metadata ? 'success.50' : 'error.50' }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace', fontSize: '0.85rem' }}>
                  {message.metadata ? JSON.stringify(message.metadata, null, 2) : 'No metadata'}
                </Typography>
              </Paper>
              
              {message.metadata?.routed_agent && (
                <>
                  <Typography variant="h6" gutterBottom sx={{ color: 'info.main' }}>
                    🔀 Routing Information
                  </Typography>
                  <Paper sx={{ p: 2, mb: 2, bgcolor: 'info.50' }}>
                    <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace', fontSize: '0.85rem' }}>
                      {JSON.stringify(message.metadata.routed_agent, null, 2)}
                    </Typography>
                  </Paper>
                </>
              )}
              
              {message.metadata?.tool_usage_details && (
                <>
                  <Typography variant="h6" gutterBottom sx={{ color: 'warning.main' }}>
                    🔧 Tool Usage
                  </Typography>
                  <Paper sx={{ p: 2, mb: 2, bgcolor: 'warning.50' }}>
                    <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace', fontSize: '0.85rem' }}>
                      {JSON.stringify(message.metadata.tool_usage_details, null, 2)}
                    </Typography>
                  </Paper>
                </>
              )}
              
              <Typography variant="h6" gutterBottom>Full Message Object</Typography>
              <Paper sx={{ p: 2, bgcolor: 'action.hover' }}>
                <Typography variant="body2" component="pre" sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace', fontSize: '0.75rem', maxHeight: '400px', overflow: 'auto' }}>
                  {JSON.stringify(message, null, 2)}
                </Typography>
              </Paper>
            </Box>
          )
        })()}
      </DialogContent>
      <DialogActions>
        <Button onClick={() => {
          const message = loadedMessages?.find(m => m.id === debugMessageId)
          if (message) {
            navigator.clipboard.writeText(JSON.stringify(message, null, 2))
            setCopyFeedback('Copied message data to clipboard!')
            setTimeout(() => setCopyFeedback(null), 2000)
          }
        }}>
          Copy JSON
        </Button>
        <Button onClick={() => setDebugMessageId(null)}>Close</Button>
      </DialogActions>
    </GameDialog>
    
    {/* Copy Feedback Snackbar */}
    <Snackbar
      open={!!copyFeedback}
      autoHideDuration={2000}
      onClose={() => setCopyFeedback(null)}
      message={copyFeedback}
    />
    </>
  )
}