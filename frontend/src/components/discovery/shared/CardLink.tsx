import React from 'react'
import { Link } from 'react-router-dom'

import { emitNavigationIntent } from '../../../utils/navigationLoading'

/**
 * Semantic anchor wrapper for discovery cards.
 *
 * Renders a real `<a href>` (via React Router `<Link>`) so crawlers, screen
 * readers, middle-click, and cmd-click all work — fixes the long-standing
 * "every card is a div with onClick" issue on public discover surfaces.
 *
 * Children (typically a `<GameCard>`) are rendered as-is; the wrapper resets
 * anchor styling so the card's visual treatment is preserved.
 *
 * Nested interactive elements (buttons) should call `e.preventDefault()` on
 * click if they must NOT trigger card navigation; otherwise the browser's
 * native anchor activation will navigate to the card URL.
 */
export function CardLink({
  to,
  children,
  ariaLabel,
  className,
}: {
  to: string
  children: React.ReactNode
  ariaLabel?: string
  className?: string
}) {
  return (
    <Link
      to={to}
      aria-label={ariaLabel}
      onClick={emitNavigationIntent}
      className={className}
      style={{
        textDecoration: 'none',
        color: 'inherit',
        display: 'block',
        height: '100%',
      }}
    >
      {children}
    </Link>
  )
}

export default CardLink
