import React, { useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DepartmentIcon from '@mui/icons-material/Business'
import CloseIcon from '@mui/icons-material/Close'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import TeamIcon from '@mui/icons-material/Group'
import PersonIcon from '@mui/icons-material/Person'
import AddMemberIcon from '@mui/icons-material/PersonAdd'
import LeadIcon from '@mui/icons-material/Star'
import {
  Alert,
  Box,
  CircularProgress,
  Collapse,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  Skeleton,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  addTeamMember,
  createTeam,
  getTeam,
  getTeamHierarchy,
  orgStructureQueryKeys,
  removeTeamMember,
  updateTeamMember,
} from '../../api/orgStructure'
import type {
  TeamCreateRequest,
  TeamHierarchy,
  TeamHierarchyNode,
  TeamMember,
  TeamMembershipRole,
  TeamWithMembers,
} from '../../types/orgStructure'
import { SafeAvatar } from '../common/SafeAvatar'
import {
  GameButton,
  GameCard,
  GameChip,
  GameDialog,
  GameTextField,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../game'

/**
 * OrgTeamsTab Component
 *
 * Displays team hierarchy with member management capabilities.
 */

export interface OrgTeamsTabProps {
  ecosystemSlug: string
  ecosystemId: number
  isAdmin?: boolean
}

const TEAM_TYPE_CONFIG = {
  department: {
    icon: DepartmentIcon,
    color: 'var(--game-warning)',
    label: 'Department',
  },
  team: {
    icon: TeamIcon,
    color: 'var(--game-primary)',
    label: 'Team',
  },
}

const ROLE_CONFIG: Record<TeamMembershipRole, { label: string; color: string }> = {
  lead: { label: 'Lead', color: 'var(--game-warning)' },
  member: { label: 'Member', color: 'var(--game-primary)' },
  observer: { label: 'Observer', color: 'var(--game-text-muted)' },
}

interface TeamNodeProps {
  node: TeamHierarchyNode
  level: number
  onSelect: (slug: string) => void
  selectedTeam?: string
  isAdmin?: boolean
}

function TeamNode({ node, level, onSelect, selectedTeam, isAdmin }: TeamNodeProps) {
  const [expanded, setExpanded] = useState(level < 2)
  const hasChildren = node.children && node.children.length > 0
  const config = TEAM_TYPE_CONFIG[node.team_type] || TEAM_TYPE_CONFIG.team
  const Icon = config.icon
  const isSelected = selectedTeam === node.slug

  return (
    <Box sx={{ ml: level * 2 }}>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          p: 1.5,
          borderRadius: 1,
          cursor: 'pointer',
          transition: 'all 0.2s',
          bgcolor: isSelected ? `${config.color}20` : 'transparent',
          border: isSelected ? `1px solid ${config.color}40` : '1px solid transparent',
          '&:hover': {
            bgcolor: isSelected ? `${config.color}25` : 'rgba(255, 255, 255, 0.03)',
          },
        }}
        onClick={() => onSelect(node.slug)}
      >
        {hasChildren && (
          <IconButton
            size="small"
            onClick={(e) => {
              e.stopPropagation()
              setExpanded(!expanded)
            }}
            sx={{ p: 0.5, color: 'var(--game-text-muted)' }}
          >
            {expanded ? <CollapseIcon fontSize="small" /> : <ExpandIcon fontSize="small" />}
          </IconButton>
        )}
        {!hasChildren && <Box sx={{ width: 28 }} />}

        <Box
          sx={{
            width: 28,
            height: 28,
            borderRadius: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            bgcolor: `${config.color}20`,
            border: `1px solid ${config.color}40`,
          }}
        >
          <Icon sx={{ fontSize: 16, color: config.color }} />
        </Box>

        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography
            variant="body2"
            sx={{
              fontWeight: 600,
              color: 'var(--game-text-primary)',
              whiteSpace: 'nowrap',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
            }}
          >
            {node.display_name}
          </Typography>
        </Box>

        <GameChip
          size="small"
          label={`${node.member_count} members`}
          sx={{
            height: 20,
            fontSize: '0.7rem',
            bgcolor: 'var(--game-surface-light)',
            color: 'var(--game-text-muted)',
          }}
        />
      </Box>

      {hasChildren && (
        <Collapse in={expanded}>
          <Box sx={{ borderLeft: '1px solid var(--game-border-subtle)', ml: 2 }}>
            {node.children.map((child) => (
              <TeamNode
                key={child.id}
                node={child}
                level={level + 1}
                onSelect={onSelect}
                selectedTeam={selectedTeam}
                isAdmin={isAdmin}
              />
            ))}
          </Box>
        </Collapse>
      )}
    </Box>
  )
}

