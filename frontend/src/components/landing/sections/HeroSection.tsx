import React from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import SpendIcon from '@mui/icons-material/AttachMoney'
import ToolIcon from '@mui/icons-material/Build'
import ChatIcon from '@mui/icons-material/Chat'
import ContentIcon from '@mui/icons-material/Description'
import DeviceHubIcon from '@mui/icons-material/DeviceHub'
import ForumIcon from '@mui/icons-material/Forum'
import HubIcon from '@mui/icons-material/Hub'
import InsightsIcon from '@mui/icons-material/Insights'
import MemoryIcon from '@mui/icons-material/Memory'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import PsychologyIcon from '@mui/icons-material/Psychology'
import AgentIcon from '@mui/icons-material/SmartToy'
import WorkIcon from '@mui/icons-material/Work'
import { Box, Container, Grid, Typography } from '@mui/material'
import { Link } from 'react-router-dom'

import {
  formatTrackedSpend24h,
  isPublicCostAvailable,
} from '../../public/publicSpendUtils'
import { GameButton, GameButtonSection, GameChip, GameStatsGrid } from '../../game'
import OrbitingAgents from '../OrbitingAgents'
import { resolveIcon } from '../../../lib/pages/icons'
import type { HeroSection as HeroSectionDescriptor } from '../../../lib/pages/types'
import type { SectionContext } from '../../../lib/pages/context'

