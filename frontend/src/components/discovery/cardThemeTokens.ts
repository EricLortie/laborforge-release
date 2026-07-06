export const DISCOVERY_CARD_TOKENS = {
  panelBg: 'color-mix(in srgb, var(--game-text-primary) 2%, transparent)',
  panelBorder: 'var(--game-border-subtle)',
  neutralChipBg: 'color-mix(in srgb, var(--game-text-primary) 3%, transparent)',
  actionTopBorder: '1px solid var(--game-border-subtle)',
  warningBg: 'color-mix(in srgb, var(--game-warning) 12%, transparent)',
  warningBorder: 'color-mix(in srgb, var(--game-warning) 35%, transparent)',
  dangerBg: 'color-mix(in srgb, var(--game-danger) 12%, transparent)',
  dangerBorder: 'color-mix(in srgb, var(--game-danger) 35%, transparent)',
  infoBg: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
  infoBorder: 'color-mix(in srgb, var(--game-primary) 22%, transparent)',
  secondaryBg: 'color-mix(in srgb, var(--game-secondary) 12%, transparent)',
  secondaryBorder: 'color-mix(in srgb, var(--game-secondary) 28%, transparent)',
  overlayDarkBg: 'color-mix(in srgb, var(--game-surface-dark) 75%, transparent)',
  transitionNormal: 'all var(--game-transition-normal) ease-in-out',
} as const

export const PROJECT_CARD_TOKENS = {
  keyBadgeBg: (color: string) => `color-mix(in srgb, ${color} 20%, transparent)`,
  keyBadgeBorder: (color: string) => `1px solid color-mix(in srgb, ${color} 65%, transparent)`,
  iconGlow: (color: string) => `drop-shadow(0 0 4px color-mix(in srgb, ${color} 60%, transparent))`,
  progressTrackBg: 'color-mix(in srgb, var(--game-surface-medium) 90%, transparent)',
} as const

export const ROOM_CARD_TOKENS = {
  platformChipBg: 'color-mix(in srgb, var(--game-warning) 10%, transparent)',
  platformChipBorder: 'var(--game-warning)',
  ecosystemChipBg: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
  ecosystemChipBorder: 'var(--game-primary)',
  platformIconGlow: 'drop-shadow(0 0 6px color-mix(in srgb, var(--game-warning) 55%, transparent))',
  ecosystemIconGlow: 'drop-shadow(0 0 6px color-mix(in srgb, var(--game-primary) 55%, transparent))',
} as const

export const ECOSYSTEM_CARD_TOKENS = {
  heroGradient: 'linear-gradient(180deg, transparent 40%, color-mix(in srgb, var(--game-surface-dark) 70%, transparent) 100%)',
  statusDangerBg: 'color-mix(in srgb, var(--game-danger) 15%, transparent)',
  statusDangerBorder: 'color-mix(in srgb, var(--game-danger) 30%, transparent)',
  statusWarningBg: 'color-mix(in srgb, var(--game-warning) 15%, transparent)',
  statusWarningBorder: 'color-mix(in srgb, var(--game-warning) 30%, transparent)',
  primaryAgentPanelBg: 'color-mix(in srgb, var(--game-primary) 6%, transparent)',
  logoBorder: '2px solid var(--game-border-medium)',
} as const

export const SKILL_CARD_TOKENS = {
  keyPointBg: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
  keyPointBorder: 'color-mix(in srgb, var(--game-primary) 20%, transparent)',
  footerBorder: '1px solid var(--game-border-subtle)',
} as const

export const JOB_CARD_TOKENS = {
  keyPointBg: 'color-mix(in srgb, var(--game-success) 10%, transparent)',
  keyPointBorder: 'color-mix(in srgb, var(--game-success) 30%, transparent)',
  blockedBg: 'color-mix(in srgb, var(--game-danger) 15%, transparent)',
  blockedBorder: 'var(--game-danger)',
  mutedStatusBg: 'color-mix(in srgb, var(--game-text-muted) 15%, transparent)',
  mutedStatusBorder: 'var(--game-border-medium)',
  footerBorder: '1px solid var(--game-border-subtle)',
} as const

export const CONTENT_CARD_TOKENS = {
  heroTypeBadgeBg: 'color-mix(in srgb, var(--game-surface-dark) 70%, transparent)',
  infoPanelBg: 'color-mix(in srgb, var(--game-primary) 4%, transparent)',
  infoPanelBorder: 'var(--game-border-subtle)',
  filenameBorder: '1px solid var(--game-border-subtle)',
  authorHoverBg: 'color-mix(in srgb, var(--game-primary) 5%, transparent)',
} as const

export const WORKFLOW_CARD_TOKENS = {
  transitionNormal: 'all var(--game-transition-normal) ease-in-out',
  statsBorder: '1px solid var(--game-border-subtle)',
} as const
