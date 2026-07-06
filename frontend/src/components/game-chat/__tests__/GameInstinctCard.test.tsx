import { describe, expect, it } from 'vitest'
import { summarizeInstinctCall } from '../GameInstinctCard'
import type { ToolUsageDetail } from '../GameToolExecutionCard'

function tool(toolOutput: unknown, toolName = 'consult_instinct', status = 'completed'): ToolUsageDetail {
  return {
    tool_name: toolName,
    tool_input: { slug: 'x' },
    tool_output: typeof toolOutput === 'string' ? toolOutput : JSON.stringify(toolOutput),
    status,
  }
}

describe('summarizeInstinctCall', () => {
  it('returns null for non-instinct tools', () => {
    expect(summarizeInstinctCall(tool({}, 'web_search'))).toBeNull()
  })

  it('summarizes gonogo go / no_go with tone', () => {
    expect(summarizeInstinctCall(tool({ ok: true, kind: 'gonogo', slug: 'gonogo', output: { decision: 'go' } }))).toMatchObject({
      kind: 'gonogo', label: 'GO', tone: 'success',
    })
    expect(summarizeInstinctCall(tool({ ok: true, kind: 'gonogo', output: { decision: 'no_go' } }))).toMatchObject({
      label: 'NO-GO', tone: 'danger',
    })
  })

  it('summarizes gatekeeper, shipit, duplicate', () => {
    expect(summarizeInstinctCall(tool({ ok: true, kind: 'gatekeeper', output: { verdict: 'block' } }))).toMatchObject({ label: 'BLOCK', tone: 'danger' })
    expect(summarizeInstinctCall(tool({ ok: true, kind: 'shipit', output: { passed: true } }))).toMatchObject({ label: 'PASS', tone: 'success' })
    expect(summarizeInstinctCall(tool({ ok: true, kind: 'duplicate', output: { novel: false } }))).toMatchObject({ label: 'DUPLICATE', tone: 'warning' })
  })

  it('summarizes router and sentiment', () => {
    expect(summarizeInstinctCall(tool({ ok: true, kind: 'router', output: { label: 'bug' } }))).toMatchObject({ label: '→ bug', tone: 'primary' })
    expect(summarizeInstinctCall(tool({ ok: true, kind: 'sentiment', output: { polarity: 'neg' } }))).toMatchObject({ label: 'NEG', tone: 'danger' })
  })

  it('flags errors regardless of kind', () => {
    expect(summarizeInstinctCall(tool({ ok: false, kind: 'gonogo', error: 'boom' }))).toMatchObject({ label: 'ERROR', tone: 'danger' })
    expect(summarizeInstinctCall(tool({}, 'consult_instinct', 'error'))).toMatchObject({ label: 'ERROR', tone: 'danger' })
  })

  it('tolerates object (already-parsed) tool_output', () => {
    const t: ToolUsageDetail = {
      tool_name: 'consult_instinct',
      tool_input: { slug: 'gonogo' },
      tool_output: { ok: true, kind: 'gonogo', output: { decision: 'go' } } as unknown as string,
      status: 'completed',
    }
    expect(summarizeInstinctCall(t)).toMatchObject({ label: 'GO', tone: 'success' })
  })
})
