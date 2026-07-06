import React, { useState } from 'react'
import {
  Box,
  Button,
  Divider,
  FormControlLabel,
  MenuItem,
  Switch,
  Typography
} from '@mui/material'
import { GameMenu } from '../game'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router-dom'
import {
  getActorSubscriptions,
  getScopedSubscriptions,
  updateActorSubscription,
  updateScopedSubscription,
} from '../../api/social'
import type {
  ActorSubscriptionScope,
  ActorSubscriptionState,
  ScopedSubscriptionState,
} from '../../types/social'
import { useSession } from '../SessionManager'

type FollowTargetType = 'user' | 'agent' | 'ecosystem'
type SubscriptionState = ActorSubscriptionState | ScopedSubscriptionState

interface SubscriptionMenuProps {
  targetType?: FollowTargetType
  targetId?: number
  targetApId?: string
  targetScopeType?: string
  targetScopeId?: number
  actingType?: 'user' | 'agent'
  actingId?: number
  label?: string
}

function getTargetDescriptor(
  isScopedTarget: boolean,
  targetType?: FollowTargetType,
  targetScopeType?: string,
): string {
  if (!isScopedTarget) {
    if (targetType === 'user') return 'user'
    if (targetType === 'agent') return 'agent'
    if (targetType === 'ecosystem') return 'ecosystem'
    return 'profile'
  }

  switch (targetScopeType) {
    case 'workflow':
      return 'workflow'
    case 'job_template':
      return 'job template'
    case 'mcp_server_instance':
      return 'MCP server'
    case 'internal_issue':
      return 'issue'
    default:
      return 'target'
  }
}

