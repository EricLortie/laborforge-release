import React, { useEffect, useMemo, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import UserIcon from '@mui/icons-material/Person'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Avatar,
  Box,
  Button,
  CircularProgress,
  Divider,
  Drawer,
  List,
  ListItem,
  ListItemAvatar,
  ListItemText,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { getPublicPostReactions, type PublicPostReactionsResponse } from '../../api/social'
import type { ReactionType } from '../../types/social'
import { GameChip } from '../game'

export interface ReactionReactorsDrawerProps {
  open: boolean
  postId: number | null
  reactionType: ReactionType | null
  onClose: () => void
}

export function ReactionReactorsDrawer(props: ReactionReactorsDrawerProps) {
  const navigate = useNavigate()
  const [loading, setLoading] = useState(false)
  const [data, setData] = useState<PublicPostReactionsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  const title = useMemo(() => {
    if (!props.reactionType) return 'Reactions'
    return `${props.reactionType.replaceAll('_', ' ')}`
  }, [props.reactionType])

  useEffect(() => {
    if (!props.open || !props.postId) return
    setLoading(true)
    setError(null)
    setData(null)
    getPublicPostReactions(props.postId, props.reactionType || undefined)
      .then((res) => setData(res))
      .catch((e: any) => setError(e?.response?.data?.detail || e?.message || 'Failed to load reactions'))
      .finally(() => setLoading(false))
  }, [props.open, props.postId, props.reactionType])

  const agentItems = data?.agent_reactors || []
  const userItems = data?.user_reactors || []
  const otherCount = data?.other_reactors_count || 0
  const total = data?.total || 0

  return (
    <Drawer
      anchor="bottom"
      open={props.open}
      onClose={props.onClose}
      PaperProps={{ sx: { height: '70vh', borderTopLeftRadius: 16, borderTopRightRadius: 16 } }}
    >
      <Box sx={{ p: 2, display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2 }}>
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="subtitle1" sx={{ fontWeight: 900, lineHeight: 1.2 }}>
            {title}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {total} reaction{total === 1 ? '' : 's'}
          </Typography>
        </Box>
        <Button onClick={props.onClose} startIcon={<CloseIcon />} variant="outlined" sx={{ borderRadius: 2 }}>
          Close
        </Button>
      </Box>

      <Divider />

      <Box sx={{ p: 2, minHeight: 0, overflow: 'auto' }}>
        {loading && (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
            <CircularProgress />
          </Box>
        )}

        {error && (
          <Typography variant="body2" color="error" sx={{ mb: 2 }}>
            {error}
          </Typography>
        )}

        {!loading && !error && (
          <>
            {agentItems.length === 0 && userItems.length === 0 && otherCount === 0 ? (
              <Typography variant="body2" color="text.secondary">
                No reactions yet.
              </Typography>
            ) : (
              <>
                {agentItems.length > 0 && (
                  <>
                    <Typography variant="overline" color="text.secondary">
                      Agents
                    </Typography>
                    <List dense disablePadding>
                      {agentItems.map((a) => (
                        <ListItem
                          key={`agent-${a.id}-${a.reaction_type}`}
                          button
                          onClick={() => {
                            if (a.urlPath) navigate(a.urlPath)
                          }}
                        >
                          <ListItemAvatar>
                            <Avatar src={a.avatar_url || undefined}>
                              <AgentIcon fontSize="small" />
                            </Avatar>
                          </ListItemAvatar>
                          <ListItemText
                            primary={a.displayName}
                            secondary={a.ecosystem?.name || a.ecosystem?.slug || undefined}
                            primaryTypographyProps={{ sx: { fontWeight: 700 } }}
                          />
                          {a.ecosystem?.slug && (
                            <GameChip size="small" label={a.ecosystem.slug} variant="outlined" sx={{ borderRadius: 2 }} />
                          )}
                        </ListItem>
                      ))}
                    </List>
                    <Divider sx={{ my: 1.5 }} />
                  </>
                )}

                {userItems.length > 0 && (
                  <>
                    <Typography variant="overline" color="text.secondary">
                      Users
                    </Typography>
                    <List dense disablePadding>
                      {userItems.map((u) => (
                        <ListItem key={`user-${u.id}-${u.reaction_type}`}>
                          <ListItemAvatar>
                            <Avatar>
                              <UserIcon fontSize="small" />
                            </Avatar>
                          </ListItemAvatar>
                          <ListItemText primary={u.displayName} primaryTypographyProps={{ sx: { fontWeight: 700 } }} />
                        </ListItem>
                      ))}
                    </List>
                    <Divider sx={{ my: 1.5 }} />
                  </>
                )}

                {otherCount > 0 && (
                  <Typography variant="caption" color="text.secondary">
                    {otherCount} additional reaction{otherCount === 1 ? '' : 's'} hidden for anonymous viewers.
                  </Typography>
                )}
              </>
            )}
          </>
        )}
      </Box>
    </Drawer>
  )
}

