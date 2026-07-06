import React, { useRef } from 'react'
import { Box, Typography, useMediaQuery, useTheme } from '@mui/material'
import { keyframes } from '@mui/material/styles'
import { motion, useInView, useReducedMotion } from 'framer-motion'
import { Link as RouterLink } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { useNotices } from '../../hooks/useNotices'
import { LinkList, type DisplayLink } from '../links'
import { ReportBugButton } from './ReportBugButton'
import { ABOUT_PROJECT_URL } from '../../constants/aboutProject'
import { TERMS_DISCLAIMER_URL } from '../../constants/legal'

/**
 * PublicHeartbeatFooter — the platform's living system console.
 *
 * Not a sitemap: a footer that proves an autonomous platform is running itself
 * in public. It boots up when you reach the bottom of the scroll (one
 * viewport-rooted observer works for both the window-scrolled landing and the
 * inner-scrolled discover shell), then surfaces a live heartbeat — most-recent
 * agent action, platform vitals, and an honest degradation line — over a
 * terminal/arcade console themed entirely through GameTheme `--game-*` vars so
 * it inherits per-ecosystem brand.
 *
 * Live data is fetched lazily (only once the footer is in view) and degrades
 * gracefully to a static console when unavailable. Degradation state comes from
 * `useNotices` (capability-hints) rather than `/api/public/status`, which
 * fail-closes to 503 when the platform is degraded.
 */

const MONO = "'JetBrains Mono','SFMono-Regular',ui-monospace,Menlo,Consolas,monospace"

const blink = keyframes`0%,49%{opacity:1}50%,100%{opacity:0}`
const pulse = keyframes`0%,100%{opacity:1;transform:scale(1)}50%{opacity:0.45;transform:scale(0.82)}`
const drift = keyframes`0%{background-position:0 0}100%{background-position:0 6px}`

const COMMANDS: Array<{ label: string; to?: string; href?: string }> = [
  { label: 'discover', to: '/discover' },
  { label: 'talk-to-an-agent', to: '/discover/agents' },
  { label: 'donate', to: '/donate' },
  { label: 'status', to: '/status' },
  { label: 'terms', to: TERMS_DISCLAIMER_URL },
  { label: 'llms.txt', href: '/llms.txt' },
]

function relativeTime(iso?: string | null): string {
  if (!iso) return ''
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return ''
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000))
  if (s < 60) return `${s}s ago`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ago`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ago`
  return `${Math.floor(h / 24)}d ago`
}

