import React, { useEffect, useMemo, useRef } from 'react'
import type { Node } from 'reactflow'
import { Box, Typography } from '@mui/material'
import { motion } from 'framer-motion'

import { GameCard, GameChip } from '../game'
import type { TimelineNodeData } from './TimelineNode'

export interface TimelineLiveFeedPanelProps {
  /** Same filtered set as the graph (search + layout). */
  nodes: Node<TimelineNodeData>[]
  categoryColors: Record<string, string>
  onSelect: (eventId: string, data: TimelineNodeData) => void
  /** Cap rows for DOM cost in hot live mode */
  maxItems?: number
}

function timeMs(data: TimelineNodeData): number {
  const t = data.timestamp
  if (!t) return 0
  const ms = Date.parse(t)
  return Number.isFinite(ms) ? ms : 0
}

function formatTime(timestamp?: string): string {
  if (!timestamp) return ''
  const d = new Date(timestamp)
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

/**
 * Readable, newest-first list for live mode. Complements the ReactFlow graph (structure / time)
 * without replacing it. Optional future: drive bar heights from the same event stream as
 * AmbientMusicWidget on /status — not required for correctness.
 */
export const TimelineLiveFeedPanel: React.FC<TimelineLiveFeedPanelProps> = ({
  nodes,
  categoryColors,
  onSelect,
  maxItems = 120,
}) => {
  const listRef = useRef<HTMLDivElement>(null)
  const prevHeadRef = useRef<string | null>(null)
  /** Only animate enter for the newest row when its id was not seen (avoids animating full list on first paint). */
  const enterAnimatedIdsRef = useRef<Set<string>>(new Set())

  const rows = useMemo(() => {
    const sorted = [...nodes].sort((a, b) => {
      const tb = timeMs(b.data as TimelineNodeData)
      const ta = timeMs(a.data as TimelineNodeData)
      return tb - ta
    })
    return sorted.slice(0, maxItems)
  }, [nodes, maxItems])

  const headId = rows[0]?.id ?? null

  useEffect(() => {
    if (headId && headId !== prevHeadRef.current && listRef.current) {
      prevHeadRef.current = headId
      listRef.current.scrollTo({ top: 0, behavior: 'smooth' })
    }
  }, [headId])

  return (
    <GameCard
      variant="default"
      size="sm"
      glowIntensity="subtle"
      sx={{
        display: 'flex',
        flexDirection: 'column',
        width: { xs: '100%', md: 300 },
        minWidth: { md: 280 },
        maxWidth: { xs: '100%', md: 340 },
        flexShrink: 0,
        maxHeight: { xs: 220, md: '100%' },
        borderRadius: { xs: 0, md: 1 },
        borderLeft: (t) => ({
          md: `1px solid ${t.palette.divider}`,
        }),
        borderBottom: (t) => ({
          xs: `1px solid ${t.palette.divider}`,
          md: 'none',
        }),
        overflow: 'hidden',
      }}
      data-game-component="timeline-live-feed"
    >
      <Typography
        variant="overline"
        sx={{
          px: 1.5,
          pt: 1,
          pb: 0.5,
          fontFamily: 'var(--game-font-heading)',
          color: 'var(--game-text-accent, var(--game-primary))',
          letterSpacing: '0.08em',
        }}
      >
        Live activity
      </Typography>
      <Typography variant="caption" sx={{ px: 1.5, pb: 0.75, color: 'var(--game-text-muted)' }}>
        Newest first — click to open details. Graph shows structure and time.
      </Typography>
      <Box
        ref={listRef}
        sx={{
          flex: 1,
          minHeight: { xs: 120, md: 0 },
          overflowY: 'auto',
          px: 1,
          pb: 1,
        }}
      >
        {rows.length === 0 ? (
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', px: 0.5, py: 1 }}>
            Waiting for events…
          </Typography>
        ) : (
          rows.map((node, index) => {
            const data = node.data as TimelineNodeData
            const cat = data.category || 'system'
            const accent = categoryColors[cat] || '#757575'
            const shouldEnter =
              index === 0 && !enterAnimatedIdsRef.current.has(node.id)
            if (shouldEnter) {
              enterAnimatedIdsRef.current.add(node.id)
              if (enterAnimatedIdsRef.current.size > 300) {
                enterAnimatedIdsRef.current = new Set(
                  [...enterAnimatedIdsRef.current].slice(-150)
                )
              }
            }

            return (
              <motion.div
                key={node.id}
                layout
                initial={shouldEnter ? { opacity: 0, x: 10 } : false}
                animate={{ opacity: 1, x: 0 }}
                transition={{ type: 'spring', stiffness: 420, damping: 28 }}
              >
                <Box
                  component="button"
                  type="button"
                  onClick={() => onSelect(data.event_id || node.id, data)}
                  sx={{
                    width: '100%',
                    textAlign: 'left',
                    mb: 0.75,
                    p: 1,
                    borderRadius: 1,
                    border: '1px solid',
                    borderColor: 'divider',
                    bgcolor: 'var(--game-surface-transparent)',
                    cursor: 'pointer',
                    display: 'block',
                    font: 'inherit',
                    color: 'inherit',
                    position: 'relative',
                    pl: 1.25,
                    '&:hover': {
                      bgcolor: 'var(--game-primary-glow)',
                    },
                    '&::before': {
                      content: '""',
                      position: 'absolute',
                      left: 4,
                      top: 6,
                      bottom: 6,
                      width: 3,
                      borderRadius: 1,
                      bgcolor: accent,
                    },
                  }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap', mb: 0.25 }}>
                    <GameChip
                      label={cat}
                      size="small"
                      sx={{
                        height: 18,
                        fontSize: '0.65rem',
                        bgcolor: `${accent}22`,
                        color: 'text.primary',
                        border: `1px solid ${accent}55`,
                      }}
                    />
                    <Typography variant="caption" color="text.secondary" sx={{ fontVariantNumeric: 'tabular-nums' }}>
                      {formatTime(data.timestamp)}
                    </Typography>
                  </Box>
                  <Typography
                    variant="body2"
                    sx={{
                      fontWeight: 600,
                      lineHeight: 1.3,
                      color: 'var(--game-text-primary)',
                      display: '-webkit-box',
                      WebkitLineClamp: 2,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden',
                    }}
                  >
                    {data.displayName || data.title || data.event_type || 'Event'}
                  </Typography>
                  {data.summary ? (
                    <Typography
                      variant="caption"
                      color="text.secondary"
                      sx={{
                        display: '-webkit-box',
                        WebkitLineClamp: 2,
                        WebkitBoxOrient: 'vertical',
                        overflow: 'hidden',
                        mt: 0.25,
                      }}
                    >
                      {data.summary}
                    </Typography>
                  ) : null}
                </Box>
              </motion.div>
            )
          })
        )}
      </Box>
    </GameCard>
  )
}

export default TimelineLiveFeedPanel
