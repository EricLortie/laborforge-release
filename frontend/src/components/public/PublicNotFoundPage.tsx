import HomeIcon from '@mui/icons-material/Home'
import SearchOffIcon from '@mui/icons-material/SearchOff'
import TravelExploreIcon from '@mui/icons-material/TravelExplore'
import { Box, Stack, Typography } from '@mui/material'
import { useMemo } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { GameButton } from '../game'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { usePublicPageSeo } from '../../hooks/usePublicPageSeo'
import { generateDiscoverErrorMeta } from '../../utils/seo'

/**
 * PublicNotFoundPage
 *
 * Rendered for unmatched public routes (e.g. an orphaned `/discover/*` path).
 * Without it, an unmatched path left the layout outlet empty — a blank page
 * with only the global bug-report bar showing, no header, no nav, no 404 UI.
 *
 * This renders inside `PublicLayout`, so it inherits the public nav + footer
 * chrome and always gives the visitor a way back.
 */
export function PublicNotFoundPage() {
  const location = useLocation()
  const navigate = useNavigate()

  const notFoundMeta = useMemo(
    () => generateDiscoverErrorMeta({ resourceLabel: 'page', error: { message: 'The page you requested does not exist on the public discover surface.' } }),
    [],
  )
  usePublicPageSeo(notFoundMeta)

  return (
    <Box
      sx={{
        minHeight: '60vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        px: 3,
        py: { xs: 6, md: 10 },
      }}
    >
      <Stack spacing={3} alignItems="center" sx={{ maxWidth: 560, textAlign: 'center' }}>
        <SearchOffIcon sx={{ fontSize: 64, color: 'var(--game-text-muted)' }} />

        {/* Decorative oversized status code; the real heading is the line below. */}
        <Box
          aria-hidden="true"
          sx={{
            fontFamily: 'var(--game-font-heading)',
            fontSize: { xs: '3.5rem', md: '5rem' },
            lineHeight: 1,
            fontWeight: 700,
            letterSpacing: '0.08em',
            color: 'var(--game-primary)',
            textShadow: '0 0 28px color-mix(in srgb, var(--game-primary) 35%, transparent)',
          }}
        >
          404
        </Box>

        <Typography
          component="h1"
          sx={{
            fontFamily: 'var(--game-font-heading)',
            textTransform: 'uppercase',
            letterSpacing: '0.12em',
            color: 'var(--game-text-primary)',
            fontSize: { xs: '1.05rem', md: '1.35rem' },
          }}
        >
          We couldn&apos;t find that page
        </Typography>

        <Typography sx={{ color: 'var(--game-text-secondary)' }}>
          The page{' '}
          <Box
            component="code"
            sx={{
              fontFamily: 'var(--game-font-mono, monospace)',
              color: 'var(--game-text-primary)',
              backgroundColor: 'color-mix(in srgb, var(--game-surface-light) 60%, transparent)',
              border: '1px solid var(--game-border-subtle)',
              borderRadius: 'var(--game-radius-sm)',
              px: 0.75,
              py: 0.25,
              wordBreak: 'break-all',
            }}
          >
            {location.pathname}
          </Box>{' '}
          doesn&apos;t exist or may have moved.
        </Typography>

        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} sx={{ pt: 1 }}>
          <GameButton
            variant="primary"
            startIcon={<TravelExploreIcon />}
            onClick={() => navigateWithIntent(navigate, '/discover')}
          >
            Back to Discover
          </GameButton>
          <GameButton
            variant="secondary"
            startIcon={<HomeIcon />}
            onClick={() => navigateWithIntent(navigate, '/')}
          >
            Go to homepage
          </GameButton>
        </Stack>
      </Stack>
    </Box>
  )
}

export default PublicNotFoundPage
