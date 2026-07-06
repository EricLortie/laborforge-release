import React, { useEffect, useMemo, useState } from 'react'
import HistoryIcon from '@mui/icons-material/History'
import LoginIcon from '@mui/icons-material/Login'
import VerifiedIcon from '@mui/icons-material/Verified'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Alert,
  Box,
  Container,
  Divider,
  Stack,
  Typography,
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { SafeAvatar } from '../components/common/SafeAvatar'
import { GameButton, GameCard, GameChip, GameTextField } from '../components/game'
import { useSession } from '../components/SessionManager'
import {
  getRecentEcosystems,
  recordRecentEcosystem,
  type RecentEcosystem,
} from '../utils/recentEcosystems'
/**
 * PlatformLoginPage
 *
 * Platform-scope sign-in entrypoint: a searchable ecosystem picker. The actual
 * credential flow is ecosystem-scoped at `/ecosystem/:slug/login`; this page
 * helps a visitor find and choose the right ecosystem first.
 *
 * Recently used ecosystems (remembered client-side) surface at the top so
 * returning users get back in fast; everyone else gets richer discovery cards.
 */

type PublicEcosystemLite = {
  id: number
  slug: string
  name: string
  description?: string
  featured?: boolean
  is_platform?: boolean
  verified?: boolean
  health_status?: string
  is_degraded?: boolean
  created_at?: string
  last_activity?: string
  logo_url?: string
  tags?: string[]
  capabilities?: string[]
  agent_count?: number
  content_count?: number
  conversation_count?: number
  member_count?: number
  workflow_count?: number
  primary_agent?: {
    id: number
    name: string
    slug: string
    avatar_url?: string
    public_description?: string
  }
}

const CAPABILITY_LABELS: Record<string, string> = {
  workflows: 'Workflows',
  social: 'Social',
  multi_agent: 'Multi-agent',
  knowledge_base: 'Knowledge base',
  memory: 'Memory',
  voice: 'Voice',
  governance: 'Governance',
}

function humanizeCapability(c: string): string {
  return CAPABILITY_LABELS[c] || c.replace(/_/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase())
}

/** Compact "N agents · M content · …" line, only the metrics that exist. */
function ecosystemStats(eco: PublicEcosystemLite): Array<{ label: string; value: number }> {
  const candidates: Array<[string, number | undefined]> = [
    ['agents', eco.agent_count],
    ['content', eco.content_count],
    ['chats', eco.conversation_count],
    ['members', eco.member_count],
  ]
  return candidates
    .filter(([, v]) => typeof v === 'number' && (v as number) > 0)
    .slice(0, 4)
    .map(([label, value]) => ({ label, value: value as number }))
}

const clamp = (lines: number) => ({
  display: '-webkit-box',
  WebkitLineClamp: lines,
  WebkitBoxOrient: 'vertical' as const,
  overflow: 'hidden',
})

