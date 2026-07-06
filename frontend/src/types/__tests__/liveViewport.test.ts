import { describe, expect, it } from 'vitest'
import { isLiveViewportArtifact } from '../artifacts'
import type { Artifact } from '../artifacts'

const make = (display_type: string): Artifact => ({
  artifact_id: 'a1',
  display_type: display_type as Artifact['display_type'],
  title: 'x',
  data: {},
})

describe('isLiveViewportArtifact', () => {
  it('is true for a live_viewport artifact', () => {
    expect(isLiveViewportArtifact(make('live_viewport'))).toBe(true)
  })

  it('is false for other artifact types', () => {
    expect(isLiveViewportArtifact(make('image'))).toBe(false)
    expect(isLiveViewportArtifact(make('table'))).toBe(false)
  })
})
