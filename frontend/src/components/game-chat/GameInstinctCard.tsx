import { useState, type ReactNode } from 'react'
import BoltIcon from '@mui/icons-material/Bolt'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import { Box, Collapse, IconButton, Typography, styled } from '@mui/material'
import { motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameChip } from '../game'
import type { ToolUsageDetail } from './GameToolExecutionCard'

/**
 * GameInstinctCard
 *
 * Bespoke render for `consult_instinct` tool calls — a constrained-output
 * reflex agent (see docs/architecture/INSTINCTS.md). Instead of the generic
 * tool card's "name + raw JSON", this presents the *verdict* front-and-centre,
 * shaped per contract kind (gonogo / gatekeeper / onvoice / shipit / router /
 * sentiment / loveit / tldr / duplicate), with model/tier/latency provenance
 * and a collapsible raw section.
 *
 * Backing data is the InstinctResult dict returned by InstinctService:
 *   { ok, kind, slug, output, error, latency_ms, tier, model, provider }
 */

export type Tone = 'success' | 'danger' | 'warning' | 'neutral' | 'primary'

export const TONE_CHIP: Record<Tone, 'success' | 'danger' | 'warning' | 'default' | 'primary'> = {
  success: 'success',
  danger: 'danger',
  warning: 'warning',
  neutral: 'default',
  primary: 'primary',
}

const TONE_COLOR: Record<Tone, string> = {
  success: 'var(--game-success, #00c853)',
  danger: 'var(--game-error, #ff5252)',
  warning: 'var(--game-warning, #ffb300)',
  neutral: 'var(--game-text-muted, #64748b)',
  primary: 'var(--game-primary, #00f0ff)',
}

const INSTINCT_ACCENT = 'var(--game-accent, #673ab7)' // Deep purple — matches timeline category

// ---------------------------------------------------------------------------
// Styled
// ---------------------------------------------------------------------------

const Container = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $tone: Tone }>(
  ({ $tone }) => ({
    borderRadius: '12px',
    overflow: 'hidden',
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.9))',
    border: `1px solid ${TONE_COLOR[$tone]}`,
    boxShadow: `0 0 16px ${$tone === 'neutral' ? 'rgba(103,58,183,0.18)' : 'rgba(0,0,0,0.0)'}`,
    marginBottom: '12px',
  }),
)

const Header = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '10px',
  padding: '10px 14px',
})

const IconWrap = styled(Box)({
  width: '32px',
  height: '32px',
  borderRadius: '8px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'rgba(103, 58, 183, 0.15)',
  color: INSTINCT_ACCENT,
  flexShrink: 0,
})

const Eyebrow = styled(Typography)({
  fontSize: '0.6rem',
  fontWeight: 700,
  letterSpacing: '0.12em',
  textTransform: 'uppercase',
  color: INSTINCT_ACCENT,
  lineHeight: 1.2,
  fontFamily: 'var(--game-font-heading)',
})

const Slug = styled(Typography)({
  fontSize: '0.85rem',
  fontWeight: 600,
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
  lineHeight: 1.2,
})

const Meta = styled(Typography)({
  fontSize: '0.62rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-mono, monospace)',
})

const Body = styled(Box)({
  padding: '4px 14px 14px',
  display: 'flex',
  flexDirection: 'column',
  gap: '10px',
})

const Reason = styled(Typography)({
  fontSize: '0.8rem',
  color: 'var(--game-text-secondary, #cbd5e1)',
  lineHeight: 1.45,
})

const RawBlock = styled('pre')({
  margin: 0,
  padding: '10px 12px',
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-mono, monospace)',
  color: 'var(--game-text-secondary, #cbd5e1)',
  background: 'rgba(0,0,0,0.25)',
  borderRadius: '8px',
  overflowX: 'auto',
  whiteSpace: 'pre-wrap',
  wordBreak: 'break-word',
})

const MeterTrack = styled(Box)({
  height: '6px',
  borderRadius: '3px',
  background: 'rgba(255,255,255,0.08)',
  overflow: 'hidden',
})

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function parseMaybe(v: unknown): any {
  if (v == null) return null
  if (typeof v === 'object') return v
  if (typeof v === 'string') {
    try {
      return JSON.parse(v)
    } catch {
      return null
    }
  }
  return null
}

function Meter({ value, tone }: { value: number; tone: Tone }) {
  const pct = Math.max(0, Math.min(1, value)) * 100
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
      <MeterTrack sx={{ flex: 1 }}>
        <Box sx={{ height: '100%', width: `${pct}%`, background: TONE_COLOR[tone], transition: 'width .4s ease' }} />
      </MeterTrack>
      <Meta sx={{ minWidth: 34, textAlign: 'right' }}>{pct.toFixed(0)}%</Meta>
    </Box>
  )
}

