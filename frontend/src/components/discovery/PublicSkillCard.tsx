import React, { useMemo } from 'react'
import BuildIcon from '@mui/icons-material/Build'
import CodeIcon from '@mui/icons-material/Code'
import ForkRightIcon from '@mui/icons-material/ForkRight'
import Inventory2Icon from '@mui/icons-material/Inventory2'
import KeyIcon from '@mui/icons-material/Key'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import type { DiscoverSkill } from '../../api/discover'
import type { PublicSkill } from '../../types/skills'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { SkillDiscoveryIcon } from '../../utils/skillDiscoveryIcons'
import {
  CARD_MIN_HEIGHTS,
  EntityBadges,
  TAG_CHIP_STYLES,
  getCardConfig,
  getCategoryColor
} from '../common'
import { GameCard, GameChip, GameTooltip } from '../game'
import { composeSkillCard } from './composition'
import type { SkillCardVariant } from './composition'
import {
  buildDiscoveryGameCardGlossProps,
  discoveryCatalogTileContainerSx,
  discoveryCardStickyFooterSx,
  DiscoveryCardDescription,
  DiscoveryCardHeader,
  DiscoveryCardStatFooter,
  DiscoveryCardTagRow,
  DiscoveryCatalogCard,
  type DiscoveryCardLayoutMode,
} from './shell'
import { CardLink, SummaryAddendum } from './shared'
import { CardStatsBar, type StatItem } from './shared/CardStatsBar'
import { DISCOVERY_CARD_TOKENS, SKILL_CARD_TOKENS } from './cardThemeTokens'

export interface PublicSkillCardProps {
  skill: PublicSkill | DiscoverSkill
  onClick?: () => void
  premium?: boolean
  variant?: SkillCardVariant
  layoutMode?: DiscoveryCardLayoutMode
  compact?: boolean
}

