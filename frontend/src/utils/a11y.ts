import type React from 'react'

/**
 * Make a non-native clickable element (a `Box`/`div`/`Paper`/`Card` that only
 * has an `onClick`) operate like a button for keyboard and assistive-tech
 * users. Spread the result onto the element so Enter/Space activate it, it's
 * focusable, and it's announced as a button:
 *
 *   <Box onClick={open} {...keyboardClickable(open)} aria-label="Open image" />
 *
 * Prefer a real `<button>`/`<a>`, MUI `Button`/`Link`/`CardActionArea`,
 * `GameCard` with `interactive`, or `CardLink` when the markup allows — reach
 * for this only when the clickable surface must stay a generic container (for
 * example because it wraps other interactive elements, which a `<button>`
 * cannot legally contain).
 */
export function keyboardClickable(activate: () => void): {
  role: 'button'
  tabIndex: 0
  onKeyDown: (event: React.KeyboardEvent) => void
} {
  return {
    role: 'button',
    tabIndex: 0,
    onKeyDown: (event: React.KeyboardEvent) => {
      // Ignore activation keys that bubbled up from a nested control (button,
      // link, input) so the container only responds to its own focus.
      if (event.target !== event.currentTarget) {
        return
      }
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault()
        activate()
      }
    },
  }
}
