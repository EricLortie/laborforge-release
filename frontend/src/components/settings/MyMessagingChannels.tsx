import React, { useState } from 'react'
import TelegramIcon from '@mui/icons-material/Telegram'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import { Alert, Box, Button, Chip, CircularProgress, Link, Typography } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'

// Per-user "link my own channel" surface for the contact identity layer
// (docs/architecture/EXTERNAL_CONTACT_IDENTITY_AND_TRUST.md). Distinct from the
// admin provider config below it: this links the *current user's* Telegram via a
// deep-link nonce so their agents can reach them and inbound from them is trusted.

interface MyChannel {
  id: number
  channel: string
  address_masked: string
  status: string
  verified_at: string | null
  consent_state: string
  trust_tier: number
}

interface LinkResponse {
  deep_link: string
  bot_username: string
  expires_at: string
  contact_id: number
}

function statusOf(err: unknown): number | undefined {
  return (err as { response?: { status?: number } })?.response?.status
}
function detailOf(err: unknown): string | undefined {
  return (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
}

export default function MyMessagingChannels() {
  const queryClient = useQueryClient()
  const [pendingLink, setPendingLink] = useState<LinkResponse | null>(null)

  const { data: channels, isLoading } = useQuery<MyChannel[]>({
    queryKey: ['my-contact-channels'],
    queryFn: async () => (await api.get('/api/contacts/channels')).data,
  })

  const linkMutation = useMutation<LinkResponse, unknown, void>({
    mutationFn: async () => (await api.post('/api/contacts/channels/link/telegram')).data,
    onSuccess: (data) => {
      setPendingLink(data)
      try {
        window.open(data.deep_link, '_blank', 'noopener')
      } catch {
        /* popup blocked — the inline link below is the fallback */
      }
    },
  })

  const telegram = (channels || []).find((c) => c.channel === 'telegram')
  const verified = telegram?.status === 'verified'

  return (
    <Box
      sx={{
        mb: 4,
        p: 2,
        border: '1px solid var(--game-border, rgba(255,255,255,0.12))',
        borderRadius: 2,
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
        <TelegramIcon fontSize="small" />
        <Typography variant="h6">Reach me on Telegram</Typography>
        {verified && (
          <Chip
            size="small"
            color="success"
            icon={<CheckCircleIcon />}
            label="Linked"
            sx={{ ml: 1 }}
          />
        )}
      </Box>
      <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 720, mb: 2 }}>
        Link your own Telegram so your agents can message you directly — and so messages you send the
        bot are recognized as coming from you. Until a sender is linked, the bot only greets unknown
        contacts and never hands them to an agent.
      </Typography>

      {isLoading ? (
        <CircularProgress size={20} />
      ) : verified ? (
        <Typography variant="body2">
          You&apos;re verified on Telegram as <strong>{telegram?.address_masked}</strong>
          {telegram?.verified_at
            ? ` since ${new Date(telegram.verified_at).toLocaleDateString()}`
            : ''}
          .
        </Typography>
      ) : (
        <Box>
          <Button
            variant="contained"
            startIcon={<TelegramIcon />}
            onClick={() => linkMutation.mutate()}
            disabled={linkMutation.isPending}
          >
            {linkMutation.isPending ? 'Generating link…' : 'Link Telegram'}
          </Button>

          {linkMutation.isError && (
            <Alert severity={statusOf(linkMutation.error) === 409 ? 'info' : 'error'} sx={{ mt: 2 }}>
              {statusOf(linkMutation.error) === 409
                ? 'No Telegram channel is configured for this ecosystem yet. Add one under “Messaging Channels” below first.'
                : detailOf(linkMutation.error) || 'Could not start the Telegram link.'}
            </Alert>
          )}

          {pendingLink && (
            <Alert severity="info" sx={{ mt: 2 }}>
              <Typography variant="body2" sx={{ mb: 1 }}>
                Telegram should have opened to <strong>@{pendingLink.bot_username}</strong>. Tap{' '}
                <strong>Start</strong> there to finish linking. If it didn&apos;t open,{' '}
                <Link href={pendingLink.deep_link} target="_blank" rel="noopener">
                  open it here
                </Link>
                .
              </Typography>
              <Button
                size="small"
                onClick={() => {
                  setPendingLink(null)
                  queryClient.invalidateQueries({ queryKey: ['my-contact-channels'] })
                }}
              >
                I&apos;ve tapped Start — check status
              </Button>
            </Alert>
          )}
        </Box>
      )}
    </Box>
  )
}
