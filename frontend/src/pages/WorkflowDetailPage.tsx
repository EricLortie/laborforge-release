import React, { useMemo } from 'react'
import AutoGraphIcon from '@mui/icons-material/AutoGraph'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import ForkRightIcon from '@mui/icons-material/ForkRight'
import ForumIcon from '@mui/icons-material/Forum'
import HubIcon from '@mui/icons-material/Hub'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import RouteIcon from '@mui/icons-material/Route'
import {
  AccordionDetails,
  AccordionSummary,
  Box,
  Container,
  Grid,
  Link,
  List,
  ListItem,
  ListItemText,
  Typography
} from '@mui/material'
import type { Node } from 'reactflow'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import type { DiscoverWorkflowDetailResponse } from '../api/discover'
import { CardSkeleton, PublicErrorState } from '../components/common'
import { EntityBadges, TAG_CHIP_STYLES, getComplexityColor, getComplexityLabel } from '../components/common'
import { DISCOVER_PAGE_CONTAINER_SX } from '../components/discover'
import { DiscoverDetailHeader } from '../components/discover/DiscoverShared'
import { GameAccordion, GameButton, GameCard, GameChip } from '../components/game'
import { PublicWorkflowGraphPreview } from '../components/workflows/PublicWorkflowGraphPreview'
import SubscriptionMenu from '../components/social/SubscriptionMenu'
import { useDiscoverWorkflowDetail } from '../hooks/useDiscoverWorkflows'
import type { WorkflowNodeData } from '../types/workflows'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverErrorMeta, generateWorkflowMeta } from '../utils/seo'
import {
  coerceReactFlowDefinition,
  formatWorkflowCategory,
  summarizeWorkflowNodeTypes,
} from '../utils/workflowDiscover'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useWebMCP } from '../webmcp'

const SCHEMA_BOX_SX = {
  fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
  fontSize: '0.8125rem',
  lineHeight: 1.5,
  whiteSpace: 'pre-wrap' as const,
  wordBreak: 'break-word' as const,
  color: 'var(--game-text-secondary)',
  bgcolor: 'rgba(0,0,0,0.22)',
  borderRadius: 1,
  p: 2,
  maxHeight: 360,
  overflow: 'auto',
}

function JsonBlock({ value }: { value: unknown }) {
  let text = '{}'
  try {
    if (value !== undefined && value !== null) {
      text = JSON.stringify(value, null, 2)
    }
  } catch {
    text = '{}'
  }
  return (
    <Box component="pre" sx={{ ...SCHEMA_BOX_SX, m: 0 }}>
      {text}
    </Box>
  )
}

export function WorkflowDetailPage() {
  const { workflowSlug } = useParams<{ workflowSlug: string }>()
  useWebMCP('workflow-detail')
  const navigate = useNavigate()
  const { data: workflow, isLoading, error, refetch } = useDiscoverWorkflowDetail(workflowSlug, !!workflowSlug)
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const nodeTypeSummary = useMemo(() => {
    if (!workflow?.reactflow_definition) return []
    const def = coerceReactFlowDefinition(workflow.reactflow_definition)
    if (!def?.nodes?.length) return []
    return summarizeWorkflowNodeTypes(def.nodes as Node<WorkflowNodeData>[])
  }, [workflow?.reactflow_definition])

  const langGraphJson = useMemo(() => {
    const g = workflow?.graph_definition
    if (!g || typeof g !== 'object') return null
    try {
      return JSON.stringify(g, null, 2)
    } catch {
      return null
    }
  }, [workflow?.graph_definition])

  const pageMeta = useMemo(() => {
    if (workflow) return generateWorkflowMeta(workflow)
    if (error) return generateDiscoverErrorMeta({ resourceLabel: 'workflow', error })
    return null
  }, [workflow, error])
  usePublicPageSeo(pageMeta)

  if (isLoading) {
    return (
      <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX}>
        <CardSkeleton height={360} />
      </Container>
    )
  }

  if (error || !workflow) {
    return (
      <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX}>
        <PublicErrorState
          title="Workflow not found"
          message="The workflow you requested is unavailable or no longer public."
          actions={[
            { key: 'retry', label: 'Retry', onClick: () => void refetch(), variant: 'contained' },
            { key: 'back', label: 'Browse Workflows', onClick: () => navigateWithIntent(navigate, '/discover/workflows'), variant: 'outlined' },
          ]}
        />
      </Container>
    )
  }

  return (
    <WorkflowDetailContent
      workflow={workflow}
      navigate={navigate}
      nodeTypeSummary={nodeTypeSummary}
      langGraphJson={langGraphJson}
    />
  )
}

