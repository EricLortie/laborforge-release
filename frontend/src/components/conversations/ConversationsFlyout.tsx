import React, { useMemo, useState } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import CloseIcon from '@mui/icons-material/Close'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import SearchIcon from '@mui/icons-material/Search'
import GlobeIcon from '@mui/icons-material/Public'
import HomeIcon from '@mui/icons-material/Home'
import LayersIcon from '@mui/icons-material/Layers'
import FlatIcon from '@mui/icons-material/FormatListBulleted'
import {
  Box,
  Button,
  CircularProgress,
  Divider,
  IconButton,
  InputAdornment,
  SwipeableDrawer,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { useConversations } from '../../contexts/ConversationsContext'
import {
  useSidebarConversationsFeed,
  type GroupMode,
  type ScopeMode,
  type SidebarConvRow,
} from '../../hooks/useSidebarConversationsFeed'
import { filterGroupedSections, filterSidebarConvRows } from '../../utils/sidebarConversationsFilter'
import { useEcosystem } from '../EcosystemProvider'
import { GameTooltip } from '../game'

const previewLinesSx = {
  mt: 0.25,
  display: '-webkit-box',
  WebkitLineClamp: 3,
  WebkitBoxOrient: 'vertical' as const,
  overflow: 'hidden',
  wordBreak: 'break-word' as const,
  lineHeight: 1.35,
}

/**
 * ConversationsFlyout
 *
 * Mobile bottom-sheet counterpart to SidebarConversationsList. Same data +
 * toggle state (via the shared hook) so the user sees the same view across
 * desktop and mobile surfaces.
 */

interface ConversationsFlyoutProps {
  open: boolean
  onClose: () => void
}

const formatTimeAgo = (dateString?: string | null): string => {
  if (!dateString) return ''
  const date = new Date(dateString)
  const diffMs = Date.now() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)
  if (diffMins < 1) return 'Just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  return date.toLocaleDateString()
}

