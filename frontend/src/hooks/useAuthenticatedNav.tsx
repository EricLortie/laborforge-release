import React, { useMemo } from 'react'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  AUTH_NAV_SECTION_IDS,
  buildAuthenticatedNavConfig,
  type AuthNavBadgeKey,
  type AuthNavItem,
  type AuthNavPrimaryAction,
  type AuthNavUtility,
} from '../components/layout/authenticatedNavigationConfig'
import type { BlockMenuSectionConfig } from '../components/layout/BlockMenu'
import type { MobileNavItem } from '../components/layout/MobileBottomNav'
import { useSession } from '../components/SessionManager'
import { useConversations } from '../contexts/ConversationsContext'
import { useNotifications } from '../contexts/NotificationsContext'
import { useGlobalSearchStore } from '../stores/globalSearchStore'

/**
 * useAuthenticatedNav — the single consumption seam for the authenticated app's
 * navigation. BOTH renderers (desktop sidebar BlockMenu, mobile MobileBottomNav)
 * read their items from here; neither touches the raw config module.
 *
 * Why this is the seam: it is the one place that turns the static, serializable
 * nav DATA (`authenticatedNavigationConfig`) into rendered structures —
 * filtering by role, instantiating icons, binding actions, and resolving live
 * badge counts. When dynamic / configurable menus arrive, the dynamic source
 * merges in HERE (via `buildAuthenticatedNavConfig`'s `dynamicSections`), and
 * every renderer downstream picks it up unchanged. Mirrors how the public
 * surface funnels `buildPublicNavSections()` through its two renderers.
 */

export interface ResolvedUtility extends AuthNavUtility {
  /** Live count for this utility's badgeKey (0 when none). */
  badge: number
}

export interface ResolvedPrimaryAction extends AuthNavPrimaryAction {
  /** Sum of the action's badgeKeys (chat = notifications + messages). */
  badge: number
}

export interface UseAuthenticatedNavResult {
  /** BlockMenu sections for the desktop sidebar (role-filtered, icons live). */
  desktopSections: BlockMenuSectionConfig[]
  /** MobileBottomNav items: dock groups folded by mobileDockKey + center Chat. */
  mobileItems: MobileNavItem[]
  /** Footer/quick-access utilities with resolved badge counts. */
  utilities: ResolvedUtility[]
  /** The primary action (Chat) with its resolved badge. */
  primaryAction: ResolvedPrimaryAction
  /** Raw live counts, keyed — for any consumer that wants them directly. */
  badgeCounts: Record<AuthNavBadgeKey, number>
  /** Section ids, for useBlockMenuState validSectionIds (stale-state self-heal). */
  sectionIds: string[]
}

export function useAuthenticatedNav(): UseAuthenticatedNavResult {
  const { slug, userRole } = useEcosystem()
  const { user } = useSession()
  const { unreadCount: notifUnread } = useNotifications()
  const { unreadCount: msgUnread } = useConversations()

  const isSuperuser = user?.is_superuser ?? false
  const role = userRole || 'member'

  const badgeCounts = useMemo<Record<AuthNavBadgeKey, number>>(
    () => ({ notifications: notifUnread ?? 0, messages: msgUnread ?? 0 }),
    [notifUnread, msgUnread],
  )

  return useMemo(() => {
    const config = buildAuthenticatedNavConfig({ slug: slug || '' })

    const isVisible = (item: AuthNavItem) => {
      if (item.adminOnly && role !== 'admin' && !isSuperuser) return false
      if (item.superadminOnly && !isSuperuser) return false
      return true
    }

    const badgeFor = (key?: AuthNavBadgeKey) =>
      key ? badgeCounts[key] : undefined

    // Non-route items (e.g. Search) carry an actionKey resolved to a handler
    // here, keeping the data module serializable for a future dynamic source.
    const onClickFor = (
      item: AuthNavItem,
    ): ((event: React.MouseEvent) => void) | undefined => {
      if (item.actionKey === 'open-search') {
        return () => useGlobalSearchStore.getState().open()
      }
      return undefined
    }

    // --- Desktop: BlockMenu sections (BlockMenu computes `active` itself) ---
    const desktopSections: BlockMenuSectionConfig[] = config.sections
      .map((section) => ({
        id: section.id,
        title: section.title,
        icon: <section.Icon />,
        color: section.color,
        gridColumns: { xs: 12, sm: 12, md: 12 },
        badge: badgeFor(section.badgeKey),
        items: section.items.filter(isVisible).map((item) => ({
          itemKey: item.id,
          label: item.label,
          description: item.description,
          icon: <item.Icon />,
          path: item.path,
          onClick: onClickFor(item),
          comingSoon: item.comingSoon,
          badge:
            item.badgeKey && item.badgeKey === section.badgeKey
              ? undefined
              : badgeFor(item.badgeKey),
        })),
      }))
      .filter((section) => section.items.length > 0)

    // --- Mobile: dock groups folded by mobileDockKey, center Chat spliced ---
    const dockOrder: string[] = []
    const dockByKey = new Map<string, MobileNavItem>()
    for (const section of config.sections) {
      // Visibility is decided here (the single filter authority), so the
      // role flags are intentionally NOT forwarded — a downstream FlyUpMenu
      // re-filter that doesn't know about superuser would otherwise re-hide
      // items the hook deliberately kept.
      const items = section.items.filter(isVisible).map((item) => ({
        text: item.label,
        description: item.description,
        icon: <item.Icon />,
        path: item.path ?? '#',
        onClick: onClickFor(item),
        badge:
          item.badgeKey && item.badgeKey === section.badgeKey
            ? undefined
            : badgeFor(item.badgeKey),
        comingSoon: item.comingSoon,
      }))
      if (items.length === 0) continue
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
      dockOrder.push(section.mobileDockKey)
    }
    const docks = dockOrder.map((key) => dockByKey.get(key) as MobileNavItem)

    // The chat fly-up is supplied as primaryActionContent by the renderer, so
    // the primary dock item carries no sub-items of its own.
    const chat: MobileNavItem = {
      label: config.primaryAction.label,
      icon: <config.primaryAction.Icon />,
      groupKey: config.primaryAction.id,
      isPrimaryAction: true,
      items: [],
    }
    const mobileItems = [...docks]
    mobileItems.splice(Math.floor(mobileItems.length / 2), 0, chat)

    // --- Utilities + primary action with resolved badges (for the footer) ---
    const utilities: ResolvedUtility[] = config.utilities.map((utility) => ({
      ...utility,
      badge: badgeFor(utility.badgeKey) ?? 0,
    }))

    const primaryAction: ResolvedPrimaryAction = {
      ...config.primaryAction,
      badge: (config.primaryAction.badgeKeys ?? []).reduce(
        (sum, key) => sum + (badgeCounts[key] ?? 0),
        0,
      ),
    }

    return {
      desktopSections,
      mobileItems,
      utilities,
      primaryAction,
      badgeCounts,
      sectionIds: AUTH_NAV_SECTION_IDS,
    }
  }, [slug, role, isSuperuser, badgeCounts])
}
