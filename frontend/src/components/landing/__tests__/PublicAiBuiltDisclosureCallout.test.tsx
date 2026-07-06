import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { PublicAiBuiltDisclosureCallout } from '../PublicAiBuiltDisclosureCallout'
import { PLATFORM_AI_DISCLOSURE } from '../platformCopy'

describe('PublicAiBuiltDisclosureCallout', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('leads with the platform AI disclosure', () => {
    render(<PublicAiBuiltDisclosureCallout />)
    expect(screen.getByText(PLATFORM_AI_DISCLOSURE)).toBeInTheDocument()
  })

  it('appends the seeded statement when provided', () => {
    render(
      <PublicAiBuiltDisclosureCallout statement="Don't expect megacorp performance on a mom's basement budget." />,
    )
    expect(screen.getByText(PLATFORM_AI_DISCLOSURE)).toBeInTheDocument()
    expect(
      screen.getByText(/megacorp performance on a mom's basement budget/i),
    ).toBeInTheDocument()
  })
})
