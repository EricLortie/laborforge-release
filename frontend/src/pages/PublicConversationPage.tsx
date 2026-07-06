import React, { useEffect, useMemo, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import ChatIcon from '@mui/icons-material/Chat'
import { Box, CircularProgress, Container, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { SharedConversationResponse, getSharedConversation } from '../api'
import { GameAlert, GameButton, GameCard, GameChip, GameTextField, motion } from '../components/game'
import { GameTranscriptViewer } from '../components/game-chat/GameTranscriptViewer'
import { buildPublicAgentChatLaunchPath } from '../utils/publicChatRoutes'
import { navigateWithIntent } from '../utils/navigationLoading'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import {
  generateGenericShareConversationMeta,
  generateSharedConversationMeta,
} from '../utils/seo'
import { useWebMCP } from '../webmcp'

export default function PublicConversationPage() {
  useWebMCP('conversation-detail')
  const { token } = useParams<{ token: string }>()
  const navigate = useNavigate()
  const [data, setData] = useState<SharedConversationResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [password, setPassword] = useState('')
  const [passwordRequired, setPasswordRequired] = useState(false)
  const [authRequired, setAuthRequired] = useState(false)
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(loading)

  const visibilityLabel = (() => {
    const raw =
      data?.visibility ||
      data?.access_level ||
      (data?.conversation as { access_level?: string } | undefined)?.access_level ||
      ''
    const s = typeof raw === 'string' ? raw : String(raw || '')
    if (!s.trim()) return 'Unlisted'
    return s
      .replace(/[-_]/g, ' ')
      .replace(/\b\w/g, (char) => char.toUpperCase())
  })()

  const loadConversation = async (submittedPassword?: string) => {
    if (!token) return
    setLoading(true)
    try {
      const response = await getSharedConversation(token, submittedPassword)
      setData(response)
      setPasswordRequired(response.requires_password && !submittedPassword)
      setAuthRequired(false)
      setError(null)
    } catch (err: any) {
      const status = err?.response?.status
      if (status === 401) {
        const detail = String(err?.response?.data?.detail || '').trim()
        const isAuth = detail.toLowerCase().includes('authentication')
        if (isAuth) {
          const next = encodeURIComponent(window.location.pathname + window.location.search)
          window.location.assign(`/login?next=${next}`)
          return
        }
        setAuthRequired(isAuth)
        setPasswordRequired(!isAuth)
        setError(detail || (isAuth ? 'Sign in required to view this conversation.' : 'Password required to view this conversation.'))
      } else if (status === 410) {
        setError('This share link has expired.')
      } else if (status === 404) {
        setError('Conversation not found or sharing has been disabled.')
      } else {
        setError(err?.message || 'Failed to load shared conversation.')
      }
      setData(null)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (token) {
      loadConversation()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token])

  const sharePath = token ? `/share/conversation/${token}` : '/share/conversation'
  const pageMeta = useMemo(() => {
    if (data?.conversation?.title) {
      return generateSharedConversationMeta({
        title: data.conversation.title,
        excerpt: data.conversation.summary as string | undefined,
        sharePath,
      })
    }
    if (error) return generateGenericShareConversationMeta(sharePath)
    return null
  }, [data, error, sharePath])
  usePublicPageSeo(pageMeta)

  // If the URL arrived with a `#m-<id>` deep link, dispatch a hashchange once
  // the transcript data has painted. GameMessageList's initial-mount scroll
  // can race with framer-motion's stagger animation; firing hashchange goes
  // through the listener path which is reliable.
  useEffect(() => {
    if (!data) return
    const hash = window.location.hash
    if (!hash || !hash.startsWith('#m-')) return
    // Two rAFs ensure layout has settled after React commit.
    const raf1 = window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        window.dispatchEvent(new HashChangeEvent('hashchange'))
      })
    })
    return () => window.cancelAnimationFrame(raf1)
  }, [data])

  const handlePasswordSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    await loadConversation(password)
  }

  // Hero metadata derived from the loaded transcript. `conversation` is loosely
  // typed (Record<string, any>) so we defensively pluck the common fields.
  const conversationMeta = data?.conversation as
    | {
        title?: string | null
        id?: number | string
        ecosystem_name?: string | null
        created_at?: string | null
      }
    | undefined
  const conversationTitle =
    conversationMeta?.title?.trim() ||
    (conversationMeta?.id ? `Conversation #${conversationMeta.id}` : 'Shared conversation')
  const agent = data?.agent ?? null

  const handleContinueChat = () => {
    if (!agent?.slug) return
    navigateWithIntent(navigate, buildPublicAgentChatLaunchPath(agent.slug))
  }

  const handleOpenAgent = () => {
    if (!agent?.slug) return
    navigateWithIntent(navigate, `/discover/agent/${agent.slug}`)
  }

  return (
    <Container
      maxWidth="xl"
      sx={{
        py: { xs: 1, sm: 1.5 },
        px: { xs: 1.5, sm: 3 },
        // Desktop (md+): full-height app-like column — the conversation, not the
        // chrome, owns the viewport; the transcript flexes to fill, the page
        // footer falls below the fold.
        // Mobile: natural document flow (NOT full-height). A full-height child
        // here fights the fixed bottom dock, the heartbeat footer, and the
        // safe-area — the dock ends up covering the read-only note and the footer
        // gets wedged off-screen. Letting the page scroll as one document lets
        // PublicLayout's dock reserve + footer sit where they're meant to.
        height: { md: '100%' },
        minHeight: { md: 0 },
        display: { xs: 'block', md: 'flex' },
        flexDirection: 'column',
        gap: { md: 1.5 },
      }}
    >
      {/* Hero — renders only after the transcript loads so the title block
          isn't a placeholder during the loading/error/password flows. Keeps
          the visual rhythm consistent with the redesigned ecosystem and
          agent pages: title (h1) + metadata row + primary CTA. */}
      {data && (
        <GameCard
          variant="default"
          size="lg"
          component={motion.div}
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.3 }}
          sx={{ flexShrink: 0, mb: { xs: 1.5, md: 0 }, p: { xs: 1.5, sm: 2 } }}
          data-agent-section="conversation-hero"
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1, flexWrap: 'wrap' }}>
            <GameButton
              variant="ghost"
              size="sm"
              startIcon={<BackIcon />}
              onClick={() => navigateWithIntent(navigate, '/discover')}
              agentId="conversation-back"
              agentAction="navigate"
              sx={{ flexShrink: 0 }}
            >
              Discover
            </GameButton>
            <Typography
              variant="body2"
              sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}
            >
              Shared conversation
            </Typography>
            <Box sx={{ flex: 1 }} />
            <GameChip
              label={visibilityLabel}
              size="small"
              variant="outlined"
              sx={{
                borderColor: 'var(--game-border-medium)',
                color: 'var(--game-text-secondary)',
                bgcolor: 'color-mix(in srgb, var(--game-surface-light) 35%, transparent)',
              }}
            />
          </Box>

          <Typography
            component="h1"
            variant="h5"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
              textShadow: '0 0 10px var(--game-primary-glow)',
              mb: 0.5,
              lineHeight: 1.2,
            }}
          >
            {conversationTitle}
          </Typography>

          {/* Agent attribution + Continue CTA row. When the conversation has
              no resolvable agent (rare — multi-agent transcripts, public
              system convos) the row collapses cleanly. */}
          {agent?.slug && agent?.name ? (
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 1.5,
                flexWrap: 'wrap',
                mt: 1.5,
              }}
            >
              <Typography
                variant="body2"
                sx={{ color: 'var(--game-text-secondary)' }}
              >
                With{' '}
                <Box
                  component="button"
                  type="button"
                  onClick={handleOpenAgent}
                  sx={{
                    all: 'unset',
                    cursor: 'pointer',
                    color: 'var(--game-primary)',
                    fontWeight: 700,
                    '&:hover': { textDecoration: 'underline' },
                    '&:focus-visible': {
                      outline: '2px solid var(--game-primary)',
                      outlineOffset: 2,
                    },
                  }}
                >
                  {agent.name}
                </Box>
              </Typography>
              <Box sx={{ flex: 1 }} />
              <GameButton
                variant="primary"
                size="sm"
                startIcon={<ChatIcon />}
                onClick={handleContinueChat}
                agentId="conversation-continue-chat"
                agentAction="open-chat"
              >
                Continue this conversation
              </GameButton>
            </Box>
          ) : null}
        </GameCard>
      )}

      {/* Plain flex container (not GameCard) so the message list gets an
          unbroken flex-height chain and truly fills the viewport. GameCard wraps
          children in a block content div that collapses flex:1 unless its
          stickyFooter mode is used — which would scroll the whole transcript and
          fight GameMessageList's own scroll. The message box inside keeps its own
          border/surface, so this reads as a card without the wrapper's quirk. */}
      <Box
        sx={{
          // md+: flex-fill the column. Mobile: natural height (the message box
          // below carries an explicit height so the page flows as one document).
          flex: { md: 1 },
          minHeight: { md: 0 },
          display: 'flex',
          flexDirection: 'column',
          p: { xs: 1.5, sm: 2 },
          background: 'var(--game-surface-medium)',
          border: '1px solid var(--game-border-subtle)',
          borderRadius: 'var(--game-radius-md)',
        }}
        data-agent-section="shared-conversation"
      >
        {loading ? (
          <Box sx={{ flex: { md: 1 }, minHeight: { xs: '40vh' }, display: 'flex', alignItems: 'center', justifyContent: 'center', py: 4 }}>
            <CircularProgress sx={{ color: 'var(--game-primary)' }} />
          </Box>
        ) : (
          <Box sx={{ flex: { md: 1 }, minHeight: { md: 0 }, display: 'flex', flexDirection: 'column' }}>
            {error && (
              <GameAlert
                severity={passwordRequired ? 'info' : 'error'}
                sx={{ mb: 3 }}
              >
                {error}
              </GameAlert>
            )}

            {authRequired && (
              <Box sx={{ display: 'flex', gap: 1.5, flexWrap: 'wrap', mb: 3 }}>
                <GameButton
                  variant="primary"
                  onClick={() => {
                    const next = encodeURIComponent(window.location.pathname + window.location.search)
                    window.location.assign(`/login?next=${next}`)
                  }}
                  agentId="sign-in-to-view"
                  agentAction="login"
                >
                  Sign in to view
                </GameButton>
                <GameButton
                  variant="secondary"
                  onClick={() => window.location.assign('/discover')}
                  agentId="go-to-discover"
                  agentAction="navigate"
                >
                  Go to Discover
                </GameButton>
              </Box>
            )}

            {passwordRequired && (
              <Box component="form" onSubmit={handlePasswordSubmit} sx={{ mb: 3, display: 'flex', gap: 2, flexWrap: 'wrap' }}>
                <GameTextField
                  label="Password"
                  type="password"
                  fullWidth
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
                <GameButton type="submit" variant="primary" agentId="unlock" agentAction="unlock">
                  Unlock
                </GameButton>
              </Box>
            )}

            {data && <GameTranscriptViewer data={data} visibilityLabel={visibilityLabel} />}
          </Box>
        )}
      </Box>
    </Container>
  )
}
