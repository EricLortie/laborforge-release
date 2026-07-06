import { describe, expect, it } from 'vitest'

import { inferUIControlEcosystemSlug, inferUIControlPageType } from '../useUIControl'

describe('useUIControl route inference helpers', () => {
  it('maps high-value public routes to focused page types', () => {
    expect(inferUIControlPageType('/discover/agents/demo')).toBe('agent-detail')
    expect(inferUIControlPageType('/discover/workflows')).toBe('discover-workflows')
    expect(inferUIControlPageType('/discover/workflows/my-flow')).toBe('workflow-detail')
    expect(inferUIControlPageType('/discover/conversations')).toBe('discover-conversations')
    expect(inferUIControlPageType('/share/token-123')).toBe('conversation-detail')
  })

  it('extracts ecosystem slugs from public and tenant paths', () => {
    expect(inferUIControlEcosystemSlug('/discover/ecosystem/social')).toBe('social')
    expect(inferUIControlEcosystemSlug('/ecosystem/admin/settings')).toBe('admin')
    expect(inferUIControlEcosystemSlug('/discover/workflows')).toBeUndefined()
  })
})