/** Rich discovery card — tells a newcomer what an ecosystem actually is. */
function EcosystemRow({
  eco,
  onPick,
}: {
  eco: PublicEcosystemLite
  onPick: (eco: PublicEcosystemLite) => void
}) {
  const stats = ecosystemStats(eco)
  const caps = (eco.capabilities || []).slice(0, 5)
  const agent = eco.primary_agent
  return (
    <GameCard
      variant="outlined"
      interactive
      glowIntensity="subtle"
      role="button"
      tabIndex={0}
      onClick={() => onPick(eco)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onPick(eco)
        }
      }}
      sx={{ width: '100%', textAlign: 'left', cursor: 'pointer' }}
    >
      <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'flex-start', py: 0.5 }}>
        <SafeAvatar
          src={eco.logo_url}
          alt={eco.name}
          variant_size="small"
          sx={{
            width: 52,
            height: 52,
            flexShrink: 0,
            bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
            border: '1px solid var(--game-border-subtle)',
            borderRadius: 'var(--game-radius-sm)',
          }}
          fallbackText={eco.name || 'E'}
        />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          {/* Name + slug */}
          <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, alignItems: 'center' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, minWidth: 0 }}>
              <Typography
                variant="subtitle1"
                sx={{ fontWeight: 900, color: 'var(--game-text-primary)' }}
                noWrap
              >
                {eco.name}
              </Typography>
              {eco.verified && (
                <VerifiedIcon sx={{ fontSize: 16, color: 'var(--game-primary)', flexShrink: 0 }} />
              )}
            </Box>
            <Typography
              variant="caption"
              sx={{
                flexShrink: 0,
                fontFamily: 'var(--game-font-mono, monospace)',
                color: 'var(--game-text-muted)',
              }}
            >
              {eco.slug}
            </Typography>
          </Box>

          {/* Badges */}
          {(eco.is_platform || eco.featured) && (
            <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap', mt: 0.75 }}>
              {eco.is_platform && (
                <GameChip
                  size="small"
                  label="Platform"
                  color="primary"
                  variant="outlined"
                  sx={{ height: 22, borderRadius: 2, fontWeight: 600 }}
                />
              )}
              {eco.featured && (
                <GameChip size="small" label="Featured" sx={{ height: 22, borderRadius: 2 }} />
              )}
            </Box>
          )}

          {/* Description — up to two lines so a newcomer gets the gist */}
          {eco.description && (
            <Typography
              variant="body2"
              sx={{ mt: 0.75, lineHeight: 1.4, color: 'var(--game-text-secondary)', ...clamp(2) }}
            >
              {eco.description}
            </Typography>
          )}

          {/* What it offers */}
          {caps.length > 0 && (
            <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', mt: 1 }}>
              {caps.map((c) => (
                <GameChip
                  key={c}
                  size="small"
                  label={humanizeCapability(c)}
                  variant="soft"
                  sx={{ height: 20, borderRadius: 2, fontSize: '0.68rem' }}
                />
              ))}
            </Box>
          )}

          {/* Primary agent + stats */}
          {(agent || stats.length > 0) && (
            <>
              <Divider sx={{ my: 1, borderColor: 'var(--game-border-subtle)' }} />
              {agent && (
                <Box sx={{ display: 'flex', gap: 0.75, alignItems: 'center', minWidth: 0 }}>
                  <SafeAvatar
                    src={agent.avatar_url}
                    alt={agent.name}
                    variant_size="thumb"
                    sx={{ width: 24, height: 24, flexShrink: 0, bgcolor: 'var(--game-surface-medium)' }}
                  >
                    <AgentIcon sx={{ fontSize: 14 }} />
                  </SafeAvatar>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)', minWidth: 0 }} noWrap>
                    <Box component="span" sx={{ fontWeight: 700, color: 'var(--game-text-primary)' }}>
                      {agent.name}
                    </Box>
                    {agent.public_description ? ` — ${agent.public_description}` : ''}
                  </Typography>
                </Box>
              )}
              {stats.length > 0 && (
                <Typography variant="caption" sx={{ display: 'block', mt: 0.5, color: 'var(--game-text-muted)' }}>
                  {stats.map((s) => `${s.value.toLocaleString()} ${s.label}`).join('  ·  ')}
                </Typography>
              )}
            </>
          )}
        </Box>
        <LoginIcon sx={{ opacity: 0.6, mt: 0.5, flexShrink: 0 }} />
      </Box>
    </GameCard>
  )
}

/** Compact quick re-entry row for a previously-used ecosystem. */
function RecentRow({
  recent,
  onPick,
}: {
  recent: RecentEcosystem
  onPick: (slug: string, name: string, logo_url?: string | null) => void
}) {
  return (
    <GameCard
      variant="outlined"
      interactive
      glowIntensity="subtle"
      role="button"
      tabIndex={0}
      onClick={() => onPick(recent.slug, recent.name, recent.logo_url)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onPick(recent.slug, recent.name, recent.logo_url)
        }
      }}
      sx={{ width: '100%', textAlign: 'left', cursor: 'pointer', py: 0.25 }}
    >
      <Box sx={{ display: 'flex', gap: 1.25, alignItems: 'center' }}>
        <SafeAvatar
          src={recent.logo_url}
          alt={recent.name}
          variant_size="thumb"
          sx={{
            width: 34,
            height: 34,
            flexShrink: 0,
            bgcolor: 'color-mix(in srgb, var(--game-primary) 10%, transparent)',
            border: '1px solid var(--game-border-subtle)',
            borderRadius: 'var(--game-radius-sm)',
          }}
          fallbackText={recent.name || 'E'}
        />
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="body2" sx={{ fontWeight: 800, color: 'var(--game-text-primary)' }} noWrap>
            {recent.name}
          </Typography>
          <Typography
            variant="caption"
            sx={{ fontFamily: 'var(--game-font-mono, monospace)', color: 'var(--game-text-muted)' }}
          >
            {recent.slug}
          </Typography>
        </Box>
        <LoginIcon sx={{ opacity: 0.6, flexShrink: 0 }} />
      </Box>
    </GameCard>
  )
}

