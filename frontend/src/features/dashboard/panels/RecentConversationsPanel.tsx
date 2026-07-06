import React from 'react'
import ChatBubbleIcon from '@mui/icons-material/ChatBubble'
import MessageIcon from '@mui/icons-material/Message'
import PersonIcon from '@mui/icons-material/Person'
import {
  Avatar,
  Box,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography
} from '@mui/material'
import { GameAlert, GameChip, GamePanel } from '../../../components/game'
import { formatRelativeTime } from '../../../utils/dateUtils'
import { PanelProps } from '../orchestrator/types'
import { formatNumber } from '../utils/formatters'
/**
 * Recent Conversations Panel
 *
 * Shows the most recently updated conversations in the ecosystem.
 * Ecosystem scope only. Uses the shared GamePanel shell + the canonical
 * relative-time formatter (no bespoke Card / local time helper).
 */
export const RecentConversationsPanel: React.FC<PanelProps> = ({ data, scope }) => {
  const { density } = scope

  const conversations = (data.recentConversations ?? []).slice(0, density === 'summary' ? 7 : 10)

  if (conversations.length === 0) {
    return (
      <GamePanel
        title="Recent Conversations"
        icon={<ChatBubbleIcon />}
        variant="default"
        glowColor="var(--game-primary)"
        agentId="recent-conversations-panel"
        agentSection="conversations"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <GameAlert severity="info" variant="standard">
            No conversations yet — start a conversation with an agent.
          </GameAlert>
        </Box>
      </GamePanel>
    )
  }

  return (
    <GamePanel
      title="Recent Conversations"
      icon={<ChatBubbleIcon />}
      variant="default"
      glowColor="var(--game-primary)"
      agentId="recent-conversations-panel"
      agentSection="conversations"
      actions={<GameChip label={`${conversations.length} active`} size="small" variant="outlined" />}
    >
      <TableContainer sx={{ maxHeight: 400 }}>
        <Table size="small" stickyHeader>
          <TableHead>
            <TableRow>
              <TableCell sx={{ fontWeight: 600 }}>Conversation</TableCell>
              <TableCell sx={{ fontWeight: 600 }}>Agent</TableCell>
              <TableCell sx={{ fontWeight: 600 }}>Creator</TableCell>
              <TableCell align="right" sx={{ fontWeight: 600 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 0.5 }}>
                  <MessageIcon sx={{ fontSize: 16 }} />
                  <span>Messages</span>
                </Box>
              </TableCell>
              <TableCell align="right" sx={{ fontWeight: 600 }}>Updated</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {conversations.map((conv: any) => (
              <TableRow key={conv.conversation_id} hover sx={{ cursor: 'pointer' }}>
                <TableCell>
                  <Typography
                    variant="body2"
                    sx={{
                      fontWeight: 500,
                      maxWidth: 200,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap'
                    }}
                  >
                    {conv.title}
                  </Typography>
                </TableCell>
                <TableCell>
                  <Stack direction="row" spacing={0.5} alignItems="center">
                    <Avatar
                      sx={{
                        width: 24,
                        height: 24,
                        bgcolor: 'secondary.main',
                        fontSize: '0.75rem'
                      }}
                    >
                      {conv.agent_name.charAt(0).toUpperCase()}
                    </Avatar>
                    <Typography variant="body2" sx={{ fontSize: '0.875rem' }}>
                      {conv.agent_name}
                    </Typography>
                  </Stack>
                </TableCell>
                <TableCell>
                  <GameChip
                    icon={<PersonIcon sx={{ fontSize: 14 }} />}
                    label={conv.created_by}
                    size="small"
                    variant="outlined"
                    sx={{ fontSize: '0.75rem', height: 24 }}
                  />
                </TableCell>
                <TableCell align="right">
                  <GameChip
                    label={formatNumber(conv.message_count || 0)}
                    size="small"
                    color={conv.message_count > 0 ? 'primary' : 'default'}
                    sx={{ fontWeight: 600, minWidth: 40 }}
                  />
                </TableCell>
                <TableCell align="right">
                  <Typography variant="caption" color="text.secondary">
                    {conv.updated_at ? formatRelativeTime(conv.updated_at) : 'Unknown'}
                  </Typography>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
    </GamePanel>
  )
}