function Pill({ label, tone }: { label: string; tone: Tone }) {
  return <GameChip label={label} color={TONE_CHIP[tone]} variant="filled" size="sm" />
}

/**
 * Glanceable one-line summary of an Instinct tool call — for the inline
 * message-row indicator (so the verdict "pops" without opening the dialog).
 * Returns null for non-instinct tools. Shared with the full card so the
 * label/tone mapping lives in one place.
 */
export interface InstinctSummary {
  kind: string
  slug: string
  label: string
  tone: Tone
}

export function summarizeInstinctCall(tool: ToolUsageDetail): InstinctSummary | null {
  if (tool.tool_name !== 'consult_instinct') return null
  const input = parseMaybe(tool.tool_input) || {}
  const result = parseMaybe(tool.tool_output)
  const kind: string = (result?.kind || input?.slug || 'instinct') as string
  const slug: string = (result?.slug || input?.slug || kind) as string
  if (tool.status === 'error' || (result && result.ok === false)) {
    return { kind, slug, label: 'ERROR', tone: 'danger' }
  }
  const o = result?.output
  let label = kind.toUpperCase()
  let tone: Tone = 'neutral'
  if (o && typeof o === 'object') {
    switch (kind) {
      case 'gonogo':
        tone = o.decision === 'go' ? 'success' : 'danger'
        label = o.decision === 'go' ? 'GO' : 'NO-GO'
        break
      case 'gatekeeper':
        tone = o.verdict === 'allow' ? 'success' : 'danger'
        label = o.verdict === 'allow' ? 'ALLOW' : 'BLOCK'
        break
      case 'onvoice':
        tone = o.in_voice ? 'success' : 'warning'
        label = o.in_voice ? 'IN VOICE' : 'OFF VOICE'
        break
      case 'shipit':
        tone = o.passed ? 'success' : 'danger'
        label = o.passed ? 'PASS' : 'FAIL'
        break
      case 'router':
        tone = 'primary'
        label = o.label ? `→ ${o.label}` : 'ROUTED'
        break
      case 'sentiment':
        tone = o.polarity === 'pos' ? 'success' : o.polarity === 'neg' ? 'danger' : 'neutral'
        label = String(o.polarity || 'sentiment').toUpperCase()
        break
      case 'duplicate':
        tone = o.novel ? 'success' : 'warning'
        label = o.novel ? 'NOVEL' : 'DUPLICATE'
        break
      case 'loveit':
        tone = 'success'
        label = 'REACTED'
        break
      case 'tldr':
        tone = 'neutral'
        label = 'TL;DR'
        break
      default:
        label = kind.toUpperCase()
    }
  }
  return { kind, slug, label, tone }
}

/**
 * Render the verdict block for a given contract kind. Returns null when the
 * shape doesn't match (caller falls back to raw JSON).
 */
