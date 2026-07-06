import React, { useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import RouteIcon from '@mui/icons-material/Route'
import ModeIcon from '@mui/icons-material/Shuffle'
import {
  Alert,
  Box,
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
  Switch,
  Typography
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createRoutingRule,
  deleteRoutingRule,
  getOrgRoutingRules,
  orgStructureQueryKeys,
  updateRoutingRule,
} from '../../api/orgStructure'
import type { OrgRoutingRule, RoutingRuleCreateRequest, RoutingRuleUpdateRequest } from '../../types/orgStructure'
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
import { GameDataTable, type GameTableColumn } from '../game/GameDataTable'

/**
 * OrgRoutingTab Component
 *
 * Admin-only view for managing routing rules.
 */

export interface OrgRoutingTabProps {
  ecosystemSlug: string
}

const ROUTING_MODE_CONFIG = {
  priority: { label: 'Priority', description: 'Route to highest priority agent' },
  round_robin: { label: 'Round Robin', description: 'Distribute evenly across agents' },
  least_busy: { label: 'Least Busy', description: 'Route to agent with smallest queue' },
  fastest: { label: 'Fastest', description: 'Route to agent with lowest response time' },
  random: { label: 'Random', description: 'Randomly select an agent' },
  broadcast: { label: 'Broadcast', description: 'Send to all assigned agents' },
}

interface RuleDialogProps {
  open: boolean
  onClose: () => void
  rule?: OrgRoutingRule
}

function RuleDialog({ open, onClose, rule }: RuleDialogProps) {
  const queryClient = useQueryClient()
  const isEditing = !!rule

  const [formData, setFormData] = useState<RoutingRuleCreateRequest>({
    slug: rule?.slug || '',
    display_name: rule?.display_name || '',
    description: rule?.description || '',
    target_role_slug: rule?.target_role_slug || '',
    fallback_role_slug: rule?.fallback_role_slug || '',
    match_config: rule?.match_config || {
      inquiry_types: [],
      keywords: [],
      source_channels: [],
      sentiment: [],
      urgency: [],
      user_tier: [],
      custom_conditions: [],
    },
    routing_behavior: rule?.routing_behavior || {
      mode: 'priority',
      max_queue_depth: 10,
      timeout_seconds: 300,
      auto_escalate_after_seconds: 600,
      require_acknowledgment: true,
    },
    priority: rule?.priority || 0,
    is_active: rule?.is_active ?? true,
  })

  // Keywords input as comma-separated
  const [keywordsInput, setKeywordsInput] = useState(
    rule?.match_config?.keywords?.join(', ') || ''
  )
  const [inquiryTypesInput, setInquiryTypesInput] = useState(
    rule?.match_config?.inquiry_types?.join(', ') || ''
  )

  const createMutation = useMutation({
    mutationFn: createRoutingRule,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.routingRules() })
      onClose()
    },
  })

  const updateMutation = useMutation({
    mutationFn: (data: RoutingRuleUpdateRequest) => updateRoutingRule(rule!.slug, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.routingRules() })
      onClose()
    },
  })

  const handleSubmit = () => {
    const data: RoutingRuleCreateRequest = {
      ...formData,
      match_config: {
        ...formData.match_config,
        keywords: keywordsInput
          .split(',')
          .map((k) => k.trim())
          .filter(Boolean),
        inquiry_types: inquiryTypesInput
          .split(',')
          .map((t) => t.trim())
          .filter(Boolean),
      },
    }

    if (isEditing) {
      const { slug, ...updateData } = data
      updateMutation.mutate(updateData)
    } else {
      createMutation.mutate(data)
    }
  }

  const isPending = createMutation.isPending || updateMutation.isPending

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth="md"
      fullWidth
      PaperProps={{
        sx: {
          bgcolor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-medium)',
        },
      }}
    >
      <DialogTitle sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)' }}>
        {isEditing ? 'Edit Routing Rule' : 'Create Routing Rule'}
      </DialogTitle>
      <DialogContent>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2, mt: 1 }}>
          <Grid container spacing={2}>
            {/* Basic info */}
            <Grid item xs={12} sm={6}>
              <GameTextField
                fullWidth
                label="Slug"
                placeholder="e.g., route-support-tickets"
                value={formData.slug}
                onChange={(e) =>
                  setFormData({
                    ...formData,
                    slug: e.target.value.toLowerCase().replace(/\s+/g, '-'),
                  })
                }
                disabled={isEditing}
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <GameTextField
                fullWidth
                label="Display Name"
                placeholder="e.g., Support Ticket Router"
                value={formData.display_name}
                onChange={(e) => setFormData({ ...formData, display_name: e.target.value })}
              />
            </Grid>

            <Grid item xs={12}>
              <GameTextField
                fullWidth
                label="Description"
                placeholder="What triggers this rule..."
                multiline
                rows={2}
                value={formData.description}
                onChange={(e) => setFormData({ ...formData, description: e.target.value })}
              />
            </Grid>

            {/* Target roles */}
            <Grid item xs={12} sm={6}>
              <GameTextField
                fullWidth
                label="Target Role Slug"
                placeholder="e.g., support-agent"
                value={formData.target_role_slug}
                onChange={(e) => setFormData({ ...formData, target_role_slug: e.target.value })}
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <GameTextField
                fullWidth
                label="Fallback Role Slug"
                placeholder="e.g., general-agent"
                value={formData.fallback_role_slug}
                onChange={(e) => setFormData({ ...formData, fallback_role_slug: e.target.value })}
              />
            </Grid>

            {/* Match criteria */}
            <Grid item xs={12}>
              <Typography
                variant="subtitle2"
                sx={{ fontWeight: 700, color: 'var(--game-text-primary)', mb: 1 }}
              >
                Match Criteria
              </Typography>
            </Grid>

            <Grid item xs={12} sm={6}>
              <GameTextField
                fullWidth
                label="Inquiry Types"
                placeholder="support, billing, technical (comma-separated)"
                value={inquiryTypesInput}
                onChange={(e) => setInquiryTypesInput(e.target.value)}
              />
            </Grid>
            <Grid item xs={12} sm={6}>
              <GameTextField
                fullWidth
                label="Keywords"
                placeholder="help, error, bug (comma-separated)"
                value={keywordsInput}
                onChange={(e) => setKeywordsInput(e.target.value)}
              />
            </Grid>

            {/* Routing behavior */}
            <Grid item xs={12}>
              <Typography
                variant="subtitle2"
                sx={{ fontWeight: 700, color: 'var(--game-text-primary)', mb: 1, mt: 1 }}
              >
                Routing Behavior
              </Typography>
            </Grid>

            <Grid item xs={12} sm={4}>
              <FormControl fullWidth size="small">
                <InputLabel sx={{ color: 'var(--game-text-muted)' }}>Mode</InputLabel>
                <Select
                  value={formData.routing_behavior?.mode || 'priority'}
                  label="Mode"
                  onChange={(e) =>
                    setFormData({
                      ...formData,
                      routing_behavior: {
                        ...formData.routing_behavior,
                        mode: e.target.value as any,
                      },
                    })
                  }
                  sx={{
                    bgcolor: 'var(--game-surface-light)',
                    '& .MuiOutlinedInput-notchedOutline': {
                      borderColor: 'var(--game-border-medium)',
                    },
                  }}
                >
                  {Object.entries(ROUTING_MODE_CONFIG).map(([key, config]) => (
                    <MenuItem key={key} value={key}>
                      {config.label}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            </Grid>

            <Grid item xs={12} sm={4}>
              <GameTextField
                fullWidth
                type="number"
                label="Priority"
                value={formData.priority}
                onChange={(e) =>
                  setFormData({ ...formData, priority: parseInt(e.target.value) || 0 })
                }
              />
            </Grid>

            <Grid item xs={12} sm={4}>
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  p: 1.5,
                  borderRadius: 1,
                  bgcolor: 'var(--game-surface-light)',
                  border: '1px solid var(--game-border-medium)',
                }}
              >
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  Active
                </Typography>
                <Switch
                  checked={formData.is_active}
                  onChange={(e) => setFormData({ ...formData, is_active: e.target.checked })}
                  sx={{
                    '& .MuiSwitch-switchBase.Mui-checked': {
                      color: 'var(--game-success)',
                    },
                    '& .MuiSwitch-switchBase.Mui-checked + .MuiSwitch-track': {
                      backgroundColor: 'var(--game-success)',
                    },
                  }}
                />
              </Box>
            </Grid>
          </Grid>
        </Box>

        {(createMutation.isError || updateMutation.isError) && (
          <Alert severity="error" sx={{ mt: 2 }}>
            Failed to save routing rule. Please try again.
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
          disabled={!formData.slug || !formData.display_name || !formData.target_role_slug || isPending}
        >
          {isPending ? 'Saving...' : isEditing ? 'Save Changes' : 'Create'}
        </GameButton>
      </DialogActions>
    </GameDialog>
  )
}

export function OrgRoutingTab({ ecosystemSlug }: OrgRoutingTabProps) {
  const queryClient = useQueryClient()
  const [editingRule, setEditingRule] = useState<OrgRoutingRule | undefined>()
  const [showDialog, setShowDialog] = useState(false)

  const { data: rules, isLoading, error } = useQuery<OrgRoutingRule[]>({
    queryKey: orgStructureQueryKeys.routingRules(ecosystemSlug),
    queryFn: () => getOrgRoutingRules(ecosystemSlug),
    staleTime: 5 * 60 * 1000,
  })

  const deleteMutation = useMutation({
    mutationFn: deleteRoutingRule,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: orgStructureQueryKeys.routingRules(ecosystemSlug) })
    },
  })

  const columns: GameTableColumn<OrgRoutingRule & Record<string, unknown>>[] = [
    {
      key: 'display_name',
      label: 'Rule',
      render: (_, rule) => (
        <Box>
          <Typography
            variant="body2"
            sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}
          >
            {rule.display_name}
          </Typography>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            {rule.slug}
          </Typography>
        </Box>
      ),
    },
    {
      key: 'target_role_slug',
      label: 'Target Role',
      render: (_, rule) => (
        <GameChip
          size="small"
          label={rule.target_role_slug}
          sx={{
            bgcolor: 'var(--game-primary-dim)',
            color: 'var(--game-primary)',
            fontWeight: 600,
          }}
        />
      ),
    },
    {
      key: 'match_config',
      label: 'Match Criteria',
      render: (_, rule) => {
        const keywords = rule.match_config?.keywords || []
        const types = rule.match_config?.inquiry_types || []
        const items = [...types.slice(0, 2), ...keywords.slice(0, 2)]
        return (
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
            {items.slice(0, 3).map((item, i) => (
              <GameChip
                key={i}
                size="small"
                label={item}
                variant="outlined"
                sx={{
                  height: 20,
                  fontSize: '0.65rem',
                  borderColor: 'var(--game-border-medium)',
                  color: 'var(--game-text-secondary)',
                }}
              />
            ))}
            {items.length > 3 && (
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                +{items.length - 3} more
              </Typography>
            )}
          </Box>
        )
      },
    },
    {
      key: 'routing_behavior',
      label: 'Mode',
      render: (_, rule) => {
        const mode = rule.routing_behavior?.mode || 'priority'
        const config = ROUTING_MODE_CONFIG[mode] || ROUTING_MODE_CONFIG.priority
        return (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <ModeIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
            <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
              {config.label}
            </Typography>
          </Box>
        )
      },
    },
    {
      key: 'priority',
      label: 'Priority',
      render: (_, rule) => (
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
          {rule.priority}
        </Typography>
      ),
    },
    {
      key: 'is_active',
      label: 'Status',
      render: (_, rule) => (
        <GameChip
          size="small"
          label={rule.is_active ? 'Active' : 'Disabled'}
          sx={{
            bgcolor: rule.is_active ? 'var(--game-success)' : 'var(--game-surface-light)',
            color: rule.is_active ? '#000' : 'var(--game-text-muted)',
            fontWeight: 600,
          }}
        />
      ),
    },
    {
      key: 'actions',
      label: '',
      render: (_, rule) => (
        <Box sx={{ display: 'flex', gap: 0.5 }}>
          <IconButton
            size="small"
            onClick={() => {
              setEditingRule(rule)
              setShowDialog(true)
            }}
            sx={{ color: 'var(--game-primary)' }}
          >
            <EditIcon fontSize="small" />
          </IconButton>
          <IconButton
            size="small"
            onClick={() => {
              if (confirm('Delete this routing rule?')) {
                deleteMutation.mutate(rule.slug)
              }
            }}
            sx={{ color: 'var(--game-error)' }}
          >
            <DeleteIcon fontSize="small" />
          </IconButton>
        </Box>
      ),
    },
  ]

  // Loading state
  if (isLoading) {
    return (
      <Box data-agent-section="routing-tab">
        <Skeleton
          variant="rectangular"
          height={300}
          sx={{ bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
        />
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
        Failed to load routing rules. Please try again later.
      </Alert>
    )
  }

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="routing-tab"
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
            Routing Rules
          </Typography>
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
            Configure how inquiries are routed to roles
          </Typography>
        </Box>
        <GameButton
          variant="primary"
          startIcon={<AddIcon />}
          onClick={() => {
            setEditingRule(undefined)
            setShowDialog(true)
          }}
        >
          Create Rule
        </GameButton>
      </Box>

      {/* Rules Table */}
      {rules && rules.length > 0 ? (
        <motion.div variants={staggerItemVariants}>
          <GameDataTable
            columns={columns as any}
            data={rules as any}
            getRowKey={(rule: OrgRoutingRule) => rule.id}
            emptyMessage="No routing rules configured."
          />
        </motion.div>
      ) : (
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <RouteIcon sx={{ fontSize: 48, color: 'var(--game-text-muted)', mb: 2 }} />
          <Typography variant="body1" sx={{ color: 'var(--game-text-muted)', mb: 2 }}>
            No routing rules configured yet.
          </Typography>
          <GameButton
            variant="primary"
            startIcon={<AddIcon />}
            onClick={() => {
              setEditingRule(undefined)
              setShowDialog(true)
            }}
          >
            Create First Rule
          </GameButton>
        </GameCard>
      )}

      {/* Dialog */}
      <RuleDialog
        open={showDialog}
        onClose={() => {
          setShowDialog(false)
          setEditingRule(undefined)
        }}
        rule={editingRule}
      />
    </Box>
  )
}

export default OrgRoutingTab
