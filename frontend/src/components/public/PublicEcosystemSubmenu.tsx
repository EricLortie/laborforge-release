import React, { useMemo } from 'react'
import FolderOpenIcon from '@mui/icons-material/FolderOpen'
import ForumIcon from '@mui/icons-material/Forum'
import GroupsIcon from '@mui/icons-material/Groups'
import HistoryIcon from '@mui/icons-material/History'
import InfoIcon from '@mui/icons-material/Info'
import PeopleIcon from '@mui/icons-material/People'
import { Box, Typography } from '@mui/material'
import { useLocation, useSearchParams } from 'react-router-dom'
import { BlockMenuItem } from '../layout/BlockMenu/BlockMenuItem'



type EcosystemTabKey = 'details' | 'agents' | 'content' | 'posts' | 'rooms' | 'conversations'

const TAB_ITEMS: Array<{
  key: EcosystemTabKey
  label: string
  description: string
  icon: React.ReactNode
}> = [
  { key: 'details', label: 'Overview', description: 'Summary, tags, and key stats', icon: <InfoIcon /> },
  { key: 'agents', label: 'Agents', description: 'Public agents in this ecosystem', icon: <PeopleIcon /> },
  { key: 'content', label: 'Content', description: 'Public documents and resources', icon: <FolderOpenIcon /> },
  { key: 'posts', label: 'Posts', description: 'Public posts from this ecosystem', icon: <ForumIcon /> },
  { key: 'rooms', label: 'Rooms', description: 'Ecosystem rooms and platform rooms', icon: <GroupsIcon /> },
  { key: 'conversations', label: 'Conversations', description: 'Shared conversations and activity', icon: <HistoryIcon /> },
]

export function PublicEcosystemSubmenu(props: { ecosystemSlug: string }) {
  const location = useLocation()
  const [searchParams] = useSearchParams()

  const activeTab = (searchParams.get('tab') || 'details') as EcosystemTabKey
  const basePath = `/discover/ecosystem/${props.ecosystemSlug}`

  const isActive = useMemo(() => {
    // Only “active” when we're on the base ecosystem route.
    // If later we add nested public ecosystem pages, we can broaden this.
    return location.pathname === basePath
  }, [location.pathname, basePath])

  if (!isActive) return null

  return (
    <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 1 }}>
      <Box sx={{ mb: 1 }}>
        <Typography variant="overline" color="text.secondary">
          Ecosystem
        </Typography>
        <Typography variant="subtitle1" sx={{ fontWeight: 700, lineHeight: 1.2 }}>
          Sections
        </Typography>
      </Box>

      {TAB_ITEMS.map((t) => (
        <BlockMenuItem
          key={t.key}
          itemKey={`ecosystem-tab-${t.key}`}
          label={t.label}
          description={t.description}
          icon={t.icon}
          path={`${basePath}?tab=${t.key}`}
          active={activeTab === t.key}
          tooltip={t.label}
        />
      ))}
    </Box>
  )
}


