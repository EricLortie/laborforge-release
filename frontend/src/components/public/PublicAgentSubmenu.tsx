import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import ForumIcon from '@mui/icons-material/Forum'
import InfoIcon from '@mui/icons-material/Info'
import PublicIcon from '@mui/icons-material/Public'
import { Box, Typography } from '@mui/material'
import { useLocation, useSearchParams } from 'react-router-dom'
import { buildPublicAgentChatPath, isPublicAgentChatPath } from '../../utils/publicChatRoutes'
import { BlockMenuItem } from '../layout/BlockMenu/BlockMenuItem'



type AgentTabKey = 'overview' | 'ratings' | 'ecosystem'

const TAB_ITEMS: Array<{
  key: AgentTabKey
  label: string
  description: string
  icon: React.ReactNode
}> = [
  { key: 'overview', label: 'Overview', description: 'Identity, tags, and chat access', icon: <InfoIcon /> },
  { key: 'ratings', label: 'Ratings', description: 'Community ratings and summaries', icon: <ForumIcon /> },
  { key: 'ecosystem', label: 'Ecosystem', description: 'Where this agent belongs', icon: <PublicIcon /> },
]

export function PublicAgentSubmenu(props: { agentSlug: string }) {
  const location = useLocation()
  const [searchParams] = useSearchParams()

  const activeTab = (searchParams.get('tab') || 'overview') as AgentTabKey
  const basePath = `/discover/agent/${props.agentSlug}`
  const chatPath = buildPublicAgentChatPath(props.agentSlug)
  const isCurrentAgentChatRoute = location.pathname === chatPath || searchParams.get('agent') === props.agentSlug

  if (location.pathname !== basePath) return null

  return (
    <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 1 }}>
      <Box sx={{ mb: 1 }}>
        <Typography variant="overline" color="text.secondary">
          Agent
        </Typography>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, lineHeight: 1.2 }}>
          Sections
        </Typography>
      </Box>

      {TAB_ITEMS.map((t) => (
        <BlockMenuItem
          key={t.key}
          itemKey={`agent-tab-${t.key}`}
          label={t.label}
          description={t.description}
          icon={t.icon}
          path={`${basePath}?tab=${t.key}`}
          active={activeTab === t.key}
          tooltip={t.label}
        />
      ))}

      {/* Direct route link (not a tab) */}
      <BlockMenuItem
        itemKey="agent-chat"
        label="Chat"
        description="Start a public chat session"
        icon={<ChatIcon />}
        path={chatPath}
        active={isPublicAgentChatPath(location.pathname) && isCurrentAgentChatRoute}
      />
    </Box>
  )
}


