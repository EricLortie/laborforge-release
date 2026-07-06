import React, { useMemo, useState } from 'react'
import AdminIcon from '@mui/icons-material/AdminPanelSettings'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import CloseIcon from '@mui/icons-material/Close'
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
import { api, getAgents } from '../../../api'
import { closeThenNavigateWithIntent } from '../../../utils/navigationLoading'
import { filterChatInvokableAgents } from '../../../utils/agents'
import { buildTenantAgentChatLaunchPath } from '../../../utils/publicChatRoutes'
import { buildResourceUrl } from '../../../utils/resourceUrls'
import { useEcosystem } from '../../EcosystemProvider'
/**
 * MobileChatLauncher Component
 *
 * Mobile-optimized chat launcher for authenticated users.
 * Similar to SidebarChatLauncher but without sidebar-specific options.
 */




type Step = 'agents' | 'modes'

type SelectedAgent = {
  agentId: number
  ecosystemId: number
  agentName: string
  basePath: string
  description?: string
  accent?: string
}

interface MobileChatLauncherProps {
  onClose: () => void
}

export function MobileChatLauncher({ onClose }: MobileChatLauncherProps) {
  const navigate = useNavigate()
  const { slug, id: ecosystemId, primary_agent_id } = useEcosystem()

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

  // Mobile-optimized modes (no sidebar text option)
  const modeItems = useMemo(() => {
    if (!selected) return []
    return [
      {
        key: 'mode-full',
        label: 'Text Chat',
        description: 'Full-screen text chat experience',
        icon: <FullChatIcon />,
        onClick: () => {
          closeThenNavigateWithIntent(
            onClose,
            navigate,
            // Explicit text choice → carry ?mode=text so the chat honours it and
            // does not pop the agent's launchpad mode-selector over the composer.
            buildTenantAgentChatLaunchPath(selected.basePath, selected.agentId, { mode: 'text' }),
          )
        },
      },
      {
        key: 'mode-voice',
        label: 'Voice Chat',
        description: 'Voice-enabled conversation',
        icon: <VoiceIcon />,
        onClick: () => {
          closeThenNavigateWithIntent(
            onClose,
            navigate,
            buildTenantAgentChatLaunchPath(selected.basePath, selected.agentId, {
              mode: 'voice',
              voiceSurface: 'sidebar-chat',
            }),
          )
        },
      },
    ]
  }, [navigate, onClose, selected])

  const title = step === 'agents' ? 'Chat' : selected?.agentName || 'Chat'

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 2,
          py: 1.5,
          borderBottom: '1px solid var(--game-border-subtle)',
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
              sx={{
                flexShrink: 0,
                color: 'var(--game-text-secondary)',
                '&:hover': { color: 'var(--game-primary)' },
              }}
            >
              <ArrowBackIcon fontSize="small" />
            </IconButton>
          )}
          <Box sx={{ minWidth: 0 }}>
            <Typography
              variant="body1"
              fontWeight={700}
              noWrap
              sx={{
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
              }}
            >
              {title}
            </Typography>
            <Typography
              variant="caption"
              noWrap
              sx={{ color: 'var(--game-text-muted)' }}
            >
              {step === 'agents' ? 'Select an agent' : 'Select a chat mode'}
            </Typography>
          </Box>
        </Box>

        <IconButton
          size="small"
          onClick={onClose}
          aria-label="Close"
          sx={{
            color: 'var(--game-text-secondary)',
            '&:hover': { color: 'var(--game-primary)' },
          }}
        >
          <CloseIcon fontSize="small" />
        </IconButton>
      </Box>

      {/* Content */}
      <Box sx={{ flex: 1, overflow: 'auto', px: 1, py: 1 }}>
        {step === 'agents' ? (
          <>
            {agentItems.some((i) => i.group === 'admin') && (
              <Typography
                variant="caption"
                sx={{
                  px: 1.5,
                  pt: 1,
                  pb: 0.5,
                  display: 'block',
                  color: 'var(--game-text-muted)',
                  fontFamily: 'var(--game-font-body)',
                  letterSpacing: '0.05em',
                  textTransform: 'uppercase',
                  fontSize: '0.65rem',
                }}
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
                      mx: 0.5,
                      my: 0.5,
                      borderRadius: 2,
                      py: 1.5,
                      minHeight: 64,
                      alignItems: 'flex-start',
                      border: '1px solid var(--game-border-subtle)',
                      bgcolor: 'transparent',
                      transition: 'all 0.2s ease',
                      '&:hover': {
                        bgcolor: 'rgba(0, 240, 255, 0.08)',
                        borderColor: 'var(--game-primary-dim)',
                      },
                    }}
                  >
                    <ListItemIcon
                      sx={{
                        minWidth: 44,
                        mt: 0.25,
                        color: item.accent || 'var(--game-text-secondary)',
                      }}
                    >
                      {item.icon}
                    </ListItemIcon>
                    <ListItemText
                      primary={
                        <Typography
                          variant="body2"
                          fontWeight={600}
                          noWrap
                          sx={{
                            fontFamily: 'var(--game-font-heading)',
                            color: 'var(--game-text-primary)',
                          }}
                        >
                          {item.label}
                        </Typography>
                      }
                      secondary={
                        <Typography
                          variant="caption"
                          sx={{
                            display: '-webkit-box',
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: 'vertical',
                            overflow: 'hidden',
                            whiteSpace: 'normal',
                            lineHeight: 1.3,
                            color: 'var(--game-text-muted)',
                            fontFamily: 'var(--game-font-body)',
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

            {(agentItems.some((i) => i.group === 'primary') ||
              agentItems.some((i) => i.group === 'agents')) && (
              <Typography
                variant="caption"
                sx={{
                  px: 1.5,
                  pt: 1.5,
                  pb: 0.5,
                  display: 'block',
                  color: 'var(--game-text-muted)',
                  fontFamily: 'var(--game-font-body)',
                  letterSpacing: '0.05em',
                  textTransform: 'uppercase',
                  fontSize: '0.65rem',
                }}
              >
                This Ecosystem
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
                      mx: 0.5,
                      my: 0.5,
                      borderRadius: 2,
                      py: 1.5,
                      minHeight: 64,
                      alignItems: 'flex-start',
                      border: '1px solid var(--game-border-subtle)',
                      bgcolor:
                        item.group === 'primary'
                          ? 'rgba(0, 240, 255, 0.05)'
                          : 'transparent',
                      transition: 'all 0.2s ease',
                      '&:hover': {
                        bgcolor: 'rgba(0, 240, 255, 0.08)',
                        borderColor: 'var(--game-primary-dim)',
                      },
                    }}
                  >
                    <ListItemIcon
                      sx={{
                        minWidth: 44,
                        mt: 0.25,
                        color: item.accent || 'var(--game-text-secondary)',
                      }}
                    >
                      {item.icon}
                    </ListItemIcon>
                    <ListItemText
                      primary={
                        <Typography
                          variant="body2"
                          fontWeight={600}
                          noWrap
                          sx={{
                            fontFamily: 'var(--game-font-heading)',
                            color: 'var(--game-text-primary)',
                          }}
                        >
                          {item.label}
                        </Typography>
                      }
                      secondary={
                        <Typography
                          variant="caption"
                          sx={{
                            display: '-webkit-box',
                            WebkitLineClamp: 2,
                            WebkitBoxOrient: 'vertical',
                            overflow: 'hidden',
                            whiteSpace: 'normal',
                            lineHeight: 1.3,
                            color: 'var(--game-text-muted)',
                            fontFamily: 'var(--game-font-body)',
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
              sx={{
                px: 1.5,
                pt: 1,
                pb: 0.5,
                display: 'block',
                color: 'var(--game-text-muted)',
                fontFamily: 'var(--game-font-body)',
                letterSpacing: '0.05em',
                textTransform: 'uppercase',
                fontSize: '0.65rem',
              }}
            >
              Chat Mode
            </Typography>
            <List dense disablePadding>
              {modeItems.map((item) => (
                <ListItemButton
                  key={item.key}
                  onClick={item.onClick}
                  sx={{
                    mx: 0.5,
                    my: 0.5,
                    borderRadius: 2,
                    py: 1.5,
                    minHeight: 64,
                    alignItems: 'flex-start',
                    border: '1px solid var(--game-border-subtle)',
                    bgcolor: 'transparent',
                    transition: 'all 0.2s ease',
                    '&:hover': {
                      bgcolor: 'rgba(0, 240, 255, 0.08)',
                      borderColor: 'var(--game-primary-dim)',
                    },
                  }}
                >
                  <ListItemIcon
                    sx={{ minWidth: 44, mt: 0.25, color: 'var(--game-primary)' }}
                  >
                    {item.icon}
                  </ListItemIcon>
                  <ListItemText
                    primary={
                      <Typography
                        variant="body2"
                        fontWeight={600}
                        noWrap
                        sx={{
                          fontFamily: 'var(--game-font-heading)',
                          color: 'var(--game-text-primary)',
                        }}
                      >
                        {item.label}
                      </Typography>
                    }
                    secondary={
                      <Typography
                        variant="caption"
                        sx={{
                          color: 'var(--game-text-muted)',
                          fontFamily: 'var(--game-font-body)',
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

export default MobileChatLauncher
