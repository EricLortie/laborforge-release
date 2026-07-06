import React, { forwardRef } from 'react'
import ArrowForwardIcon from '@mui/icons-material/ArrowForward'
import LiveDotIcon from '@mui/icons-material/Circle'
import { Box, ButtonBase, Stack, Typography, type SxProps, type Theme } from '@mui/material'
import { GameCard, type GlowIntensity } from './GameCard'
import { GameNotice, type GameNoticeSeverity } from './GameNotice'

/**
 * GamePrimaryActionCard — the canonical "one-click into the thing this page is for"
 * surface. Composed entirely of existing game-theme primitives so every page that
 * uses it inherits the same chrome:
 *
 *   GameCard           — outer container with glow + corner accents
 *   <consumer avatar>  — typically SafeAvatar for an agent / entity face
 *   GameButton         — both primary and secondary actions (consumer-owned)
 *   GameNotice (strip) — degraded / paused state below the actions
 *
 * The component is intentionally action-agnostic so it can host:
 *   - "Chat with {agent}" / "Talk to {role}"   → GamePrimaryAgentCTA wrapper
 *   - "Run this workflow"                      → future GamePrimaryWorkflowCTA
 *   - "Open this document"                     → future GamePrimaryContentCTA
 *
 * Layout (single-column on xs, two-column on sm+):
 *
 *     ┌──────────────────────────────────────────────────────┐
 *     │  [avatar]    EYEBROW                                  │
 *     │              Title                                    │
 *     │              "Description / persona quote."           │
 *     │              [primary] [secondary]                    │
 *     │              [live-session pill]                      │
 *     │  [degraded GameNotice strip]                          │
 *     └──────────────────────────────────────────────────────┘
 *
 * The degraded slot intentionally hangs BELOW the action row so the affordance
 * stays clickable even when chat is paused at the platform level — the chat
 * surface itself owns the degraded UX after the click.
 */

export interface GamePrimaryActionCardLiveSession {
  /** Display label, e.g. `Watch live · 2 in conversation`. */
  label: string
  /** Destination URL — the consumer is responsible for routing semantics. */
  href: string
  /** Optional click handler — when supplied, the consumer's onClick wins over `href`. */
  onClick?: (event: React.MouseEvent<HTMLAnchorElement>) => void
}

export interface GamePrimaryActionCardDegraded {
  /** Short title for the strip ("Chat paused (system)"). */
  title: string
  /** Optional long-form detail revealed when the strip expands. */
  detail?: React.ReactNode
  /** Defaults to `warning`. Use `error` only for fully-blocked states. */
  severity?: GameNoticeSeverity
  /** Persistence id for the user-collapsed state. Pass a stable string. */
  collapseKey?: string
}

export interface GamePrimaryActionCardProps {
  /** Optional avatar / face rendered to the left of the content. */
  avatar?: React.ReactNode
  /** Short uppercase pre-title (e.g. `TALK TO`). */
  eyebrow?: string
  /** Main title — the imperative call-to-action ("Talk to the Curator"). */
  title: string
  /** Semantic heading level for the title. Defaults to `h2`. */
  titleComponent?: 'h1' | 'h2' | 'h3'
  /** Optional persona quote or one-line description below the title. */
  description?: React.ReactNode
  /**
   * Primary action — rendered prominently. Typically a `GameButton`. Optional:
   * omit it (and `secondaryAction`) to render an action-less card, e.g. a
   * "chat unavailable" state that shows only the entity plus a degraded notice.
   */
  primaryAction?: React.ReactNode
  /** Optional secondary action rendered beside the primary at lower visual weight. */
  secondaryAction?: React.ReactNode
  /** Optional "watch live" pill below the action row. */
  liveSession?: GamePrimaryActionCardLiveSession
  /** Optional degraded notice strip — keeps actions visible while explaining. */
  degraded?: GamePrimaryActionCardDegraded
  /** Card glow intensity — defaults to `medium`. */
  glowIntensity?: GlowIntensity
  /** Forwarded to the outer wrapper. */
  className?: string
  /** Forwarded to the outer wrapper. */
  sx?: SxProps<Theme>
  /** Agent targeting id (Claude / Bot). */
  agentId?: string
  /** Agent section label. */
  agentSection?: string
}

