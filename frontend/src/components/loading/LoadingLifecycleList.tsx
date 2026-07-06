import { Box, Typography } from '@mui/material'
import type { LoadingLifecycleRow } from '../../stores/loadingLifecycleStore'
import { selectVisibleRows } from '../../stores/loadingLifecycleStore'
import { getLifecycleGlyph } from './loadingLifecycleTokens'

export interface LoadingLifecycleListProps {
  rows: LoadingLifecycleRow[]
}

export function LoadingLifecycleList({ rows }: LoadingLifecycleListProps) {
  const { visible, overflowCount } = selectVisibleRows(rows)

  if (visible.length === 0) return null

  return (
    <Box
      component="ul"
      role="list"
      aria-live="polite"
      aria-label="Loading progress"
      sx={{
        listStyle: 'none',
        m: 0,
        mt: 2,
        p: 0,
        textAlign: 'left',
        width: '100%',
      }}
    >
      {visible.map((row) => (
        <LifecycleRow key={row.id} row={row} />
      ))}
      {overflowCount > 0 && (
        <Box component="li" sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 0.25 }}>
          <Typography
            component="span"
            sx={{
              fontFamily: 'monospace',
              fontSize: 11,
              color: 'rgba(255, 255, 255, 0.45)',
              pl: 2.5,
            }}
          >
            +{overflowCount} more
          </Typography>
        </Box>
      )}
    </Box>
  )
}

function LifecycleRow({ row }: { row: LoadingLifecycleRow }) {
  const parentGlyph = getLifecycleGlyph(row.status)
  const subGlyph = row.subLabel ? getLifecycleGlyph(row.subStatus ?? 'pending') : null
  const isActive = row.status === 'active' || row.subStatus === 'active'

  return (
    <Box
      component="li"
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        py: 0.35,
        position: 'relative',
        overflow: 'hidden',
        '@media (prefers-reduced-motion: no-preference)': isActive
          ? {
              '&::after': {
                content: '""',
                position: 'absolute',
                left: 0,
                right: 0,
                bottom: 0,
                height: 1,
                background:
                  'linear-gradient(90deg, transparent, var(--game-primary, #00f0ff), transparent)',
                animation: 'lifecycleScan 1.8s ease-in-out infinite',
              },
            }
          : undefined,
      }}
    >
      <Typography
        component="span"
        aria-hidden
        sx={{
          width: 16,
          flexShrink: 0,
          textAlign: 'center',
          fontFamily: 'monospace',
          fontSize: 12,
          lineHeight: 1,
          color: parentGlyph.color,
          animation: parentGlyph.pulse ? 'lifecyclePulse 1.2s ease-in-out infinite' : undefined,
        }}
      >
        {parentGlyph.glyph}
      </Typography>
      <Typography
        component="span"
        sx={{
          fontFamily: 'Rajdhani, sans-serif',
          fontSize: 12,
          letterSpacing: '0.04em',
          color: row.status === 'pending' ? 'rgba(255, 255, 255, 0.55)' : 'rgba(255, 255, 255, 0.88)',
        }}
      >
        {row.label}
        {row.subLabel && (
          <>
            <Typography
              component="span"
              sx={{
                mx: 0.5,
                color: 'rgba(255, 255, 255, 0.35)',
                fontWeight: 400,
              }}
            >
              ·
            </Typography>
            <Typography
              component="span"
              sx={{
                fontWeight: 400,
                color:
                  row.subStatus === 'active'
                    ? 'var(--game-primary, #00f0ff)'
                    : 'rgba(255, 255, 255, 0.45)',
              }}
            >
              {row.subLabel}
              {subGlyph && row.subStatus === 'active' && (
                <Typography
                  component="span"
                  aria-hidden
                  sx={{
                    ml: 0.5,
                    fontFamily: 'monospace',
                    fontSize: 11,
                    color: subGlyph.color,
                    animation: subGlyph.pulse ? 'lifecyclePulse 1.2s ease-in-out infinite' : undefined,
                  }}
                >
                  {subGlyph.glyph}
                </Typography>
              )}
            </Typography>
          </>
        )}
      </Typography>
      <style>{`
        @keyframes lifecyclePulse {
          0%, 100% { opacity: 0.45; }
          50% { opacity: 1; }
        }
        @keyframes lifecycleScan {
          0% { transform: translateX(-100%); opacity: 0; }
          50% { opacity: 0.6; }
          100% { transform: translateX(100%); opacity: 0; }
        }
      `}</style>
    </Box>
  )
}

export default LoadingLifecycleList
