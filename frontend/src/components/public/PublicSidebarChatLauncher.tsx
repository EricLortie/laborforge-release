import React, { useMemo, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import SidebarTextIcon from '@mui/icons-material/ChatBubbleOutline'
import CloseIcon from '@mui/icons-material/Close'
import PageIcon from '@mui/icons-material/Description'
import VoiceIcon from '@mui/icons-material/Mic'
import FullChatIcon from '@mui/icons-material/OpenInFull'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Box,
  Divider,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { usePublicSidebarChat } from '../../contexts/PublicSidebarChatContext'
import { useNotices } from '../../hooks/useNotices'
import { buildPublicAgentChatLaunchPath } from '../../utils/publicChatRoutes'
import { closeThenNavigateWithIntent } from '../../utils/navigationLoading'
import { PublicChatLauncherNoAgentsNotice } from './PublicChatLauncherNoAgentsNotice'



type Step = 'agents' | 'modes'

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
  primary_agent?: PublicPrimaryAgent
}

type SelectedAgent = {
  agentId: number
  agentSlug: string
  agentAvatarUrl?: string
  isPlatformAgent?: boolean
  ecosystemId: number
  ecosystemSlug: string
  ecosystemName: string
  agentName: string
  description?: string
}

function isChatEnabled(agent?: PublicPrimaryAgent | null) {
  if (!agent) return false
  if (typeof agent.can_chat === 'boolean') return agent.can_chat
  return Boolean(agent.chat_enabled)
}

