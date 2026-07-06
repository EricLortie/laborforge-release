import React, { useMemo } from 'react'
import CategoryIcon from '@mui/icons-material/Category'
import BuildIcon from '@mui/icons-material/Build'
import CodeIcon from '@mui/icons-material/Code'
import ForkRightIcon from '@mui/icons-material/ForkRight'
import { Box, Container, Grid, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { CardSkeleton, PublicErrorState } from '../components/common'
import { SkillDiscoveryIcon } from '../utils/skillDiscoveryIcons'
import { DISCOVER_PAGE_CONTAINER_SX } from '../components/discover'
import { DiscoverDetailHeader } from '../components/discover/DiscoverShared'
import { GameCard, GameChip } from '../components/game'
import { SkillBadges, VisibilityChip } from '../components/skills'
import { getSkillCategoryColor } from '../types/skills'
import type { PublicSkillDetail, SkillParameter } from '../types/skills'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverErrorMeta, generateSkillMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useWebMCP } from '../webmcp'

const CODE_BOX_SX = {
  fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
  fontSize: '0.8125rem',
  lineHeight: 1.5,
  whiteSpace: 'pre-wrap' as const,
  wordBreak: 'break-word' as const,
  color: 'var(--game-text-secondary)',
  bgcolor: 'rgba(0,0,0,0.25)',
  borderRadius: 1,
  p: 2,
  maxHeight: 480,
  overflow: 'auto',
}

/**
 * SkillDetailPage
 *
 * Public-facing skill detail: explains how the skill works by showing the
 * published template and input schema. Execution stays in tenant workspace.
 */

