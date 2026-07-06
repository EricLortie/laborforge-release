import React, { useEffect, useMemo, useState } from 'react'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import DeleteIcon from '@mui/icons-material/Delete'
import SendIcon from '@mui/icons-material/Send'
import { Box, Typography } from '@mui/material'
import {
  getEcosystemInvites,
  inviteUserToEcosystem,
  resendEcosystemInvite,
  revokeEcosystemInvite,
} from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { useToast } from '../components/ToastContext'
import { GameAlert, GameButton } from '../components/game'
import {
  SchemaList,
  type ListContext,
  type ListEditorConfig,
  type ListSchema,
} from '../components/authenticated'

interface PendingInvite {
  id: number
  email: string
  created_at: string
  expires_at: string
  accepted: boolean
  invite_link?: string
}

/**
 * Ecosystem invites admin. Route-gated by `<ProtectedRoute requireAdmin>`
 * (superusers bypass) - no in-component redirect. SchemaList engine; all calls
 * go through the ecosystem-scoped `api` client.
 */
export default function EcosystemAdminInvitesPage() {
  const { slug, name: ecosystemName } = useEcosystem()
  const { showToast } = useToast()
  const [invites, setInvites] = useState<PendingInvite[]>([])
  const [loading, setLoading] = useState(false)
  const [inviteLoading, setInviteLoading] = useState(false)
  const [lastInviteLink, setLastInviteLink] = useState<string | null>(null)

  const fetchInvites = async () => {
    setLoading(true)
    try {
      const res = await getEcosystemInvites(slug)
      setInvites((res.data || []) as PendingInvite[])
    } catch {
      showToast('Failed to load invites', 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchInvites()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug])

  const sendInvite = async (email: string) => {
    setInviteLoading(true)
    try {
      const res = await inviteUserToEcosystem(slug, email)
      if (res.data?.invite_link) setLastInviteLink(res.data.invite_link)
      showToast(
        res.data?.email_sent === false
          ? 'Invite created (email not sent). Copy the link below.'
          : 'Invite created',
        res.data?.email_sent === false ? 'warning' : 'success',
      )
      fetchInvites()
    } catch {
      showToast('Failed to send invite', 'error')
    } finally {
      setInviteLoading(false)
    }
  }

  const revokeInvite = async (id: number) => {
    try {
      await revokeEcosystemInvite(slug, id)
      showToast('Invite revoked', 'success')
      fetchInvites()
    } catch {
      showToast('Failed to revoke invite', 'error')
    }
  }

  const resendInvite = async (id: number) => {
    try {
      const res = await resendEcosystemInvite(slug, id)
      if (res.data?.invite_link) setLastInviteLink(res.data.invite_link)
      showToast(
        res.data?.email_sent === false
          ? 'Invite link regenerated (email not sent). Copy the link below.'
          : 'Invite resent',
        res.data?.email_sent === false ? 'warning' : 'success',
      )
    } catch {
      showToast('Failed to resend invite', 'error')
    }
  }

  const copyToClipboard = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      showToast('Copied invite link', 'success')
    } catch {
      showToast('Copy failed. Please copy manually.', 'error')
    }
  }

  const schema: ListSchema<PendingInvite> = useMemo(
    () => ({
      entity: 'invite',
      getRowKey: (r) => r.id,
      columns: [
        { key: 'email', label: 'Email', sortable: true },
        { key: 'created_at', label: 'Sent', type: 'datetime', sortable: true },
        { key: 'expires_at', label: 'Expires', type: 'datetime', sortable: true },
        { key: 'accepted', label: 'Accepted', type: 'boolean', align: 'center' },
      ],
      search: { placeholder: 'Search invites...', fields: [(r) => r.email] },
      filters: [
        {
          key: 'accepted',
          label: 'Status',
          options: [
            { value: 'pending', label: 'Pending' },
            { value: 'accepted', label: 'Accepted' },
          ],
          predicate: (r, v) => (v === 'accepted' ? r.accepted : !r.accepted),
        },
      ],
      sort: { default: { key: 'created_at', dir: 'desc' } },
      pagination: { pageSize: 10 },
      rowActions: [
        {
          id: 'resend',
          label: 'Resend',
          icon: <SendIcon fontSize="small" />,
          visibleWhen: (r) => !r.accepted,
          onClick: (r) => resendInvite(r.id),
        },
        {
          id: 'revoke',
          label: 'Revoke',
          icon: <DeleteIcon fontSize="small" />,
          destructive: true,
          visibleWhen: (r) => !r.accepted,
          confirm: {
            title: 'Revoke Invite',
            message: (r) => `Revoke the invite for ${r.email}?`,
            confirmLabel: 'Revoke',
          },
          onClick: (r) => revokeInvite(r.id),
        },
      ],
      emptyMessage: 'No pending invites',
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  )

  const editor: ListEditorConfig<PendingInvite> = useMemo(
    () => ({
      schema: {
        sections: [
          {
            id: 'invite',
            label: 'Invite',
            fields: [
              {
                name: 'email',
                label: 'Email',
                fieldType: 'text',
                required: true,
                placeholder: 'person@example.org',
              },
            ],
          },
        ],
      },
      initialValues: () => ({ email: '' }),
      onSubmit: async (values) => {
        await sendInvite(String(values.email ?? '').trim())
      },
      createLabel: 'Invite User',
      submitLabel: 'Send Invite',
      title: () => 'Invite User',
      loading: inviteLoading,
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [inviteLoading],
  )

  const context: ListContext<PendingInvite> = useMemo(
    () => ({ entity: null, mode: 'view', ecosystemSlug: slug }),
    [slug],
  )

  return (
    <Box sx={{ p: 3 }}>
      <Typography
        variant="h4"
        sx={{ mb: 2, color: 'var(--game-text-primary)', fontFamily: 'var(--game-font-heading)' }}
      >
        Pending Invites for {ecosystemName}
      </Typography>

      {lastInviteLink && (
        <GameAlert
          severity="info"
          sx={{ mb: 2 }}
          action={
            <GameButton
              size="sm"
              variant="ghost"
              startIcon={<ContentCopyIcon fontSize="small" />}
              onClick={() => copyToClipboard(lastInviteLink)}
            >
              Copy link
            </GameButton>
          }
        >
          Invite link ready: {lastInviteLink}
        </GameAlert>
      )}

      <SchemaList
        schema={schema}
        context={context}
        rows={invites}
        loading={loading}
        editor={editor}
      />
    </Box>
  )
}