function Verdict({ kind, output }: { kind: string; output: any }): JSX.Element | null {
  if (!output || typeof output !== 'object') return null
  const row = (children: ReactNode) => (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>{children}</Box>
  )

  switch (kind) {
    case 'gonogo': {
      const go = output.decision === 'go'
      return (
        <>
          {row(<Pill label={go ? 'GO' : 'NO-GO'} tone={go ? 'success' : 'danger'} />)}
          {output.reason ? <Reason>{output.reason}</Reason> : null}
        </>
      )
    }
    case 'gatekeeper': {
      const allow = output.verdict === 'allow'
      return (
        <>
          {row(
            <>
              <Pill label={allow ? 'ALLOW' : 'BLOCK'} tone={allow ? 'success' : 'danger'} />
              {output.category ? <GameChip label={String(output.category)} variant="soft" size="sm" /> : null}
            </>,
          )}
          {output.reason ? <Reason>{output.reason}</Reason> : null}
        </>
      )
    }
    case 'onvoice': {
      const inVoice = !!output.in_voice
      const score = Number(output.fidelity_score ?? 0)
      const fails: string[] = Array.isArray(output.failure_modes) ? output.failure_modes : []
      return (
        <>
          {row(<Pill label={inVoice ? 'IN VOICE' : 'OFF VOICE'} tone={inVoice ? 'success' : 'warning'} />)}
          <Meter value={score} tone={inVoice ? 'success' : 'warning'} />
          {fails.length ? row(fails.map((f, i) => <GameChip key={i} label={f} variant="soft" size="sm" color="warning" />)) : null}
        </>
      )
    }
    case 'shipit': {
      const passed = !!output.passed
      const score = Number(output.score ?? 0)
      return (
        <>
          {row(<Pill label={passed ? 'PASS' : 'FAIL'} tone={passed ? 'success' : 'danger'} />)}
          <Meter value={score} tone={passed ? 'success' : 'danger'} />
          {output.reasoning ? <Reason>{output.reasoning}</Reason> : null}
        </>
      )
    }
    case 'router': {
      if (!output.label) return null
      return row(
        <>
          <Meta>routed to</Meta>
          <Pill label={String(output.label)} tone="primary" />
        </>,
      )
    }
    case 'sentiment': {
      const p = output.polarity
      const tone: Tone = p === 'pos' ? 'success' : p === 'neg' ? 'danger' : 'neutral'
      const label = p === 'pos' ? 'POSITIVE' : p === 'neg' ? 'NEGATIVE' : 'NEUTRAL'
      return (
        <>
          {row(<Pill label={label} tone={tone} />)}
          {typeof output.confidence === 'number' ? <Meter value={output.confidence} tone={tone} /> : null}
        </>
      )
    }
    case 'duplicate': {
      const novel = !!output.novel
      return (
        <>
          {row(<Pill label={novel ? 'NOVEL' : 'DUPLICATE'} tone={novel ? 'success' : 'warning'} />)}
          {!novel && output.dupe_of ? <Reason>Duplicate of: {String(output.dupe_of)}</Reason> : null}
        </>
      )
    }
    case 'loveit':
      return output.reaction ? (
        <Reason sx={{ fontStyle: 'italic', borderLeft: `3px solid ${INSTINCT_ACCENT}`, pl: 1.25 }}>
          “{String(output.reaction)}”
        </Reason>
      ) : null
    case 'tldr':
      return output.gist ? <Reason sx={{ fontWeight: 600 }}>{String(output.gist)}</Reason> : null
    default:
      return null
  }
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export interface GameInstinctCardProps {
  tool: ToolUsageDetail
  defaultExpanded?: boolean
}

export function GameInstinctCard({ tool, defaultExpanded = false }: GameInstinctCardProps) {
  const [open, setOpen] = useState(defaultExpanded)

  const input = parseMaybe(tool.tool_input) || {}
  const result = parseMaybe(tool.tool_output)
  const errored = tool.status === 'error' || (result && result.ok === false)
  const kind: string = (result?.kind || input?.slug || 'instinct') as string
  const slug: string = (result?.slug || input?.slug || kind) as string
  const output = result?.output

  const verdict = !errored ? <Verdict kind={kind} output={output} /> : null
  const tone: Tone = errored ? 'danger' : verdict ? 'success' : 'neutral'

  const metaBits = [result?.model, result?.tier, typeof result?.latency_ms === 'number' ? `${result.latency_ms}ms` : null]
    .filter(Boolean)
    .join(' · ')

  return (
    <Container $tone={tone} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}>
      <Header>
        <IconWrap>
          <BoltIcon fontSize="small" />
        </IconWrap>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Eyebrow>Instinct · {kind}</Eyebrow>
          <Slug>@{slug}</Slug>
        </Box>
        {metaBits ? <Meta sx={{ textAlign: 'right' }}>{metaBits}</Meta> : null}
        <IconButton size="small" onClick={() => setOpen((v) => !v)} sx={{ color: 'var(--game-text-muted, #64748b)' }}>
          {open ? <CollapseIcon fontSize="small" /> : <ExpandIcon fontSize="small" />}
        </IconButton>
      </Header>

      <Body>
        {errored ? (
          <>
            <Pill label="ERROR" tone="danger" />
            <Reason>{String(result?.error || 'Instinct did not return a valid verdict.')}</Reason>
          </>
        ) : verdict ? (
          verdict
        ) : (
          // Unknown kind / unexpected shape — show the validated output plainly.
          <RawBlock>{JSON.stringify(output ?? result ?? {}, null, 2)}</RawBlock>
        )}

        <Collapse in={open} unmountOnExit>
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1, pt: 1 }}>
            {input && Object.keys(input).length ? (
              <Box>
                <Meta>input</Meta>
                <RawBlock>{JSON.stringify(input, null, 2)}</RawBlock>
              </Box>
            ) : null}
            <Box>
              <Meta>raw result</Meta>
              <RawBlock>{JSON.stringify(result ?? {}, null, 2)}</RawBlock>
            </Box>
          </Box>
        </Collapse>
      </Body>
    </Container>
  )
}

export default GameInstinctCard