/** Compact number formatting for stat tiles (1.2K / 3.4M). */
function formatNumber(n: number): string {
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`
  if (n >= 1000) return `${(n / 1000).toFixed(1)}K`
  return n.toString()
}

interface StatTile {
  value: number | string
  label: string
  icon: React.ReactNode
  color: string
  path: string
  alwaysShow?: boolean
}

/**
 * Hero band. Owns the badge, headline, subheadline, CTAs, the interactive
 * agent constellation, AND the full-width platform stats bar (which is
 * absolutely positioned within the hero's relative box). Live constellation /
 * stats data comes from `ctx`.
 *
 * The markup is moved verbatim from the old LandingPage hero so it renders
 * identically. The page-level keyframes it animates against (gridShift, float,
 * pulse) remain defined once at the page root.
 */
export function HeroSection({
  section,
  ctx,
}: {
  section: HeroSectionDescriptor
  ctx: SectionContext
}) {
  const { badge, headline, subheadline, primaryCta, secondaryCta } = section.props
  const { isAuthenticated, navigate, data } = ctx
  const { publicStats, showCostMetrics, orbitingAgents, voiceChatAvailable } = data

  // One flat, prioritized list of platform stats (entities → activity →
  // volume). Zero-value tiles are filtered out so a momentarily-zero metric
  // doesn't undercut the hero; GameStatsGrid's `balanced` layout keeps whatever
  // remains in even, centered rows.
  const spendStat: StatTile | null =
    showCostMetrics && isPublicCostAvailable(publicStats?.costs ?? undefined)
      ? {
          value: formatTrackedSpend24h(publicStats?.costs ?? undefined),
          label: 'Tracked spend (24h)',
          icon: <SpendIcon sx={{ fontSize: 18 }} />,
          color: 'var(--game-warning, #ffaa00)',
          path: '/status#status-metrics',
          alwaysShow: true,
        }
      : null

  const statTiles: StatTile[] = [
    ...(spendStat ? [spendStat] : []),
    { value: publicStats?.ecosystems || 0, label: 'Ecosystems', icon: <HubIcon sx={{ fontSize: 18 }} />, color: 'var(--game-primary, #00f0ff)', path: '/discover' },
    { value: publicStats?.agents || 0, label: 'Agents', icon: <AgentIcon sx={{ fontSize: 18 }} />, color: 'var(--game-success, #00ff88)', path: '/discover/agents' },
    { value: publicStats?.content || 0, label: 'Content', icon: <ContentIcon sx={{ fontSize: 18 }} />, color: 'var(--game-success, #00ff88)', path: '/discover/content' },
    { value: publicStats?.job_installs || 0, label: 'Jobs', icon: <WorkIcon sx={{ fontSize: 18 }} />, color: 'var(--game-warning, #ffaa00)', path: '/discover/jobs' },
    { value: publicStats?.social_rooms || 0, label: 'Rooms', icon: <ForumIcon sx={{ fontSize: 18 }} />, color: 'var(--game-secondary, #ff00ff)', path: '/discover/rooms' },
    { value: publicStats?.conversations || 0, label: 'Conversations', icon: <ChatIcon sx={{ fontSize: 18 }} />, color: 'var(--game-primary, #00f0ff)', path: '/discover/conversations' },
    { value: publicStats?.skills || 0, label: 'Skills', icon: <AutoAwesomeIcon sx={{ fontSize: 18 }} />, color: 'var(--game-warning, #ffaa00)', path: '/discover/skills' },
    { value: publicStats?.workflows || 0, label: 'Workflows', icon: <WorkflowIcon sx={{ fontSize: 18 }} />, color: 'var(--game-success, #00ff88)', path: '/discover/workflows' },
    { value: publicStats?.mcp_servers || 0, label: 'MCP Servers', icon: <DeviceHubIcon sx={{ fontSize: 18 }} />, color: 'var(--game-secondary, #ff00ff)', path: '/discover/mcp-servers' },
    { value: publicStats?.tool_calls || 0, label: 'Tool Calls', icon: <ToolIcon sx={{ fontSize: 18 }} />, color: 'var(--game-danger, #ff3366)', path: '/status' },
    { value: publicStats?.messages || 0, label: 'Messages', icon: <ChatIcon sx={{ fontSize: 18 }} />, color: 'var(--game-primary, #00f0ff)', path: '/discover/conversations' },
    { value: publicStats?.workflow_runs || 0, label: 'Workflow runs', icon: <PlayArrowIcon sx={{ fontSize: 18 }} />, color: 'var(--game-success, #00ff88)', path: '/discover/workflows' },
    { value: publicStats?.memories_total || 0, label: 'Memories', icon: <MemoryIcon sx={{ fontSize: 18 }} />, color: 'var(--game-secondary, #ff00ff)', path: '/status' },
    { value: publicStats?.tasks_completed || 0, label: 'Tasks done', icon: <InsightsIcon sx={{ fontSize: 18 }} />, color: 'var(--game-warning, #ffaa00)', path: '/status' },
  ]
  const platformStats = statTiles.filter(
    (stat) => stat.alwaysShow || (typeof stat.value === 'number' && stat.value > 0),
  )

  const hasStats = platformStats.length > 0

  // Secondary CTA resolves against auth state (Get Started → Explore in App).
  const secLabel =
    secondaryCta && isAuthenticated && secondaryCta.whenAuthenticated
      ? secondaryCta.whenAuthenticated.label
      : secondaryCta?.label
  const secTo =
    secondaryCta && isAuthenticated && secondaryCta.whenAuthenticated
      ? secondaryCta.whenAuthenticated.to
      : secondaryCta?.to

  return (
    <Box
      sx={{
        position: 'relative',
        minHeight: '90vh',
        display: 'flex',
        alignItems: 'center',
        flexDirection: 'column',
        justifyContent: 'center',
        overflow: 'hidden',
        pb: { xs: 2, md: 0 },
      }}
    >
      {/* Animated Grid Background */}
      <Box
        sx={{
          position: 'absolute',
          inset: 0,
          backgroundImage: `
            linear-gradient(rgba(0, 240, 255, 0.03) 1px, transparent 1px),
            linear-gradient(90deg, rgba(0, 240, 255, 0.03) 1px, transparent 1px)
          `,
          backgroundSize: '60px 60px',
          backgroundPosition: '30px 30px',
          animation: 'gridShift 20s ease-in-out infinite alternate',
          '&::before': {
            content: '""',
            position: 'absolute',
            inset: 0,
            background: `radial-gradient(ellipse at 20% 30%, rgba(0, 240, 255, 0.15) 0%, transparent 50%),
                        radial-gradient(ellipse at 80% 70%, rgba(255, 0, 255, 0.12) 0%, transparent 50%),
                        radial-gradient(ellipse at 50% 100%, rgba(0, 255, 136, 0.1) 0%, transparent 40%)`,
          },
        }}
      />

      {/* Floating Orbs */}
      <Box
        sx={{
          position: 'absolute',
          width: 400,
          height: 400,
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(0, 240, 255, 0.4) 0%, transparent 70%)',
          filter: 'blur(60px)',
          top: '10%',
          left: '-10%',
          animation: 'float 8s ease-in-out infinite',
        }}
      />
      <Box
        sx={{
          position: 'absolute',
          width: 300,
          height: 300,
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(255, 0, 255, 0.35) 0%, transparent 70%)',
          filter: 'blur(50px)',
          bottom: '20%',
          right: '-5%',
          animation: 'float 10s ease-in-out infinite reverse',
        }}
      />

      <Container
        maxWidth="lg"
        sx={{ position: 'relative', zIndex: 1, pt: 8, pb: { xs: 8, md: 18 } }}
      >
        <Grid container spacing={6} alignItems="center">
          <Grid item xs={12} md={7}>
            {badge && (
              <GameChip
                label={badge}
                sx={{
                  mb: 3,
                  bgcolor: 'rgba(0, 240, 255, 0.15)',
                  color: 'var(--game-primary, #00f0ff)',
                  border: '1px solid',
                  borderColor: 'rgba(0, 240, 255, 0.4)',
                  fontWeight: 600,
                  fontSize: '0.85rem',
                  letterSpacing: '0.08em',
                  fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
                  textTransform: 'uppercase',
                }}
              />
            )}

            <Typography
              variant="h1"
              sx={{
                fontFamily: 'var(--game-font-display, "Orbitron", sans-serif)',
                fontWeight: 700,
                fontSize: { xs: '2.4rem', sm: '3.1rem', md: '4.0rem' },
                lineHeight: 1.1,
                mb: 3,
                background:
                  'linear-gradient(135deg, #ffffff 0%, var(--game-primary, #00f0ff) 50%, var(--game-secondary, #ff00ff) 100%)',
                backgroundClip: 'text',
                WebkitBackgroundClip: 'text',
                color: 'transparent',
                textShadow: '0 0 80px rgba(0, 240, 255, 0.3)',
                textWrap: 'balance',
              }}
            >
              {headline}
            </Typography>

            <Typography
              variant="h5"
              sx={{
                fontFamily: 'var(--game-font-body, "Inter", sans-serif)',
                fontWeight: 400,
                color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
                mb: 4,
                lineHeight: 1.55,
                maxWidth: 520,
                fontSize: { xs: '1.05rem', md: '1.2rem' },
              }}
            >
              {subheadline}
            </Typography>

            {/* CTA Buttons */}
            <GameButtonSection context="hero" sx={{ pb: { xs: 3, sm: 4, md: 5 } }}>
              <GameButton
                variant="primary"
                size="lg"
                startIcon={resolveIcon(primaryCta.icon)}
                onClick={() => navigate(primaryCta.to)}
                glow={Boolean(primaryCta.glowColor)}
                glowColor={primaryCta.glowColor}
              >
                {primaryCta.label}
              </GameButton>
              {secondaryCta && (
                <GameButton
                  variant="secondary"
                  size="lg"
                  startIcon={resolveIcon(secondaryCta.icon)}
                  onClick={() => secTo && navigate(secTo)}
                >
                  {secLabel}
                </GameButton>
              )}
            </GameButtonSection>
          </Grid>

          {/* Hero Visual - Interactive Orbiting Agents */}
          <Grid item xs={12} md={5} sx={{ display: { xs: 'none', md: 'block' } }}>
            {orbitingAgents.length > 0 ? (
              <OrbitingAgents
                agents={orbitingAgents}
                size={500}
                orbitRadius={180}
                voiceAvailable={voiceChatAvailable}
                onAgentConversationCreated={(agentId, conversationId) => {
                  console.log(
                    `Started conversation ${conversationId} with agent ${agentId}`,
                  )
                }}
              />
            ) : (
              /* Fallback static visual when no featured agents */
              <Box
                sx={{
                  position: 'relative',
                  height: 500,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Box
                  sx={{
                    width: 140,
                    height: 140,
                    borderRadius: '50%',
                    background:
                      'linear-gradient(135deg, rgba(0, 240, 255, 0.3) 0%, rgba(255, 0, 255, 0.3) 100%)',
                    border: '2px solid',
                    borderColor: 'rgba(0, 240, 255, 0.5)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    boxShadow: '0 0 60px var(--game-primary-glow, rgba(0, 240, 255, 0.4))',
                    animation: 'pulse 3s ease-in-out infinite',
                    cursor: 'pointer',
                  }}
                  onClick={() => navigate('/discover')}
                >
                  <PsychologyIcon sx={{ fontSize: 60, color: 'var(--game-primary, #00f0ff)' }} />
                </Box>
              </Box>
            )}
          </Grid>
        </Grid>
      </Container>

      {/* Full-Width Platform Stats Bar - Clickable Navigation Menu */}
      {hasStats && (
        <Box
          sx={{
            position: { xs: 'relative', md: 'absolute' },
            bottom: { md: 0 },
            left: 0,
            right: 0,
            mt: { xs: 4, md: 0 },
            width: '100%',
            bgcolor: 'var(--game-surface-transparent, rgba(15, 20, 30, 0.5))',
            backdropFilter: 'blur(12px)',
            borderTop: '1px solid',
            borderColor: 'var(--game-border-bright, rgba(0, 240, 255, 0.2))',
            py: { xs: 1.5, md: 1.5 },
          }}
        >
          <Container maxWidth="xl">
            <GameStatsGrid
              balanced
              columns={{ xs: 2, sm: 3, md: 5 }}
              gap={16}
              agentName="Platform statistics"
            >
              {platformStats.map((stat, i) => (
                <Link
                  key={i}
                  to={stat.path}
                  style={{ textDecoration: 'none', display: 'block', cursor: 'pointer' }}
                >
                  <Box
                    sx={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 1,
                      justifyContent: 'center',
                      minWidth: 0,
                      width: '100%',
                      py: 0.5,
                      px: 1,
                      borderRadius: 1,
                      cursor: 'pointer',
                      transition: 'all 0.2s ease',
                      '&:hover': {
                        bgcolor: 'rgba(0, 240, 255, 0.15)',
                        transform: 'translateY(-2px)',
                        boxShadow: '0 4px 12px rgba(0, 240, 255, 0.2)',
                      },
                    }}
                  >
                    <Box sx={{ color: stat.color, display: 'flex', opacity: 0.9 }}>{stat.icon}</Box>
                    <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 0.5 }}>
                      <Typography
                        sx={{
                          fontWeight: 700,
                          fontSize: { xs: '0.95rem', sm: '1rem' },
                          fontFamily: 'var(--game-font-display, "Orbitron", monospace)',
                          color: 'var(--game-text-primary, #fff)',
                        }}
                      >
                        {typeof stat.value === 'number' ? formatNumber(stat.value) : stat.value}
                      </Typography>
                      <Typography
                        sx={{
                          fontSize: { xs: '0.6rem', sm: '0.65rem' },
                          color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
                          textTransform: 'uppercase',
                          letterSpacing: '0.05em',
                          lineHeight: 1.2,
                          whiteSpace: 'nowrap',
                          fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
                        }}
                      >
                        {stat.label}
                      </Typography>
                    </Box>
                  </Box>
                </Link>
              ))}
            </GameStatsGrid>
          </Container>
        </Box>
      )}
    </Box>
  )
}

export default HeroSection