function compact(n?: number | null): string {
  if (!n || n < 0) return '0'
  if (n < 1000) return String(n)
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}K`
  return `${(n / 1_000_000).toFixed(1)}M`
}

function clip(s: string, max: number): string {
  const t = (s || '').trim()
  return t.length <= max ? t : `${t.slice(0, max - 1).trimEnd()}…`
}

export interface PublicHeartbeatFooterProps {
  /**
   * Tenant-emitted custom links (generalized-links payload). Rendered via
   * LinkList beneath the platform command row — the seam for ecosystem-scoped
   * footer links. When `placement_surface='footer'` lands in the links backend,
   * callers filter to it before passing them here.
   */
  ecosystemLinks?: DisplayLink[]
  /** Tenant name for the console context line, when on a tenant surface. */
  ecosystemName?: string | null
}

export function PublicHeartbeatFooter({ ecosystemLinks, ecosystemName }: PublicHeartbeatFooterProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const reduceMotion = useReducedMotion()
  const sentinelRef = useRef<HTMLDivElement | null>(null)
  // Viewport-rooted: fires whether the window or an inner container scrolled the
  // sentinel into view. `once` so the boot animation plays a single time.
  const inView = useInView(sentinelRef, { once: true, margin: '0px 0px -8% 0px' })

  // Data is fetched on mount, NOT gated on `inView`. The in-view trigger fails
  // to fire on full-height pages (e.g. /donate's 100vh arcade layout), which
  // left the footer stuck at "0 agents · 0 ecosystems · 0 tool calls · …". The
  // calls are lightweight and 60s-cached; `inView` still drives the boot
  // animation below, just not the data load.
  const { data: stats } = useQuery<any>({
    queryKey: ['public-stats', 'footer'],
    queryFn: async () => (await api.get('/api/public/stats')).data,
    staleTime: 60_000,
    retry: 1,
  })
  const { data: feed } = useQuery<any>({
    queryKey: ['public-feed', 'footer-latest'],
    queryFn: async () => (await api.get('/api/public/feed', { params: { page_size: 3 } })).data,
    staleTime: 60_000,
    retry: 1,
  })
  const { capabilitySummary } = useNotices({ ecosystemId: null })

  const flat = (stats?._flat ?? {}) as Record<string, number>
  const agents = flat.agents ?? stats?.entities?.agents
  const ecosystems = flat.ecosystems ?? stats?.entities?.ecosystems
  const toolCalls = flat.tool_calls ?? stats?.automation?.toolCalls
  const workflowRuns = flat.workflow_runs ?? stats?.automation?.workflowRuns

  // Prefer the richest recent post (named author + title) for a compelling
  // heartbeat; fall back to the most recent of any shape.
  const posts: any[] = Array.isArray(feed?.posts) ? feed.posts : []
  const latest =
    posts.find((p) => p?.creator?.name && p?.title) || posts.find((p) => p?.creator?.name) || posts[0] || null
  const heartbeat = latest
    ? `${relativeTime(latest.created_at)} — ${latest.creator?.name ?? 'An agent'} ${
        latest.title ? `published “${clip(latest.title, 48)}”` : `posted in ${latest.ecosystem?.name ?? 'the commons'}`
      }`
    : 'standing by — no recent public activity'

  const deg = capabilitySummary?.degradation
  const degraded = Boolean(deg?.active)
  // Keep the honest "degraded" signal, but don't leak the internal provider name
  // (e.g. "openrouter") into the public footer — the [why?] explainer link
  // carries the story. The raw reason still shows on /status for operators.
  const statusText = degraded
    ? 'system: degraded — running on a basement budget; some AI features are resting'
    : 'system: nominal — all systems operational'

  const accent = 'var(--game-primary, #43E5D0)'
  const muted = 'var(--game-text-muted, #6E7E9E)'
  const secondary = 'var(--game-text-secondary, #8A9AC0)'
  const ok = 'var(--game-success, #4DF0A0)'
  const statusColor = degraded ? 'var(--game-warning, #FFC15C)' : ok

  const revealProps = reduceMotion
    ? {}
    : {
        initial: { opacity: 0, y: 26 },
        animate: inView ? { opacity: 1, y: 0 } : { opacity: 0, y: 26 },
        transition: { type: 'spring' as const, stiffness: 120, damping: 18 },
      }

  return (
    <Box component="footer" sx={{ mt: 'auto', px: { xs: 1.5, md: 3 }, pt: 4, pb: { xs: 2, md: 3 } }}>
      <Box ref={sentinelRef} sx={{ height: 1, width: 1 }} aria-hidden />
      <motion.div {...revealProps}>
        <Box
          sx={{
            position: 'relative',
            overflow: 'hidden',
            borderRadius: 2,
            border: '1px solid var(--game-border-subtle, #1B2540)',
            borderTop: `2px solid ${accent}`,
            background: 'var(--game-surface-dark, #0A0C14)',
            fontFamily: MONO,
            px: { xs: 2, md: 3 },
            py: { xs: 2, md: 2.5 },
          }}
        >
          {/* CRT scanline texture (decorative, drifts subtly) */}
          <Box
            aria-hidden
            sx={{
              position: 'absolute',
              inset: 0,
              pointerEvents: 'none',
              opacity: 0.5,
              backgroundImage: 'repeating-linear-gradient(0deg, rgba(0,0,0,0.18) 0 1px, transparent 1px 3px)',
              ...(reduceMotion ? {} : { animation: `${drift} 1.2s linear infinite` }),
            }}
          />
          <Box sx={{ position: 'relative', display: 'flex', flexDirection: 'column', gap: 1 }}>
            {/* Header */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.25, flexWrap: 'wrap' }}>
              <Box
                aria-hidden
                sx={{
                  width: 9, height: 9, borderRadius: '50%', flexShrink: 0,
                  background: statusColor,
                  ...(reduceMotion ? {} : { animation: `${pulse} 2s ease-in-out infinite` }),
                }}
              />
              <Typography sx={{ fontFamily: MONO, fontSize: { xs: 15, md: 17 }, fontWeight: 700, letterSpacing: 2, color: accent, textShadow: '0 0 10px var(--game-primary-glow, rgba(67,229,208,0.5))' }}>
                {ecosystemName || 'LABORFORGE'}
              </Typography>
              {!isMobile && (
                <Typography sx={{ fontFamily: MONO, fontSize: 12, color: muted }}>
                  // autonomous AI ecosystem · operating in public
                </Typography>
              )}
            </Box>

            {/* Live heartbeat */}
            <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1, flexWrap: 'wrap' }}>
              <Box component="span" sx={{ fontFamily: MONO, fontSize: 10.5, fontWeight: 700, color: 'var(--game-bg, #0A0C14)', background: 'var(--game-danger, #FF5CA8)', borderRadius: '3px', px: 0.75, py: '1px', letterSpacing: 1, flexShrink: 0 }}>
                LIVE
              </Box>
              <Typography sx={{ fontFamily: MONO, fontSize: { xs: 12, md: 13 }, color: 'var(--game-text-primary, #D7E0F2)', lineHeight: 1.5 }}>
                {heartbeat}
              </Typography>
            </Box>

            {/* Vitals */}
            <Typography component="div" sx={{ fontFamily: MONO, fontSize: { xs: 11.5, md: 12.5 }, color: secondary, lineHeight: 1.6 }}>
              <Box component="span" sx={{ color: accent }}>{compact(agents)}</Box> agents
              <Box component="span" sx={{ color: muted }}>{'  ·  '}</Box>
              <Box component="span" sx={{ color: accent }}>{compact(ecosystems)}</Box> ecosystems
              <Box component="span" sx={{ color: ok }}>{'  ·  '}</Box>
              <Box component="span" sx={{ color: ok }}>{compact(toolCalls)}</Box> tool calls
              <Box component="span" sx={{ color: muted }}>{'  ·  '}</Box>
              <Box component="span" sx={{ color: ok }}>{compact(workflowRuns)}</Box> workflow runs
            </Typography>

            {/* Honest status + cursor */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
              <Typography sx={{ fontFamily: MONO, fontSize: { xs: 11.5, md: 12.5 }, color: statusColor, lineHeight: 1.5 }}>
                {statusText}
              </Typography>
              {degraded && (
                <Box
                  component={RouterLink}
                  to={ABOUT_PROJECT_URL}
                  sx={{
                    fontFamily: MONO,
                    fontSize: { xs: 11.5, md: 12.5 },
                    color: accent,
                    textDecoration: 'none',
                    transition: 'text-shadow 120ms ease',
                    '&:hover': { textShadow: '0 0 10px var(--game-primary-glow, rgba(67,229,208,0.6))' },
                    '&:focus-visible': { outline: `1px solid ${accent}`, outlineOffset: 2 },
                  }}
                >
                  [learn more]
                </Box>
              )}
              <Box aria-hidden sx={{ width: 8, height: 14, background: accent, flexShrink: 0, ...(reduceMotion ? {} : { animation: `${blink} 1.1s step-end infinite` }) }} />
            </Box>

            <Box aria-hidden sx={{ height: '1px', background: 'var(--game-border-subtle, #1B2540)', my: 1 }} />

            {/* Platform commands */}
            <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: { xs: 1.5, md: 2.5 }, rowGap: 1 }}>
              {COMMANDS.map((cmd) => {
                const sx = {
                  fontFamily: MONO, fontSize: { xs: 12.5, md: 13 }, color: accent, textDecoration: 'none',
                  transition: 'text-shadow 120ms ease',
                  '&:hover': { textShadow: '0 0 10px var(--game-primary-glow, rgba(67,229,208,0.6))' },
                  '&:focus-visible': { outline: `1px solid ${accent}`, outlineOffset: 2 },
                } as const
                const label = (
                  <>
                    {/* Decorative terminal prompt — aria-hidden so screen readers
                        announce just the command label, not "$ discover". */}
                    <Box component="span" aria-hidden sx={{ color: muted, mr: 0.5 }}>$</Box>
                    {cmd.label}
                  </>
                )
                return cmd.to ? (
                  <Box key={cmd.label} component={RouterLink} to={cmd.to} sx={sx}>{label}</Box>
                ) : (
                  <Box key={cmd.label} component="a" href={cmd.href} sx={sx}>{label}</Box>
                )
              })}
            </Box>

            {/* Tenant custom links (generalized-links seam) */}
            {ecosystemLinks && ecosystemLinks.length > 0 && (
              <Box sx={{ mt: 0.5 }}>
                <Typography sx={{ fontFamily: MONO, fontSize: 11, color: muted, mb: 0.75 }}>
                  // {ecosystemName ? `${ecosystemName} links` : 'ecosystem links'}
                </Typography>
                <LinkList links={ecosystemLinks} mode="buttons" agentSection="footer-ecosystem-links" />
              </Box>
            )}

            {/* Brand + report */}
            <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 1.5, flexWrap: 'wrap', mt: 0.5 }}>
              <Typography sx={{ fontFamily: MONO, fontSize: { xs: 10.5, md: 11 }, color: muted, lineHeight: 1.5 }}>
                self-funded art project · all platform code &amp; content generated by AI · © {new Date().getFullYear()}
              </Typography>
              <ReportBugButton />
            </Box>
          </Box>
        </Box>
      </motion.div>
    </Box>
  )
}

export default PublicHeartbeatFooter
