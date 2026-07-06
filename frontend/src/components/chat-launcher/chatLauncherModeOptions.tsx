import React from 'react'
import SidebarTextIcon from '@mui/icons-material/ChatBubbleOutline'
import PageIcon from '@mui/icons-material/Description'
import VoiceIcon from '@mui/icons-material/Mic'
import FullChatIcon from '@mui/icons-material/OpenInFull'
import type { RadialMenuOption } from '../layout/RadialMenu'



/**
 * "Work with this page" mode - currently disabled/coming soon.
 * Use current page as context for the conversation.
 */
export function createPageContextModeOption(args: {
  id: string
  onClick: () => void
  disabled?: boolean
  badge?: string
  color?: string
  label?: string
  description?: string
}): RadialMenuOption {
  return {
    id: args.id,
    icon: <PageIcon sx={{ fontSize: 24 }} />,
    label: args.label || 'This Page',
    description: args.description || 'Chat about this page with the agent',
    color: args.color || '#7B1FA2',
    disabled: args.disabled ?? true,
    badge: args.badge || 'Coming Soon',
    onClick: args.onClick,
  }
}

export function createFullChatModeOption(args: {
  id: string
  onClick: () => void
  color?: string
  label?: string
  description?: string
}): RadialMenuOption {
  return {
    id: args.id,
    icon: <FullChatIcon sx={{ fontSize: 24 }} />,
    label: args.label || 'Full Chat',
    description: args.description || 'Open the full chat page',
    color: args.color || '#455A64',
    onClick: args.onClick,
  }
}

export function createSidebarTextModeOption(args: {
  id: string
  onClick: () => void
  disabled?: boolean
  badge?: string
  color?: string
  label?: string
  description?: string
}): RadialMenuOption {
  return {
    id: args.id,
    icon: <SidebarTextIcon sx={{ fontSize: 24 }} />,
    label: args.label || 'Sidebar Text',
    description: args.description || 'Text chat inside the sidebar',
    color: args.color || '#2E7D32',
    disabled: args.disabled,
    badge: args.badge,
    onClick: args.onClick,
  }
}

export function createVoiceModeOption(args: {
  id: string
  onClick: () => void
  disabled?: boolean
  badge?: string
  color?: string
  label?: string
  description?: string
}): RadialMenuOption {
  return {
    id: args.id,
    icon: <VoiceIcon sx={{ fontSize: 24 }} />,
    label: args.label || 'Voice',
    description: args.description || 'Voice bubble on the sidebar chat button',
    color: args.color || '#1565C0',
    disabled: args.disabled,
    badge: args.badge,
    onClick: args.onClick,
  }
}


