import React, { useMemo, useState } from 'react'
import Build from '@mui/icons-material/Build'
import Business from '@mui/icons-material/Business'
import ExpandLess from '@mui/icons-material/ExpandLess'
import ExpandMore from '@mui/icons-material/ExpandMore'
import Schedule from '@mui/icons-material/Schedule'
import SmartToy from '@mui/icons-material/SmartToy'
import Work from '@mui/icons-material/Work'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import type { DiscoverJob } from '../../api/discover'
import { JobSummary, PublicJobInstall, PublicJobTemplate } from '../../types/jobs'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { EntityBadges, TAG_CHIP_STYLES, getCardConfig, getCategoryColor } from '../common'
import { GameButton, GameCard, GameChip } from '../game'
import { buildDiscoveryGameCardGlossProps, discoveryCatalogTileContainerSx, discoveryCardStickyFooterSx } from './shell'
import { JOB_CARD_TOKENS } from './cardThemeTokens'
import { SummaryAddendum } from './shared'
import { CardLink, CardStatsBar, type StatItem } from './shared'
// Direct imports for better tree-shaking (bundle-barrel-imports)

export interface PublicJobCardProps {
  job: PublicJobTemplate | PublicJobInstall | DiscoverJob
  variant?: 'catalog' | 'ecosystem' | 'agent'
  showEcosystem?: boolean
  ecosystemName?: string
  premium?: boolean
  /** When true, shows the bordered "no summary yet" placeholder. Default false for cleaner grids. */
  showEmptySummaryInsight?: boolean
  layoutMode?: import('./shell').DiscoveryCardLayoutMode
  compact?: boolean
}

function isJobInstall(job: PublicJobTemplate | PublicJobInstall | DiscoverJob): job is PublicJobInstall {
  return 'template' in job && 'release' in job
}

function isDiscoverJob(job: PublicJobTemplate | PublicJobInstall | DiscoverJob): job is DiscoverJob {
  return 'viewer_ecosystem_membership' in job || 'is_ecosystem_member' in job
}

