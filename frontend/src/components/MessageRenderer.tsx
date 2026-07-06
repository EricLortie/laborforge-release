import React from 'react'
import BookIcon from '@mui/icons-material/Book'
import DebugIcon from '@mui/icons-material/BugReport'
import ToolIcon from '@mui/icons-material/Build'
import CallSplitIcon from '@mui/icons-material/CallSplit'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import CodeIcon from '@mui/icons-material/Code'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import HourglassIcon from '@mui/icons-material/HourglassEmpty'
import InfoIcon from '@mui/icons-material/Info'
import LanguageIcon from '@mui/icons-material/Language'
import MicIcon from '@mui/icons-material/Mic'
import PersonIcon from '@mui/icons-material/Person'
import PlayIcon from '@mui/icons-material/PlayArrow'
import ReasoningIcon from '@mui/icons-material/Psychology'
import SearchIcon from '@mui/icons-material/Search'
import SystemIcon from '@mui/icons-material/Settings'
import BotIcon from '@mui/icons-material/SmartToy'
import VolumeIcon from '@mui/icons-material/VolumeUp'
import {
  AccordionDetails,
  AccordionSummary,
  Avatar,
  Box,
  Button,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Paper,
  Typography
} from '@mui/material'
import ReactMarkdown from 'react-markdown'
import { Message } from '../types/chat'
import { parseSpeakerPrefix } from '../utils/textUtils'
import { ArtifactRenderer } from './artifacts'
import FileUploadMessage from './chat/FileUploadMessage'
import MarkdownRenderer from './chat/MarkdownRenderer'
import UIResourceRenderer, { extractUIResourceMeta } from './chat/UIResourceRenderer'
import PaymentGateCard from './chat/PaymentGateCard'
import { useToolTriggerResolver } from '../contexts/UIActionContext'
import TypingPlaceholderFactory, { type TypingIndicatorStyle } from './chat/TypingPlaceholderVariants'
import { SpeakerBadge } from './common/EntityBadges'
import { VideoResponsePlayer } from './video'
import { VoiceMessage } from './voice'
import { GameAccordion, GameChip, GameDialog, GameTooltip } from './game'
import { formatMessageTime } from '../utils/dateTime'

interface MessageRendererProps {
  message: Message
  index: number
  typingIndicatorStyle?: TypingIndicatorStyle
  agentName?: string
  effectiveChatMode: string
  onReasoningClick: (reasoning: string) => void
  onToolUsageClick: (tool: string, status: string, result?: string, meta?: any) => void
  onRawResponseClick?: (rawResponse: string, hasToolUsage?: boolean, hasReasoning?: boolean, toolCount?: number, reasoningLength?: number) => void
  onToolUsageDetailsClick?: (toolDetails: any[]) => void
  // New props for dynamic sender labeling
  conversationType?: 'user_to_agent' | 'agent_to_agent' | 'system'
  participants?: Array<{
    type: 'user' | 'agent' | 'system'
    id: number
    name: string
    display_name?: string
  }>
  // Superadmin check for debug features
  isSuperadmin?: boolean
}

// Utility function to style @mentions in text
const styleMentions = (text: string): string => {
  // Replace @mentions with bold markdown syntax
  // Match @word or @word-with-hyphens (agent slugs)
  return text.replace(/@([a-zA-Z0-9_-]+)/g, '**@$1**')
}