const LiveSessionLink: React.FC<{
  liveSession: GamePrimaryActionCardLiveSession
}> = ({ liveSession }) => (
  <ButtonBase
    component="a"
    href={liveSession.href}
    onClick={liveSession.onClick}
    focusRipple
    disableRipple
    aria-label={liveSession.label}
    sx={{
      display: 'inline-flex',
      alignItems: 'center',
      gap: 'var(--game-space-xs, 6px)',
      px: 'var(--game-space-sm, 8px)',
      py: 'var(--game-space-2xs, 4px)',
      borderRadius: 'var(--game-radius-sm, 4px)',
      color: 'var(--game-text-secondary)',
      fontFamily: 'var(--game-font-body)',
      fontSize: '0.8rem',
      letterSpacing: '0.02em',
      transition: 'color var(--game-transition-fast, 0.15s) ease',
      textDecoration: 'none',
      '&:hover': { color: 'var(--game-text-primary)' },
      '&:focus-visible': {
        outline: '2px solid var(--game-success)',
        outlineOffset: -2,
      },
    }}
  >
    <LiveDotIcon
      sx={{
        fontSize: 8,
        color: 'var(--game-success)',
        filter: 'drop-shadow(0 0 4px var(--game-success-glow))',
        // Subtle pulse on the live dot — does the implicit-meaning lift.
        animation: 'gp-primary-action-live-pulse 1.8s ease-in-out infinite',
        '@keyframes gp-primary-action-live-pulse': {
          '0%, 100%': { opacity: 1 },
          '50%': { opacity: 0.5 },
        },
      }}
    />
    {liveSession.label}
    <ArrowForwardIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
  </ButtonBase>
)

export const GamePrimaryActionCard = forwardRef<HTMLDivElement, GamePrimaryActionCardProps>(
  function GamePrimaryActionCard(
    {
      avatar,
      eyebrow,
      title,
      titleComponent = 'h2',
      description,
      primaryAction,
      secondaryAction,
      liveSession,
      degraded,
      glowIntensity = 'medium',
      className,
      sx,
      agentId,
      agentSection,
    },
    ref,
  ) {
    return (
      <GameCard
        ref={ref}
        variant="elevated"
        size="lg"
        glowIntensity={glowIntensity}
        className={className}
        sx={sx}
        agentId={agentId}
        agentContext={agentSection ? { section: agentSection } : undefined}
        data-game-component="primary-action-card"
      >
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          alignItems={{ xs: 'center', sm: 'flex-start' }}
          spacing={{ xs: 2, sm: 3 }}
          sx={{ width: '100%' }}
        >
          {avatar ? (
            <Box
              sx={{
                flexShrink: 0,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              {avatar}
            </Box>
          ) : null}

          <Box sx={{ flex: 1, minWidth: 0, textAlign: { xs: 'center', sm: 'left' } }}>
            {eyebrow ? (
              <Typography
                component="div"
                sx={{
                  fontFamily: 'var(--game-font-heading)',
                  fontSize: '0.7rem',
                  fontWeight: 700,
                  letterSpacing: '0.16em',
                  textTransform: 'uppercase',
                  color: 'var(--game-text-muted)',
                  mb: 'var(--game-space-2xs, 4px)',
                }}
              >
                {eyebrow}
              </Typography>
            ) : null}

            <Typography
              component={titleComponent}
              sx={{
                fontFamily: 'var(--game-font-display)',
                fontSize: { xs: '1.5rem', sm: '1.75rem' },
                fontWeight: 700,
                lineHeight: 1.1,
                letterSpacing: '0.02em',
                color: 'var(--game-text-primary)',
                textShadow: '0 0 24px var(--game-primary-glow)',
                mb: description ? 'var(--game-space-sm, 8px)' : 'var(--game-space-md, 12px)',
              }}
            >
              {title}
            </Typography>

            {description ? (
              <Typography
                component="div"
                sx={{
                  fontFamily: 'var(--game-font-body)',
                  fontSize: '0.95rem',
                  lineHeight: 1.5,
                  color: 'var(--game-text-secondary)',
                  fontStyle: 'italic',
                  mb: 'var(--game-space-md, 12px)',
                  // Clip to ~3 lines so persona quotes can't blow up the hero.
                  display: '-webkit-box',
                  WebkitLineClamp: 3,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                }}
              >
                {description}
              </Typography>
            ) : null}

            {primaryAction || secondaryAction || liveSession ? (
              <Stack
                direction={{ xs: 'column', sm: 'row' }}
                spacing={{ xs: 1, sm: 1.5 }}
                alignItems={{ xs: 'stretch', sm: 'center' }}
                sx={{ width: '100%' }}
              >
                {primaryAction}
                {secondaryAction ? <Box>{secondaryAction}</Box> : null}
                {liveSession ? (
                  <Box sx={{ ml: { xs: 0, sm: 'auto' } }}>
                    <LiveSessionLink liveSession={liveSession} />
                  </Box>
                ) : null}
              </Stack>
            ) : null}
          </Box>
        </Stack>

        {degraded ? (
          <Box sx={{ mt: 2 }}>
            <GameNotice
              severity={degraded.severity ?? 'warning'}
              title={degraded.title}
              collapseKey={degraded.collapseKey}
              defaultCollapsed
            >
              {degraded.detail}
            </GameNotice>
          </Box>
        ) : null}
      </GameCard>
    )
  },
)

export default GamePrimaryActionCard
