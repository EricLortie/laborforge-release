/**
 * Shortcode tag → GameTheme component bindings.
 *
 * Single source of truth for what shortcodes the frontend understands.
 * Mirrors `modules/services/component_shortcodes/registry.py` — when
 * you add a tag, update both files. Unknown tags fall through to
 * plaintext in `renderShortcodes.tsx`.
 *
 * Each binding declares:
 *   - `render(attrs, children)` — pure renderer producing a React node
 *   - `allowedChildren` (optional) — restrict which tags can nest
 *
 * Children are pre-rendered React nodes; binders don't need to parse
 * markdown again.
 */

import React from 'react'
import { Box, Typography } from '@mui/material'

import {
  GameAccordion,
  GameAlert,
  GameBadge,
  GameButton,
  GameCard,
  GameChip,
  GameMetricCard,
  GamePanel,
  GameTabPanel,
  GameTabs,
} from '../../components/game'
import type {
  GameAlertSeverity,
  GameAlertVariant,
  GameBadgeSeverity,
  GameBadgeVariant,
  GameButtonSize,
  GameButtonVariant,
  GameCardSize,
  GameCardVariant,
  GameChipColor,
  GameChipVariant,
  GameMetricTrend,
  GamePanelVariant,
} from '../../components/game'
import type { AttrValue } from './shortcodes'

type Attrs = Record<string, AttrValue>

function attr(attrs: Attrs, key: string): string | undefined {
  const v = attrs[key]
  return typeof v === 'string' ? v : undefined
}

function pick<T extends string>(
  attrs: Attrs,
  key: string,
  allowed: readonly T[],
  fallback: T,
): T {
  const v = attr(attrs, key)
  return v && (allowed as readonly string[]).includes(v) ? (v as T) : fallback
}

const CARD_VARIANTS = ['default', 'elevated', 'outlined', 'ghost'] as const
const CARD_SIZES = ['sm', 'md', 'lg'] as const

const PANEL_VARIANTS = ['default', 'elevated', 'sunken', 'bordered'] as const

const CALLOUT_TYPES = ['info', 'success', 'warning', 'error'] as const
type CalloutType = (typeof CALLOUT_TYPES)[number]
const calloutToSeverity: Record<CalloutType, GameAlertSeverity> = {
  info: 'info',
  success: 'success',
  warning: 'warning',
  error: 'error',
}
const ALERT_VARIANTS = ['filled', 'outlined', 'standard'] as const

const BADGE_VARIANTS = ['default', 'outlined', 'filled'] as const
const BADGE_SEVERITIES = ['default', 'success', 'warning', 'error', 'info'] as const

const CHIP_COLORS = [
  'default',
  'primary',
  'secondary',
  'success',
  'warning',
  'error',
  'info',
] as const
const CHIP_VARIANTS = ['filled', 'outlined', 'soft'] as const

const BUTTON_VARIANTS = ['primary', 'secondary', 'ghost', 'outline'] as const
const BUTTON_SIZES = ['sm', 'md', 'lg'] as const

const METRIC_TRENDS = ['up', 'down', 'flat'] as const

export interface ShortcodeBinding {
  tag: string
  /** If set, only these tag names may appear as direct children. */
  allowedChildren?: readonly string[]
  /** Receives already-rendered children (React node) and parsed attrs. */
  render: (props: {
    attrs: Attrs
    children: React.ReactNode
    /** Raw parsed sub-tree, for components that route by tag. */
    rawChildren?: ReadonlyArray<{
      type: 'shortcode' | 'text'
      tag?: string
      attrs?: Attrs
      rendered?: React.ReactNode
      value?: string
    }>
    key?: string | number
  }) => React.ReactNode
}

// =============================================================================
// Bindings
// =============================================================================

const CardBinding: ShortcodeBinding = {
  tag: 'card',
  render: ({ attrs, children, key }) => (
    <GameCard
      key={key}
      variant={pick(attrs, 'variant', CARD_VARIANTS, 'default') as GameCardVariant}
      size={pick(attrs, 'size', CARD_SIZES, 'md') as GameCardSize}
      header={attr(attrs, 'title') ? <strong>{attr(attrs, 'title')}</strong> : undefined}
      sx={{ my: 1 }}
    >
      {children}
    </GameCard>
  ),
}

