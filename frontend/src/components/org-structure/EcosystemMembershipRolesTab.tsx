/**
 * EcosystemMembershipRolesTab
 *
 * Thin management surface for ecosystem membership roles.  Pairs with
 * the existing EcosystemOrgStructureTab in the Organization tab strip on
 * PublicEcosystemPage.  The authenticated admin pages are slated for a
 * broader refactor — this component is deliberately small and mirrors
 * the org-roles tab shape so the two move together when that happens.
 *
 * Shows system access roles + ecosystem-scoped access roles merged (via the
 * /api/org/membership-roles endpoint which cascades for us). System
 * rows are read-only for non-superusers; custom ecosystem rows can be
 * created, edited, and deleted.
 */

import React from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import LockIcon from '@mui/icons-material/Lock'
import {
  Alert,
  Box,
  Button,
  DialogActions,
  DialogContent,
  DialogTitle,
  IconButton,
  MenuItem,
  Stack,
  TextField,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createMembershipRole,
  deleteMembershipRole,
  listMembershipRoles,
  updateMembershipRole,
  type AccessTier,
  type MembershipRole,
  type MembershipRoleCreateRequest,
  type MembershipRoleUpdateRequest,
} from '../../api/membershipRoles'
import { useSession } from '../SessionManager'
import { GameCard, GameDialog, GameTooltip } from '../game'
import { MembershipBadge } from '../discovery/MembershipBadge'

const ACCESS_TIERS: AccessTier[] = ['owner', 'admin', 'member', 'viewer']

interface EcosystemMembershipRolesTabProps {
  ecosystemSlug: string
  ecosystemId: number
  isAdmin?: boolean
}

interface EditState {
  mode: 'create' | 'edit'
  role?: MembershipRole
  form: {
    slug: string
    display_name: string
    description: string
    access_tier: AccessTier
    badge_color: string
    badge_icon: string
    sort_order: number
  }
}

function blankForm(): EditState['form'] {
  return {
    slug: '',
    display_name: '',
    description: '',
    access_tier: 'member',
    badge_color: 'default',
    badge_icon: '',
    sort_order: 100,
  }
}