export function PublicSkillCard({
  skill,
  onClick,
  premium = false,
  variant = 'catalog',
  layoutMode = 'grid',
  compact = false,
}: PublicSkillCardProps) {
  const navigate = useNavigate()
  const categoryColor = getCategoryColor(skill.category)
  const composition = useMemo(
    () => composeSkillCard({ skill, variant, layoutMode, compact, surface: 'discover' }),
    [skill, variant, layoutMode, compact]
  )

  if (variant === 'compact') {
    const statsItems: StatItem[] = [
      {
        icon: <PlayArrowIcon sx={{ fontSize: 14 }} />,
        value: skill.execution_count,
        label: 'Times executed',
        activityKind: 'execution',
      },
    ]
    if (skill.fork_count > 0) {
      statsItems.push({
        icon: <ForkRightIcon sx={{ fontSize: 14 }} />,
        value: skill.fork_count,
        label: 'Times forked',
        activityKind: 'install',
      })
    }
    if (skill.required_tools && skill.required_tools.length > 0) {
      statsItems.push({
        icon: <BuildIcon sx={{ fontSize: 14 }} />,
        value: skill.required_tools.length,
        label: `${skill.required_tools.length} tools required`,
        hideIfZero: true,
      })
    }

    return (
      <DiscoveryCatalogCard
        composition={composition}
        layoutMode={layoutMode}
        compact={compact}
        premium={premium}
        minHeight={CARD_MIN_HEIGHTS.skill}
        categoryColor={categoryColor}
        onClick={onClick ? () => onClick() : undefined}
        slots={{
          title: (
            <DiscoveryCardHeader
              icon={
                <SkillDiscoveryIcon
                  iconId={skill.icon}
                  sx={{
                    color: categoryColor.text,
                    fontSize: 24,
                    mt: 0.15,
                    filter: `drop-shadow(0 0 5px ${categoryColor.glow})`,
                  }}
                />
              }
              title={skill.name}
              badges={
                <EntityBadges
                  verified={skill.verified}
                  featured={skill.featured}
                  isSystem={skill.is_system}
                  size="small"
                />
              }
              px={2}
              pt={2}
            />
          ),
          description: (
            <DiscoveryCardDescription
              text={skill.summary?.summary || skill.description || ''}
              lineClamp={3}
            />
          ),
          body: {
            tags: <DiscoveryCardTagRow tags={composition.tags} sx={{ mb: 1.5 }} />,
            stats: (
              <DiscoveryCardStatFooter
                items={statsItems}
                borderTop="1px solid var(--game-border-subtle)"
              />
            ),
          },
        }}
      />
    )
  }

  const summaryPoints = (skill.summary?.key_points || skill.summary?.use_cases || []).filter(Boolean)
  const summaryTitle = skill.summary?.title?.trim() || ''
  const summaryBody = skill.summary?.summary?.trim() || ''
  const titleDiffersFromName =
    summaryTitle.length > 0 && summaryTitle.toLowerCase() !== skill.name.trim().toLowerCase()
  const hasSummaryBlock =
    Boolean(summaryBody) || summaryPoints.length > 0 || titleDiffersFromName

  const detailStats: StatItem[] = [
    {
      icon: <CodeIcon sx={{ fontSize: 14 }} />,
      value: skill.param_count,
      label: `${skill.param_count} parameters`,
      color: 'var(--game-primary)',
    },
    {
      icon: <KeyIcon sx={{ fontSize: 14 }} />,
      value: skill.required_param_count,
      label: `${skill.required_param_count} required parameters`,
      color: 'var(--game-warning)',
    },
    {
      icon: <Inventory2Icon sx={{ fontSize: 14 }} />,
      value: skill.required_tools?.length || 0,
      label: `${skill.required_tools?.length || 0} required tools`,
      hideIfZero: true,
      color: 'var(--game-success)',
    },
  ]

  // Get card configuration from shared utility
  const cardConfig = getCardConfig({
    featured: skill.featured,
    isSystem: skill.is_system,
  })

  const handleClick = () => {
    if (onClick) {
      onClick()
    } else {
      navigateWithIntent(navigate, `/discover/skills/${skill.slug}`)
    }
  }

  return (
    <CardLink to={`/discover/skills/${skill.slug}`} ariaLabel={`View skill ${skill.display_name || skill.slug}`}>
    <GameCard
      onClick={onClick ? handleClick : undefined}
      cornerAccents
      {...buildDiscoveryGameCardGlossProps(cardConfig, { premium })}
      sx={discoveryCatalogTileContainerSx(cardConfig, { minHeight: CARD_MIN_HEIGHTS.skill })}
    >
      <Box sx={{ p: 2, pb: 2.25, flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        {/* Title row: resolved icon + name (no raw icon id in UI).
            When skill.icon_url is present we render the generated
            image; otherwise we fall back to the existing
            SkillDiscoveryIcon (which resolves skill.icon — emoji
            or MUI icon name — to a JSX node). */}
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.25, mb: 1 }}>
          {skill.icon_url ? (
            <Box
              sx={{
                width: 24,
                height: 24,
                mt: 0.15,
                borderRadius: '4px',
                overflow: 'hidden',
                flexShrink: 0,
                filter: `drop-shadow(0 0 5px ${categoryColor.glow})`,
              }}
            >
              <img
                src={skill.icon_url}
                alt=""
                width={24}
                height={24}
                style={{ width: '100%', height: '100%', objectFit: 'cover', display: 'block' }}
                onError={(e) => {
                  ;(e.currentTarget as HTMLImageElement).style.display = 'none'
                }}
              />
            </Box>
          ) : (
            <SkillDiscoveryIcon
              iconId={skill.icon}
              sx={{ color: categoryColor.text, mt: 0.15, filter: `drop-shadow(0 0 5px ${categoryColor.glow})` }}
            />
          )}
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap' }}>
              <Typography
                component="h3"
                variant="subtitle1"
                sx={{
                  fontWeight: 700,
                  fontSize: { xs: '1.05rem', sm: '1.12rem' },
                  lineHeight: 1.25,
                  color: 'var(--game-text-primary)',
                  fontFamily: 'var(--game-font-heading)',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  display: '-webkit-box',
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: 'vertical',
                }}
              >
                {skill.name}
              </Typography>
              <EntityBadges
                verified={skill.verified}
                featured={skill.featured}
                isSystem={skill.is_system}
                size="small"
              />
            </Box>
            {skill.category && (
              <GameChip
                label={skill.category}
                size="small"
                sx={{
                  mt: 0.65,
                  ...TAG_CHIP_STYLES.category(categoryColor),
                }}
              />
            )}
          </Box>
        </Box>

        {/* Description */}
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            mb: hasSummaryBlock ? 1.25 : 1.5,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: 3,
            WebkitBoxOrient: 'vertical',
            lineHeight: 1.5,
            fontSize: '0.85rem',
            minHeight: skill.description ? '2.4em' : undefined,
          }}
        >
          {skill.description || 'No description available'}
        </Typography>

        {hasSummaryBlock && (
          <SummaryAddendum
            showTitle={false}
            oneLiner={titleDiffersFromName ? summaryTitle : undefined}
            summary={summaryBody || undefined}
            points={summaryPoints}
            maxPoints={2}
            showEmptyState={false}
            sx={{ mb: 1.5, minHeight: summaryBody ? '3.25rem' : undefined }}
          />
        )}

        {/* Contract line: dense facts, one scan — not a second "summary" panel */}
        <Box
          sx={{
            px: 1,
            py: 1,
            mb: 1.25,
            borderRadius: 1,
            bgcolor: DISCOVERY_CARD_TOKENS.panelBg,
            border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
          }}
        >
          <CardStatsBar items={detailStats} variant="dense" gap={1.75} iconSize={14} />
          {skill.version && (
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                mt: 0.85,
                color: 'var(--game-text-muted)',
                fontSize: '0.65rem',
                textTransform: 'uppercase',
                letterSpacing: '0.06em',
              }}
            >
              Version {skill.version}
            </Typography>
          )}
        </Box>

        {/* Tags */}
        {skill.tags && skill.tags.length > 0 && (
          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 1.25, pt: 0.25 }}>
            {skill.tags.slice(0, 3).map((tag) => (
              <GameChip
                key={tag}
                label={tag}
                size="small"
                sx={TAG_CHIP_STYLES.default}
              />
            ))}
            {skill.tags.length > 3 && (
              <GameChip
                label={`+${skill.tags.length - 3}`}
                size="small"
                sx={TAG_CHIP_STYLES.default}
              />
            )}
          </Box>
        )}

        {/* Footer stats */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 2,
            pt: 1.25,
            pb: 0.25,
            borderTop: SKILL_CARD_TOKENS.footerBorder,
            ...discoveryCardStickyFooterSx,
          }}
        >
          <GameTooltip title="Times executed">
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <PlayArrowIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
              <Typography
                variant="caption"
                sx={{ color: 'var(--game-text-muted)' }}
              >
                {skill.execution_count.toLocaleString()}
              </Typography>
            </Box>
          </GameTooltip>
          {skill.fork_count > 0 && (
            <GameTooltip title="Times forked">
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                <ForkRightIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
                <Typography
                  variant="caption"
                  sx={{ color: 'var(--game-text-muted)' }}
                >
                  {skill.fork_count}
                </Typography>
              </Box>
            </GameTooltip>
          )}
          {skill.required_tools && skill.required_tools.length > 0 && (
            <Typography
              variant="caption"
              sx={{ color: 'var(--game-text-muted)', ml: 'auto' }}
            >
              {skill.required_tools.length} tool{skill.required_tools.length !== 1 ? 's' : ''}
            </Typography>
          )}
        </Box>
      </Box>
    </GameCard>
    </CardLink>
  )
}

export default PublicSkillCard