interface TeamDetailPanelProps {
  teamSlug: string
  ecosystemId: number
  isAdmin?: boolean
  onClose: () => void
}

function TeamDetailPanel({ teamSlug, ecosystemId, isAdmin, onClose }: TeamDetailPanelProps) {
  const queryClient = useQueryClient()
  const [showAddMember, setShowAddMember] = useState(false)
  const [newMemberSlug, setNewMemberSlug] = useState('')
  const [newMemberRole, setNewMemberRole] = useState<TeamMembershipRole>('member')

  const { data: team, isLoading } = useQuery<TeamWithMembers>({
    queryKey: orgStructureQueryKeys.team(teamSlug, ecosystemId),
    queryFn: () => getTeam(teamSlug, ecosystemId),
    enabled: !!teamSlug,
  })

  const addMemberMutation = useMutation({
    mutationFn: ({ agentSlug, role }: { agentSlug: string; role: TeamMembershipRole }) =>
      addTeamMember(teamSlug, { agent_slug: agentSlug, membership_role: role }, ecosystemId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.team(teamSlug, ecosystemId) })
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.teamHierarchy(ecosystemId) })
      setShowAddMember(false)
      setNewMemberSlug('')
      setNewMemberRole('member')
    },
  })

  const removeMemberMutation = useMutation({
    mutationFn: (memberId: number) => removeTeamMember(teamSlug, memberId, ecosystemId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.team(teamSlug, ecosystemId) })
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.teamHierarchy(ecosystemId) })
    },
  })

  const updateRoleMutation = useMutation({
    mutationFn: ({ memberId, role }: { memberId: number; role: TeamMembershipRole }) =>
      updateTeamMember(teamSlug, memberId, { membership_role: role }, ecosystemId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.team(teamSlug, ecosystemId) })
    },
  })

  if (isLoading) {
    return (
      <GameCard variant="default" size="md" sx={{ p: 2 }}>
        <CircularProgress size={24} sx={{ color: 'var(--game-primary)' }} />
      </GameCard>
    )
  }

  if (!team) return null

  const config = TEAM_TYPE_CONFIG[team.team_type] || TEAM_TYPE_CONFIG.team
  const Icon = config.icon

  return (
    <GameCard
      variant="default"
      size="md"
      sx={{ p: 0, overflow: 'hidden' }}
      data-agent-section="team-detail"
    >
      {/* Header */}
      <Box
        sx={{
          p: 2,
          borderBottom: '1px solid var(--game-border-subtle)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <Box
            sx={{
              width: 36,
              height: 36,
              borderRadius: 1,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              bgcolor: `${config.color}20`,
              border: `1px solid ${config.color}40`,
            }}
          >
            <Icon sx={{ fontSize: 20, color: config.color }} />
          </Box>
          <Box>
            <Typography
              variant="h6"
              sx={{
                fontWeight: 700,
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
              }}
            >
              {team.display_name}
            </Typography>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              {config.label} • {team.member_count} members
            </Typography>
          </Box>
        </Box>
        <IconButton onClick={onClose} size="small" sx={{ color: 'var(--game-text-muted)' }}>
          <CloseIcon />
        </IconButton>
      </Box>

      {/* Description */}
      {team.description && (
        <Box sx={{ p: 2, borderBottom: '1px solid var(--game-border-subtle)' }}>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
            {team.description}
          </Typography>
        </Box>
      )}

      {/* Members */}
      <Box sx={{ p: 2 }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
          <Typography
            variant="subtitle2"
            sx={{ fontWeight: 700, color: 'var(--game-text-primary)' }}
          >
            Members
          </Typography>
          {isAdmin && (
            <GameButton
              variant="secondary"
              size="sm"
              startIcon={<AddMemberIcon />}
              onClick={() => setShowAddMember(true)}
            >
              Add member
            </GameButton>
          )}
        </Box>

        {/* Add member form */}
        {showAddMember && (
          <Box
            sx={{
              p: 2,
              mb: 2,
              borderRadius: 1,
              bgcolor: 'var(--game-surface-light)',
              border: '1px solid var(--game-border-subtle)',
            }}
          >
            <Grid container spacing={2}>
              <Grid item xs={12} sm={6}>
                <GameTextField
                  fullWidth
                  placeholder="Agent slug"
                  value={newMemberSlug}
                  onChange={(e) => setNewMemberSlug(e.target.value)}
                />
              </Grid>
              <Grid item xs={12} sm={3}>
                <FormControl fullWidth size="small">
                  <Select
                    value={newMemberRole}
                    onChange={(e) => setNewMemberRole(e.target.value as TeamMembershipRole)}
                    sx={{
                      bgcolor: 'var(--game-surface-dark)',
                      '& .MuiOutlinedInput-notchedOutline': {
                        borderColor: 'var(--game-border-medium)',
                      },
                    }}
                  >
                    <MenuItem value="lead">Lead</MenuItem>
                    <MenuItem value="member">Member</MenuItem>
                    <MenuItem value="observer">Observer</MenuItem>
                  </Select>
                </FormControl>
              </Grid>
              <Grid item xs={12} sm={3}>
                <Box sx={{ display: 'flex', gap: 1 }}>
                  <GameButton
                    variant="primary"
                    size="sm"
                    onClick={() =>
                      addMemberMutation.mutate({ agentSlug: newMemberSlug, role: newMemberRole })
                    }
                    disabled={!newMemberSlug || addMemberMutation.isPending}
                  >
                    {addMemberMutation.isPending ? 'Adding...' : 'Add'}
                  </GameButton>
                  <GameButton
                    variant="ghost"
                    size="sm"
                    onClick={() => {
                      setShowAddMember(false)
                      setNewMemberSlug('')
                    }}
                  >
                    Cancel
                  </GameButton>
                </Box>
              </Grid>
            </Grid>
          </Box>
        )}

        {/* Member list */}
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
          {team.members?.length === 0 && (
            <Typography
              variant="body2"
              sx={{ color: 'var(--game-text-muted)', textAlign: 'center', py: 2 }}
            >
              No members yet
            </Typography>
          )}
          {team.members?.map((member) => {
            const roleConfig = ROLE_CONFIG[member.membership_role] || ROLE_CONFIG.member
            return (
              <Box
                key={member.id}
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 1.5,
                  p: 1.5,
                  borderRadius: 1,
                  bgcolor: 'var(--game-surface-light)',
                  border: '1px solid var(--game-border-subtle)',
                }}
              >
                <SafeAvatar
                  sx={{ width: 32, height: 32 }}
                  fallbackText={member.member_name || '?'}
                />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography
                    variant="body2"
                    sx={{
                      fontWeight: 600,
                      color: 'var(--game-text-primary)',
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    {member.member_name || member.member_slug}
                  </Typography>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    {member.member_type === 'agent' ? 'Agent' : 'User'}
                  </Typography>
                </Box>

                {isAdmin ? (
                  <FormControl size="small" sx={{ minWidth: 100 }}>
                    <Select
                      value={member.membership_role}
                      onChange={(e) =>
                        updateRoleMutation.mutate({
                          memberId: member.id,
                          role: e.target.value as TeamMembershipRole,
                        })
                      }
                      sx={{
                        height: 28,
                        fontSize: '0.75rem',
                        bgcolor: `${roleConfig.color}20`,
                        '& .MuiOutlinedInput-notchedOutline': {
                          borderColor: roleConfig.color,
                        },
                        '& .MuiSelect-select': {
                          color: roleConfig.color,
                          fontWeight: 600,
                        },
                      }}
                    >
                      <MenuItem value="lead">Lead</MenuItem>
                      <MenuItem value="member">Member</MenuItem>
                      <MenuItem value="observer">Observer</MenuItem>
                    </Select>
                  </FormControl>
                ) : (
                  <GameChip
                    size="small"
                    icon={member.membership_role === 'lead' ? <LeadIcon /> : <PersonIcon />}
                    label={roleConfig.label}
                    sx={{
                      bgcolor: `${roleConfig.color}20`,
                      color: roleConfig.color,
                      fontWeight: 600,
                      '& .MuiChip-icon': { color: roleConfig.color, fontSize: 14 },
                    }}
                  />
                )}

                {isAdmin && (
                  <IconButton
                    size="small"
                    onClick={() => removeMemberMutation.mutate(member.id)}
                    disabled={removeMemberMutation.isPending}
                    sx={{ color: 'var(--game-error)', opacity: 0.7, '&:hover': { opacity: 1 } }}
                  >
                    <DeleteIcon fontSize="small" />
                  </IconButton>
                )}
              </Box>
            )
          })}
        </Box>
      </Box>
    </GameCard>
  )
}

interface CreateTeamDialogProps {
  open: boolean
  onClose: () => void
  ecosystemId: number
  parentTeamSlug?: string
}

function CreateTeamDialog({ open, onClose, ecosystemId, parentTeamSlug }: CreateTeamDialogProps) {
  const queryClient = useQueryClient()
  const [formData, setFormData] = useState<TeamCreateRequest>({
    slug: '',
    display_name: '',
    description: '',
    team_type: 'team',
    parent_team_slug: parentTeamSlug,
  })

  const createMutation = useMutation({
    mutationFn: (payload: TeamCreateRequest) => createTeam(payload, ecosystemId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.teamHierarchy(ecosystemId) })
      onClose()
      setFormData({
        slug: '',
        display_name: '',
        description: '',
        team_type: 'team',
        parent_team_slug: undefined,
      })
    },
  })

  const handleSubmit = () => {
    if (formData.slug && formData.display_name) {
      createMutation.mutate(formData)
    }
  }

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          bgcolor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-medium)',
        },
      }}
    >
      <DialogTitle sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)' }}>
        Create Team
      </DialogTitle>
      <DialogContent>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, mt: 1 }}>
          <FormControl fullWidth size="small">
            <InputLabel sx={{ color: 'var(--game-text-muted)' }}>Type</InputLabel>
            <Select
              value={formData.team_type}
              label="Type"
              onChange={(e) => setFormData({ ...formData, team_type: e.target.value as any })}
              sx={{
                bgcolor: 'var(--game-surface-light)',
                '& .MuiOutlinedInput-notchedOutline': {
                  borderColor: 'var(--game-border-medium)',
                },
              }}
            >
              <MenuItem value="team">Team</MenuItem>
              <MenuItem value="department">Department</MenuItem>
            </Select>
          </FormControl>

          <GameTextField
            fullWidth
            label="Slug"
            placeholder="e.g., engineering-team"
            value={formData.slug}
            onChange={(e) =>
              setFormData({
                ...formData,
                slug: e.target.value.toLowerCase().replace(/\s+/g, '-'),
              })
            }
          />

          <GameTextField
            fullWidth
            label="Display Name"
            placeholder="e.g., Engineering Team"
            value={formData.display_name}
            onChange={(e) => setFormData({ ...formData, display_name: e.target.value })}
          />

          <GameTextField
            fullWidth
            label="Description"
            placeholder="What this team does..."
            multiline
            rows={2}
            value={formData.description}
            onChange={(e) => setFormData({ ...formData, description: e.target.value })}
          />
        </Box>

        {createMutation.isError && (
          <Alert severity="error" sx={{ mt: 2 }}>
            Failed to create team. Please try again.
          </Alert>
        )}
      </DialogContent>
      <DialogActions sx={{ p: 2 }}>
        <GameButton variant="ghost" onClick={onClose}>
          Cancel
        </GameButton>
        <GameButton
          variant="primary"
          onClick={handleSubmit}
          disabled={!formData.slug || !formData.display_name || createMutation.isPending}
        >
          {createMutation.isPending ? 'Creating...' : 'Create'}
        </GameButton>
      </DialogActions>
    </GameDialog>
  )
}