export const MessageRenderer: React.FC<MessageRendererProps> = ({
  message,
  index,
  typingIndicatorStyle = 'dots_bubble',
  agentName,
  effectiveChatMode,
  onReasoningClick,
  onToolUsageClick,
  onRawResponseClick,
  onToolUsageDetailsClick,
  conversationType = 'user_to_agent',
  participants = [],
  isSuperadmin = false
}) => {
  const isUser = message.sender === 'user'
  const hasReasoning = message.hasReasoning || !!message.reasoning || !!message.reasoning_details

  // Platform tool-result → ui-hint synthesizer. When a tool result doesn't
  // ship its own `_meta.ui`, we consult the current agent's declared
  // `ui_components.triggers.tool_results_matching` to see if any
  // component opted in to render this tool's output. This is the
  // zero-tenant-code path: the chat surface synthesizes the hint based
  // on what the agent's manifest declared, without any tenant-side
  // wrapper server or special tool needing to attach the meta itself.
  const resolveToolTrigger = useToolTriggerResolver()
  // Check for tool usage - tool_usage_details can be an array (even if empty)
  // An empty array is truthy but we want to check if it has items
  const hasToolUsage = !!message.toolUsage || (message.tool_usage_details && Array.isArray(message.tool_usage_details) && message.tool_usage_details.length > 0)
  // Raw response includes reasoning for superadmins (debugging)
  const hasRawResponse = !!message.raw_response && isSuperadmin
  
  // Show tool icon for any tool usage (allows users to see when agent used tools)
  // All tool details are still available in the tool usage dialog
  const showToolUsage = hasToolUsage
  
  // Helper to safely get timestamp as number (handles Date, string, or number)
  const getTimestampId = (timestamp: any): number | string => {
    if (!timestamp) return 'no-id'
    if (timestamp instanceof Date) return timestamp.getTime()
    if (typeof timestamp === 'string') {
      const parsed = new Date(timestamp)
      return isNaN(parsed.getTime()) ? 'no-id' : parsed.getTime()
    }
    if (typeof timestamp === 'number') return timestamp
    return 'no-id'
  }
  
  // Debug: Log when icon should show
  if (showToolUsage && !isUser) {
    const messageId = message.id || getTimestampId(message.timestamp) || 'no-id'
    if (!window.__loggedToolIcon?.has(messageId)) {
      if (!window.__loggedToolIcon) window.__loggedToolIcon = new Set()
      window.__loggedToolIcon.add(messageId)
      console.log(`[MessageRenderer] Tool icon should be visible for message ${messageId}:`, {
        hasToolUsage,
        showToolUsage,
        tool_usage_details_count: message.tool_usage_details?.length || 0,
        has_toolUsage: !!message.toolUsage
      })
    }
  }
  
  // Pre-process user messages to make @mentions bold
  // Ensure displayText is always a string (handle objects, undefined, null, etc.)
  const messageText = typeof message.text === 'string' ? message.text : String(message.text || '')

  // Parse [Speaker]: prefixes from multi-agent conversations (like onboarding)
  // This extracts the speaker name for visual display as a badge
  const { speaker: parsedSpeaker, cleanText: cleanedText } = parseSpeakerPrefix(messageText)
  const displayText = isUser && cleanedText ? styleMentions(cleanedText) : cleanedText
  
  // DEBUG: Log tool usage detection (only once per message, not on every render)
  // Use a ref to track if we've logged this message ID to avoid spam
  const messageId = message.id || getTimestampId(message.timestamp)
  if (!isUser && messageId && !window.__loggedMessages?.has(messageId)) {
    if (!window.__loggedMessages) window.__loggedMessages = new Set()
    window.__loggedMessages.add(messageId)
    console.log(`[MessageRenderer] Agent message:`, {
      messageId,
      hasToolUsage,
      has_toolUsage_field: !!message.toolUsage,
      has_tool_usage_details_field: !!message.tool_usage_details,
      tool_usage_details_value: message.tool_usage_details,
      showToolUsage,
      message_keys: Object.keys(message)
    })
  }
  
  // Tool usage and debugging metadata
  // Note: Debug logs removed after fixing chat issues

  // Dynamic sender labeling logic
  const getSenderDisplay = () => {
    // PRIORITY 1: Check for @mention routing (routed_agent in metadata)
    if (!isUser && message.metadata?.routed_agent) {
      return message.metadata.routed_agent.agent_name || 'Agent'
    }
    
    // PRIORITY 2: If we have sender_info, use it
    if (message.sender_info) {
      return message.sender_info.display_name || message.sender_info.name || 'Unknown'
    }

    // PRIORITY 3: For agent-to-agent conversations, identify the sender
    if (conversationType === 'agent_to_agent') {
      // Find the participant that matches this message's sender
      const participant = participants.find(p => {
        if (message.sender === 'user') {
          return p.type === 'user'
        } else if (message.sender === 'agent') {
          return p.type === 'agent' && p.id === message.sender_info?.agent_id
        }
        return p.type === message.sender
      })
      
      if (participant) {
        return participant.display_name || participant.name
      }
    }

    // PRIORITY 4: Fallback to original logic
    if (isUser) {
      return 'You'
    } else if (message.sender === 'agent') {
      return agentName || 'Assistant'
    } else if (message.sender === 'system') {
      return 'System'
    }
    
    return 'Unknown'
  }

  const getSenderIcon = () => {
    if (message.sender_info?.type === 'system' || message.sender === 'system') {
      return <SystemIcon />
    } else if (isUser) {
      return <PersonIcon />
    } else {
      return <BotIcon />
    }
  }

  const getSenderColor = () => {
    if (message.sender_info?.type === 'system' || message.sender === 'system') {
      return 'var(--game-warning)'
    } else if (isUser) {
      return 'var(--game-primary)'
    } else {
      return 'var(--game-secondary)'
    }
  }

  const senderDisplay = getSenderDisplay()
  const senderIcon = getSenderIcon()
  const senderColor = getSenderColor()
  const isSharedTranscript = Boolean(message.metadata?.shared_transcript)
  const isSystemNote = Boolean(isSharedTranscript && (message.metadata as any)?.shared_system_note && (message.sender === 'system' || message.sender_info?.type === 'system'))
  const sharedToolNames: string[] = Array.isArray((message.metadata as any)?.shared_tool_names)
    ? ((message.metadata as any).shared_tool_names as any[]).map((t) => String(t)).filter(Boolean)
    : []

  return (
    <Box key={index} sx={{ mb: 1.5, display: 'flex', gap: 1.5 }}>
      <Avatar sx={{ bgcolor: senderColor, width: 32, height: 32 }}>
        {senderIcon}
      </Avatar>
      
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5, flexWrap: 'wrap' }}>
          <Typography variant="subtitle2" sx={{ fontWeight: 'bold' }}>
            {senderDisplay}
          </Typography>

          {/* Speaker Badge - Show in multi-agent conversations when [Speaker]: prefix is parsed */}
          {!isUser && parsedSpeaker && (
            <SpeakerBadge speaker={parsedSpeaker} size="small" />
          )}

          {/* Routing Badge - Show when message was routed via @mention */}
          {!isUser && message.metadata?.routed_agent && (
            <GameChip 
              label={`@${message.metadata.routed_agent.agent_slug}`}
              size="small"
              color="info"
              icon={<CallSplitIcon />}
              sx={{ height: 20, fontSize: '0.7rem' }}
            />
          )}
          
          {/* Voice Message Indicator - Show mic icon for messages sent via voice */}
          {isUser && (message.metadata?.is_voice_message || message.metadata?.content_type === 'voice') && (
            <GameChip
              label="Voice"
              size="small"
              color="default"
              icon={<MicIcon sx={{ fontSize: '0.9rem !important' }} />}
              sx={{
                height: 20,
                fontSize: '0.7rem',
                bgcolor: 'var(--game-surface-light)',
                color: 'var(--game-text-secondary)',
                '& .MuiChip-icon': { ml: 0.5 }
              }}
            />
          )}
          
          {/* Tool Usage Icon - Elegant placement next to name */}
          {showToolUsage && (
            <IconButton
              size="small"
              onClick={() => {
                if (message.tool_usage_details) {
                  onToolUsageDetailsClick?.(message.tool_usage_details)
                } else if (message.toolUsage) {
                  onToolUsageClick(
                    message.toolUsage.tool,
                    message.toolUsage.status,
                    message.toolUsage.result,
                    message.toolUsage.meta
                  )
                }
              }}
              title="View Tool Usage Details"
            >
              <ToolIcon fontSize="small" />
            </IconButton>
          )}

          {/* Shared transcript: tool-use badge (even when details are redacted) */}
          {isSharedTranscript && sharedToolNames.length > 0 && (
            <GameTooltip title={sharedToolNames.join(', ')}>
              <GameChip
                label={`Tools (${sharedToolNames.length})`}
                size="small"
                variant="outlined"
                icon={<ToolIcon fontSize="small" />}
                sx={{ height: 22, fontSize: '0.7rem' }}
              />
            </GameTooltip>
          )}
          
          {message.timestamp && (
            <Typography variant="caption" color="text.secondary">
              {formatMessageTime(message.timestamp as string | Date, 'chat')}
            </Typography>
          )}
          
          {/* Raw Response Icon (Superadmin Only) - Includes Reasoning */}
          {hasRawResponse && (
            <IconButton
              size="small"
              onClick={() => onRawResponseClick?.(
                message.raw_response || '', 
                !!message.tool_usage_details?.length,
                !!message.reasoning_details,
                message.tool_usage_details?.length || 0,
                message.reasoning_details?.length || 0,
                message.reasoning_details || '',
                message.debug_context?.full_prompt || '',
                message.debug_context?.user_input || '',
                message.debug_context?.conversation_history || [],
                message.debug_context?.memory_context || '',
                message.debug_context?.available_tools || [],
                message.debug_context?.input_timestamp || '',
                message.tool_usage_details || []
              )}
              sx={{ ml: 'auto' }}
              title="View Raw Response (Includes Reasoning)"
            >
              <DebugIcon fontSize="small" />
            </IconButton>
          )}
        </Box>
        
        <Paper sx={{
          p: 1.25,
          backgroundImage: 'none',
          bgcolor: isUser
            ? 'var(--game-primary-dim)'
            : (isSystemNote ? 'var(--game-warning-glow)' : 'var(--game-surface-medium)'),
          color: isUser ? '#0a0a0f' : 'var(--game-text-primary)',
          border: isUser ? 'none' : '1px solid',
          borderColor: isSystemNote ? 'var(--game-warning)' : 'var(--game-border-subtle)',
          borderStyle: isSystemNote ? 'dashed' : 'solid',
          borderRadius: 'var(--game-radius-md)',
          // Allow chat bubbles to use full available width
          // Remove any default margins/padding from children
          '& > *': {
            marginTop: 0,
            marginBottom: 0,
            '&:first-of-type': { marginTop: 0 },
            '&:last-child': { marginBottom: 0 }
          }
        }}>
          {/* Voice Message Component */}
          {message.content_type === 'voice' ? (
            <VoiceMessage
              message={message}
              isUser={isUser}
              onPlay={() => {}}
              onPause={() => {}}
              onStop={() => {}}
            />
          ) : message.metadata?.video_id ? (
            /* Video Response Player - shows video generated by agent */
            <>
              {/* Show text response first */}
              {displayText && (
                <Box sx={{ mb: 0.75 }}>
                  <MarkdownRenderer 
                    content={displayText} 
                    source={isUser ? 'user' : 'llm'}
                  />
                </Box>
              )}
              {/* Then show video */}
              <VideoResponsePlayer
                videoId={message.metadata.video_id}
                videoUrl={message.metadata.video_url}
                thumbnailUrl={message.metadata.thumbnail_url}
                status={message.metadata.video_status}
                autoPlay={false}
              />
            </>
          ) : message.content_type === 'file_upload' ? (
            <FileUploadMessage
              files={message.metadata?.files || []}
              onFileReady={(fileId) => {
                console.log('File ready:', fileId);
              }}
              onFileError={(fileId, error) => {
                console.log('File error:', fileId, error);
              }}
            />
          ) : (
            <Box sx={{ 
              // Let markdown handle all formatting - don't add pre-wrap
              fontFamily: 'inherit',
              // Ensure no extra spacing from container
              '& > *': {
                marginTop: 0,
                marginBottom: 0,
                '&:first-of-type': { marginTop: 0 },
                '&:last-child': { marginBottom: 0 }
              }
            }}>
              {message.metadata && (message.metadata as any).toolExecuting ? (
                // Show tool executing message (with or without content)
                <>
                  {displayText && (
                    <MarkdownRenderer 
                      content={displayText || ''} 
                      source={isUser ? 'user' : 'llm'}
                    />
                  )}
                  {/* System message showing tool execution - animated indicator */}
                  <Box sx={{ mt: displayText ? 1 : 0, mb: 1 }}>
                    <Typography 
                      variant="caption" 
                      color="text.secondary"
                      sx={{ 
                        display: 'flex',
                        alignItems: 'center',
                        gap: 0.5,
                        textAlign: 'left',
                        // Subtle pulsing animation for the text
                        animation: 'pulse 2s ease-in-out infinite',
                        '@keyframes pulse': {
                          '0%, 100%': { opacity: 0.7 },
                          '50%': { opacity: 1 }
                        }
                      }}
                    >
                      <Box
                        component="span"
                        sx={{
                          display: 'inline-flex',
                          alignItems: 'center',
                          gap: '3px',
                          mr: 0.5
                        }}
                      >
                        {/* Animated dots */}
                        {[0, 1, 2].map((i) => (
                          <Box
                            key={i}
                            sx={{
                              width: 4,
                              height: 4,
                              borderRadius: '50%',
                              bgcolor: 'text.secondary',
                              animation: 'bounce 1.4s ease-in-out infinite',
                              animationDelay: `${i * 0.16}s`,
                              '@keyframes bounce': {
                                '0%, 80%, 100%': { 
                                  transform: 'scale(0.6)',
                                  opacity: 0.5
                                },
                                '40%': { 
                                  transform: 'scale(1)',
                                  opacity: 1
                                }
                              }
                            }}
                          />
                        ))}
                      </Box>
                      {(message.metadata as any).toolExecuting.message || `Executing ${(message.metadata as any).toolExecuting.tool_name}`}
                    </Typography>
                  </Box>
                </>
              ) : message.metadata && (message.metadata as any).placeholder && !displayText ? (
                // Regular placeholder without tool executing
                <TypingPlaceholderFactory 
                  style={typingIndicatorStyle} 
                  agentName={agentName || 'Assistant'} 
                />
              ) : (
                <>
                  {/* Detect if this is scratchpad content (structured output) */}
                  {(() => {
                    const isScratchpadContent = message.metadata?.scratchpad || 
                                             message.metadata?.structured_output ||
                                             (displayText?.trim().startsWith('{') && displayText?.includes('"content"'));
                    
                    // Determine source: tool results are 'tool', user is 'user', agent is 'llm'
                    const source = isUser ? 'user' : 
                                 (isScratchpadContent || message.metadata?.tool_result) ? 'tool' : 'llm';
                    
                    return (
                      <MarkdownRenderer 
                        content={displayText || ''} 
                        source={source}
                      />
                    );
                  })()}
                </>
              )}
              {/* Inline audio status for agent messages */}
              {message.sender === 'agent' && (message as any).isAudioPending && (
                <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 1, ml: 1, color: 'text.secondary' }}>
                  <HourglassIcon fontSize="small" />
                  <Typography variant="caption">Preparing audio…</Typography>
                </Box>
              )}
              {message.sender === 'agent' && (message as any).isAudioPlaying && (
                <Box sx={{ display: 'inline-flex', alignItems: 'center', gap: 1, ml: 1, color: 'text.secondary' }}>
                  <VolumeIcon fontSize="small" />
                  <Typography variant="caption">Playing</Typography>
                </Box>
              )}
            </Box>
          )}
          
          {/* MCP Apps UI Resources (SEP-1865 / MCP-UI).
              Tools can return `_meta.ui.resourceUri = "ui://server/component"`
              pointing at a sandboxed UI component. We render each detected
              resource here, below the text and before artifacts, so the
              chat stays scroll-readable even when the UI panel is tall. */}
          {!isUser && (() => {
            // Tool results arrive serialized as JSON strings on both
            // `toolUsage.result` and `tool_usage_details[i].tool_output`.
            // We parse each candidate defensively (strings may be empty or
            // non-JSON for some tool paths) and then check for `_meta.ui`.
            const parseMaybeJson = (value: unknown): Record<string, any> | null => {
              if (value == null) return null
              if (typeof value === 'object') return value as Record<string, any>
              if (typeof value !== 'string') return null
              const trimmed = value.trim()
              if (!trimmed || (trimmed[0] !== '{' && trimmed[0] !== '[')) return null
              try {
                const parsed = JSON.parse(trimmed)
                return parsed && typeof parsed === 'object' ? parsed : null
              } catch {
                return null
              }
            }

            // Tool results can arrive in multiple shapes depending on which
            // layer passed them through:
            //   - Already-parsed tool dict (has `_meta.ui`)
            //   - MCP CallToolResult: { content: [{type: 'text', text: '{...}'}], ... }
            //   - The text block itself as a string
            // Unwrap the content-array form one level deeper if needed.
            const unwrapMcpContent = (obj: Record<string, any>): Record<string, any> => {
              const content = obj?.content
              if (!Array.isArray(content) || content.length === 0) return obj
              const first = content[0]
              if (first?.type === 'text' && typeof first.text === 'string') {
                const inner = parseMaybeJson(first.text)
                if (inner) return inner
              }
              return obj
            }

            const uiMetas: Array<{ key: string; meta: ReturnType<typeof extractUIResourceMeta> }> = []
            const keyFor = (m: NonNullable<ReturnType<typeof extractUIResourceMeta>>, prefix: string) =>
              `${prefix}-${m.resourceUri ?? 'inline'}-${m.content?.mimeType ?? m.mimeType ?? 'html'}`

            // Pull a tool call's source descriptor from a usage-details
            // entry so the trigger resolver can match against it. Tool
            // calls carry the tool_name at the top level; the source MCP
            // server may live in the per-call `meta` blob when available.
            const callContextFor = (detail: any): { mcp_server?: string; tool_name?: string } => {
              const meta = detail?.meta && typeof detail.meta === 'object' ? detail.meta : {}
              return {
                tool_name:
                  typeof detail?.tool_name === 'string'
                    ? detail.tool_name
                    : typeof meta.tool_name === 'string'
                      ? meta.tool_name
                      : undefined,
                mcp_server:
                  typeof meta.mcp_server === 'string'
                    ? meta.mcp_server
                    : typeof meta.server_name === 'string'
                      ? meta.server_name
                      : typeof detail?.mcp_server === 'string'
                        ? detail.mcp_server
                        : undefined,
              }
            }

            // Synthesize a meta from the agent's ui_components triggers
            // when the tool result didn't ship its own _meta.ui. The
            // synthesized meta is structurally identical to what
            // extractUIResourceMeta would produce.
            const triggerMeta = (call: { mcp_server?: string; tool_name?: string }):
              ReturnType<typeof extractUIResourceMeta> => {
              const uri = resolveToolTrigger(call)
              if (!uri) return null
              return { resourceUri: uri }
            }

            if (message.toolUsage?.result) {
              const parsed = parseMaybeJson(message.toolUsage.result)
              if (parsed) {
                const m =
                  extractUIResourceMeta(unwrapMcpContent(parsed)) ||
                  triggerMeta(callContextFor(message.toolUsage))
                if (m) uiMetas.push({ key: keyFor(m, 'toolUsage'), meta: m })
              }
            }

            if (Array.isArray(message.tool_usage_details)) {
              message.tool_usage_details.forEach((detail: any, idx: number) => {
                const parsed = parseMaybeJson(detail?.tool_output)
                const explicit = parsed
                  ? extractUIResourceMeta(unwrapMcpContent(parsed))
                  : null
                const m = explicit || triggerMeta(callContextFor(detail))
                if (m) uiMetas.push({ key: keyFor(m, `detail-${idx}`), meta: m })
              })
            }

            if (uiMetas.length === 0) return null
            return (
              <Box sx={{ mt: 1 }}>
                {uiMetas.map(({ key, meta }) => (
                  <UIResourceRenderer key={key} uiMeta={meta} />
                ))}
              </Box>
            )
          })()}

          {/* Structured Output Artifacts (Phase 3 - v0.10.1) */}
          {!isUser && message.artifacts && message.artifacts.length > 0 && (
            <Box sx={{ mt: 1 }}>
              <ArtifactRenderer artifacts={message.artifacts} />
            </Box>
          )}

          {/* Pay-gate cards. v1 launches in placeholder_only mode where
              each card is purely informational; Phase 2 turns on
              Continue/Cancel routing to the acknowledge / cancel REST
              endpoints. */}
          {!isUser && message.payment_gates && message.payment_gates.length > 0 && (
            <Box sx={{ mt: 1 }}>
              {message.payment_gates.map((gate, idx) => (
                <PaymentGateCard
                  key={gate.request_id || `payment-gate-${idx}`}
                  gate={gate}
                />
              ))}
            </Box>
          )}
        </Paper>
      </Box>
    </Box>
  )
} 