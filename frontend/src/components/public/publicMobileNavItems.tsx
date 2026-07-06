import React, { useMemo } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import { useLocation } from 'react-router-dom'
import { getPublicAgentsBasePath } from '../../utils/publicChatRoutes'
import type { MobileNavItem } from '../layout/MobileBottomNav'
import { useSession } from '../SessionManager'
import { buildPublicNavSections } from './publicNavigationConfig'

/**
 * Mobile bottom-dock renderer for the public navigation.
 *
 * The menu tree lives in publicNavigationConfig.ts, shared with the desktop
 * sidebar. Sections that share a mobileDockKey fold into one dock group (the
 * dock fits 4 groups around the center Chat action), taking the first
 * section's label and icon.
 *
 * Layout: 2 groups left | Chat center | 2 groups right — the Chat primary
 * action is spliced into the middle of the dock groups, matching the internal
 * app shell UX.
 */
export function usePublicMobileNavItems(): MobileNavItem[] {
  const location = useLocation()
  const { isAuthenticated } = useSession()

  return useMemo(() => {
    const publicAgentsPath = getPublicAgentsBasePath()
    const sections = buildPublicNavSections(publicAgentsPath)

    const docks: MobileNavItem[] = []
    const dockByKey = new Map<string, MobileNavItem>()

    for (const section of sections) {
      const items = section.items
        .filter((item) => !item.requiresAuth || isAuthenticated)
        .map((item) => ({
          text: item.label,
          description: item.description,
          icon: <item.Icon />,
          path: item.path,
        }))

      const existing = dockByKey.get(section.mobileDockKey)
      if (existing) {
        existing.items.push(...items)
        continue
      }

      const dock: MobileNavItem = {
        label: section.title,
        icon: <section.Icon />,
        groupKey: section.mobileDockKey,
        items,
      }
      dockByKey.set(section.mobileDockKey, dock)
      docks.push(dock)
    }

    const agentsItem = sections
      .flatMap((section) => section.items)
      .find((item) => item.id === 'agents')

    const chat: MobileNavItem = {
      label: 'Chat',
      icon: <ChatIcon />,
      groupKey: 'chat',
      isPrimaryAction: true,
      items: agentsItem
        ? [
            {
              text: agentsItem.label,
              description: agentsItem.description,
              icon: <agentsItem.Icon />,
              path: agentsItem.path,
            },
          ]
        : [],
    }

    docks.splice(Math.floor(docks.length / 2), 0, chat)

    return docks
  }, [location.pathname, isAuthenticated])
}