export function OrgTeamsTab({ ecosystemSlug, ecosystemId, isAdmin }: OrgTeamsTabProps) {
  const [selectedTeam, setSelectedTeam] = useState<string | undefined>()
  const [showCreateDialog, setShowCreateDialog] = useState(false)

  const { data: hierarchy, isLoading, error } = useQuery<TeamHierarchy>({
    queryKey: orgStructureQueryKeys.teamHierarchy(ecosystemId),
    queryFn: () => getTeamHierarchy(ecosystemId),
    staleTime: 5 * 60 * 1000,
  })

  // Loading state
  if (isLoading) {
    return (
      <Box data-agent-section="teams-tab">
        <Skeleton
          variant="rectangular"
          height={60}
          sx={{ mb: 2, bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
        />
        <Grid container spacing={2}>
          <Grid item xs={12} md={6}>
            <Skeleton
              variant="rectangular"
              height={300}
              sx={{ bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
            />
          </Grid>
          <Grid item xs={12} md={6}>
            <Skeleton
              variant="rectangular"
              height={300}
              sx={{ bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
            />
          </Grid>
        </Grid>
      </Box>
    )
  }

  // Error state
  if (error) {
    return (
      <Alert
        severity="error"
        sx={{
          bgcolor: 'rgba(255, 100, 100, 0.1)',
          border: '1px solid var(--game-error)',
          color: 'var(--game-text-secondary)',
        }}
      >
        Failed to load teams. Please try again later.
      </Alert>
    )
  }

  const hasTeams = hierarchy?.teams && hierarchy.teams.length > 0

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="teams-tab"
    >
      {/* Header */}
      <Box
        component={motion.div}
        variants={staggerItemVariants}
        sx={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          mb: 2,
        }}
      >
        <Box>
          <Typography
            variant="h6"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
            }}
          >
            Team Structure
          </Typography>
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
            {hierarchy?.total_departments || 0} departments, {hierarchy?.total_teams || 0} teams
          </Typography>
        </Box>
        {isAdmin && (
          <GameButton
            variant="primary"
            startIcon={<AddIcon />}
            onClick={() => setShowCreateDialog(true)}
          >
            Create Team
          </GameButton>
        )}
      </Box>

      {/* Content */}
      {hasTeams ? (
        <Grid container spacing={2}>
          {/* Tree */}
          <Grid item xs={12} md={selectedTeam ? 5 : 12}>
            <GameCard
              variant="default"
              size="md"
              sx={{ p: 2, maxHeight: 600, overflowY: 'auto' }}
              component={motion.div}
              variants={staggerItemVariants}
            >
              {hierarchy?.teams.map((node) => (
                <TeamNode
                  key={node.id}
                  node={node}
                  level={0}
                  onSelect={setSelectedTeam}
                  selectedTeam={selectedTeam}
                  isAdmin={isAdmin}
                />
              ))}
            </GameCard>
          </Grid>

          {/* Detail Panel */}
          {selectedTeam && (
            <Grid item xs={12} md={7}>
              <motion.div variants={staggerItemVariants}>
                <TeamDetailPanel
                  teamSlug={selectedTeam}
                  ecosystemId={ecosystemId}
                  isAdmin={isAdmin}
                  onClose={() => setSelectedTeam(undefined)}
                />
              </motion.div>
            </Grid>
          )}
        </Grid>
      ) : (
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <TeamIcon sx={{ fontSize: 48, color: 'var(--game-text-muted)', mb: 2 }} />
          <Typography variant="body1" sx={{ color: 'var(--game-text-muted)', mb: 2 }}>
            No teams configured yet.
          </Typography>
          {isAdmin && (
            <GameButton
              variant="primary"
              startIcon={<AddIcon />}
              onClick={() => setShowCreateDialog(true)}
            >
              Create First Team
            </GameButton>
          )}
        </GameCard>
      )}

      {/* Create Dialog */}
      <CreateTeamDialog
        open={showCreateDialog}
        ecosystemId={ecosystemId}
        onClose={() => setShowCreateDialog(false)}
      />
    </Box>
  )
}

export default OrgTeamsTab
