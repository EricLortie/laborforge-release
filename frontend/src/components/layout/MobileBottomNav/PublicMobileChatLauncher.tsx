import React, { useMemo, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import CloseIcon from '@mui/icons-material/Close'
import VoiceIcon from '@mui/icons-material/Mic'
import FullChatIcon from '@mui/icons-material/OpenInFull'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Box,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../../../api'
import { PublicChatLauncherNoAgentsNotice } from '../../public/PublicChatLauncherNoAgentsNotice'
import { useNotices } from '../../../hooks/useNotices'
import { closeThenNavigateWithIntent } from '../../../utils/navigationLoading'
import { buildPublicAgentChatLaunchPath } from '../../../utils/publicChatRoutes'
/**
 * PublicMobileChatLauncher Component
 *
 * Mobile-optimized chat launcher for public/unauthenticated users.
 * Shows system agents from featured ecosystems.
 */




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
  is_system?: boolean
  primary_agent?: PublicPrimaryAgent
}

type SelectedAgent = {
  agentId: number
  agentSlug: string
  ecosystemId: number
  agentName: string
  description?: string
}

function isChatEnabled(agent?: PublicPrimaryAgent | null) {
  if (!agent) return false
  if (typeof agent.can_chat === 'boolean') return agent.can_chat
  return Boolean(agent.chat_enabled)
}

interface PublicMobileChatLauncherProps {
  onClose: () => void
}

export function PublicMobileChatLauncher({ onClose }: PublicMobileChatLauncherProps) {
  const navigate = useNavigate()
  const { capabilitySummary } = useNotices({ ecosystemId: null, refetchInterval: 60_000 })

  const [step, setStep] = useState<Step>('agents')
  const [selected, setSelected] = useState<SelectedAgent | null>(null)

  const { data: highlightedEcosystems = [], isLoading: ecosystemsLoading } = useQuery({
    queryKey: ['public-mobile-chat-launcher-ecosystems'],
    queryFn: async () => {
      const res = await api.get('/api/public/ecosystems?sort_by=featured&limit=50')
      const results = res.data?.results || []
      return Array.isArray(results) ? (results as PublicEcosystemLite[]) : []
    },
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  })

  // Match landing page behavior: prefer system ecosystems (sorted by id), take first several
  const systemAgents = useMemo(() => {
    const ecos = highlightedEcosystems || []
    const systemEcos = ecos
      .filter((e) => e.is_system === true)
      .sort((a, b) => (a.id || 0) - (b.id || 0))
      .slice(0, 6)

    const out: SelectedAgent[] = []
    for (const eco of systemEcos) {
      const a = eco.primary_agent
      if (!a?.id || !a?.slug) continue
      if (!isChatEnabled(a)) continue
      out.push({
        agentId: a.id,
        agentSlug: a.slug,
        ecosystemId: eco.id,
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

  // Mobile-optimized modes (no sidebar text option)
  const modeItems = useMemo(() => {
    if (!selected) return []
    // Explicit text choice → carry ?mode=text so the chat honours it and does not
    // pop the agent's launchpad mode-selector over the composer.
    const baseToFullChat = buildPublicAgentChatLaunchPath(selected.agentSlug, { mode: 'text' })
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
            baseToFullChat,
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
            buildPublicAgentChatLaunchPath(selected.agentSlug, { mode: 'voice', voiceSurface: 'sidebar-chat' }),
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
              {step === 'agents' ? 'Select a platform agent' : 'Select a chat mode'}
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
          ecosystemsLoading && agentItems.length === 0 ? (
            <PublicChatLauncherNoAgentsNotice loading capabilitySummary={capabilitySummary} />
          ) : agentItems.length === 0 ? (
            <PublicChatLauncherNoAgentsNotice capabilitySummary={capabilitySummary} />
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
                Platform Agents
              </Typography>
              <List dense disablePadding>
                {agentItems.map((item) => (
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
                        color: 'var(--game-text-secondary)',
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
          )
        ) : modeItems.length === 0 ? null : (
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
                    sx={{
                      minWidth: 44,
                      mt: 0.25,
                      color: 'var(--game-primary)',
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
        )}
      </Box>
    </Box>
  )
}

export default PublicMobileChatLauncher
