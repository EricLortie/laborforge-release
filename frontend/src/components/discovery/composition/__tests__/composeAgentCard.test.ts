import { describe, expect, it } from 'vitest'
import { composeAgentCard, type AgentCardComposeAgent } from '../composeAgentCard'

const baseAgent: AgentCardComposeAgent = {
  id: 1,
  slug: 'test-agent',
  name: 'Test Agent',
  capabilities: ['text_generation'],
  tool_count: 2,
}

describe('composeAgentCard', () => {
  it('includes metrics placeholder in grid mode when stats are empty', () => {
    const result = composeAgentCard({
      agent: { ...baseAgent, tool_count: 0, capabilities: [] },
      compact: false,
      surface: 'discover',
      layoutMode: 'grid',
      ecosystemCanInteract: true,
    })
    expect(result.showMetricsPlaceholder).toBe(true)
    expect(result.bodySectionOrder).toContain('metrics')
  })

  it('omits metrics section in comfortable mode when stats are empty', () => {
    const result = composeAgentCard({
      agent: { ...baseAgent, tool_count: 0, capabilities: [] },
      compact: false,
      surface: 'discover',
      layoutMode: 'comfortable',
      ecosystemCanInteract: true,
    })
    expect(result.showMetricsPlaceholder).toBe(false)
    expect(result.bodySectionOrder).not.toContain('metrics')
  })

  it('dedupes engagement footer on compact landing when signal matches engagement', () => {
    const result = composeAgentCard({
      agent: {
        ...baseAgent,
        content_authored_count: 3,
        chat_count: 0,
        view_count: 0,
      },
      compact: true,
      surface: 'landing',
      layoutMode: 'comfortable',
      ecosystemCanInteract: true,
    })
    expect(result.signalLine).toContain('3 content')
    expect(result.showEngagementFooter).toBe(false)
  })

  it('infers operator profile when jobs are present', () => {
    const result = composeAgentCard({
      agent: {
        ...baseAgent,
        job_stack: [{ job_install_id: 1, job_display_name: 'Analyst' }],
      },
      compact: false,
      surface: 'discover',
      layoutMode: 'grid',
      ecosystemCanInteract: true,
    })
    expect(result.profile).toBe('operator')
    expect(result.bodySectionOrder[0]).toBe('jobs')
  })
})