export function PublicJobCard({
  job,
  variant = 'catalog',
  showEcosystem = false,
  ecosystemName,
  premium = false,
  showEmptySummaryInsight = false,
}: PublicJobCardProps) {
  const navigate = useNavigate()
  const [expanded, setExpanded] = useState(false)

  // Normalize data based on type
  // DiscoverJob has flat structure, PublicJobInstall has nested template
  const template = isJobInstall(job) ? job.template : job
  const category = template.category || 'core'

  // Check if user is a member (from DiscoverJob)
  const isMember = isDiscoverJob(job) ? job.is_ecosystem_member : false
  const categoryColor = getCategoryColor(category)

  // Determine if this is a system job (category === 'system')
  const isSystemJob = category === 'system'
  const cardConfig = getCardConfig({ isSystem: isSystemJob }, categoryColor)

  // Get summary if available
  const summary: JobSummary | null | undefined = template.summary

  // Use summary data when available, fallback to raw template data
  const displayTitle = template.display_name ?? ''
  const displayDescription = template.description
  const keyPoints = summary?.key_points || []
  const summaryBody = summary?.summary?.trim() || ''
  const summaryTitleLine = summary?.title?.trim() || ''
  const displayTitleNorm = displayTitle.trim().toLowerCase()
  const summaryDek =
    summaryTitleLine &&
    summaryTitleLine.toLowerCase() !== displayTitleNorm
      ? summaryTitleLine
      : ''
  const hasSummaryInsight =
    summaryBody.length > 0 || keyPoints.filter(Boolean).length > 0 || Boolean(summaryDek)

  const toolCount = template.tool_count || 0
  const taskCount = template.scheduled_task_count || 0
  const enabledTaskCount = template.enabled_task_count || 0
  const agentCount = isJobInstall(job) ? job.agent_count : job.agent_count
  const installCount = isJobInstall(job) ? undefined : job.install_count

  const handleToggleExpand = (e: React.MouseEvent) => {
    e.stopPropagation()
    setExpanded(!expanded)
  }

  const handleCardClick = () => {
    if (variant === 'catalog' && template.slug) {
      navigateWithIntent(navigate, `/discover/jobs/${template.slug}`)
      return
    }
    setExpanded(!expanded)
  }

  const detailUrl = variant === 'catalog' && template.slug ? `/discover/jobs/${template.slug}` : null

  const card = (
    <GameCard
      variant="default"
      size="sm"
      interactive
      cornerAccents
      {...buildDiscoveryGameCardGlossProps(cardConfig, { premium })}
      onClick={detailUrl ? undefined : handleCardClick}
      sx={discoveryCatalogTileContainerSx(cardConfig, { alignSelf: 'stretch' })}
    >
      {/* Category strip — slug moves under title (less catalog chrome in the header) */}
      <Box
        sx={{
          px: 2,
          pt: 1.5,
          pb: 0.75,
          display: 'flex',
          alignItems: 'center',
          gap: 0.5,
        }}
      >
        <GameChip
          label={category.toUpperCase()}
          size="small"
          sx={{
            ...TAG_CHIP_STYLES.category(categoryColor),
            fontWeight: 700,
            letterSpacing: '0.05em',
            '& .MuiChip-label': { px: 1 },
          }}
        />
        {isSystemJob && <EntityBadges isSystem size="small" />}
      </Box>

      {/* Ecosystem eyebrow for global views */}
      {showEcosystem && ecosystemName && (
        <Box
          sx={{
            px: 2,
            pb: 0.5,
            display: 'flex',
            alignItems: 'center',
            gap: 0.5,
          }}
        >
          <Business sx={{ fontSize: 12, color: 'var(--game-text-muted)' }} />
          <Typography
            variant="overline"
            sx={{
              fontWeight: 600,
              lineHeight: 1,
              color: 'var(--game-text-muted)',
              letterSpacing: '0.08em',
              fontSize: '0.6rem',
            }}
          >
            {ecosystemName}
          </Typography>
        </Box>
      )}

      {/* Main Content — flex column so the stats footer lines up across a grid row */}
      <Box
        sx={{
          flexGrow: 1,
          px: 2,
          pb: 1.5,
          display: 'flex',
          flexDirection: 'column',
          minHeight: 0,
        }}
      >
        {/* Display Name with Icon — prefer generated image when
            available, fall back to the category Work icon. The
            image is wrapped in a tinted Box so the visual rhythm
            (size + glow) stays consistent with the icon variant. */}
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, mb: 0.5, flexShrink: 0 }}>
          {(template as any).icon_url ? (
            <Box
              sx={{
                width: 22,
                height: 22,
                mt: 0.2,
                borderRadius: '4px',
                overflow: 'hidden',
                flexShrink: 0,
                filter: `drop-shadow(0 0 4px ${categoryColor.glow})`,
              }}
            >
              <img
                src={(template as any).icon_url as string}
                alt=""
                width={22}
                height={22}
                style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }}
                onError={(e) => {
                  // On 404/load failure, hide so the layout still
                  // shows the title without an empty box. The
                  // upcoming render of <Work /> in the next tick is
                  // not automatic, so we just leave a 22×22 gap —
                  // acceptable for the rare missing-image case.
                  ;(e.currentTarget as HTMLImageElement).style.display = 'none'
                }}
              />
            </Box>
          ) : (
            <Work
              sx={{
                fontSize: 22,
                color: categoryColor.text,
                mt: 0.2,
                filter: `drop-shadow(0 0 4px ${categoryColor.glow})`,
              }}
            />
          )}
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography
              component="h3"
              variant="h6"
              sx={{
                fontWeight: 700,
                fontSize: { xs: '1.05rem', sm: '1.15rem' },
                lineHeight: 1.25,
                color: 'var(--game-text-primary)',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              {displayTitle.trim() || template.slug || 'Job'}
            </Typography>
            {template.slug && (
              <Typography
                variant="caption"
                sx={{
                  display: 'block',
                  mt: 0.35,
                  color: 'var(--game-text-muted)',
                  fontFamily: 'monospace',
                  fontSize: '0.65rem',
                  letterSpacing: '0.02em',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {template.slug}
              </Typography>
            )}
          </Box>
        </Box>

        <Box
          sx={{
            flex: '1 1 auto',
            display: 'flex',
            flexDirection: 'column',
            minHeight: 0,
            mb: 0.5,
          }}
        >
          {/* Description — fixed visual block in collapsed state so cards in a row share height */}
          <Typography
            variant="body2"
            component="div"
            title={displayDescription || undefined}
            sx={{
              flexShrink: 0,
              mb: hasSummaryInsight || showEmptySummaryInsight ? 1 : 0,
              lineHeight: 1.5,
              fontSize: '0.85rem',
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
              ...(expanded
                ? {
                    display: 'block',
                    maxHeight: 240,
                    overflowY: 'auto',
                  }
                : {
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    display: '-webkit-box',
                    WebkitLineClamp: 4,
                    WebkitBoxOrient: 'vertical',
                    minHeight: '6em',
                  }),
            }}
          >
            {displayDescription || 'No description available'}
          </Typography>

          {(hasSummaryInsight || showEmptySummaryInsight) && (
            <SummaryAddendum
              showTitle={false}
              oneLiner={summaryDek || undefined}
              summary={summaryBody || undefined}
              points={keyPoints}
              maxPoints={3}
              showEmptyState={showEmptySummaryInsight}
              sx={summaryBody ? { minHeight: '3rem' } : undefined}
            />
          )}

          <Box sx={{ flexGrow: 1, minHeight: 0 }} />

          {/* Expand button — only in the inline (non-catalog) variant. In the
              catalog variant the whole card is an <a> (CardLink to detailUrl), so
              this inner toggle can't preventDefault the navigation: clicking
              "More" just opens the link. There we leave the description clamped
              and the full text lives on the detail page. */}
          {!detailUrl && displayDescription && displayDescription.length > 100 && (
            <GameButton
              variant="ghost"
              size="sm"
              onClick={handleToggleExpand}
              sx={{
                alignSelf: 'flex-start',
                px: 1,
                py: 0.25,
                minWidth: 'auto',
                fontSize: '0.7rem',
                color: 'var(--game-text-muted)',
                flexShrink: 0,
              }}
            >
              {expanded ? (
                <>
                  <ExpandLess sx={{ fontSize: 14, mr: 0.5 }} />
                  Less
                </>
              ) : (
                <>
                  <ExpandMore sx={{ fontSize: 14, mr: 0.5 }} />
                  More
                </>
              )}
            </GameButton>
          )}

          {/* Install status for ecosystem variant */}
          {isJobInstall(job) && job.status !== 'installed' && (
            <GameChip
              label={job.status.toUpperCase()}
              size="small"
              sx={{
                mt: 1,
                height: 18,
                fontSize: '0.6rem',
                flexShrink: 0,
                bgcolor: job.status === 'blocked' ? JOB_CARD_TOKENS.blockedBg : JOB_CARD_TOKENS.mutedStatusBg,
                color: job.status === 'blocked' ? 'var(--game-danger)' : 'var(--game-text-secondary)',
                border: `1px solid ${job.status === 'blocked' ? JOB_CARD_TOKENS.blockedBorder : JOB_CARD_TOKENS.mutedStatusBorder}`,
              }}
            />
          )}
        </Box>
      </Box>

      {/* Stats Bar */}
      <Box
        sx={{
          px: 2,
          py: 1,
          bgcolor: 'var(--game-surface-medium)',
          borderTop: JOB_CARD_TOKENS.footerBorder,
          ...discoveryCardStickyFooterSx,
        }}
      >
        <CardStatsBar
          items={[
            {
              icon: <Build sx={{ fontSize: 14 }} />,
              value: toolCount,
              label: 'Tools in this job',
              color: 'var(--game-primary)',
            },
            {
              icon: <Schedule sx={{ fontSize: 14 }} />,
              value: `${enabledTaskCount}/${taskCount}`,
              label: `${enabledTaskCount} of ${taskCount} scheduled tasks enabled`,
              color: enabledTaskCount > 0 ? 'var(--game-success)' : undefined,
            },
            {
              icon: <SmartToy sx={{ fontSize: 14 }} />,
              value: agentCount ?? 0,
              label: 'Agents using this job',
              color: 'var(--game-accent)',
            },
            ...(installCount !== undefined ? [{
              icon: <Business sx={{ fontSize: 14 }} />,
              value: installCount,
              label: `Installed in ${installCount} ecosystems`,
              color: 'var(--game-warning)',
            }] : []),
          ]}
          variant="dense"
        />
      </Box>
    </GameCard>
  )

  if (detailUrl) {
    return (
      <CardLink to={detailUrl} ariaLabel={`View ${template.display_name || template.slug}`}>
        {card}
      </CardLink>
    )
  }
  return card
}
