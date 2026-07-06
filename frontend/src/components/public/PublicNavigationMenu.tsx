import React, { useMemo } from 'react'
import { Box } from '@mui/material'
import { useLocation } from 'react-router-dom'
import { useBlockMenuState } from '../../hooks/useBlockMenuState'
import { getPublicAgentsBasePath } from '../../utils/publicChatRoutes'
import { BlockMenu } from '../layout/BlockMenu'
import type { BlockMenuSectionConfig } from '../layout/BlockMenu'
import { useSidebarContext } from '../layout/CollapsibleSidebar'
import { useSession } from '../SessionManager'
import { buildPublicNavSections, PUBLIC_NAV_SECTION_IDS } from './publicNavigationConfig'

/**
 * Desktop sidebar renderer for the public navigation.
 *
 * The menu tree (sections, items, labels, descriptions, routes) lives in
 * publicNavigationConfig.ts, shared with the mobile bottom dock.
 *
 * Note: Chat is accessed via the chat launcher / mobile center button, not a
 * top-level menu item. "My Ecosystems" is in the sidebar footer.
 */
export function PublicMenu() {
  const { collapsed } = useSidebarContext()
  const location = useLocation()
  const { isAuthenticated } = useSession()

  const menuState = useBlockMenuState({
    autoOpenActive: true,
    persist: true,
    storageKey: 'public-menu-state',
    validSectionIds: PUBLIC_NAV_SECTION_IDS,
  })

  const sections: BlockMenuSectionConfig[] = useMemo(() => {
    const path = location.pathname

    return buildPublicNavSections(getPublicAgentsBasePath()).map((section) => ({
      id: section.id,
      title: section.title,
      icon: <section.Icon />,
      color: section.color,
      path: section.path,
      gridColumns: { xs: 12, sm: 12, md: 12 },
      items: section.items
        .filter((item) => !item.requiresAuth || isAuthenticated)
        .map((item) => ({
          itemKey: `${section.id}-${item.id}`,
          label: item.label,
          description: item.description,
          icon: <item.Icon />,
          path: item.path,
          active: item.isActive(path),
        })),
    }))
  }, [location.pathname, isAuthenticated])

  return (
    <Box
      sx={{
        // Keep the last nav items (Platform → Diagnostics/Donate) above the
        // sidebar footer's chat launcher hit target when sections are expanded.
        pb: 14,
      }}
    >
      <BlockMenu
        sections={sections}
        state={menuState}
        elevated={false}
        collapsed={collapsed}
        gridColumns={{ xs: 12, sm: 12, md: 12 }}
      />
    </Box>
  )
}