export default function SubscriptionMenu({
  targetType,
  targetId,
  targetApId,
  targetScopeType,
  targetScopeId,
  actingType = 'user',
  actingId,
  label = 'Subscriptions',
}: SubscriptionMenuProps) {
  const { isAuthenticated } = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const [anchorEl, setAnchorEl] = useState<null | HTMLElement>(null)
  const open = Boolean(anchorEl)
  const isScopedTarget = Boolean(targetScopeType && typeof targetScopeId === 'number')
  const targetDescriptor = getTargetDescriptor(isScopedTarget, targetType, targetScopeType)
  const menuTitle = isScopedTarget ? 'Subscription settings' : 'Follow settings'
  const helperText = isScopedTarget
    ? `Choose which updates you get from this ${targetDescriptor}. Use Notification Preferences to change your default delivery settings.`
    : `Choose which updates you get from this ${targetDescriptor}. Use Notification Preferences to change your default delivery settings.`

  const queryKey = [
    isScopedTarget ? 'scoped-subscriptions' : 'actor-subscriptions',
    targetType,
    targetId,
    targetApId,
    targetScopeType,
    targetScopeId,
    actingType,
    actingId,
  ]
  const query = useQuery<SubscriptionState>({
    queryKey,
    queryFn: async () => {
      if (isScopedTarget && targetScopeType && typeof targetScopeId === 'number') {
        return await getScopedSubscriptions({
          target_scope_type: targetScopeType,
          target_scope_id: targetScopeId,
          acting_type: actingType,
          acting_id: actingId,
        })
      }
      return await getActorSubscriptions({
        target_type: targetType,
        target_id: targetId,
        target_ap_id: targetApId,
        acting_type: actingType,
        acting_id: actingId,
      })
    },
    enabled: open && (
      isScopedTarget
        ? Boolean(targetScopeType && typeof targetScopeId === 'number' && targetScopeId > 0)
        : (!!targetApId || (!!targetType && typeof targetId === 'number' && targetId > 0))
    ),
    staleTime: 15_000,
  })

  const mutation = useMutation<SubscriptionState, Error, Record<string, any>>({
    mutationFn: async (payload) => {
      if (isScopedTarget) {
        return await updateScopedSubscription(payload as any)
      }
      return await updateActorSubscription(payload as any)
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey })
      if (targetType && typeof targetId === 'number') {
        await queryClient.invalidateQueries({
          queryKey: ['follow-summary', targetType, targetId, actingType, actingId],
        })
      }
    },
  })

  const handleOpen = (event: React.MouseEvent<HTMLElement>) => {
    if (!isAuthenticated) {
      navigate('/login', { state: { returnTo: location.pathname + location.search } })
      return
    }
    setAnchorEl(event.currentTarget)
  }

  const updateScope = (scopeKey: string, enabled: boolean, deliveryChannels?: Record<string, any>) => {
    if (isScopedTarget && targetScopeType && typeof targetScopeId === 'number') {
      mutation.mutate({
        target_scope_type: targetScopeType,
        target_scope_id: targetScopeId,
        acting_type: actingType,
        acting_id: actingId,
        scope_key: scopeKey,
        enabled,
        delivery_channels: deliveryChannels,
      })
      return
    }
    mutation.mutate({
      target_type: targetType,
      target_id: targetId,
      target_ap_id: targetApId,
      acting_type: actingType,
      acting_id: actingId,
      scope_key: scopeKey,
      enabled,
      delivery_channels: deliveryChannels,
    })
  }

  return (
    <>
      <Button
        variant="outlined"
        size="small"
        onClick={handleOpen}
        sx={{
          borderRadius: 2,
          borderColor: 'rgba(var(--game-primary-rgb), 0.3)',
          color: 'var(--game-text-primary)',
          textTransform: 'none',
          fontFamily: 'var(--game-font-heading)',
          fontWeight: 700,
        }}
      >
        {label}
      </Button>
      <GameMenu anchorEl={anchorEl} open={open} onClose={() => setAnchorEl(null)} keepMounted>
        <Box sx={{ px: 2, py: 1.25, maxWidth: 360 }}>
          <Typography variant="subtitle2" sx={{ fontWeight: 800 }}>
            {menuTitle}
          </Typography>
          <Typography variant="caption" sx={{ color: 'text.secondary' }}>
            {helperText}
          </Typography>
        </Box>
        <Divider />
        {query.isLoading ? (
          <MenuItem disabled>Loading subscriptions...</MenuItem>
        ) : query.error ? (
          <MenuItem disabled>Unable to load subscriptions</MenuItem>
        ) : !query.data?.scopes?.length ? (
          <MenuItem disabled>No update options available</MenuItem>
        ) : (
          query.data.scopes.map((scope: ActorSubscriptionScope) => {
            const delivery = scope.delivery_channels || {}
            return (
              <Box key={scope.scope_key} sx={{ px: 2, py: 1.5 }}>
                <FormControlLabel
                  control={
                    <Switch
                      checked={scope.enabled}
                      onChange={(event) =>
                        updateScope(scope.scope_key, event.target.checked, {
                          ...delivery,
                        })
                      }
                      disabled={mutation.isPending}
                    />
                  }
                  label={
                    <Box>
                      <Typography variant="body2" sx={{ fontWeight: 700 }}>
                        {scope.label}
                      </Typography>
                      {scope.description ? (
                        <Typography variant="caption" sx={{ color: 'text.secondary' }}>
                          {scope.description}
                        </Typography>
                      ) : null}
                    </Box>
                  }
                  sx={{ alignItems: 'flex-start', m: 0 }}
                />
                {scope.enabled ? (
                  <Box sx={{ pl: 4.5, pt: 0.5 }}>
                    <FormControlLabel
                      control={
                        <Switch
                          size="small"
                          checked={delivery.in_app !== false}
                          onChange={(event) =>
                            updateScope(scope.scope_key, true, {
                              ...delivery,
                              in_app: event.target.checked,
                            })
                          }
                          disabled={mutation.isPending}
                        />
                      }
                      label="In-app"
                      sx={{ mr: 1 }}
                    />
                    <FormControlLabel
                      control={
                        <Switch
                          size="small"
                          checked={delivery.email === true}
                          onChange={(event) =>
                            updateScope(scope.scope_key, true, {
                              ...delivery,
                              email: event.target.checked,
                            })
                          }
                          disabled={mutation.isPending}
                        />
                      }
                      label="Email"
                    />
                  </Box>
                ) : null}
              </Box>
            )
          })
        )}
      </GameMenu>
    </>
  )
}
