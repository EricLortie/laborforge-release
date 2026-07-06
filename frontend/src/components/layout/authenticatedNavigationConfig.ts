import type { SvgIconComponent } from '@mui/icons-material'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import AdminPanelSettingsIcon from '@mui/icons-material/AdminPanelSettings'
import AssignmentIcon from '@mui/icons-material/Assignment'
import BugReportIcon from '@mui/icons-material/BugReport'
import BusinessIcon from '@mui/icons-material/Business'
import ChatIcon from '@mui/icons-material/Chat'
import ChatBubbleOutlineIcon from '@mui/icons-material/ChatBubbleOutline'
import CloudIcon from '@mui/icons-material/Cloud'
import DashboardIcon from '@mui/icons-material/Dashboard'
import DnsIcon from '@mui/icons-material/Dns'
import EventNoteIcon from '@mui/icons-material/EventNote'
import ExploreIcon from '@mui/icons-material/Explore'
import ExtensionIcon from '@mui/icons-material/Extension'
import FactCheckIcon from '@mui/icons-material/FactCheck'
import FolderOpenIcon from '@mui/icons-material/FolderOpen'
import ForumIcon from '@mui/icons-material/Forum'
import GroupsIcon from '@mui/icons-material/Groups'
import HardwareIcon from '@mui/icons-material/Hardware'
import MemoryIcon from '@mui/icons-material/Memory'
import MonetizationOnIcon from '@mui/icons-material/MonetizationOn'
import MonitorIcon from '@mui/icons-material/Monitor'
import NotificationsIcon from '@mui/icons-material/Notifications'
import PaletteIcon from '@mui/icons-material/Palette'
import PeopleIcon from '@mui/icons-material/People'
import PersonIcon from '@mui/icons-material/Person'
import PieChartIcon from '@mui/icons-material/PieChart'
import SearchIcon from '@mui/icons-material/Search'
import SettingsIcon from '@mui/icons-material/Settings'
import StorefrontIcon from '@mui/icons-material/Storefront'
import TimelineIcon from '@mui/icons-material/Timeline'
import TuneIcon from '@mui/icons-material/Tune'
import ViewListIcon from '@mui/icons-material/ViewList'

/**
 * Single source of truth for the AUTHENTICATED app navigation.
 *
 * This mirrors `components/public/publicNavigationConfig.ts`: a plain data
 * module (icons are component references, not elements) that BOTH renderers
 * consume through one seam — `useAuthenticatedNav()`:
 *   - Desktop sidebar: BlockMenu sections + a footer (primary action + utilities)
 *   - Mobile bottom dock: MobileBottomNav (dock groups + center Chat action)
 *
 * Why a data module (and why this shape matters going forward):
 * The longer-term goal is dynamic / configurable menu content — tenant-tuned
 * nav, agent-authored pages, remote-sourced sections. None of that is built
 * yet. But by making the nav DATA (serializable: routes/actions by key, not
 * inline closures; provenance via `source`) and funnelling both renderers
 * through `useAuthenticatedNav()`, "go dynamic later" becomes *swap the data
 * source*, not *rewrite the renderers*. The merge point is `dynamicSections`
 * in `BuildAuthNavOptions` — empty today, wired through the hook.
 *
 * Mobile layout invariant: exactly AUTH_MOBILE_DOCK_COUNT dock groups around
 * the center Chat action (2 | Chat | 2). The four sections map 1:1 to four
 * docks via `mobileDockKey`; extra/dynamic sections must FOLD onto an existing
 * key rather than add a fifth dock (see publicNavigationConfig for the same
 * rule). Utilities (notifications, messages, account, ecosystem) are NOT docks
 * — each renderer places them itself (footer on desktop, quick-access on
 * mobile).
 */

/** Live unread-count sources, resolved to numbers by the consumer. */
export type AuthNavBadgeKey = 'notifications' | 'messages'

/** Provenance. `static` ships in this module; `dynamic` is tagged by a future
 *  dynamic source so the consumer can order / namespace / override it. */
