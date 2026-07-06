import React, { useMemo } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import PublicIcon from '@mui/icons-material/Public'
import RefreshIcon from '@mui/icons-material/Refresh'
import AgentIcon from '@mui/icons-material/SmartToy'
import { Box, Typography } from '@mui/material'
import { useLocation, useSearchParams } from 'react-router-dom'
import { buildPublicAgentChatPath, getPublicAgentsBasePath, isPublicAgentChatPath } from '../../utils/publicChatRoutes'
import { BlockMenuItem } from '../layout/BlockMenu/BlockMenuItem'



export function PublicChatSubmenu() {
  const location = useLocation()
  const [searchParams] = useSearchParams()

  const effectiveAgentSlug = useMemo(() => {
    // Support both /discover/agents/:agentSlug and /discover/agents?agent=...
    const parts = location.pathname.split('/').filter(Boolean)
    const idx = parts.indexOf('agents')
    const fromPath = idx >= 0 ? parts[idx + 1] : null
    return fromPath || searchParams.get('agent') || null
  }, [location.pathname, searchParams])

  const effectiveEcosystemSlug = searchParams.get('ecosystem')

  if (!isPublicAgentChatPath(location.pathname)) return null

  return (
    <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 1 }}>
      <Box sx={{ mb: 1 }}>
        <Typography variant="overline" color="text.secondary">
          Agents
        </Typography>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, lineHeight: 1.2 }}>
          Shortcuts
        </Typography>
      </Box>

      <BlockMenuItem
        itemKey="chat-here"
        label="Chat"
        description="Current chat session"
        icon={<ChatIcon />}
        path={buildPublicAgentChatPath(effectiveAgentSlug)}
        active={isPublicAgentChatPath(location.pathname)}
      />

      {effectiveAgentSlug && (
        <BlockMenuItem
          itemKey="chat-agent"
          label="Agent"
          description="View the public agent profile"
          icon={<AgentIcon />}
          path={`/discover/agent/${effectiveAgentSlug}`}
          active={false}
        />
      )}

      {effectiveEcosystemSlug && (
        <BlockMenuItem
          itemKey="chat-ecosystem"
          label="Ecosystem"
          description="View the public ecosystem profile"
          icon={<PublicIcon />}
          path={`/discover/ecosystem/${effectiveEcosystemSlug}`}
          active={false}
        />
      )}

      <BlockMenuItem
        itemKey="chat-new"
        label="New chat"
        description="Start a new conversation"
        icon={<RefreshIcon />}
        path={
          effectiveAgentSlug
            ? `${buildPublicAgentChatPath(effectiveAgentSlug)}?new_chat=1`
            : getPublicAgentsBasePath()
        }
        active={false}
      />
    </Box>
  )
}


