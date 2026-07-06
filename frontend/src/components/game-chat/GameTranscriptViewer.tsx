import { useCallback, useMemo, useState } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import {
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  List,
  ListItem,
  ListItemText,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import type { SharedConversationResponse } from '../../api'
import { GameButton, GameChip, GameDialog, GameTooltip } from '../game'
import { mapSharedApiMessagesToGameMessages } from '../../utils/sharedConversationMapping'
import { formatDateTime, formatDateTimeCompact } from '../../utils/dateTime'
import { emitNavigationIntent, navigateWithIntent } from '../../utils/navigationLoading'
import { Link as RouterLink, useNavigate } from 'react-router-dom'
import { GameMessageList } from './GameMessageList'

export interface GameTranscriptMetaBarProps {
  visibilityLabel: string
  createdAt?: string | null
  messageCount: number
}

const chipSx = {
  borderColor: 'var(--game-border-medium)',
  color: 'var(--game-text-secondary)',
  fontFamily: 'var(--game-font-body)',
  maxWidth: { xs: '100%', sm: 'none' },
  '& .MuiChip-label': {
    display: 'block',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    whiteSpace: 'nowrap',
  },
} as const

/**
 * Visibility / stats row for shared transcripts — matches game chat chrome (chips, primary accents).
 */
export function GameTranscriptMetaBar({
  visibilityLabel,
  createdAt,
  messageCount,
}: GameTranscriptMetaBarProps) {
  const theme = useTheme()
  const compact = useMediaQuery(theme.breakpoints.down('md'))

  const createdFull = createdAt ? formatDateTime(createdAt) : 'Unknown'
  const createdShown = createdAt
    ? compact
      ? formatDateTimeCompact(createdAt)
      : formatDateTime(createdAt)
    : 'Unknown'

  const visibilityChipLabel = compact ? visibilityLabel : `Visibility: ${visibilityLabel}`

  return (
    <Box
      sx={{
        display: 'flex',
        gap: 0.75,
        flexWrap: 'wrap',
        alignItems: 'center',
        py: 0.25,
        px: 0,
      }}
    >
      {compact ? (
        <GameTooltip title={`Visibility: ${visibilityLabel}`}>
          <GameChip size="small" label={visibilityChipLabel} variant="outlined" sx={chipSx} />
        </GameTooltip>
      ) : (
        <GameChip size="small" label={visibilityChipLabel} variant="outlined" sx={chipSx} />
      )}
      {compact && createdAt ? (
        <GameTooltip title={createdFull}>
          <GameChip size="small" label={`Created: ${createdShown}`} variant="outlined" sx={chipSx} />
        </GameTooltip>
      ) : (
        <GameChip size="small" label={`Created: ${createdShown}`} variant="outlined" sx={chipSx} />
      )}
      <GameChip
        size="small"
        label={`${messageCount} message${messageCount === 1 ? '' : 's'} · view-only`}
        variant="outlined"
        sx={{
          borderColor: 'var(--game-primary-dim)',
          color: 'var(--game-primary)',
          fontFamily: 'var(--game-font-body)',
          maxWidth: { xs: '100%', sm: 'none' },
        }}
      />
    </Box>
  )
}

export interface GameTranscriptViewerProps {
  data: SharedConversationResponse
  visibilityLabel: string
}

/**
 * Read-only transcript surface using GameMessageList + GameAgentHeader for parity with workspace chat styling.
 */
export function GameTranscriptViewer({ data, visibilityLabel }: GameTranscriptViewerProps) {
  const navigate = useNavigate()
  const messages = useMemo(() => mapSharedApiMessagesToGameMessages(data.messages || []), [data.messages])
  const [toolDialogOpen, setToolDialogOpen] = useState(false)
  const [toolDialogRows, setToolDialogRows] = useState<
    Array<{ tool_name?: string; tool_input?: string; tool_output?: string; status?: string }>
  >([])

  const handleToolUsageClick = useCallback((details: unknown) => {
    const rows = Array.isArray(details)
      ? (details as Array<{ tool_name?: string; tool_input?: string; tool_output?: string; status?: string }>)
      : []
    setToolDialogRows(rows)
    setToolDialogOpen(true)
  }, [])

  const showInlineArtifacts = useMemo(
    () =>
      messages.some(
        (m) =>
          Array.isArray(m.metadata?.artifacts) && (m.metadata!.artifacts as unknown[]).length > 0
      ),
    [messages]
  )

  const agentName =
    String(data.agent?.name || (data.conversation as { agent_name?: string }).agent_name || 'Agent')

  const messageCount = messages.length

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', flex: { md: 1 }, minHeight: { md: 0 }, gap: 0 }}>
      <Box
        sx={{
          display: 'flex',
          flexDirection: { xs: 'column', lg: 'row' },
          alignItems: { lg: 'center' },
          justifyContent: 'space-between',
          gap: { xs: 1, lg: 1.5 },
          mb: 1,
          flexShrink: 0,
        }}
      >
        <GameTranscriptMetaBar
          visibilityLabel={visibilityLabel}
          createdAt={data.conversation.created_at as string | undefined}
          messageCount={messageCount}
        />
        <Box
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            gap: 1,
            flexShrink: 0,
          }}
        >
          <GameButton
            variant="secondary"
            size="sm"
            startIcon={<ChatIcon sx={{ fontSize: 16 }} />}
            onClick={() => navigateWithIntent(navigate, '/discover/conversations')}
            agentId="transcript-browse-shared"
            agentAction="navigate"
          >
            Browse shared
          </GameButton>
          <Typography
            component="span"
            variant="caption"
            sx={{
              fontFamily: 'var(--game-font-body)',
              color: 'var(--game-text-secondary)',
            }}
          >
            <RouterLink
              to="/discover"
              onClick={() => emitNavigationIntent()}
              style={{
                color: 'var(--game-primary)',
                textDecoration: 'underline',
                textUnderlineOffset: '2px',
              }}
              data-agent-id="transcript-discover-home"
              data-agent-action="navigate"
            >
              Discover
            </RouterLink>
          </Typography>
        </Box>
      </Box>

      <Box
        sx={{
          mt: 0.75,
          borderRadius: 2,
          border: '1px solid var(--game-border-subtle)',
          background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.45))',
          // Desktop (md+): fill the remaining height of the full-height page —
          // the conversation is the point, so it gets the room.
          // Mobile: an explicit tall-but-bounded height so the page flows as one
          // document (single scroll), leaving the dock + heartbeat footer to sit
          // naturally below instead of being overlapped by a full-height child.
          flex: { md: 1 },
          height: { xs: '60vh', md: 'auto' },
          minHeight: { md: 320 },
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
        }}
      >
        <GameMessageList
          messages={messages}
          agentName={agentName}
          showToolUsage
          onToolUsageClick={handleToolUsageClick}
          showInlineArtifacts={showInlineArtifacts}
          isStreaming={false}
          isSuperadmin={false}
          messageBubbleProps={{ showFeedback: false }}
          emptyState={
            <Typography sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}>
              No messages in this transcript.
            </Typography>
          }
        />
      </Box>

      <Typography
        variant="caption"
        component="p"
        sx={{ mt: 1.25, mb: 0, color: 'var(--game-text-muted)', lineHeight: 1.45 }}
      >
        Read-only link — reply in the workspace.
      </Typography>

      <GameDialog compat
        open={toolDialogOpen}
        onClose={() => setToolDialogOpen(false)}
        fullWidth
        maxWidth="sm"
        PaperProps={{
          sx: {
            border: '1px solid var(--game-border-medium)',
            background: 'var(--game-surface-dark, #0a1929)',
            color: 'var(--game-text-primary)',
          },
        }}
      >
        <DialogTitle sx={{ fontFamily: 'var(--game-font-heading)' }}>Tools referenced</DialogTitle>
        <DialogContent>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 2, fontFamily: 'var(--game-font-body)' }}>
            {toolDialogRows.some((r) => r.tool_output || r.tool_input)
              ? 'Truncated tool input/output may appear when the host exposes it on shared links. Full logs remain in the workspace.'
              : 'Shared links may list tool names only. Inputs, outputs, and full logs stay in the workspace unless the host exposes truncated fields.'}
          </Typography>
          {toolDialogRows.length === 0 ? (
            <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}>
              No tool details for this message.
            </Typography>
          ) : (
            <List dense disablePadding>
              {toolDialogRows.map((row, i) => (
                <ListItem key={`${row.tool_name ?? 'tool'}-${i}`} sx={{ px: 0, alignItems: 'flex-start' }}>
                  <ListItemText
                    primary={row.tool_name || `Tool ${i + 1}`}
                    secondary={
                      [row.status && `Status: ${row.status}`, row.tool_input && `In: ${row.tool_input}`, row.tool_output && `Out: ${row.tool_output}`]
                        .filter(Boolean)
                        .join(' · ') || undefined
                    }
                    primaryTypographyProps={{
                      sx: { fontFamily: 'var(--game-font-body)', color: 'var(--game-text-primary)' },
                    }}
                    secondaryTypographyProps={{
                      sx: {
                        fontFamily: 'var(--game-font-body)',
                        color: 'var(--game-text-muted)',
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                      },
                    }}
                  />
                </ListItem>
              ))}
            </List>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button
            onClick={() => setToolDialogOpen(false)}
            variant="outlined"
            sx={{
              color: 'var(--game-primary)',
              borderColor: 'var(--game-primary-dim)',
              fontFamily: 'var(--game-font-body)',
            }}
          >
            Close
          </Button>
        </DialogActions>
      </GameDialog>
    </Box>
  )
}
