import React from 'react'
import { styled } from '@mui/material'
import { Link as RouterLink } from 'react-router-dom'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * GameLearnMoreLink
 *
 * A small, theme-aware inline "learn more →" link for use inside degradation
 * notices, banners, status panels, and footers. Uses only `--game-*` CSS
 * variables, so it inherits brand overrides automatically. Navigates within the
 * SPA via react-router (no full-page reload).
 *
 * Built reusable on purpose: any "read why / learn more" affordance across the
 * public surfaces should use this rather than a bespoke <a>, so the styling and
 * behaviour stay consistent.
 */

export type GameLearnMoreLinkSize = 'sm' | 'md'

export interface GameLearnMoreLinkProps {
  /** Internal app route to navigate to (rendered via react-router Link). */
  to: string
  /** Link text. Defaults to "Learn more". A trailing arrow is appended for you. */
  children?: React.ReactNode
  /** Compact (sm) for dense strips/footers, md for banner bodies. Default sm. */
  size?: GameLearnMoreLinkSize
  /** Hide the trailing arrow. */
  hideArrow?: boolean
  /** Passthrough className. */
  className?: string
  /** Agent-accessibility identifier. */
  agentId?: string
  /** Agent-accessibility action label. */
  agentAction?: string
}

const StyledLearnMore = styled(RouterLink, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameLearnMoreLinkSize }>(({ $size }) => ({
  // `inline` (not inline-flex) so the link sits on the text baseline when dropped
  // into a sentence of banner/notice copy. The arrow is an inline-block so its
  // hover nudge transform still applies.
  display: 'inline',
  color: 'var(--game-primary, #00f0ff)',
  fontFamily: 'var(--game-font-body)',
  fontSize: $size === 'md' ? '0.875rem' : '0.8125rem',
  fontWeight: 600,
  textDecoration: 'none',
  borderBottom: '1px solid transparent',
  transition: 'color 0.15s ease, border-color 0.15s ease',
  cursor: 'pointer',

  '& .glm-arrow': {
    display: 'inline-block',
    marginLeft: '0.25em',
    transition: 'transform 0.15s ease',
  },
  '&:hover': {
    color: 'var(--game-primary-light, var(--game-primary, #00f0ff))',
    borderBottomColor: 'currentColor',
  },
  '&:hover .glm-arrow': {
    transform: 'translateX(2px)',
  },
  '&:focus-visible': {
    outline: '2px solid var(--game-primary, #00f0ff)',
    outlineOffset: '2px',
    borderRadius: '2px',
  },
}))

export const GameLearnMoreLink: React.FC<GameLearnMoreLinkProps> = ({
  to,
  children = 'Learn more',
  size = 'sm',
  hideArrow = false,
  className,
  agentId,
  agentAction = 'learn-more',
}) => (
  <StyledLearnMore
    to={to}
    $size={size}
    className={className}
    data-game-component="learn-more-link"
    data-agent-action={agentAction}
    {...(agentId ? { 'data-agent-id': agentId } : {})}
  >
    {children}
    {!hideArrow && (
      <span className="glm-arrow" aria-hidden="true">
        →
      </span>
    )}
  </StyledLearnMore>
)

export default GameLearnMoreLink
