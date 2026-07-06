import React from 'react'
import { Box, Typography } from '@mui/material'
import { getCardConfig, type CategoryColor } from '../../common'
import { GameCard } from '../../game'
import type { CatalogCardCompositionBase } from '../composition/catalogCardTypes'
import { CardLink } from '../shared'
import { DISCOVERY_CARD_TOKENS } from '../cardThemeTokens'
import { DiscoveryCardShell } from './DiscoveryCardShell'
import { DiscoveryStatusRow } from './DiscoveryStatusRow'
import {
  buildDiscoveryGameCardGlossProps,
  discoveryCatalogTileContainerSx,
} from './discoveryCatalogTile'
import type { DiscoveryCardLayoutMode } from './types'

export interface DiscoveryCatalogCardSlots {
  eyebrow?: React.ReactNode
  media?: React.ReactNode
  title: React.ReactNode
  badges?: React.ReactNode
  status?: React.ReactNode
  signal?: React.ReactNode
  description?: React.ReactNode
  body?: Record<string, React.ReactNode>
  engagement?: React.ReactNode
  actions?: React.ReactNode
}

export interface DiscoveryCatalogCardProps {
  composition: CatalogCardCompositionBase
  slots: DiscoveryCatalogCardSlots
  layoutMode?: DiscoveryCardLayoutMode
  compact?: boolean
  premium?: boolean
  minHeight?: number | string
  categoryColor?: CategoryColor
  shellVariant?: 'catalog' | 'thick'
  hoverGlow?: string
  onClick?: () => void
  dataAgentId?: string
  dataAgentSection?: string
}

function SectionPlaceholder({ emptyLabel }: { emptyLabel?: string }) {
  return (
    <Box
      sx={{
        p: 1,
        borderRadius: 1,
        bgcolor: DISCOVERY_CARD_TOKENS.panelBg,
        border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
        minHeight: 36,
        display: 'flex',
        alignItems: 'center',
      }}
    >
      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.68rem' }}>
        {emptyLabel ?? '—'}
      </Typography>
    </Box>
  )
}

/**
 * Unified catalogue card renderer — shell regions only; entity adapters supply slots.
 */
export function DiscoveryCatalogCard({
  composition,
  slots,
  layoutMode = 'comfortable',
  compact = false,
  premium = false,
  minHeight,
  categoryColor,
  shellVariant = 'catalog',
  hoverGlow,
  onClick,
  dataAgentId,
  dataAgentSection,
}: DiscoveryCatalogCardProps) {
  const cardConfig = getCardConfig(composition.cardFlags, categoryColor)
  const gloss = buildDiscoveryGameCardGlossProps(cardConfig, { premium })
  const isLink = composition.navigation.mode === 'link'

  const bodySections = composition.sections.map((section) => {
    const node = slots.body?.[section.key]
    if (section.visible && node) return <React.Fragment key={section.key}>{node}</React.Fragment>
    if (!section.visible && section.placeholderInGrid && layoutMode === 'grid') {
      return <SectionPlaceholder key={section.key} emptyLabel={section.emptyLabel} />
    }
    return null
  })

  const statusNode =
    slots.status ??
    (composition.statusLine ? (
      <Box sx={{ px: 2, py: compact ? 0.25 : 0.5 }}>
        <DiscoveryStatusRow label={composition.statusLine.text} tone={composition.statusLine.tone} />
      </Box>
    ) : null)

  const signalNode =
    slots.signal ??
    (composition.signalLine ? (
      <Box sx={{ px: 2, pb: 0.5 }}>
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.75rem' }}>
          {composition.signalLine}
        </Typography>
      </Box>
    ) : null)

  const headerBlock = slots.title

  const inner = (
    <>
      {slots.eyebrow}
      {slots.media}
      {headerBlock}
      {statusNode}
      {signalNode}
      {slots.description && (
        <Box sx={{ flexGrow: 1, px: 2, py: compact ? 1 : 1.5, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
          {slots.description}
          {bodySections.length > 0 && (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: compact ? 0.75 : 1.25, mt: 1 }}>
              {bodySections}
            </Box>
          )}
        </Box>
      )}
      {!slots.description && bodySections.length > 0 && (
        <Box sx={{ flexGrow: 1, px: 2, py: 1.5, display: 'flex', flexDirection: 'column', gap: compact ? 0.75 : 1.25, minHeight: 0 }}>
          {bodySections}
        </Box>
      )}
      {composition.showEngagementFooter && slots.engagement}
      {slots.actions}
    </>
  )

  const catalogSx = discoveryCatalogTileContainerSx(cardConfig, {
    ...(minHeight != null ? { minHeight } : {}),
    ...(dataAgentId ? { position: 'relative' } : {}),
  })

  const card =
    shellVariant === 'thick' ? (
      <DiscoveryCardShell
        hoverGlow={hoverGlow ?? cardConfig.hoverGlow}
        onClick={isLink ? undefined : onClick}
        data-agent-id={dataAgentId}
        data-agent-section={dataAgentSection}
        sx={minHeight != null ? { minHeight } : undefined}
      >
        {inner}
      </DiscoveryCardShell>
    ) : (
      <GameCard
        variant="default"
        size="sm"
        interactive
        cornerAccents
        {...gloss}
        onClick={isLink ? undefined : onClick}
        data-agent-id={dataAgentId}
        data-agent-section={dataAgentSection}
        sx={catalogSx}
      >
        {inner}
      </GameCard>
    )

  if (composition.navigation.mode === 'link') {
    const { to, ariaLabel } = composition.navigation
    return (
      <CardLink to={to} ariaLabel={ariaLabel}>
        {card}
      </CardLink>
    )
  }

  return card
}