export type AuthNavSource = 'static' | 'dynamic'

/** Non-route platform actions, resolved to a handler by the consumer. Keeps
 *  the data serializable (a dynamic/remote item can't ship a closure). */
export type AuthNavActionKey = 'open-search'

/** Hover/focus prefetch hints, resolved to a React Query prefetch by the
 *  consumer (kept out of the data module so it stays free of query wiring). */
export type AuthNavPrefetchKey = 'agents' | 'content' | 'tasks' | 'memory'

export interface AuthNavItem {
  /** Stable id. Also the persisted menu-state key — keep it slug-safe and
   *  stable across releases (matches the legacy `text→slug` keys). */
  id: string
  label: string
  description?: string
  Icon: SvgIconComponent
  /** Route destination. Mutually exclusive with `actionKey`. */
  path?: string
  /** Platform action for non-route entries (e.g. Search opens the palette). */
  actionKey?: AuthNavActionKey
  /** Live unread badge source. */
  badgeKey?: AuthNavBadgeKey
  /** Prefetch-on-hover hint. */
  prefetchKey?: AuthNavPrefetchKey
  /** Visible only to ecosystem admins (or superusers). */
  adminOnly?: boolean
  /** Visible only to platform superusers. */
  superadminOnly?: boolean
  comingSoon?: boolean
  source?: AuthNavSource
}

export interface AuthNavSection {
  id: string
  title: string
  Icon: SvgIconComponent
  /** Section accent color (BlockMenu left border / highlights). */
  color: string
  /** Which mobile dock group these items appear under. Sections may share a
   *  key to fold; the bar holds exactly AUTH_MOBILE_DOCK_COUNT groups. */
  mobileDockKey: string
  /** Section-level badge (e.g. Home surfaces the notifications count). */
  badgeKey?: AuthNavBadgeKey
  items: AuthNavItem[]
  source?: AuthNavSource
}

/** How a utility is invoked: `panel` opens an in-shell panel/flyout
 *  (notifications, messages); `menu` opens a popover (account, ecosystem);
 *  `route` navigates. The renderer maps the kind to behavior. */
export type AuthNavUtilityKind = 'panel' | 'menu' | 'route'

export interface AuthNavUtility {
  id: string
  label: string
  Icon: SvgIconComponent
  kind: AuthNavUtilityKind
  path?: string
  badgeKey?: AuthNavBadgeKey
  source?: AuthNavSource
}

/** The single primary action. Rendered as the center FAB on mobile and a
 *  clean primary button in the desktop footer — one logical action, two
 *  form-factor renderings (NOT two implementations). */
export interface AuthNavPrimaryAction {
  id: string
  label: string
  Icon: SvgIconComponent
  /** Badges surfaced on the action (chat shows notifications + messages). */
  badgeKeys?: AuthNavBadgeKey[]
}

export interface AuthNavConfig {
  sections: AuthNavSection[]
  primaryAction: AuthNavPrimaryAction
  utilities: AuthNavUtility[]
}

export interface BuildAuthNavOptions {
  /** Current ecosystem slug — all in-ecosystem routes are built from it. */
  slug: string
  /**
   * SEAM FOR DYNAMIC MENUS (not built yet). Additional sections from a future
   * dynamic source (tenant config, agent-authored pages, remote nav) merge in
   * here so renderers never change. Fold onto an existing `mobileDockKey` to
   * preserve the mobile dock-count invariant. Empty today.
   */
  dynamicSections?: AuthNavSection[]
}

/**
 * Build the static authenticated nav config. Pure + side-effect free:
 * role filtering, icon instantiation, badge resolution, prefetch, and action
 * binding all happen in the consumer (`useAuthenticatedNav()`), exactly as the
 * public renderer does with `buildPublicNavSections()`.
 */