const PanelBinding: ShortcodeBinding = {
  tag: 'panel',
  render: ({ attrs, children, key }) => (
    <GamePanel
      key={key}
      variant={pick(attrs, 'variant', PANEL_VARIANTS, 'default') as GamePanelVariant}
      title={attr(attrs, 'title')}
      sx={{ my: 1 }}
    >
      {children}
    </GamePanel>
  ),
}

const TabsBinding: ShortcodeBinding = {
  tag: 'tabs',
  allowedChildren: ['tab'],
  render: ({ rawChildren, key }) => {
    const tabs = (rawChildren ?? [])
      .filter((c) => c.type === 'shortcode' && c.tag === 'tab')
      .map((c, idx) => ({
        label: attr(c.attrs ?? {}, 'label') ?? `Tab ${idx + 1}`,
        value: `tab-${idx}`,
        body: c.rendered,
      }))
    return <TabsRenderer key={key} tabs={tabs} />
  },
}

const TabsRenderer: React.FC<{
  tabs: Array<{ label: string; value: string; body?: React.ReactNode }>
}> = ({ tabs }) => {
  const [active, setActive] = React.useState(tabs[0]?.value ?? 'tab-0')
  if (tabs.length === 0) {
    return null
  }
  return (
    <Box sx={{ my: 1 }}>
      <GameTabs
        tabs={tabs.map(({ label, value }) => ({ label, value }))}
        value={active}
        onChange={setActive}
      />
      {tabs.map(({ value, body }) => (
        <GameTabPanel key={value} value={value} activeValue={active}>
          {body}
        </GameTabPanel>
      ))}
    </Box>
  )
}

const TabBinding: ShortcodeBinding = {
  tag: 'tab',
  // Tab is consumed by its parent <tabs>. Rendered standalone falls
  // through to its children to avoid losing content.
  render: ({ children, key }) => <React.Fragment key={key}>{children}</React.Fragment>,
}

const AccordionBinding: ShortcodeBinding = {
  tag: 'accordion',
  allowedChildren: ['section'],
  render: ({ rawChildren, key }) => (
    <Box key={key} sx={{ my: 1, display: 'flex', flexDirection: 'column', gap: 0.5 }}>
      {(rawChildren ?? [])
        .filter((c) => c.type === 'shortcode' && c.tag === 'section')
        .map((c, idx) => {
          const sectionAttrs = c.attrs ?? {}
          return (
            <GameAccordion
              key={idx}
              label={attr(sectionAttrs, 'title') ?? `Section ${idx + 1}`}
              defaultExpanded={
                attr(sectionAttrs, 'open') === 'true' ||
                sectionAttrs.open === true
              }
            >
              {c.rendered}
            </GameAccordion>
          )
        })}
    </Box>
  ),
}

const SectionBinding: ShortcodeBinding = {
  tag: 'section',
  render: ({ children, key }) => <React.Fragment key={key}>{children}</React.Fragment>,
}

const MetricBinding: ShortcodeBinding = {
  tag: 'metric',
  render: ({ attrs, key }) => (
    <GameMetricCard
      key={key}
      label={attr(attrs, 'label') ?? ''}
      value={attr(attrs, 'value') ?? '—'}
      trend={pick(attrs, 'trend', METRIC_TRENDS, 'none') as GameMetricTrend}
      trendValue={attr(attrs, 'delta')}
    />
  ),
}

const CalloutBinding: ShortcodeBinding = {
  tag: 'callout',
  render: ({ attrs, children, key }) => {
    const type = pick(attrs, 'type', CALLOUT_TYPES, 'info') as CalloutType
    return (
      <GameAlert
        key={key}
        severity={calloutToSeverity[type]}
        variant={pick(attrs, 'variant', ALERT_VARIANTS, 'outlined') as GameAlertVariant}
        title={attr(attrs, 'title')}
        sx={{ my: 1 }}
      >
        {children}
      </GameAlert>
    )
  },
}

const BadgeBinding: ShortcodeBinding = {
  tag: 'badge',
  render: ({ attrs, children, key }) => (
    <GameBadge
      key={key}
      variant={pick(attrs, 'variant', BADGE_VARIANTS, 'default') as GameBadgeVariant}
      severity={
        pick(attrs, 'severity', BADGE_SEVERITIES, 'default') as GameBadgeSeverity
      }
    >
      {children}
    </GameBadge>
  ),
}