function WorkflowDetailContent({
  workflow,
  navigate,
  nodeTypeSummary,
  langGraphJson,
}: {
  workflow: DiscoverWorkflowDetailResponse
  navigate: ReturnType<typeof useNavigate>
  nodeTypeSummary: ReturnType<typeof summarizeWorkflowNodeTypes>
  langGraphJson: string | null
}) {
  const complexityValue = workflow.complexity_rating ? Number(workflow.complexity_rating) : null
  const categoryLabel = formatWorkflowCategory(workflow.workflow_category)

  return (
    <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX} data-game-component="workflow-detail-page">
      <DiscoverDetailHeader
        title={workflow.name}
        description={workflow.description || 'Public workflow detail page.'}
        icon={<RouteIcon />}
        backLabel="Back to Workflows"
        onBack={() => navigate('/discover/workflows')}
        breadcrumbs={[
          { label: 'Discover', href: '/discover' },
          { label: 'Workflows', href: '/discover/workflows' },
          { label: workflow.name },
        ]}
        meta={
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
            <EntityBadges isSystem={workflow.is_system} isTemplate={workflow.is_template} size="small" />
            {workflow.can_be_called_as_subworkflow ? (
              <GameChip label="Subworkflow" size="small" sx={TAG_CHIP_STYLES.status('var(--game-warning)')} />
            ) : null}
            {categoryLabel ? (
              <GameChip
                icon={<HubIcon sx={{ fontSize: 16 }} />}
                label={categoryLabel}
                size="small"
                sx={{ ...TAG_CHIP_STYLES.default, fontWeight: 600 }}
              />
            ) : null}
            {workflow.conversation_integration ? (
              <GameChip
                icon={<ForumIcon sx={{ fontSize: 16 }} />}
                label="Conversation-aware"
                size="small"
                sx={TAG_CHIP_STYLES.status('var(--game-primary)')}
              />
            ) : null}
            <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
              {workflow.ecosystem_name || 'Public'}
              {workflow.ecosystem_slug ? (
                <>
                  {' · '}
                  <Link
                    component={RouterLink}
                    to={`/discover/ecosystem/${encodeURIComponent(workflow.ecosystem_slug)}`}
                    underline="hover"
                    color="inherit"
                    sx={{ fontWeight: 600 }}
                  >
                    Ecosystem page
                  </Link>
                </>
              ) : null}
              {workflow.created_at ? ` · Created ${new Date(workflow.created_at).toLocaleDateString()}` : ''}
            </Typography>
          </Box>
        }
      />

      <GameCard variant="default" sx={{ mb: 3 }}>
        <Box sx={{ p: 3 }}>
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 2, mb: 2 }}>
            <RouteIcon sx={{ fontSize: 32, color: 'var(--game-primary)', mt: 0.25 }} />
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, mb: 0.5 }}>
                What you are seeing
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 1.5 }}>
                LaborForge workflows are visual LangGraph pipelines: triggers, agent calls, tools, branching, and
                outputs composed as nodes and edges. The canvas below is the same graph members edit in the workspace;
                here it is read-only so you can inspect how sophisticated runs are composed before you join or fork.
              </Typography>
              {workflow.supported_providers && workflow.supported_providers.length > 0 && (
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, alignItems: 'center' }}>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', mr: 0.5 }}>
                    Typical providers:
                  </Typography>
                  {workflow.supported_providers.map((p) => (
                    <GameChip key={p} label={p} size="small" variant="outlined" sx={{ fontSize: '0.7rem' }} />
                  ))}
                </Box>
              )}
            </Box>
            <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 0.75 }}>
              <SubscriptionMenu
                targetScopeType="workflow"
                targetScopeId={workflow.id}
                label="Subscribe"
              />
              <Typography variant="caption" sx={{ maxWidth: 220, textAlign: 'right', color: 'var(--game-text-muted)' }}>
                Subscribe to workflow runs, approvals, and status changes.
              </Typography>
            </Box>
          </Box>

          {workflow.tags && workflow.tags.length > 0 && (
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
              {workflow.tags.map((tag) => (
                <GameChip key={tag} label={tag} size="small" sx={TAG_CHIP_STYLES.default} />
              ))}
            </Box>
          )}
        </Box>
      </GameCard>

      <GameCard variant="default" sx={{ mb: 3 }}>
        <Box sx={{ p: 3 }}>
          <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, mb: 1 }}>
            Graph preview
          </Typography>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 2 }}>
            Pan and zoom to explore. Nodes use the same categories as the builder (triggers, agents, tools, control
            flow, and more).
          </Typography>
          <PublicWorkflowGraphPreview
            reactflowDefinition={workflow.reactflow_definition}
            title="Graph preview"
            ecosystemName={workflow.ecosystem_name}
            ecosystemSlug={workflow.ecosystem_slug}
          />
        </Box>
      </GameCard>

      {nodeTypeSummary.length > 0 && (
        <GameCard variant="default" sx={{ mb: 3 }}>
          <Box sx={{ p: 3 }}>
            <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, mb: 1 }}>
              Building blocks in this workflow
            </Typography>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 2 }}>
              Counts by node type show how varied automation is: multi-agent handoffs, scheduled jobs, MCP tools, and
              custom logic can coexist in one graph.
            </Typography>
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
              {nodeTypeSummary.map((row) => (
                <GameChip
                  key={row.type}
                  label={`${row.label} × ${row.count}`}
                  size="small"
                  sx={{
                    borderLeft: `3px solid ${row.color}`,
                    fontWeight: 600,
                    bgcolor: 'color-mix(in srgb, var(--game-surface-light) 40%, transparent)',
                  }}
                />
              ))}
            </Box>
          </Box>
        </GameCard>
      )}

      <Grid container spacing={3} sx={{ mb: 3 }}>
        <Grid item xs={12} sm={6} md={3}>
          <GameCard variant="default" sx={{ height: '100%' }}>
            <Box sx={{ p: 3 }}>
              <Typography variant="h6" sx={{ mb: 2, fontFamily: 'var(--game-font-heading)' }}>
                Usage
              </Typography>
              <List dense>
                <ListItem disablePadding sx={{ py: 0.5 }}>
                  <ListItemText primary={`${workflow.execution_count.toLocaleString()} runs`} />
                </ListItem>
                <ListItem disablePadding sx={{ py: 0.5 }}>
                  <ListItemText primary={`${workflow.fork_count.toLocaleString()} forks`} />
                </ListItem>
                <ListItem disablePadding sx={{ py: 0.5 }}>
                  <ListItemText primary={`${workflow.step_count.toLocaleString()} steps`} />
                </ListItem>
              </List>
            </Box>
          </GameCard>
        </Grid>

        <Grid item xs={12} sm={6} md={3}>
          <GameCard variant="default" sx={{ height: '100%' }}>
            <Box sx={{ p: 3 }}>
              <Typography variant="h6" sx={{ mb: 2, fontFamily: 'var(--game-font-heading)' }}>
                Complexity
              </Typography>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                <AutoGraphIcon
                  sx={{
                    color:
                      complexityValue !== null && !Number.isNaN(complexityValue)
                        ? getComplexityColor(complexityValue)
                        : 'var(--game-text-muted)',
                  }}
                />
                <Typography variant="body1">
                  {complexityValue !== null && !Number.isNaN(complexityValue)
                    ? getComplexityLabel(complexityValue)
                    : 'Not specified'}
                </Typography>
              </Box>
              {workflow.estimated_cost_per_run !== undefined && workflow.estimated_cost_per_run !== null && (
                <Typography variant="body2" sx={{ mt: 1, color: 'var(--game-text-muted)' }}>
                  Estimated cost/run: ${workflow.estimated_cost_per_run}
                </Typography>
              )}
            </Box>
          </GameCard>
        </Grid>

        <Grid item xs={12} sm={6} md={3}>
          <GameCard variant="default" sx={{ height: '100%' }}>
            <Box sx={{ p: 3 }}>
              <Typography variant="h6" sx={{ mb: 2, fontFamily: 'var(--game-font-heading)' }}>
                Capabilities
              </Typography>
              {workflow.required_capabilities && workflow.required_capabilities.length > 0 ? (
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                  {workflow.required_capabilities.map((capability) => (
                    <GameChip key={capability} label={capability} size="small" />
                  ))}
                </Box>
              ) : (
                <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                  No explicit capability requirements.
                </Typography>
              )}
            </Box>
          </GameCard>
        </Grid>

        <Grid item xs={12} sm={6} md={3}>
          <GameCard variant="default" sx={{ height: '100%' }}>
            <Box sx={{ p: 3 }}>
              <Typography variant="h6" sx={{ mb: 2, fontFamily: 'var(--game-font-heading)' }}>
                Runtime
              </Typography>
              <List dense>
                <ListItem disablePadding sx={{ py: 0.5 }}>
                  <ListItemText primary={`Timeout: ${workflow.runtime_limits?.timeout_seconds ?? 'n/a'}s`} />
                </ListItem>
                <ListItem disablePadding sx={{ py: 0.5 }}>
                  <ListItemText primary={`Retries: ${workflow.runtime_limits?.max_retries ?? 'n/a'}`} />
                </ListItem>
                <ListItem disablePadding sx={{ py: 0.5 }}>
                  <ListItemText
                    primary={
                      workflow.viewer_can_execute
                        ? 'Executable in your member workspace'
                        : 'Run inside a member workspace after join'
                    }
                  />
                </ListItem>
              </List>
              {workflow.uses_restricted_nodes && (
                <Typography variant="body2" sx={{ mt: 1, color: 'var(--game-warning)' }}>
                  Contains restricted node types: {(workflow.restricted_node_types || []).join(', ')}
                </Typography>
              )}
            </Box>
          </GameCard>
        </Grid>
      </Grid>

      {(workflow.input_schema && Object.keys(workflow.input_schema).length > 0) ||
      (workflow.output_schema && Object.keys(workflow.output_schema).length > 0) ? (
        <Grid container spacing={3} sx={{ mb: 3 }}>
          {workflow.input_schema && Object.keys(workflow.input_schema).length > 0 ? (
            <Grid item xs={12} md={6}>
              <GameCard variant="default" sx={{ height: '100%' }}>
                <Box sx={{ p: 3 }}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, mb: 1 }}>
                    Input schema
                  </Typography>
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
                    Declared shape of inputs when this workflow (or subworkflow) is invoked.
                  </Typography>
                  <JsonBlock value={workflow.input_schema} />
                </Box>
              </GameCard>
            </Grid>
          ) : null}
          {workflow.output_schema && Object.keys(workflow.output_schema).length > 0 ? (
            <Grid item xs={12} md={6}>
              <GameCard variant="default" sx={{ height: '100%' }}>
                <Box sx={{ p: 3 }}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, mb: 1 }}>
                    Output schema
                  </Typography>
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
                    Structured outputs this workflow is designed to return.
                  </Typography>
                  <JsonBlock value={workflow.output_schema} />
                </Box>
              </GameCard>
            </Grid>
          ) : null}
        </Grid>
      ) : null}

      {langGraphJson && (
        <GameAccordion compat
          defaultExpanded={false}
          disableGutters
          sx={{
            mb: 3,
            bgcolor: 'transparent',
            '&:before': { display: 'none' },
            border: '1px solid',
            borderColor: 'divider',
            borderRadius: 1,
            overflow: 'hidden',
          }}
        >
          <AccordionSummary expandIcon={<ExpandMoreIcon />}>
            <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600 }}>
              Advanced: compiled LangGraph definition (JSON)
            </Typography>
          </AccordionSummary>
          <AccordionDetails sx={{ pt: 0 }}>
            <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
              Machine-oriented graph the runtime executes. Useful for integrators comparing behavior across workflows.
            </Typography>
            <Box component="pre" sx={{ ...SCHEMA_BOX_SX, maxHeight: 420, m: 0 }}>
              {langGraphJson}
            </Box>
          </AccordionDetails>
        </GameAccordion>
      )}

      <Box sx={{ mt: 1, display: 'flex', gap: 1, flexWrap: 'wrap' }}>
        <GameButton variant="secondary" onClick={() => navigateWithIntent(navigate, '/discover/workflows')}>
          <RouteIcon sx={{ mr: 1 }} />
          Browse More
        </GameButton>
        <GameButton variant="ghost" onClick={() => navigate('/discover/jobs')}>
          <PlayArrowIcon sx={{ mr: 1 }} />
          Explore Jobs
        </GameButton>
        <GameButton variant="ghost" onClick={() => navigate('/discover/skills')}>
          <ForkRightIcon sx={{ mr: 1 }} />
          Explore Skills
        </GameButton>
      </Box>
    </Container>
  )
}

export default WorkflowDetailPage
