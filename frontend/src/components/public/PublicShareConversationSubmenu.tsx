import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import InfoIcon from '@mui/icons-material/Info'
import { Box, Typography } from '@mui/material'
import { useLocation, useSearchParams } from 'react-router-dom'
import { BlockMenuItem } from '../layout/BlockMenu/BlockMenuItem'



type ShareTabKey = 'overview' | 'messages'

export function PublicShareConversationSubmenu(props: { token: string }) {
  const location = useLocation()
  const [searchParams] = useSearchParams()
  const activeTab = (searchParams.get('tab') || 'overview') as ShareTabKey

  const basePath = `/share/conversation/${props.token}`
  if (location.pathname !== basePath) return null

  return (
    <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 1 }}>
      <Box sx={{ mb: 1 }}>
        <Typography variant="overline" color="text.secondary">
          Shared conversation
        </Typography>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, lineHeight: 1.2 }}>
          Sections
        </Typography>
      </Box>

      <BlockMenuItem
        itemKey="share-overview"
        label="Overview"
        description="Title, visibility, and metadata"
        icon={<InfoIcon />}
        path={`${basePath}?tab=overview`}
        active={activeTab === 'overview'}
      />

      <BlockMenuItem
        itemKey="share-messages"
        label="Messages"
        description="Read the conversation transcript"
        icon={<ChatIcon />}
        path={`${basePath}?tab=messages`}
        active={activeTab === 'messages'}
      />
    </Box>
  )
}


