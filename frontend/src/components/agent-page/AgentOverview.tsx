import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import LockIcon from '@mui/icons-material/Lock'
import { Box, Grid, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { SafeAvatar } from '../common'
import {
  GameButton,
  GameCard,
  GameChip,
  GameStatusDot,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../game'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { AgentPerformanceCard } from './AgentPerformanceCard'

type AgentOverviewEcosystem = {
  id: number
  slug: string
  name: string
  logo_url?: string
}

export type AgentOverviewAgent = {
  id: number
  slug: string
  capabilities?: unknown
  tools?: unknown
  provider?: string
  model?: string
  display_config?: {
    show_capabilities?: boolean
    show_tools?: boolean
    show_model_details?: boolean
  }
  can_chat: boolean
  can_fork: boolean
  can_embed?: boolean
  can_rate: boolean
  listed: boolean
  rate_limited?: boolean
  chat_rate_limits?: { per_hour?: number; per_day?: number }
  jobs?: Array<{
    job_install_id?: number
    job_slug?: string
    display_name?: string
    description?: string
    category?: string
    scheduled_tasks?: Array<{ enabled?: boolean }>
  }>
  ecosystem?: AgentOverviewEcosystem
}

type AgentOverviewProps = {
  agent: AgentOverviewAgent
  agentSlug: string
  isAuthenticated: boolean
  onStartChat: (guestVisibility?: 'public' | 'private') => void
}

function asStringList(value: unknown): string[] {
  if (value == null) return []
  if (Array.isArray(value)) {
    return value
      .map((v) => (typeof v === 'string' ? v : String(v)))
      .map((s) => s.trim())
      .filter(Boolean)
  }
  if (typeof value === 'string') {
    const s = value.trim()
    if ((s.startsWith('[') && s.endsWith(']')) || (s.startsWith('{') && s.endsWith('}'))) {
      try {
        const parsed = JSON.parse(s)
        if (Array.isArray(parsed)) {
          return parsed
            .map((v) => (typeof v === 'string' ? v : String(v)))
            .map((x) => x.trim())
            .filter(Boolean)
        }
      } catch {
        // Treat malformed JSON-ish strings as plain text below.
      }
    }
    return s ? [s] : []
  }
  return [String(value)]
}

export function AgentOverview({
  agent,
  agentSlug,
  isAuthenticated,
  onStartChat,
}: AgentOverviewProps) {
  const navigate = useNavigate()
  const jobs = Array.isArray(agent.jobs) ? agent.jobs : []
  const showCapabilities = Boolean(agent.display_config?.show_capabilities && agent.capabilities)
  const showTools = Boolean(agent.display_config?.show_tools && agent.tools)
  const showModelDetails = Boolean(agent.display_config?.show_model_details && (agent.provider || agent.model))
  const capabilityList = showCapabilities ? asStringList(agent.capabilities) : []
  const toolList = showTools ? asStringList(agent.tools) : []
  const showUnderTheHood =
    (showCapabilities && capabilityList.length > 0) ||
    (showTools && toolList.length > 0) ||
    showModelDetails

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="overview-tab"
    >
      <Grid container spacing={2}>
        <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
          <AgentPerformanceCard agentSlug={agentSlug} />
        </Grid>

        {jobs.length > 0 && (
          <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
            <GameCard variant="default" size="md" sx={{ p: 2.5 }}>
              <Typography
                variant="overline"
                sx={{
                  color: 'var(--game-primary)',
                  fontWeight: 700,
                  letterSpacing: '0.15em',
                  mb: 2,
                  display: 'block',
                }}
              >
                What This Agent Does
              </Typography>
              <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                {jobs.slice(0, 5).map((job) => {
                  const scheduledTasks = (Array.isArray(job?.scheduled_tasks) ? job.scheduled_tasks : [])
                    .filter((task) => task && task.enabled !== false)
                  const jobKey = `${job.job_install_id ?? 'job'}:${job.job_slug ?? job.display_name ?? 'unknown'}`

                  return (
                    <Box
                      key={jobKey}
                      sx={{
                        p: 2,
                        borderRadius: 2,
                        bgcolor: 'rgba(0, 240, 255, 0.05)',
                        border: '1px solid var(--game-border-subtle)',
                      }}
                    >
                      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 2 }}>
                        <Box sx={{ minWidth: 0, flex: 1 }}>
                          <Typography
                            variant="subtitle1"
                            sx={{
                              fontWeight: 800,
                              fontFamily: 'var(--game-font-heading)',
                              color: 'var(--game-text-primary)',
                            }}
                          >
                            {job.display_name || job.job_slug}
                          </Typography>
                          {job.description && (
                            <Typography
                              variant="body2"
                              sx={{
                                color: 'var(--game-text-muted)',
                                mt: 0.5,
                                display: '-webkit-box',
                                WebkitLineClamp: 2,
                                WebkitBoxOrient: 'vertical',
                                overflow: 'hidden',
                              }}
                            >
                              {job.description}
                            </Typography>
                          )}
                        </Box>
                        <Box sx={{ display: 'flex', gap: 0.75, flexShrink: 0, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                          {job.category && (
                            <GameChip
                              size="small"
                              label={job.category}
                              sx={{
                                bgcolor: 'rgba(255, 0, 255, 0.15)',
                                color: 'var(--game-secondary, #ff00ff)',
                                fontWeight: 600,
                                fontSize: '0.65rem',
                              }}
                            />
                          )}
                          {scheduledTasks.length > 0 && (
                            <GameChip
                              size="small"
                              label={`${scheduledTasks.length} scheduled`}
                              sx={{
                                bgcolor: 'rgba(0, 255, 136, 0.15)',
                                color: 'var(--game-success)',
                                fontWeight: 600,
                                fontSize: '0.65rem',
                              }}
                            />
                          )}
                        </Box>
                      </Box>
                    </Box>
                  )
                })}
                {jobs.length > 5 && (
                  <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', textAlign: 'center' }}>
                    +{jobs.length - 5} more jobs
                  </Typography>
                )}
              </Box>
            </GameCard>
          </Grid>
        )}

        <Grid
          item
          xs={12}
          md={agent.ecosystem ? 6 : 12}
          component={motion.div}
          variants={staggerItemVariants}
        >
          <GameCard variant="default" size="md" sx={{ p: 2.5, height: '100%' }}>
            <Typography
              variant="overline"
              sx={{
                color: 'var(--game-primary)',
                fontWeight: 700,
                letterSpacing: '0.15em',
                mb: 1.5,
                display: 'block',
              }}
            >
              Access
            </Typography>
            <Box
              sx={{
                display: 'grid',
                gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
                gap: 2,
              }}
            >
              <Box>
                <Typography
                  variant="caption"
                  sx={{ color: 'var(--game-text-muted)', fontWeight: 600, display: 'block', mb: 1 }}
                >
                  ENABLED
                </Typography>
                <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.75 }}>
                  {[
                    { key: 'chat', label: 'Chat', enabled: agent.can_chat },
                    { key: 'fork', label: 'Remix/Fork', enabled: agent.can_fork },
                    { key: 'embed', label: 'Embed', enabled: agent.can_embed },
                    { key: 'rate', label: 'Rate & review', enabled: agent.can_rate },
                  ]
                    .filter((item) => item.enabled)
                    .map((item) => (
                      <Box key={item.key} sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <GameStatusDot tone="success" size="xs" />
                        <Typography
                          variant="body2"
                          sx={{ color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)' }}
                        >
                          {item.label}
                        </Typography>
                      </Box>
                    ))}
                  {![agent.can_chat, agent.can_fork, agent.can_embed, agent.can_rate].some(Boolean) && (
                    <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', fontStyle: 'italic' }}>
                      View-only
                    </Typography>
                  )}
                </Box>
              </Box>

              <Box>
                <Typography
                  variant="caption"
                  sx={{ color: 'var(--game-text-muted)', fontWeight: 600, display: 'block', mb: 1 }}
                >
                  STATUS
                </Typography>
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, mb: 1 }}>
                  <GameChip
                    size="small"
                    label={agent.listed ? 'Listed' : 'Unlisted'}
                    sx={{
                      bgcolor: agent.listed ? 'var(--game-success)' : 'var(--game-surface-medium)',
                      color: agent.listed ? '#000' : 'var(--game-text-muted)',
                      fontWeight: 700,
                      fontSize: '0.7rem',
                    }}
                  />
                  {agent.rate_limited && (
                    <GameChip
                      size="small"
                      icon={<LockIcon sx={{ fontSize: 12 }} />}
                      label="Rate limited"
                      sx={{
                        bgcolor: 'var(--game-warning)',
                        color: '#000',
                        fontWeight: 700,
                        fontSize: '0.7rem',
                        '& .MuiChip-icon': { color: '#000' },
                      }}
                    />
                  )}
                </Box>
                {(agent.chat_rate_limits?.per_hour || agent.chat_rate_limits?.per_day) && (
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block' }}>
                    Limits: {agent.chat_rate_limits.per_hour ? `${agent.chat_rate_limits.per_hour}/hr` : ''}
                    {agent.chat_rate_limits.per_hour && agent.chat_rate_limits.per_day ? ' · ' : ''}
                    {agent.chat_rate_limits.per_day ? `${agent.chat_rate_limits.per_day}/day` : ''}
                  </Typography>
                )}
              </Box>
            </Box>

            {agent.can_chat && !isAuthenticated && (
              <Box
                sx={{
                  mt: 2,
                  pt: 2,
                  borderTop: '1px solid var(--game-border-subtle)',
                  display: 'flex',
                  gap: 1,
                  flexWrap: 'wrap',
                }}
              >
                <GameButton
                  variant="primary"
                  size="sm"
                  startIcon={<ChatIcon />}
                  onClick={() => onStartChat('private')}
                  agentId="private-guest-chat"
                  agentAction="chat"
                >
                  Private chat
                </GameButton>
                <GameButton
                  variant="secondary"
                  size="sm"
                  onClick={() => onStartChat('public')}
                  agentId="public-guest-chat"
                  agentAction="chat"
                >
                  Public chat
                </GameButton>
              </Box>
            )}
          </GameCard>
        </Grid>

        {agent.ecosystem && (
          <Grid item xs={12} md={6} component={motion.div} variants={staggerItemVariants}>
            <GameCard variant="default" size="md" glowIntensity="subtle" sx={{ p: 2.5, height: '100%' }}>
              <Typography
                variant="overline"
                sx={{
                  color: 'var(--game-primary)',
                  fontWeight: 700,
                  letterSpacing: '0.15em',
                  mb: 1.5,
                  display: 'block',
                }}
              >
                Part of
              </Typography>
              <Box sx={{ display: 'flex', gap: 2, alignItems: 'center' }}>
                <SafeAvatar
                  src={agent.ecosystem.logo_url}
                  alt={agent.ecosystem.name}
                  sx={{
                    width: 56,
                    height: 56,
                    border: '2px solid var(--game-primary-dim)',
                    boxShadow: '0 0 15px var(--game-primary-glow)',
                    flexShrink: 0,
                  }}
                  fallbackText={agent.ecosystem.name}
                />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography
                    variant="h6"
                    sx={{
                      fontWeight: 900,
                      fontFamily: 'var(--game-font-heading)',
                      color: 'var(--game-text-primary)',
                      mb: 0.5,
                    }}
                  >
                    {agent.ecosystem.name}
                  </Typography>
                  <GameButton
                    variant="secondary"
                    size="sm"
                    onClick={() => navigateWithIntent(navigate, `/discover/ecosystem/${agent.ecosystem!.slug}`)}
                    agentId={`view-ecosystem-${agent.ecosystem.slug}`}
                    agentAction="navigate"
                  >
                    View Ecosystem
                  </GameButton>
                </Box>
              </Box>
            </GameCard>
          </Grid>
        )}

        {showUnderTheHood && (
          <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
            <GameCard variant="default" size="md" sx={{ p: 2.5 }}>
              <Typography
                variant="overline"
                sx={{
                  color: 'var(--game-primary)',
                  fontWeight: 700,
                  letterSpacing: '0.15em',
                  mb: 2,
                  display: 'block',
                }}
              >
                Under the Hood
              </Typography>
              <Grid container spacing={3}>
                {showCapabilities && capabilityList.length > 0 && (
                  <Grid item xs={12} md={showTools && toolList.length > 0 ? 6 : 12}>
                    <Typography
                      variant="subtitle2"
                      sx={{
                        fontWeight: 700,
                        mb: 1.5,
                        color: 'var(--game-text-primary)',
                        fontFamily: 'var(--game-font-heading)',
                      }}
                    >
                      Capabilities
                    </Typography>
                    <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                      {capabilityList.slice(0, 12).map((cap) => (
                        <GameChip
                          key={cap}
                          label={cap}
                          size="small"
                          sx={{
                            bgcolor: 'rgba(0, 240, 255, 0.1)',
                            borderColor: 'var(--game-primary-dim)',
                            color: 'var(--game-text-secondary)',
                            fontWeight: 500,
                            border: '1px solid',
                          }}
                        />
                      ))}
                      {capabilityList.length > 12 && (
                        <GameChip
                          label={`+${capabilityList.length - 12}`}
                          size="small"
                          sx={{ bgcolor: 'transparent', color: 'var(--game-text-muted)' }}
                        />
                      )}
                    </Box>
                  </Grid>
                )}

                {showTools && toolList.length > 0 && (
                  <Grid item xs={12} md={showCapabilities && capabilityList.length > 0 ? 6 : 12}>
                    <Typography
                      variant="subtitle2"
                      sx={{
                        fontWeight: 700,
                        mb: 1.5,
                        color: 'var(--game-text-primary)',
                        fontFamily: 'var(--game-font-heading)',
                      }}
                    >
                      Tools
                    </Typography>
                    <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                      {toolList.slice(0, 12).map((tool) => (
                        <GameChip
                          key={tool}
                          label={tool}
                          size="small"
                          sx={{
                            bgcolor: 'rgba(255, 0, 255, 0.1)',
                            borderColor: 'var(--game-secondary, #ff00ff)',
                            color: 'var(--game-text-secondary)',
                            fontWeight: 500,
                            border: '1px solid',
                          }}
                        />
                      ))}
                      {toolList.length > 12 && (
                        <GameChip
                          label={`+${toolList.length - 12}`}
                          size="small"
                          sx={{ bgcolor: 'transparent', color: 'var(--game-text-muted)' }}
                        />
                      )}
                    </Box>
                  </Grid>
                )}

                {showModelDetails && (
                  <Grid item xs={12}>
                    <Box
                      sx={{
                        pt: 2,
                        borderTop: '1px solid var(--game-border-subtle)',
                        display: 'flex',
                        alignItems: 'center',
                        gap: 1.5,
                        flexWrap: 'wrap',
                      }}
                    >
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontWeight: 600 }}>
                        MODEL:
                      </Typography>
                      <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                        {agent.provider || '-'} / {agent.model || '-'}
                      </Typography>
                    </Box>
                  </Grid>
                )}
              </Grid>
            </GameCard>
          </Grid>
        )}
      </Grid>
    </Box>
  )
}

export default AgentOverview