export const ConversationsFlyout: React.FC<ConversationsFlyoutProps> = ({ open, onClose }) => {
  const theme = useTheme()
  const navigate = useNavigate()
  const { id: ecosystemId, slug: currentEcosystemSlug } = useEcosystem()
  const { unreadCount, refreshUnreadCount } = useConversations()

  const { rows, loading, scope, setScope, group, setGroup, grouped } =
    useSidebarConversationsFeed({ ecosystemId, enabled: open })

  const [search, setSearch] = useState('')
  const filteredRows = useMemo(() => filterSidebarConvRows(rows, search), [rows, search])
  const filteredGrouped = useMemo(
    () => (grouped ? filterGroupedSections(grouped, search) : null),
    [grouped, search]
  )

  const showNoMatches =
    !loading &&
    rows.length > 0 &&
    (grouped ? (filteredGrouped?.length ?? 0) === 0 : filteredRows.length === 0)

  const handleViewAll = () => {
    if (!currentEcosystemSlug) return
    navigateWithIntent(navigate, `/ecosystem/${currentEcosystemSlug}/conversations`)
    onClose()
  }

  const handleConversationClick = (row: SidebarConvRow) => {
    const ecoSlug = row.ecosystemSlug || currentEcosystemSlug
    if (!ecoSlug) return
    navigateWithIntent(navigate, `/ecosystem/${ecoSlug}/conversation/${row.slug || row.id}`)
    onClose()
    setTimeout(() => refreshUnreadCount(), 1000)
  }

  const isUnread = (row: SidebarConvRow): boolean => {
    if (!row.lastAssistantMessageAt) return false
    if (!row.lastUserMessageAt) return true
    return new Date(row.lastAssistantMessageAt) > new Date(row.lastUserMessageAt)
  }

  const renderRow = (row: SidebarConvRow, showEcosystem: boolean) => {
    const hasUnread = isUnread(row)
    return (
      <Box
        key={row.id}
        onClick={() => handleConversationClick(row)}
        sx={{
          p: 2,
          cursor: 'pointer',
          bgcolor: hasUnread ? alpha(theme.palette.primary.main, 0.05) : 'transparent',
          borderLeft: hasUnread
            ? `3px solid var(--game-warning, #FFD700)`
            : '3px solid transparent',
          transition: theme.transitions.create(['background-color', 'border-color']),
          '&:hover': {
            bgcolor: alpha(theme.palette.primary.main, 0.1),
          },
        }}
      >
        <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'flex-start' }}>
          <Box
            sx={{
              width: 40,
              height: 40,
              borderRadius: '50%',
              bgcolor: alpha(theme.palette.primary.main, 0.15),
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              flexShrink: 0,
            }}
          >
            <SmartToyIcon sx={{ fontSize: 20, color: 'primary.main' }} />
          </Box>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 0.5 }}>
              <Typography
                variant="subtitle2"
                fontWeight={hasUnread ? 700 : 500}
                sx={{
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {row.title || row.agentName || 'Conversation'}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ flexShrink: 0, ml: 1 }}>
                {formatTimeAgo(row.lastActivityAt)}
              </Typography>
            </Box>
            {row.firstMessage && (
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{
                  ...previewLinesSx,
                  fontWeight: hasUnread ? 500 : 400,
                }}
              >
                {row.firstMessage}
              </Typography>
            )}
            <Typography variant="caption" color="text.disabled">
              {[
                row.agentName ? `with ${row.agentName}` : null,
                showEcosystem && row.ecosystemName ? row.ecosystemName : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Typography>
          </Box>
          {hasUnread && (
            <Box
              sx={{
                width: 8,
                height: 8,
                borderRadius: '50%',
                bgcolor: 'var(--game-warning, #FFD700)',
                flexShrink: 0,
                alignSelf: 'center',
              }}
            />
          )}
        </Box>
      </Box>
    )
  }

  const showEcosystemInRow = scope === 'all' && group === 'flat'

  return (
    <SwipeableDrawer
      anchor="bottom"
      open={open}
      onClose={onClose}
      onOpen={() => {}}
      disableSwipeToOpen
      sx={{
        '& .MuiDrawer-paper': {
          height: { xs: '85vh', sm: '70vh' },
          maxHeight: '85vh',
          borderTopLeftRadius: 16,
          borderTopRightRadius: 16,
          bgcolor: 'background.paper',
          pb: 'max(16px, var(--safe-area-inset-bottom))',
        },
      }}
    >
      {/* Swipe indicator */}
      <Box
        sx={{
          position: 'absolute',
          top: 8,
          left: '50%',
          transform: 'translateX(-50%)',
          width: 40,
          height: 4,
          bgcolor: 'divider',
          borderRadius: 2,
          zIndex: 1,
        }}
      />

      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          p: 2,
          pt: 3,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <ChatIcon sx={{ color: 'primary.main' }} />
          <Typography variant="h6" fontWeight={600}>
            Messages
          </Typography>
          {unreadCount > 0 && (
            <Box
              sx={{
                bgcolor: 'var(--game-warning, #FFD700)',
                color: '#000',
                borderRadius: '12px',
                px: 1,
                py: 0.25,
                fontSize: '0.75rem',
                fontWeight: 600,
              }}
            >
              {unreadCount}
            </Box>
          )}
        </Box>

        <IconButton onClick={onClose} size="small">
          <CloseIcon />
        </IconButton>
      </Box>

      {/* Controls */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          px: 2,
          py: 1,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <ToggleButtonGroup
          size="small"
          exclusive
          value={scope}
          onChange={(_, v: ScopeMode | null) => v && setScope(v)}
          aria-label="Conversation scope"
        >
          <ToggleButton value="this" aria-label="This ecosystem">
            <GameTooltip title="This ecosystem">
              <HomeIcon fontSize="small" />
            </GameTooltip>
          </ToggleButton>
          <ToggleButton value="all" aria-label="All ecosystems">
            <GameTooltip title="All ecosystems">
              <GlobeIcon fontSize="small" />
            </GameTooltip>
          </ToggleButton>
        </ToggleButtonGroup>

        {scope === 'all' && (
          <ToggleButtonGroup
            size="small"
            exclusive
            value={group}
            onChange={(_, v: GroupMode | null) => v && setGroup(v)}
            aria-label="Grouping"
          >
            <ToggleButton value="flat" aria-label="Flat by time">
              <GameTooltip title="Flat by time">
                <FlatIcon fontSize="small" />
              </GameTooltip>
            </ToggleButton>
            <ToggleButton value="by-ecosystem" aria-label="Group by ecosystem">
              <GameTooltip title="Group by ecosystem">
                <LayersIcon fontSize="small" />
              </GameTooltip>
            </ToggleButton>
          </ToggleButtonGroup>
        )}
      </Box>

      <Box sx={{ px: 2, pb: 1 }}>
        <TextField
          size="small"
          fullWidth
          placeholder="Search loaded chats"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          inputProps={{ 'aria-label': 'Search conversations in list' }}
          helperText="This list only — open View all for full history and server search."
          FormHelperTextProps={{ sx: { mx: 0, mt: 0.5 } }}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="small" color="action" />
              </InputAdornment>
            ),
          }}
        />
      </Box>

      {/* Conversation List */}
      <Box sx={{ flex: 1, overflow: 'auto' }}>
        {loading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', py: 4 }}>
            <CircularProgress />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ textAlign: 'center', py: 8 }}>
            <ChatIcon sx={{ fontSize: 48, color: 'text.disabled', mb: 2 }} />
            <Typography variant="h6" color="text.secondary" gutterBottom>
              No conversations
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {scope === 'all'
                ? 'Nothing across your ecosystems yet.'
                : 'Start chatting with an agent to see your conversations here.'}
            </Typography>
          </Box>
        ) : showNoMatches ? (
          <Box sx={{ textAlign: 'center', py: 6, px: 2 }}>
            <SearchIcon sx={{ fontSize: 48, color: 'text.disabled', mb: 2 }} />
            <Typography variant="h6" color="text.secondary" gutterBottom>
              No matches
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Try a different word or clear the search box
            </Typography>
          </Box>
        ) : grouped ? (
          <>
            {(filteredGrouped ?? []).map((section) => (
              <Box key={section.ecosystemId}>
                <Box
                  sx={{
                    position: 'sticky',
                    top: 0,
                    zIndex: 1,
                    bgcolor: theme.palette.background.paper,
                    px: 2,
                    py: 0.5,
                    borderBottom: 1,
                    borderColor: 'divider',
                  }}
                >
                  <Typography
                    variant="caption"
                    sx={{
                      color:
                        section.ecosystemId === ecosystemId
                          ? 'var(--game-primary, #00F0FF)'
                          : 'text.secondary',
                      textTransform: 'uppercase',
                      letterSpacing: 0.5,
                      fontWeight: 600,
                    }}
                  >
                    {section.ecosystemName}
                    {section.ecosystemId === ecosystemId ? ' · current' : ''}
                  </Typography>
                </Box>
                {section.items.map((row, idx) => (
                  <React.Fragment key={row.id}>
                    {renderRow(row, false)}
                    {idx < section.items.length - 1 && <Divider />}
                  </React.Fragment>
                ))}
              </Box>
            ))}
          </>
        ) : (
          <>
            {filteredRows.map((row, index) => (
              <React.Fragment key={row.id}>
                {renderRow(row, showEcosystemInRow)}
                {index < filteredRows.length - 1 && <Divider />}
              </React.Fragment>
            ))}
          </>
        )}
      </Box>

      {/* Footer: View All Button */}
      {rows.length > 0 && (
        <>
          <Divider />
          <Box sx={{ p: 2 }}>
            <Button
              fullWidth
              variant="outlined"
              onClick={handleViewAll}
              sx={{
                borderRadius: 2,
                py: 1.5,
                fontWeight: 600,
              }}
            >
              View All Conversations
            </Button>
          </Box>
        </>
      )}
    </SwipeableDrawer>
  )
}
