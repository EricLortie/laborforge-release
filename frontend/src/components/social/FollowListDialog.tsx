import React from 'react'
import {
  Avatar,
  Box,
  Button,
  CircularProgress,
  DialogContent,
  DialogTitle,
  Divider,
  List,
  ListItemButton,
  ListItemAvatar,
  ListItemText,
  Typography
} from '@mui/material'
import { GameDialog } from '../game'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getFollowers, getFollowing } from '../../api/social'

type FollowTargetType = 'user' | 'agent' | 'ecosystem'

interface FollowListDialogProps {
  open: boolean
  mode: 'followers' | 'following'
  targetType: FollowTargetType
  targetId: number
  targetLabel: string
  onClose: () => void
}

export default function FollowListDialog({
  open,
  mode,
  targetType,
  targetId,
  targetLabel,
  onClose,
}: FollowListDialogProps) {
  const navigate = useNavigate()
  const query = useQuery({
    queryKey: ['follow-list', mode, targetType, targetId],
    queryFn: () =>
      mode === 'followers'
        ? getFollowers(targetType, targetId)
        : getFollowing(targetType, targetId),
    enabled: open && targetId > 0,
    staleTime: 15_000,
  })

  return (
    <GameDialog compat open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle sx={{ fontWeight: 800 }}>
        {mode === 'followers' ? 'Followers' : 'Following'}
        <Typography variant="body2" color="text.secondary">
          {targetLabel}
        </Typography>
      </DialogTitle>
      <DialogContent dividers>
        {query.isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
            <CircularProgress />
          </Box>
        ) : query.error ? (
          <Typography color="error">Failed to load list.</Typography>
        ) : !query.data?.items?.length ? (
          <Typography color="text.secondary">
            No {mode === 'followers' ? 'followers' : 'followed accounts'} yet.
          </Typography>
        ) : (
          <List disablePadding>
            {query.data.items.map((item, index) => (
              <React.Fragment key={`${item.actor.type}-${item.actor.id}-${index}`}>
                <ListItemButton
                  onClick={() => {
                    if (item.actor.url_path) {
                      navigate(item.actor.url_path)
                      onClose()
                    }
                  }}
                  disabled={!item.actor.url_path}
                  sx={{ borderRadius: 2 }}
                >
                  <ListItemAvatar>
                    <Avatar src={item.actor.avatar_url || undefined}>
                      {(item.actor.display_name || item.actor.preferred_username || '?').charAt(0)}
                    </Avatar>
                  </ListItemAvatar>
                  <ListItemText
                    primary={item.actor.display_name || item.actor.preferred_username || 'Unknown'}
                    secondary={
                      item.actor.ecosystem?.name
                        ? `${item.actor.type} · ${item.actor.ecosystem.name}`
                        : item.actor.type
                    }
                  />
                </ListItemButton>
                {index < query.data.items.length - 1 ? <Divider component="li" /> : null}
              </React.Fragment>
            ))}
          </List>
        )}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end', mt: 2 }}>
          <Button onClick={onClose}>Close</Button>
        </Box>
      </DialogContent>
    </GameDialog>
  )
}
