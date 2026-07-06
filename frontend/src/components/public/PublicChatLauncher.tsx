import React, { useMemo, useRef, useState } from 'react'
import AdminIcon from '@mui/icons-material/AdminPanelSettings'
import ChatIcon from '@mui/icons-material/Chat'
import CloseIcon from '@mui/icons-material/Close'
import PageIcon from '@mui/icons-material/Description'
import AgentIcon from '@mui/icons-material/SmartToy'
import AllAgentsIcon from '@mui/icons-material/ViewList'
import {
  Box,
  IconButton,
  Stack,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { usePublicSidebarChat } from '../../contexts/PublicSidebarChatContext'
import { navigateWithIntent } from '../../utils/navigationLoading'
import AudioRing from '../chat-bubble/AudioRing'
import { useVoiceChat } from '../chat-bubble/useVoiceChat'
import { createFullChatModeOption, createSidebarTextModeOption, createVoiceModeOption } from '../chat-launcher/chatLauncherModeOptions'
import { SafeAvatar } from '../common/SafeAvatar'
import { useSidebarContextOptional } from '../layout/CollapsibleSidebar/SidebarContext'
import { RadialMenu, type RadialMenuOption } from '../layout/RadialMenu'
import { buildPublicAgentChatPath, getPublicAgentsBasePath } from '../../utils/publicChatRoutes'
import { GameTooltip } from '../game'

type PublicPrimaryAgent = {
  id: number
  name: string
  slug: string
  avatar_url?: string
  chat_enabled?: boolean
  can_chat?: boolean
  chat_policy?: string
}

type PublicEcosystemLite = {
  id: number
  slug: string
  name: string
  featured?: boolean
  is_platform?: boolean
  logo_url?: string
  primary_agent?: PublicPrimaryAgent
}

type LauncherAgent = {
  agentId: number
  agentSlug: string
  agentName: string
  agentAvatarUrl?: string
  ecosystemId: number
  ecosystemSlug: string
  ecosystemName: string
  ecosystemLogoUrl?: string
}

function isChatEnabled(agent?: PublicPrimaryAgent | null) {
  if (!agent) return false
  if (typeof agent.can_chat === 'boolean') return agent.can_chat
  return Boolean(agent.chat_enabled)
}

export function PublicChatLauncher() {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const navigate = useNavigate()
  const sidebarCtx = useSidebarContextOptional()
  const collapsed = sidebarCtx?.collapsed ?? false
  const { openChat } = usePublicSidebarChat()

  const [open, setOpen] = useState(false)
  const buttonRef = useRef<HTMLButtonElement | null>(null)
  const [voiceMode, setVoiceMode] = useState<null | LauncherAgent>(null)

  const { data: highlightedEcosystems, isLoading } = useQuery({
    queryKey: ['public-chat-launcher-ecosystems'],
    queryFn: async () => {
      const res = await api.get('/api/public/ecosystems?sort_by=featured&limit=50')
      const results = res.data?.results || []
      return Array.isArray(results) ? (results as PublicEcosystemLite[]) : []
    },
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  })

  const adminAgent = useMemo(() => {
    const ecos = highlightedEcosystems || []
    const adminEco = ecos.find((e) => e.slug === 'admin' || e.is_platform === true)
    const a = adminEco?.primary_agent
    if (!adminEco?.slug || !a?.id || !a?.slug) return null
    if (!isChatEnabled(a)) return null
    return {
      agentId: a.id,
      agentSlug: a.slug,
      agentName: a.name,
      agentAvatarUrl: a.avatar_url,
      ecosystemId: adminEco.id,
      ecosystemSlug: adminEco.slug,
      ecosystemName: adminEco.name,
      ecosystemLogoUrl: adminEco.logo_url,
    } satisfies LauncherAgent
  }, [highlightedEcosystems])

  const launcherAgents: LauncherAgent[] = useMemo(() => {
    const ecos = highlightedEcosystems || []
    const systemEcos = ecos
      .filter((e) => e.is_platform === true)
      .sort((a, b) => (a.id || 0) - (b.id || 0))

    const featuredEcos = ecos
      .filter((e) => e.featured === true && e.is_platform !== true)
      .sort((a, b) => (a.id || 0) - (b.id || 0))

    const preferred = systemEcos.length > 0 ? systemEcos : featuredEcos

    const out: LauncherAgent[] = []
    const seen = new Set<number>()
    for (const eco of preferred) {
      const a = eco.primary_agent
      if (!a?.id || !a?.slug) continue
      if (!isChatEnabled(a)) continue
      if (seen.has(a.id)) continue
      seen.add(a.id)
      out.push({
        agentId: a.id,
        agentSlug: a.slug,
        agentName: a.name,
        agentAvatarUrl: a.avatar_url,
        ecosystemId: eco.id,
        ecosystemSlug: eco.slug,
        ecosystemName: eco.name,
        ecosystemLogoUrl: eco.logo_url,
      })
    }

    return out
  }, [highlightedEcosystems])

  const handleOpen = () => setOpen(true)
  const handleClose = () => setOpen(false)

  const launcherBg = 'var(--game-primary)'
  const launcherGlow = 'color-mix(in srgb, var(--game-primary) 48%, transparent)'
  const buttonSize = collapsed ? 56 : 88
  const iconSize = collapsed ? 30 : 46

  const voiceContext = useMemo(() => {
    if (!voiceMode) return undefined
    return {
      source: 'public_chat_launcher',
      source_url: window.location.pathname,
      source_component: 'PublicChatLauncher',
      source_description: 'Public sidebar voice chat bubble',
      origin: 'user_initiated',
      extra: { ui: 'sidebar', mode: 'voice', surface: 'discover' },
    }
  }, [voiceMode])

  const voiceChat = useVoiceChat({
    agentId: voiceMode?.agentId || 0,
    ecosystemId: voiceMode?.ecosystemId || 0,
    agentName: voiceMode?.agentName || 'Agent',
    isPublicAgent: true,
    context: voiceContext,
    disabled: !voiceMode,
  })

  const commonModeOptions = (agent: LauncherAgent): RadialMenuOption[] => {
    const baseToFullChat = buildPublicAgentChatPath(agent.agentSlug)
    return [
      {
        id: `mode-page-${agent.agentId}`,
        icon: <PageIcon sx={{ fontSize: 24 }} />,
        label: 'This Page',
        description: 'Chat about this page with the agent',
        color: 'var(--game-semantic-role)',
        disabled: true,
        badge: 'Coming Soon',
        onClick: () => {
          // Coming soon: non-interactive placeholder.
        },
      },
      createFullChatModeOption({
        id: `mode-full-${agent.agentId}`,
        description: 'Open the public chat page',
        onClick: () => navigateWithIntent(navigate, baseToFullChat),
      }),
      createSidebarTextModeOption({
        id: `mode-sidebar-${agent.agentId}`,
        description: 'Text chat inside the sidebar',
        onClick: () => {
          // Expand sidebar rail so the chat panel is visible immediately.
          sidebarCtx?.setCollapsedTemporary?.(false)
          openChat({ agentId: agent.agentId, agentName: agent.agentName, chatEcosystemId: agent.ecosystemId })
          handleClose()
        },
      }),
      createVoiceModeOption({
        id: `mode-voice-${agent.agentId}`,
        description: 'Voice chat from the sidebar bubble',
        onClick: () => {
          sidebarCtx?.setCollapsedTemporary?.(false)
          setVoiceMode((prev) => {
            if (prev?.agentId === agent.agentId && prev?.ecosystemId === agent.ecosystemId) return null
            return agent
          })
          handleClose()
        },
      }),
    ]
  }

  const agentOptions: RadialMenuOption[] = useMemo(() => {
    const opts: RadialMenuOption[] = []

    if (adminAgent) {
      opts.push({
        id: 'public-admin-agent',
        icon: <AdminIcon sx={{ fontSize: 28 }} />,
        label: adminAgent.agentName || 'Admin Agent',
        description: 'System-level support and diagnostics',
        color: 'var(--game-warning)',
        onClick: () => navigateWithIntent(navigate, buildPublicAgentChatPath(adminAgent.agentSlug)),
        subOptions: commonModeOptions(adminAgent),
      })
    }

    // Group featured agents under a single option to keep the first-level wheel uncluttered.
    const featuredAgentSubOptions: RadialMenuOption[] = launcherAgents.slice(0, 10).map((a) => ({
      id: `public-agent-${a.agentId}`,
      icon: (
        <SafeAvatar
          src={a.agentAvatarUrl || a.ecosystemLogoUrl}
          alt={a.agentName}
          variant_size="thumb"
          sx={{ width: 28, height: 28, bgcolor: 'action.hover' }}
        >
          <AgentIcon fontSize="small" />
        </SafeAvatar>
      ),
      label: a.agentName,
      description: a.ecosystemName,
      color: 'var(--game-info)',
      onClick: () => navigateWithIntent(navigate, buildPublicAgentChatPath(a.agentSlug)),
      subOptions: commonModeOptions(a),
    }))

    opts.push({
      id: 'public-featured-agents',
      icon: <AgentIcon sx={{ fontSize: 28 }} />,
      label: 'Primary Agents',
      description: 'Primary chat agents across ecosystems',
      color: 'var(--game-info)',
      onClick: () => navigateWithIntent(navigate, getPublicAgentsBasePath()),
      subOptions: featuredAgentSubOptions,
    })

    opts.push({
      id: 'public-all-chat',
      icon: <AllAgentsIcon sx={{ fontSize: 28 }} />,
      label: 'Browse All',
      description: 'Directory of public chat agents',
      color: 'var(--game-success)',
      onClick: () => navigateWithIntent(navigate, getPublicAgentsBasePath()),
    })

    // If still loading, add a disabled stub so the wheel doesn't feel broken.
    if (isLoading) {
      return [
        {
          id: 'public-loading',
          icon: <ChatIcon sx={{ fontSize: 28 }} />,
          label: 'Loading...',
          description: 'Fetching public agents',
          color: 'var(--game-text-muted)',
          disabled: true,
          onClick: () => {},
        },
      ]
    }

    return opts
  }, [adminAgent, isLoading, launcherAgents, navigate])

  return (
    <>
      <Box
        sx={{
          position: isMobile ? 'fixed' : 'relative',
          left: isMobile ? 16 : 'auto',
          // Keep clear of fixed bottom nav when present on /discover.
          bottom: isMobile
            ? 'calc(64px + max(0px, var(--safe-area-inset-bottom)) + 16px)'
            : 'auto',
          zIndex: isMobile ? theme.zIndex.speedDial : 'auto',
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
        }}
      >
        {voiceMode ? (
          <Box sx={{ position: 'relative' }}>
            <GameTooltip title={`Voice: ${voiceMode.agentName}`} placement="right">
              <Box>
                <AudioRing
                  size={buttonSize}
                  audioLevel={voiceChat.audioLevel}
                  state={voiceChat.ringState}
                  onClick={() => voiceChat.toggleRecording()}
                >
                  <ChatIcon sx={{ fontSize: iconSize, color: 'var(--game-surface-dark)' }} />
                </AudioRing>
              </Box>
            </GameTooltip>
            <IconButton
              size="small"
              aria-label="Exit voice mode"
              onClick={() => {
                voiceChat.reset()
                setVoiceMode(null)
              }}
              sx={{
                position: 'absolute',
                top: -6,
                right: -6,
                bgcolor: 'background.paper',
                border: 1,
                borderColor: 'divider',
                '&:hover': { bgcolor: 'background.paper' },
              }}
            >
              <CloseIcon sx={{ fontSize: 14 }} />
            </IconButton>
          </Box>
        ) : (
          <GameTooltip title={collapsed ? 'Chat' : 'Chat with agents'} placement="right">
            <IconButton
              ref={(el) => {
                buttonRef.current = el
              }}
              onClick={handleOpen}
              aria-label="Open chat launcher"
              sx={{
                width: buttonSize,
                height: buttonSize,
                borderRadius: '999px',
                bgcolor: launcherBg,
                color: 'var(--game-surface-dark)',
                boxShadow: `
                  0 0 20px ${launcherGlow},
                  0 0 40px ${launcherGlow},
                  0 4px 16px color-mix(in srgb, var(--game-surface-dark) 40%, transparent)
                `,
                transition: theme.transitions.create(['transform', 'box-shadow', 'background-color'], {
                  duration: 200,
                }),
                '&:hover': {
                  bgcolor: 'color-mix(in srgb, var(--game-primary) 88%, var(--game-warning) 12%)',
                  transform: 'scale(1.04)',
                  boxShadow: `
                    0 0 30px ${launcherGlow},
                    0 0 60px ${launcherGlow},
                    0 8px 24px color-mix(in srgb, var(--game-surface-dark) 48%, transparent)
                  `,
                },
                border: '2px solid color-mix(in srgb, var(--game-text-primary) 22%, transparent)',
              }}
            >
              <ChatIcon sx={{ fontSize: iconSize, color: 'var(--game-surface-dark)' }} />
            </IconButton>
          </GameTooltip>
        )}
      </Box>

      <RadialMenu
        options={agentOptions}
        open={open}
        onClose={handleClose}
        anchorEl={buttonRef.current}
        radius={collapsed ? 120 : 160}
        optionSize={collapsed ? 56 : 72}
      />
    </>
  )
}