export function EcosystemMembershipRolesTab({
  ecosystemId,
  isAdmin = false,
}: EcosystemMembershipRolesTabProps) {
  const queryClient = useQueryClient()
  const { user } = useSession()
  const isSuperuser = Boolean(user?.is_superuser)

  const { data: roles, isLoading, error } = useQuery({
    queryKey: ['membership-roles', ecosystemId],
    queryFn: () => listMembershipRoles(ecosystemId),
    enabled: Boolean(ecosystemId),
  })

  const [edit, setEdit] = React.useState<EditState | null>(null)
  const [confirmDelete, setConfirmDelete] = React.useState<MembershipRole | null>(null)

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ['membership-roles', ecosystemId] })

  const createMutation = useMutation({
    mutationFn: (payload: MembershipRoleCreateRequest) => createMembershipRole(payload, ecosystemId),
    onSuccess: () => {
      invalidate()
      setEdit(null)
    },
  })

  const updateMutation = useMutation({
    mutationFn: ({ slug, payload }: { slug: string; payload: MembershipRoleUpdateRequest }) =>
      updateMembershipRole(slug, payload, ecosystemId),
    onSuccess: () => {
      invalidate()
      setEdit(null)
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (slug: string) => deleteMembershipRole(slug, ecosystemId),
    onSuccess: () => {
      invalidate()
      setConfirmDelete(null)
    },
  })

  const canMutate = isAdmin || isSuperuser

  if (isLoading) {
    return <Typography sx={{ p: 2 }}>Loading membership roles…</Typography>
  }
  if (error) {
    return (
      <Alert severity="error" sx={{ m: 2 }}>
        Failed to load membership roles.
      </Alert>
    )
  }

  const sorted = [...(roles ?? [])].sort(
    (a, b) => a.sort_order - b.sort_order || a.slug.localeCompare(b.slug),
  )

  const handleSubmit = () => {
    if (!edit) return
    const { form, mode, role } = edit
    const payload: MembershipRoleCreateRequest = {
      slug: form.slug.trim(),
      display_name: form.display_name.trim(),
      description: form.description.trim() || null,
      access_tier: form.access_tier,
      badge_color: form.badge_color.trim() || 'default',
      badge_icon: form.badge_icon.trim() || null,
      sort_order: Number(form.sort_order) || 100,
    }
    if (mode === 'create') {
      createMutation.mutate(payload)
    } else if (role) {
      const update: MembershipRoleUpdateRequest = { ...payload }
      delete (update as Record<string, unknown>).slug
      updateMutation.mutate({ slug: role.slug, payload: update })
    }
  }

  const openCreate = () => setEdit({ mode: 'create', form: blankForm() })
  const openEdit = (role: MembershipRole) =>
    setEdit({
      mode: 'edit',
      role,
      form: {
        slug: role.slug,
        display_name: role.display_name,
        description: role.description ?? '',
        access_tier: role.access_tier,
        badge_color: role.badge_color || 'default',
        badge_icon: role.badge_icon ?? '',
        sort_order: role.sort_order,
      },
    })

  return (
    <Stack spacing={2}>
      <Stack direction="row" alignItems="center" justifyContent="space-between">
        <Typography variant="h6">Access role definitions</Typography>
        {canMutate && (
          <Button
            startIcon={<AddIcon />}
            variant="contained"
            size="small"
            onClick={openCreate}
          >
            New role
          </Button>
        )}
      </Stack>

      <Typography variant="body2" color="text.secondary">
        These define access tiers and badges for human members. They are not the
        current member list; public member/community context appears in the
        ecosystem overview. System roles are locked for non-superusers, while
        ecosystem-scoped roles can be managed by admins.
      </Typography>

      <Stack spacing={1.5}>
        {sorted.map((role) => {
          const locked = role.is_system && !isSuperuser
          return (
            <GameCard key={`${role.ecosystem_id}-${role.slug}`} variant="default" size="sm" sx={{ p: 1.5 }}>
              <Stack direction="row" alignItems="center" spacing={2}>
                <Box sx={{ minWidth: 140 }}>
                  <MembershipBadge
                    roleInfo={{
                      slug: role.slug,
                      display_name: role.display_name,
                      access_tier: role.access_tier,
                      badge_color: role.badge_color,
                      badge_icon: role.badge_icon ?? undefined,
                    }}
                    showLabel
                    size="small"
                  />
                </Box>
                <Stack sx={{ flex: 1, minWidth: 0 }}>
                  <Stack direction="row" spacing={1} alignItems="center">
                    <Typography sx={{ fontWeight: 600 }}>{role.slug}</Typography>
                    {role.is_system && (
                      <GameTooltip title="System role">
                        <LockIcon sx={{ fontSize: 14, color: 'text.disabled' }} />
                      </GameTooltip>
                    )}
                    <Typography variant="caption" color="text.secondary">
                      access tier: {role.access_tier}
                    </Typography>
                    {typeof role.member_count === 'number' && (
                      <Typography variant="caption" color="text.secondary">
                        • {role.member_count} member{role.member_count === 1 ? '' : 's'}
                      </Typography>
                    )}
                  </Stack>
                  {role.description && (
                    <Typography
                      variant="caption"
                      color="text.secondary"
                      sx={{ overflow: 'hidden', textOverflow: 'ellipsis' }}
                    >
                      {role.description}
                    </Typography>
                  )}
                </Stack>
                <Stack direction="row" spacing={0.5}>
                  <GameTooltip title={locked ? 'System role — superuser required' : 'Edit'}>
                    <span>
                      <IconButton
                        size="small"
                        disabled={locked || !canMutate}
                        onClick={() => openEdit(role)}
                      >
                        <EditIcon fontSize="small" />
                      </IconButton>
                    </span>
                  </GameTooltip>
                  <GameTooltip title={locked ? 'System role — superuser required' : 'Delete'}>
                    <span>
                      <IconButton
                        size="small"
                        disabled={locked || !canMutate}
                        onClick={() => setConfirmDelete(role)}
                      >
                        <DeleteIcon fontSize="small" />
                      </IconButton>
                    </span>
                  </GameTooltip>
                </Stack>
              </Stack>
            </GameCard>
          )
        })}
      </Stack>

      {/* Create / edit dialog */}
      <GameDialog compat open={Boolean(edit)} onClose={() => setEdit(null)} fullWidth maxWidth="sm">
        <DialogTitle>
          {edit?.mode === 'create' ? 'New membership role' : `Edit ${edit?.role?.slug ?? ''}`}
        </DialogTitle>
        <DialogContent>
          {edit && (
            <Stack spacing={2} sx={{ mt: 1 }}>
              <TextField
                label="Slug"
                value={edit.form.slug}
                onChange={(e) => setEdit({ ...edit, form: { ...edit.form, slug: e.target.value } })}
                disabled={edit.mode === 'edit'}
                helperText="URL-safe, unique within this ecosystem. Can't be changed after create."
                required
                fullWidth
              />
              <TextField
                label="Display name"
                value={edit.form.display_name}
                onChange={(e) =>
                  setEdit({ ...edit, form: { ...edit.form, display_name: e.target.value } })
                }
                required
                fullWidth
              />
              <TextField
                label="Description"
                value={edit.form.description}
                onChange={(e) =>
                  setEdit({ ...edit, form: { ...edit.form, description: e.target.value } })
                }
                multiline
                rows={2}
                fullWidth
              />
              <TextField
                select
                label="Access tier"
                value={edit.form.access_tier}
                onChange={(e) =>
                  setEdit({
                    ...edit,
                    form: { ...edit.form, access_tier: e.target.value as AccessTier },
                  })
                }
                helperText="Permission boundary. owner > admin > member > viewer."
                fullWidth
              >
                {ACCESS_TIERS.map((tier) => (
                  <MenuItem key={tier} value={tier}>
                    {tier}
                  </MenuItem>
                ))}
              </TextField>
              <Stack direction="row" spacing={2}>
                <TextField
                  label="Badge color"
                  value={edit.form.badge_color}
                  onChange={(e) =>
                    setEdit({ ...edit, form: { ...edit.form, badge_color: e.target.value } })
                  }
                  helperText="MUI color: primary, secondary, success, warning, error, info, default"
                  fullWidth
                />
                <TextField
                  label="Badge icon"
                  value={edit.form.badge_icon}
                  onChange={(e) =>
                    setEdit({ ...edit, form: { ...edit.form, badge_icon: e.target.value } })
                  }
                  helperText="MUI icon name, e.g. Star, Shield, Group"
                  fullWidth
                />
              </Stack>
              <TextField
                type="number"
                label="Sort order"
                value={edit.form.sort_order}
                onChange={(e) =>
                  setEdit({
                    ...edit,
                    form: { ...edit.form, sort_order: Number(e.target.value) || 0 },
                  })
                }
                helperText="Lower values appear first"
                fullWidth
              />
            </Stack>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setEdit(null)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={handleSubmit}
            disabled={
              !edit?.form.slug.trim() ||
              !edit?.form.display_name.trim() ||
              createMutation.isPending ||
              updateMutation.isPending
            }
          >
            {edit?.mode === 'create' ? 'Create' : 'Save'}
          </Button>
        </DialogActions>
      </GameDialog>

      {/* Delete confirm */}
      <GameDialog compat open={Boolean(confirmDelete)} onClose={() => setConfirmDelete(null)}>
        <DialogTitle>Delete role</DialogTitle>
        <DialogContent>
          <Typography>
            Delete <code>{confirmDelete?.slug}</code>?
          </Typography>
          {confirmDelete?.member_count ? (
            <Alert severity="warning" sx={{ mt: 2 }}>
              {confirmDelete.member_count} member{confirmDelete.member_count === 1 ? ' has' : 's have'}
              {' '}this role and will prevent deletion. Reassign them first.
            </Alert>
          ) : (
            <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
              No members currently use this role.
            </Typography>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmDelete(null)}>Cancel</Button>
          <Button
            color="error"
            variant="contained"
            disabled={
              !confirmDelete ||
              (confirmDelete.member_count ?? 0) > 0 ||
              deleteMutation.isPending
            }
            onClick={() =>
              confirmDelete && deleteMutation.mutate(confirmDelete.slug)
            }
          >
            Delete
          </Button>
        </DialogActions>
      </GameDialog>
    </Stack>
  )
}
