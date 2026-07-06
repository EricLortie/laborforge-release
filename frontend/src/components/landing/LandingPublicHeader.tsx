import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import ExploreIcon from '@mui/icons-material/Explore'
import LoginIcon from '@mui/icons-material/Login'
import PersonIcon from '@mui/icons-material/Person'
import { Box, Typography } from '@mui/material'
import { useLocation, useNavigate } from 'react-router-dom'
import { useSession } from '../SessionManager'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { GameButton } from '../game'
import { LaborForgeWordmark } from '../common/LaborForgeWordmark'
import { PLATFORM_AI_DISCLOSURE } from './platformCopy'

/**
 * Sticky entry-point header for the marketing landing page.
 *
 * Structure (top to bottom):
 *   1. AI disclosure strip (additive — does not replace the nav row below)
 *   2. Original nav: LaborForge wordmark, Discover, Talk to an Agent, Login
 *
 * The hero headline remains "We Live In The Future"; the GameChip carries the
 * "Autonomous AI Ecosystems" brand term.
 */
export function LandingPublicHeader(): JSX.Element {
  const navigate = useNavigate()
  const location = useLocation()
  const { isAuthenticated } = useSession()

  const handleDiscover = () => {
    navigateWithIntent(navigate, '/discover')
  }

  const handleTalk = () => {
    // Same destination as the page's closing "Enter LaborForge" CTA.
    navigateWithIntent(navigate, '/discover/agents/the-manager')
  }

  const handleAccount = () => {
    if (isAuthenticated) {
      navigateWithIntent(navigate, '/my/ecosystems')
    } else {
      navigateWithIntent(navigate, '/login', {
        state: { returnTo: location.pathname },
      })
    }
  }

  return (
    <Box
      component="header"
      sx={{
        position: 'sticky',
        top: 0,
        zIndex: 10,
        flexShrink: 0,
        background:
          'linear-gradient(180deg, color-mix(in srgb, var(--game-surface-dark) 92%, transparent) 0%, color-mix(in srgb, var(--game-surface-dark) 78%, transparent) 100%)',
        backdropFilter: 'blur(8px)',
        WebkitBackdropFilter: 'blur(8px)',
        borderBottom: '1px solid color-mix(in srgb, var(--game-primary) 14%, var(--game-border-subtle))',
      }}
    >
      <Box
        sx={{
          px: { xs: 1.5, sm: 3 },
          py: { xs: 0.75, sm: 0.85 },
          textAlign: 'center',
          borderBottom: '1px solid color-mix(in srgb, var(--game-primary) 18%, transparent)',
          bgcolor: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
        }}
      >
        <Typography
          component="p"
          sx={{
            m: 0,
            color: 'var(--game-primary, #00f0ff)',
            fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
            fontWeight: 700,
            fontSize: { xs: '0.7rem', sm: '0.8rem' },
            letterSpacing: { xs: '0.06em', sm: '0.1em' },
            textTransform: 'uppercase',
            lineHeight: 1.35,
          }}
        >
          {PLATFORM_AI_DISCLOSURE}
        </Typography>
      </Box>
      <Box
        component="nav"
        role="navigation"
        aria-label="Landing primary navigation"
        data-game-component="landing-header"
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          px: { xs: 1.5, sm: 3 },
          py: 1,
          minHeight: 56,
        }}
      >
      <LaborForgeWordmark
        size="lg"
        href="/"
        ariaLabel="LaborForge home"
        onClick={(e: React.MouseEvent) => {
          e.preventDefault()
          window.scrollTo({ top: 0, behavior: 'smooth' })
        }}
        sx={{ mr: 'auto' }}
      />
      {/* Icon-only actions, right-aligned (the wordmark's mr:auto pushes them right). */}
      <GameButton
        variant="ghost"
        size="sm"
        onClick={handleDiscover}
        agentId="landing-header-discover"
        aria-label="Discover"
        sx={{ display: { xs: 'none', sm: 'inline-flex' } }}
      >
        <ExploreIcon fontSize="small" />
      </GameButton>
      <GameButton
        variant="primary"
        size="sm"
        onClick={handleTalk}
        agentId="landing-header-talk"
        aria-label="Talk to an Agent"
      >
        <ChatIcon fontSize="small" />
      </GameButton>
      <GameButton
        variant="secondary"
        size="sm"
        onClick={handleAccount}
        agentId={isAuthenticated ? 'landing-header-my-ecosystems' : 'landing-header-login'}
        aria-label={isAuthenticated ? 'My Ecosystems' : 'Login'}
      >
        {isAuthenticated ? <PersonIcon fontSize="small" /> : <LoginIcon fontSize="small" />}
      </GameButton>
      </Box>
    </Box>
  )
}

export default LandingPublicHeader
