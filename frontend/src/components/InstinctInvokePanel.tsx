import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'

import { GamePanel, GameButton, GameTextField, GameChip } from './game'
import { invokeInstinct, type InstinctInvokeResult } from '../api'

/**
 * One-off invoke surface for a reflex Instinct: send a typed JSON input, get the
 * constrained contract output back. Distinct from chat — no conversation, one
 * call. See docs/architecture/INSTINCTS.md.
 */
export default function InstinctInvokePanel({
  slug,
  kind,
}: {
  slug: string
  kind?: string | null
}) {
  const [inputText, setInputText] = useState('{\n  "action": "describe the thing to judge"\n}')
  const [labels, setLabels] = useState('')
  const [result, setResult] = useState<InstinctInvokeResult | null>(null)
  const [clientError, setClientError] = useState<string | null>(null)

  const mutation = useMutation({
    mutationFn: async () => {
      let parsed: Record<string, any>
      try {
        parsed = inputText.trim() ? JSON.parse(inputText) : {}
      } catch (e: any) {
        throw new Error(`Input is not valid JSON: ${e?.message || e}`)
      }
      const labelList = labels.split(',').map((s) => s.trim()).filter(Boolean)
      const res = await invokeInstinct(slug, {
        input: parsed,
        labels: labelList.length ? labelList : undefined,
      })
      return res.data
    },
    onSuccess: (data) => {
      setResult(data)
      setClientError(null)
    },
    onError: (e: any) => {
      setClientError(e?.message || String(e))
      setResult(null)
    },
  })

  return (
    <GamePanel
      title="Try this Instinct"
      subtitle="Send one typed input, get the constrained output. No conversation."
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <GameTextField
          label="Input (JSON)"
          multiline
          minRows={4}
          value={inputText}
          onChange={(e) => setInputText(e.target.value)}
          fullWidth
        />
        {kind === 'router' && (
          <GameTextField
            label="Labels (comma-separated — required for router)"
            value={labels}
            onChange={(e) => setLabels(e.target.value)}
            placeholder="bug, feature, question"
            fullWidth
          />
        )}
        <div>
          <GameButton onClick={() => mutation.mutate()} disabled={mutation.isPending}>
            {mutation.isPending ? 'Running…' : 'Run Instinct'}
          </GameButton>
        </div>

        {clientError && (
          <div style={{ color: 'var(--game-danger, #e57373)', fontSize: 13 }}>{clientError}</div>
        )}

        {result && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <GameChip
                label={result.ok ? 'ok' : 'failed'}
                color={result.ok ? 'success' : 'danger'}
                variant="filled"
                size="sm"
              />
              {result.kind && <GameChip label={`kind: ${result.kind}`} variant="soft" size="sm" />}
              {typeof result.latency_ms === 'number' && (
                <GameChip label={`${result.latency_ms} ms`} variant="soft" size="sm" />
              )}
              {result.model && <GameChip label={result.model} variant="soft" size="sm" />}
            </div>
            <pre
              style={{
                margin: 0,
                padding: 12,
                borderRadius: 8,
                background: 'var(--game-surface-2, rgba(0,0,0,0.25))',
                color: 'var(--game-text, inherit)',
                fontSize: 13,
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}
            >
              {result.ok
                ? JSON.stringify(result.output ?? {}, null, 2)
                : result.error || 'Unknown error'}
            </pre>
          </div>
        )}
      </div>
    </GamePanel>
  )
}