export function SkillDetailPage() {
  useWebMCP('discover-skills')
  const { skillSlug } = useParams<{ skillSlug: string }>()
  const navigate = useNavigate()

  const { data: skill, isLoading, error, refetch } = useQuery<PublicSkillDetail>({
    queryKey: ['public-skill-detail', skillSlug],
    queryFn: async () => {
      const response = await api.get(`/api/public/skills/${skillSlug}`)
      return response.data
    },
    enabled: !!skillSlug,
  })
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const pageMeta = useMemo(() => {
    if (skill) return generateSkillMeta(skill)
    if (error) return generateDiscoverErrorMeta({ resourceLabel: 'skill', error })
    return null
  }, [skill, error])
  usePublicPageSeo(pageMeta)

  if (isLoading) {
    return (
      <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX}>
        <CardSkeleton variant="detail" />
      </Container>
    )
  }

  if (error || !skill) {
    return (
      <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX}>
        <PublicErrorState
          error={error}
          resourceLabel="skill"
          actions={[
            {
              key: 'retry',
              label: 'Try again',
              onClick: () => refetch(),
            },
            {
              key: 'catalog',
              label: 'Back to catalog',
              onClick: () => navigateWithIntent(navigate, '/discover/skills'),
              variant: 'contained',
            },
          ]}
        />
      </Container>
    )
  }

  const categoryColor = getSkillCategoryColor(skill.category)
  const schemaJson =
    skill.input_schema && Object.keys(skill.input_schema).length > 0
      ? JSON.stringify(skill.input_schema, null, 2)
      : '{}'
  const templateText = skill.prompt_template?.trim() || ''

  return (
    <Container
      maxWidth="lg"
      sx={DISCOVER_PAGE_CONTAINER_SX}
      data-game-component="skill-detail-page"
    >
      <DiscoverDetailHeader
        title={skill.name}
        description={skill.summary?.summary || skill.description || 'Public reusable skill.'}
        icon={skill.icon ? <SkillDiscoveryIcon iconId={skill.icon} sx={{ fontSize: 24 }} /> : <CodeIcon />}
        backLabel="Back to Catalog"
        onBack={() => navigateWithIntent(navigate, '/discover/skills')}
        breadcrumbs={[
          { label: 'Discover', href: '/discover' },
          { label: 'Skills', href: '/discover/skills' },
          { label: skill.name },
        ]}
        meta={
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap' }}>
            {skill.category && (
              <GameChip
                icon={<CategoryIcon sx={{ fontSize: 14 }} />}
                label={skill.category}
                size="small"
                sx={{
                  backgroundColor: categoryColor.bg,
                  color: categoryColor.text,
                  border: `1px solid ${categoryColor.text}30`,
                }}
              />
            )}
            {skill.visibility ? <VisibilityChip visibility={skill.visibility} size="small" /> : null}
            <SkillBadges
              verified={skill.verified}
              featured={skill.featured}
              isSystem={skill.is_system}
              size="medium"
            />
            <Typography variant="body2" color="text.secondary">
              v{skill.version}
              {skill.author ? ` • by ${skill.author}` : ''}
            </Typography>
          </Box>
        }
      />

      <Grid container spacing={4}>
        <Grid item xs={12} md={8}>
          <Box sx={{ mb: 4 }}>
            {(skill.summary?.summary || skill.description) && (
              <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)', mb: 2 }}>
                {skill.summary?.summary || skill.description}
              </Typography>
            )}

            {skill.summary?.key_points && skill.summary.key_points.length > 0 && (
              <Box sx={{ mb: 2 }}>
                <Typography variant="subtitle2" sx={{ mb: 1, color: 'var(--game-text-primary)' }}>
                  Key Points
                </Typography>
                <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                  {skill.summary.key_points.map((point, idx) => (
                    <Typography
                      key={idx}
                      component="li"
                      variant="body2"
                      sx={{ color: 'var(--game-text-secondary)', mb: 0.5 }}
                    >
                      {point}
                    </Typography>
                  ))}
                </Box>
              </Box>
            )}

            {skill.tags && skill.tags.length > 0 && (
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                {skill.tags.map((tag) => (
                  <GameChip
                    key={tag}
                    label={tag}
                    size="small"
                    sx={{
                      height: 22,
                      fontSize: '0.75rem',
                      backgroundColor: 'var(--game-surface-medium)',
                      color: 'var(--game-text-muted)',
                    }}
                  />
                ))}
              </Box>
            )}
          </Box>

          <GameCard sx={{ mb: 3 }}>
            <Box sx={{ p: 2 }}>
              <Typography
                variant="h6"
                sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, mb: 1 }}
              >
                How this skill uses your inputs
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 2 }}>
                Skills are prompt templates. In a workspace, parameter values you provide replace
                placeholders in the template (for example <code>{'{{branch_name}}'}</code>), and the
                resolved text is what gets sent to the language model. This page only shows the published
                template and schema so you can see exactly what would be composed before any run.
              </Typography>
            </Box>
          </GameCard>

          <GameCard sx={{ mb: 3 }}>
            <Box sx={{ p: 2 }}>
              <Typography
                variant="h6"
                sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, mb: 1.5 }}
              >
                Prompt template
              </Typography>
              {templateText ? (
                <Box component="pre" sx={{ ...CODE_BOX_SX, m: 0 }}>
                  {templateText}
                </Box>
              ) : (
                <Typography variant="body2" color="text.secondary">
                  No prompt body is published for this skill.
                </Typography>
              )}
            </Box>
          </GameCard>

          {skill.parameters && skill.parameters.length > 0 && (
            <GameCard sx={{ mb: 3 }}>
              <Box sx={{ p: 2 }}>
                <Typography
                  variant="h6"
                  sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, mb: 1.5 }}
                >
                  Inputs
                </Typography>
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.5 }}>
                  {skill.parameters.map((param) => (
                    <ReadOnlyParameterRow key={param.name} parameter={param} />
                  ))}
                </Box>
              </Box>
            </GameCard>
          )}

          <GameCard sx={{ mb: 3 }}>
            <Box sx={{ p: 2 }}>
              <Typography
                variant="h6"
                sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, mb: 1.5 }}
              >
                Input schema (JSON)
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 1 }}>
                Machine-readable definition of allowed parameters and types.
              </Typography>
              <Box component="pre" sx={{ ...CODE_BOX_SX, m: 0 }}>
                {schemaJson}
              </Box>
            </Box>
          </GameCard>

          {skill.output_format && (
            <GameCard sx={{ mb: 3 }}>
              <Box sx={{ p: 2 }}>
                <Typography
                  variant="h6"
                  sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, mb: 1 }}
                >
                  Expected output
                </Typography>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  {skill.output_format}
                </Typography>
              </Box>
            </GameCard>
          )}
        </Grid>

        <Grid item xs={12} md={4}>
          <GameCard sx={{ mb: 3 }}>
            <Box sx={{ p: 2 }}>
              <Typography variant="subtitle2" sx={{ mb: 2, color: 'var(--game-text-muted)' }}>
                Statistics
              </Typography>
              <Grid container spacing={2}>
                <Grid item xs={6}>
                  <Box sx={{ textAlign: 'center' }}>
                    <Typography variant="h5" fontWeight={600} color="primary">
                      {skill.execution_count.toLocaleString()}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Executions
                    </Typography>
                  </Box>
                </Grid>
                <Grid item xs={6}>
                  <Box sx={{ textAlign: 'center' }}>
                    <Typography variant="h5" fontWeight={600} color="secondary">
                      {skill.fork_count.toLocaleString()}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Forks
                    </Typography>
                  </Box>
                </Grid>
              </Grid>
            </Box>
          </GameCard>

          {(skill.required_tools.length > 0 || skill.required_capabilities?.length > 0) && (
            <GameCard sx={{ mb: 3 }}>
              <Box sx={{ p: 2 }}>
                <Typography variant="subtitle2" sx={{ mb: 2, color: 'var(--game-text-muted)' }}>
                  Requirements
                </Typography>

                {skill.required_tools.length > 0 && (
                  <Box sx={{ mb: 2 }}>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 1 }}>
                      <BuildIcon sx={{ fontSize: 16, color: 'var(--game-text-muted)' }} />
                      <Typography variant="caption" color="text.secondary">
                        Tools ({skill.required_tools.length})
                      </Typography>
                    </Box>
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                      {skill.required_tools.map((tool) => (
                        <GameChip key={tool} label={tool} size="small" variant="outlined" sx={{ fontSize: '0.7rem' }} />
                      ))}
                    </Box>
                  </Box>
                )}

                {skill.required_capabilities && skill.required_capabilities.length > 0 && (
                  <Box>
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, mb: 1 }}>
                      <CodeIcon sx={{ fontSize: 16, color: 'var(--game-text-muted)' }} />
                      <Typography variant="caption" color="text.secondary">
                        Capabilities
                      </Typography>
                    </Box>
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                      {skill.required_capabilities.map((cap) => (
                        <GameChip key={cap} label={cap} size="small" variant="outlined" sx={{ fontSize: '0.7rem' }} />
                      ))}
                    </Box>
                  </Box>
                )}
              </Box>
            </GameCard>
          )}

          {skill.fork_policy && (
            <GameCard>
              <Box sx={{ p: 2 }}>
                <Typography variant="subtitle2" sx={{ mb: 1.5, color: 'var(--game-text-muted)' }}>
                  Fork Policy
                </Typography>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <ForkRightIcon sx={{ color: 'var(--game-text-muted)' }} />
                  <Typography variant="body2">
                    {skill.fork_policy === 'open' && 'Open - Fork freely'}
                    {skill.fork_policy === 'with_attribution' && 'Requires attribution'}
                    {skill.fork_policy === 'disabled' && 'Forking disabled'}
                  </Typography>
                </Box>
                {skill.attribution_required && (
                  <Typography variant="caption" color="text.secondary" sx={{ mt: 1, display: 'block' }}>
                    Attribution required when using this skill.
                  </Typography>
                )}
              </Box>
            </GameCard>
          )}
        </Grid>
      </Grid>
    </Container>
  )
}

function ReadOnlyParameterRow({ parameter }: { parameter: SkillParameter }) {
  const { name, type, description, required, enum: enumValues } = parameter
  const enumLabel =
    enumValues && enumValues.length > 0 ? `One of: ${enumValues.join(', ')}` : null

  return (
    <Box
      sx={{
        borderLeft: 2,
        borderColor: required ? 'primary.main' : 'divider',
        pl: 1.5,
        py: 0.25,
      }}
    >
      <Typography variant="subtitle2" component="div" sx={{ color: 'var(--game-text-primary)' }}>
        {name}
        <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>
          {type}
          {required ? ' · required' : ' · optional'}
        </Typography>
      </Typography>
      {description ? (
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mt: 0.25 }}>
          {description}
        </Typography>
      ) : null}
      {enumLabel ? (
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mt: 0.25 }}>
          {enumLabel}
        </Typography>
      ) : null}
    </Box>
  )
}

export default SkillDetailPage
