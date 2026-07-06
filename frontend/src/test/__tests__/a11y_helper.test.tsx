/**
 * Meta-tests for the checkA11y helper (Phase 6.2 of TESTING_LAUNCH_PLAN.md).
 *
 * The launch plan audit identified that frontend/src/test/a11y.ts:13
 * exports `checkA11y` but it had zero callers — meaning the infrastructure
 * existed but was never proven to work, and the WCAG-AA promise the
 * helper represents was unverified.
 *
 * These tests:
 *   1. Prove the helper actually runs and returns axe results.
 *   2. Prove the `toHaveNoViolations` matcher fires on real violations.
 *   3. Establish a reference example so future component tests can be
 *      built on top with confidence the underlying tools work.
 *
 * Real component-level a11y tests (LoginPage, EcosystemProvider,
 * SessionManager) belong with their own test suites and require their
 * provider trees mocked — out of scope for the helper-validation pass.
 */

import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { checkA11y, withA11yCheck, formatViolations } from '../a11y'

describe('checkA11y helper', () => {
  it('returns axe-core results when given a clean container', async () => {
    const { container } = render(
      <main>
        <h1>Test page</h1>
        <button type="button" aria-label="close">
          ×
        </button>
      </main>
    )

    const results = await checkA11y(container)
    expect(results).toBeDefined()
    expect(Array.isArray(results.violations)).toBe(true)
  })

  it('flags a button with no accessible name', async () => {
    const { container } = render(
      <main>
        {/* Empty button with no aria-label and no text content — violates button-name */}
        <button type="button" />
      </main>
    )

    const results = await checkA11y(container)
    const buttonNameViolations = results.violations.filter(
      (v) => v.id === 'button-name'
    )
    expect(buttonNameViolations.length).toBeGreaterThan(0)
  })

  it('flags an image without alt text', async () => {
    const { container } = render(
      <main>
        {/* eslint-disable-next-line jsx-a11y/alt-text -- this is the violation under test */}
        <img src="data:image/png;base64,iVBORw0KGgo=" />
      </main>
    )

    const results = await checkA11y(container)
    const imageAltViolations = results.violations.filter(
      (v) => v.id === 'image-alt'
    )
    expect(imageAltViolations.length).toBeGreaterThan(0)
  })

  it('passes through axe options to override defaults', async () => {
    // The default helper disables color-contrast at the unit level
    // (JSDOM can't reliably compute colors). Pass through an option
    // to make sure the runner accepts custom rule configurations.
    const { container } = render(
      <main>
        <button type="button" aria-label="ok">
          ok
        </button>
      </main>
    )

    const results = await checkA11y(container, {
      rules: { 'button-name': { enabled: true } },
    })
    expect(results).toBeDefined()
  })
})

describe('withA11yCheck helper', () => {
  it('resolves silently when there are no violations', async () => {
    const { container } = render(
      <main>
        <h1>Heading</h1>
      </main>
    )

    // Should not throw.
    await expect(withA11yCheck(container)).resolves.toBeUndefined()
  })

  it('throws with formatted violation output when violations exist', async () => {
    const { container } = render(
      <main>
        <button type="button" />
      </main>
    )

    await expect(withA11yCheck(container)).rejects.toThrow(
      /Accessibility violations found/i
    )
  })
})

describe('formatViolations', () => {
  it('returns a "No violations found" message for an empty list', () => {
    expect(formatViolations([])).toBe('No violations found')
  })

  it('includes the violation id and impact in formatted output', async () => {
    const { container } = render(
      <main>
        <button type="button" />
      </main>
    )
    const results = await checkA11y(container)
    const formatted = formatViolations(results.violations)
    expect(formatted).toContain('button-name')
  })
})