export default function PlatformLoginPage() {
  const navigate = useNavigate()
  const location = useLocation() as any
  const [searchParams] = useSearchParams()
  const { isAuthenticated, isLoading: sessionLoading } = useSession()

  const initialReturnTo =
    (typeof location?.state?.returnTo === 'string' && location.state.returnTo) ||
    (searchParams.get('returnUrl') || searchParams.get('returnTo') || '').trim() ||
    '/discover'

  const [query, setQuery] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [recents] = useState<RecentEcosystem[]>(() => getRecentEcosystems())

  // If already authenticated, /login should not be a landing page.
  useEffect(() => {
    if (sessionLoading || !isAuthenticated) return
    ;(async () => {
      const returnUrl = (searchParams.get('returnUrl') || searchParams.get('returnTo') || '').trim()
      if (returnUrl) {
        navigate(decodeURIComponent(returnUrl), { replace: true })
        return
      }
      try {
        const resp = await api.get('/api/ecosystems')
        const raw = resp.data?.results || resp.data || []
        const list = Array.isArray(raw) ? raw : []
        const firstSlug = list?.[0]?.slug
        if (firstSlug) {
          navigate(`/ecosystem/${encodeURIComponent(firstSlug)}/dashboard`, { replace: true })
          return
        }
      } catch {
        // fall through
      }
      navigate('/my/ecosystems', { replace: true })
    })()
  }, [isAuthenticated, navigate, searchParams, sessionLoading])

  const { data: ecosystems, isLoading } = useQuery<PublicEcosystemLite[]>({
    queryKey: ['platform-login-ecosystems', query],
    queryFn: async () => {
      const params = new URLSearchParams()
      const q = query.trim()
      if (q) params.append('search', q)
      // Backend supports: recent|popular|rating|alphabetical|featured
      params.append('sort_by', q ? 'recent' : 'featured')
      params.append('limit', '25')
      const resp = await api.get(`/api/public/ecosystems?${params.toString()}`)
      const results = resp.data?.results || []
      return Array.isArray(results) ? results : []
    },
    staleTime: 15_000,
  })

  const recentSlugs = useMemo(() => new Set(recents.map((r) => r.slug)), [recents])

  // Suggested = featured/platform ecosystems, minus ones already shown in Recent.
  const suggested = useMemo(() => {
    const list = ecosystems || []
    return list.filter(
      (e) => (e.featured === true || e.is_platform === true) && !recentSlugs.has(e.slug),
    )
  }, [ecosystems, recentSlugs])

  const goToEcosystemLogin = (
    slug: string,
    name?: string,
    logo_url?: string | null,
  ) => {
    const s = (slug || '').trim()
    if (!s) return
    recordRecentEcosystem({ slug: s, name: name || s, logo_url })
    const returnUrl = encodeURIComponent(initialReturnTo)
    navigate(`/ecosystem/${encodeURIComponent(s)}/login?returnUrl=${returnUrl}`)
  }

  const isSearching = query.trim().length > 0
  const showRecents = !isSearching && recents.length > 0
  const resultsTitle = isSearching ? 'Search results' : 'Suggested ecosystems'
  const resultsList = isSearching ? ecosystems || [] : suggested

  return (
    <Container maxWidth="sm" sx={{ py: { xs: 2.5, sm: 5 } }}>
      <GameCard variant="elevated" size="lg" glowIntensity="medium" cornerAccents>
        <Typography
          variant="h4"
          sx={{
            fontWeight: 900,
            mb: 0.75,
            color: 'var(--game-text-primary)',
            textShadow: '0 0 24px color-mix(in srgb, var(--game-primary) 22%, transparent)',
          }}
        >
          Sign In
        </Typography>
        <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)', mb: 2 }}>
          Choose an ecosystem to continue — each is its own world of agents, content, and tools.
        </Typography>

        {error && (
          <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
            {error}
          </Alert>
        )}

        <Stack spacing={2}>
          <GameTextField
            fullWidth
            label="Search ecosystems"
            placeholder="Search by name, topic, or agent"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            gameVariant="search"
            gameSize="md"
            showSearchIcon
          />

          {/* Recently used — quick re-entry */}
          {showRecents && (
            <Box>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 1 }}>
                <HistoryIcon sx={{ fontSize: 18, color: 'var(--game-text-secondary)' }} />
                <Typography
                  variant="subtitle1"
                  sx={{
                    fontWeight: 900,
                    color: 'var(--game-text-primary)',
                    fontFamily: 'var(--game-font-heading)',
                  }}
                >
                  Recent
                </Typography>
              </Box>
              <Stack spacing={1}>
                {recents.map((r) => (
                  <RecentRow key={r.slug} recent={r} onPick={goToEcosystemLogin} />
                ))}
              </Stack>
            </Box>
          )}

          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Box>
            <Box sx={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', mb: 1 }}>
              <Typography
                variant="subtitle1"
                sx={{
                  fontWeight: 900,
                  color: 'var(--game-text-primary)',
                  fontFamily: 'var(--game-font-heading)',
                }}
              >
                {resultsTitle}
              </Typography>
              {!isSearching && (
                <GameButton size="sm" variant="ghost" onClick={() => navigate('/discover')}>
                  Browse Discover
                </GameButton>
              )}
            </Box>
            {isLoading ? (
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                Loading…
              </Typography>
            ) : resultsList.length === 0 ? (
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                {isSearching ? 'No matching ecosystems found.' : 'No suggested ecosystems available.'}
              </Typography>
            ) : (
              <Stack spacing={1.25}>
                {resultsList.slice(0, 12).map((eco) => (
                  <EcosystemRow
                    key={eco.id}
                    eco={eco}
                    onPick={(e) => goToEcosystemLogin(e.slug, e.name, e.logo_url)}
                  />
                ))}
              </Stack>
            )}
          </Box>
        </Stack>
      </GameCard>
    </Container>
  )
}