export function PublicSidebarChatLauncher() {
  const navigate = useNavigate()
  const { openChat, closeLauncher } = usePublicSidebarChat()
  const { capabilitySummary } = useNotices({ ecosystemId: null, refetchInterval: 60_000 })

  const [step, setStep] = useState<Step>('agents')
  const [selected, setSelected] = useState<SelectedAgent | null>(null)

  const { data: highlightedEcosystems = [], isLoading: ecosystemsLoading } = useQuery({
    queryKey: ['public-sidebar-chat-launcher-ecosystems'],
    queryFn: async () => {
      const res = await api.get('/api/public/ecosystems?sort_by=featured&limit=50')
      const results = res.data?.results || []
      return Array.isArray(results) ? (results as PublicEcosystemLite[]) : []
    },
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  })

  // Match landing page behavior: prefer system ecosystems (sorted by id), take 4.
  const systemAgents = useMemo(() => {
    const ecos = highlightedEcosystems || []
    const systemEcos = ecos
      .filter((e) => e.is_platform === true)
      .sort((a, b) => (a.id || 0) - (b.id || 0))
      .slice(0, 4)

    const out: SelectedAgent[] = []
    for (const eco of systemEcos) {
      const a = eco.primary_agent
      if (!a?.id || !a?.slug) continue
      if (!isChatEnabled(a)) continue
      out.push({
        agentId: a.id,
        agentSlug: a.slug,
        agentAvatarUrl: a.avatar_url,
        isPlatformAgent: eco.is_platform,
        ecosystemId: eco.id,
        ecosystemSlug: eco.slug,
        ecosystemName: eco.name,
        agentName: a.name || 'Agent',
        description: eco.name || 'Platform agent',
      })
    }
    return out
  }, [highlightedEcosystems])

  const agentItems = useMemo(() => {
    return systemAgents.map((a) => ({
      key: `agent-${a.agentId}`,
      label: a.agentName,
      description: a.description || 'Platform agent',
      icon: <AgentIcon />,
      onClick: () => {
        setSelected(a)
        setStep('modes')
      },
    }))
  }, [systemAgents])

  const modeItems = useMemo(() => {
    if (!selected) return []
    const baseToFullChat = buildPublicAgentChatLaunchPath(selected.agentSlug)
    return [
      {
        key: 'mode-page',
        label: 'This Page',
        description: 'Use the current page as context',
        icon: <PageIcon />,
        disabled: true,
        badge: 'Coming Soon',
        onClick: () => {
          // Coming soon: page context mode
        },
      },
      {
        key: 'mode-sidebar',
        label: 'Sidebar Text',
        description: 'Text chat inside the sidebar',
        icon: <SidebarTextIcon />,
        onClick: () => {
          openChat({
            agentId: selected.agentId,
            agentName: selected.agentName,
            agentSlug: selected.agentSlug,
            agentAvatarUrl: selected.agentAvatarUrl,
            agentDescription: selected.description,
            isPlatformAgent: selected.isPlatformAgent,
            chatEcosystemId: selected.ecosystemId,
            chatEcosystemSlug: selected.ecosystemSlug,
            chatEcosystemName: selected.ecosystemName,
          })
          closeLauncher()
        },
      },
      {
        key: 'mode-full',
        label: 'Full Chat',
        description: 'Open the full chat page',
        icon: <FullChatIcon />,
        onClick: () => {
          closeThenNavigateWithIntent(closeLauncher, navigate, baseToFullChat)
        },
      },
      {
        key: 'mode-voice',
        label: 'Voice',
        description: 'Voice-enabled chat experience',
        icon: <VoiceIcon />,
        onClick: () => {
          closeThenNavigateWithIntent(
            closeLauncher,
            navigate,
            buildPublicAgentChatLaunchPath(selected.agentSlug, { mode: 'voice', voiceSurface: 'sidebar-chat' }),
          )
        },
      },
    ]
  }, [closeLauncher, navigate, openChat, selected])

  const title = step === 'agents' ? 'Chat' : selected?.agentName || 'Chat'

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', px: 1.5, py: 1 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
          {step === 'modes' && (
            <IconButton
              size="small"
              onClick={() => {
                setStep('agents')
                setSelected(null)
              }}
              aria-label="Back"
              sx={{ flexShrink: 0 }}
            >
              <ArrowBackIcon fontSize="small" />
            </IconButton>
          )}
          <Box sx={{ minWidth: 0 }}>
            <Typography variant="body2" fontWeight={700} noWrap>
              {title}
            </Typography>
            <Typography variant="caption" color="text.secondary" noWrap>
              {step === 'agents' ? 'Select a platform agent' : 'Select a chat mode'}
            </Typography>
          </Box>
        </Box>

        <IconButton size="small" onClick={closeLauncher} aria-label="Close launcher">
          <CloseIcon fontSize="small" />
        </IconButton>
      </Box>

      <Divider />

      <Box sx={{ flex: 1, minHeight: 0, overflow: 'auto' }}>
        {step === 'agents' ? (
          ecosystemsLoading && agentItems.length === 0 ? (
            <PublicChatLauncherNoAgentsNotice loading capabilitySummary={capabilitySummary} />
          ) : agentItems.length === 0 ? (
            <PublicChatLauncherNoAgentsNotice capabilitySummary={capabilitySummary} />
          ) : (
            <List dense disablePadding>
              {agentItems.map((item) => (
                <ListItemButton
                  key={item.key}
                  onClick={item.onClick}
                  disabled={(item as any).disabled}
                  sx={{ py: 1.2 }}
                >
                  <ListItemIcon sx={{ minWidth: 40 }}>{item.icon}</ListItemIcon>
                  <ListItemText
                    primary={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                        <Typography variant="body2" fontWeight={600}>{item.label}</Typography>
                        {(item as any).badge && (
                          <Typography variant="caption" color="text.secondary" sx={{ fontStyle: 'italic' }}>
                            {(item as any).badge}
                          </Typography>
                        )}
                      </Box>
                    }
                    secondary={<Typography variant="caption" color="text.secondary">{item.description}</Typography>}
                  />
                </ListItemButton>
              ))}
            </List>
          )
        ) : (
          <List dense disablePadding>
            {modeItems.map((item) => (
              <ListItemButton
                key={item.key}
                onClick={item.onClick}
                disabled={(item as any).disabled}
                sx={{ py: 1.2 }}
              >
                <ListItemIcon sx={{ minWidth: 40 }}>{item.icon}</ListItemIcon>
                <ListItemText
                  primary={
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                      <Typography variant="body2" fontWeight={600}>{item.label}</Typography>
                      {(item as any).badge && (
                        <Typography variant="caption" color="text.secondary" sx={{ fontStyle: 'italic' }}>
                          {(item as any).badge}
                        </Typography>
                      )}
                    </Box>
                  }
                  secondary={<Typography variant="caption" color="text.secondary">{item.description}</Typography>}
                />
              </ListItemButton>
            ))}
          </List>
        )}
      </Box>
    </Box>
  )
}

export default PublicSidebarChatLauncher


