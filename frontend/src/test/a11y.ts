import type { AxeResults, Result } from 'axe-core'
import { axe, toHaveNoViolations } from 'vitest-axe'
/**
 * Accessibility Testing Utilities
 *
 * Provides helpers for automated accessibility testing using axe-core.
 * These utilities run automatically without human intervention.
 */



// Re-export for convenience
export { axe, toHaveNoViolations }

/**
 * Run accessibility checks on a container element.
 * Returns axe results for use with expect(...).toHaveNoViolations()
 *
 * @example
 * ```tsx
 * import { checkA11y } from '../test/a11y'
 *
 * it('has no accessibility violations', async () => {
 *   const { container } = render(<MyComponent />)
 *   const results = await checkA11y(container)
 *   expect(results).toHaveNoViolations()
 * })
 * ```
 */
export async function checkA11y(
  container: Element | Document,
  options?: Parameters<typeof axe>[1]
): Promise<AxeResults> {
  return axe(container, {
    // Default rules that work well for automated testing
    rules: {
      // Skip color contrast in automated tests (visual inspection needed)
      'color-contrast': { enabled: false },
      // These are important and fully automatable
      'button-name': { enabled: true },
      'image-alt': { enabled: true },
      'label': { enabled: true },
      'link-name': { enabled: true },
      'aria-roles': { enabled: true },
      'aria-required-attr': { enabled: true },
      'aria-valid-attr': { enabled: true },
      'aria-valid-attr-value': { enabled: true },
      'duplicate-id': { enabled: true },
      'form-field-multiple-labels': { enabled: true },
      'heading-order': { enabled: true },
      'html-has-lang': { enabled: true },
      'landmark-unique': { enabled: true },
      'list': { enabled: true },
      'listitem': { enabled: true },
      'region': { enabled: false }, // Often triggers false positives in component tests
      'scrollable-region-focusable': { enabled: true },
      'tabindex': { enabled: true },
      ...options?.rules,
    },
    ...options,
  })
}

/**
 * Format axe violations for readable test output
 */
export function formatViolations(violations: Result[]): string {
  if (violations.length === 0) return 'No violations found'

  return violations
    .map((violation) => {
      const nodes = violation.nodes
        .map((node) => `    - ${node.html}\n      Fix: ${node.failureSummary}`)
        .join('\n')
      return `[${violation.impact}] ${violation.id}: ${violation.description}\n${nodes}`
    })
    .join('\n\n')
}

/**
 * Higher-order helper to add a11y checks to any render result.
 * Can be composed with existing render functions.
 *
 * @example
 * ```tsx
 * import { withA11yCheck } from '../test/a11y'
 *
 * it('component passes a11y', async () => {
 *   const { container } = render(<MyComponent />)
 *   await withA11yCheck(container)
 * })
 * ```
 */
export async function withA11yCheck(container: Element): Promise<void> {
  const results = await checkA11y(container)
  if (results.violations.length > 0) {
    throw new Error(
      `Accessibility violations found:\n${formatViolations(results.violations)}`
    )
  }
}
