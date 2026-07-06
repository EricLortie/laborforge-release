import React, { useMemo, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import ChatIcon from '@mui/icons-material/Chat'
import AgentIcon from '@mui/icons-material/SmartToy'
import GlobeIcon from '@mui/icons-material/Public'
import HomeIcon from '@mui/icons-material/Home'
import LayersIcon from '@mui/icons-material/Layers'
import FlatIcon from '@mui/icons-material/FormatListBulleted'
import SearchIcon from '@mui/icons-material/Search'
import {
  Avatar,
  Box,
  Button,
  CircularProgress,
  Divider,
  IconButton,
  InputAdornment,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { useConversations } from '../../contexts/ConversationsContext'
import {
  useSidebarConversationsFeed,
  type GroupMode,
  type ScopeMode,
  type SidebarConvRow,
} from '../../hooks/useSidebarConversationsFeed'
import { formatMessageTime } from '../../utils/dateTime'
import { filterGroupedSections, filterSidebarConvRows } from '../../utils/sidebarConversationsFilter'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip, GameTooltip } from '../game'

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
 * SidebarConversationsList
 *
 * Messages panel rendered inside the main sidebar. Supports two scopes
 * ("this ecosystem" / "all ecosystems") and, in the all-ecosystems view,
 * optional grouping by ecosystem. Toggle state is persisted across surfaces
 * via the shared `useSidebarConversationsFeed` hook.
 */

// Sidebar uses dense relative ages — delegate to the canonical formatter
// so a future format change (e.g. adding "1m" / "now" distinction) ripples
// to every list-style chat surface in one place.
const formatTimeAgo = (dateString?: string | null): string =>
  formatMessageTime(dateString, 'relative')

interface SidebarConversationsListProps {
  onClose: () => void
}

export function SidebarConversationsList({ onClose }: SidebarConversationsListProps) {
  const theme = useTheme()
  const navigate = useNavigate()
  const { id: ecosystemId, slug: currentEcosystemSlug } = useEcosystem()
  const { unreadCount, refreshUnreadCount } = useConversations()

  const { rows, loading, scope, setScope, group, setGroup, grouped } =
    useSidebarConversationsFeed({ ecosystemId })

  const [search, setSearch] = useState('')
  const filteredRows = useMemo(() => filterSidebarConvRows(rows, search), [rows, search])
  const filteredGrouped = useMemo(
    () => (grouped ? filterGroupedSections(grouped, search) : null),
    [grouped, search]
  )

  const isUnread = (row: SidebarConvRow): boolean => {
    if (!row.lastAssistantMessageAt) return false
    if (!row.lastUserMessageAt) return true
    return new Date(row.lastAssistantMessageAt) > new Date(row.lastUserMessageAt)
  }

  const handleConversationClick = (row: SidebarConvRow) => {
    const ecoSlug = row.ecosystemSlug || currentEcosystemSlug
    if (!ecoSlug) return
    navigateWithIntent(navigate, `/ecosystem/${ecoSlug}/conversation/${row.slug || row.id}`)
    onClose()
    setTimeout(() => refreshUnreadCount(), 1000)
  }

  const handleViewAll = () => {
    if (!currentEcosystemSlug) return
    navigateWithIntent(navigate, `/ecosystem/${currentEcosystemSlug}/conversations`)
    onClose()
  }

  const renderRow = (row: SidebarConvRow, showEcosystem: boolean) => {
    const hasUnread = isUnread(row)
    const primaryLabel = row.title || row.agentName || 'Conversation'
    return (
      <ListItemButton
        key={row.id}
        onClick={() => handleConversationClick(row)}
        sx={{
          py: 1.5,
          px: 2,
          bgcolor: hasUnread ? alpha(theme.palette.primary.main, 0.05) : 'transparent',
          borderLeft: hasUnread
            ? `3px solid var(--game-warning, #FFD700)`
            : '3px solid transparent',
        }}
      >
        <ListItemIcon sx={{ minWidth: 44 }}>
          <Avatar
            sx={{
              width: 32,
              height: 32,
              bgcolor: alpha(theme.palette.primary.main, 0.15),
            }}
          >
            <AgentIcon sx={{ fontSize: 18, color: 'primary.main' }} />
          </Avatar>
        </ListItemIcon>
        <ListItemText
          primary={
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
              <Typography
                variant="body2"
                fontWeight={hasUnread ? 600 : 400}
                sx={{
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                  flex: 1,
                }}
              >
                {primaryLabel}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ ml: 1, flexShrink: 0 }}>
                {formatTimeAgo(row.lastActivityAt)}
              </Typography>
            </Box>
          }
          secondary={
            <Box component="span" sx={{ display: 'block' }}>
              {row.firstMessage ? (
                <Typography variant="body2" color="text.secondary" sx={previewLinesSx}>
                  {row.firstMessage}
                </Typography>
              ) : null}
              <Typography variant="caption" color="text.disabled" component="span" sx={{ display: 'block' }}>
                {[
                  row.agentName ? `with ${row.agentName}` : null,
                  showEcosystem && row.ecosystemName ? row.ecosystemName : null,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </Typography>
              {row.conversationSource ? (
                <Box component="span" sx={{ display: 'block', mt: 0.25 }}>
                  <GameChip
                    label={row.conversationSource.replace(/_/g, ' ')}
                    size="small"
                    variant="outlined"
                    sx={{ height: 18, fontSize: '0.6rem' }}
                  />
                </Box>
              ) : null}
            </Box>
          }
        />
        {hasUnread && (
          <Box
            sx={{
              width: 8,
              height: 8,
              borderRadius: '50%',
              bgcolor: 'var(--game-warning, #FFD700)',
              ml: 1,
            }}
          />
        )}
      </ListItemButton>
    )
  }

  const showEcosystemInRow = scope === 'all' && group === 'flat'

  const showNoMatches =
    !loading &&
    rows.length > 0 &&
    (grouped ? (filteredGrouped?.length ?? 0) === 0 : filteredRows.length === 0)

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          p: 2,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <IconButton onClick={onClose} size="small">
          <ArrowBackIcon />
        </IconButton>
        <ChatIcon sx={{ color: 'var(--game-primary, #00F0FF)' }} />
        <Typography variant="h6" fontWeight={600} sx={{ flex: 1 }}>
          Messages
        </Typography>
        {unreadCount > 0 && (
          <Box
            sx={{
              bgcolor: 'var(--game-warning, #FFD700)',
              color: '#000',
              borderRadius: '10px',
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
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
            <CircularProgress size={24} />
          </Box>
        ) : rows.length === 0 ? (
          <Box sx={{ textAlign: 'center', py: 6, px: 2 }}>
            <ChatIcon sx={{ fontSize: 40, color: 'text.disabled', mb: 1 }} />
            <Typography variant="body2" color="text.secondary">
              No conversations yet
            </Typography>
            <Typography variant="caption" color="text.disabled">
              {scope === 'all' ? 'Nothing across your ecosystems' : 'Start chatting with an agent'}
            </Typography>
          </Box>
        ) : showNoMatches ? (
          <Box sx={{ textAlign: 'center', py: 6, px: 2 }}>
            <SearchIcon sx={{ fontSize: 40, color: 'text.disabled', mb: 1 }} />
            <Typography variant="body2" color="text.secondary">
              No matches
            </Typography>
            <Typography variant="caption" color="text.disabled">
              Try a different word or clear the search box
            </Typography>
          </Box>
        ) : grouped ? (
          <Box>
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
                <List disablePadding>
                  {section.items.map((row, idx) => (
                    <React.Fragment key={row.id}>
                      {renderRow(row, false)}
                      {idx < section.items.length - 1 && <Divider />}
                    </React.Fragment>
                  ))}
                </List>
              </Box>
            ))}
          </Box>
        ) : (
          <List disablePadding>
            {filteredRows.map((row, index) => (
              <React.Fragment key={row.id}>
                {renderRow(row, showEcosystemInRow)}
                {index < filteredRows.length - 1 && <Divider />}
              </React.Fragment>
            ))}
          </List>
        )}
      </Box>

      {/* Footer */}
      <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
        <Button fullWidth variant="outlined" onClick={handleViewAll}>
          View All Conversations
        </Button>
      </Box>
    </Box>
  )
}
