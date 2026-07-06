import React, { useMemo, useState } from 'react'
import AdminIcon from '@mui/icons-material/AdminPanelSettings'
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
import { api, getAgents } from '../../api'
import { useSidebarChat } from '../../contexts/SidebarChatContext'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { filterChatInvokableAgents } from '../../utils/agents'
import { buildTenantAgentChatLaunchPath } from '../../utils/publicChatRoutes'
import { buildResourceUrl } from '../../utils/resourceUrls'
import { useEcosystem } from '../EcosystemProvider'



type Step = 'agents' | 'modes'

type SelectedAgent = {
  agentId: number
  ecosystemId: number
  agentName: string
  basePath: string
  description?: string
  accent?: string
}

export function SidebarChatLauncher() {
  const navigate = useNavigate()
  const { slug, id: ecosystemId, primary_agent_id } = useEcosystem()
  const { openChat, closeLauncher } = useSidebarChat()

  const [step, setStep] = useState<Step>('agents')
  const [selected, setSelected] = useState<SelectedAgent | null>(null)

  const currentEcoBase = buildResourceUrl('ecosystem', slug, slug)
  const adminEcoBase = buildResourceUrl('ecosystem', 'admin', 'admin')

  const { data: agents = [] } = useQuery({
    queryKey: ['agents', ecosystemId],
    queryFn: () => getAgents().then((r) => r.data),
    staleTime: 300000,
    refetchOnWindowFocus: false,
    refetchOnMount: false,
    enabled: !!ecosystemId,
  })

  const { data: adminChatAgent } = useQuery({
    queryKey: ['admin-chat-agent'],
    queryFn: async () => {
      const ecoRes = await api.get('/api/public/ecosystems/admin')
      const eco = ecoRes.data
      if (!eco?.id) return null
      const primary = eco.primary_agent
      if (!primary?.id) return null
      return { ecosystemId: eco.id, agentId: primary.id, agentName: primary.name || 'Admin Agent' }
    },
    enabled: slug !== 'admin',
    staleTime: 300000,
    refetchOnWindowFocus: false,
    refetchOnMount: false,
  })

  const primaryAgentName = useMemo(() => {
    if (!primary_agent_id) return 'Primary Agent'
    const match = (agents as any[]).find((a) => a.id === primary_agent_id)
    return match?.name || 'Primary Agent'
  }, [agents, primary_agent_id])

  const agentItems = useMemo(() => {
    const out: Array<{
      key: string
      label: string
      description: string
      icon: React.ReactNode
      accent?: string
      onClick: () => void
      group: 'admin' | 'primary' | 'agents'
    }> = []

    if (slug !== 'admin' && adminChatAgent?.agentId && adminChatAgent?.ecosystemId) {
      out.push({
        key: 'admin-agent',
        label: adminChatAgent.agentName || 'Admin Agent',
        description: 'System-level support and diagnostics',
        icon: <AdminIcon />,
        accent: '#FF9800',
        group: 'admin',
        onClick: () => {
          setSelected({
            agentId: adminChatAgent.agentId,
            ecosystemId: adminChatAgent.ecosystemId,
            agentName: adminChatAgent.agentName || 'Admin Agent',
            basePath: adminEcoBase,
            description: 'System-level support and diagnostics',
            accent: '#FF9800',
          })
          setStep('modes')
        },
      })
    }

    if (primary_agent_id) {
      out.push({
        key: 'primary-agent',
        label: primaryAgentName,
        description: 'Default agent for this ecosystem',
        icon: <AgentIcon />,
        accent: '#2196F3',
        group: 'primary',
        onClick: () => {
          setSelected({
            agentId: primary_agent_id,
            ecosystemId: ecosystemId,
            agentName: primaryAgentName,
            basePath: currentEcoBase,
            description: 'Default agent for this ecosystem',
            accent: '#2196F3',
          })
          setStep('modes')
        },
      })
    }

    const rest = filterChatInvokableAgents(agents as any[])
      .filter((a) => Boolean(a?.id))
      .filter((a) => a.id !== primary_agent_id)
      .sort((a, b) => String(a.name || '').localeCompare(String(b.name || '')))

    for (const a of rest) {
      const desc = String(a.persona || a.instructions || '').split('\n')[0]?.trim() || 'Agent'
      out.push({
        key: `agent-${a.id}`,
        label: a.name || `Agent ${a.id}`,
        description: desc,
        icon: <AgentIcon />,
        group: 'agents',
        onClick: () => {
          setSelected({
            agentId: a.id,
            ecosystemId: ecosystemId,
            agentName: a.name || `Agent ${a.id}`,
            basePath: currentEcoBase,
            description: desc,
          })
          setStep('modes')
        },
      })
    }

    return out
  }, [adminChatAgent, adminEcoBase, agents, currentEcoBase, ecosystemId, primaryAgentName, primary_agent_id, slug])

  const modeItems = useMemo(() => {
    if (!selected) return []
    return [
      {
        key: 'mode-page-work',
        label: 'Work with this page',
        description: 'Use the current page as working context',
        icon: <PageIcon />,
        disabled: true,
        badge: 'Coming Soon',
        onClick: () => {
          // Coming soon: non-interactive placeholder.
        },
      },
      {
        key: 'mode-sidebar',
        label: 'Sidebar Text',
        description: 'Text chat inside the sidebar',
        icon: <SidebarTextIcon />,
        onClick: () => {
          openChat({ agentId: selected.agentId, agentName: selected.agentName, chatEcosystemId: selected.ecosystemId })
          closeLauncher()
        },
      },
      {
        key: 'mode-full',
        label: 'Full Chat',
        description: 'Open the full chat page',
        icon: <FullChatIcon />,
        onClick: () => {
          navigateWithIntent(navigate, buildTenantAgentChatLaunchPath(selected.basePath, selected.agentId))
          closeLauncher()
        },
      },
      {
        key: 'mode-voice',
        label: 'Voice',
        description: 'Voice-enabled chat experience',
        icon: <VoiceIcon />,
        onClick: () => {
          navigateWithIntent(
            navigate,
            buildTenantAgentChatLaunchPath(selected.basePath, selected.agentId, {
              mode: 'voice',
              voiceSurface: 'sidebar-chat',
            })
          )
          closeLauncher()
        },
      },
    ]
  }, [closeLauncher, navigate, openChat, selected])

  const title = step === 'agents' ? 'Chat' : selected?.agentName || 'Chat'

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 1.5,
          py: 1,
        }}
      >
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
              {step === 'agents' ? 'Select an agent' : 'Select a chat mode'}
            </Typography>
          </Box>
        </Box>

        <IconButton size="small" onClick={closeLauncher} aria-label="Close launcher">
          <CloseIcon fontSize="small" />
        </IconButton>
      </Box>

      <Divider />

      <Box sx={{ px: 1, py: 0.5, overflow: 'auto', flex: 1 }}>
        {step === 'agents' ? (
          <>
            {agentItems.some((i) => i.group === 'admin') && (
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ px: 1.5, pt: 1.25, pb: 0.5, display: 'block', letterSpacing: 0.2 }}
              >
                Platform
              </Typography>
            )}
            <List dense disablePadding>
              {agentItems
                .filter((i) => i.group === 'admin')
                .map((item) => (
                  <ListItemButton
                    key={item.key}
                    onClick={item.onClick}
                    sx={{
                      mx: 0.75,
                      my: 0.5,
                      borderRadius: 1.5,
                      py: 1,
                      minHeight: 60,
                      alignItems: 'flex-start',
                      border: 1,
                      borderColor: 'divider',
                      bgcolor: 'background.paper',
                      '&:hover': { bgcolor: 'action.hover' },
                    }}
                  >
                    <ListItemIcon sx={{ minWidth: 40, mt: 0.25, color: item.accent || 'text.secondary' }}>
                      {item.icon}
                    </ListItemIcon>
                    <ListItemText
                      primary={
                        <Typography variant="body2" fontWeight={600} noWrap>
                          {item.label}
                        </Typography>
                      }
                      secondary={
                        <Typography
                          variant="caption"
                          color="text.secondary"
                          sx={{
                            display: '-webkit-box',
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: 'vertical',
                            overflow: 'hidden',
                            whiteSpace: 'normal',
                            lineHeight: 1.2,
                          }}
                        >
                          {item.description}
                        </Typography>
                      }
                      sx={{ my: 0 }}
                    />
                  </ListItemButton>
                ))}
            </List>

            {(agentItems.some((i) => i.group === 'primary') || agentItems.some((i) => i.group === 'agents')) && (
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ px: 1.5, pt: 1.25, pb: 0.5, display: 'block', letterSpacing: 0.2 }}
              >
                This ecosystem
              </Typography>
            )}
            <List dense disablePadding>
              {agentItems
                .filter((i) => i.group !== 'admin')
                .map((item) => (
                  <ListItemButton
                    key={item.key}
                    onClick={item.onClick}
                    sx={{
                      mx: 0.75,
                      my: 0.5,
                      borderRadius: 1.5,
                      py: 1,
                      minHeight: 60,
                      alignItems: 'flex-start',
                      border: 1,
                      borderColor: 'divider',
                      bgcolor: item.group === 'primary' ? 'action.selected' : 'background.paper',
                      '&:hover': { bgcolor: 'action.hover' },
                    }}
                  >
                    <ListItemIcon sx={{ minWidth: 40, mt: 0.25, color: item.accent || 'text.secondary' }}>
                      {item.icon}
                    </ListItemIcon>
                    <ListItemText
                      primary={
                        <Typography variant="body2" fontWeight={600} noWrap>
                          {item.label}
                        </Typography>
                      }
                      secondary={
                        <Typography
                          variant="caption"
                          color="text.secondary"
                          sx={{
                            display: '-webkit-box',
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: 'vertical',
                            overflow: 'hidden',
                            whiteSpace: 'normal',
                            lineHeight: 1.2,
                          }}
                        >
                          {item.description}
                        </Typography>
                      }
                      sx={{ my: 0 }}
                    />
                  </ListItemButton>
                ))}
            </List>
          </>
        ) : (
          <>
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ px: 1.5, pt: 1.25, pb: 0.5, display: 'block', letterSpacing: 0.2 }}
            >
              Modes
            </Typography>
            <List dense disablePadding>
              {modeItems.map((item) => (
                <ListItemButton
                  key={item.key}
                  onClick={item.onClick}
                  disabled={Boolean((item as any).disabled)}
                  sx={{
                    mx: 0.75,
                    my: 0.5,
                    borderRadius: 1.5,
                    py: 1,
                    minHeight: 60,
                    alignItems: 'flex-start',
                    border: 1,
                    borderColor: 'divider',
                    bgcolor: 'background.paper',
                    '&:hover': { bgcolor: 'action.hover' },
                  }}
                >
                  <ListItemIcon sx={{ minWidth: 40, mt: 0.25, color: 'text.secondary' }}>{item.icon}</ListItemIcon>
                  <ListItemText
                    primary={
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                        <Typography variant="body2" fontWeight={600} noWrap sx={{ minWidth: 0 }}>
                          {item.label}
                        </Typography>
                        {(item as any).badge && (
                          <Typography variant="caption" color="text.secondary" noWrap>
                            {(item as any).badge}
                          </Typography>
                        )}
                      </Box>
                    }
                    secondary={
                      <Typography
                        variant="caption"
                        color="text.secondary"
                        sx={{
                          display: '-webkit-box',
                          WebkitLineClamp: 2,
                          WebkitBoxOrient: 'vertical',
                          overflow: 'hidden',
                          whiteSpace: 'normal',
                          lineHeight: 1.2,
                        }}
                      >
                        {item.description}
                      </Typography>
                    }
                    sx={{ my: 0 }}
                  />
                </ListItemButton>
              ))}
            </List>
          </>
        )}
      </Box>
    </Box>
  )
}