const ChipBinding: ShortcodeBinding = {
  tag: 'chip',
  render: ({ attrs, children, key }) => (
    <GameChip
      key={key}
      color={pick(attrs, 'color', CHIP_COLORS, 'default') as GameChipColor}
      variant={pick(attrs, 'variant', CHIP_VARIANTS, 'filled') as GameChipVariant}
      label={children}
    />
  ),
}

const ButtonBinding: ShortcodeBinding = {
  tag: 'button',
  render: ({ attrs, children, key }) => {
    const href = attr(attrs, 'href')
    return (
      <GameButton
        key={key}
        variant={pick(attrs, 'variant', BUTTON_VARIANTS, 'primary') as GameButtonVariant}
        size={pick(attrs, 'size', BUTTON_SIZES, 'md') as GameButtonSize}
        {...(href
          ? {
              component: 'a' as const,
              href,
              target: href.startsWith('http') ? '_blank' : undefined,
              rel: href.startsWith('http') ? 'noopener noreferrer' : undefined,
            }
          : {})}
      >
        {children}
      </GameButton>
    )
  },
}

const GridBinding: ShortcodeBinding = {
  tag: 'grid',
  allowedChildren: ['col'],
  render: ({ attrs, rawChildren, key }) => {
    const columns = Number(attr(attrs, 'columns') ?? '2') || 2
    const gap = (() => {
      switch (attr(attrs, 'gap')) {
        case 'sm':
          return 1
        case 'lg':
          return 3
        default:
          return 2
      }
    })()
    const cols = (rawChildren ?? []).filter((c) => c.type === 'shortcode' && c.tag === 'col')
    return (
      <Box
        key={key}
        sx={{
          my: 1,
          display: 'grid',
          gridTemplateColumns: `repeat(${columns}, 1fr)`,
          gap,
          '@media (max-width: 600px)': {
            gridTemplateColumns: '1fr',
          },
        }}
      >
        {cols.map((c, idx) => {
          const spanRaw = attr(c.attrs ?? {}, 'span')
          const span = spanRaw ? Number(spanRaw) : undefined
          return (
            <Box
              key={idx}
              sx={span ? { gridColumn: `span ${span} / span ${span}` } : undefined}
            >
              {c.rendered}
            </Box>
          )
        })}
      </Box>
    )
  },
}

const ColBinding: ShortcodeBinding = {
  tag: 'col',
  render: ({ children, key }) => <React.Fragment key={key}>{children}</React.Fragment>,
}

const DividerBinding: ShortcodeBinding = {
  tag: 'divider',
  render: ({ attrs, key }) => {
    const label = attr(attrs, 'label')
    return label ? (
      <Box
        key={key}
        sx={{
          my: 1.5,
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          color: 'var(--game-text-secondary)',
          '&::before, &::after': {
            content: '""',
            flex: 1,
            borderTop: '1px solid var(--game-border-subtle)',
          },
        }}
      >
        <Typography variant="caption" sx={{ letterSpacing: '0.08em', textTransform: 'uppercase' }}>
          {label}
        </Typography>
      </Box>
    ) : (
      <Box
        key={key}
        sx={{
          my: 1.5,
          height: 0,
          borderTop: '1px solid var(--game-border-subtle)',
        }}
      />
    )
  },
}

export const SHORTCODE_BINDINGS: ReadonlyArray<ShortcodeBinding> = [
  CardBinding,
  PanelBinding,
  TabsBinding,
  TabBinding,
  AccordionBinding,
  SectionBinding,
  MetricBinding,
  CalloutBinding,
  BadgeBinding,
  ChipBinding,
  ButtonBinding,
  GridBinding,
  ColBinding,
  DividerBinding,
]

export const SHORTCODE_REGISTRY: ReadonlyMap<string, ShortcodeBinding> = new Map(
  SHORTCODE_BINDINGS.map((b) => [b.tag, b]),
)

export const KNOWN_SHORTCODES: ReadonlySet<string> = new Set(
  SHORTCODE_BINDINGS.map((b) => b.tag),
)