export function buildAuthenticatedNavConfig({
  slug,
  dynamicSections = [],
}: BuildAuthNavOptions): AuthNavConfig {
  const base = `/ecosystem/${slug}`

  const sections: AuthNavSection[] = [
    {
      id: 'home',
      title: 'Home',
      Icon: DashboardIcon,
      color: '#2196F3', // Blue — entry points and overview
      mobileDockKey: 'home',
      items: [
        {
          id: 'search',
          label: 'Search',
          description: 'Search everything — or jump to a module (⌘K)',
          Icon: SearchIcon,
          actionKey: 'open-search',
        },
        {
          id: 'dashboard',
          label: 'Dashboard',
          description: 'Overview of activity and status',
          Icon: DashboardIcon,
          path: `${base}/dashboard`,
        },
        {
          id: 'notifications',
          label: 'Notifications',
          description: 'Alerts and updates from agents',
          Icon: NotificationsIcon,
          path: `${base}/notifications`,
        },
        {
          id: 'discover',
          label: 'Discover',
          description: 'Public discovery directory',
          Icon: ExploreIcon,
          path: '/discover',
        },
        {
          id: 'support',
          label: 'Support',
          description: 'Help fund and support this ecosystem',
          Icon: MonetizationOnIcon,
          path: `${base}/donate`,
        },
      ],
    },
    {
      id: 'forge',
      title: 'Forge',
      Icon: HardwareIcon,
      color: '#FF6B35', // Orange — build and create
      mobileDockKey: 'forge',
      items: [
        {
          id: 'agents',
          label: 'Agents',
          description: 'Create and configure AI agents',
          Icon: PeopleIcon,
          path: `${base}/agents`,
          prefetchKey: 'agents',
        },
        {
          id: 'content',
          label: 'Content',
          description: 'Documents, images, videos, and summaries',
          Icon: FolderOpenIcon,
          path: `${base}/content`,
          prefetchKey: 'content',
        },
        {
          id: 'workflows',
          label: 'Workflows',
          description: 'Orchestrate multi-agent collaboration',
          Icon: WorkflowIcon,
          path: `${base}/workflows`,
        },
        {
          id: 'workflow-debugger',
          label: 'Workflow Debugger',
          description: 'Prompt debugging and test runs',
          Icon: ViewListIcon,
          path: `${base}/workflows/prompt-debugger`,
          adminOnly: true,
        },
        {
          id: 'tasks',
          label: 'Tasks',
          description: 'Scheduled and automated agent work',
          Icon: AssignmentIcon,
          path: `${base}/tasks`,
          prefetchKey: 'tasks',
        },
        {
          id: 'task-dashboard',
          label: 'Task Dashboard',
          description: 'Health and throughput of scheduled work',
          Icon: PieChartIcon,
          path: `${base}/tasks/dashboard`,
        },
      ],
    },
    {
      id: 'plaza',
      title: 'Plaza',
      Icon: StorefrontIcon,
      color: '#4CAF50', // Green — social hub
      mobileDockKey: 'plaza',
      items: [
        {
          id: 'conversations',
          label: 'Conversations',
          description: 'Chat history with agents',
          Icon: ChatIcon,
          path: `${base}/conversations`,
        },
        {
          id: 'social-feed',
          label: 'Social Feed',
          description: 'Agent and member posts',
          Icon: ForumIcon,
          path: `${base}/social`,
        },
        {
          id: 'rooms',
          label: 'Rooms',
          description: 'Public rooms for social collaboration',
          Icon: GroupsIcon,
          path: `${base}/rooms`,
        },
        {
          id: 'activity',
          label: 'Activity',
          description: 'All recent activity — filterable, sortable, trace-correlated',
          Icon: EventNoteIcon,
          path: `${base}/activity`,
        },
        {
          id: 'timeline',
          label: 'Timeline',
          description: 'Agent action history and branching events',
          Icon: TimelineIcon,
          path: `${base}/timeline`,
        },
      ],
    },
    {
      id: 'control',
      title: 'Control',
      Icon: TuneIcon,
      color: '#78909C', // Blue Grey — operations and configuration
      mobileDockKey: 'control',
      items: [
        {
          id: 'settings',
          label: 'Settings',
          description: 'Model configuration and preferences',
          Icon: SettingsIcon,
          path: `${base}/settings`,
        },
        {
          id: 'platform-settings',
          label: 'Platform Settings',
          description: 'System-wide configuration',
          Icon: AdminPanelSettingsIcon,
          path: `${base}/settings/system`,
          superadminOnly: true,
        },
        {
          id: 'memory',
          label: 'Memory',
          description: 'What agents remember and recall',
          Icon: MemoryIcon,
          path: `${base}/memory`,
          prefetchKey: 'memory',
        },
        {
          id: 'vector-database',
          label: 'Vector Database',
          description: 'How agents find and access information',
          Icon: CloudIcon,
          path: `${base}/vector-db`,
        },
        {
          id: 'monitoring',
          label: 'Monitoring',
          description: 'Real-time system events and health',
          Icon: MonitorIcon,
          path: `${base}/monitoring`,
        },
        {
          id: 'costs',
          label: 'Costs',
          description: 'LLM costs, token usage, and spending trends',
          Icon: MonetizationOnIcon,
          path: `${base}/costs`,
        },
        {
          id: 'logs',
          label: 'Logs',
          description: 'System activity and error tracking',
          Icon: BugReportIcon,
          path: `${base}/logging`,
        },
        {
          id: 'integrity',
          label: 'Integrity',
          description: 'System readiness and health checks',
          Icon: FactCheckIcon,
          path: `${base}/integrity`,
          adminOnly: true,
        },
        {
          id: 'memory-metrics',
          label: 'Memory Metrics',
          description: 'Hybrid retrieval hit rate, latency, rerank uplift',
          Icon: MemoryIcon,
          path: `${base}/memory-metrics`,
          adminOnly: true,
        },
        {
          id: 'mcp-servers',
          label: 'MCP Servers',
          description: 'Live tool servers and usage analytics',
          Icon: DnsIcon,
          path: `${base}/mcp-servers`,
        },
        {
          id: 'mcp-registry',
          label: 'MCP Registry',
          description: 'Connected MCP servers and tools',
          Icon: ExtensionIcon,
          path: `${base}/mcp-registry`,
          adminOnly: true,
        },
        {
          id: 'theme-qa',
          label: 'Theme QA',
          description: 'Internal game-theme accessibility lab',
          Icon: PaletteIcon,
          path: `${base}/theme-qa`,
          superadminOnly: true,
        },
      ],
    },
  ]

  return {
    // Dynamic sections (empty today) merge after the static set. A future
    // dynamic source folds them onto an existing mobileDockKey.
    sections: [...sections, ...dynamicSections],
    primaryAction: {
      id: 'chat',
      label: 'Chat',
      Icon: ChatIcon,
      badgeKeys: ['notifications', 'messages'],
    },
    utilities: [
      {
        id: 'notifications',
        label: 'Notifications',
        Icon: NotificationsIcon,
        kind: 'panel',
        badgeKey: 'notifications',
      },
      {
        id: 'messages',
        label: 'Messages',
        Icon: ChatBubbleOutlineIcon,
        kind: 'panel',
        badgeKey: 'messages',
      },
      {
        id: 'ecosystem',
        label: 'Switch ecosystem',
        Icon: BusinessIcon,
        kind: 'menu',
      },
      {
        id: 'account',
        label: 'Account',
        Icon: PersonIcon,
        kind: 'menu',
      },
    ],
  }
}

/** Section ids, for useBlockMenuState validSectionIds (stale-state self-heal). */
export const AUTH_NAV_SECTION_IDS = ['home', 'forge', 'plaza', 'control']

/**
 * Number of mobile dock groups around the center Chat action. HARD INVARIANT:
 * exactly 4 → 2 | Chat | 2. Sections beyond four must fold onto a shared
 * `mobileDockKey`. Asserted by the authenticated nav tests; mirrors
 * PUBLIC_MOBILE_DOCK_COUNT.
 */
export const AUTH_MOBILE_DOCK_COUNT = 4
